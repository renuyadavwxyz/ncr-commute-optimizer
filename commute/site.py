"""Build the static dashboard (site/ + generated data.json) into an output folder."""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from .config import WEEKDAYS, Config
from .planner import departure_slots, history_stats, recommend
from .store import FORECASTS, OBSERVATIONS, read_rows

SITE_SRC = Path(__file__).resolve().parent.parent / "site"


def _latest_forecast_day(forecasts, window_id: str) -> str | None:
    days = [r.date for r in forecasts if r.window == window_id]
    return max(days) if days else None


def build_data(cfg: Config, data_dir: Path, now: datetime, demo: bool = False) -> dict:
    obs = [r for r in read_rows(data_dir, OBSERVATIONS) if r.direction == cfg.direction]
    fc = [r for r in read_rows(data_dir, FORECASTS) if r.direction == cfg.direction]
    today = now.astimezone(cfg.tz).date()
    windows = []
    for w in cfg.windows:
        # Show today's plan if the window runs today, else the most recent forecast day.
        day_s = today.isoformat() if w.runs_on(today.weekday()) else (_latest_forecast_day(fc, w.id) or today.isoformat())
        day = datetime.fromisoformat(day_s).date()
        rec = recommend(w, day, fc, obs, cfg.tz, now, cfg.direction)
        live_today = [{"slot": r.depart_local[11:], "minutes": round(r.minutes, 1)}
                      for r in obs if r.window == w.id and r.date == day_s]
        # Heatmap: your own measurements once you have them; until then the provider's
        # forecast for the coming week (from `python -m commute profile`).
        heat_rows, heat_source = obs, "measured"
        if not any(r.window == w.id for r in obs):
            heat_rows, heat_source = fc, "forecast"
        heat = {}
        for wd in WEEKDAYS:
            if not w.runs_on(WEEKDAYS.index(wd)):
                continue
            stats = history_stats(heat_rows, w.id, wd)
            if stats:
                heat[wd] = {s: {"n": v.n, "median": round(v.median, 1), "p90": round(v.p90, 1)} for s, v in stats.items()}
        # Best slot per past day, from live samples: "what would have been best"
        per_day: dict[str, list] = {}
        for r in obs:
            if r.window == w.id:
                per_day.setdefault(r.date, []).append(r)
        history_days = []
        for d in sorted(per_day)[-14:]:
            rows = per_day[d]
            b, worst = min(rows, key=lambda r: r.duration_s), max(rows, key=lambda r: r.duration_s)
            history_days.append({"date": d, "weekday": b.weekday, "best_slot": b.slot,
                                 "best_min": round(b.minutes, 1), "worst_slot": worst.slot,
                                 "worst_min": round(worst.minutes, 1), "samples": len(rows)})
        windows.append({
            "id": w.id,
            "label": w.label,
            "direction": cfg.direction,
            "from": cfg.endpoints()[0].name,
            "to": cfg.endpoints()[1].name,
            "earliest": w.earliest.strftime("%H:%M"),
            "latest": w.latest.strftime("%H:%M"),
            "arrive_by": w.arrive_by.strftime("%H:%M") if w.arrive_by else None,
            "slots": [d.strftime("%H:%M") for d in departure_slots(w, day, cfg.tz)],
            "day": day_s,
            "weekday": WEEKDAYS[day.weekday()],
            "best": asdict(rec.best) if rec.best else None,
            "worst": asdict(rec.worst) if rec.worst else None,
            "saving_min": round(rec.saving_min, 1),
            "good_slots": rec.good_slots,
            "note": rec.note,
            "candidates": [
                {"slot": c.slot, "forecast": None if c.forecast_min is None else round(c.forecast_min, 1),
                 "hist_median": c.history.median if c.history else None,
                 "hist_n": c.history.n if c.history else 0,
                 "expected": c.expected_min, "pessimistic": c.pessimistic_min,
                 "arrival": c.arrival, "ok": c.arrives_in_time}
                for c in rec.candidates
            ],
            "live_today": live_today,
            "heatmap": heat,
            "heatmap_source": heat_source,
            "recent_days": history_days,
        })
    return {
        "generated_at": now.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "generated_local": now.astimezone(cfg.tz).strftime("%a %d %b %Y, %H:%M"),
        "route": cfg.route_name,
        "a": cfg.a.name,
        "b": cfg.b.name,
        "provider": "mock (synthetic)" if demo else cfg.provider,
        "demo": demo,
        "observation_count": len(obs),
        "swapped": cfg.swap,
        "flex": {"within": cfg.flex.within_minutes, "step": cfg.flex.step_minutes,
                 "min_saving": cfg.flex.min_saving_minutes},
        "windows": windows,
    }


def build_site(cfg: Config, data_dir: Path, out_dir: Path, now: datetime, demo: bool = False) -> Path:
    out_dir = Path(out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    shutil.copytree(SITE_SRC, out_dir)
    data = build_data(cfg, data_dir, now, demo)
    (out_dir / "data.json").write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    return out_dir
