"""Tests for the damp air protection."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase

from returns.result import Failure, Success

from homeassistant.exceptions import HomeAssistantError

from custom_components.ambientika.client import (
    FanSpeed,
    HumidityLevel,
    OperatingMode,
)
from custom_components.ambientika.climate import AmbientikaClimate
from custom_components.ambientika.moisture import (
    ACTION_REDUCE,
    CONF_ACTION,
    CONF_OUTDOOR_HUMIDITY,
    CONF_OUTDOOR_TEMPERATURE,
    CONF_WEATHER,
    OUTDOOR_MAX_AGE,
    MoistureGuard,
    water_content,
)

from test_coordinator import _device, _hub, _status

SENSORS = {CONF_OUTDOOR_TEMPERATURE: "sensor.t", CONF_OUTDOOR_HUMIDITY: "sensor.h"}
SERIAL = "SERIAL-A"

# Indoors: 24 °C, 50 % = 10.9 g/m³
DAMP = (27, 80)
DRY = (20, 50)
IN_BETWEEN = (24, 53)


class WaterContentTest(TestCase):
    """The formula behind the comparison."""

    def test_known_values(self) -> None:
        """Match the usual tables."""
        self.assertAlmostEqual(water_content(20, 100), 17.3, delta=0.1)
        self.assertAlmostEqual(water_content(0, 100), 4.85, delta=0.05)

    def test_cold_air_takes_more_room_once_warm(self) -> None:
        """The same air holds less water per cubic metre once warmed up."""
        self.assertLess(water_content(5, 97, at_temperature=21), water_content(5, 97))


class MoistureGuardTest(IsolatedAsyncioTestCase):
    """What happens to a device as the outdoor air changes."""

    def setUp(self) -> None:
        """Start with one running device and damp air outdoors."""
        self.states: dict[str, SimpleNamespace] = {}
        self.options = dict(SENSORS)
        self.device = _device(SERIAL, None)
        self.device.role = "Master"
        self.device.change_mode.return_value = Success({})
        self.hub = _hub(self.device)
        self.hub.data = {
            SERIAL: {**_status(SERIAL), "operating_mode": OperatingMode.Smart}
        }
        self.hub.average = lambda _serial, key: {"temperature": 24, "humidity": 50}[key]
        self.guard = self._new_guard()
        self.outdoor(*DAMP)

    def _new_guard(self) -> MoistureGuard:
        guard = MoistureGuard(
            SimpleNamespace(states=self.states),
            SimpleNamespace(options=self.options),
            self.hub,
        )
        self.hub.moisture = guard
        return guard

    def outdoor(self, temperature: object, humidity: object, unit: str = "°C") -> None:
        """Set the outdoor sensors."""
        self.states["sensor.t"] = SimpleNamespace(
            state=str(temperature), attributes={"unit_of_measurement": unit}
        )
        self.states["sensor.h"] = SimpleNamespace(state=str(humidity), attributes={})

    @property
    def mode(self) -> OperatingMode:
        """Return the mode of the device."""
        return self.hub.data[SERIAL]["operating_mode"]

    def set_from_app(self, mode: OperatingMode) -> None:
        """Change the mode outside Home Assistant."""
        self.hub.data = {SERIAL: {**self.hub.data[SERIAL], "operating_mode": mode}}

    async def test_stops_and_goes_back(self) -> None:
        """Stop in damp air and restore the mode once it is dry."""
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Off)
        self.assertTrue(self.guard.is_active(SERIAL))

        # Between the two thresholds nothing changes.
        self.outdoor(*IN_BETWEEN)
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Off)

        self.outdoor(*DRY)
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Smart)
        self.assertFalse(self.guard.is_active(SERIAL))

        self.outdoor(*IN_BETWEEN)
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Smart)

    async def test_humid_but_cold_air_is_not_damp(self) -> None:
        """97 % at 5 °C holds far less water than 50 % at 24 °C."""
        self.outdoor(5, 97)
        await self.guard.async_check()
        self.device.change_mode.assert_not_awaited()

    async def test_fahrenheit(self) -> None:
        """Convert the unit of the sensor."""
        self.outdoor(41, 97, "°F")
        await self.guard.async_check()
        self.device.change_mode.assert_not_awaited()

    async def test_reduce(self) -> None:
        """Slow down instead of stopping, and restore the fan speed too."""
        self.options[CONF_ACTION] = ACTION_REDUCE
        self.hub.data[SERIAL]["fan_speed"] = FanSpeed.High
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.ManualHeatRecovery)
        self.assertEqual(self.hub.data[SERIAL]["fan_speed"], FanSpeed.Low)

        self.outdoor(*DRY)
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Smart)
        self.assertEqual(self.hub.data[SERIAL]["fan_speed"], FanSpeed.High)

    async def test_climate_says_what_comes_back(self) -> None:
        """Expose the held mode and fan speed only while they are held."""
        climate = AmbientikaClimate(self.hub, self.device)
        self.assertIsNone(climate.extra_state_attributes)
        await self.guard.async_check()
        self.assertEqual(climate.extra_state_attributes, {"held_mode": "Smart"})
        self.outdoor(*DRY)
        await self.guard.async_check()
        self.assertIsNone(climate.extra_state_attributes)

        self.options[CONF_ACTION] = ACTION_REDUCE
        self.hub.data[SERIAL]["fan_speed"] = FanSpeed.High
        self.outdoor(*DAMP)
        await self.guard.async_check()
        self.assertEqual(
            climate.extra_state_attributes,
            {"held_mode": "Smart", "held_fan_mode": "high"},
        )

    async def test_reduce_leaves_night_mode(self) -> None:
        """Night is already the slowest mode."""
        self.options[CONF_ACTION] = ACTION_REDUCE
        self.set_from_app(OperatingMode.Night)
        await self.guard.async_check()
        self.device.change_mode.assert_not_awaited()

    async def test_device_that_is_off_stays_off(self) -> None:
        """Do not turn on, when the air dries, what was off before."""
        self.set_from_app(OperatingMode.Off)
        await self.guard.async_check()
        self.outdoor(*DRY)
        await self.guard.async_check()
        self.device.change_mode.assert_not_awaited()

    async def test_person_wins_until_the_air_is_dry(self) -> None:
        """Turned on by hand, the device runs; the next damp spell stops it."""
        await self.guard.async_check()
        await self.guard.async_command(
            self.device, manual=True, operating_mode=OperatingMode.Auto
        )
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Auto)
        self.assertTrue(self.guard.is_overridden(SERIAL))

        self.outdoor(*DRY)
        await self.guard.async_check()
        self.outdoor(*DAMP)
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Off)

    async def test_turning_on_an_idle_device_by_hand(self) -> None:
        """A device that was off before the damp air can be turned on too."""
        self.set_from_app(OperatingMode.Off)
        await self.guard.async_check()
        await self.guard.async_command(
            self.device, manual=True, operating_mode=OperatingMode.Auto
        )
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Auto)

    async def test_app_wins_too(self) -> None:
        """Turned on from the Ambientika app, the device is left alone."""
        await self.guard.async_check()
        self.set_from_app(OperatingMode.Auto)
        await self.guard.async_check()
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Auto)

    async def test_switched_off_by_hand_stays_off(self) -> None:
        """Turning a held back device off cancels the return."""
        await self.guard.async_check()
        await self.guard.async_command(
            self.device, manual=True, operating_mode=OperatingMode.Off
        )
        self.outdoor(*DRY)
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Off)

    async def test_automation_changes_what_comes_back(self) -> None:
        """A schedule during the protection takes effect afterwards."""
        await self.guard.async_check()
        await self.guard.async_command(
            self.device,
            manual=False,
            operating_mode=OperatingMode.Night,
            fan_speed=FanSpeed.Medium,
            humidity_level=HumidityLevel.Dry,
        )
        self.assertEqual(self.mode, OperatingMode.Off)
        self.assertEqual(self.hub.data[SERIAL]["humidity_level"], HumidityLevel.Dry)

        self.outdoor(*DRY)
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Night)
        self.assertEqual(self.hub.data[SERIAL]["fan_speed"], FanSpeed.Medium)

    async def test_automation_turning_on_is_held(self) -> None:
        """A schedule that turns an idle device on does not get round it."""
        self.set_from_app(OperatingMode.Off)
        await self.guard.async_check()
        await self.guard.async_command(
            self.device, manual=False, operating_mode=OperatingMode.Auto
        )
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Off)
        self.assertEqual(self.guard.held_mode(SERIAL), OperatingMode.Auto)

    async def test_timed_extraction_is_not_interrupted(self) -> None:
        """It runs to its end, then the protection carries on."""
        await self.guard.async_check()
        await self.guard.async_command(
            self.device, manual=False, operating_mode=OperatingMode.TimedExpulsion
        )
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.TimedExpulsion)
        self.set_from_app(OperatingMode.Off)
        self.outdoor(*DRY)
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Smart)

    async def test_sensor_failure_does_not_keep_it_off(self) -> None:
        """Ventilate again half an hour after the last outdoor reading."""
        await self.guard.async_check()
        self.outdoor("unavailable", "unavailable")
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Off)
        self.guard._outdoor_at -= OUTDOOR_MAX_AGE + 1
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Smart)

    async def test_weather_stands_in_for_the_sensors(self) -> None:
        """Use the weather service when the sensors do not answer."""
        self.options[CONF_WEATHER] = "weather.home"
        self.outdoor("unknown", "unknown")
        self.states["weather.home"] = SimpleNamespace(
            state="rainy",
            attributes={"temperature": 27, "humidity": 80, "temperature_unit": "°C"},
        )
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Off)

    async def test_restart(self) -> None:
        """Remember across a restart what to go back to."""
        await self.guard.async_check()
        stored = self.guard.as_dict()
        guard = self._new_guard()
        guard.load(stored)
        self.outdoor("unavailable", "unavailable")
        await guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Off)
        self.outdoor(*DRY)
        await guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Smart)

    async def test_restart_keeps_the_choice_of_the_user(self) -> None:
        """A restart does not stop a device turned on by hand."""
        await self.guard.async_check()
        await self.guard.async_command(
            self.device, manual=True, operating_mode=OperatingMode.Auto
        )
        stored = self.guard.as_dict()
        guard = self._new_guard()
        guard.load(stored)
        await guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Auto)

    async def test_removing_the_source_releases(self) -> None:
        """Without an outdoor source nothing is held back."""
        await self.guard.async_check()
        self.options.clear()
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Smart)

    async def test_switch(self) -> None:
        """Release at once when switched off, hold again when switched on."""
        await self.guard.async_check()
        await self.guard.async_set_enabled(self.device, False)
        self.assertEqual(self.mode, OperatingMode.Smart)
        await self.guard.async_check()
        self.assertEqual(self.mode, OperatingMode.Smart)
        await self.guard.async_set_enabled(self.device, True)
        self.assertEqual(self.mode, OperatingMode.Off)

    async def test_slave_is_left_to_its_master(self) -> None:
        """Only the master of a zone takes commands."""
        self.hub.data[SERIAL]["device_role"] = "SlaveEqualMaster"
        await self.guard.async_check()
        self.device.change_mode.assert_not_awaited()

    async def test_refused_command_is_tried_again(self) -> None:
        """Do not report a protection that the cloud did not accept."""
        self.device.change_mode.return_value = Failure({"status_code": 500})
        await self.guard.async_check()
        self.assertFalse(self.guard.is_active(SERIAL))
        self.device.change_mode.return_value = Success({})
        await self.guard.async_check()
        self.assertTrue(self.guard.is_active(SERIAL))

        self.device.change_mode.return_value = Failure({"status_code": 500})
        with self.assertRaises(HomeAssistantError):
            await self.guard.async_command(
                self.device, manual=True, operating_mode=OperatingMode.Auto
            )
        self.assertEqual(self.guard.held_mode(SERIAL), OperatingMode.Smart)
