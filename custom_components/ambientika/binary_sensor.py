"""Binary sensor platform for ambientika."""

from __future__ import annotations

from .client import Device

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, LOGGER
from .entity import AmbientikaCoordinatorEntity, async_add_when_protected
from .hub import AmbientikaHub


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create the `binary_sensor` entities for each device."""
    hub: AmbientikaHub = hass.data[DOMAIN][entry.entry_id]

    # TODO: this could be simplified with ENTITY_DESCTIPTIONS, but requires event subscription
    # https://github.com/DeebotUniverse/Deebot-4-Home-Assistant/blob/dev/custom_components/deebot/sensor.py#L79
    async_add_entities(HumidityAlarmBinarySensor(hub, device) for device in hub.devices)
    async_add_entities(NightAlarmBinarySensor(hub, device) for device in hub.devices)
    async_add_entities(ConnectivityBinarySensor(hub, device) for device in hub.devices)
    async_add_when_protected(hub, entry, async_add_entities, DampAirBinarySensor)


class BinarySensorBase(AmbientikaCoordinatorEntity, BinarySensorEntity):
    """Base representation of an Ambientika Sensor."""

    # TODO:
    # should_poll = False

    def __init__(self, coordinator: AmbientikaHub, device: Device) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device)

    @property
    def device_info(self):
        # TODO: move this to a common base class shared with climate.py
        """Return information to link this entity with the correct device."""
        return {
            "identifiers": {(DOMAIN, self._device.serial_number)},
            "name": self._device.name,
            "manufacturer": "SUEDWIND",
            "model": "Ambientika",
            "serial_number": self._device.serial_number,
        }


class HumidityAlarmBinarySensor(BinarySensorBase):
    """Humidity Alarm Binary Sensor."""

    _attr_has_entity_name = True
    _attr_translation_key = "humidity_alarm"
    _attr_icon = "mdi:alarm-light"

    def __init__(self, coordinator: AmbientikaHub, device: Device) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device)
        self._attr_unique_id = f"{self._device.serial_number}_humidity_alarm"
        LOGGER.debug(f"Creating AmbientikaBinarySensor: {self._device.name}")

    @property
    def is_on(self) -> bool | None:
        """Return true if the binary_sensor is on."""
        if self._status:
            return self._status["humidity_alarm"] is True


class NightAlarmBinarySensor(BinarySensorBase):
    """Twilight sensor: on when the device detects night."""

    _attr_has_entity_name = True
    _attr_translation_key = "night_alarm"

    @property
    def icon(self) -> str:
        """Return a moon at night and a sun during the day."""
        return "mdi:weather-night" if self.is_on else "mdi:weather-sunny"

    def __init__(self, coordinator: AmbientikaHub, device: Device) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device)
        self._attr_unique_id = f"{self._device.serial_number}_night_alarm"
        LOGGER.debug(f"Creating AmbientikaBinarySensor: {self._device.name}")

    @property
    def is_on(self) -> bool | None:
        """Return true if the binary_sensor is on."""
        if self._status:
            return self._status["night_alarm"] is True


class ConnectivityBinarySensor(BinarySensorBase):
    """On while the cloud has a recent status for the device."""

    _attr_has_entity_name = True
    _attr_translation_key = "connectivity"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: AmbientikaHub, device: Device) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device)
        self._attr_unique_id = f"{self._device.serial_number}_connectivity"

    @property
    def available(self) -> bool:
        """Stay available while the device is offline: that is what it shows."""
        return CoordinatorEntity.available.fget(self)

    @property
    def is_on(self) -> bool:
        """Return true when the device is online."""
        return self._status is not None

    @property
    def extra_state_attributes(self) -> dict[str, str | None]:
        """Say why the device is offline, if the cloud gave a reason."""
        return {"error": self.coordinator.device_error(self._device.serial_number)}


class DampAirBinarySensor(BinarySensorBase):
    """On while the device is held back because the outdoor air is damper."""

    _attr_has_entity_name = True
    _attr_translation_key = "damp_air_protection"
    _attr_icon = "mdi:water-off"
    # They move all the time; the temperature and humidity are recorded already.
    _unrecorded_attributes = frozenset({"indoor_water", "outdoor_water"})

    def __init__(self, coordinator: AmbientikaHub, device: Device) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device)
        self._attr_unique_id = f"{self._device.serial_number}_damp_air_active"

    @property
    def is_on(self) -> bool:
        """Return true while the protection holds the device back."""
        return self.coordinator.moisture.is_active(self._device.serial_number)

    @property
    def extra_state_attributes(self) -> dict[str, float | bool | None]:
        """Return the g/m³ of water on both sides, at room temperature."""
        moisture = self.coordinator.moisture
        serial = self._device.serial_number
        indoor, outdoor = moisture.levels.get(serial, (None, None))
        return {
            "indoor_water": indoor,
            "outdoor_water": outdoor,
            "overridden": moisture.is_overridden(serial),
        }
