from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from typing import Any
import httpx

from .base import (
    BOLZANO_LAT,
    BOLZANO_LON,
    ToolResult,
    is_snapshot_mode,
    load_snapshot,
    save_snapshot,
)

logger = logging.getLogger(__name__)

OVERPASS_MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.openstreetmap.fr/api/interpreter",
]


def haversine_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate distance in meters between two lat/lon coordinates."""
    r = 6371000  # Earth radius in meters
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return round(r * c, 1)


def execute_overpass_query(query: str, snapshot_filename: str) -> tuple[dict[str, Any], bool]:
    """Execute query with mirror rotation and snapshot fallback."""
    if is_snapshot_mode():
        cached = load_snapshot(snapshot_filename)
        if cached is not None:
            return cached, True

    last_error: Exception | None = None
    for mirror in OVERPASS_MIRRORS:
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(mirror, data={"data": query})
                resp.raise_for_status()
                data = resp.json()
                save_snapshot(snapshot_filename, data)
                return data, False
        except Exception as e:
            last_error = e
            logger.warning(f"Overpass mirror {mirror} failed: {e}. Trying next mirror.")

    cached = load_snapshot(snapshot_filename)
    if cached is not None:
        return cached, True

    raise RuntimeError(f"All Overpass mirrors failed: {last_error}")


def fetch_cooling_resources() -> tuple[dict[str, Any], bool]:
    """
    Fetch cooling resources within Bolzano: drinking fountains, shaded parks,
    and air-conditioned public buildings.
    """
    query = f"""
    [out:json][timeout:25];
    (
      node["amenity"="drinking_water"](around:4000,{BOLZANO_LAT},{BOLZANO_LON});
      nwr["amenity"~"library|community_centre"](around:4000,{BOLZANO_LAT},{BOLZANO_LON});
      nwr["shop"~"mall|department_store"](around:4000,{BOLZANO_LAT},{BOLZANO_LON});
      nwr["leisure"="park"](around:4000,{BOLZANO_LAT},{BOLZANO_LON});
    );
    out center 150;
    """
    return execute_overpass_query(query, "overpass_bolzano_venues_combined.json")


def analyze_infrastructure(
    raw_data: dict[str, Any],
    event_lat: float = BOLZANO_LAT,
    event_lon: float = BOLZANO_LON,
) -> dict[str, Any]:
    """Parse cooling facilities, distance to event ground, and Article 3 wheelchair access."""
    elements = raw_data.get("elements", [])
    fountains: list[dict[str, Any]] = []
    shelters: list[dict[str, Any]] = []
    parks: list[dict[str, Any]] = []

    for el in elements:
        tags = el.get("tags", {})
        lat = el.get("lat") or el.get("center", {}).get("lat")
        lon = el.get("lon") or el.get("center", {}).get("lon")
        if lat is None or lon is None:
            continue

        dist_m = haversine_distance_m(event_lat, event_lon, lat, lon)
        name = tags.get("name") or tags.get("description") or f"Facility #{el.get('id')}"
        wheelchair = tags.get("wheelchair", "unknown")

        item = {
            "id": el.get("id"),
            "name": name,
            "lat": lat,
            "lon": lon,
            "distance_m": dist_m,
            "wheelchair": wheelchair,
        }

        amenity = tags.get("amenity", "")
        leisure = tags.get("leisure", "")
        shop = tags.get("shop", "")

        if amenity == "drinking_water":
            fountains.append(item)
        elif amenity in ("library", "community_centre") or shop in ("mall", "department_store"):
            shelters.append(item)
        elif leisure == "park":
            parks.append(item)

    # Sort each by distance to event ground
    fountains.sort(key=lambda x: x["distance_m"])
    shelters.sort(key=lambda x: x["distance_m"])
    parks.sort(key=lambda x: x["distance_m"])

    # Walkable <= 500m (Article 3)
    walkable_fountains = [f for f in fountains if f["distance_m"] <= 500]
    walkable_shelters = [s for s in shelters if s["distance_m"] <= 500]
    walkable_parks = [p for p in parks if p["distance_m"] <= 500]

    # Wheelchair-verified counts (Article 3)
    step_free_shelters = [s for s in walkable_shelters if s["wheelchair"] in ("yes", "designated")]

    return {
        "event_coordinates": {"lat": event_lat, "lon": event_lon},
        "total_drinking_fountains": len(fountains),
        "walkable_fountains_under_500m": len(walkable_fountains),
        "total_cooling_shelters": len(shelters),
        "walkable_shelters_under_500m": len(walkable_shelters),
        "step_free_walkable_shelters": len(step_free_shelters),
        "total_shaded_parks": len(parks),
        "walkable_parks_under_500m": len(walkable_parks),
        "sample_walkable_fountains": walkable_fountains[:5],
        "sample_walkable_shelters": walkable_shelters[:5],
    }


def get_venues_tool_result(
    event_lat: float = BOLZANO_LAT,
    event_lon: float = BOLZANO_LON,
) -> ToolResult:
    """Entrypoint for Operations/Venues staff data tool."""
    raw_data, is_snapshot = fetch_cooling_resources()
    analysis = analyze_infrastructure(raw_data, event_lat=event_lat, event_lon=event_lon)

    summary = (
        f"Venues & Cooling: {analysis['walkable_fountains_under_500m']} drinking fountains, "
        f"{analysis['walkable_shelters_under_500m']} public cooling shelters, and "
        f"{analysis['walkable_parks_under_500m']} parks within 500m walking radius "
        f"({analysis['total_drinking_fountains']} fountains and {analysis['total_cooling_shelters']} cooling buildings citywide)."
    )

    return ToolResult(
        sub_department_id="venues",
        source="overpass",
        summary=summary,
        value=analysis,
        fetched_at=datetime.now(timezone.utc).isoformat(),
        is_snapshot=is_snapshot,
    )
