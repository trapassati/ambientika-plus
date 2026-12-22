"""Tests for shared Ambientika device status coordination."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from returns.result import Failure, Success

from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError

from custom_components.ambientika.api import AmbientikaApiClientAuthenticationError
from custom_components.ambientika.averages import SlidingAverage
from custom_components.ambientika.binary_sensor import (
    ConnectivityBinarySensor,
    HumidityAlarmBinarySensor,
)
from custom_components.ambientika.client import (
    AuthenticationError,
    FanSpeed,
    HumidityLevel,
    LightSensorLevel,
    OperatingMode,
)
from custom_components.ambientika.climate import AmbientikaClimate
from custom_components.ambientika.const import LOGGER
from custom_components.ambientika.hub import (
    FILTER_RESET_CHECKS,
    FIRMWARE_INTERVAL,
    AmbientikaHub,
)
from custom_components.ambientika.moisture import MoistureGuard
from custom_components.ambientika.sensor import AirQualitySensor, LastUpdateSensor


def _device(serial_number: str, result: object) -> SimpleNamespace:
    """Create a minimal device with a mocked status method."""
    return SimpleNamespace(
        serial_number=serial_number,
        name=f"Device {serial_number}",
        status=AsyncMock(return_value=result),
        change_mode=AsyncMock(),
        reset_filter=AsyncMock(return_value=Success(None)),
        firmware={"controller": "1.0", "radio": None, "radio_at": None},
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
    hub.filter_reset_state = {}
    hub._filter_tasks = {}
    hub._firmware_checked = time.monotonic()
    hub.hass = MagicMock()
    hub.config_entry = MagicMock()
    hub.config_entry.async_create_background_task = lambda hass, coro, name: (
        asyncio.create_task(coro)
    )
    hub._store = MagicMock()
    hub.data = None
    hub._failures = {}
    hub._averages = {}
    hub._last_fan_speed = {}
    hub._last_light = {}
    hub._sent = {}
    hub._command_locks = {}
    hub.moisture = MoistureGuard(MagicMock(), SimpleNamespace(options={}), hub)
    hub.async_update_listeners = MagicMock()
    hub.async_set_updated_data = lambda data: setattr(hub, "data", data)
    return hub


def _climate(device: SimpleNamespace, status: dict) -> AmbientikaClimate:
    """Return the climate entity of a device with a known status."""
    hub = _hub(device)
    hub.data = {device.serial_number: status}
    hub.last_update_success = True
    return AmbientikaClimate(hub, device)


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
            self.assertEqual(entity.device_status, status)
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

        self.assertEqual(data["SERIAL-A"], online_status)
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
        self.assertEqual(second_data["SERIAL-A"], status)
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
        entity = _climate(device, status)

        await entity.async_set_device(operation_mode="Off")

        device.change_mode.assert_awaited_once()
        self.assertEqual(
            entity.device_status,
            {
                **status,
                "operating_mode": OperatingMode.Off,
                "last_operating_mode": OperatingMode.Auto,
            },
        )
        device.status.assert_not_awaited()

    async def test_failed_write_raises(self) -> None:
        """Report a rejected write to the caller instead of failing silently."""
        status = _status("SERIAL-A")
        device = _device("SERIAL-A", Success(status))
        device.change_mode.return_value = Failure({"status_code": 500, "data": None})
        entity = _climate(device, status)

        with self.assertRaises(HomeAssistantError):
            await entity.async_set_device(fan_mode="high")
        self.assertEqual(entity.device_status, status)

    async def test_zero_valued_settings_are_kept(self) -> None:
        """Smart mode and the Dry level (value 0) survive a fan speed change."""
        status = _status("SERIAL-A") | {
            "operating_mode": OperatingMode.Smart,
            "humidity_level": HumidityLevel.Dry,
        }
        device = _device("SERIAL-A", Success(status))
        device.change_mode.return_value = Success(None)
        entity = _climate(device, status)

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
        entity = _climate(device, status)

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

    def _dirty(self, *results: object) -> tuple[AmbientikaHub, SimpleNamespace]:
        """Return a hub whose device has a bad filter and then answers this."""
        device = _device("SERIAL-A", None)
        device.status.side_effect = list(results)
        hub = _hub(device)
        hub.data = {"SERIAL-A": {**_status("SERIAL-A"), "filters_status": "Bad"}}
        return hub, device

    async def test_reset_is_recorded_once_the_device_confirms(self) -> None:
        """Failed and old readings are read again until the filter is good."""
        bad = Success({**_status("SERIAL-A"), "filters_status": "Bad"})
        hub, device = self._dirty(bad, TimeoutError(), Success(_status("SERIAL-A")))
        states = []
        hub.async_update_listeners.side_effect = lambda: states.append(
            hub.filter_reset_state["SERIAL-A"]
        )

        with patch("asyncio.sleep", AsyncMock()):
            await hub.async_reset_filter("SERIAL-A")

        self.assertEqual(states, ["running"])
        self.assertEqual(hub.filter_reset_state["SERIAL-A"], "confirmed")
        self.assertEqual(hub.data["SERIAL-A"]["filters_status"], "Good")
        self.assertIn("SERIAL-A", hub.filter_reset)
        self.assertEqual(hub._filter_tasks, {})
        hub.alerts.async_filter_reset.assert_called_once_with(device)

    async def test_reset_the_device_ignores_is_an_error(self) -> None:
        """The alert, the status and the date stay as they were."""
        bad = Success({**_status("SERIAL-A"), "filters_status": "Bad"})
        hub, device = self._dirty(*[bad] * len(FILTER_RESET_CHECKS))

        with (
            patch("asyncio.sleep", AsyncMock()),
            self.assertRaises(HomeAssistantError) as raised,
        ):
            await hub.async_reset_filter("SERIAL-A")

        self.assertEqual(raised.exception.translation_key, "filter_reset_unconfirmed")
        self.assertEqual(hub.filter_reset_state["SERIAL-A"], "unconfirmed")
        self.assertEqual(hub.data["SERIAL-A"]["filters_status"], "Bad")
        self.assertEqual(hub.filter_reset, {})
        hub.alerts.async_filter_reset.assert_not_called()

        # The device catches up later.
        device.status.side_effect = None
        device.status.return_value = Success(_status("SERIAL-A"))
        await hub._async_update_data()
        self.assertEqual(hub.filter_reset_state["SERIAL-A"], "confirmed")
        self.assertIn("SERIAL-A", hub.filter_reset)

    async def test_second_press_joins_the_first(self) -> None:
        """Two presses send one reset."""
        hub, device = self._dirty(Success(_status("SERIAL-A")))
        with patch("custom_components.ambientika.hub.FILTER_RESET_CHECKS", (0,)):
            await asyncio.gather(
                hub.async_reset_filter("SERIAL-A"), hub.async_reset_filter("SERIAL-A")
            )
        device.reset_filter.assert_awaited_once()

    async def test_good_filter_needs_no_check(self) -> None:
        """Cleaning a filter early is recorded right away."""
        device = _device("SERIAL-A", None)
        hub = _hub(device)
        hub.data = {"SERIAL-A": _status("SERIAL-A")}
        await hub.async_reset_filter("SERIAL-A")
        device.status.assert_not_awaited()
        self.assertIn("SERIAL-A", hub.filter_reset)

    async def test_refused_reset_raises(self) -> None:
        """A refused reset is an error and records nothing."""
        for outcome in (
            {"return_value": Failure({"status_code": 500, "data": None})},
            {"side_effect": HomeAssistantError("down")},
        ):
            with self.subTest(outcome=outcome):
                hub, device = self._dirty()
                device.reset_filter = AsyncMock(**outcome)
                with self.assertRaises(HomeAssistantError):
                    await hub.async_reset_filter("SERIAL-A")
                self.assertEqual(hub.filter_reset, {})
                self.assertEqual(hub.filter_reset_state["SERIAL-A"], "idle")

    async def test_firmware_is_read_again(self) -> None:
        """A new version reaches the device registry; a failure keeps the old."""
        device = _device("SERIAL-A", Success(_status("SERIAL-A")))
        hub = _hub(device)
        new = {"controller": "2.0", "radio": None, "radio_at": None}
        hub.client = MagicMock()
        hub.client.client.devices = AsyncMock(
            return_value=[SimpleNamespace(serial_number="SERIAL-A", firmware=new)]
        )
        with patch("custom_components.ambientika.hub.dr.async_get") as registry:
            await hub._async_update_data()
            await asyncio.sleep(0)
            hub.client.client.devices.assert_not_awaited()

            hub._firmware_checked -= FIRMWARE_INTERVAL
            await hub._async_update_data()
            await asyncio.sleep(0)
        self.assertEqual(device.firmware, new)
        update = registry.return_value.async_update_device
        self.assertEqual(update.call_args.kwargs, {"sw_version": "2.0"})

        hub.client.client.devices.side_effect = TimeoutError
        await hub.async_refresh_firmware()
        self.assertEqual(device.firmware, new)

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


class AmbientikaFanSpeedTest(IsolatedAsyncioTestCase):
    """Night and Turbo are shown but never sent."""

    async def _sent_speed(self, hub: AmbientikaHub, device: SimpleNamespace):
        device.change_mode.return_value = Success(None)
        await hub.async_command(device, humidity_level=HumidityLevel.Dry)
        return device.change_mode.await_args.args[0]["fan_speed"]

    async def test_last_settable_speed_is_sent_back(self) -> None:
        """A change made during Night keeps the speed used before it."""
        medium = {**_status("SERIAL-A"), "fan_speed": FanSpeed.Medium}
        night = {**_status("SERIAL-A"), "fan_speed": FanSpeed.Night}
        device = _device("SERIAL-A", None)
        device.status.side_effect = [Success(medium), Success(night)]
        hub = _hub(device)
        hub.data = await hub._async_update_data()
        hub.data = await hub._async_update_data()

        self.assertEqual(AmbientikaClimate(hub, device).fan_mode, "night")
        self.assertEqual(await self._sent_speed(hub, device), FanSpeed.Medium)

    async def test_nearest_speed_when_none_is_known(self) -> None:
        """Right after a start, Turbo is sent back as High."""
        device = _device("SERIAL-A", None)
        hub = _hub(device)
        hub.data = {"SERIAL-A": {**_status("SERIAL-A"), "fan_speed": FanSpeed.Turbo}}
        self.assertEqual(await self._sent_speed(hub, device), FanSpeed.High)

    def test_only_three_speeds_are_offered(self) -> None:
        """Night and Turbo are not in the list."""
        entity = _climate(_device("SERIAL-A", None), _status("SERIAL-A"))
        self.assertEqual(entity.fan_modes, ["low", "medium", "high"])


class AmbientikaPollingTest(IsolatedAsyncioTestCase):
    """Failed readings, sent values and averages."""

    async def test_unavailable_after_three_failures(self) -> None:
        """Two failed readings keep the values, the third gives up."""
        status = _status("SERIAL-A")
        device = _device("SERIAL-A", None)
        device.status.side_effect = [Success(status), *[TimeoutError()] * 3]
        hub = _hub(device)
        shown = []
        for _ in range(4):
            hub.data = await hub._async_update_data()
            shown.append(hub.data["SERIAL-A"])
        self.assertEqual(shown, [status, status, status, None])
        self.assertEqual(hub.device_error("SERIAL-A"), "exception:TimeoutError")

    async def test_sent_value_stays_until_reported(self) -> None:
        """An old status does not undo a change; after the grace time it does."""
        status = _status("SERIAL-A")
        device = _device("SERIAL-A", Success(status))
        device.change_mode.return_value = Success(None)
        hub = _hub(device)
        hub.data = await hub._async_update_data()
        await hub.async_command(device, operating_mode=OperatingMode.Night)

        hub.data = await hub._async_update_data()
        self.assertEqual(hub.data["SERIAL-A"]["operating_mode"], OperatingMode.Night)

        with patch("custom_components.ambientika.hub.COMMAND_GRACE", -1):
            hub.data = await hub._async_update_data()
        self.assertEqual(hub.data["SERIAL-A"]["operating_mode"], OperatingMode.Auto)

    async def test_light_level_of_a_device_that_is_off(self) -> None:
        """The default a switched-off device reports is not sent back."""
        on = {**_status("SERIAL-A"), "light_sensor_level": LightSensorLevel.Low}
        off = {
            **on,
            "operating_mode": OperatingMode.Off,
            "light_sensor_level": LightSensorLevel.Off,
        }
        device = _device("SERIAL-A", None)
        device.status.side_effect = [Success(on), Success(off)]
        device.change_mode.return_value = Success(None)
        hub = _hub(device)
        hub.data = await hub._async_update_data()
        hub.data = await hub._async_update_data()

        await hub.async_command(device, operating_mode=OperatingMode.Auto)

        self.assertEqual(
            device.change_mode.await_args.args[0]["light_sensor_level"],
            LightSensorLevel.Low,
        )

    async def test_commands_sent_together_do_not_undo_each_other(self) -> None:
        """The second command carries the change of the first."""
        device = _device("SERIAL-A", None)

        async def change_mode(mode: dict) -> Success:
            await asyncio.sleep(0)
            return Success(None)

        device.change_mode.side_effect = change_mode
        hub = _hub(device)
        hub.data = {"SERIAL-A": _status("SERIAL-A")}

        await asyncio.gather(
            hub.async_command(device, operating_mode=OperatingMode.Night),
            hub.async_command(device, fan_speed=FanSpeed.High),
        )

        last = device.change_mode.await_args.args[0]
        self.assertEqual(last["operating_mode"], OperatingMode.Night)
        self.assertEqual(last["fan_speed"], FanSpeed.High)

    def test_average_is_weighted_by_time(self) -> None:
        """Half the time at 40 and half at 60 is 50."""
        average = SlidingAverage(max_gap=60)
        average.add(40, 0)
        self.assertIsNone(average.mean(30))
        for now in range(30, 1800, 30):
            average.add(40 if now < 900 else 60, now)
        self.assertEqual(average.mean(1800), 50.0)
        # Half an hour later the old readings are gone.
        average.add(70, 3600)
        self.assertIsNone(average.mean(3600))
