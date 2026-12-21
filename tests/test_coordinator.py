"""Tests for shared Ambientika device status coordination."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock

from returns.result import Failure, Success

from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError

from custom_components.ambientika.api import AmbientikaApiClientAuthenticationError
from custom_components.ambientika.binary_sensor import (
    ConnectivityBinarySensor,
    HumidityAlarmBinarySensor,
)
from custom_components.ambientika.client import (
    AuthenticationError,
    FanSpeed,
    HumidityLevel,
    OperatingMode,
)
from custom_components.ambientika.climate import AmbientikaClimate
from custom_components.ambientika.const import LOGGER
from custom_components.ambientika.hub import AmbientikaHub
from custom_components.ambientika.sensor import AirQualitySensor, LastUpdateSensor


def _device(serial_number: str, result: object) -> SimpleNamespace:
    """Create a minimal device with a mocked status method."""
    return SimpleNamespace(
        serial_number=serial_number,
        name=f"Device {serial_number}",
        status=AsyncMock(return_value=result),
        change_mode=AsyncMock(),
    )


def _status(serial_number: str) -> dict:
    """Return a representative device status packet."""
    return {
        "operating_mode": OperatingMode.Auto,
        "fan_speed": FanSpeed.Low,
        "humidity_level": HumidityLevel.Normal,
        "temperature": 21,
        "humidity": 45,
        "air_quality": "Good",
        "filters_status": "Good",
        "humidity_alarm": False,
        "night_alarm": False,
        "device_serial_number": serial_number,
    }


def _hub(*devices: SimpleNamespace) -> AmbientikaHub:
    """Create a coordinator instance without starting Home Assistant."""
    hub = object.__new__(AmbientikaHub)
    hub.devices = list(devices)
    hub._device_errors = {}
    hub.last_seen = {}
    hub.last_poll = None
    hub.alerts = MagicMock()
    hub.filter_reset = {}
    hub._store = MagicMock()
    hub.data = None
    return hub


class _EntityCoordinator:
    """Minimal coordinator surface used by CoordinatorEntity."""

    def __init__(self, data: dict) -> None:
        self.data = data
        self.last_update_success = True
        self.async_request_refresh = AsyncMock()
        self.async_update_device_status = MagicMock()


class AmbientikaCoordinatorTest(IsolatedAsyncioTestCase):
    """Verify status polling, error classification, and entity behavior."""

    async def test_one_status_request_is_shared_by_all_entities(self) -> None:
        """Fetch once and expose the same status object to every entity type."""
        status = _status("SERIAL-A")
        device = _device("SERIAL-A", Success(status))
        hub = _hub(device)

        data = await hub._async_update_data()
        coordinator = _EntityCoordinator(data)
        entities = (
            AmbientikaClimate(coordinator, device),
            AirQualitySensor(coordinator, device),
            HumidityAlarmBinarySensor(coordinator, device),
        )

        device.status.assert_awaited_once_with()
        for entity in entities:
            self.assertIs(entity.device_status, status)
            self.assertTrue(entity.available)

    async def test_missing_packet_makes_entities_unavailable_without_error(
        self,
    ) -> None:
        """Treat the documented missing packet response as an offline device."""
        device = _device(
            "SERIAL-A",
            Failure({"status_code": 404, "data": "Status packet not found!"}),
        )
        hub = _hub(device)

        with self.assertNoLogs(LOGGER.name, level="ERROR"):
            data = await hub._async_update_data()

        entity = AmbientikaClimate(_EntityCoordinator(data), device)
        self.assertIsNone(data["SERIAL-A"])
        self.assertFalse(entity.available)

    async def test_online_device_updates_when_another_device_is_offline(self) -> None:
        """Keep successful device data when a second device has no packet."""
        online_status = _status("SERIAL-A")
        online = _device("SERIAL-A", Success(online_status))
        offline = _device(
            "SERIAL-B",
            Failure({"status_code": 404, "data": "Status packet not found!"}),
        )
        hub = _hub(online, offline)

        data = await hub._async_update_data()

        self.assertIs(data["SERIAL-A"], online_status)
        self.assertIsNone(data["SERIAL-B"])
        online.status.assert_awaited_once_with()
        offline.status.assert_awaited_once_with()

    async def test_device_recovers_on_the_next_refresh(self) -> None:
        """Replace an offline value when the status packet returns."""
        status = _status("SERIAL-A")
        device = _device("SERIAL-A", Success(status))
        device.status.side_effect = [
            Failure({"status_code": 404, "data": "Status packet not found!"}),
            Success(status),
        ]
        hub = _hub(device)

        first_data = await hub._async_update_data()
        with self.assertLogs(LOGGER.name, level="INFO") as logs:
            second_data = await hub._async_update_data()

        self.assertIsNone(first_data["SERIAL-A"])
        self.assertIs(second_data["SERIAL-A"], status)
        self.assertEqual(device.status.await_count, 2)
        self.assertEqual(len(logs.output), 1)

    async def test_other_api_error_is_reported_once(self) -> None:
        """Keep unexpected server failures visible without recurring warnings."""
        device = _device(
            "SERIAL-A", Failure({"status_code": 500, "data": "Server error"})
        )
        hub = _hub(device)

        with self.assertLogs(LOGGER.name, level="WARNING") as logs:
            first_data = await hub._async_update_data()
            second_data = await hub._async_update_data()

        self.assertIsNone(first_data["SERIAL-A"])
        self.assertIsNone(second_data["SERIAL-A"])
        self.assertEqual(len(logs.output), 1)
        self.assertIn("HTTP 500", logs.output[0])

    async def test_authentication_failure_requests_reauthentication(self) -> None:
        """Raise the Home Assistant authentication exception when login fails."""
        device = _device(
            "SERIAL-A", Failure({"status_code": 401, "data": "Unauthorized"})
        )
        hub = _hub(device)
        hub.client = SimpleNamespace(
            async_get_data=AsyncMock(
                side_effect=AmbientikaApiClientAuthenticationError(
                    "Invalid credentials"
                )
            )
        )

        with self.assertRaises(ConfigEntryAuthFailed):
            await hub._async_update_data()

    async def test_successful_write_updates_shared_status(self) -> None:
        """Apply a confirmed write to the shared status without a new poll."""
        status = _status("SERIAL-A")
        device = _device("SERIAL-A", Success(status))
        device.change_mode.return_value = Success(None)
        coordinator = _EntityCoordinator({"SERIAL-A": status})
        entity = AmbientikaClimate(coordinator, device)

        await entity.async_set_device(operation_mode="Off")

        device.change_mode.assert_awaited_once()
        coordinator.async_update_device_status.assert_called_once_with(
            "SERIAL-A",
            operating_mode=OperatingMode.Off,
            fan_speed=FanSpeed.Low,
            humidity_level=HumidityLevel.Normal,
            last_operating_mode=OperatingMode.Auto,
        )
        coordinator.async_request_refresh.assert_not_awaited()

    async def test_failed_write_raises(self) -> None:
        """Report a rejected write to the caller instead of failing silently."""
        status = _status("SERIAL-A")
        device = _device("SERIAL-A", Success(status))
        device.change_mode.return_value = Failure({"status_code": 500, "data": None})
        coordinator = _EntityCoordinator({"SERIAL-A": status})
        entity = AmbientikaClimate(coordinator, device)

        with self.assertRaises(HomeAssistantError):
            await entity.async_set_device(fan_mode="high")
        coordinator.async_update_device_status.assert_not_called()

    async def test_zero_valued_settings_are_kept(self) -> None:
        """Smart mode and the Dry level (value 0) survive a fan speed change."""
        status = _status("SERIAL-A") | {
            "operating_mode": OperatingMode.Smart,
            "humidity_level": HumidityLevel.Dry,
        }
        device = _device("SERIAL-A", Success(status))
        device.change_mode.return_value = Success(None)
        entity = AmbientikaClimate(_EntityCoordinator({"SERIAL-A": status}), device)

        await entity.async_set_device(fan_mode="high")

        device.change_mode.assert_awaited_once_with(
            {
                "operating_mode": OperatingMode.Smart,
                "fan_speed": FanSpeed.High,
                "humidity_level": HumidityLevel.Dry,
            }
        )

    async def test_turn_on_restores_last_mode(self) -> None:
        """Turning on goes back to the mode used before the device was off."""
        status = _status("SERIAL-A") | {
            "operating_mode": OperatingMode.Off,
            "last_operating_mode": OperatingMode.Night,
        }
        device = _device("SERIAL-A", Success(status))
        device.change_mode.return_value = Success(None)
        entity = AmbientikaClimate(_EntityCoordinator({"SERIAL-A": status}), device)

        await entity.async_turn_on()

        self.assertEqual(
            device.change_mode.await_args.args[0]["operating_mode"], OperatingMode.Night
        )


class AmbientikaAuthTest(IsolatedAsyncioTestCase):
    """Verify that a refused login asks for the password again."""

    async def test_refused_new_login_asks_for_credentials(self) -> None:
        """The client could not log in again: start the reauth flow."""
        device = _device("SERIAL-A", None)
        device.status = AsyncMock(side_effect=AuthenticationError("refused"))

        with self.assertRaises(ConfigEntryAuthFailed):
            await _hub(device)._async_update_data()

    async def test_token_still_rejected_asks_for_credentials(self) -> None:
        """A 401 that survives the client's new login also starts reauth."""
        device = _device("SERIAL-A", Failure({"status_code": 401, "data": None}))

        with self.assertRaises(ConfigEntryAuthFailed):
            await _hub(device)._async_update_data()


