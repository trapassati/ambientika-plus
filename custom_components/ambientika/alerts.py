"""Alerts for problems that need the user: dirty filter, offline device, cloud down.

Each alert is a Home Assistant repair issue (Settings > Repairs), so it shows
up with a badge without any setup, and goes away by itself once the problem is
gone. Every change also fires an `ambientika_alert` event, which automations
can use to send a push notification.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from .const import DOMAIN

EVENT_ALERT = "ambientika_alert"

OFFLINE_AFTER = timedelta(minutes=30)
CLOUD_DOWN_AFTER = timedelta(minutes=15)

ALERT_FILTER = "filter"
ALERT_OFFLINE = "offline"
ALERT_CLOUD = "cloud"

MISSING_STATUS = "missing_status"


class AlertManager:
    """Raise and clear the repair issues of one Ambientika account."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Initialize the alert state."""
        self.hass = hass
        self.entry_id = entry_id
        self._offline_since: dict[str, datetime] = {}
        self._cloud_down_since: datetime | None = None
        self._active: dict[str, dict[str, Any]] = {}

    @property
    def active(self) -> list[dict[str, Any]]:
        """Return the alerts that are currently raised."""
        return list(self._active.values())

    @callback
    def async_update(
        self,
        devices: Iterable[Any],
        statuses: Mapping[str, Mapping[str, Any] | None],
        errors: Mapping[str, str],
        now: datetime | None = None,
    ) -> None:
        """Bring the alerts in line with the latest poll."""
        now = now or dt_util.utcnow()
        devices = list(devices)

        # The cloud is down when no device answered and none of the failures
        # is the cloud saying "this device has not reported in".
        cloud_failed = bool(devices) and all(
            statuses.get(d.serial_number) is None
            and errors.get(d.serial_number) not in (None, MISSING_STATUS)
            for d in devices
        )
        if cloud_failed:
            self._cloud_down_since = self._cloud_down_since or now
            if now - self._cloud_down_since >= CLOUD_DOWN_AFTER:
                self._raise(
                    ALERT_CLOUD,
                    None,
                    since=self._cloud_down_since,
                    placeholders={
                        "minutes": str(_minutes(now - self._cloud_down_since))
                    },
                )
            # Without the cloud nothing is known about the devices: keep the
            # device alerts as they are until it answers again.
            return

        self._cloud_down_since = None
        self._clear(ALERT_CLOUD, None)

        for device in devices:
            serial = device.serial_number
            status = statuses.get(serial)

            if status is None:
                since = self._offline_since.setdefault(serial, now)
                if now - since >= OFFLINE_AFTER:
                    self._raise(ALERT_OFFLINE, device, since=since)
                continue

            self._offline_since.pop(serial, None)
            self._clear(ALERT_OFFLINE, device)

            if _filter_is_bad(status.get("filters_status")):
                self._raise(ALERT_FILTER, device, fixable=True)
            else:
                self._clear(ALERT_FILTER, device)

    @callback
    def async_filter_reset(self, device: Any) -> None:
        """Clear the filter alert right after a successful reset."""
        self._clear(ALERT_FILTER, device)

    @callback
    def async_clear_all(self) -> None:
        """Remove every alert of this account, for example on unload."""
        for issue_id in list(self._active):
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        self._active.clear()
        self._offline_since.clear()
        self._cloud_down_since = None

    def _issue_id(self, kind: str, device: Any | None) -> str:
        if device is None:
            return f"{kind}_{self.entry_id}"
        return f"{kind}_{device.serial_number}"

    def _raise(
        self,
        kind: str,
        device: Any | None,
        *,
        since: datetime | None = None,
        fixable: bool = False,
        placeholders: dict[str, str] | None = None,
    ) -> None:
        issue_id = self._issue_id(kind, device)
        name = device.name if device is not None else ""
        serial = device.serial_number if device is not None else None
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue_id,
            is_fixable=fixable,
            is_persistent=False,
            severity=ir.IssueSeverity.ERROR
            if kind == ALERT_CLOUD
            else ir.IssueSeverity.WARNING,
            translation_key=f"{kind}_alert",
            translation_placeholders={"device": name, **(placeholders or {})},
            data={"entry_id": self.entry_id, "serial_number": serial, "device": name},
        )
        if issue_id in self._active:
            return
        alert = {
            "type": kind,
            "device": name or None,
            "serial_number": serial,
            "since": (since or dt_util.utcnow()).isoformat(),
        }
        self._active[issue_id] = alert
        self.hass.bus.async_fire(
            EVENT_ALERT, {**alert, "active": True, "entry_id": self.entry_id}
        )

    def _clear(self, kind: str, device: Any | None) -> None:
        issue_id = self._issue_id(kind, device)
        if (alert := self._active.pop(issue_id, None)) is None:
            return
        ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        self.hass.bus.async_fire(
            EVENT_ALERT, {**alert, "active": False, "entry_id": self.entry_id}
        )


def _filter_is_bad(value: Any) -> bool:
    """Return whether the reported filter status asks for cleaning."""
    name = getattr(value, "name", value)
    return str(name).lower() == "bad"


def _minutes(delta: timedelta) -> int:
    return int(delta.total_seconds() // 60)
