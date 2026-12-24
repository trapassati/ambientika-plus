"""Sidebar panel and websocket API for the Ambientika integration."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from .const import DOMAIN, LOGGER
from .hub import AmbientikaHub
from .moisture import CONF_OUTDOOR_HUMIDITY, CONF_OUTDOOR_TEMPERATURE

PANEL_URL_PATH = "ambientika"
PANEL_COMPONENT = "ambientika-panel"
STATIC_URL = "/ambientika_static"
FRONTEND_DIR = Path(__file__).parent / "frontend"

DATA_STATIC = f"{DOMAIN}_static_registered"
DATA_WS = f"{DOMAIN}_ws_registered"
DATA_CARD = f"{DOMAIN}_card_registered"

# Maps (entity domain, translation key) to the role the panel uses.
ENTITY_ROLES: dict[tuple[str, str | None], str] = {
    ("climate", "climate"): "climate",
    ("sensor", "temperature"): "temperature",
    ("sensor", "humidity"): "humidity",
    ("sensor", "air_quality"): "air_quality",
    ("sensor", "filter_status"): "filter_status",
    ("binary_sensor", "humidity_alarm"): "humidity_alarm",
    ("binary_sensor", "night_alarm"): "night_alarm",
    ("binary_sensor", "damp_air_protection"): "damp_air",
    ("button", "filter_reset"): "filter_reset",
    ("sensor", "filter_reset_status"): "filter_reset_status",
}


async def async_setup_panel(hass: HomeAssistant) -> None:
    """Serve the panel files, register the websocket API and add the panel."""
    # Imported here so the entity modules load without the frontend packages.
    from homeassistant.components import frontend, panel_custom  # noqa: PLC0415

    if not hass.data.get(DATA_STATIC):
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL, str(FRONTEND_DIR), cache_headers=False)]
        )
        hass.data[DATA_STATIC] = True

    if not hass.data.get(DATA_WS):
        websocket_api.async_register_command(hass, ws_devices)
        websocket_api.async_register_command(hass, ws_refresh)
        websocket_api.async_register_command(hass, ws_modes)
        hass.data[DATA_WS] = True

    integration = await async_get_integration(hass, DOMAIN)
    # The version busts the browser cache after an update.
    module_url = f"{STATIC_URL}/ambientika-panel.js?v={integration.version}"

    if not hass.data.get(DATA_CARD):
        # Load the module on every page so the dashboard card is available.
        frontend.add_extra_js_url(hass, module_url)
        hass.data[DATA_CARD] = True

    if PANEL_URL_PATH in hass.data.get(frontend.DATA_PANELS, {}):
        return

    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name=PANEL_COMPONENT,
        sidebar_title="Ambientika",
        sidebar_icon="mdi:air-filter",
        module_url=module_url,
        require_admin=False,
        config={},
    )
    LOGGER.debug("Ambientika panel registered")


@callback
def async_remove_panel(hass: HomeAssistant) -> None:
    """Remove the panel from the sidebar."""
    from homeassistant.components import frontend  # noqa: PLC0415

    frontend.async_remove_panel(hass, PANEL_URL_PATH, warn_if_unknown=False)


def _enum_name(value: Any) -> Any:
    """Return the name of an enum member, or the value unchanged."""
    return value.name if isinstance(value, Enum) else value


def _loaded_hubs(hass: HomeAssistant) -> list[AmbientikaHub]:
    """Return the hubs of all loaded config entries."""
    return list(hass.data.get(DOMAIN, {}).values())


@callback
def async_describe_devices(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Describe every Ambientika device for the panel."""
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)
    devices: list[dict[str, Any]] = []

    for hub in _loaded_hubs(hass):
        data = hub.data or {}
        device_ids = {
            identifier[1]: item.id
            for item in dr.async_entries_for_config_entry(
                device_registry, hub.config_entry.entry_id
            )
            for identifier in item.identifiers
            if identifier[0] == DOMAIN
        }
        for device in hub.devices:
            serial = device.serial_number
            entities: dict[str, str] = {}
            if device_id := device_ids.get(serial):
                for entry in er.async_entries_for_device(entity_registry, device_id):
                    role = ENTITY_ROLES.get((entry.domain, entry.translation_key))
                    if role and not entry.disabled_by:
                        entities[role] = entry.entity_id

            status = data.get(serial)
            last_seen = hub.last_seen.get(serial)
            filter_reset = hub.filter_reset.get(serial)
            devices.append(
                {
                    "serial_number": serial,
                    "device_id": device_id,
                    "entry_id": hub.config_entry.entry_id,
                    "name": device.name,
                    "house": getattr(device, "house_name", None),
                    "room": getattr(device, "room_name", None),
                    "role": device.role,
                    "zone_index": device.zone_index,
                    "available": status is not None,
                    "error": hub.device_error(serial),
                    "last_seen": last_seen.isoformat() if last_seen else None,
                    "filter_reset": filter_reset.isoformat() if filter_reset else None,
                    "filter_reset_state": hub.filter_reset_state.get(serial, "idle"),
                    "firmware": device.firmware,
                    "status": (
                        {key: _enum_name(value) for key, value in status.items()}
                        if status
                        else None
                    ),
                    "entities": entities,
                }
            )

    return devices


