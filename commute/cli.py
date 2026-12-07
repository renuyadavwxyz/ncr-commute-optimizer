"""Command line entry point: python -m commute <command>"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import load_config
from .notify import send
from .planner import (collect_live, departure_slots, in_window, forecast_window, format_flex, format_message, make_row,
                      plan_flexible, recommend)
from .providers import ProviderError, get_provider
from .providers.mock import MockProvider
from .site import build_site
from .store import FORECASTS, OBSERVATIONS, append_rows, read_rows


def _now(args) -> datetime:
    if args.now:
        dt = datetime.fromisoformat(args.now)
        return dt if dt.tzinfo else dt.replace(tzinfo=load_config(args.config).tz)
    return datetime.now(timezone.utc)


def _provider(cfg, args, now):
    name = args.provider or cfg.provider
    return get_provider(name, now=now, tz=cfg.tz) if name == "mock" else get_provider(name)


def cmd_collect(cfg, args, now) -> int:
    local = now.astimezone(cfg.tz)
    if not any(w.runs_on(local.weekday()) and in_window(w, local) for w in cfg.windows):
        print("[collect] not inside any commute window right now — nothing recorded")
        return 0
    rows = collect_live(cfg, _provider(cfg, args, now), now)
    append_rows(args.data_dir, OBSERVATIONS, rows)
    for r in rows:
        print(f"[collect] {r.window} {r.depart_local}: {r.minutes:.0f} min")
    if not rows:
        print("[collect] not inside any commute window right now — nothing recorded")
    return 0


def _plan(cfg, args, now, window, notify: bool) -> None:
    local = now.astimezone(cfg.tz)
    rows = forecast_window(cfg, _provider(cfg, args, now), window, local.date(), now)
    append_rows(args.data_dir, FORECASTS, rows)
    print(f"[forecast] {window.id}: {len(rows)} departure slots")
    rec = recommend(window, local.date(), read_rows(args.data_dir, FORECASTS),
                    read_rows(args.data_dir, OBSERVATIONS), cfg.tz, now, cfg.direction)
    msg = format_message(cfg.route_name, rec)
    print(msg)
    if notify:
        channels = send(msg)
        print(f"[notify] sent via {', '.join(channels) or 'no channel configured'}")


def cmd_forecast(cfg, args, now) -> int:
    windows = [cfg.window(args.window)] if args.window else cfg.windows
    for w in windows:
        _plan(cfg, args, now, w, notify=args.notify)
    return 0


def cmd_recommend(cfg, args, now) -> int:
    local = now.astimezone(cfg.tz)
    fc, obs = read_rows(args.data_dir, FORECASTS), read_rows(args.data_dir, OBSERVATIONS)
    for w in cfg.windows:
        print(format_message(cfg.route_name, recommend(w, local.date(), fc, obs, cfg.tz, now, cfg.direction)))
        print()
    return 0


def cmd_run(cfg, args, now) -> int:
    """What the scheduled job calls: record a live sample if inside a window, and send
    the day's plan once per window when its notify_at time has passed."""
    status = cmd_collect(cfg, args, now)
    local = now.astimezone(cfg.tz)
    planned_today = {r.window for r in read_rows(args.data_dir, FORECASTS) if r.date == local.date().isoformat()}
    for w in cfg.windows:
        if not w.runs_on(local.weekday()) or w.id in planned_today:
            continue
        latest = datetime.combine(local.date(), w.latest, tzinfo=cfg.tz)
        due = w.notify_at is None or local.time() >= w.notify_at
        if due and local < latest:
            try:
                _plan(cfg, args, now, w, notify=not args.no_notify)
            except ProviderError as exc:
                print(f"[forecast] {w.id} failed: {exc}", file=sys.stderr)
                status = 1
    return status


def cmd_leave(cfg, args, now) -> int:
    """I can leave any time in the next N minutes — when exactly?"""
    within = args.within if args.within is not None else cfg.flex.within_minutes
    plan = plan_flexible(cfg, _provider(cfg, args, now), now, read_rows(args.data_dir, OBSERVATIONS),
                         within=within, step=args.step)
    msg = format_flex(cfg, plan, within)
    print(msg)
    if args.notify:
        print(f"[notify] sent via {', '.join(send(msg)) or 'no channel configured'}")
    return 0


