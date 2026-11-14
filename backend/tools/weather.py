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

OPEN_METEO_BASE_URL = "https://api.open-meteo.com/v1/forecast"


def classify_heat_level(max_apparent_temp_c: float) -> str:
    """Classify heat level according to Constitution Article 1."""
    if max_apparent_temp_c >= 39.0:
        return "danger"
    elif max_apparent_temp_c >= 32.0:
        return "high"
    return "normal"


def fetch_weather_data(
    lat: float = BOLZANO_LAT,
    lon: float = BOLZANO_LON,
    past_days: int = 7,
    forecast_days: int = 7,
) -> tuple[dict[str, Any], bool]:
    """Fetch 7-day historical + 7-day forecast data from Open-Meteo."""
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": "temperature_2m,apparent_temperature,precipitation_probability,uv_index",
        "daily": "temperature_2m_max,apparent_temperature_max,uv_index_max",
        "past_days": past_days,
        "forecast_days": forecast_days,
        "timezone": "Europe/Rome",
    }
    return fetch_with_fallback(
        url=OPEN_METEO_BASE_URL,
        snapshot_filename="open_meteo_forecast_bolzano.json",
        params=params,
        timeout=10.0,
    )


def analyze_weather(
    raw_data: dict[str, Any],
    start_time_iso: str | None = None,
    duration_h: int = 6,
) -> dict[str, Any]:
    """
    Extract current conditions, event-window max heat, and 7-day baseline stats.
    """
    hourly = raw_data.get("hourly", {})
    times = hourly.get("time", [])
    temps = hourly.get("temperature_2m", [])
    app_temps = hourly.get("apparent_temperature", [])
    uv_indices = hourly.get("uv_index", [])

    # Past 7-day apparent temperature statistics (approx first 7 * 24 = 168 entries)
    baseline_split = min(168, len(app_temps))
    past_app_temps = [t for t in app_temps[:baseline_split] if t is not None]
    past_7d_avg = round(sum(past_app_temps) / len(past_app_temps), 1) if past_app_temps else None
    past_7d_max = round(max(past_app_temps), 1) if past_app_temps else None

    # Current or upcoming reading
    now_temp = temps[baseline_split] if len(temps) > baseline_split else (temps[-1] if temps else 20.0)
    now_app_temp = app_temps[baseline_split] if len(app_temps) > baseline_split else (app_temps[-1] if app_temps else 20.0)

    # Calculate max apparent temperature during event window
    window_max_app = now_app_temp
    window_max_uv = 0.0

    if start_time_iso and times:
        # Match hourly slots starting from start_time_iso prefix (e.g. "2026-11-14T14")
        date_prefix = start_time_iso[:13]
        matched_idx = -1
        for idx, t in enumerate(times):
            if t.startswith(date_prefix):
                matched_idx = idx
                break
        if matched_idx >= 0:
            window_slice = app_temps[matched_idx : matched_idx + duration_h]
            uv_slice = uv_indices[matched_idx : matched_idx + duration_h]
            if window_slice:
                valid_slice = [v for v in window_slice if v is not None]
                if valid_slice:
                    window_max_app = max(valid_slice)
            if uv_slice:
                valid_uv = [u for u in uv_slice if u is not None]
                if valid_uv:
                    window_max_uv = max(valid_uv)
    else:
        # If no specific time passed, take max of the upcoming 24 hours
        future_slice = [t for t in app_temps[baseline_split : baseline_split + 24] if t is not None]
        if future_slice:
            window_max_app = max(future_slice)

    heat_level = classify_heat_level(window_max_app)

    return {
        "current_temperature_c": now_temp,
        "current_apparent_temperature_c": now_app_temp,
        "window_max_apparent_temperature_c": round(window_max_app, 1),
        "window_max_uv_index": round(window_max_uv, 1),
        "heat_level": heat_level,
        "past_7d_apparent_avg_c": past_7d_avg,
        "past_7d_apparent_max_c": past_7d_max,
        "hourly_series": {
            "time": times[-48:],  # Keep recent 48 hours for debate context
            "apparent_temperature": app_temps[-48:],
            "temperature_2m": temps[-48:],
        },
    }


def get_weather_tool_result(
    start_time_iso: str | None = None,
    duration_h: int = 6,
) -> ToolResult:
    """Entrypoint for Health/Weather staff data tool."""
    raw_data, is_snapshot = fetch_weather_data()
    analysis = analyze_weather(raw_data, start_time_iso=start_time_iso, duration_h=duration_h)

    summary = (
        f"Forecast max apparent temp {analysis['window_max_apparent_temperature_c']}°C "
        f"({analysis['heat_level'].upper()} heat level); "
        f"current temp {analysis['current_temperature_c']}°C; "
        f"7-day avg was {analysis['past_7d_apparent_avg_c']}°C."
    )

    return ToolResult(
        sub_department_id="weather",
        source="open-meteo",
        summary=summary,
        value=analysis,
        fetched_at=datetime.now(timezone.utc).isoformat(),
        is_snapshot=is_snapshot,
    )
