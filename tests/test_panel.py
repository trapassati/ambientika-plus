"""Tests for the data behind the panel."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest import TestCase

from homeassistant.core import State

from custom_components.ambientika.panel import mode_periods

START = datetime(2026, 12, 24, 8, tzinfo=UTC)


def _state(minutes: int, state: str = "fan_only", **attributes: object) -> State:
    when = START + timedelta(minutes=minutes)
    return State("climate.living", state, attributes, last_updated=when)


class ModePeriodsTest(TestCase):
    """The recorded states become one entry per change of mode."""

    def test_only_changes_are_kept(self) -> None:
        """New readings do not start a period, a new mode or speed does."""
        periods = mode_periods(
            [
                # The state from before the start counts from the start.
                _state(-30, preset_mode="Smart", fan_mode="low", current_humidity=60),
                _state(5, preset_mode="Smart", fan_mode="low", current_humidity=61),
                _state(10, preset_mode="Smart", fan_mode="medium"),
                _state(20, preset_mode="Expulsion", fan_mode="medium"),
                _state(30, "unavailable"),
                _state(40, "off", preset_mode="Off", fan_mode="medium"),
                _state(50, "off", preset_mode="Off", fan_mode="low"),
            ],
            START,
        )
        self.assertEqual(
            [
                ((p["start"] - START.timestamp()) / 60, p["mode"], p["fan"])
                for p in periods
            ],
            [
                (0, "Smart", "low"),
                (10, "Smart", "medium"),
                (20, "Expulsion", "medium"),
                (30, None, None),
                (40, "Off", None),
            ],
        )

    def test_nothing_recorded(self) -> None:
        """A device without history has no periods."""
        self.assertEqual(mode_periods([], START), [])
