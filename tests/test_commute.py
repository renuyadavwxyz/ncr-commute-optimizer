import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from commute.config import load_config
from commute.planner import collect_live, format_message, forecast_window, recommend, slot_of
from commute.providers.google import GoogleProvider
from commute.providers.mock import MockProvider
from commute.providers.tomtom import TomTomProvider
from commute.site import build_data
from commute.store import FORECASTS, OBSERVATIONS, Row, append_rows, read_rows

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / "fixtures"
IST = ZoneInfo("Asia/Kolkata")
MONDAY = date(2026, 12, 7)


def row(window, day, slot, minutes, weekday="Mon"):
    return Row("2026-01-01T00:00:00+00:00", "test", window, "forward", f"{day} {slot}", weekday, slot, int(minutes * 60))


class ConfigTest(unittest.TestCase):
    def test_example_config_loads(self):
        cfg = load_config(ROOT / "config.toml")
        self.assertEqual([w.id for w in cfg.windows], ["morning"])
        self.assertEqual(cfg.endpoints(), (cfg.a, cfg.b))

    def test_env_overrides_place(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"COMMUTE_A": "Home|28.1,77.2"}):
            cfg = load_config(ROOT / "config.toml")
        self.assertEqual((cfg.a.name, cfg.a.lat, cfg.a.lon), ("Home", 28.1, 77.2))

    def test_swap_flips_direction(self):
        from dataclasses import replace
        cfg = replace(load_config(ROOT / "config.toml"), swap=True)
        self.assertEqual(cfg.direction, "reverse")
        self.assertEqual(cfg.endpoints(), (cfg.b, cfg.a))

    def test_rejects_bad_window(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.toml"
            p.write_text('[route.a]\nname="a"\nlat=1\nlon=1\n[route.b]\nname="b"\nlat=2\nlon=2\n'
                         '[[window]]\nid="x"\nearliest="10:00"\nlatest="09:00"\n')
            with self.assertRaises(ValueError):
                load_config(p)


class ProviderParsingTest(unittest.TestCase):
    def test_tomtom(self):
        r = TomTomProvider.parse(json.loads((FIX / "tomtom.json").read_text()))
        self.assertEqual((r.duration_s, r.free_flow_s, r.distance_m), (5432, 3502, 44812))

    def test_tomtom_url_encodes_future_departure(self):
        cfg = load_config(ROOT / "config.toml")
        url = TomTomProvider(api_key="k").build_url(cfg.a, cfg.b, datetime(2026, 12, 8, 9, 0, tzinfo=IST))
        self.assertIn("departAt=2026-12-08T09%3A00%3A00%2B05%3A30", url)
        self.assertIn("traffic=true", url)

    def test_google(self):
        r = GoogleProvider.parse(json.loads((FIX / "google.json").read_text()))
        self.assertEqual((r.duration_s, r.free_flow_s, r.distance_m), (5611, 3720, 45120))

    def test_google_body_uses_utc_departure(self):
        cfg = load_config(ROOT / "config.toml")
        body = GoogleProvider.build_body(cfg.a, cfg.b, datetime(2026, 12, 8, 9, 0, tzinfo=IST))
        self.assertEqual(body["departureTime"], "2026-12-08T03:30:00Z")
        self.assertNotIn("departureTime", GoogleProvider.build_body(cfg.a, cfg.b, None))


class PlannerTest(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config(ROOT / "config.toml")
        self.morning = self.cfg.window("morning")

    def test_slot_rounds_down_to_step(self):
        self.assertEqual(slot_of(datetime(2026, 12, 7, 8, 44, tzinfo=IST), self.morning), "08:30")
        self.assertEqual(slot_of(datetime(2026, 12, 7, 6, 58, tzinfo=IST), self.morning), "07:00")

    def test_forecast_skips_past_slots(self):
        now = datetime(2026, 12, 7, 9, 5, tzinfo=IST)
        rows = forecast_window(self.cfg, MockProvider(tz=IST), self.morning, MONDAY, now)
        self.assertEqual(rows[0].slot, "09:15")
        self.assertEqual(rows[-1].slot, "11:00")

    def test_collect_only_inside_window(self):
        p = MockProvider(tz=IST)
        self.assertEqual(len(collect_live(self.cfg, p, datetime(2026, 12, 7, 8, 0, tzinfo=IST))), 1)
        self.assertEqual(collect_live(self.cfg, p, datetime(2026, 12, 7, 13, 0, tzinfo=IST)), [])
        self.assertEqual(collect_live(self.cfg, p, datetime(2026, 12, 6, 8, 0, tzinfo=IST)), [])  # Sunday

    def test_picks_fastest_forecast_slot(self):
        fc = [row("morning", MONDAY, s, m) for s, m in [("07:00", 90), ("07:15", 80), ("07:30", 85)]]
        rec = recommend(self.morning, MONDAY, fc, [], IST)
        self.assertEqual(rec.best.slot, "07:15")
        self.assertEqual(rec.worst.slot, "07:00")
        self.assertAlmostEqual(rec.saving_min, 10)
        self.assertIn("leave 07:15", format_message("R", rec))

    def test_history_pulls_expected_towards_reality(self):
        fc = [row("morning", MONDAY, "07:15", 80), row("morning", MONDAY, "07:30", 82)]
        # On past Mondays 07:15 was always much slower than the forecast says
        hist = [row("morning", MONDAY - timedelta(weeks=k), "07:15", 110) for k in range(1, 7)]
        rec = recommend(self.morning, MONDAY, fc, hist, IST)
        self.assertEqual(rec.best.slot, "07:30")
        by_slot = {c.slot: c for c in rec.candidates}
        self.assertAlmostEqual(by_slot["07:15"].expected_min, 95)  # equal weight after 6 samples

    def test_ignores_slots_that_already_passed(self):
        fc = [row("morning", MONDAY, s, m) for s, m in [("07:00", 70), ("09:00", 100), ("10:00", 90)]]
        rec = recommend(self.morning, MONDAY, fc, [], IST, now=datetime(2026, 12, 7, 8, 40, tzinfo=IST))
        self.assertEqual(rec.best.slot, "10:00")

    def test_arrive_by_excludes_late_departures(self):
        from dataclasses import replace
        from datetime import time
        w = replace(self.morning, arrive_by=time(9, 0))
        fc = [row("morning", MONDAY, "07:00", 95), row("morning", MONDAY, "07:30", 85)]
        rec = recommend(w, MONDAY, fc, [], IST)
        # 07:30 is faster, but 07:30 + 85*1.15 min = 09:07 misses 09:00 on a bad day; 07:00 + 109 min = 08:49 is safe
        self.assertEqual(rec.best.slot, "07:00")


class FakeProvider:
    """Travel minutes keyed by minutes-from-now."""
    name = "fake"

    def __init__(self, now, minutes_by_offset):
        self.now, self.m = now, minutes_by_offset

    def travel_time(self, origin, dest, depart_at):
        from commute.providers import RouteResult
        off = 0 if depart_at is None else int((depart_at - self.now).total_seconds() // 60)
        return RouteResult(int(self.m[off] * 60), None, None)


class FlexibleTest(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config(ROOT / "config.toml")
        self.now = datetime(2026, 12, 7, 19, 20, tzinfo=IST)

    def plan(self, minutes, **kw):
        from commute.planner import plan_flexible
        offsets = dict(zip(range(0, 31, 5), minutes))
        return plan_flexible(self.cfg, FakeProvider(self.now, offsets), self.now, [], **kw)

    def test_waits_when_saving_is_worth_it(self):
        p = self.plan([110, 108, 104, 100, 99, 101, 103])
        self.assertTrue(p.waited_for_saving)
        self.assertEqual(p.choice.depart.strftime("%H:%M"), "19:40")
        self.assertEqual(p.direction, "forward")

    def test_leaves_now_when_saving_is_small(self):
        p = self.plan([100, 99, 99, 98.5, 99, 100, 101])
        self.assertFalse(p.waited_for_saving)
        self.assertEqual(p.choice.depart, self.now)
        self.assertEqual(p.fastest.depart.strftime("%H:%M"), "19:35")

    def test_respects_within_and_direction(self):
        p = self.plan([90, 80, 70, 60, 50, 40, 30], within=10, direction="forward")
        self.assertEqual(len(p.options), 3)
        self.assertEqual(p.choice.depart.strftime("%H:%M"), "19:30")
        self.assertEqual(p.direction, "forward")

    def test_message(self):
        from commute.planner import format_flex
        msg = format_flex(self.cfg, self.plan([110, 108, 104, 100, 99, 101, 103]), 30)
        self.assertTrue(msg.startswith(f"🚗 {self.cfg.a.name} → {self.cfg.b.name}"))
        self.assertIn("Leave at 19:40 (in 20 min)", msg)
        self.assertIn("saves 11 min", msg)


class ProfileTest(unittest.TestCase):
    def test_profile_fills_coming_weekdays_once(self):
        from commute.cli import main
        with tempfile.TemporaryDirectory() as d:
            args = ["--config", str(ROOT / "config.toml"), "--provider", "mock", "--data-dir", d,
                    "--now", "2026-12-07T21:00", "profile", "--days", "7"]
            main(args)
            rows = read_rows(Path(d), FORECASTS)
            self.assertEqual(len({r.date for r in rows}), 5)  # Tue–Fri + next Mon
            self.assertEqual(len(rows), 5 * 17)
            main(args)  # re-running doesn't duplicate
            self.assertEqual(len(read_rows(Path(d), FORECASTS)), 5 * 17)


class StoreAndSiteTest(unittest.TestCase):
    def test_roundtrip_and_site_data(self):
        cfg = load_config(ROOT / "config.toml")
        with tempfile.TemporaryDirectory() as d:
            now = datetime(2026, 12, 7, 6, 0, tzinfo=IST)
            fc = forecast_window(cfg, MockProvider(tz=IST), cfg.window("morning"), MONDAY, now)
            append_rows(Path(d), FORECASTS, fc)
            append_rows(Path(d), OBSERVATIONS, [row("morning", MONDAY - timedelta(weeks=1), "07:00", 75)])
            self.assertEqual(len(read_rows(Path(d), FORECASTS)), len(fc))
            data = build_data(cfg, Path(d), now.astimezone(timezone.utc))
            morning = data["windows"][0]
            self.assertIsNotNone(morning["best"])
            self.assertEqual(len(morning["candidates"]), 17)
            json.dumps(data)  # must be serialisable


if __name__ == "__main__":
    unittest.main()
