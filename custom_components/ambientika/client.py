"""Client for the Ambientika cloud API.

It replaces the `ambientika_py` library (0.0.5/0.0.6), which opens a new HTTP
session for every request, never renews its token, and fails on any field
the cloud leaves out. The interface stays close to the library's so the rest of
the integration reads the same: devices with `status()`, `change_mode()` and
`reset_filter()`, returning `Success` or `Failure` from `returns`.

API reference: https://app.ambientika.eu:4521/swagger/index.html
"""

from __future__ import annotations

import asyncio
from enum import IntEnum
from typing import Any, TypedDict

import aiohttp
from returns.result import Failure, Result, Success

from .const import DEFAULT_HOST, LOGGER

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)


class HttpError(TypedDict):
    """An HTTP error returned by the API."""

    status_code: int
    data: Any


class OperatingMode(IntEnum):
    """The operating mode of the device."""

    Smart = 0
    Auto = 1
    ManualHeatRecovery = 2
    Night = 3
    AwayHome = 4
    Surveillance = 5
    TimedExpulsion = 6
    Expulsion = 7
    Intake = 8
    MasterSlaveFlow = 9
    SlaveMasterFlow = 10
    Off = 11


class FanSpeed(IntEnum):
    """The fan speed of the device.

    Night and Turbo are chosen by the device itself, for example in Smart mode.
    They are only reported: the cloud does not accept them in a command.
    """

    Low = 0
    Medium = 1
    High = 2
    Night = 3
    Turbo = 4


SETTABLE_FAN_SPEEDS = (FanSpeed.Low, FanSpeed.Medium, FanSpeed.High)


class HumidityLevel(IntEnum):
    """The humidity level targeted by the device."""

    Dry = 0
    Normal = 1
    Moist = 2


class LightSensorLevel(IntEnum):
    """The sensitivity of the twilight sensor (newer firmware only)."""

    NotAvailable = 0
    Off = 1
    Low = 2
    Medium = 3


class Firmware(TypedDict):
    """The firmware versions of a device, None where the cloud has none."""

    controller: str | None
    radio: str | None
    radio_at: str | None


class DeviceStatus(TypedDict, total=False):
    """A status packet published by the device. Any field can be None."""

    operating_mode: OperatingMode | None
    fan_speed: FanSpeed | None
    humidity_level: HumidityLevel | None
    light_sensor_level: LightSensorLevel | None
    temperature: int | None
    humidity: int | None
    air_quality: str | None
    humidity_alarm: bool | None
    filters_status: str | None
    night_alarm: bool | None
    device_role: str | None
    last_operating_mode: OperatingMode | None
    packet_type: str | None
    device_type: str | None
    device_serial_number: str | None


class AuthenticationError(Exception):
    """The cloud refused the username or password."""


class CloudError(Exception):
    """The cloud could not be reached or answered with an error."""


def _enum(cls: type[IntEnum], value: Any) -> Any:
    """Return the enum member for a name or number, or None if unknown."""
    if value is None:
        return None
    if isinstance(value, str):
        member = cls.__members__.get(value)
        if member is not None:
            return member
        if not value.isdigit():
            LOGGER.debug("Unknown %s value from the cloud: %s", cls.__name__, value)
            return None
        value = int(value)
    try:
        return cls(value)
    except ValueError:
        LOGGER.debug("Unknown %s value from the cloud: %s", cls.__name__, value)
        return None


def parse_status(data: dict[str, Any]) -> DeviceStatus:
    """Turn the cloud's status packet into a DeviceStatus, tolerating gaps."""
    return {
        "operating_mode": _enum(OperatingMode, data.get("operatingMode")),
        "fan_speed": _enum(FanSpeed, data.get("fanSpeed")),
        "humidity_level": _enum(HumidityLevel, data.get("humidityLevel")),
        "light_sensor_level": _enum(LightSensorLevel, data.get("lightSensorLevel")),
        "temperature": data.get("temperature"),
        "humidity": data.get("humidity"),
        "air_quality": data.get("airQuality"),
        "humidity_alarm": data.get("humidityAlarm"),
        "filters_status": data.get("filtersStatus"),
        "night_alarm": data.get("nightAlarm"),
        "device_role": data.get("deviceRole"),
        "last_operating_mode": _enum(OperatingMode, data.get("lastOperatingMode")),
        "packet_type": data.get("packetType"),
        "device_type": data.get("deviceType"),
        "device_serial_number": data.get("deviceSerialNumber"),
    }


def parse_firmware(*sources: dict[str, Any]) -> Firmware:
    """Read the firmware versions, each from the first source that has it."""

    def first(key: str) -> str | None:
        for source in sources:
            if (value := source.get(key)) not in (None, ""):
                return str(value)
        return None

    return {
        "controller": first("microFwVersion"),
        "radio": first("radioFwVersion"),
        "radio_at": first("radioAtCommandsFwVersion"),
    }


def _devices_by_serial(data: Any) -> dict[str, dict[str, Any]]:
    """Return every device nested in the house list (zones, rooms, or direct)."""
    if isinstance(data, list):
        children = data
    elif isinstance(data, dict):
        if data.get("serialNumber"):
            return {data["serialNumber"]: data}
        children = list(data.values())
    else:
        return {}
    found: dict[str, dict[str, Any]] = {}
    for child in children:
        found |= _devices_by_serial(child)
    return found


async def _body(response: aiohttp.ClientResponse) -> Any:
    if response.content_length == 0:
        return None
    if response.content_type.lower() == "application/json":
        return await response.json()
    return await response.text()


