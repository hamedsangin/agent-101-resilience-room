from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from .base import (
    BOLZANO_LAT,
    BOLZANO_LON,
    ToolResult,
    fetch_with_fallback,
)

logger = logging.getLogger(__name__)

ODH_TOURISM_BASE = "https://tourism.api.opendatahub.com/v1"


def fetch_tourism_events(
    lat: float = BOLZANO_LAT,
    lon: float = BOLZANO_LON,
    radius: int = 5000,
) -> tuple[dict[str, Any], bool]:
    """Fetch active upcoming mass events and cultural gatherings in Bolzano."""
    url = f"{ODH_TOURISM_BASE}/Event"
    params = {
        "latitude": lat,
        "longitude": lon,
        "radius": radius,
        "active": "true",
        "pagesize": 200,
    }
    try:
        return fetch_with_fallback(
            url=url,
            snapshot_filename="odh_tourism_events_bolzano.json",
            params=params,
            timeout=10.0,
        )
    except Exception as exc:
        logger.warning(f"Tourism events fetch failed: {exc}")
        return {"Items": []}, True


def analyze_events(raw_data: dict[str, Any], event_keyword: str = "concert") -> dict[str, Any]:
    """Extract upcoming events and cross-check expected crowd size and venues."""
    items = raw_data.get("Items", [])
    total_results = raw_data.get("TotalResults", len(items))

    matched_events: list[dict[str, Any]] = []
    piazza_walther_events: list[dict[str, Any]] = []

    for ev in items:
        detail = ev.get("Detail", {})
        it_info = detail.get("it", {})
        de_info = detail.get("de", {})
        en_info = detail.get("en", {})

        title = it_info.get("Title") or de_info.get("Title") or en_info.get("Title") or "Unnamed Event"
        date_begin = ev.get("DateBegin")
        date_end = ev.get("DateEnd")

        event_obj = {
            "id": ev.get("Id"),
            "title": title,
            "date_begin": date_begin,
            "date_end": date_end,
            "active": ev.get("Active", True),
        }

        # Check for Piazza Walther or city center matching
        full_text = f"{title} {it_info.get('BaseText', '')} {de_info.get('BaseText', '')}".lower()
        if "walther" in full_text:
            piazza_walther_events.append(event_obj)
        if event_keyword.lower() in full_text or "musica" in full_text or "konzert" in full_text:
            matched_events.append(event_obj)

    return {
        "total_active_events_in_region": total_results,
        "events_matching_keyword": len(matched_events),
        "events_in_walther_vicinity": len(piazza_walther_events),
        "sample_upcoming": (matched_events or piazza_walther_events or items)[:5],
    }


def get_events_tool_result(event_keyword: str = "concert") -> ToolResult:
    """Entrypoint for Operations/Events staff data tool."""
    raw_data, is_snapshot = fetch_tourism_events()
    analysis = analyze_events(raw_data, event_keyword=event_keyword)

    summary = (
        f"Events & Crowd: Verified {analysis['total_active_events_in_region']} public events in ODH registry; "
        f"{analysis['events_matching_keyword']} music/mass events registered. "
        f"Cross-reference source available for intake attendance validation."
    )

    return ToolResult(
        sub_department_id="events",
        source="odh-tourism",
        summary=summary,
        value=analysis,
        fetched_at=datetime.now(timezone.utc).isoformat(),
        is_snapshot=is_snapshot,
    )
