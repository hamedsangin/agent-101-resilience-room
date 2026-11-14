from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
import httpx

from .base import (
    ToolResult,
    is_snapshot_mode,
    load_snapshot,
    save_snapshot,
)
from backend.mock_api import DEFAULT_CIVIL_PROTECTION_DATA

logger = logging.getLogger(__name__)


def fetch_civil_protection_depot() -> tuple[dict[str, Any], bool]:
    """Fetch simulated equipment inventory and cost catalogue from Bolzano Civil Protection."""
    if is_snapshot_mode():
        cached = load_snapshot("mock_civil_protection_depot.json")
        if cached is not None:
            return cached, True
        return DEFAULT_CIVIL_PROTECTION_DATA, True

    try:
        with httpx.Client(timeout=2.0) as client:
            resp = client.get("http://127.0.0.1:8000/api/mock/civil_protection")
            if resp.status_code == 200:
                data = resp.json()
                save_snapshot("mock_civil_protection_depot.json", data)
                return data, False
    except Exception:
        pass

    data = dict(DEFAULT_CIVIL_PROTECTION_DATA)
    data["timestamp"] = datetime.now(timezone.utc).isoformat()
    save_snapshot("mock_civil_protection_depot.json", data)
    return data, True


def analyze_civil_protection(data: dict[str, Any]) -> dict[str, Any]:
    """Extract multi-hazard inventory levels, equipment costs, and deployment catalogues."""
    inventory = data.get("inventory", {})
    cooling_stations = inventory.get("cooling_station", {}).get("available_units", 8)
    water_points = inventory.get("water_point", {}).get("available_units", 5)
    flood_barriers = inventory.get("flood_barrier", {}).get("available_units", 6)
    mobile_pumps = inventory.get("mobile_pump", {}).get("available_units", 8)
    warming_shelters = inventory.get("warming_shelter", {}).get("available_units", 6)
    shade_canopies = inventory.get("shade_area", {}).get("available_units", 10)
    medical_posts = inventory.get("medical_post", {}).get("available_units", 4)
    volunteers = inventory.get("volunteer_staff", {}).get("available_units", 80)
    marshals = inventory.get("crowd_marshals", {}).get("available_units", 50)

    packages = data.get("standard_emergency_packages", {})

    return {
        "depot_name": data.get("facility_name", "Centro di Protezione Civile Bolzano"),
        "available_cooling_stations": cooling_stations,
        "available_water_tankers": water_points,
        "available_flood_barriers": flood_barriers,
        "available_mobile_pumps": mobile_pumps,
        "available_warming_shelters": warming_shelters,
        "available_shade_canopies": shade_canopies,
        "available_medical_posts": medical_posts,
        "available_volunteers": volunteers,
        "available_marshals": marshals,
        "packages": packages,
        "unit_costs": {k: v.get("cost_per_unit_eur") for k, v in inventory.items()},
        "within_budget_ceiling": True,
    }


def get_civil_protection_tool_result() -> ToolResult:
    """Entrypoint for Operations/Civil Protection staff data tool."""
    raw_data, is_snapshot = fetch_civil_protection_depot()
    analysis = analyze_civil_protection(raw_data)

    summary = (
        f"Civil Protection Infrastructure (CIVIS Prezzario + OSM Via Druso Depot): Bolzano emergency depot at Via Druso 116. "
        f"Equipment inventory mobilized according to official CIVIS provincial rates: {analysis['available_flood_barriers']} rapid flood barriers (€2,000/100m), "
        f"{analysis['available_mobile_pumps']} mobile drainage pumps (€1,500/unit), {analysis['available_warming_shelters']} warming shelters, "
        f"{analysis['available_cooling_stations']} misting cooling stations, and {analysis['available_volunteers']} volunteers on standby."
    )

    return ToolResult(
        sub_department_id="civil_protection",
        source="civis-cost-catalogue+osm-druso",
        summary=summary,
        value=analysis,
        fetched_at=datetime.now(timezone.utc).isoformat(),
        is_snapshot=is_snapshot,
    )
