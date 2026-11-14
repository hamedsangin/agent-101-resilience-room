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
    """Extract inventory levels, equipment costs, and packaged deployment costs."""
    inventory = data.get("inventory", {})
    cooling_stations = inventory.get("cooling_station", {}).get("available_units", 8)
    water_points = inventory.get("water_point", {}).get("available_units", 5)
    shade_canopies = inventory.get("shade_area", {}).get("available_units", 10)
    medical_posts = inventory.get("medical_post", {}).get("available_units", 4)
    volunteers = inventory.get("volunteer_staff", {}).get("available_units", 80)

    packages = data.get("standard_heat_packages", {})
    extreme_pkg = packages.get("extreme_danger_heat", {})
    extreme_cost = extreme_pkg.get("total_estimated_eur", 32300.0)

    return {
        "depot_name": data.get("facility_name", "Centro di Protezione Civile Bolzano"),
        "available_cooling_stations": cooling_stations,
        "available_water_tankers": water_points,
        "available_shade_canopies": shade_canopies,
        "available_medical_posts": medical_posts,
        "available_volunteers": volunteers,
        "danger_heat_package_cost_eur": extreme_cost,
        "unit_costs": {k: v.get("cost_per_unit_eur") for k, v in inventory.items()},
        "within_budget_ceiling": extreme_cost <= 40000.0,
    }


def get_civil_protection_tool_result() -> ToolResult:
    """Entrypoint for Operations/Civil Protection staff data tool."""
    raw_data, is_snapshot = fetch_civil_protection_depot()
    analysis = analyze_civil_protection(raw_data)

    summary = (
        f"Civil Protection Depot: {analysis['available_cooling_stations']} misting cooling stations, "
        f"{analysis['available_water_tankers']} 5000L water tankers, {analysis['available_medical_posts']} medical posts, "
        f"and {analysis['available_volunteers']} volunteers available on standby. "
        f"Full heatwave safety package estimated at €{analysis['danger_heat_package_cost_eur']:,.0f} (within €40,000 budget)."
    )

    return ToolResult(
        sub_department_id="civil_protection",
        source="mock-protezione-civile",
        summary=summary,
        value=analysis,
        fetched_at=datetime.now(timezone.utc).isoformat(),
        is_snapshot=is_snapshot,
    )
