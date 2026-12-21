"""Configuration flow.

This will prompt the user for input when adding the intergation.
https://developers.home-assistant.io/docs/config_entries_config_flow_handler
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector

from .api import (
    AmbientikaApiClient,
    AmbientikaApiClientAuthenticationError,
    AmbientikaApiClientError,
)
from .const import DOMAIN, LOGGER


class AmbientikaFlowHandler(config_entries.ConfigFlow, domain=DOMAIN):
    """Config Flow Class."""

    VERSION = 1

    async def async_step_user(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """Handle a flow initialized by the user."""
        errors = {}

        if user_input is not None:
            try:
                devices = await _test_pairing(
                    self.hass, user_input[CONF_USERNAME], user_input[CONF_PASSWORD]
                )
            except AmbientikaApiClientAuthenticationError as exception:
                LOGGER.warning(exception)
                errors["base"] = "auth"
            except AmbientikaApiClientError as exception:
                LOGGER.exception(exception)
                errors["base"] = "unknown"
            except Exception as exception:  # pylint: disable=broad-except
                LOGGER.exception(exception)
                errors["base"] = "unknown"

            if not errors:
                if len(devices) == 0:
                    return self.async_abort(reason="no_supported_devices_found")

                return self.async_create_entry(
                    title=user_input[CONF_USERNAME],
                    data=user_input,
                )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_USERNAME,
                        default=(user_input or {}).get(CONF_USERNAME, vol.UNDEFINED),
                    ): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.TEXT
                        ),
                    ),
                    vol.Required(CONF_PASSWORD): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD
                        ),
                    ),
                }
            ),
            errors=errors,
            description_placeholders={
                "documentation_url": "https://github.com/trapassati/ambientika-plus"
            },
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> FlowResult:
        """Ask for the password again when Ambientika refuses it."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict | None = None
    ) -> FlowResult:
        """Check the new password and reload the integration."""
        entry = self._get_reauth_entry()
        username = entry.data[CONF_USERNAME]
        errors = {}

        if user_input is not None:
            try:
                await _test_pairing(self.hass, username, user_input[CONF_PASSWORD])
            except AmbientikaApiClientAuthenticationError:
                errors["base"] = "auth"
            except AmbientikaApiClientError:
                errors["base"] = "connection"
            except Exception as exception:  # pylint: disable=broad-except
                LOGGER.exception(exception)
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PASSWORD): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD
                        ),
                    ),
                }
            ),
            errors=errors,
            description_placeholders={"username": username},
        )


async def _test_pairing(hass, username, password) -> list:
    client = AmbientikaApiClient(hass, username, password)
    return await client.async_get_data()