class AmbientikaClient:
    """An Ambientika account, logged in on demand."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        username: str,
        password: str,
        host: str = DEFAULT_HOST,
    ) -> None:
        """Initialize the client; nothing is sent until the first request."""
        self._session = session
        self._username = username
        self._password = password
        self.host = host
        self.token: str | None = None
        self._login_lock = asyncio.Lock()

    async def login(self) -> None:
        """Get a new token. Raises AuthenticationError or CloudError."""
        try:
            async with self._session.post(
                f"{self.host}/users/authenticate",
                json={"username": self._username, "password": self._password},
                timeout=REQUEST_TIMEOUT,
            ) as response:
                data = await _body(response)
                status = response.status
        except (aiohttp.ClientError, TimeoutError) as err:
            raise CloudError(f"Ambientika cloud not reachable: {err}") from err

        if status in (400, 401, 403):
            raise AuthenticationError("Ambientika refused the username or password")
        if status != 200 or not isinstance(data, dict) or "jwtToken" not in data:
            raise CloudError(f"Ambientika login failed with HTTP {status}")
        self.token = data["jwtToken"]

    async def _renew(self, rejected: str | None) -> None:
        """Log in again, unless another request already did."""
        async with self._login_lock:
            if self.token == rejected:
                LOGGER.debug("Ambientika token rejected, logging in again")
                await self.login()

    async def request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> Result[Any, HttpError]:
        """Call the API, logging in again once if the token was rejected.

        Network errors raise aiohttp.ClientError or TimeoutError. A failed new
        login raises AuthenticationError.
        """
        if self.token is None:
            await self._renew(None)

        for attempt in range(2):
            token = self.token
            async with self._session.request(
                method,
                f"{self.host}/{path}",
                headers={"Authorization": f"Bearer {token}"},
                params=params,
                json=body,
                timeout=REQUEST_TIMEOUT,
            ) as response:
                data = await _body(response)
                status = response.status
            if status == 200:
                return Success(data)
            if status == 401 and attempt == 0:
                await self._renew(token)
                continue
            return Failure({"status_code": status, "data": data})
        raise AssertionError("unreachable")

    async def get(self, path: str, params: dict[str, Any] | None = None):
        """GET an API endpoint."""
        return await self.request("GET", path, params=params)

    async def post(self, path: str, body: dict[str, Any]):
        """POST to an API endpoint."""
        return await self.request("POST", path, body=body)

    async def devices(self) -> list[Device]:
        """Return every device of every house, with its house and room names."""
        houses = await self.get("house/houses-info")
        if isinstance(houses, Failure):
            raise CloudError(f"Could not list the houses: {houses.failure()}")

        devices: list[Device] = []
        for summary in houses.unwrap() or []:
            house = await self.get(
                "house/house-complete-info", {"houseId": summary["houseId"]}
            )
            if isinstance(house, Failure):
                LOGGER.warning(
                    "Could not read Ambientika house %s: %s",
                    summary.get("houseId"),
                    house.failure(),
                )
                continue
            info = house.unwrap()
            # Some fields, such as the firmware, may only be in the house list.
            listed = _devices_by_serial(summary)
            for room in info.get("rooms") or []:
                for data in room.get("devices") or []:
                    devices.append(
                        Device(
                            data,
                            self,
                            house_name=info.get("name"),
                            room_name=room.get("name"),
                            listed=listed.get(data["serialNumber"]),
                        )
                    )
        return devices


class Device:
    """An Ambientika device."""

    def __init__(
        self,
        data: dict[str, Any],
        api: AmbientikaClient,
        house_name: str | None = None,
        room_name: str | None = None,
        listed: dict[str, Any] | None = None,
    ) -> None:
        """Initialize a device from the house information.

        `listed` is the same device in the list of houses.
        """
        self.api = api
        self.id = data.get("id")
        self.device_type = data.get("deviceType")
        self.serial_number: str = data["serialNumber"]
        self.name: str = data.get("name") or self.serial_number
        self.role = data.get("role")
        self.zone_index = data.get("zoneIndex")
        self.installation = data.get("installation")
        self.room_id = data.get("roomId")
        self.house_name = house_name
        self.room_name = room_name
        self.firmware = parse_firmware(data, listed or {})

    async def status(self) -> Result[DeviceStatus, HttpError]:
        """Read the latest status packet of the device."""
        result = await self.api.get(
            "device/device-status", {"deviceSerialNumber": self.serial_number}
        )
        if isinstance(result, Failure):
            return result
        data = result.unwrap()
        if not isinstance(data, dict):
            return Failure({"status_code": 200, "data": data})
        return Success(parse_status(data))

    async def change_mode(self, mode: dict[str, Any]) -> Result[Any, HttpError]:
        """Set mode, fan speed and humidity (and twilight sensor if known)."""
        body = {
            "deviceSerialNumber": self.serial_number,
            "operatingMode": str(mode["operating_mode"].value),
            "fanSpeed": mode["fan_speed"].value,
            "humidityLevel": mode["humidity_level"].value,
        }
        if (light := mode.get("light_sensor_level")) is not None:
            body["lightSensorLevel"] = light.value
        return await self.api.post("device/change-mode", body)

    async def reset_filter(self) -> Result[Any, HttpError]:
        """Tell the cloud the filter was cleaned."""
        return await self.api.get(
            "device/reset-filter", {"deviceSerialNumber": self.serial_number}
        )
