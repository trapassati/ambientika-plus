"""Tests for the Ambientika alerts (repair issues and events)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

from custom_components.ambientika.alerts import (
    CLOUD_DOWN_AFTER,
    EVENT_ALERT,
    OFFLINE_AFTER,
    AlertManager,
)

T0 = datetime(2026, 12, 21, 8, 0, tzinfo=UTC)
SALA = SimpleNamespace(serial_number="AAA1", name="Sala")
BAGNO = SimpleNamespace(serial_number="BBB2", name="Bagno")


def _ok(filters: str = "Good") -> dict:
    return {"filters_status": filters}


class AlertManagerTest(TestCase):
    """Verify when alerts are raised and cleared."""

    def setUp(self) -> None:
        """Patch the issue registry."""
        patcher = patch("custom_components.ambientika.alerts.ir")
        self.ir = patcher.start()
        self.addCleanup(patcher.stop)
        self.hass = MagicMock()
        self.alerts = AlertManager(self.hass, "entry1")

    def _created(self) -> list[str]:
        """Return the created issue ids."""
        return [c.args[2] for c in self.ir.async_create_issue.call_args_list]

    def _deleted(self) -> list[str]:
        """Return the deleted issue ids."""
        return [c.args[2] for c in self.ir.async_delete_issue.call_args_list]

    def _events(self) -> list[tuple[str, str | None, bool]]:
        """Return the fired alert events."""
        return [
            (c.args[1]["type"], c.args[1]["device"], c.args[1]["active"])
            for c in self.hass.bus.async_fire.call_args_list
            if c.args[0] == EVENT_ALERT
        ]

    def test_dirty_filter_raises_a_fixable_issue_once(self) -> None:
        """Dirty filter raises a fixable issue once."""
        for minute in range(3):
            self.alerts.async_update(
                [SALA], {"AAA1": _ok("Bad")}, {}, T0 + timedelta(minutes=minute)
            )
        self.assertEqual(self._created(), ["filter_AAA1"] * 3)
        self.assertTrue(self.ir.async_create_issue.call_args.kwargs["is_fixable"])
        self.assertEqual(self._events(), [("filter", "Sala", True)])

        self.alerts.async_update([SALA], {"AAA1": _ok("Good")}, {}, T0)
        self.assertEqual(self._deleted(), ["filter_AAA1"])
        self.assertEqual(self._events()[-1], ("filter", "Sala", False))
        self.assertEqual(self.alerts.active, [])

    def test_filter_reset_clears_the_issue(self) -> None:
        """Filter reset clears the issue."""
        self.alerts.async_update([SALA], {"AAA1": _ok("Bad")}, {}, T0)
        self.alerts.async_filter_reset(SALA)
        self.assertEqual(self._deleted(), ["filter_AAA1"])

    def test_offline_device_waits_before_raising(self) -> None:
        """Offline device waits before raising."""
        statuses = {"AAA1": _ok(), "BBB2": None}
        errors = {"BBB2": "missing_status"}
        self.alerts.async_update([SALA, BAGNO], statuses, errors, T0)
        self.alerts.async_update(
            [SALA, BAGNO], statuses, errors, T0 + OFFLINE_AFTER - timedelta(seconds=1)
        )
        self.assertEqual(self._created(), [])

        self.alerts.async_update([SALA, BAGNO], statuses, errors, T0 + OFFLINE_AFTER)
        self.assertEqual(self._created(), ["offline_BBB2"])
        self.assertEqual(self.alerts.active[0]["since"], T0.isoformat())

        self.alerts.async_update(
            [SALA, BAGNO], {"AAA1": _ok(), "BBB2": _ok()}, {}, T0 + OFFLINE_AFTER * 2
        )
        self.assertEqual(self._deleted(), ["offline_BBB2"])

    def test_short_outage_raises_nothing(self) -> None:
        """Short outage raises nothing."""
        self.alerts.async_update(
            [BAGNO], {"BBB2": None}, {"BBB2": "missing_status"}, T0
        )
        self.alerts.async_update(
            [BAGNO], {"BBB2": _ok()}, {}, T0 + timedelta(minutes=5)
        )
        self.alerts.async_update(
            [BAGNO], {"BBB2": None}, {"BBB2": "missing_status"}, T0 + OFFLINE_AFTER
        )
        self.assertEqual(self._created(), [])

    def test_cloud_down_raises_one_account_issue_not_device_ones(self) -> None:
        """Cloud down raises one account issue not device ones."""
        statuses = {"AAA1": None, "BBB2": None}
        errors = {"AAA1": "exception:ClientConnectorError", "BBB2": "http:502"}
        self.alerts.async_update([SALA, BAGNO], statuses, errors, T0)
        self.alerts.async_update([SALA, BAGNO], statuses, errors, T0 + CLOUD_DOWN_AFTER)
        self.alerts.async_update(
            [SALA, BAGNO], statuses, errors, T0 + OFFLINE_AFTER * 2
        )
        self.assertEqual(set(self._created()), {"cloud_entry1"})
        self.assertEqual(self._events(), [("cloud", None, True)])

        self.alerts.async_update([SALA, BAGNO], {"AAA1": _ok(), "BBB2": _ok()}, {}, T0)
        self.assertEqual(self._deleted(), ["cloud_entry1"])

    def test_all_devices_missing_status_is_not_a_cloud_outage(self) -> None:
        """All devices missing status is not a cloud outage."""
        errors = {"AAA1": "missing_status", "BBB2": "missing_status"}
        self.alerts.async_update(
            [SALA, BAGNO], {"AAA1": None, "BBB2": None}, errors, T0 + CLOUD_DOWN_AFTER
        )
        self.alerts.async_update(
            [SALA, BAGNO],
            {"AAA1": None, "BBB2": None},
            errors,
            T0 + CLOUD_DOWN_AFTER * 4,
        )
        self.assertNotIn("cloud_entry1", self._created())
        self.assertEqual(sorted(self._created()), ["offline_AAA1", "offline_BBB2"])

    def test_clear_all_removes_every_issue(self) -> None:
        """Clear all removes every issue."""
        self.alerts.async_update([SALA], {"AAA1": _ok("Bad")}, {}, T0)
        self.alerts.async_clear_all()
        self.assertEqual(self._deleted(), ["filter_AAA1"])
        self.assertEqual(self.alerts.active, [])
