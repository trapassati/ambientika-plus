"""Damp air protection: no ventilation while the outdoor air is the damper one.

Relative humidity cannot be compared across temperatures, so both sides are
turned into the grams of water in a cubic metre of air at room temperature. If
the outdoor air holds clearly more, ventilating would make the room damper: the
device is stopped, or slowed down, until the outdoor air is no longer damper,
and then goes back to the mode it had.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
import math
import time
from typing import TYPE_CHECKING, Any

from homeassistant.const import (
    ATTR_TEMPERATURE,
    ATTR_UNIT_OF_MEASUREMENT,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util.unit_conversion import TemperatureConverter

from .client import Device, FanSpeed, OperatingMode
from .const import LOGGER

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

    from .hub import AmbientikaHub

CONF_OUTDOOR_TEMPERATURE = "outdoor_temperature"
CONF_OUTDOOR_HUMIDITY = "outdoor_humidity"
CONF_WEATHER = "weather"
CONF_ACTION = "damp_air_action"
CONF_MARGIN = "damp_air_margin"

ACTION_STOP = "stop"
ACTION_REDUCE = "reduce"
DEFAULT_MARGIN = 1.0

# Without an outdoor reading the last one counts for this long. After that the
# devices ventilate again: a dead sensor must not keep them off.
OUTDOOR_MAX_AGE = 30 * 60.0


def water_content(
    temperature: float, humidity: float, at_temperature: float | None = None
) -> float:
    """Return the g/m³ of water in air, once brought to `at_temperature`."""
    saturation = 6.112 * math.exp(17.62 * temperature / (243.12 + temperature))
    pressure = saturation * humidity / 100
    if at_temperature is None:
        at_temperature = temperature
    return 216.7 * pressure / (273.15 + at_temperature)


@dataclass
class Held:
    """What to give back to a device the protection has changed."""

    # The mode the protection set.
    applied: OperatingMode
    # The mode, and the fan speed if it was changed, to go back to.
    mode: OperatingMode
    fan_speed: FanSpeed | None = None

    def as_dict(self) -> dict[str, str | None]:
        """Return a form that can be stored."""
        return {
            "applied": self.applied.name,
            "mode": self.mode.name,
            "fan_speed": self.fan_speed.name if self.fan_speed is not None else None,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Held:
        """Read the stored form."""
        fan_speed = data.get("fan_speed")
        return cls(
            OperatingMode[data["applied"]],
            OperatingMode[data["mode"]],
            FanSpeed[fan_speed] if fan_speed else None,
        )

    @property
    def restore(self) -> dict[str, Any]:
        """Return the settings that undo the protection."""
        changes: dict[str, Any] = {"operating_mode": self.mode}
        if self.fan_speed is not None:
            changes["fan_speed"] = self.fan_speed
        return changes


class MoistureGuard:
    """Hold back the devices of one account while the outdoor air is damper."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, hub: AmbientikaHub
    ) -> None:
        """Initialize the protection; the options are read at every check."""
        self._hass = hass
        self._entry = entry
        self._hub = hub
        self._outdoor: tuple[float, float] | None = None
        self._outdoor_at = time.monotonic()
        # serial -> g/m³ (indoor, outdoor) at the last check
        self.levels: dict[str, tuple[float, float]] = {}
        self._damp: set[str] = set()
        self._held: dict[str, Held] = {}
        # Turned on by hand in damp air: left alone until the air is dry again.
        self._overridden: set[str] = set()
        self._disabled: set[str] = set()
        self._modes: dict[str, OperatingMode] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._checking = False

    # Settings and state for the entities

    @property
    def configured(self) -> bool:
        """Return whether the options name a source for the outdoor air."""
        options = self._entry.options
        return bool(
            options.get(CONF_WEATHER)
            or (
                options.get(CONF_OUTDOOR_TEMPERATURE)
                and options.get(CONF_OUTDOOR_HUMIDITY)
            )
        )

    def supports(self, device: Device) -> bool:
        """Return whether the device sets its own mode: a slave follows its master."""
        status = (self._hub.data or {}).get(device.serial_number)
        if status is None:
            return False
        role = status.get("device_role") or device.role or ""
        return not role.lower().startswith("slave")

    def is_enabled(self, serial_number: str) -> bool:
        """Return whether the protection is switched on for a device."""
        return serial_number not in self._disabled

    def is_active(self, serial_number: str) -> bool:
        """Return whether a device is being held back right now."""
        return serial_number in self._held

    def is_overridden(self, serial_number: str) -> bool:
        """Return whether the user chose to ventilate in spite of the damp air."""
        return serial_number in self._overridden

    def held_mode(self, serial_number: str) -> OperatingMode | None:
        """Return the mode a held back device will go back to."""
        held = self._held.get(serial_number)
        return held.mode if held else None

    def held_fan_speed(self, serial_number: str) -> FanSpeed | None:
        """Return the fan speed it will go back to, if that will be set too."""
        held = self._held.get(serial_number)
        return held.fan_speed if held else None

    def load(self, stored: Mapping[str, Any]) -> None:
        """Take over the state saved before a restart."""
        self._disabled = set(stored.get("disabled") or ())
        self._overridden = set(stored.get("overridden") or ())
        for serial, data in (stored.get("held") or {}).items():
            try:
                self._held[serial] = Held.from_dict(data)
            except (KeyError, TypeError):
                LOGGER.warning("Ignoring an unreadable damp air protection state")

    def as_dict(self) -> dict[str, Any]:
        """Return the state to save."""
        return {
            "disabled": sorted(self._disabled),
            "overridden": sorted(self._overridden),
            "held": {serial: held.as_dict() for serial, held in self._held.items()},
        }

    async def async_set_enabled(self, device: Device, enabled: bool) -> None:
        """Switch the protection of a device on or off, with immediate effect."""
        serial = device.serial_number
        if enabled:
            self._disabled.discard(serial)
            self._overridden.discard(serial)
        else:
            self._disabled.add(serial)
        self._hub.save_state()
        await self._async_check_device(device)
        self._hub.async_update_listeners()

    # Checks

    @callback
    def async_schedule_check(self) -> None:
        """Check all devices after new data, in the background."""
        if self._checking or not (self.configured or self._held):
            return
        self._checking = True
        self._entry.async_create_task(
            self._hass, self.async_check(), "ambientika damp air protection"
        )

    async def async_check(self) -> None:
        """Compare the air for every device and hold it back or let it go."""
        self._checking = True
        try:
            before = self._snapshot()
            overridden = set(self._overridden)
            self._read_outdoor()
            for device in self._hub.devices:
                await self._async_check_device(device)
            if self._snapshot() != before:
                if self._overridden != overridden:
                    self._hub.save_state()
                self._hub.async_update_listeners()
        finally:
            self._checking = False

    def _snapshot(self) -> tuple[Any, ...]:
        return dict(self.levels), set(self._held), set(self._overridden)

    async def _async_check_device(self, device: Device) -> None:
        async with self._lock(device):
            try:
                await self._async_decide(device)
            except HomeAssistantError as err:
                # The hub has logged it. The next check tries again.
                LOGGER.debug("Damp air protection could not act: %s", err)

    async def _async_decide(self, device: Device) -> None:
        serial = device.serial_number
        status = (self._hub.data or {}).get(serial)
        if status is None or (mode := status.get("operating_mode")) is None:
            return
        previous = self._modes.get(serial)
        self._modes[serial] = mode
        self._update_levels(serial)
        if mode == OperatingMode.TimedExpulsion:
            # Somebody asked for it and it ends by itself.
            return

        held = self._held.get(serial)
        if held is not None and mode != held.applied:
            # Changed in the Ambientika app or on the device.
            self._let_go(serial)
            held = None
            if mode != OperatingMode.Off:
                self._overridden.add(serial)
        elif (
            held is None
            and previous == OperatingMode.Off
            and mode != OperatingMode.Off
            and serial in self._damp
        ):
            self._overridden.add(serial)

        if (
            not self.configured
            or not self.is_enabled(serial)
            or not self.supports(device)
            or self._outdoor is None
        ):
            # Right after a start the outdoor reading may still be on its way.
            if (
                self.configured
                and self.is_enabled(serial)
                and self._outdoor is None
                and not self._outdoor_expired()
            ):
                return
            self._damp.discard(serial)
            self._overridden.discard(serial)
            if held is not None:
                await self._async_release(device, held)
            return

        if serial not in self.levels:
            return
        if serial not in self._damp:
            self._overridden.discard(serial)
            if held is not None:
                await self._async_release(device, held)
        elif (
            held is None
            and serial not in self._overridden
            and mode != OperatingMode.Off
        ):
            await self._async_hold(device, mode, status.get("fan_speed"))

    def _update_levels(self, serial: str) -> None:
        """Compare indoor and outdoor air, with some hysteresis."""
        temperature = self._hub.average(serial, "temperature")
        humidity = self._hub.average(serial, "humidity")
        if self._outdoor is None or temperature is None or humidity is None:
            self.levels.pop(serial, None)
            return
        indoor = water_content(temperature, humidity)
        outdoor = water_content(*self._outdoor, at_temperature=temperature)
        self.levels[serial] = (round(indoor, 1), round(outdoor, 1))
        if outdoor <= indoor:
            self._damp.discard(serial)
        elif outdoor - indoor >= self._entry.options.get(CONF_MARGIN, DEFAULT_MARGIN):
            self._damp.add(serial)

    async def _async_hold(
        self, device: Device, mode: OperatingMode, fan_speed: FanSpeed | None
    ) -> None:
        serial = device.serial_number
        if self._entry.options.get(CONF_ACTION, ACTION_STOP) == ACTION_REDUCE:
            if mode == OperatingMode.Night:
                # Already the least the device can do.
                return
            held = Held(
                OperatingMode.ManualHeatRecovery,
                mode,
                self._hub.fan_speed_to_send(serial, fan_speed),
            )
            changes = {"operating_mode": held.applied, "fan_speed": FanSpeed.Low}
        else:
            held = Held(OperatingMode.Off, mode)
            changes = {"operating_mode": held.applied}
        self._held[serial] = held
        try:
            await self._async_send(device, changes)
        except HomeAssistantError:
            del self._held[serial]
            raise
        LOGGER.info(
            "%s held back: %s g/m³ of water indoors, %s outdoors",
            device.name,
            *self.levels[serial],
        )
        self._hub.save_state()

    async def _async_release(self, device: Device, held: Held) -> None:
        serial = device.serial_number
        del self._held[serial]
        try:
            await self._async_send(device, held.restore)
        except HomeAssistantError:
            self._held[serial] = held
            raise
        LOGGER.info("%s ventilates again", device.name)
        self._hub.save_state()

    def _let_go(self, serial: str) -> None:
        self._held.pop(serial, None)
        self._hub.save_state()

    # Commands from Home Assistant

    async def async_command(
        self, device: Device, *, manual: bool, **changes: Any
    ) -> None:
        """Send a command, unless it has to wait for the end of the protection.

        A person who changes the mode of a held back device wins over the
        protection. An automation or a schedule only changes what the device
        goes back to.
        """
        serial = device.serial_number
        async with self._lock(device):
            held = self._held.get(serial)
            mode = changes.get("operating_mode")
            override = False
            if held is None:
                status = (self._hub.data or {}).get(serial) or {}
                override = (
                    manual
                    and serial in self._damp
                    and mode not in (None, OperatingMode.Off)
                    and status.get("operating_mode") == OperatingMode.Off
                )
            elif mode == OperatingMode.Off:
                del self._held[serial]
            elif mode == OperatingMode.TimedExpulsion or not (
                changes.keys() & {"operating_mode", "fan_speed"}
            ):
                pass
            elif manual and (mode is not None or held.applied != OperatingMode.Off):
                del self._held[serial]
                override = True
                changes = {**held.restore, **changes}
            else:
                changes.pop("operating_mode", None)
                fan_speed = changes.pop("fan_speed", held.fan_speed)
                self._held[serial] = Held(
                    held.applied, held.mode if mode is None else mode, fan_speed
                )
                LOGGER.debug("Command kept until the outdoor air is drier")
                self._hub.save_state()
                if not changes:
                    return

            was_overridden = serial in self._overridden
            if override:
                self._overridden.add(serial)
            try:
                await self._async_send(device, changes)
            except HomeAssistantError:
                if held is not None:
                    self._held.setdefault(serial, held)
                if not was_overridden:
                    self._overridden.discard(serial)
                raise
            self._hub.save_state()

    async def _async_send(self, device: Device, changes: dict[str, Any]) -> None:
        await self._hub.async_command(device, **changes)
        # So that the next check does not take it for a change from outside.
        self._modes[device.serial_number] = changes.get(
            "operating_mode", self._modes.get(device.serial_number)
        )

    def _lock(self, device: Device) -> asyncio.Lock:
        return self._locks.setdefault(device.serial_number, asyncio.Lock())

    # Outdoor air

    def _outdoor_expired(self) -> bool:
        return time.monotonic() - self._outdoor_at > OUTDOOR_MAX_AGE

    def _read_outdoor(self) -> None:
        """Read the outdoor air from the sensors, or else from the weather."""
        options = self._entry.options
        reading = self._read_sensors(
            options.get(CONF_OUTDOOR_TEMPERATURE), options.get(CONF_OUTDOOR_HUMIDITY)
        ) or self._read_weather(options.get(CONF_WEATHER))
        if reading is not None:
            self._outdoor = reading
            self._outdoor_at = time.monotonic()
        elif self._outdoor_expired():
            self._outdoor = None

    def _read_sensors(
        self, temperature_id: str | None, humidity_id: str | None
    ) -> tuple[float, float] | None:
        if not temperature_id or not humidity_id:
            return None
        temperature = self._hass.states.get(temperature_id)
        humidity = self._hass.states.get(humidity_id)
        if temperature is None or humidity is None:
            return None
        return _reading(
            temperature.state,
            temperature.attributes.get(ATTR_UNIT_OF_MEASUREMENT),
            humidity.state,
        )

    def _read_weather(self, weather_id: str | None) -> tuple[float, float] | None:
        if not weather_id or (weather := self._hass.states.get(weather_id)) is None:
            return None
        return _reading(
            weather.attributes.get(ATTR_TEMPERATURE),
            weather.attributes.get("temperature_unit"),
            weather.attributes.get("humidity"),
        )


def _reading(temperature: Any, unit: Any, humidity: Any) -> tuple[float, float] | None:
    """Return °C and %, or None if one of them is missing or makes no sense."""
    try:
        celsius = TemperatureConverter.convert(
            float(temperature),
            unit or UnitOfTemperature.CELSIUS,
            UnitOfTemperature.CELSIUS,
        )
        percent = float(humidity)
    except (TypeError, ValueError, HomeAssistantError):
        return None
    if not (-60 <= celsius <= 60 and 0 < percent <= 110):
        return None
    return celsius, min(percent, 100.0)
