"""TomTom Routing API — https://docs.tomtom.com/routing-api/

Uses live traffic for "now" and TomTom's historic traffic model for future departures.
Needs env var TOMTOM_API_KEY.
"""

from __future__ import annotations

import os
import urllib.parse
from datetime import datetime

from ..config import Place
from .base import Provider, ProviderError, RouteResult, http_json

BASE = "https://api.tomtom.com/routing/1/calculateRoute"


class TomTomProvider(Provider):
    name = "tomtom"

    def __init__(self, api_key: str | None = None):
        self.api_key = api_key or os.environ.get("TOMTOM_API_KEY", "")
        if not self.api_key:
            raise ProviderError("TOMTOM_API_KEY is not set")

    def build_url(self, origin: Place, dest: Place, depart_at: datetime | None) -> str:
        params = {
            "key": self.api_key,
            "traffic": "true",
            "travelMode": "car",
            "routeType": "fastest",
            "computeTravelTimeFor": "all",
            "departAt": depart_at.isoformat(timespec="seconds") if depart_at else "now",
        }
        locs = f"{origin.lat},{origin.lon}:{dest.lat},{dest.lon}"
        return f"{BASE}/{locs}/json?{urllib.parse.urlencode(params)}"

    @staticmethod
    def parse(payload: dict) -> RouteResult:
        try:
            s = payload["routes"][0]["summary"]
        except (KeyError, IndexError) as exc:
            raise ProviderError(f"unexpected TomTom response: {str(payload)[:300]}") from exc
        return RouteResult(
            duration_s=int(s["travelTimeInSeconds"]),
            free_flow_s=s.get("noTrafficTravelTimeInSeconds"),
            distance_m=s.get("lengthInMeters"),
        )

    def travel_time(self, origin: Place, dest: Place, depart_at: datetime | None) -> RouteResult:
        return self.parse(http_json(self.build_url(origin, dest, depart_at)))
