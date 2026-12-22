"""Sensor platform for ambientika.

References:
 - https://github.com/ludeeus/integration_blueprint/blob/main/custom_components/integration_blueprint/sensor.py
 - https://github.com/home-assistant/example-custom-config/blob/master/custom_components/detailed_hello_world_push/sensor.py
  https://github.com/DeebotUniverse/Deebot-4-Home-Assistant/blob/dev/custom_components/deebot/sensor.py

"""

from __future__ import annotations

from .client import Device

from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.components.sensor import SensorEntity
from homeassistant.components.sensor.const import SensorDeviceClass, SensorStateClass
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, AirQuality, FilterStatus
from .entity import AmbientikaCoordinatorEntity, device_info
from .hub import AmbientikaHub, FilterResetState


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create the `sensor` entities for each device."""
    hub: AmbientikaHub = hass.data[DOMAIN][entry.entry_id]

    # TODO: this could be simplified with ENTITY_DESCTIPTIONS, but requires event subscription
    # https://github.com/DeebotUniverse/Deebot-4-Home-Assistant/blob/dev/custom_components/deebot/sensor.py#L79
    async_add_entities(TemperatureSensor(hub, device) for device in hub.devices)
    async_add_entities(HumiditySensor(hub, device) for device in hub.devices)
    async_add_entities(
        AverageSensor(hub, device, key)
        for device in hub.devices
        for key in ("temperature", "humidity")
    )
    async_add_entities(AirQualitySensor(hub, device) for device in hub.devices)
    async_add_entities(FilterStatusSensor(hub, device) for device in hub.devices)
    async_add_entities(FilterResetSensor(hub, device) for device in hub.devices)
    async_add_entities(FilterResetStatusSensor(hub, device) for device in hub.devices)
    async_add_entities(LastUpdateSensor(hub, device) for device in hub.devices)


class SensorBase(AmbientikaCoordinatorEntity, SensorEntity):
    """Base representation of an Ambientika Sensor."""

    # TODO:
    # should_poll = False

    def __init__(self, coordinator: AmbientikaHub, device: Device) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device)

    @property
    def device_info(self):
        """Return information to link this entity with the correct device."""
        return device_info(self._device)


class TemperatureSensor(SensorBase):
    """Sensor for the room temperature."""

    _attr_has_entity_name = True
    _attr_translation_key = "temperature"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    def __init__(self, coordinator: AmbientikaHub, device: Device) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device)
        self._attr_unique_id = f"{self._device.serial_number}_temperature"

    @property
    def native_value(self):
        """State of the sensor."""
        if self._status:
            return self._status["temperature"]


class HumiditySensor(SensorBase):
    """Sensor for the room humidity."""

    _attr_has_entity_name = True
    _attr_translation_key = "humidity"
    _attr_device_class = SensorDeviceClass.HUMIDITY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE

    def __init__(self, coordinator: AmbientikaHub, device: Device) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device)
        self._attr_unique_id = f"{self._device.serial_number}_humidity"

    @property
    def native_value(self):
        """State of the sensor."""
        if self._status:
            return self._status["humidity"]


class AverageSensor(SensorBase):
    """Temperature or humidity averaged over the last 30 minutes."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: AmbientikaHub, device: Device, key: str) -> None:
        """Initialize the sensor for "temperature" or "humidity"."""
        super().__init__(coordinator, device)
        self._key = key
        self._attr_translation_key = f"{key}_avg"
        self._attr_unique_id = f"{device.serial_number}_{key}_avg"
        if key == "temperature":
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
            self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
        else:
            self._attr_device_class = SensorDeviceClass.HUMIDITY
            self._attr_native_unit_of_measurement = PERCENTAGE

    @property
    def native_value(self) -> float | None:
        """Return the average, unknown for the first minutes after a start."""
        return self.coordinator.average(self._device.serial_number, self._key)


class AirQualitySensor(SensorBase):
    """Sensor for the Air Quality status."""

    _attr_has_entity_name = True
    _attr_translation_key = "air_quality"
    _attr_icon = "mdi:air-purifier"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [quality.value for quality in AirQuality]

    def __init__(self, coordinator: AmbientikaHub, device: Device) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device)
        self._attr_unique_id = f"{self._device.serial_number}_air_quality"

    @property
    def native_value(self):
        """State of the sensor."""
        if self._status:
            quality = AirQuality.__members__.get(self._status["air_quality"] or "")
            return quality.value if quality else None


class FilterStatusSensor(SensorBase):
    """Sensor for the Filter Status."""

    _attr_has_entity_name = True
    _attr_translation_key = "filter_status"
    _attr_icon = "mdi:air-filter"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [status.value for status in FilterStatus]

    def __init__(self, coordinator: AmbientikaHub, device: Device) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device)
        self._attr_unique_id = f"{self._device.serial_number}_filter_status"

    @property
    def native_value(self):
        """State of the sensor."""
        if self._status:
            status = FilterStatus.__members__.get(self._status["filters_status"] or "")
            return status.value if status else None


class _TimestampSensor(SensorBase):
    """A timestamp kept by the hub, readable while the device is offline."""

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator: AmbientikaHub, device: Device) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device)
        self._attr_unique_id = f"{device.serial_number}_{self._attr_translation_key}"

    @property
    def available(self) -> bool:
        """Follow the cloud connection only, not the device status."""
        return CoordinatorEntity.available.fget(self)


class FilterResetSensor(_TimestampSensor):
    """When the filter was last cleaned (reset), as far as Home Assistant knows."""

    _attr_translation_key = "filter_reset"
    _attr_icon = "mdi:air-filter"

    @property
    def native_value(self):
        """Return the time of the last filter reset."""
        return self.coordinator.filter_reset.get(self._device.serial_number)


class FilterResetStatusSensor(SensorBase):
    """Whether the device carried out the last filter reset."""

    _attr_has_entity_name = True
    _attr_translation_key = "filter_reset_status"
    _attr_icon = "mdi:air-filter"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_options = [state.value for state in FilterResetState]

    def __init__(self, coordinator: AmbientikaHub, device: Device) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device)
        self._attr_unique_id = f"{device.serial_number}_filter_reset_status"

    @property
    def available(self) -> bool:
        """Follow the cloud connection only, not the device status."""
        return CoordinatorEntity.available.fget(self)

    @property
    def native_value(self) -> str:
        """Return the state of the last reset since Home Assistant started."""
        return self.coordinator.filter_reset_state.get(
            self._device.serial_number, FilterResetState.IDLE
        ).value


class LastUpdateSensor(_TimestampSensor):
    """When the device last sent its status to the cloud."""

    _attr_translation_key = "last_update"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self):
        """Return the time of the last status received.

        While the device is online it moves in 5-minute steps, to keep the
        recorder from storing a new state at every poll.
        """
        seen = self.coordinator.last_seen.get(self._device.serial_number)
        if seen is None or self._status is None:
            return seen
        return seen.replace(
            minute=seen.minute - seen.minute % 5, second=0, microsecond=0
        )
