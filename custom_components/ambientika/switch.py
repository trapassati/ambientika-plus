"""Switch platform for ambientika: the damp air protection of each device."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .client import Device
from .const import DOMAIN
from .entity import AmbientikaCoordinatorEntity, async_add_when_protected
from .hub import AmbientikaHub


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create the switch once an outdoor source is set in the options."""
    hub: AmbientikaHub = hass.data[DOMAIN][entry.entry_id]
    async_add_when_protected(hub, entry, async_add_entities, DampAirProtectionSwitch)


class DampAirProtectionSwitch(AmbientikaCoordinatorEntity, SwitchEntity):
    """Whether the device is held back while the outdoor air is damper."""

    _attr_has_entity_name = True
    _attr_translation_key = "damp_air_protection"
    _attr_icon = "mdi:water-off"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: AmbientikaHub, device: Device) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, device)
        self._attr_unique_id = f"{device.serial_number}_damp_air_protection"

    @property
    def device_info(self):
        """Return information to link this entity with the correct device."""
        return {"identifiers": {(DOMAIN, self._device.serial_number)}}

    @property
    def available(self) -> bool:
        """Stay available while the device is offline: the setting is kept here."""
        return (
            CoordinatorEntity.available.fget(self)
            and self.coordinator.moisture.configured
        )

    @property
    def is_on(self) -> bool:
        """Return whether the protection is on for this device."""
        return self.coordinator.moisture.is_enabled(self._device.serial_number)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Switch the protection on, also after a manual override."""
        await self.coordinator.moisture.async_set_enabled(self._device, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch the protection off and let the device ventilate again."""
        await self.coordinator.moisture.async_set_enabled(self._device, False)
