"""Move entities from unique IDs with the device name to the serial number.

Up to 1.6 most unique IDs contained the name the device has in the Ambientika
app: renaming it there created every entity a second time, and two devices with
the same name shared their IDs. The new IDs are the ones of the manufacturer's
integration (ambientika-eu/HomeAssistant-integration-for-Ambientika), and the
approach follows its migration.py. Entity IDs, names and history do not change.
"""

from __future__ import annotations

from collections.abc import Iterable

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .client import Device
from .const import DOMAIN, LOGGER

# Entities whose unique ID used to contain the name, by entity domain.
MOVED_KEYS: dict[str, tuple[str, ...]] = {
    "binary_sensor": ("humidity_alarm", "night_alarm"),
    "button": ("filter_reset",),
    "climate": ("climate",),
    "sensor": ("temperature", "humidity", "air_quality", "filter_status"),
}


def _old_unique_id(device: Device, key: str) -> str:
    if key == "climate":
        return f"climate_{device.name}_{device.serial_number}"
    return f"{device.name}_{key}"


def _is_old_unique_id(unique_id: str, serial: str, key: str) -> bool:
    """Return whether an ID has the old form, under any name of the device."""
    if key == "climate":
        return unique_id.startswith("climate_") and unique_id.endswith(f"_{serial}")
    return unique_id.endswith(f"_{key}")


@callback
def async_migrate_unique_ids(
    hass: HomeAssistant, entry: ConfigEntry, devices: Iterable[Device]
) -> None:
    """Move the registry entries of every device. Does nothing once moved."""
    registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    devices = list(devices)
    device_ids = {
        identifier[1]: item.id
        for item in dr.async_entries_for_config_entry(device_registry, entry.entry_id)
        for identifier in item.identifiers
        if identifier[0] == DOMAIN
    }
    names = [device.name for device in devices]
    new_ids = {
        f"{device.serial_number}_{key}"
        for device in devices
        for keys in MOVED_KEYS.values()
        for key in keys
    }

    for device in devices:
        serial = device.serial_number
        registered = (
            er.async_entries_for_device(
                registry, device_ids[serial], include_disabled_entities=True
            )
            if serial in device_ids
            else []
        )
        for domain, keys in MOVED_KEYS.items():
            for key in keys:
                new_id = f"{serial}_{key}"
                if registry.async_get_entity_id(domain, DOMAIN, new_id):
                    continue
                old_id = _old_unique_id(device, key)
                found = [
                    item
                    for item in registered
                    if item.platform == DOMAIN
                    and item.config_entry_id == entry.entry_id
                    and item.domain == domain
                    and item.unique_id not in new_ids
                    and _is_old_unique_id(item.unique_id, serial, key)
                ]
                if found:
                    # After a rename in the app there can be one entry per name:
                    # keep the one in use, else the newest.
                    entity_id = max(
                        found,
                        key=lambda item: (
                            item.unique_id == old_id,  # noqa: B023
                            item.created_at,
                        ),
                    ).entity_id
                elif key == "climate" or names.count(device.name) == 1:
                    entity_id = _restore_deleted(registry, entry, domain, old_id)
                else:
                    entity_id = None
                if entity_id is None:
                    continue
                try:
                    registry.async_update_entity(entity_id, new_unique_id=new_id)
                except ValueError as err:
                    LOGGER.warning(
                        "Could not move %s to its new ID: %s", entity_id, err
                    )


@callback
def _restore_deleted(
    registry: er.EntityRegistry, entry: ConfigEntry, domain: str, old_id: str
) -> str | None:
    """Bring back an entity deleted together with an earlier setup.

    Home Assistant remembers deleted entities for 30 days and restores them by
    unique ID. The Marketplace deletes the setup when switching repository, so
    entities with the old ID would otherwise come back as new ones.
    """
    deleted = getattr(registry, "deleted_entities", {}).get((domain, DOMAIN, old_id))
    if deleted is None:
        return None
    return registry.async_get_or_create(
        domain,
        DOMAIN,
        old_id,
        config_entry=entry,
        suggested_object_id=deleted.entity_id.partition(".")[2],
    ).entity_id
