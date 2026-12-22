"""Select platform for ambientika: the sensitivity of the twilight sensor."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .client import Device, LightSensorLevel
from .const import DOMAIN
from .entity import AmbientikaCoordinatorEntity
from .hub import AmbientikaHub

# The app calls the highest level "high", the API "Medium".
OPTIONS = {
    "off": LightSensorLevel.Off,
    "low": LightSensorLevel.Low,
    "high": LightSensorLevel.Medium,
}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create the select for each device whose firmware has the setting."""
    hub: AmbientikaHub = hass.data[DOMAIN][entry.entry_id]
    added: set[str] = set()

    @callback
    def add_supported() -> None:
        """Add devices once they report a level; they may be offline at startup."""
        new = [
            device
            for device in hub.devices
            if device.serial_number not in added
            and hub.light_sensor_level(device.serial_number) in OPTIONS.values()
        ]
        added.update(device.serial_number for device in new)
        if new:
            async_add_entities(TwilightSensitivitySelect(hub, d) for d in new)

    add_supported()
    entry.async_on_unload(hub.async_add_listener(add_supported))


class TwilightSensitivitySelect(AmbientikaCoordinatorEntity, SelectEntity):
    """How dark it must be for the device to switch to its night speed."""

    _attr_has_entity_name = True
    _attr_translation_key = "light_sensor_level"
    _attr_icon = "mdi:brightness-5"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = list(OPTIONS)

    def __init__(self, coordinator: AmbientikaHub, device: Device) -> None:
        """Initialize the select."""
        super().__init__(coordinator, device)
        self._attr_unique_id = f"{device.serial_number}_light_sensor_level_select"

    @property
    def device_info(self):
        """Return information to link this entity with the correct device."""
        return {"identifiers": {(DOMAIN, self._device.serial_number)}}

    @property
    def current_option(self) -> str | None:
        """Return the level the device is set to."""
        level = self.coordinator.light_sensor_level(self._device.serial_number)
        return next((key for key, value in OPTIONS.items() if value == level), None)

    async def async_select_option(self, option: str) -> None:
        """Set the level, leaving mode, fan speed and humidity as they are."""
        await self.coordinator.async_command(
            self._device, light_sensor_level=OPTIONS[option]
        )
