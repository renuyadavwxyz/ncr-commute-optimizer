"""Core logic: sample travel times, build history, pick the best departure."""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from .config import WEEKDAYS, Config, Window
from .providers import Provider, ProviderError
from .store import Row

MIN_HISTORY = 3          # samples needed before history influences a slot
FULL_TRUST_HISTORY = 6   # samples at which history weighs as much as the forecast
GOOD_ENOUGH_MIN = 5      # slots within this many minutes of the best are "good"


# ---------------------------------------------------------------- time helpers

def slot_of(local: datetime, window: Window) -> str:
    start = local.replace(hour=window.earliest.hour, minute=window.earliest.minute, second=0, microsecond=0)
    offset = max(0, int((local - start).total_seconds() // 60))
    snapped = start + timedelta(minutes=offset - offset % window.step_minutes)
    return snapped.strftime("%H:%M")


def departure_slots(window: Window, day: date, tz) -> list[datetime]:
    t = datetime.combine(day, window.earliest, tzinfo=tz)
    end = datetime.combine(day, window.latest, tzinfo=tz)
    out = []
    while t <= end:
        out.append(t)
        t += timedelta(minutes=window.step_minutes)
    return out


def in_window(window: Window, local: datetime) -> bool:
    start = datetime.combine(local.date(), window.earliest, tzinfo=local.tzinfo)
    end = datetime.combine(local.date(), window.latest, tzinfo=local.tzinfo)
    # allow a few minutes of slack: scheduled CI jobs are often late
    return start - timedelta(minutes=5) <= local <= end + timedelta(minutes=10)


def make_row(cfg: Config, provider: Provider, window: Window, depart_local: datetime, now_utc: datetime) -> Row:
    origin, dest = cfg.endpoints(window.direction)
    result = provider.travel_time(origin, dest, None if depart_local <= now_utc else depart_local)
    return Row(
        recorded_at=now_utc.astimezone(timezone.utc).isoformat(timespec="seconds"),
        provider=provider.name,
        window=window.id,
        direction=window.direction,
        depart_local=depart_local.strftime("%Y-%m-%d %H:%M"),
        weekday=WEEKDAYS[depart_local.weekday()],
        slot=slot_of(depart_local, window),
        duration_s=result.duration_s,
        free_flow_s=result.free_flow_s,
        distance_m=result.distance_m,
    )


# ---------------------------------------------------------------- data collection

def collect_live(cfg: Config, provider: Provider, now: datetime) -> list[Row]:
    """One live sample for every window we are currently inside."""
    local = now.astimezone(cfg.tz)
    rows = []
    for w in cfg.windows:
        if w.runs_on(local.weekday()) and in_window(w, local):
            rows.append(make_row(cfg, provider, w, local, now))
    return rows


def forecast_window(cfg: Config, provider: Provider, window: Window, day: date, now: datetime) -> list[Row]:
    """Ask the provider for predicted travel time at every remaining slot of the window."""
    rows, errors = [], []
    for depart in departure_slots(window, day, cfg.tz):
        if depart < now:
            continue
        try:
            rows.append(make_row(cfg, provider, window, depart, now))
        except ProviderError as exc:
            errors.append(f"{depart:%H:%M}: {exc}")
    if errors and not rows:
        raise ProviderError("; ".join(errors))
    return rows


# ---------------------------------------------------------------- history

@dataclass
class SlotStats:
    n: int
    median: float
    p90: float
    best: float


def _p90(values: list[float]) -> float:
    if len(values) == 1:
        return values[0]
    return statistics.quantiles(values, n=10, method="inclusive")[-1]


def history_stats(observations: list[Row], window_id: str, weekday: str | None = None,
                  provider: str | None = None) -> dict[str, SlotStats]:
    buckets: dict[str, list[float]] = {}
    for r in observations:
        if r.window != window_id or (weekday and r.weekday != weekday) or (provider and r.provider != provider):
            continue
        buckets.setdefault(r.slot, []).append(r.minutes)
    return {
        slot: SlotStats(n=len(v), median=statistics.median(v), p90=_p90(v), best=min(v))
        for slot, v in sorted(buckets.items())
    }


# ---------------------------------------------------------------- recommendation

@dataclass
class Candidate:
    slot: str
    forecast_min: float | None
    history: SlotStats | None
    expected_min: float
    pessimistic_min: float
    arrival: str
    arrives_in_time: bool = True


@dataclass
class Recommendation:
    window: Window
    day: str
    candidates: list[Candidate]
    best: Candidate | None
    worst: Candidate | None
    good_slots: list[str] = field(default_factory=list)
    note: str = ""

    @property
    def saving_min(self) -> float:
        if not self.best or not self.worst:
            return 0.0
        return self.worst.expected_min - self.best.expected_min


def _blend(forecast: float | None, hist: SlotStats | None) -> tuple[float, float]:
    """Return (expected, pessimistic) minutes for one slot."""
    has_hist = hist is not None and hist.n >= MIN_HISTORY
    if forecast is None and not has_hist:
        raise ValueError("no data")
    if forecast is None:
        return hist.median, hist.p90
    if not has_hist:
        return forecast, forecast * 1.15
    k = min(hist.n, FULL_TRUST_HISTORY) / FULL_TRUST_HISTORY
    expected = (forecast + k * hist.median) / (1 + k)
    return expected, max(expected, hist.p90)


def recommend(window: Window, day: date, forecasts: list[Row], observations: list[Row], tz,
              now: datetime | None = None) -> Recommendation:
    """Pick the departure slot with the lowest expected travel time.

    Uses today's provider forecast where available, blended with your own history for the
    same weekday and slot. If `arrive_by` is set, only slots whose pessimistic arrival
    (history p90, or forecast + 15%) beats the deadline are eligible.
    """
    weekday = WEEKDAYS[day.weekday()]
    day_s = day.isoformat()
    todays = {r.slot: r.minutes for r in forecasts if r.window == window.id and r.date == day_s}
    stats = history_stats(observations, window.id, weekday)

    candidates = []
    for depart in departure_slots(window, day, tz):
        slot = depart.strftime("%H:%M")
        f, h = todays.get(slot), stats.get(slot)
        try:
            expected, pessimistic = _blend(f, h)
        except ValueError:
            continue
        arrival = depart + timedelta(minutes=expected)
        ok = True
        if window.arrive_by:
            deadline = datetime.combine(day, window.arrive_by, tzinfo=tz)
            ok = depart + timedelta(minutes=pessimistic) <= deadline
        candidates.append(Candidate(slot, f, h, round(expected, 1), round(pessimistic, 1),
                                    arrival.strftime("%H:%M"), ok))

    rec = Recommendation(window=window, day=day_s, candidates=candidates, best=None, worst=None)
    if not candidates:
        rec.note = "No forecast or history yet for this window."
        return rec

    pool = candidates
    if now is not None:
        local_now = now.astimezone(tz)
        upcoming = [c for c in candidates
                    if local_now.date() < day or (local_now.date() == day and c.slot >= local_now.strftime("%H:%M"))]
        if upcoming:
            pool = upcoming
        else:
            rec.note = "Today's window is over — showing what was best."

    eligible = [c for c in pool if c.arrives_in_time]
    if not eligible:
        rec.note = f"No departure reliably arrives by {window.arrive_by:%H:%M}; showing fastest overall."
        eligible = pool
    rec.best = min(eligible, key=lambda c: (c.expected_min, c.pessimistic_min))
    rec.worst = max(pool, key=lambda c: c.expected_min)
    rec.good_slots = [c.slot for c in eligible if c.expected_min <= rec.best.expected_min + GOOD_ENOUGH_MIN]
    if rec.best.slot in (window.earliest.strftime("%H:%M"), window.latest.strftime("%H:%M")) and not rec.note:
        rec.note = "The best slot is at the edge of your window — widening it may find an even faster time."
    return rec


def fmt_minutes(m: float) -> str:
    m = round(m)
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m}m"


def format_message(route_name: str, rec: Recommendation) -> str:
    w = rec.window
    if not rec.best:
        return f"{w.label}: {rec.note}"
    lines = [
        f"🚗 {route_name} — {w.label} ({rec.day})",
        f"Best: leave {rec.best.slot} → ~{fmt_minutes(rec.best.expected_min)} (arrive ~{rec.best.arrival})",
    ]
    if len(rec.good_slots) > 1:
        lines.append(f"Also fine: {rec.good_slots[0]}–{rec.good_slots[-1]} (within {GOOD_ENOUGH_MIN} min of best)")
    if rec.worst and rec.saving_min >= 1:
        lines.append(f"Avoid: {rec.worst.slot} (~{fmt_minutes(rec.worst.expected_min)}) — saves {round(rec.saving_min)} min")
    if rec.note:
        lines.append(rec.note)
    return "\n".join(lines)


# ---------------------------------------------------------------- "I can leave any time in the next N minutes"

@dataclass
class FlexOption:
    depart: datetime        # local time
    provider_min: float     # live (for "now") or forecast travel time
    history_min: float | None
    expected_min: float

    @property
    def arrive(self) -> datetime:
        return self.depart + timedelta(minutes=self.expected_min)


@dataclass
class FlexPlan:
    direction: str
    options: list[FlexOption]
    choice: FlexOption
    fastest: FlexOption
    waited_for_saving: bool  # True if we recommend waiting instead of leaving now

    @property
    def saving_vs_now(self) -> float:
        return self.options[0].expected_min - self.choice.expected_min


def guess_direction(cfg: Config, local: datetime) -> str:
    """Direction of the window we're in (or the next one today); before 14:00 assume A→B."""
    upcoming = sorted((w for w in cfg.windows if w.runs_on(local.weekday())
                       and datetime.combine(local.date(), w.latest, tzinfo=local.tzinfo) >= local),
                      key=lambda w: w.earliest)
    if upcoming:
        return upcoming[0].direction
    return "forward" if local.hour < 14 else "reverse"


def _history_for(cfg: Config, observations: list[Row], direction: str, depart: datetime) -> SlotStats | None:
    for w in cfg.windows:
        if w.direction == direction and w.earliest <= depart.time() <= w.latest:
            return history_stats(observations, w.id, WEEKDAYS[depart.weekday()]).get(slot_of(depart, w))
    return None


def plan_flexible(cfg: Config, provider: Provider, now: datetime, observations: list[Row],
                  direction: str | None = None, within: int | None = None,
                  step: int | None = None, min_saving: float | None = None) -> FlexPlan:
    """Check every departure from now to now+within and pick the one with the shortest trip.

    Leaving now wins unless waiting saves at least `min_saving` minutes — a 1-minute gain
    isn't worth sitting around for, and the forecast isn't that precise anyway.
    """
    flex = cfg.flex
    within = flex.within_minutes if within is None else within
    step = flex.step_minutes if step is None else step
    min_saving = flex.min_saving_minutes if min_saving is None else min_saving
    local = now.astimezone(cfg.tz).replace(second=0, microsecond=0)
    direction = direction or guess_direction(cfg, local)
    origin, dest = cfg.endpoints(direction)

    options = []
    for offset in range(0, within + 1, step):
        depart = local + timedelta(minutes=offset)
        try:
            res = provider.travel_time(origin, dest, None if offset == 0 else depart)
        except ProviderError:
            if offset == 0:
                raise
            continue
        provider_min = res.duration_s / 60
        hist = _history_for(cfg, observations, direction, depart)
        # Live "now" is ground truth; history only adjusts future forecasts.
        expected = provider_min if offset == 0 else _blend(provider_min, hist)[0]
        options.append(FlexOption(depart, round(provider_min, 1),
                                  round(hist.median, 1) if hist and hist.n >= MIN_HISTORY else None,
                                  round(expected, 1)))

    now_opt = options[0]
    fastest = min(options, key=lambda o: (o.expected_min, o.depart))
    wait = now_opt.expected_min - fastest.expected_min >= min_saving
    return FlexPlan(direction, options, fastest if wait else now_opt, fastest, wait)


def format_flex(cfg: Config, plan: FlexPlan, within: int) -> str:
    origin, dest = cfg.endpoints(plan.direction)
    c, now_opt = plan.choice, plan.options[0]
    head = f"🚗 {origin.name} → {dest.name} — flexible for the next {within} min"
    if plan.waited_for_saving:
        mins_from_now = round((c.depart - now_opt.depart).total_seconds() / 60)
        lines = [head,
                 f"Leave at {c.depart:%H:%M} (in {mins_from_now} min) → ~{fmt_minutes(c.expected_min)}, arrive ~{c.arrive:%H:%M}",
                 f"Leaving now: ~{fmt_minutes(now_opt.expected_min)} — waiting saves {round(plan.saving_vs_now)} min"]
    else:
        lines = [head, f"Leave now ({c.depart:%H:%M}) → ~{fmt_minutes(c.expected_min)}, arrive ~{c.arrive:%H:%M}"]
        gain = now_opt.expected_min - plan.fastest.expected_min
        if gain >= 1:
            lines.append(f"Waiting until {plan.fastest.depart:%H:%M} saves only {round(gain)} min — not worth it")
        else:
            lines.append("Traffic only gets worse from here")
    lines.append("  " + "  ".join(f"{o.depart:%H:%M} {round(o.expected_min)}m" for o in plan.options))
    return "\n".join(lines)
