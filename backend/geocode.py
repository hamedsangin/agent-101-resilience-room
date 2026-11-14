"""Where did it happen? Turn the place named in the question into a point and an area on the map.

Uses OpenStreetMap Nominatim (free, no key), limited to the Bolzano area. Results are cached, failures are not,
so a flaky network on one call does not stick for the rest of the demo.
"""
from __future__ import annotations

import logging
import re
import time

import httpx

log = logging.getLogger(__name__)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
BOLZANO_VIEWBOX = "11.28,46.53,11.42,46.45"          # lon/lat box around the city
CITY_CENTRE = {"name": "Bolzano city centre", "lat": 46.49805, "lon": 11.3548}
HEADERS = {"User-Agent": "ResilienceRoom/1.0 (NOI Hackathon 2026 demo)"}
GENERIC = {"", "bolzano", "bozen", "bolzano/bozen", "bozen/bolzano", "city", "city centre", "city center"}

_cache: dict[str, dict] = {}


# OpenStreetMap in Bolzano is tagged in Italian and German: map the English words people type.
SYNONYMS = [
    (r"\b(main |central )?(train|railway|rail) station\b", "stazione"),
    (r"\bbus station\b", "autostazione"),
    (r"\bstation\b", "stazione"),
    (r"\bbridge\b", "ponte"),
    (r"\bsquare\b", "piazza"),
    (r"\bhospital\b", "ospedale"),
    (r"\bstreet\b", "via"),
    (r"\briver\b", "fiume"),
]


def _queries(place: str) -> list[str]:
    """Ways to ask for the same place, most literal first."""
    bare = re.sub(r"\b(bolzano|bozen)\b[/,\s-]*", " ", place, flags=re.I)
    bare = re.sub(r"\s+", " ", bare).strip(" ,-") or place
    italian = bare
    for pattern, word in SYNONYMS:
        italian = re.sub(pattern, word, italian, flags=re.I)
    # "the bridge near Piazza Walther": if the thing itself is unknown, the landmark it is near is close enough
    near = re.search(r"\b(?:near|close to|in front of|next to|behind|opposite|outside|by)\b\s+(.+)", italian, flags=re.I)
    landmark = re.sub(r"^(the|a|an)\s+", "", near.group(1).strip(" ,."), flags=re.I) if near else ""
    out = []
    for q in (f"{place}, Bolzano", f"{bare}, Bolzano", f"{italian}, Bolzano", f"{landmark}, Bolzano" if landmark else ""):
        if not q:
            continue
        if q not in out:
            out.append(q)
    return out


def _ask(q: str) -> list:
    r = httpx.get(
        NOMINATIM_URL,
        params={"q": q, "format": "jsonv2", "limit": 1, "viewbox": BOLZANO_VIEWBOX, "bounded": 1},
        headers=HEADERS,
        timeout=5.0,
    )
    r.raise_for_status()
    return r.json()


def _lookup(place: str) -> dict | None:
    key = place.strip().lower()
    if key in _cache:
        return _cache[key]
    for i, q in enumerate(_queries(place)):
        if i:
            time.sleep(1.0)    # Nominatim's usage policy: at most one request per second
        try:
            hits = _ask(q)
        except Exception as exc:  # network down, rate limit: fall back to the city centre
            log.warning("Geocoding %r failed: %s", q, exc)
            return None
        if hits:
            hit = {"name": hits[0].get("name") or place, "lat": float(hits[0]["lat"]), "lon": float(hits[0]["lon"])}
            _cache[key] = hit
            return hit
    return None


def radius_for(threat: str) -> int:
    """How big the affected area is, by kind of hazard (metres)."""
    t = (threat or "").lower()
    if "heat" in t:
        return 2200        # a heat wave covers the whole Bolzano basin
    if "flood" in t or "rain" in t:
        return 600
    return 200             # accident, broken bridge, blocked road: one spot


def locate(place: str | None, threat: str | None) -> dict:
    """The incident site for the map: {name, lat, lon, radius_m, threat, found, source}."""
    radius = radius_for(threat or "")
    p = (place or "").strip()
    hit = None if p.lower() in GENERIC else _lookup(p)
    if hit:
        return {**hit, "radius_m": radius, "threat": threat or "", "found": True, "source": "nominatim.openstreetmap.org"}
    return {**CITY_CENTRE, "radius_m": radius, "threat": threat or "", "found": False,
            "source": "default (place not found)" if p and p.lower() not in GENERIC else "default"}
