"""Repair flows for Ambientika alerts."""

from __future__ import annotations

from typing import Any

from homeassistant import data_entry_flow
from homeassistant.components.repairs import ConfirmRepairFlow, RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN


class FilterResetRepairFlow(RepairsFlow):
    """Reset the filter counter once the user has cleaned the filter."""

    def __init__(self, data: dict[str, Any]) -> None:
        """Keep the device the issue is about."""
        self._data = data

    async def async_step_init(
        self, user_input: dict[str, str] | None = None
    ) -> data_entry_flow.FlowResult:
        """Start the flow."""
        return await self.async_step_confirm()

    async def async_step_confirm(
        self, user_input: dict[str, str] | None = None
    ) -> data_entry_flow.FlowResult:
        """Ask for confirmation, then reset the filter."""
        if user_input is not None:
            hub = self.hass.data.get(DOMAIN, {}).get(self._data.get("entry_id"))
            if hub is None:
                return self.async_abort(reason="not_loaded")
            try:
                await hub.async_reset_filter(self._data["serial_number"])
            except HomeAssistantError as error:
                if error.translation_key == "filter_reset_unconfirmed":
                    return self.async_abort(
                        reason="reset_unconfirmed",
                        description_placeholders={
                            "device": self._data.get("device", "")
                        },
                    )
                return self.async_abort(reason="reset_failed")
            return self.async_create_entry(data={})

        return self.async_show_form(
            step_id="confirm",
            description_placeholders={"device": self._data.get("device", "")},
        )


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None
) -> RepairsFlow:
    """Create the flow that fixes an issue."""
    if issue_id.startswith("filter_") and data:
        return FilterResetRepairFlow(data)
    return ConfirmRepairFlow()
