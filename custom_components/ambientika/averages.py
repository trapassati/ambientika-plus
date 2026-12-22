"""Averages of the temperature and humidity readings.

The device reverses its airflow about every half minute, so its sensor sees
room air and incoming air in turn and single readings jump. The time-weighted
mean over a sliding window is steady enough for dashboards and automations.
"""

from __future__ import annotations

from collections import deque

WINDOW = 30 * 60.0
# No average until the readings cover this much time.
MIN_COVER = 120.0


class SlidingAverage:
    """Time-weighted mean of the readings of the last half hour."""

    def __init__(self, max_gap: float) -> None:
        """Set how long, in seconds, a reading counts without a newer one."""
        self._max_gap = max_gap
        self._readings: deque[tuple[float, float]] = deque()

    def add(self, value: float | None, now: float) -> None:
        """Record a reading taken at `now` (monotonic seconds)."""
        if isinstance(value, int | float) and not isinstance(value, bool):
            self._readings.append((now, float(value)))
        # The last reading before the window still counts at its beginning.
        while len(self._readings) > 1 and self._readings[1][0] <= now - WINDOW:
            self._readings.popleft()

    def mean(self, now: float) -> float | None:
        """Return the mean at `now`, or None without enough readings."""
        total = covered = 0.0
        readings = list(self._readings)
        ends = [when for when, _ in readings[1:]] + [now]
        for (when, value), end in zip(readings, ends, strict=True):
            end = min(end, when + self._max_gap)
            span = end - max(when, now - WINDOW)
            if span > 0:
                total += value * span
                covered += span
        return round(total / covered, 1) if covered >= MIN_COVER else None
