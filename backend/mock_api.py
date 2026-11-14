from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from fastapi import APIRouter

router = APIRouter(prefix="/api/mock", tags=["mock-apis"])

# Default baseline data for Bolzano Regional Hospital ER
DEFAULT_HOSPITAL_DATA: dict[str, Any] = {
    "hospital_id": "san_maurizio_bozen",
    "hospital_name": "Ospedale Regionale San Maurizio / Krankenhaus Bozen",
    "address": "Via Lorenz Böhler 5, 39100 Bolzano",
    "coordinates": {"lat": 46.5015, "lon": 11.3142},
    "emergency_department": {
        "total_acute_beds": 120,
        "occupied_acute_beds": 106,
        "acute_occupancy_pct": 88.3,
        "available_acute_beds": 14,
        "triage_queue_count": 23,
        "average_wait_minutes": 75,
        "heat_stroke_admissions_today": 8,
        "status": "near_capacity",
    },
    "ambulances_on_standby": 2,
    "surge_capacity_available": False,
    "clinical_note": (
        "ER acute capacity at 88.3% due to seasonal respiratory and heat exhaustion cases. "
        "Mass gathering casualties exceeding 15 patients would require regional patient diversion."
    ),
    "timestamp": datetime.now(timezone.utc).isoformat(),
}

# Default inventory and unit cost catalogue for Civil Protection Depot (via Druso)
DEFAULT_CIVIL_PROTECTION_DATA: dict[str, Any] = {
    "depot_id": "protezione_civile_bolzano_druso",
    "facility_name": "Centro di Protezione Civile / Berufsfeuerwehr Bozen",
    "address": "Via Druso 116, 39100 Bolzano",
    "coordinates": {"lat": 46.4952, "lon": 11.3325},
    "inventory": {
        "cooling_station": {
            "name": "High-pressure misting cooling station (100-person capacity)",
            "available_units": 8,
            "cost_per_unit_eur": 2500.0,
            "setup_time_hours": 1.5,
        },
        "water_point": {
            "name": "5,000L mobile drinking water tanker + 6 distribution taps",
            "available_units": 5,
            "cost_per_unit_eur": 1200.0,
            "setup_time_hours": 1.0,
        },
        "shade_area": {
            "name": "Modular UV-reflective shade canopy (100 m²)",
            "available_units": 10,
            "cost_per_unit_eur": 800.0,
            "setup_time_hours": 2.0,
        },
        "medical_post": {
            "name": "Mobile emergency triage post + 2 paramedic crew",
            "available_units": 4,
            "cost_per_unit_eur": 3500.0,
            "setup_time_hours": 1.0,
        },
        "accessible_shuttle": {
            "name": "Low-floor wheelchair-accessible electric shuttle bus",
            "available_units": 6,
            "cost_per_unit_eur": 1500.0,
            "setup_time_hours": 0.5,
        },
        "volunteer_staff": {
            "name": "Civil protection trained volunteer (hydration & crowd guidance)",
            "available_units": 80,
            "cost_per_unit_eur": 150.0,
            "setup_time_hours": 0.5,
        },
    },
    "standard_heat_packages": {
        "moderate_heat": {
            "cooling_station": 2,
            "water_point": 2,
            "volunteer_staff": 15,
            "total_estimated_eur": 9650.0,
        },
        "extreme_danger_heat": {
            "cooling_station": 5,
            "water_point": 3,
            "shade_area": 4,
            "medical_post": 2,
            "volunteer_staff": 40,
            "total_estimated_eur": 32300.0,
        },
    },
    "timestamp": datetime.now(timezone.utc).isoformat(),
}


@router.get("/hospital_capacity")
def get_mock_hospital_capacity() -> dict[str, Any]:
    """Simulated real-time emergency department capacity for Ospedale San Maurizio."""
    data = dict(DEFAULT_HOSPITAL_DATA)
    data["timestamp"] = datetime.now(timezone.utc).isoformat()
    return data


@router.get("/civil_protection")
def get_mock_civil_protection() -> dict[str, Any]:
    """Simulated inventory and cost catalogue for Protezione Civile Bolzano."""
    data = dict(DEFAULT_CIVIL_PROTECTION_DATA)
    data["timestamp"] = datetime.now(timezone.utc).isoformat()
    return data
