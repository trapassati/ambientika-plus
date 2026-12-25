"""Run the blueprints as real automations against simulated units."""

# ruff: noqa: D101, D102, D107

import asyncio
from datetime import timedelta
from inspect import signature
import json
from pathlib import Path
import shutil
import tempfile
from types import MappingProxyType
import unittest

from homeassistant import loader
from homeassistant.bootstrap import async_load_base_functionality
from homeassistant.config_entries import ConfigEntries, ConfigEntry
from homeassistant.const import MAJOR_VERSION
from homeassistant.core import Context, CoreState, HomeAssistant, State
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    restore_state,
)
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml

HAS_SUBENTRIES = "subentries_data" in signature(ConfigEntry.__init__).parameters
BLUEPRINTS = Path(__file__).parent.parent / "blueprints/automation/ambientika"
UNIT = "climate.bath"
OTHER = "climate.bedroom"
WINDOW = "binary_sensor.window"
HUMIDITY = "sensor.bath_humidity"
SLEEP = "input_boolean.sleep"


class Units:
    """Climate services that behave like the integration's."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.last: dict[str, str] = {}
        self.calls: list[tuple[str, str]] = []
        for name in ("set_preset_mode", "set_fan_mode", "turn_on", "turn_off"):
            hass.services.async_register("climate", name, self._handle)

    def show(self, unit, preset, fan="medium", context=None, held=None):
        """Show a state; `held` is what the damp air protection will restore."""
        attributes = {"preset_mode": preset, "fan_mode": fan}
        if held:
            attributes["held_mode"], attributes["held_fan_mode"] = held
        state = "off" if preset == "Off" else "fan_only"
        self.hass.states.async_set(unit, state, attributes, context=context)

    def release(self, unit):
        """End the damp air protection of a unit."""
        attributes = self.hass.states.get(unit).attributes
        self.show(unit, attributes["held_mode"], attributes["held_fan_mode"])

    async def _handle(self, call):
        ids = call.data["entity_id"]
        for unit in [ids] if isinstance(ids, str) else ids:
            now = self.hass.states.get(unit)
            preset, fan = now.attributes["preset_mode"], now.attributes["fan_mode"]
            self.calls.append((unit, call.service))
            wanted = call.data.get("preset_mode")
            if held := now.attributes.get("held_mode"):
                held = (held, now.attributes["held_fan_mode"])
                if call.service == "set_fan_mode":
                    held = (held[0], call.data["fan_mode"])
                elif call.service == "set_preset_mode" and wanted != "TimedExpulsion":
                    held = (wanted, held[1])
                elif call.service == "set_preset_mode":
                    preset = wanted
                if call.service != "turn_off":
                    self.show(unit, preset, fan, call.context, held)
                    continue
            if call.service == "set_fan_mode":
                fan = call.data["fan_mode"]
                assert fan in ("low", "medium", "high"), fan
            else:
                before = preset
                preset = {
                    "turn_off": "Off",
                    "turn_on": self.last.get(unit, "Auto"),
                }.get(call.service) or call.data["preset_mode"]
                if before != preset:
                    self.last[unit] = before
            self.show(unit, preset, fan, call.context)


class BlueprintTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dir = tempfile.TemporaryDirectory()
        target = Path(self.dir.name) / "blueprints/automation/ambientika"
        shutil.copytree(BLUEPRINTS, target)
        # Do not wait a minute for the humidity trigger.
        shower = target / "after_shower.yaml"
        text = shower.read_text()
        self.assertIn("minutes: 1\n    id: humid", text)
        shower.write_text(
            text.replace(
                "minutes: 1\n    id: humid", "minutes: 0\n    id: humid"
            ).replace("seconds: 30", "seconds: 0.02")
        )

        # Nor five minutes for the room check, half a minute at the end, an hour
        # for the sensor, or hours to see that the room does not get drier.
        dry = target / "dry_room.yaml"
        text = dry.read_text()
        self.assertIn('minutes: "/5"\n    seconds: 30', text)
        self.assertIn('hours: "{{ check_hours', text)
        self.assertEqual(text.count("minutes: 60"), 2)
        dry.write_text(
            text.replace('minutes: "/5"\n    seconds: 30', 'seconds: "/1"')
            .replace("seconds: 30", "seconds: 0.02")
            .replace("minutes: 60", "seconds: 2")
            .replace('hours: "{{ check_hours', 'seconds: "{{ check_hours')
        )

        # Nor five minutes for the windows check, or minutes and hours of waiting.
        windows = target / "open_windows.yaml"
        text = windows.read_text()
        self.assertIn('minutes: "/5"', text)
        self.assertIn("  minutes: !input air_minutes", text)
        windows.write_text(
            text.replace('minutes: "/5"', 'seconds: "/1"')
            .replace("timedelta(minutes=30)", "timedelta(seconds=0)")
            .replace("  minutes: !input air_minutes", "  seconds: !input air_minutes")
        )

        self.hass = hass = HomeAssistant(self.dir.name)
        hass.config_entries = ConfigEntries(hass, {})
        loader.async_setup(hass)
        await async_load_base_functionality(hass)
        self.units = Units(hass)
        self.units.show(UNIT, "Smart")
        self.units.show(OTHER, "Off")

    async def asyncTearDown(self):
        await self.hass.async_stop(force=True)
        self.dir.cleanup()

    async def start(self, *automations, last_triggered=None, restarted=False):
        """Set up (blueprint, inputs) pairs; `restarted` starts Home Assistant after."""
        config = [
            {
                "id": path,
                "alias": path,
                "use_blueprint": {
                    "path": f"ambientika/{path}.yaml",
                    "input": {"units": [UNIT, OTHER], **inputs},
                },
            }
            for path, inputs in automations
        ]
        if last_triggered:
            data = restore_state.async_get(self.hass)
            # Renamed in newer versions of Home Assistant.
            stored = getattr(data, "last_states_by_entity_id", None)
            if stored is None:
                stored = data.last_states
            for path, _ in automations:
                entity_id = f"automation.{path}"
                stored[entity_id] = restore_state.StoredState(
                    State(
                        entity_id, "on", {"last_triggered": last_triggered.isoformat()}
                    ),
                    None,
                    dt_util.utcnow(),
                )
        if not restarted:
            self.hass.set_state(CoreState.running)
        ok = await async_setup_component(
            self.hass, "automation", {"automation": config}
        )
        self.assertTrue(ok)
        for path, _ in automations:
            state = self.hass.states.get(f"automation.{path}")
            self.assertEqual(state.state, "on", path)
        if restarted:
            await self.hass.async_start()
        await self.settle()

    async def settle(self, seconds=0.1):
        await asyncio.sleep(seconds)

    async def set(self, entity_id, state):
        self.hass.states.async_set(entity_id, state)
        await self.settle()

    def assert_unit(self, unit, preset, fan=None):
        attributes = self.hass.states.get(unit).attributes
        self.assertEqual(attributes["preset_mode"], preset)
        if fan:
            self.assertEqual(attributes["fan_mode"], fan)


class WindowTest(BlueprintTest):
    inputs = {"windows": [WINDOW], "open_minutes": 0, "closed_minutes": 0}

    async def test_off_and_back_as_before(self):
        self.hass.states.async_set(WINDOW, "off")
        await self.start(("window_open", self.inputs))
        await self.set(WINDOW, "on")
        self.assert_unit(UNIT, "Off")
        await self.set(WINDOW, "off")
        self.assert_unit(UNIT, "Smart", "medium")
        # It was off before the window was opened.
        self.assertNotIn(OTHER, [unit for unit, _ in self.units.calls])

    async def test_waits_for_every_window(self):
        second = "binary_sensor.door"
        for window in (WINDOW, second):
            self.hass.states.async_set(window, "off")
        await self.start(("window_open", {**self.inputs, "windows": [WINDOW, second]}))
        await self.set(WINDOW, "on")
        await self.set(second, "on")
        await self.set(WINDOW, "off")
        self.assert_unit(UNIT, "Off")
        await self.set(second, "off")
        self.assert_unit(UNIT, "Smart")

    async def test_turned_on_by_hand_meanwhile(self):
        self.hass.states.async_set(WINDOW, "off")
        await self.start(("window_open", self.inputs))
        await self.set(WINDOW, "on")
        self.units.show(UNIT, "Auto", "low")
        await self.set(WINDOW, "off")
        self.assert_unit(UNIT, "Auto", "low")

    async def test_restart_with_the_window_open(self):
        self.hass.states.async_set(WINDOW, "on")
        self.units.show(UNIT, "Off")
        self.units.show(OTHER, "Auto")
        self.units.last[UNIT] = "Smart"
        await self.start(
            ("window_open", self.inputs),
            last_triggered=dt_util.utcnow() - timedelta(minutes=20),
            restarted=True,
        )
        await self.set(WINDOW, "off")
        self.assert_unit(UNIT, "Smart")
        self.assert_unit(OTHER, "Auto")

    async def test_restart_leaves_units_someone_turned_off(self):
        self.hass.states.async_set(WINDOW, "on")
        self.units.show(UNIT, "Off")
        await self.start(
            ("window_open", self.inputs),
            last_triggered=dt_util.utcnow() - timedelta(days=30),
            restarted=True,
        )
        await self.set(WINDOW, "off")
        self.assert_unit(UNIT, "Off")


class ShowerTest(BlueprintTest):
    inputs = {"humidity_sensor": HUMIDITY}

    async def test_extra_ventilation_and_back(self):
        self.units.show(UNIT, "Night", "night")
        self.hass.states.async_set(HUMIDITY, "55")
        await self.start(("after_shower", self.inputs))
        await self.set(HUMIDITY, "82")
        self.assert_unit(UNIT, "Expulsion", "high")
        self.assert_unit(OTHER, "Off")
        await self.set(HUMIDITY, "68")
        self.assert_unit(UNIT, "Expulsion")
        await self.set(HUMIDITY, "64")
        self.assert_unit(UNIT, "Night", "low")

    async def test_compared_with_another_room(self):
        room = "sensor.room_humidity"
        self.hass.states.async_set(room, "70")
        self.hass.states.async_set(HUMIDITY, "75")
        await self.start(("after_shower", {**self.inputs, "reference_sensor": room}))
        self.assert_unit(UNIT, "Smart")
        await self.set(HUMIDITY, "88")
        self.assert_unit(UNIT, "Expulsion")
        await self.set(HUMIDITY, "79")
        self.assert_unit(UNIT, "Smart", "medium")

    async def test_stops_at_the_longest_time(self):
        self.hass.states.async_set(HUMIDITY, "55")
        await self.start(("after_shower", {**self.inputs, "max_minutes": 0.01}))
        await self.set(HUMIDITY, "82")
        self.assert_unit(UNIT, "Expulsion")
        await self.settle(0.8)
        self.assert_unit(UNIT, "Smart", "medium")

    async def test_mode_changed_by_hand_stays(self):
        self.hass.states.async_set(HUMIDITY, "55")
        await self.start(("after_shower", self.inputs))
        await self.set(HUMIDITY, "82")
        self.units.show(UNIT, "Auto", "low")
        await self.set(HUMIDITY, "60")
        self.assert_unit(UNIT, "Auto", "low")

    async def test_restart_does_not_leave_the_units_running(self):
        self.hass.states.async_set(HUMIDITY, "60")
        self.units.show(UNIT, "Expulsion", "high")
        await self.start(
            ("after_shower", self.inputs),
            last_triggered=dt_util.utcnow() - timedelta(minutes=5),
            restarted=True,
        )
        self.assert_unit(UNIT, "Smart")

    async def test_restart_leaves_a_mode_chosen_by_hand(self):
        self.hass.states.async_set(HUMIDITY, "60")
        self.units.show(UNIT, "Expulsion", "high")
        await self.start(
            ("after_shower", self.inputs),
            last_triggered=dt_util.utcnow() - timedelta(hours=5),
            restarted=True,
        )
        self.assert_unit(UNIT, "Expulsion")


def at(**delta) -> str:
    """Return the time of day this long from now."""
    return (dt_util.now() + timedelta(**delta)).strftime("%H:%M:%S")


class NightTest(BlueprintTest):
    inputs = {"night_entity": SLEEP}

    async def test_follows_the_entity(self):
        self.hass.states.async_set(SLEEP, "off")
        await self.start(("night_mode", self.inputs))
        await self.set(SLEEP, "on")
        self.assert_unit(UNIT, "Night")
        self.assert_unit(OTHER, "Off")
        await self.set(SLEEP, "off")
        self.assert_unit(UNIT, "Smart")

    async def test_other_mode_during_the_night_stays(self):
        self.hass.states.async_set(SLEEP, "off")
        await self.start(("night_mode", self.inputs))
        await self.set(SLEEP, "on")
        self.units.show(UNIT, "Auto")
        await self.settle()
        self.assert_unit(UNIT, "Auto")
        await self.set(SLEEP, "off")
        self.assert_unit(UNIT, "Auto")

    async def test_turned_on_during_the_night(self):
        self.hass.states.async_set(SLEEP, "on")
        await self.start(("night_mode", self.inputs))
        # By another automation, then by a person.
        self.units.show(OTHER, "Smart")
        await self.settle()
        self.assert_unit(OTHER, "Night")
        self.units.show(OTHER, "Off")
        self.units.show(OTHER, "Smart", context=Context(user_id="someone"))
        await self.settle()
        self.assert_unit(OTHER, "Smart")

    async def test_clock_evening(self):
        await self.start(
            ("night_mode", {"night_start": at(seconds=2), "night_end": at(hours=8)})
        )
        self.assert_unit(UNIT, "Smart")
        await self.settle(2.5)
        self.assert_unit(UNIT, "Night")

    async def test_clock_morning(self):
        self.units.show(UNIT, "Night")
        await self.start(
            (
                "night_mode",
                {
                    "night_start": at(hours=-8),
                    "night_end": at(seconds=2),
                    "day_mode": "Auto",
                },
            )
        )
        self.assert_unit(UNIT, "Night")
        await self.settle(2.5)
        self.assert_unit(UNIT, "Auto")

    async def test_restart_at_the_set_time(self):
        self.hass.states.async_set(SLEEP, "on")
        await self.start(("night_mode", self.inputs), restarted=True)
        self.assert_unit(UNIT, "Night")


class DryRoomTest(BlueprintTest):
    inputs = {
        "humidity_sensor": HUMIDITY,
        "day_start": "00:00:00",
        "day_end": "00:00:00",
    }
    tick = 1.3

    async def dry(self, **inputs):
        """Start in a humid room and wait for the first check."""
        self.hass.states.async_set(HUMIDITY, "58")
        await self.start(("dry_room", {**self.inputs, **inputs}))
        await self.settle(self.tick)

    async def test_dries_and_puts_back(self):
        await self.dry()
        self.assert_unit(UNIT, "Expulsion", "medium")
        self.assert_unit(OTHER, "Off")
        await self.set(HUMIDITY, "52")
        self.assert_unit(UNIT, "Expulsion")
        await self.set(HUMIDITY, "50")
        self.assert_unit(UNIT, "Smart", "medium")

    async def test_chosen_mode_and_speed(self):
        await self.dry(dry_mode="ManualHeatRecovery", dry_fan="high")
        self.assert_unit(UNIT, "ManualHeatRecovery", "high")

    async def test_nothing_between_the_two_values(self):
        self.hass.states.async_set(HUMIDITY, "53")
        await self.start(("dry_room", self.inputs))
        await self.settle(self.tick)
        self.assert_unit(UNIT, "Smart")

    async def test_nothing_outside_the_hours(self):
        await self.dry(day_start=at(hours=1), day_end=at(hours=2))
        self.assert_unit(UNIT, "Smart")

    async def test_mode_changed_by_hand_stays(self):
        await self.dry()
        self.units.show(UNIT, "Auto", "low")
        await self.settle(self.tick)
        self.assert_unit(UNIT, "Auto", "low")
        await self.set(HUMIDITY, "45")
        self.assert_unit(UNIT, "Auto", "low")

    async def test_extraction_chosen_by_hand_stays(self):
        self.units.show(UNIT, "Expulsion", "high")
        await self.dry()
        await self.set(HUMIDITY, "45")
        self.assert_unit(UNIT, "Expulsion", "high")

    async def test_the_day_ends(self):
        # Templates look at the clock once a minute: move it by hand.
        await self.dry(day_start=at(hours=-1), day_end=at(seconds=3))
        self.assert_unit(UNIT, "Expulsion")
        await self.settle(2.5)
        await self.set(HUMIDITY, "57")
        self.assert_unit(UNIT, "Smart", "medium")
        await self.settle(self.tick)
        self.assert_unit(UNIT, "Smart")

    async def test_schedule_at_the_end_of_the_day_wins(self):
        await self.dry()
        self.hass.states.async_set(HUMIDITY, "45")
        self.units.show(UNIT, "Night", "low")
        await self.settle()
        self.assert_unit(UNIT, "Night", "low")

    async def test_turned_off_meanwhile(self):
        await self.dry()
        self.units.show(UNIT, "Off")
        await self.set(HUMIDITY, "45")
        self.assert_unit(UNIT, "Off")
        self.units.show(UNIT, "Expulsion")
        await self.settle()
        self.assert_unit(UNIT, "Smart", "medium")

    async def test_held_by_the_damp_air_protection(self):
        self.units.show(UNIT, "Off", "low", held=("Smart", "medium"))
        await self.dry()
        self.assertEqual(self.hass.states.get(UNIT).attributes["held_mode"], "Smart")
        self.units.release(UNIT)
        await self.settle(self.tick)
        self.assert_unit(UNIT, "Expulsion")

    async def test_restart_while_drying(self):
        self.hass.states.async_set(HUMIDITY, "52")
        self.units.show(UNIT, "Expulsion", "medium")
        await self.start(
            ("dry_room", {**self.inputs, "restart_mode": "Surveillance"}),
            last_triggered=dt_util.utcnow() - timedelta(hours=5),
            restarted=True,
        )
        self.assert_unit(UNIT, "Surveillance")

    async def test_edited_while_drying(self):
        self.hass.states.async_set(HUMIDITY, "52")
        self.units.show(UNIT, "Expulsion", "medium")
        await self.start(
            ("dry_room", self.inputs),
            last_triggered=dt_util.utcnow() - timedelta(hours=5),
        )
        self.assert_unit(UNIT, "Expulsion")
        self.hass.bus.async_fire("automation_reloaded")
        await self.settle()
        self.assert_unit(UNIT, "Smart")


class DryRoomWaterTest(BlueprintTest):
    """The humidity sensor belongs to a device that measures the temperature too."""

    inputs = {**DryRoomTest.inputs, "check_hours": 0}
    tick = DryRoomTest.tick

    async def asyncSetUp(self):
        await super().asyncSetUp()
        entry = ConfigEntry(
            data={},
            discovery_keys=MappingProxyType({}),
            domain="test",
            minor_version=1,
            options={},
            source="user",
            title="Test",
            unique_id=None,
            version=1,
            **({"subentries_data": None} if HAS_SUBENTRIES else {}),
        )
        self.hass.config_entries._entries[entry.entry_id] = entry
        device = dr.async_get(self.hass).async_get_or_create(
            config_entry_id=entry.entry_id, identifiers={("test", "bath")}
        )
        for name in ("humidity", "humidity_average", "temperature"):
            self.add_sensor(device, name)
        self.temperature = self.add_sensor(device, "temperature_average")
        self.notices = []
        self.events = []

        async def notify(call):
            self.notices.append(call.data)

        self.hass.services.async_register("persistent_notification", "create", notify)
        self.hass.bus.async_listen(
            "ambientika_alert", lambda event: self.events.append(event.data)
        )

    def add_sensor(self, device, name):
        entity = er.async_get(self.hass).async_get_or_create(
            "sensor", "test", name, suggested_object_id=f"bath_{name}"
        )
        er.async_get(self.hass).async_update_entity(
            entity.entity_id, device_id=device.id
        )
        # The plain sensors read something else, so using them would show.
        self.measure(entity.entity_id, 5)
        return entity.entity_id

    def measure(self, entity_id, value, unit="°C"):
        temperature = "temperature" in entity_id
        self.hass.states.async_set(
            entity_id,
            str(value),
            {
                "device_class": "temperature" if temperature else "humidity",
                "unit_of_measurement": unit if temperature else "%",
            },
        )

    async def read(self, humidity, temperature, unit="°C"):
        self.measure(self.temperature, temperature, unit)
        self.measure("sensor.bath_humidity_average", humidity)
        await self.settle()

    async def dry(self, **inputs):
        await self.start(
            (
                "dry_room",
                {
                    **self.inputs,
                    "humidity_sensor": "sensor.bath_humidity_average",
                    **inputs,
                },
            )
        )
        await self.settle(self.tick)

    async def test_cold_air_on_the_sensor_does_not_keep_it_running(self):
        await self.read(62, 21)
        await self.dry()
        self.assert_unit(UNIT, "Expulsion")
        # 60 % at 18 °C is still 50.3 % at 21 °C, and 59 % is 49.5 %.
        await self.read(60, 18)
        self.assert_unit(UNIT, "Expulsion")
        await self.read(59, 18)
        self.assert_unit(UNIT, "Smart")
        # The cold sensor reads more than the start value: do not start again.
        await self.settle(self.tick)
        self.assert_unit(UNIT, "Smart")
        self.assertEqual(self.notices, [])

    async def test_fahrenheit(self):
        await self.read(62, 69.8, "°F")
        await self.dry()
        await self.read(60, 64.4, "°F")
        self.assert_unit(UNIT, "Expulsion")
        await self.read(59, 64.4, "°F")
        self.assert_unit(UNIT, "Smart")

    async def test_gives_up_and_notifies(self):
        """The readings of a real living room, no drier after hours."""
        await self.read(62, 21)
        await self.dry(check_hours=2)
        self.assert_unit(UNIT, "Expulsion")
        await self.read(75.5, 18)
        await self.settle(1.5)
        self.assert_unit(UNIT, "Smart", "medium")
        [notice] = self.notices
        self.assertIn("After 2 hours", notice["message"])
        self.assertIn("holds 11.6 g/m³", notice["message"])
        self.assertIn("was 11.3 at", notice["message"])
        [event] = self.events
        self.assertEqual((event["type"], event["active"]), ("not_drying", True))
        # Not again on the same day, even after the pause for the sensor.
        await self.settle(3)
        self.assert_unit(UNIT, "Smart")

    async def test_goes_on_while_it_works(self):
        await self.read(62, 21)
        await self.dry(check_hours=2)
        await self.read(65, 18)
        await self.settle(1.5)
        self.assert_unit(UNIT, "Expulsion")
        self.assertEqual(self.notices, [])
        await self.read(59, 18)
        self.assert_unit(UNIT, "Smart")

    async def test_a_unit_turned_off_is_not_a_failure(self):
        await self.read(62, 21)
        await self.dry(check_hours=2)
        self.units.show(UNIT, "Off")
        await self.settle(1.5)
        self.assertEqual(self.notices, [])


class OpenWindowsTest(BlueprintTest):
    """The readings of a real living room on a winter morning."""

    CO2 = "sensor.room_co2"
    PERSON = "person.someone"
    PHONE = "notify.phone"
    tick = 1.3
    inputs = {
        "humidity_sensor": "sensor.room_humidity",
        "temperature_sensor": "sensor.room_temperature",
        "outdoor_humidity": "sensor.outdoor_humidity",
        "outdoor_temperature": "sensor.outdoor_temperature",
        "co2_sensor": CO2,
        "windows": [WINDOW],
        "notify_targets": [PHONE],
        "air_minutes": 2,
        "day_start": "00:00:00",
        "day_end": "23:59:59",
    }

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.sent = []
        self.shown = {}

        async def send(call):
            self.sent.append((call.data["entity_id"], call.data["message"]))

        async def create(call):
            self.shown[call.data["notification_id"]] = call.data["message"]

        async def dismiss(call):
            self.shown.pop(call.data["notification_id"])

        services = self.hass.services
        services.async_register("notify", "send_message", send)
        services.async_register("persistent_notification", "create", create)
        services.async_register("persistent_notification", "dismiss", dismiss)
        self.read()
        self.hass.states.async_set(WINDOW, "off")
        self.hass.states.async_set(self.PERSON, "home")

    def read(self, room=(69, 20.5), outdoors=(97, -1), co2=2469, unit="°C"):
        states = self.hass.states
        for name, (humidity, temperature) in (("room", room), ("outdoor", outdoors)):
            states.async_set(f"sensor.{name}_humidity", str(humidity))
            states.async_set(
                f"sensor.{name}_temperature",
                str(temperature),
                {"unit_of_measurement": unit},
            )
        states.async_set(self.CO2, str(co2))

    async def run_it(self, last_triggered=None, **inputs):
        await self.start(
            ("open_windows", {**self.inputs, **inputs}), last_triggered=last_triggered
        )
        await self.settle(self.tick)

    async def test_open_then_close(self):
        await self.run_it()
        [(phones, message)] = self.sent
        self.assertEqual(phones, [self.PHONE])
        self.assertIn("for 2 minutes: the room is at 69 %, 2469 ppm CO₂,", message)
        self.assertEqual(list(self.shown.values()), [message])
        await self.set(WINDOW, "on")
        self.assertEqual(len(self.sent), 1)
        await self.settle(2.2)
        self.assertIn("open for 2 minutes", self.sent[1][1])
        self.assertEqual(list(self.shown.values()), [self.sent[1][1]])
        await self.set(WINDOW, "off")
        self.assertEqual(self.shown, {})
        # The room is still humid, but it was aired a moment ago.
        await self.settle(self.tick)
        self.assertEqual(len(self.sent), 2)

    async def test_closed_before_the_time(self):
        await self.run_it()
        await self.set(WINDOW, "on")
        await self.set(WINDOW, "off")
        self.assertEqual(self.shown, {})
        await self.settle(2.2)
        self.assertEqual(len(self.sent), 1)

    async def test_quiet(self):
        """Each of these alone is enough to stay quiet."""
        for case, change in {
            "not humid": lambda: self.read(room=(58, 20.5)),
            "little CO₂": lambda: self.read(co2=1100),
            "no CO₂ reading": lambda: self.read(co2="unavailable"),
            "damp outdoors": lambda: self.read(outdoors=(90, 17)),
            "no outdoor reading": lambda: self.read(outdoors=("unknown", -1)),
            "nobody home": lambda: self.hass.states.async_set(self.PERSON, "away"),
            "already open": lambda: self.hass.states.async_set(WINDOW, "on"),
        }.items():
            with self.subTest(case):
                await self.asyncTearDown()
                await self.asyncSetUp()
                change()
                await self.run_it(people=[self.PERSON])
                self.assertEqual(self.sent, [])

    async def test_quiet_outside_the_hours(self):
        await self.run_it(day_start=at(hours=1), day_end=at(hours=2))
        self.assertEqual(self.sent, [])

    async def test_pause_survives_a_restart(self):
        await self.run_it(last_triggered=dt_util.utcnow() - timedelta(hours=3))
        self.assertEqual(self.sent, [])

    async def test_again_after_the_pause(self):
        await self.run_it(last_triggered=dt_util.utcnow() - timedelta(hours=5))
        self.assertEqual(len(self.sent), 1)

    async def test_only_the_required_sensors(self):
        """Also in °F: 90 % at 63 °F is damp, 97 % at 30 °F is dry."""
        optional = {"co2_sensor": "", "windows": [], "notify_targets": []}
        self.read(room=(69, 69), outdoors=(90, 63), unit="°F")
        await self.run_it(**optional)
        self.assertEqual(self.shown, {})
        self.read(room=(69, 69), outdoors=(97, 30), unit="°F")
        await self.settle(self.tick)
        [message] = self.shown.values()
        self.assertIn("the room is at 69 %, and", message)
        self.assertEqual(self.sent, [])


class HelpersTest(BlueprintTest):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.hass.states.async_set(HUMIDITY, "55")
        self.hass.states.async_set(WINDOW, "off")
        self.hass.states.async_set(SLEEP, "off")

    async def start_all(self):
        await self.start(
            ("window_open", WindowTest.inputs),
            ("after_shower", ShowerTest.inputs),
            ("night_mode", NightTest.inputs),
        )


class TogetherTest(HelpersTest):
    async def test_window_opened_after_the_shower(self):
        await self.start_all()
        await self.set(HUMIDITY, "82")
        await self.set(WINDOW, "on")
        self.assert_unit(UNIT, "Off")
        await self.set(HUMIDITY, "55")
        self.assert_unit(UNIT, "Off")
        await self.set(WINDOW, "off")
        self.assert_unit(UNIT, "Smart", "medium")

    async def test_night_ends_during_the_shower(self):
        await self.start_all()
        await self.set(SLEEP, "on")
        await self.set(HUMIDITY, "82")
        await self.set(SLEEP, "off")
        self.assert_unit(UNIT, "Expulsion")
        await self.set(HUMIDITY, "55")
        self.assert_unit(UNIT, "Smart", "medium")

    async def test_night_starts_while_the_window_is_open(self):
        await self.start_all()
        await self.set(WINDOW, "on")
        await self.set(SLEEP, "on")
        self.assert_unit(UNIT, "Off")
        await self.set(WINDOW, "off")
        self.assert_unit(UNIT, "Night")

    # Older versions forget between iterations which units are already back.
    @unittest.skipIf(MAJOR_VERSION < 2026, "variables in loops are not kept")
    async def test_next_shower_while_a_unit_is_still_off(self):
        self.units.show(OTHER, "Auto")
        await self.start_all()
        await self.set(HUMIDITY, "82")
        self.units.show(UNIT, "Off", "high")
        await self.set(HUMIDITY, "55")
        await self.set(HUMIDITY, "82")
        self.assert_unit(OTHER, "Expulsion")
        await self.set(HUMIDITY, "55")
        self.assert_unit(OTHER, "Auto", "medium")
        self.assert_unit(UNIT, "Off")

    async def test_night_ends_while_the_window_is_open(self):
        await self.start_all()
        await self.set(SLEEP, "on")
        await self.set(WINDOW, "on")
        await self.set(SLEEP, "off")
        await self.set(WINDOW, "off")
        self.assert_unit(UNIT, "Smart")


class DampAirTest(HelpersTest):
    """The damp air protection holds a unit back: slowed down, then stopped."""

    async def test_window_turns_a_held_unit_off(self):
        for shown in ("ManualHeatRecovery", "Off"):
            with self.subTest(shown):
                self.units.show(UNIT, shown, "low", held=("Smart", "medium"))
                if not self.hass.states.get("automation.window_open"):
                    await self.start_all()
                await self.set(WINDOW, "on")
                self.assert_unit(UNIT, "Off")
                self.assertNotIn("held_mode", self.hass.states.get(UNIT).attributes)
                await self.set(WINDOW, "off")
                self.assert_unit(UNIT, "Smart", "medium")

    async def test_shower_does_not_change_what_a_held_unit_goes_back_to(self):
        self.units.show(UNIT, "ManualHeatRecovery", "low", held=("Smart", "medium"))
        await self.start_all()
        await self.set(HUMIDITY, "82")
        self.assert_unit(UNIT, "ManualHeatRecovery", "low")
        await self.set(HUMIDITY, "55")
        self.units.release(UNIT)
        await self.settle()
        self.assert_unit(UNIT, "Smart", "medium")

    async def test_held_during_the_shower(self):
        for shown in ("ManualHeatRecovery", "Off"):
            with self.subTest(shown):
                self.units.show(UNIT, "Smart")
                self.units.show(OTHER, "Auto")
                if not self.hass.states.get("automation.after_shower"):
                    await self.start_all()
                await self.set(HUMIDITY, "82")
                self.units.show(UNIT, shown, "low", held=("Expulsion", "high"))
                await self.set(HUMIDITY, "55")
                # The other unit does not have to wait for it.
                self.assert_unit(OTHER, "Auto", "medium")
                self.units.release(UNIT)
                await self.settle()
                self.assert_unit(UNIT, "Smart", "medium")

    async def test_timed_extraction_runs_while_held(self):
        self.units.show(UNIT, "Off", "low", held=("Smart", "medium"))
        await self.start(
            ("after_shower", {**ShowerTest.inputs, "boost_mode": "TimedExpulsion"})
        )
        await self.set(HUMIDITY, "82")
        self.assert_unit(UNIT, "TimedExpulsion")
        self.assert_unit(OTHER, "Off")
        await self.set(HUMIDITY, "55")
        self.units.release(UNIT)
        await self.settle()
        self.assert_unit(UNIT, "Smart", "medium")

    async def test_night_begins_and_ends_while_held(self):
        self.units.show(UNIT, "ManualHeatRecovery", "low", held=("Smart", "medium"))
        await self.start_all()
        await self.set(SLEEP, "on")
        self.assertEqual(self.hass.states.get(UNIT).attributes["held_mode"], "Night")
        await self.set(SLEEP, "off")
        self.units.release(UNIT)
        await self.settle()
        self.assert_unit(UNIT, "Smart")


class FilesTest(unittest.TestCase):
    def test_import_address_matches_the_file(self):
        for path in BLUEPRINTS.glob("*.yaml"):
            source = load_yaml(str(path))["blueprint"]["source_url"]
            name = path.relative_to(path.parents[3])
            self.assertTrue(source.endswith(f"/blob/main/{name}"), source)

    def test_panel_forms_match_the_blueprints(self):
        """The panel describes the inputs again in automations.json."""
        root = Path(__file__).parent.parent
        forms = json.loads((root / "frontend/src/automations.json").read_text())
        self.assertEqual(set(forms), {path.stem for path in BLUEPRINTS.glob("*.yaml")})
        for name, fields in forms.items():
            blueprint = load_yaml(str(BLUEPRINTS / f"{name}.yaml"))["blueprint"]
            inputs = blueprint["input"]
            self.assertEqual({field["key"] for field in fields}, set(inputs), name)
            for field in fields:
                with self.subTest(f"{name}.{field['key']}"):
                    source = inputs[field["key"]]
                    selector = source["selector"]
                    if field.get("optional"):
                        self.assertFalse(source["default"])
                    else:
                        self.assertEqual(field.get("default"), source.get("default"))
                    if field["type"] == "number":
                        number = selector["number"]
                        self.assertEqual(field["min"], number["min"])
                        self.assertEqual(field["max"], number["max"])
                        self.assertEqual(field["unit"], number["unit_of_measurement"])
                    elif "options" in field:
                        options = selector["select"]["options"]
                        self.assertEqual(
                            field["options"], [option["value"] for option in options]
                        )
                    elif "domains" in field:
                        entity = selector["entity"]["filter"][0]
                        for key, filter_key in (
                            ("domains", "domain"),
                            ("classes", "device_class"),
                        ):
                            wanted = entity.get(filter_key)
                            if isinstance(wanted, str):
                                wanted = [wanted]
                            self.assertEqual(field.get(key), wanted)


if __name__ == "__main__":
    unittest.main()