class AmbientikaNewEntitiesTest(IsolatedAsyncioTestCase):
    """Verify the connection, last update and filter reset tracking."""

    async def test_filter_back_to_good_records_a_reset(self) -> None:
        """A reset made in the app shows up as a filter reset."""
        bad = {**_status("SERIAL-A"), "filters_status": "Bad"}
        device = _device("SERIAL-A", Success(_status("SERIAL-A")))
        hub = _hub(device)
        hub.data = {"SERIAL-A": bad}

        await hub._async_update_data()

        self.assertIn("SERIAL-A", hub.filter_reset)
        hub._store.async_delay_save.assert_called_once()

    async def test_good_filter_records_nothing(self) -> None:
        """No change in the filter status, no reset."""
        device = _device("SERIAL-A", Success(_status("SERIAL-A")))
        hub = _hub(device)
        hub.data = {"SERIAL-A": _status("SERIAL-A")}

        await hub._async_update_data()

        self.assertEqual(hub.filter_reset, {})

    async def test_reset_from_home_assistant_is_recorded(self) -> None:
        """The button and the repair record the reset."""
        device = _device("SERIAL-A", Success(_status("SERIAL-A")))
        device.reset_filter = AsyncMock(return_value=Success(None))
        hub = _hub(device)
        hub.async_update_device_status = MagicMock()

        await hub.async_reset_filter("SERIAL-A")

        self.assertIn("SERIAL-A", hub.filter_reset)
        hub.alerts.async_filter_reset.assert_called_once_with(device)

    async def test_refused_reset_raises(self) -> None:
        """A refused reset is an error and records nothing."""
        device = _device("SERIAL-A", Success(_status("SERIAL-A")))
        device.reset_filter = AsyncMock(
            return_value=Failure({"status_code": 500, "data": None})
        )
        hub = _hub(device)

        with self.assertRaises(HomeAssistantError):
            await hub.async_reset_filter("SERIAL-A")
        self.assertEqual(hub.filter_reset, {})

    def test_connectivity_stays_available_when_offline(self) -> None:
        """The connection sensor shows offline instead of unavailable."""
        device = _device("SERIAL-A", None)
        coordinator = _EntityCoordinator({"SERIAL-A": None})
        coordinator.device_error = MagicMock(return_value="missing_status")
        sensor = ConnectivityBinarySensor(coordinator, device)

        self.assertTrue(sensor.available)
        self.assertFalse(sensor.is_on)
        self.assertEqual(sensor.extra_state_attributes, {"error": "missing_status"})

        coordinator.data = {"SERIAL-A": _status("SERIAL-A")}
        self.assertTrue(sensor.is_on)

    def test_last_update_reads_the_hub(self) -> None:
        """The last update sensor shows when the status last arrived."""
        device = _device("SERIAL-A", None)
        coordinator = _EntityCoordinator({"SERIAL-A": None})
        coordinator.last_seen = {}
        sensor = LastUpdateSensor(coordinator, device)
        self.assertTrue(sensor.available)
        self.assertIsNone(sensor.native_value)

    def test_missing_fields_do_not_break_entities(self) -> None:
        """A status with gaps gives unknown values, not errors."""
        status = dict.fromkeys(_status("SERIAL-A"))
        device = _device("SERIAL-A", None)
        coordinator = _EntityCoordinator({"SERIAL-A": status})
        climate = AmbientikaClimate(coordinator, device)
        self.assertIsNone(climate.preset_mode)
        self.assertIsNone(climate.target_humidity)
        self.assertIsNone(climate.fan_mode)
        self.assertIsNone(AirQualitySensor(coordinator, device).native_value)
