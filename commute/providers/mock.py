"""Offline provider with a synthetic Delhi-NCR-shaped traffic curve.

Used for tests, local demos and trying the dashboard before you have an API key.
Never mixed with real data: rows it produces are tagged provider="mock".
"""

from __future__ import annotations

import hashlib
import math
from datetime import datetime

from ..config import Place
from .base import Provider, RouteResult

FREE_FLOW_MIN = 58.0


def _bump(minute_of_day: float, centre: float, height: float, width: float) -> float:
    return height * math.exp(-((minute_of_day - centre) ** 2) / (2 * width**2))


def synthetic_minutes(local: datetime, forward: bool, noise: bool = True) -> float:
    """Travel minutes for a departure at `local` time (Asia/Kolkata wall clock)."""
    m = local.hour * 60 + local.minute
    weekday = local.weekday()
    base = 74.0
    if forward:  # A→B: worst around 09:30, smaller evening bump
        peak = _bump(m, 9.5 * 60, 44, 50) + _bump(m, 18.75 * 60, 18, 70)
    else:        # B→A: worst around 18:45
        peak = _bump(m, 9.25 * 60, 16, 60) + _bump(m, 18.75 * 60, 42, 60)
    if weekday == 0:      # Mondays a little worse
        peak *= 1.08
    elif weekday == 4:    # Friday evenings worse
        peak *= 1.12 if m > 15 * 60 else 0.97
    elif weekday >= 5:    # weekends much lighter
        peak *= 0.45
        base = 66.0
    minutes = base + peak
    if noise:
        seed = f"{local:%Y-%m-%d %H:%M}-{forward}".encode()
        u = int.from_bytes(hashlib.sha256(seed).digest()[:4], "big") / 2**32
        minutes *= 0.93 + 0.14 * u
    return max(minutes, FREE_FLOW_MIN)


class MockProvider(Provider):
    name = "mock"

    def __init__(self, now: datetime | None = None, tz=None):
        self._now = now
        self._tz = tz

    def travel_time(self, origin: Place, dest: Place, depart_at: datetime | None) -> RouteResult:
        forward = (origin.lat, origin.lon) < (dest.lat, dest.lon)
        when = depart_at or self._now or datetime.now(self._tz)
        if self._tz is not None:
            when = when.astimezone(self._tz)
        # Forecasts are smoother than reality: no per-sample noise for future departures.
        minutes = synthetic_minutes(when, forward, noise=depart_at is None)
        return RouteResult(duration_s=round(minutes * 60), free_flow_s=round(FREE_FLOW_MIN * 60), distance_m=44_800)
