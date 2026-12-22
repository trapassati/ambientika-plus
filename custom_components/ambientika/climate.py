"""Platform for climate control integration."""

from __future__ import annotations

from typing import Any

from .client import (
    SETTABLE_FAN_SPEEDS,
    Device,
    FanSpeed,
    HumidityLevel,
    OperatingMode,
)

from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate.const import (
    ClimateEntityFeature,
    HVACMode,
    HVACAction,
    FAN_LOW,
    FAN_MEDIUM,
    FAN_HIGH,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
# from homeassistant.util.percentage import (
# ordered_list_item_to_percentage,
# percentage_to_ordered_list_item,
# )

from .const import (
    DOMAIN,
    # ORDERED_NAMED_FAN_SPEEDS,
    # ORDERED_NAMED_HUMIDITY_LEVELS,
)
from .entity import AmbientikaCoordinatorEntity
from .hub import AmbientikaHub

FAN_SPEED_AMBIENTIKA_TO_HVAC = {
    FanSpeed.Low: FAN_LOW,
    FanSpeed.Medium: FAN_MEDIUM,
    FanSpeed.High: FAN_HIGH,
    # Reported by the device, not settable.
    FanSpeed.Night: "night",
    FanSpeed.Turbo: "turbo",
}
FAN_SPEED_HVAC_TO_AMBIENTIKA = {
    FAN_SPEED_AMBIENTIKA_TO_HVAC[speed]: speed for speed in SETTABLE_FAN_SPEEDS
}
HUMIDITY_LEVEL_TO_INT = {
    HumidityLevel.Dry: 1,
    HumidityLevel.Normal: 2,
    HumidityLevel.Moist: 3,
}
HUMIDITY_INT_TO_LEVEL = {value: key for key, value in HUMIDITY_LEVEL_TO_INT.items()}


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the `climate` entities for each device."""
    hub: AmbientikaHub = _hass.data[DOMAIN][entry.entry_id]

    # TODO: should we not mount the slave devices?
    async_add_entities(AmbientikaClimate(hub, device) for device in hub.devices)


class AmbientikaClimate(AmbientikaCoordinatorEntity, ClimateEntity):
    """Representation of an Ambientika device."""

    # TODO:
    # _attr_should_poll = True

    _attr_has_entity_name = True
    _attr_name = None
    _attr_translation_key = "climate"
    _attr_max_humidity = 3
    _attr_min_humidity = 1
    # _attr_icon = "mdi:air-conditioner"
    # _attr_device_class = "climate"

    def __init__(self, coordinator: AmbientikaHub, device: Device) -> None:
        """Initialize an Ambientika device."""
        super().__init__(coordinator, device)

    @property
    def unique_id(self) -> str:
        """Return a unique ID."""
        return f"{self._device.serial_number}_climate"

    @property
    def device_info(self) -> dict:
        # TODO: move this to a common base class shared with sensor.py
        """Return the device information."""
        return {
            "identifiers": {(DOMAIN, self._device.serial_number)},
            "name": self._device.name,
            "manufacturer": "SUEDWIND",
            "model": "Ambientika",
            "serial_number": self._device.serial_number,
        }

    @property
    def supported_features(self) -> ClimateEntityFeature:
        """Returns the features supported by this device."""
        return (
            ClimateEntityFeature.TARGET_HUMIDITY
            | ClimateEntityFeature.FAN_MODE
            | ClimateEntityFeature.PRESET_MODE
            | ClimateEntityFeature.TURN_ON
            | ClimateEntityFeature.TURN_OFF
        )

    @property
    def is_on(self) -> bool | None:
        """Return true if device is on."""
        if not self._status:
            return

        return self._status["operating_mode"] != OperatingMode.Off

    @property
    def fan_modes(self) -> list[str] | None:
        """Return the list of available fan modes."""
        return list(FAN_SPEED_HVAC_TO_AMBIENTIKA)

    @property
    def fan_mode(self) -> str | None:
        """Returns the current fan mode."""
        if not self._status:
            return

        return FAN_SPEED_AMBIENTIKA_TO_HVAC.get(self._status["fan_speed"])

    @property
    def native_temperature_unit(self) -> str:
        """Return the temperature unit."""
        return UnitOfTemperature.CELSIUS

    # Home Assistant < 2026.11 has no native_* climate properties.
    temperature_unit = native_temperature_unit

    @property
    def preset_modes(self) -> list[str] | None:
        """Returns the list of available operating modes."""
        return [name for name, _ in OperatingMode.__members__.items()]

    @property
    def preset_mode(self) -> str | None:
        """Returns the current operating mode."""
        if not self._status:
            return

        mode = self._status["operating_mode"]
        return mode.name if mode is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, str] | None:
        """Say what a device held back by the damp air protection goes back to.

        Automations that put a mode back need it: the current mode is then the
        one of the protection.
        """
        moisture = self.coordinator.moisture
        serial = self._device.serial_number
        if (mode := moisture.held_mode(serial)) is None:
            return None
        attributes = {"held_mode": mode.name}
        if (fan_speed := moisture.held_fan_speed(serial)) is not None:
            attributes["held_fan_mode"] = FAN_SPEED_AMBIENTIKA_TO_HVAC[fan_speed]
        return attributes

    @property
    def current_humidity(self) -> int | None:
        """Return the current humidity."""
        if not self._status:
            return

        return self._status["humidity"]

    @property
    def target_humidity(self) -> int | None:
        """Return the target humidity."""
        if not self._status:
            return

        return HUMIDITY_LEVEL_TO_INT.get(self._status["humidity_level"])

    @property
    def native_current_temperature(self) -> float | None:
        """Return the current temperature."""
        if not self._status:
            return

        return self._status["temperature"]

    # Home Assistant < 2026.11 has no native_* climate properties.
    current_temperature = native_current_temperature

    @property
    def hvac_modes(self) -> list[HVACMode]:
        """List the valid HVAC modes."""
        return [HVACMode.OFF, HVACMode.FAN_ONLY]

    @property
    def hvac_mode(self) -> HVACMode | None:
        """Set the HVAC operating mode. Does nothing for this device."""
        if not self._status:
            return

        if self._status["operating_mode"] == OperatingMode.Off:
            return HVACMode.OFF
        else:
            return HVACMode.FAN_ONLY

    @property
    def hvac_action(self) -> str | None:
        """Return the current HVAC action."""
        if not self._status:
            return

        if self._status["operating_mode"] == OperatingMode.Off:
            return HVACAction.OFF
        else:
            return HVACAction.FAN

    async def async_set_hvac_mode(self, hvac_mode: HVACMode):
        """Set the new HVAC Mode."""
        if not self._status:
            return

        if hvac_mode == HVACMode.OFF:
            await self.async_set_device(operation_mode="Off")
        elif self._status["operating_mode"] == OperatingMode.Off:
            # Turn back on in the mode the device had before it was switched off.
            last_mode = self.coordinator.moisture.held_mode(
                self._device.serial_number
            ) or self._status.get("last_operating_mode")
            if last_mode is None or last_mode == OperatingMode.Off:
                last_mode = OperatingMode.Auto
            await self.async_set_device(operation_mode=last_mode.name)

    async def async_set_preset_mode(self, preset_mode: str):
        """Set the fan operation mode."""
        if not self._status:
            return

        await self.async_set_device(operation_mode=preset_mode)

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set the fan mode."""
        if not self._status:
            return

        await self.async_set_device(fan_mode=fan_mode)
        # self.async_write_ha_state()

    async def async_set_humidity(self, humidity: int) -> None:
        """Set the humidity."""
        if not self._status:
            return

        await self.async_set_device(humidity=humidity)
        self.async_write_ha_state()

    async def async_turn_on(self) -> None:
        """Turn device on."""
        if not self._status:
            return

        await self.async_set_hvac_mode(hvac_mode=HVACMode.FAN_ONLY)

    async def async_turn_off(self) -> None:
        """Turn device off."""
        if not self._status:
            return

        await self.async_set_hvac_mode(hvac_mode=HVACMode.OFF)

    async def async_set_device(
        self,
        fan_mode: str | None = None,
        operation_mode: str | None = None,
        humidity: int | None = None,
    ) -> None:
        """Make changes to the device."""
        if not self._status:
            return

        changes: dict[str, Any] = {}
        if operation_mode:
            changes["operating_mode"] = OperatingMode[operation_mode]
        if fan_mode:
            changes["fan_speed"] = FAN_SPEED_HVAC_TO_AMBIENTIKA[fan_mode]
        if humidity:
            changes["humidity_level"] = HUMIDITY_INT_TO_LEVEL[humidity]
        # Automations and schedules run without a user.
        manual = self._context is not None and self._context.user_id is not None
        await self.coordinator.moisture.async_command(
            self._device, manual=manual, **changes
        )
