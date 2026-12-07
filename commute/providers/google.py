"""Google Maps Routes API (computeRoutes) — https://developers.google.com/maps/documentation/routes

Traffic-aware requests are billed under the "Compute Routes Pro" SKU; check its free
monthly cap before increasing polling frequency. Needs env var GOOGLE_MAPS_API_KEY.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone

from ..config import Place
from .base import Provider, ProviderError, RouteResult, http_json

URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
FIELD_MASK = "routes.duration,routes.staticDuration,routes.distanceMeters"


def _seconds(value: str | None) -> int | None:
    return int(float(value.rstrip("s"))) if value else None


class GoogleProvider(Provider):
    name = "google"

    def __init__(self, api_key: str | None = None):
        self.api_key = api_key or os.environ.get("GOOGLE_MAPS_API_KEY", "")
        if not self.api_key:
            raise ProviderError("GOOGLE_MAPS_API_KEY is not set")

    @staticmethod
    def build_body(origin: Place, dest: Place, depart_at: datetime | None) -> dict:
        def loc(p: Place) -> dict:
            return {"location": {"latLng": {"latitude": p.lat, "longitude": p.lon}}}

        body = {
            "origin": loc(origin),
            "destination": loc(dest),
            "travelMode": "DRIVE",
            "routingPreference": "TRAFFIC_AWARE_OPTIMAL",
            "computeAlternativeRoutes": False,
        }
        if depart_at is not None:
            body["departureTime"] = depart_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return body

    @staticmethod
    def parse(payload: dict) -> RouteResult:
        routes = payload.get("routes") or []
        if not routes:
            raise ProviderError(f"unexpected Google response: {str(payload)[:300]}")
        r = routes[0]
        return RouteResult(
            duration_s=_seconds(r["duration"]),
            free_flow_s=_seconds(r.get("staticDuration")),
            distance_m=r.get("distanceMeters"),
        )

    def travel_time(self, origin: Place, dest: Place, depart_at: datetime | None) -> RouteResult:
        payload = http_json(
            URL,
            body=self.build_body(origin, dest, depart_at),
            headers={"X-Goog-Api-Key": self.api_key, "X-Goog-FieldMask": FIELD_MASK},
        )
        return self.parse(payload)