def cmd_profile(cfg, args, now) -> int:
    """Real data on day one: ask the provider for every slot of the coming days.

    Providers predict future departures from their own historical traffic, so this gives
    a realistic weekday x time profile of your route before you've collected anything.
    """
    provider = _provider(cfg, args, now)
    local = now.astimezone(cfg.tz)
    have = {(r.date, r.window, r.direction) for r in read_rows(args.data_dir, FORECASTS)}
    total = 0
    for k in range(0 if args.include_today else 1, args.days + 1):
        day = (local + timedelta(days=k)).date()
        for w in cfg.windows:
            if not w.runs_on(day.weekday()) or (day.isoformat(), w.id, cfg.direction) in have:
                continue
            rows = forecast_window(cfg, provider, w, day, now)
            append_rows(args.data_dir, FORECASTS, rows)
            total += len(rows)
            best = min(rows, key=lambda r: r.duration_s)
            worst = max(rows, key=lambda r: r.duration_s)
            print(f"[profile] {day:%a %d %b} {w.id}: best {best.slot} ({best.minutes:.0f} min), "
                  f"worst {worst.slot} ({worst.minutes:.0f} min)")
    print(f"[profile] {total} predictions saved to {args.data_dir}/{FORECASTS}")
    return 0


def load_dotenv(path: Path = Path(".env")) -> None:
    """Read KEY=value lines from .env (git-ignored) without overriding real env vars."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def cmd_build_site(cfg, args, now) -> int:
    out = build_site(cfg, args.data_dir, args.out, now, demo=args.demo)
    print(f"[site] wrote {out}/")
    return 0


def cmd_demo(cfg, args, now) -> int:
    """Fill a separate folder with synthetic data so you can see the dashboard offline."""
    data_dir = Path(args.data_dir)
    for name in (OBSERVATIONS, FORECASTS):
        (data_dir / name).unlink(missing_ok=True)
    local_now = now.astimezone(cfg.tz)
    obs, fc = [], []
    for back in range(args.days, -1, -1):
        day = (local_now - timedelta(days=back)).date()
        for w in cfg.windows:
            if not w.runs_on(day.weekday()):
                continue
            for depart in departure_slots(w, day, cfg.tz):
                if depart > now:
                    break
                p = MockProvider(now=depart, tz=cfg.tz)
                obs.append(make_row(cfg, p, w, depart, depart))
            if back == 0:
                morning = datetime.combine(day, w.earliest, tzinfo=cfg.tz) - timedelta(hours=1)
                fc += forecast_window(cfg, MockProvider(tz=cfg.tz), w, day, min(morning, now))
    append_rows(data_dir, OBSERVATIONS, obs)
    append_rows(data_dir, FORECASTS, fc)
    print(f"[demo] {len(obs)} synthetic samples, {len(fc)} forecast slots in {data_dir}/")
    build_site(cfg, data_dir, args.out, now, demo=True)
    print(f"[demo] dashboard in {args.out}/ — run: python -m http.server -d {args.out} 8000")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="commute", description=__doc__)
    p.add_argument("--config", default="config.toml")
    p.add_argument("--data-dir", type=Path, default=Path("data"))
    p.add_argument("--provider", help="override provider from config (tomtom|google|mock)")
    p.add_argument("--swap", action="store_true", help="travel B → A instead of A → B (flips config's swap)")
    p.add_argument("--now", help="pretend it is this time (ISO, local tz if no offset) — for testing")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("collect", help="record live travel time for windows we are inside now")
    f = sub.add_parser("forecast", help="predict every slot of today's windows and recommend")
    f.add_argument("--window")
    f.add_argument("--notify", action="store_true")
    sub.add_parser("recommend", help="print today's recommendation from stored data")
    r = sub.add_parser("run", help="scheduled job: collect + plan/notify when due")
    r.add_argument("--no-notify", action="store_true")
    lv = sub.add_parser("leave", help="I can leave any time in the next N minutes — when exactly?")
    lv.add_argument("--within", type=int, help="minutes of flexibility (default: [flex] in config)")
    lv.add_argument("--step", type=int, help="check every N minutes (default: [flex] in config)")
    lv.add_argument("--notify", action="store_true", help="also send to Telegram/ntfy")
    pr = sub.add_parser("profile", help="fetch real predicted travel times for every slot of the coming days")
    pr.add_argument("--days", type=int, default=7)
    pr.add_argument("--include-today", action="store_true")
    b = sub.add_parser("build-site", help="build the dashboard")
    b.add_argument("--out", type=Path, default=Path("_site"))
    b.add_argument("--demo", action="store_true")
    d = sub.add_parser("demo", help="generate synthetic data + dashboard (no API key needed)")
    d.add_argument("--days", type=int, default=28)
    d.add_argument("--out", type=Path, default=Path("_site"))

    args = p.parse_args(argv)
    load_dotenv()
    if args.cmd == "demo" and args.data_dir == Path("data"):
        args.data_dir = Path("demo-data")  # never mix synthetic rows into real data
    cfg = load_config(args.config)
    if args.swap:
        cfg = replace(cfg, swap=not cfg.swap)
    now = _now(args)
    handler = {"collect": cmd_collect, "forecast": cmd_forecast, "recommend": cmd_recommend,
               "run": cmd_run, "leave": cmd_leave, "profile": cmd_profile, "build-site": cmd_build_site, "demo": cmd_demo}[args.cmd]
    try:
        return handler(cfg, args, now)
    except ProviderError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
