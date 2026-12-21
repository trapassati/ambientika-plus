"""Login and device discovery for an Ambientika account."""

from __future__ import annotations

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import AmbientikaClient, AuthenticationError, CloudError, Device
from .const import DEFAULT_HOST, LOGGER


class AmbientikaApiClientError(Exception):
    """Exception to indicate a general API error."""


class AmbientikaApiClientAuthenticationError(AmbientikaApiClientError):
    """Exception to indicate an authentication error."""


class AmbientikaApiClient:
    """Log in to an account and list its devices."""

    def __init__(self, hass: HomeAssistant, username: str, password: str) -> None:
        """Create the client on Home Assistant's shared HTTP session."""
        self.client = AmbientikaClient(
            async_get_clientsession(hass), username, password, DEFAULT_HOST
        )

    async def async_get_data(self) -> list[Device]:
        """Log in and return all devices, with their house and room names."""
        try:
            LOGGER.debug("Authenticating with Ambientika API.")
            await self.client.login()
            LOGGER.debug("Fetching devices.")
            return await self.client.devices()
        except AuthenticationError as exception:
            raise AmbientikaApiClientAuthenticationError(str(exception)) from exception
        except (CloudError, aiohttp.ClientError, TimeoutError) as exception:
            raise AmbientikaApiClientError(str(exception)) from exception
