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


# ------------------------------------------------------------------------------
# PARKING & E-CHARGING SUBDEPARTMENT
# ------------------------------------------------------------------------------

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


def fetch_echarging_data() -> tuple[dict[str, Any], bool]:
    """Fetch live e-charging plug statuses near Bolzano center."""
    url = f"{ODH_MOBILITY_BASE}/EChargingPlug/*/latest"
    params = {
        "where": f"scoordinate.dlt.(5000,{BOLZANO_LON},{BOLZANO_LAT},4326)",
        "limit": 200,
    }
    try:
        return fetch_with_fallback(
            url=url,
            snapshot_filename="odh_mobility_echarging_plug_latest.json",
            params=params,
            timeout=10.0,
        )
    except Exception as exc:
        logger.warning(f"E-charging fetch failed: {exc}. Using empty dataset.")
        return {"data": []}, True


def analyze_parking(
    parking_raw: dict[str, Any],
    echarging_raw: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Calculate free slots, total capacity, occupancy rate, and EV charging status for Bolzano."""
    items = parking_raw.get("data", [])
    total_free = 0
    total_occupied = 0
    facilities: dict[str, dict[str, Any]] = {}

    for record in items:
        # Ignore broken provincial sensors reporting negative or absurd values
        mval = record.get("mvalue")
        try:
            val_num = int(float(mval)) if mval is not None else 0
        except (ValueError, TypeError):
            continue

        if val_num < 0 or val_num > 3000:
            continue

        pcode = str(record.get("pcode") or record.get("scode") or "unknown")
        # Filter out broken or non-Bolzano test stations
        if "test" in pcode.lower() or pcode.startswith("900"):
            continue

        pname = record.get("pname", pcode)
        tname = str(record.get("tname", "")).lower()

        if pcode not in facilities:
            facilities[pcode] = {
                "pcode": pcode,
                "pname": pname,
                "free": 0,
                "occupied": 0,
            }

        if tname == "free":
            facilities[pcode]["free"] = val_num
            total_free += val_num
        elif tname == "occupied":
            facilities[pcode]["occupied"] = val_num
            total_occupied += val_num

    total_capacity = total_free + total_occupied
    occupancy_pct = round((total_occupied / total_capacity * 100), 1) if total_capacity > 0 else 0.0

    # Process EV charging plugs
    ev_items = (echarging_raw or {}).get("data", [])
    ev_available = 0
    ev_occupied = 0
    for plug in ev_items:
        mval = plug.get("mvalue")
        if str(mval) == "1":
            ev_available += 1
        elif str(mval) == "0":
            ev_occupied += 1

    ev_total = ev_available + ev_occupied

    return {
        "total_free_spaces": total_free,
        "total_occupied_spaces": total_occupied,
        "total_capacity": total_capacity,
        "occupancy_percentage": occupancy_pct,
        "active_garages_reporting": len(facilities),
        "garages": list(facilities.values())[:10],
        "ev_charging": {
            "total_plugs": ev_total,
            "available_plugs": ev_available,
            "occupied_plugs": ev_occupied,
        },
    }


def get_parking_tool_result() -> ToolResult:
    """Entrypoint for Mobility/Parking staff data tool."""
    parking_raw, is_snap_p = fetch_parking_data()
    echarging_raw, is_snap_e = fetch_echarging_data()
    analysis = analyze_parking(parking_raw, echarging_raw)

    ev_info = (
        f", EV charging: {analysis['ev_charging']['available_plugs']}/{analysis['ev_charging']['total_plugs']} plugs free"
        if analysis["ev_charging"]["total_plugs"] > 0
        else ""
    )

    summary = (
        f"Parking: {analysis['total_free_spaces']} free spaces available across "
        f"{analysis['active_garages_reporting']} garages "
        f"({analysis['occupancy_percentage']}% occupied, total capacity {analysis['total_capacity']}){ev_info}."
    )

    return ToolResult(
        sub_department_id="parking",
        source="odh-mobility",
        summary=summary,
        value=analysis,
        fetched_at=datetime.now(timezone.utc).isoformat(),
        is_snapshot=is_snap_p or is_snap_e,
    )


# ------------------------------------------------------------------------------
# TRAFFIC & SENSORS SUBDEPARTMENT
# ------------------------------------------------------------------------------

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


def fetch_bluetooth_data() -> tuple[dict[str, Any], bool]:
    """Fetch live bluetooth traffic flow counts near Bolzano."""
    url = f"{ODH_MOBILITY_BASE}/BluetoothStation/*/latest"
    params = {
        "where": f"scoordinate.dlt.(5000,{BOLZANO_LON},{BOLZANO_LAT},4326)",
        "limit": 200,
    }
    try:
        return fetch_with_fallback(
            url=url,
            snapshot_filename="odh_mobility_bluetooth_latest.json",
            params=params,
            timeout=10.0,
        )
    except Exception as exc:
        logger.warning(f"Bluetooth data fetch failed: {exc}. Using empty dataset.")
        return {"data": []}, True


def analyze_traffic(
    traffic_raw: dict[str, Any],
    bluetooth_raw: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Summarize traffic flow, speed rating, and congestion indicators."""
    items = traffic_raw.get("data", [])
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

    # Parse bluetooth volume counts
    bt_items = (bluetooth_raw or {}).get("data", [])
    bt_counts: list[int] = []
    for r in bt_items:
        mval = r.get("mvalue")
        try:
            if mval is not None:
                bt_counts.append(int(float(mval)))
        except (ValueError, TypeError):
            pass

    avg_bt_flow = round(sum(bt_counts) / len(bt_counts), 1) if bt_counts else None

    return {
        "status": status,
        "high_congestion_sensors": high_congestion,
        "total_sensors_reporting": len(items),
        "average_speed_kmh": avg_speed,
        "bluetooth_stations_active": len(bt_items),
        "average_bluetooth_flow_count": avg_bt_flow,
    }


def get_traffic_tool_result() -> ToolResult:
    """Entrypoint for Mobility/Traffic staff data tool."""
    traffic_raw, is_snap_t = fetch_traffic_data()
    bluetooth_raw, is_snap_b = fetch_bluetooth_data()
    analysis = analyze_traffic(traffic_raw, bluetooth_raw)

    speed_text = f", avg speed {analysis['average_speed_kmh']} km/h" if analysis["average_speed_kmh"] else ""
    bt_text = (
        f", flow sample {analysis['average_bluetooth_flow_count']} vehicles/interval"
        if analysis["average_bluetooth_flow_count"]
        else ""
    )

    summary = (
        f"Traffic flow is {analysis['status'].upper()}: "
        f"{analysis['high_congestion_sensors']} congestion points among "
        f"{analysis['total_sensors_reporting']} sensors reporting{speed_text}{bt_text}."
    )

    return ToolResult(
        sub_department_id="traffic",
        source="odh-mobility",
        summary=summary,
        value=analysis,
        fetched_at=datetime.now(timezone.utc).isoformat(),
        is_snapshot=is_snap_t or is_snap_b,
    )
