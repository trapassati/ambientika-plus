"""Shared entity support for Ambientika devices."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .client import Device, DeviceStatus

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .hub import AmbientikaHub, firmware_version


def device_info(device: Any) -> DeviceInfo:
    """Return the information that links an entity with its device."""
    return DeviceInfo(
        identifiers={(DOMAIN, device.serial_number)},
        name=device.name,
        manufacturer="SUEDWIND",
        model="Ambientika",
        serial_number=device.serial_number,
        sw_version=firmware_version(device),
    )


class AmbientikaCoordinatorEntity(CoordinatorEntity[AmbientikaHub]):
    """Base entity backed by the shared Ambientika coordinator status."""

    def __init__(self, coordinator: AmbientikaHub, device: Device) -> None:
        """Initialize an entity for an Ambientika device."""
        super().__init__(coordinator)
        self._device = device

    @property
    def device_status(self) -> DeviceStatus | None:
        """Return the latest shared status for this device."""
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.get(self._device.serial_number)

    @property
    def _status(self) -> DeviceStatus | None:
        """Provide the shared status to existing entity properties."""
        return self.device_status

    @property
    def available(self) -> bool:
        """Return whether the coordinator and this device status are available."""
        return super().available and self.device_status is not None


def async_add_when_protected(
    hub: AmbientikaHub,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
    factory: Callable[[AmbientikaHub, Device], AmbientikaCoordinatorEntity],
) -> None:
    """Add an entity of the damp air protection for each device it covers.

    The options can name an outdoor source at any time, and a device may be
    offline at startup.
    """
    added: set[str] = set()

    @callback
    def add_covered() -> None:
        if not hub.moisture.configured:
            return
        new = [
            device
            for device in hub.devices
            if device.serial_number not in added and hub.moisture.supports(device)
        ]
        added.update(device.serial_number for device in new)
        if new:
            async_add_entities(factory(hub, device) for device in new)

    add_covered()
    entry.async_on_unload(hub.async_add_listener(add_covered))
