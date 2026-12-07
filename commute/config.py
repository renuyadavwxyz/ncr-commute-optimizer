"""Load and validate config.toml."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


@dataclass(frozen=True)
class Place:
    name: str
    lat: float
    lon: float


@dataclass(frozen=True)
class Window:
    id: str
    label: str
    earliest: time
    latest: time
    step_minutes: int
    days: tuple[str, ...]
    notify_at: time | None = None
    arrive_by: time | None = None

    def runs_on(self, weekday_index: int) -> bool:
        return WEEKDAYS[weekday_index] in self.days


@dataclass(frozen=True)
class Flex:
    within_minutes: int = 30
    step_minutes: int = 5
    min_saving_minutes: float = 3


@dataclass(frozen=True)
class Config:
    tz: ZoneInfo
    route_name: str
    a: Place
    b: Place
    provider: str
    windows: tuple[Window, ...] = field(default_factory=tuple)
    flex: Flex = field(default_factory=Flex)
    swap: bool = False

    @property
    def direction(self) -> str:
        """'forward' = A→B, 'reverse' = B→A (when swapped)."""
        return "reverse" if self.swap else "forward"

    def endpoints(self, direction: str | None = None) -> tuple[Place, Place]:
        direction = direction or self.direction
        return (self.a, self.b) if direction == "forward" else (self.b, self.a)

    def window(self, window_id: str) -> Window:
        for w in self.windows:
            if w.id == window_id:
                return w
        raise KeyError(f"No window with id {window_id!r} in config")


def _hhmm(value: str | None, where: str) -> time | None:
    if value is None:
        return None
    try:
        hh, mm = value.split(":")
        return time(int(hh), int(mm))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"{where}: expected HH:MM, got {value!r}") from exc


def _place(raw: dict, where: str, env_var: str) -> Place:
    """A place from config, overridable by an env var "Name|lat,lon" (e.g. a GitHub secret),
    so a public repo never has to contain your real home/office coordinates."""
    override = os.environ.get(env_var, "").strip()
    if override:
        try:
            name, coords = override.rsplit("|", 1) if "|" in override else (where, override)
            lat, lon = (float(x) for x in coords.split(","))
            return Place(name=name.strip(), lat=lat, lon=lon)
        except ValueError as exc:
            raise ValueError(f"{env_var}: expected 'Name|lat,lon', e.g. 'Home|28.49,77.08'") from exc
    try:
        return Place(name=str(raw["name"]), lat=float(raw["lat"]), lon=float(raw["lon"]))
    except KeyError as exc:
        raise ValueError(f"{where}: missing {exc.args[0]!r}") from exc


def load_config(path: str | Path = "config.toml") -> Config:
    raw = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    route = raw.get("route", {})
    windows = []
    for i, w in enumerate(raw.get("window", [])):
        where = f"window[{i}]"
        days = tuple(w.get("days", WEEKDAYS))
        bad = [d for d in days if d not in WEEKDAYS]
        if bad:
            raise ValueError(f"{where}: unknown day(s) {bad}; use {WEEKDAYS}")
        win = Window(
            id=w["id"],
            label=w.get("label", w["id"]),
            earliest=_hhmm(w["earliest"], where),
            latest=_hhmm(w["latest"], where),
            step_minutes=int(w.get("step_minutes", 15)),
            days=days,
            notify_at=_hhmm(w.get("notify_at"), where),
            arrive_by=_hhmm(w.get("arrive_by"), where),
        )
        if win.latest <= win.earliest:
            raise ValueError(f"{where}: latest must be after earliest")
        if not 5 <= win.step_minutes <= 60:
            raise ValueError(f"{where}: step_minutes must be between 5 and 60")
        windows.append(win)
    if not windows:
        raise ValueError("config needs at least one [[window]]")
    return Config(
        tz=ZoneInfo(raw.get("timezone", "Asia/Kolkata")),
        route_name=route.get("name", "My commute"),
        a=_place(route.get("a", {}), "route.a", "COMMUTE_A"),
        b=_place(route.get("b", {}), "route.b", "COMMUTE_B"),
        provider=raw.get("provider", {}).get("name", "tomtom"),
        windows=tuple(windows),
        flex=_flex(raw.get("flex", {})),
        swap=bool(route.get("swap", False)),
    )


def _flex(raw: dict) -> Flex:
    f = Flex(
        within_minutes=int(raw.get("within_minutes", 30)),
        step_minutes=int(raw.get("step_minutes", 5)),
        min_saving_minutes=float(raw.get("min_saving_minutes", 3)),
    )
    if not 0 <= f.within_minutes <= 240 or not 1 <= f.step_minutes <= 30:
        raise ValueError("flex: within_minutes must be 0–240 and step_minutes 1–30")
    return f
