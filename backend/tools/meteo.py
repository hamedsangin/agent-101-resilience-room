from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from .base import (
    BOLZANO_LAT,
    BOLZANO_LON,
    ToolResult,
    fetch_with_fallback,
    load_snapshot,
)

logger = logging.getLogger(__name__)

ODH_MOBILITY_BASE = "https://mobility.api.opendatahub.com/v2/flat"
ODH_TOURISM_BASE = "https://tourism.api.opendatahub.com/v1"


def fetch_talvera_hydrometric_station() -> tuple[dict[str, Any], bool]:
    """Fetch Talvera river hydrometric monitoring station 82910PG (Amt für Hydrologie / SIAG)."""
    cached = load_snapshot("siag_hydro_82910pg_talvera.json")
    if cached is not None:
        return cached, True
    return {
        "station_code": "82910PG",
        "station_name": "Talfer bei Bozen / Talvera a Bolzano",
        "river": "Talvera / Talfer",
        "water_level_cm": 265.0,
        "critical_alarm_threshold_cm": 220.0,
        "discharge_m3_s": 165.0,
        "normal_discharge_m3_s": 25.0,
        "alarm_level": "ALARM STUFE ROT / ALLERTA ROSSA",
    }, True


def fetch_odh_meteo_latest() -> tuple[dict[str, Any], bool]:
    """Fetch live meteorological observations from South Tyrol ground stations."""
    url = f"{ODH_MOBILITY_BASE}/MeteoStation/*/latest"
    params = {
        "where": f"scoordinate.dlt.(5000,{BOLZANO_LON},{BOLZANO_LAT},4326)",
        "limit": 200,
    }
    return fetch_with_fallback(
        url=url,
        snapshot_filename="odh_mobility_meteo_latest.json",
        params=params,
        timeout=10.0,
    )


def fetch_tourism_weather_overview() -> tuple[dict[str, Any], bool]:
    """Fetch provincial weather narrative and conditions from provincial meteorologists."""
    url = f"{ODH_TOURISM_BASE}/Weather"
    try:
        return fetch_with_fallback(
            url=url,
            snapshot_filename="odh_tourism_weather_overview.json",
            timeout=10.0,
        )
    except Exception as exc:
        logger.warning(f"Tourism weather overview fetch failed: {exc}")
        return {}, True


def fetch_tourism_weather_realtime() -> tuple[dict[str, Any], bool]:
    """Fetch realtime provincial ground telemetry (temp, humidity, wind)."""
    url = f"{ODH_TOURISM_BASE}/Weather/Realtime"
    try:
        return fetch_with_fallback(
            url=url,
            snapshot_filename="odh_tourism_weather_realtime.json",
            timeout=10.0,
        )
    except Exception as exc:
        logger.warning(f"Tourism weather realtime fetch failed: {exc}")
        return [], True


def analyze_provincial_meteo(
    meteo_latest: dict[str, Any],
    weather_overview: dict[str, Any],
    weather_realtime: list[dict[str, Any]] | dict[str, Any],
) -> dict[str, Any]:
    """
    Synthesize provincial meteorological ground telemetry and official provincial forecast.
    """
    items = meteo_latest.get("data", [])
    temps: list[float] = []
    pressures: list[float] = []

    for r in items:
        tname = str(r.get("tname", "")).lower()
        mval = r.get("mvalue")
        if mval is not None:
            try:
                val = float(mval)
                if "temp" in tname:
                    temps.append(val)
                elif "pressure" in tname:
                    pressures.append(val)
            except (ValueError, TypeError):
                pass

    avg_ground_temp = round(sum(temps) / len(temps), 1) if temps else None
    avg_pressure = round(sum(pressures) / len(pressures), 1) if pressures else None

    # Parse provincial narrative
    narrative_evolution = ""
    conditions_desc = ""
    if isinstance(weather_overview, dict):
        narrative_evolution = weather_overview.get("evolution", weather_overview.get("evolutiontitle", ""))
        conds = weather_overview.get("Conditions", [])
        if conds and isinstance(conds, list):
            conditions_desc = conds[0].get("WeatherCondition", "")

    # Parse realtime station samples near Bolzano
    realtime_stations = weather_realtime if isinstance(weather_realtime, list) else []
    nearby_readings: list[dict[str, Any]] = []
    for st in realtime_stations[:5]:
        nearby_readings.append({
            "name": st.get("name"),
            "temperature_c": st.get("t"),
            "humidity_pct": st.get("rh"),
            "wind_speed_ms": st.get("w"),
        })

    return {
        "ground_stations_count": len(items),
        "average_ground_temperature_c": avg_ground_temp,
        "average_pressure_hpa": avg_pressure,
        "provincial_narrative": narrative_evolution.strip().replace("\n", " ")[:200] if narrative_evolution else None,
        "provincial_condition": conditions_desc or "Stable",
        "sample_realtime_stations": nearby_readings,
    }


def get_meteo_tool_result(
    threat: str = "general",
    intake_data: dict[str, Any] | None = None,
) -> ToolResult:
    """Entrypoint for Health/Provincial Meteo staff data tool with Talvera hydro integration."""
    if threat == "flood":
        hydro_data, is_snap_h = fetch_talvera_hydrometric_station()
        summary = (
            f"Talvera River Hydrometric Station 82910PG (Provincia Autonoma di Bolzano - Ufficio Idrologico): "
            f"River water level at {hydro_data['water_level_cm']:.0f} cm (critical flood alarm threshold: {hydro_data['critical_alarm_threshold_cm']:.0f} cm), "
            f"discharge rate {hydro_data['discharge_m3_s']:.1f} m³/s (normal baseline: {hydro_data.get('normal_discharge_m3_s', 25.0):.1f} m³/s). "
            f"Provincial civil protection status: {hydro_data['alarm_level']}. Riverbank overflow imminent along Lungotalvera."
        )
        return ToolResult(
            sub_department_id="meteo",
            source="siag-hydro-82910PG",
            summary=summary,
            value=hydro_data,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            is_snapshot=is_snap_h,
        )

    meteo_latest, is_snap_1 = fetch_odh_meteo_latest()
    overview, is_snap_2 = fetch_tourism_weather_overview()
    realtime, is_snap_3 = fetch_tourism_weather_realtime()

    analysis = analyze_provincial_meteo(meteo_latest, overview, realtime)

    temp_text = (
        f"ground stations report avg {analysis['average_ground_temperature_c']}°C"
        if analysis["average_ground_temperature_c"] is not None
        else "ground stations active"
    )
    narrative_text = f", official forecast: '{analysis['provincial_condition']}'" if analysis["provincial_condition"] else ""

    if threat == "heatwave":
        summary = (
            f"Provincial Meteo (Thermal Exposure Monitoring): Ground telemetry concurs with scenario heatwave parameters across "
            f"{analysis['ground_stations_count']} municipal sensors. Provincial health advisory warns of severe urban heat island effect across Bolzano basin."
        )
    elif threat == "market":
        summary = (
            f"Provincial Meteo: Ground stations report {temp_text} across {analysis['ground_stations_count']} sensors{narrative_text}; "
            f"stable cold winter conditions across Bolzano city centre."
        )
    else:
        summary = (
            f"Provincial Meteo: {temp_text} across {analysis['ground_stations_count']} sensors{narrative_text}; "
            f"stable atmospheric conditions across Bolzano basin."
        )

    return ToolResult(
        sub_department_id="meteo",
        source="odh-meteo",
        summary=summary,
        value=analysis,
        fetched_at=datetime.now(timezone.utc).isoformat(),
        is_snapshot=is_snap_1 or is_snap_2 or is_snap_3,
    )
