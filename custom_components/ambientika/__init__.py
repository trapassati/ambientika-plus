"""Custom integration for Ambientika devices with Home Assistant.

For more details about this integration, please refer to
https://github.com/ambientika/HomeAssistant-integration-for-Ambientika
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady

from .api import AmbientikaApiClientAuthenticationError, AmbientikaApiClientError
from .const import DOMAIN
from .hub import AmbientikaHub
from .migration import async_migrate_unique_ids
from .panel import async_remove_panel, async_setup_panel

PLATFORMS: list[Platform] = [
    Platform.BUTTON,
    Platform.BINARY_SENSOR,
    Platform.CLIMATE,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


# TODO: can we reduce the frequency of api calls for bad devices?
# https://developers.home-assistant.io/docs/config_entries_index/#setting-up-an-entry
async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up this integration using UI."""
    hass.data.setdefault(DOMAIN, {})

    hub = AmbientikaHub(hass=hass, entry=entry)
    try:
        await hub.login()
    except AmbientikaApiClientAuthenticationError as err:
        raise ConfigEntryAuthFailed(err) from err
    except AmbientikaApiClientError as err:
        # Cloud down at startup: Home Assistant retries later by itself.
        raise ConfigEntryNotReady(err) from err
    async_migrate_unique_ids(hass, entry, hub.devices)
    hass.data[DOMAIN][entry.entry_id] = hub

    # https://developers.home-assistant.io/docs/integration_fetching_data#coordinated-single-api-poll-for-data-for-all-entities
    await hub.async_config_entry_first_refresh()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await async_setup_panel(hass)

    entry.async_on_unload(hub.async_add_listener(hub.moisture.async_schedule_check))
    hub.moisture.async_schedule_check()

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Handle removal of an entry."""
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        hub: AmbientikaHub = hass.data[DOMAIN].pop(entry.entry_id)
        hub.alerts.async_clear_all()
        if not hass.data[DOMAIN]:
            async_remove_panel(hass)
    return unloaded
