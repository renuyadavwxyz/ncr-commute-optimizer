"""CSV storage. Plain CSV keeps the data diff-able and lets GitHub Actions commit it."""

from __future__ import annotations

import csv
from dataclasses import asdict, dataclass, fields
from pathlib import Path

OBSERVATIONS = "observations.csv"  # live travel times, measured at departure time
FORECASTS = "forecasts.csv"        # provider predictions for future departures


@dataclass
class Row:
    recorded_at: str     # UTC ISO timestamp when we asked the provider
    provider: str
    window: str
    direction: str
    depart_local: str    # "YYYY-MM-DD HH:MM" local wall clock of the departure
    weekday: str         # Mon..Sun
    slot: str            # "HH:MM" departure slot (rounded down to the window step)
    duration_s: int
    free_flow_s: int | None = None
    distance_m: int | None = None

    @property
    def date(self) -> str:
        return self.depart_local[:10]

    @property
    def minutes(self) -> float:
        return self.duration_s / 60


FIELDNAMES = [f.name for f in fields(Row)]


def _to_row(d: dict) -> Row:
    def opt_int(v):
        return int(float(v)) if v not in (None, "") else None

    return Row(
        recorded_at=d["recorded_at"],
        provider=d["provider"],
        window=d["window"],
        direction=d["direction"],
        depart_local=d["depart_local"],
        weekday=d["weekday"],
        slot=d["slot"],
        duration_s=int(float(d["duration_s"])),
        free_flow_s=opt_int(d.get("free_flow_s")),
        distance_m=opt_int(d.get("distance_m")),
    )


def read_rows(data_dir: Path, name: str) -> list[Row]:
    path = Path(data_dir) / name
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return [_to_row(d) for d in csv.DictReader(fh)]


def append_rows(data_dir: Path, name: str, rows: list[Row]) -> None:
    if not rows:
        return
    path = Path(data_dir) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDNAMES)
        if new_file:
            writer.writeheader()
        for r in rows:
            writer.writerow(asdict(r))
