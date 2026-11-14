from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from .base import ToolResult, fetch_with_fallback

logger = logging.getLogger(__name__)

GTFS_BASE = "https://gtfs.api.opendatahub.com/v1/realtime/sta-time-tables"


def fetch_transit_alerts() -> tuple[dict[str, Any], bool]:
    """Fetch realtime service alerts from STA GTFS-RT."""
    url = f"{GTFS_BASE}/service-alerts"
    return fetch_with_fallback(
        url=url,
        snapshot_filename="gtfs_rt_service_alerts.json",
        timeout=10.0,
    )


def fetch_trip_updates() -> tuple[dict[str, Any], bool]:
    """Fetch realtime trip delays and cancellations."""
    url = f"{GTFS_BASE}/trip-updates"
    return fetch_with_fallback(
        url=url,
        snapshot_filename="gtfs_rt_trip_updates.json",
        timeout=10.0,
    )


def analyze_transit(alerts_data: dict[str, Any], trip_data: dict[str, Any]) -> dict[str, Any]:
    """Extract disruption alerts and average schedule delay."""
    alert_entities = alerts_data.get("entity", [])
    active_alerts: list[str] = []

    for item in alert_entities:
        alert = item.get("alert", {})
        header_text = alert.get("header_text", {})
        translations = header_text.get("translation", [])
        if translations:
            text = translations[0].get("text", "")
            if text:
                active_alerts.append(text)

    trip_entities = trip_data.get("entity", [])
    delays: list[int] = []

    for item in trip_entities:
        trip_update = item.get("trip_update", {})
        stop_updates = trip_update.get("stop_time_update", [])
        for su in stop_updates:
            dep = su.get("departure", {})
            delay_sec = dep.get("delay")
            if delay_sec is not None:
                delays.append(int(delay_sec))

    avg_delay_min = round((sum(delays) / len(delays)) / 60, 1) if delays else 0.0

    return {
        "active_disruptions_count": len(active_alerts),
        "active_alerts_samples": active_alerts[:5],
        "average_delay_minutes": avg_delay_min,
        "monitored_trips_count": len(trip_entities),
    }


def get_transit_tool_result() -> ToolResult:
    """Entrypoint for Mobility/Transit staff data tool."""
    alerts_data, is_snap_1 = fetch_transit_alerts()
    trip_data, is_snap_2 = fetch_trip_updates()
    analysis = analyze_transit(alerts_data, trip_data)

    disruption_text = (
        f"{analysis['active_disruptions_count']} active line alerts"
        if analysis["active_disruptions_count"] > 0
        else "no major route disruptions"
    )
    summary = (
        f"Public Transit: {disruption_text}; average bus delay is "
        f"{analysis['average_delay_minutes']} min across {analysis['monitored_trips_count']} active trips."
    )

    return ToolResult(
        sub_department_id="transit",
        source="gtfs",
        summary=summary,
        value=analysis,
        fetched_at=datetime.now(timezone.utc).isoformat(),
        is_snapshot=is_snap_1 or is_snap_2,
    )
