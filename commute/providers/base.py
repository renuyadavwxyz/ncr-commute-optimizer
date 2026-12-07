"""Common interface every traffic provider implements."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime

from ..config import Place


class ProviderError(RuntimeError):
    pass


@dataclass(frozen=True)
class RouteResult:
    duration_s: int          # travel time with traffic
    free_flow_s: int | None  # travel time with no traffic, if the provider reports it
    distance_m: int | None


class Provider:
    name = "base"

    def travel_time(self, origin: Place, dest: Place, depart_at: datetime | None) -> RouteResult:
        """Travel time leaving at `depart_at` (timezone-aware), or right now if None."""
        raise NotImplementedError


def http_json(url: str, *, body: dict | None = None, headers: dict | None = None, timeout: int = 20) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Accept": "application/json", **(headers or {})})
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:500]
        raise ProviderError(f"HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise ProviderError(f"network error: {exc.reason}") from exc
