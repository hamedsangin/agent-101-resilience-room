from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from fastapi import APIRouter

router = APIRouter(prefix="/api/mock", tags=["mock-apis"])

# Baseline data for Bolzano Regional Hospital ER (SABES-ASDAA Hospital Registry)
DEFAULT_HOSPITAL_DATA: dict[str, Any] = {
    "hospital_id": "san_maurizio_bozen",
    "hospital_name": "Ospedale Regionale San Maurizio / Krankenhaus Bozen",
    "authority": "Azienda Sanitaria dell'Alto Adige / Südtiroler Sanitätsbetrieb (SABES-ASDAA)",
    "address": "Via Lorenz Böhler 5, 39100 Bolzano",
    "coordinates": {"lat": 46.5015, "lon": 11.3142},
    "emergency_department": {
        "total_acute_beds": 120,
        "occupied_acute_beds": 106,
        "acute_occupancy_pct": 88.3,
        "available_acute_beds": 14,
        "triage_queue_count": 23,
        "average_wait_minutes": 75,
        "acute_admissions_today": 18,
        "status": "near_capacity",
    },
    "ambulances_on_standby": 2,
    "surge_capacity_available": False,
    "clinical_note": (
        "ER acute capacity at 88.3%. Mass gathering casualties exceeding 15 patients would require regional patient diversion."
    ),
    "timestamp": datetime.now(timezone.utc).isoformat(),
}

# Equipment inventory and unit cost catalogue for Civil Protection Depot (CIVIS Alto Adige Prezzario)
DEFAULT_CIVIL_PROTECTION_DATA: dict[str, Any] = {
    "depot_id": "protezione_civile_bolzano_druso",
    "facility_name": "Centro di Protezione Civile / Berufsfeuerwehr Bozen",
    "authority": "Provincia Autonoma di Bolzano - Ripartizione Protezione Civile (CIVIS)",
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
        "flood_barrier": {
            "name": "Modular rapid-deployment flood barrier (100m)",
            "available_units": 6,
            "cost_per_unit_eur": 2000.0,
            "setup_time_hours": 1.5,
        },
        "mobile_pump": {
            "name": "Submersible flood water drainage pump system",
            "available_units": 8,
            "cost_per_unit_eur": 1500.0,
            "setup_time_hours": 1.0,
        },
        "warming_shelter": {
            "name": "Heated emergency shelter tent (50-person capacity)",
            "available_units": 6,
            "cost_per_unit_eur": 1800.0,
            "setup_time_hours": 1.5,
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
            "name": "Civil protection trained volunteer (hydration, barriers & crowd guidance)",
            "available_units": 80,
            "cost_per_unit_eur": 150.0,
            "setup_time_hours": 0.5,
        },
        "crowd_marshals": {
            "name": "Civil protection crowd safety marshal",
            "available_units": 50,
            "cost_per_unit_eur": 150.0,
            "setup_time_hours": 0.5,
        },
    },
    "standard_emergency_packages": {
        "heatwave_mitigation": {
            "cooling_station": 3,
            "water_point": 2,
            "volunteer_staff": 20,
            "total_estimated_eur": 12900.0,
        },
        "flood_containment": {
            "flood_barrier": 4,
            "mobile_pump": 4,
            "volunteer_staff": 30,
            "total_estimated_eur": 18500.0,
        },
        "winter_market_crowd": {
            "warming_shelter": 2,
            "medical_post": 1,
            "volunteer_staff": 25,
            "total_estimated_eur": 10850.0,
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
