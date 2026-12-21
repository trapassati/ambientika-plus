"""A demonstration 'hub' that connects several devices.

References:
 - https://developers.home-assistant.io/docs/integration_fetching_data/#coordinated-single-api-poll-for-data-for-all-entities

"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from returns.result import Failure, Success

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError

from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util


from .api import (
    AmbientikaApiClient,
    AmbientikaApiClientAuthenticationError,
    AmbientikaApiClientError,
)
from .client import AuthenticationError, Device, DeviceStatus
from .alerts import AlertManager
from .const import DOMAIN, LOGGER


MISSING_STATUS_PACKET = "Status packet not found!"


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

        super().__init__(
            hass=hass,
            logger=LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=5),
        )
        entry_id = self.config_entry.entry_id if self.config_entry else ""
        self.alerts = AlertManager(hass, entry_id)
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

    async def _async_update_data(self) -> dict[str, DeviceStatus | None]:
        """Fetch each known device status exactly once."""
        LOGGER.debug("Fetching Ambientika device statuses.")
        statuses: dict[str, DeviceStatus | None] = {}

        for device in self.devices:
            serial_number = device.serial_number

            try:
                # The client logs in again by itself when the token expires.
                result = await device.status()
            except (
                AuthenticationError,
                AmbientikaApiClientAuthenticationError,
            ) as exception:
                raise ConfigEntryAuthFailed(exception) from exception
            except AmbientikaApiClientError as exception:
                statuses[serial_number] = None
                self._report_device_error(serial_number, exception)
                continue
            except Exception as exception:
                statuses[serial_number] = None
                self._report_device_error(serial_number, exception)
                continue

            match result:
                case Success(status):
                    statuses[serial_number] = status
                    self._track_filter(serial_number, status)
                    self._report_device_recovery(serial_number)
                    self.last_seen[serial_number] = dt_util.utcnow()
                case Failure(error) if _is_missing_status_packet(error):
                    statuses[serial_number] = None
                    self._report_missing_status(serial_number)
                case Failure(error) if _is_authentication_error(error):
                    raise ConfigEntryAuthFailed(
                        "Ambientika authentication failed while fetching device status"
                    )
                case Failure(error):
                    statuses[serial_number] = None
                    self._report_device_error(serial_number, error)
                case _:
                    statuses[serial_number] = None
                    self._report_device_error(
                        serial_number, TypeError("Unexpected status response")
                    )

        self.last_poll = dt_util.utcnow()
        self.alerts.async_update(self.devices, statuses, self._device_errors)
        return statuses

    @callback
    def async_update_device_status(self, serial_number: str, **changes: Any) -> None:
        """Apply a confirmed write to the shared status right away.

        The cloud can take a while to report the new state, so an immediate
        refresh could show the old values again. The next regular poll
        replaces this with what the device reports.
        """
        data = dict(self.data or {})
        if (status := data.get(serial_number)) is None:
            return
        data[serial_number] = {**status, **changes}
        self.async_set_updated_data(data)

    async def async_reset_filter(self, serial_number: str) -> None:
        """Tell the cloud the filter was cleaned, and update the status."""
        device = next(
            (d for d in self.devices if d.serial_number == serial_number), None
        )
        if device is None:
            raise HomeAssistantError(f"Unknown Ambientika device {serial_number}")

        response = await device.reset_filter()
        match response:
            case Success(data):
                LOGGER.debug("Filter reset for %s: %s", serial_number, data)
            case _:
                LOGGER.error(
                    "Filter reset for %s failed: %s",
                    self._masked_serial(serial_number),
                    response,
                )
                raise HomeAssistantError(
                    f"Ambientika did not accept the filter reset for {device.name}"
                )
        self._record_filter_reset(serial_number)
        self.async_update_device_status(serial_number, filters_status="Good")
        self.alerts.async_filter_reset(device)

    def _track_filter(self, serial_number: str, status: DeviceStatus) -> None:
        """Record a reset made outside Home Assistant (app or device)."""
        previous = (self.data or {}).get(serial_number)
        if (
            previous is not None
            and previous.get("filters_status") not in (None, "Good")
            and status.get("filters_status") == "Good"
        ):
            self._record_filter_reset(serial_number)

    def _record_filter_reset(self, serial_number: str) -> None:
        self.filter_reset[serial_number] = dt_util.utcnow()
        self._store.async_delay_save(
            lambda: {
                "filter_reset": {
                    serial: when.isoformat()
                    for serial, when in self.filter_reset.items()
                }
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