@callback
def _hub_info(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Describe the polling state of each account."""
    hubs = []
    for hub in _loaded_hubs(hass):
        last = hub.last_poll
        hubs.append(
            {
                "entry_id": hub.config_entry.entry_id,
                "title": hub.config_entry.title,
                "last_update_success": hub.last_update_success,
                "alerts": hub.alerts.active,
                "outdoor": {
                    "temperature": hub.config_entry.options.get(
                        CONF_OUTDOOR_TEMPERATURE
                    ),
                    "humidity": hub.config_entry.options.get(CONF_OUTDOOR_HUMIDITY),
                },
                "last_update": last.isoformat() if last else None,
                "update_interval": (
                    hub.update_interval.total_seconds() if hub.update_interval else None
                ),
            }
        )
    return hubs


@websocket_api.websocket_command({vol.Required("type"): "ambientika/devices"})
@callback
def ws_devices(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return all devices with their status and entities."""
    connection.send_result(
        msg["id"],
        {"devices": async_describe_devices(hass), "accounts": _hub_info(hass)},
    )


@websocket_api.websocket_command({vol.Required("type"): "ambientika/refresh"})
@websocket_api.async_response
async def ws_refresh(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Ask every account for fresh data right away."""
    for hub in _loaded_hubs(hass):
        await hub.async_refresh()
    connection.send_result(
        msg["id"],
        {"devices": async_describe_devices(hass), "accounts": _hub_info(hass)},
    )


def mode_periods(states: Iterable[State], start: datetime) -> list[dict[str, Any]]:
    """Reduce the recorded states of a climate entity to the changes of mode.

    `mode` is None while the device was unavailable. The states carry every new
    temperature and humidity too, far too many to send to a browser.
    """
    periods: list[dict[str, Any]] = []
    for state in states:
        if state.state in ("unavailable", "unknown"):
            mode = fan = None
        else:
            mode = state.attributes.get("preset_mode")
            fan = state.attributes.get("fan_mode") if mode != "Off" else None
        if periods and (periods[-1]["mode"], periods[-1]["fan"]) == (mode, fan):
            continue
        periods.append(
            {
                "start": max(state.last_updated, start).timestamp(),
                "mode": mode,
                "fan": fan,
            }
        )
    return periods


@websocket_api.websocket_command(
    {
        vol.Required("type"): "ambientika/modes",
        vol.Required("entity_id"): str,
        vol.Required("start_time"): str,
        vol.Required("end_time"): str,
    }
)
@websocket_api.async_response
async def ws_modes(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return when the mode or fan speed of a device changed."""
    entity_id = msg["entity_id"]
    start = dt_util.parse_datetime(msg["start_time"])
    end = dt_util.parse_datetime(msg["end_time"])
    entry = er.async_get(hass).async_get(entity_id)
    if (
        start is None
        or end is None
        or entry is None
        or (entry.platform, entry.domain) != (DOMAIN, "climate")
    ):
        connection.send_error(
            msg["id"], websocket_api.ERR_INVALID_FORMAT, "Invalid entity or time"
        )
        return
    if not connection.user.permissions.check_entity(entity_id, POLICY_READ):
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Unauthorized")
        return
    if "recorder" not in hass.config.components:
        connection.send_result(msg["id"], {"periods": []})
        return

    # Imported here: Home Assistant can run without the recorder.
    from homeassistant.components.recorder import (  # noqa: PLC0415
        get_instance,
        history,
    )

    def read() -> list[dict[str, Any]]:
        states = history.get_significant_states(hass, start, end, [entity_id])
        return mode_periods(states.get(entity_id, []), start)

    periods = await get_instance(hass).async_add_executor_job(read)
    connection.send_result(msg["id"], {"periods": periods})
