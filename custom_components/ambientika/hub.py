"""The connection to the Ambientika cloud, shared by all entities.

References:
 - https://developers.home-assistant.io/docs/integration_fetching_data/#coordinated-single-api-poll-for-data-for-all-entities

"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import datetime, timedelta
from enum import StrEnum
import time
from typing import Any

from returns.result import Failure, Success

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util


from .api import (
    AmbientikaApiClient,
    AmbientikaApiClientAuthenticationError,
)
from .averages import SlidingAverage
from .client import (
    SETTABLE_FAN_SPEEDS,
    AuthenticationError,
    Device,
    DeviceStatus,
    FanSpeed,
    HumidityLevel,
    LightSensorLevel,
    OperatingMode,
)
from .alerts import AlertManager
from .const import DOMAIN, LOGGER
from .moisture import MoistureGuard


POLL_INTERVAL = timedelta(seconds=30)
# A device keeps its last values until this many readings in a row have failed:
# the cloud now and then has no answer for a device that is online.
FAILURES_UNTIL_UNAVAILABLE = 3
PARALLEL_REQUESTS = 5
# How long the values just sent are shown while the cloud still reports the
# old ones.
COMMAND_GRACE = 90.0

# The cloud accepts a filter reset without saying whether the device carried it
# out, so the status is read again, after each of these waits in seconds.
FILTER_RESET_CHECKS = (4, 8, 12, 12)
# Devices update their firmware by themselves.
FIRMWARE_INTERVAL = 6 * 3600.0

MISSING_STATUS_PACKET = "Status packet not found!"


class FilterResetState(StrEnum):
    """What is known about the last filter reset asked from Home Assistant."""

    IDLE = "idle"
    RUNNING = "running"
    CONFIRMED = "confirmed"
    UNCONFIRMED = "unconfirmed"


def firmware_version(device: Device) -> str | None:
    """Return the version to show as the firmware of a device."""
    return device.firmware["controller"] or device.firmware["radio"]


def _is_missing_status_packet(error: object) -> bool:
    """Return whether an API error is the expected offline-device response."""
    return (
        isinstance(error, dict)
        and error.get("status_code") == 404
        and error.get("data") == MISSING_STATUS_PACKET
    )


def _is_authentication_error(error: object) -> bool:
    """Return whether an API error indicates invalid authentication."""
    return isinstance(error, dict) and error.get("status_code") == 401


class AmbientikaHub(DataUpdateCoordinator[dict[str, DeviceStatus | None]]):
    """Connection Hub to all devices."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the hub to manage all devices and the API facade."""
        config: Mapping[str, Any] = entry.data
        self._hass_config = hass
        self._hass = hass
        self._credentials = {
            "username": config.get(CONF_USERNAME, ""),
            "password": config.get(CONF_PASSWORD, ""),
        }
        self.devices: list[Device] = []
        self._device_errors: dict[str, str] = {}
        self.last_seen: dict[str, datetime] = {}
        self.last_poll: datetime | None = None
        self._failures: dict[str, int] = {}
        self._averages: dict[tuple[str, str], SlidingAverage] = {}
        # The last fan speed the cloud accepts back, and the last twilight
        # sensor level seen while running (a device that is off reports a
        # default).
        self._last_fan_speed: dict[str, FanSpeed] = {}
        self._last_light: dict[str, LightSensorLevel] = {}
        # Values sent and not yet reported back: serial -> field -> (value, when)
        self._sent: dict[str, dict[str, tuple[Any, float]]] = {}
        self._command_locks: dict[str, asyncio.Lock] = {}

        self.filter_reset_state: dict[str, FilterResetState] = {}
        self._filter_tasks: dict[str, asyncio.Task[bool]] = {}
        self._firmware_checked = time.monotonic()

        super().__init__(
            hass=hass,
            logger=LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=POLL_INTERVAL,
        )
        entry_id = self.config_entry.entry_id if self.config_entry else ""
        self.alerts = AlertManager(hass, entry_id)
        self.moisture = MoistureGuard(hass, entry, self)
        # When each filter was last cleaned. The cloud does not say, so it is
        # recorded here: on a reset from Home Assistant, or when the status
        # goes back to Good (reset from the app or on the device).
        self.filter_reset: dict[str, datetime] = {}
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}")

    async def login(self) -> None:
        """Async loading of the devices."""

        self.client = AmbientikaApiClient(
            self._hass,
            username=self._credentials["username"],
            password=self._credentials["password"],
        )
        self.devices = await self.client.async_get_data()
        stored = await self._store.async_load() or {}
        for serial, value in (stored.get("filter_reset") or {}).items():
            if (when := dt_util.parse_datetime(value)) is not None:
                self.filter_reset[serial] = when
        self.moisture.load(stored.get("damp_air") or {})

    async def _async_update_data(self) -> dict[str, DeviceStatus | None]:
        """Fetch each known device status exactly once."""
        LOGGER.debug("Fetching Ambientika device statuses.")
        limit = asyncio.Semaphore(PARALLEL_REQUESTS)

        async def read(device: Device) -> Any:
            async with limit:
                try:
                    # The client logs in again by itself when the token expires.
                    return await device.status()
                except Exception as exception:  # noqa: BLE001
                    return Failure(exception)

        results = await asyncio.gather(*(read(device) for device in self.devices))
        statuses: dict[str, DeviceStatus | None] = {}
        for device, result in zip(self.devices, results, strict=True):
            serial_number = device.serial_number
            match result:
                case Success(status):
                    statuses[serial_number] = self._take_status(serial_number, status)
                case Failure(
                    AuthenticationError()
                    | AmbientikaApiClientAuthenticationError() as error
                ):
                    raise ConfigEntryAuthFailed(error) from error
                case Failure(error) if _is_authentication_error(error):
                    raise ConfigEntryAuthFailed(
                        "Ambientika authentication failed while fetching device status"
                    )
                case Failure(error):
                    statuses[serial_number] = self._take_failure(serial_number, error)
                case _:
                    statuses[serial_number] = self._take_failure(
                        serial_number, TypeError("Unexpected status response")
                    )

        if time.monotonic() - self._firmware_checked >= FIRMWARE_INTERVAL:
            self._firmware_checked = time.monotonic()
            self.config_entry.async_create_background_task(
                self.hass, self.async_refresh_firmware(), f"{DOMAIN} firmware"
            )

        self.last_poll = dt_util.utcnow()
        self.alerts.async_update(self.devices, statuses, self._device_errors)
        return statuses

    async def async_refresh_firmware(self) -> None:
        """Read the firmware versions again; keep the old ones if that fails."""
        try:
            latest = await self.client.client.devices()
        except Exception as error:  # noqa: BLE001
            LOGGER.debug("Could not read the firmware versions: %s", error)
            return
        firmware = {device.serial_number: device.firmware for device in latest}
        registry = dr.async_get(self.hass)
        for device in self.devices:
            new = firmware.get(device.serial_number)
            if new is None or new == device.firmware:
                continue
            device.firmware = new
            entry = registry.async_get_device(
                identifiers={(DOMAIN, device.serial_number)}
            )
            if entry is not None:
                registry.async_update_device(
                    entry.id, sw_version=firmware_version(device)
                )

    def _take_status(self, serial_number: str, status: DeviceStatus) -> DeviceStatus:
        """Record a status that arrived and return what the entities show."""
        self._failures.pop(serial_number, None)
        self._report_device_recovery(serial_number)
        self.last_seen[serial_number] = dt_util.utcnow()

        now = time.monotonic()
        for key in ("temperature", "humidity"):
            value = status.get(key)
            if key == "humidity" and value is not None:
                # A saturated sensor reports more than 100 %.
                value = min(value, 100)
            self._averages.setdefault(
                (serial_number, key),
                SlidingAverage(max_gap=2 * POLL_INTERVAL.total_seconds()),
            ).add(value, now)

        status = self._with_sent_values(serial_number, status, now)
        if (fan_speed := status.get("fan_speed")) in SETTABLE_FAN_SPEEDS:
            self._last_fan_speed[serial_number] = fan_speed
        light = status.get("light_sensor_level")
        if light is not None and (
            status.get("operating_mode") != OperatingMode.Off
            and light != LightSensorLevel.NotAvailable
        ):
            self._last_light[serial_number] = light
        self._track_filter(serial_number, status)
        return status

    def _take_failure(self, serial_number: str, error: object) -> DeviceStatus | None:
        """Keep the last status for a few failed readings, then give it up."""
        count = self._failures.get(serial_number, 0) + 1
        self._failures[serial_number] = count
        previous = (self.data or {}).get(serial_number)
        if previous is not None and count < FAILURES_UNTIL_UNAVAILABLE:
            LOGGER.debug(
                "Reading %d of %d failed for Ambientika device %s",
                count,
                FAILURES_UNTIL_UNAVAILABLE,
                self._masked_serial(serial_number),
            )
            return previous
        if _is_missing_status_packet(error):
            self._report_missing_status(serial_number)
        else:
            self._report_device_error(serial_number, error)
        return None

    def _with_sent_values(
        self, serial_number: str, status: DeviceStatus, now: float
    ) -> DeviceStatus:
        """Put values just sent over a status that does not have them yet."""
        sent = self._sent.get(serial_number, {})
        for key, (value, when) in list(sent.items()):
            if status.get(key) == value or now - when > COMMAND_GRACE:
                del sent[key]
        return {**status, **{key: value for key, (value, _) in sent.items()}}

    def average(self, serial_number: str, key: str) -> float | None:
        """Return the mean "temperature" or "humidity" of the last 30 minutes."""
        average = self._averages.get((serial_number, key))
        return average.mean(time.monotonic()) if average else None

    def light_sensor_level(self, serial_number: str) -> LightSensorLevel | None:
        """Return the sensitivity the twilight sensor is set to, if known."""
        status = (self.data or {}).get(serial_number) or {}
        return self._last_light.get(serial_number, status.get("light_sensor_level"))

    def fan_speed_to_send(self, serial_number: str, reported: Any) -> FanSpeed:
        """Return a fan speed the cloud accepts when the command names none."""
        if reported in SETTABLE_FAN_SPEEDS:
            return reported
        if (last := self._last_fan_speed.get(serial_number)) is not None:
            return last
        return FanSpeed.High if reported == FanSpeed.Turbo else FanSpeed.Low

    async def async_command(self, device: Device, **changes: Any) -> None:
        """Change some settings of a device, sending the others back unchanged.

        One command at a time per device: each one fills in the settings it
        does not name from the result of the one before.
        """
        lock = self._command_locks.setdefault(device.serial_number, asyncio.Lock())
        async with lock:
            await self._async_send(device, changes)

    async def _async_send(self, device: Device, changes: dict[str, Any]) -> None:
        serial_number = device.serial_number
        status = (self.data or {}).get(serial_number)
        if status is None:
            raise HomeAssistantError(f"{device.name} is not available")

        mode = {
            "operating_mode": status.get("operating_mode"),
            "fan_speed": self.fan_speed_to_send(
                serial_number, status.get("fan_speed")
            ),
            "humidity_level": status.get("humidity_level"),
            **changes,
        }
        if mode["operating_mode"] is None:
            mode["operating_mode"] = OperatingMode.Auto
        if mode["humidity_level"] is None:
            mode["humidity_level"] = HumidityLevel.Normal
        # Newer firmware: the twilight sensor setting has to be sent along.
        if "light_sensor_level" not in mode and (
            (light := self.light_sensor_level(serial_number)) is not None
        ):
            mode["light_sensor_level"] = light

        LOGGER.debug("Writing to %s: %s", self._masked_serial(serial_number), mode)
        match await device.change_mode(mode):
            case Success(_):
                pass
            case failure:
                LOGGER.error(
                    "Writing to %s failed: %s",
                    self._masked_serial(serial_number),
                    failure,
                )
                raise HomeAssistantError(
                    f"Ambientika did not accept the change for {device.name}"
                )

        applied = dict(changes)
        # Night and Turbo stay as reported unless the command sets a speed.
        if applied.get("operating_mode", status.get("operating_mode")) != status.get(
            "operating_mode"
        ):
            applied["last_operating_mode"] = status.get("operating_mode")
        if "light_sensor_level" in changes:
            self._last_light[serial_number] = changes["light_sensor_level"]
        if "fan_speed" in changes:
            self._last_fan_speed[serial_number] = changes["fan_speed"]
        self.async_update_device_status(serial_number, **applied)

    @callback
    def async_update_device_status(self, serial_number: str, **changes: Any) -> None:
        """Apply a confirmed write to the shared status right away.

        The cloud can take a while to report the new state, so the values are
        kept over the next polls until it does, for COMMAND_GRACE at most.
        """
        now = time.monotonic()
        self._sent.setdefault(serial_number, {}).update(
            {key: (value, now) for key, value in changes.items()}
        )
        data = dict(self.data or {})
        if (status := data.get(serial_number)) is None:
            return
        data[serial_number] = {**status, **changes}
        self.async_set_updated_data(data)

    async def async_reset_filter(self, serial_number: str) -> None:
        """Reset the filter of a device and check that the device did it.

        Raises HomeAssistantError if the cloud refuses the reset, or if the
        device does not report a good filter within about half a minute.
        """
        device = next(
            (d for d in self.devices if d.serial_number == serial_number), None
        )
        if device is None:
            raise HomeAssistantError(f"Unknown Ambientika device {serial_number}")

        # A second press while the first is being checked waits for its result.
        task = self._filter_tasks.get(serial_number)
        if task is None:
            task = self.config_entry.async_create_background_task(
                self.hass,
                self._async_reset_and_check(device),
                f"{DOMAIN} filter reset",
            )
            self._filter_tasks[serial_number] = task
            task.add_done_callback(lambda _: self._filter_tasks.pop(serial_number))
        # The check goes on if whoever asked for the reset goes away.
        await asyncio.wait([task])
        if task.cancelled() or not task.result():
            raise HomeAssistantError(
                f"{device.name} has not confirmed the filter reset",
                translation_domain=DOMAIN,
                translation_key="filter_reset_unconfirmed",
                translation_placeholders={"device": device.name},
            )

    async def _async_reset_and_check(self, device: Device) -> bool:
        """Send the reset; return whether the device reports a good filter."""
        serial_number = device.serial_number
        before = (self.data or {}).get(serial_number) or {}
        previous_state = self.filter_reset_state.get(
            serial_number, FilterResetState.IDLE
        )
        self._set_filter_reset_state(serial_number, FilterResetState.RUNNING)
        try:
            response = await device.reset_filter()
        except Exception:
            self._set_filter_reset_state(serial_number, previous_state)
            raise
        if not isinstance(response, Success):
            LOGGER.error(
                "Filter reset for %s failed: %s",
                self._masked_serial(serial_number),
                response,
            )
            self._set_filter_reset_state(serial_number, previous_state)
            raise HomeAssistantError(
                f"Ambientika did not accept the filter reset for {device.name}"
            )

        # A filter that was good before has nothing to show for the reset.
        done = before.get("filters_status") == "Good"
        for delay in () if done else FILTER_RESET_CHECKS:
            await asyncio.sleep(delay)
            if await self._async_filter_is_good(device):
                done = True
                break

        if not done:
            LOGGER.warning(
                "The filter reset for %s was sent, but the device does not report "
                "a good filter",
                self._masked_serial(serial_number),
            )
            self._set_filter_reset_state(serial_number, FilterResetState.UNCONFIRMED)
            return False

        self._record_filter_reset(serial_number)
        self.filter_reset_state[serial_number] = FilterResetState.CONFIRMED
        self.alerts.async_filter_reset(device)
        data = dict(self.data or {})
        if (status := data.get(serial_number)) is not None:
            data[serial_number] = {**status, "filters_status": "Good"}
            self.async_set_updated_data(data)
        else:
            self.async_update_listeners()
        return True

    async def _async_filter_is_good(self, device: Device) -> bool:
        """Read the filter status from the cloud right now."""
        try:
            result = await device.status()
        except Exception as error:  # noqa: BLE001
            LOGGER.debug("Could not check the filter reset: %s", error)
            return False
        return (
            isinstance(result, Success)
            and result.unwrap().get("filters_status") == "Good"
        )

    @callback
    def _set_filter_reset_state(
        self, serial_number: str, state: FilterResetState
    ) -> None:
        self.filter_reset_state[serial_number] = state
        self.async_update_listeners()

    def _track_filter(self, serial_number: str, status: DeviceStatus) -> None:
        """Record a reset made outside Home Assistant (app or device)."""
        previous = (self.data or {}).get(serial_number)
        if (
            previous is not None
            and previous.get("filters_status") not in (None, "Good")
            and status.get("filters_status") == "Good"
        ):
            self._record_filter_reset(serial_number)
            # The device took longer than the check waited.
            if self.filter_reset_state.get(serial_number) == (
                FilterResetState.UNCONFIRMED
            ):
                self.filter_reset_state[serial_number] = FilterResetState.CONFIRMED

    def _record_filter_reset(self, serial_number: str) -> None:
        self.filter_reset[serial_number] = dt_util.utcnow()
        self.save_state()

    @callback
    def save_state(self) -> None:
        """Save, in a moment, what the cloud does not keep."""
        self._store.async_delay_save(
            lambda: {
                "filter_reset": {
                    serial: when.isoformat()
                    for serial, when in self.filter_reset.items()
                },
                "damp_air": self.moisture.as_dict(),
            },
            1,
        )

    def device_error(self, serial_number: str) -> str | None:
        """Return the current error state of a device, if any."""
        return self._device_errors.get(serial_number)

    def _report_missing_status(self, serial_number: str) -> None:
        """Record the expected missing-packet state without recurring errors."""
        if self._device_errors.get(serial_number) == "missing_status":
            return

        self._device_errors[serial_number] = "missing_status"
        LOGGER.debug(
            "Ambientika device %s is unavailable because no status packet is present",
            self._masked_serial(serial_number),
        )

    def _report_device_error(self, serial_number: str, error: object) -> None:
        """Log an unexpected per-device error once per error state."""
        if isinstance(error, dict):
            status_code = error.get("status_code")
            error_state = f"http:{status_code}"
            description = f"HTTP {status_code}"
        else:
            error_state = f"exception:{type(error).__name__}"
            description = type(error).__name__

        if self._device_errors.get(serial_number) == error_state:
            return

        self._device_errors[serial_number] = error_state
        LOGGER.warning(
            "Could not fetch status for Ambientika device %s (%s)",
            self._masked_serial(serial_number),
            description,
        )

    def _report_device_recovery(self, serial_number: str) -> None:
        """Log a device recovery once after a recorded error state."""
        if self._device_errors.pop(serial_number, None) is None:
            return

        LOGGER.info(
            "Ambientika device %s is available again",
            self._masked_serial(serial_number),
        )

    @staticmethod
    def _masked_serial(serial_number: str) -> str:
        """Return a short non-identifying serial suffix for logs."""
        return f"...{serial_number[-4:]}" if serial_number else "unknown"
