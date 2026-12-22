"""Tests for the Ambientika cloud client."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest import IsolatedAsyncioTestCase

import aiohttp
from returns.result import Failure, Success

from custom_components.ambientika.client import (
    AmbientikaClient,
    AuthenticationError,
    CloudError,
    FanSpeed,
    HumidityLevel,
    LightSensorLevel,
    OperatingMode,
    parse_status,
)

HOST = "https://cloud.test"

STATUS = {
    "operatingMode": "Night",
    "fanSpeed": "Low",
    "humidityLevel": "Dry",
    "temperature": 21,
    "humidity": 48,
    "airQuality": "Good",
    "humidityAlarm": False,
    "filtersStatus": "Medium",
    "nightAlarm": True,
    "deviceRole": "Master",
    "lastOperatingMode": "Auto",
    "packetType": "Status",
    "deviceType": "Ambientika",
    "deviceSerialNumber": "SN1",
}


class _Response:
    def __init__(self, status: int, data: Any) -> None:
        self.status = status
        self._data = data
        self.content_length = None if data is not None else 0
        self.content_type = "application/json"

    async def json(self) -> Any:
        return self._data

    async def text(self) -> str:
        return str(self._data)

    async def __aenter__(self) -> _Response:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


class _Cloud:
    """A fake cloud behind a fake aiohttp session."""

    def __init__(self) -> None:
        self.valid_token = "token-1"
        self.logins = 0
        self.password = "secret"
        self.down = False
        self.calls: list[tuple[str, str, Any]] = []

    def post(self, url: str, json: Any = None, timeout: Any = None) -> _Response:
        if self.down:
            raise aiohttp.ClientConnectionError("down")
        self.logins += 1
        if json["password"] != self.password:
            return _Response(400, {"message": "wrong"})
        return _Response(200, {"id": 1, "jwtToken": self.valid_token})

    def request(
        self,
        method: str,
        url: str,
        headers: dict,
        params: Any = None,
        json: Any = None,
        timeout: Any = None,
    ) -> _Response:
        if self.down:
            raise aiohttp.ClientConnectionError("down")
        path = url.removeprefix(HOST + "/")
        self.calls.append((method, path, params or json))
        if headers["Authorization"] != f"Bearer {self.valid_token}":
            return _Response(401, None)
        if path == "house/houses-info":
            listed = {"serialNumber": "SN1", "microFwVersion": "1.0"}
            return _Response(
                200,
                [
                    {
                        "houseId": 7,
                        "zones": [{"rooms": [{"devices": [listed]}]}],
                        "geminiDevices": None,
                    }
                ],
            )
        if path == "house/house-complete-info":
            return _Response(
                200,
                {
                    "name": "Casa",
                    "rooms": [
                        {
                            "name": "Sala",
                            "devices": [
                                {
                                    "serialNumber": "SN1",
                                    "name": "Sala",
                                    "role": "Master",
                                    "microFwVersion": None,
                                    "radioFwVersion": "2.3",
                                }
                            ],
                        }
                    ],
                },
            )
        if path == "device/device-status":
            return _Response(200, STATUS)
        return _Response(200, None)


def _client(cloud: _Cloud, password: str = "secret") -> AmbientikaClient:
    return AmbientikaClient(cloud, "user", password, HOST)  # type: ignore[arg-type]


class ParseStatusTest(IsolatedAsyncioTestCase):
    """Status packets with gaps or new fields."""

    def test_full_packet(self) -> None:
        """Names become enums."""
        status = parse_status(STATUS)
        self.assertEqual(status["operating_mode"], OperatingMode.Night)
        self.assertEqual(status["fan_speed"], FanSpeed.Low)
        self.assertEqual(status["humidity_level"], HumidityLevel.Dry)
        self.assertEqual(status["last_operating_mode"], OperatingMode.Auto)
        self.assertIsNone(status["light_sensor_level"])

    def test_missing_and_unknown_values(self) -> None:
        """A missing field or an unknown mode gives None instead of an error."""
        status = parse_status({"operatingMode": "Turbo", "fanSpeed": 2})
        self.assertIsNone(status["operating_mode"])
        self.assertEqual(status["fan_speed"], FanSpeed.High)
        self.assertIsNone(status["temperature"])

    def test_light_sensor_level_of_newer_firmware(self) -> None:
        """The twilight sensor setting is read when present."""
        status = parse_status({**STATUS, "lightSensorLevel": "Low"})
        self.assertEqual(status["light_sensor_level"], LightSensorLevel.Low)


class ClientTest(IsolatedAsyncioTestCase):
    """Login, token renewal and device calls."""

    async def test_devices_carry_house_and_room(self) -> None:
        """Logging in and listing devices."""
        cloud = _Cloud()
        client = _client(cloud)
        await client.login()
        devices = await client.devices()
        self.assertEqual([d.serial_number for d in devices], ["SN1"])
        self.assertEqual(
            (devices[0].house_name, devices[0].room_name), ("Casa", "Sala")
        )
        # One version from each of the two answers, and one in neither.
        self.assertEqual(
            devices[0].firmware,
            {"controller": "1.0", "radio": "2.3", "radio_at": None},
        )

    async def test_wrong_password(self) -> None:
        """A refused login raises AuthenticationError."""
        with self.assertRaises(AuthenticationError):
            await _client(_Cloud(), "nope").login()

    async def test_cloud_down_on_login(self) -> None:
        """No connection at login raises CloudError."""
        cloud = _Cloud()
        cloud.down = True
        with self.assertRaises(CloudError):
            await _client(cloud).login()

    async def test_expired_token_is_renewed_once(self) -> None:
        """A 401 logs in again and repeats the request."""
        cloud = _Cloud()
        client = _client(cloud)
        await client.login()
        device = (await client.devices())[0]
        cloud.valid_token = "token-2"

        result = await device.status()

        self.assertIsInstance(result, Success)
        self.assertEqual(client.token, "token-2")
        self.assertEqual(cloud.logins, 2)

    async def test_parallel_requests_share_one_new_login(self) -> None:
        """Several devices hitting an expired token log in only once."""
        cloud = _Cloud()
        client = _client(cloud)
        await client.login()
        cloud.valid_token = "token-2"

        results = await asyncio.gather(
            *(
                client.get("device/device-status", {"deviceSerialNumber": "SN1"})
                for _ in range(3)
            )
        )

        self.assertTrue(all(isinstance(r, Success) for r in results))
        self.assertEqual(cloud.logins, 2)

    async def test_password_changed_raises(self) -> None:
        """When the new login is refused, the error reaches the hub."""
        cloud = _Cloud()
        client = _client(cloud)
        await client.login()
        cloud.valid_token = "token-2"
        cloud.password = "changed"

        with self.assertRaises(AuthenticationError):
            await client.get("device/device-status")

    async def test_other_errors_are_failures(self) -> None:
        """A 401 that persists after a new login is returned, not looped on."""
        cloud = _Cloud()
        client = _client(cloud)
        await client.login()
        cloud.valid_token = "never"
        cloud.post = lambda url, json=None, timeout=None: _Response(  # type: ignore[method-assign]
            200, {"jwtToken": "still-wrong"}
        )

        result = await client.get("device/device-status")

        self.assertEqual(result.failure()["status_code"], 401)

    async def test_change_mode_sends_light_level_only_when_known(self) -> None:
        """Older firmware gets the same request as before."""
        cloud = _Cloud()
        client = _client(cloud)
        await client.login()
        device = (await client.devices())[0]
        mode = {
            "operating_mode": OperatingMode.Auto,
            "fan_speed": FanSpeed.High,
            "humidity_level": HumidityLevel.Normal,
        }

        await device.change_mode(mode)
        await device.change_mode({**mode, "light_sensor_level": LightSensorLevel.Low})

        bodies = [
            body for method, path, body in cloud.calls if path == "device/change-mode"
        ]
        self.assertNotIn("lightSensorLevel", bodies[0])
        self.assertEqual(bodies[0]["operatingMode"], "1")
        self.assertEqual(bodies[1]["lightSensorLevel"], 2)

    async def test_reset_filter(self) -> None:
        """The filter reset goes to the right endpoint."""
        cloud = _Cloud()
        client = _client(cloud)
        await client.login()
        device = (await client.devices())[0]
        self.assertIsInstance(await device.reset_filter(), Success)
        self.assertIn(
            ("GET", "device/reset-filter", {"deviceSerialNumber": "SN1"}), cloud.calls
        )

    async def test_status_failure_is_passed_on(self) -> None:
        """A 404 'no status packet' stays a Failure for the hub."""
        cloud = _Cloud()
        client = _client(cloud)
        await client.login()
        device = (await client.devices())[0]
        original = cloud.request
        cloud.request = lambda *a, **k: _Response(404, "Status packet not found!")  # type: ignore[method-assign]
        result = await device.status()
        cloud.request = original  # type: ignore[method-assign]
        self.assertIsInstance(result, Failure)
        self.assertEqual(result.failure()["status_code"], 404)
