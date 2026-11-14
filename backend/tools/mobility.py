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

ODH_MOBILITY_BASE = "https://mobility.api.opendatahub.com/v2/flat"


def fetch_parking_data() -> tuple[dict[str, Any], bool]:
    """Fetch live parking occupancy near Bolzano center."""
    url = f"{ODH_MOBILITY_BASE}/ParkingStation/*/latest"
    params = {
        "where": f"scoordinate.dlt.(5000,{BOLZANO_LON},{BOLZANO_LAT},4326)",
        "limit": 200,
    }
    return fetch_with_fallback(
        url=url,
        snapshot_filename="odh_mobility_parking_latest.json",
        params=params,
        timeout=10.0,
    )


def fetch_traffic_data() -> tuple[dict[str, Any], bool]:
    """Fetch live traffic sensor observations near Bolzano."""
    url = f"{ODH_MOBILITY_BASE}/TrafficSensor/*/latest"
    params = {
        "where": f"scoordinate.dlt.(5000,{BOLZANO_LON},{BOLZANO_LAT},4326)",
        "limit": 200,
    }
    return fetch_with_fallback(
        url=url,
        snapshot_filename="odh_mobility_trafficsensor_latest.json",
        params=params,
        timeout=10.0,
    )


def analyze_parking(raw_data: dict[str, Any]) -> dict[str, Any]:
    """Calculate free slots, total capacity, and occupancy rate across parking hubs."""
    items = raw_data.get("data", [])
    total_free = 0
    total_occupied = 0
    facilities: dict[str, dict[str, Any]] = {}

    for record in items:
        pcode = record.get("pcode") or record.get("scode") or "unknown"
        tname = record.get("tname", "")
        mval = record.get("mvalue")

        if pcode not in facilities:
            facilities[pcode] = {
                "pcode": pcode,
                "pname": record.get("pname", pcode),
                "free": 0,
                "occupied": 0,
            }

        try:
            val_num = int(float(mval)) if mval is not None else 0
        except (ValueError, TypeError):
            val_num = 0

        if tname == "free":
            facilities[pcode]["free"] = val_num
            total_free += val_num
        elif tname == "occupied":
            facilities[pcode]["occupied"] = val_num
            total_occupied += val_num

    total_capacity = total_free + total_occupied
    occupancy_pct = round((total_occupied / total_capacity * 100), 1) if total_capacity > 0 else 0.0

    return {
        "total_free_spaces": total_free,
        "total_occupied_spaces": total_occupied,
        "total_capacity": total_capacity,
        "occupancy_percentage": occupancy_pct,
        "active_garages_reporting": len(facilities),
        "garages": list(facilities.values())[:10],
    }


def analyze_traffic(raw_data: dict[str, Any]) -> dict[str, Any]:
    """Summarize traffic flow, speed rating, and congestion indicators."""
    items = raw_data.get("data", [])
    ratings: list[str] = []
    speeds: list[float] = []

    for record in items:
        tname = record.get("tname", "")
        mval = record.get("mvalue")
        if "rating" in tname.lower() or "impact" in tname.lower():
            if mval:
                ratings.append(str(mval).lower())
        elif "speed" in tname.lower() and mval is not None:
            try:
                speeds.append(float(mval))
            except ValueError:
                pass

    high_congestion = ratings.count("high") + ratings.count("critical")
    status = "congested" if high_congestion > 3 else ("moderate" if high_congestion > 0 else "fluid")
    avg_speed = round(sum(speeds) / len(speeds), 1) if speeds else None

    return {
        "status": status,
        "high_congestion_sensors": high_congestion,
        "total_sensors_reporting": len(items),
        "average_speed_kmh": avg_speed,
    }


def get_parking_tool_result() -> ToolResult:
    """Entrypoint for Mobility/Parking staff data tool."""
    raw_data, is_snapshot = fetch_parking_data()
    analysis = analyze_parking(raw_data)

    summary = (
        f"Parking: {analysis['total_free_spaces']} free spaces available across "
        f"{analysis['active_garages_reporting']} garages "
        f"({analysis['occupancy_percentage']}% occupied, total capacity {analysis['total_capacity']})."
    )

    return ToolResult(
        sub_department_id="parking",
        source="odh-mobility",
        summary=summary,
        value=analysis,
        fetched_at=datetime.now(timezone.utc).isoformat(),
        is_snapshot=is_snapshot,
    )


def get_traffic_tool_result() -> ToolResult:
    """Entrypoint for Mobility/Traffic staff data tool."""
    raw_data, is_snapshot = fetch_traffic_data()
    analysis = analyze_traffic(raw_data)

    speed_text = f", avg speed {analysis['average_speed_kmh']} km/h" if analysis["average_speed_kmh"] else ""
    summary = (
        f"Traffic flow is {analysis['status'].upper()}: "
        f"{analysis['high_congestion_sensors']} congestion points among "
        f"{analysis['total_sensors_reporting']} sensors reporting{speed_text}."
    )

    return ToolResult(
        sub_department_id="traffic",
        source="odh-mobility",
        summary=summary,
        value=analysis,
        fetched_at=datetime.now(timezone.utc).isoformat(),
        is_snapshot=is_snapshot,
    )
