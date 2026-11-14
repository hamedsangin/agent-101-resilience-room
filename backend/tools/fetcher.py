from __future__ import annotations

import logging
from typing import Any
import sqlite3

from backend.db import emit_event
from .base import (
    BOLZANO_LAT,
    BOLZANO_LON,
    ToolResult,
    write_evidence,
)
from .civil_protection import get_civil_protection_tool_result
from .events import get_events_tool_result
from .medical import get_medical_tool_result
from .meteo import get_meteo_tool_result
from .mobility import get_parking_tool_result, get_traffic_tool_result
from .transit import get_transit_tool_result
from .venues import get_venues_tool_result
from .weather import get_weather_tool_result

logger = logging.getLogger(__name__)


def gather_and_record_evidence(
    conn: sqlite3.Connection,
    question_id: str,
    start_time_iso: str | None = None,
    duration_h: int = 6,
    event_lat: float = BOLZANO_LAT,
    event_lon: float = BOLZANO_LON,
    threat: str = "general",
    intake_data: dict[str, Any] | None = None,
) -> dict[str, ToolResult]:
    """
    Coordinator function that executes all 9 staff data tools across the
    3 departments (Mobility, Health, Operations) and commits observations
    into the SQLite evidence and events tables.
    Returns a mapping of evidence_id -> ToolResult.
    """
    evidence_map: dict[str, ToolResult] = {}

    # Define the 9 staff collection steps across the 3 departments
    steps = [
        # Health (3)
        (
            "E1",
            "weather",
            lambda: get_weather_tool_result(
                start_time_iso=start_time_iso,
                duration_h=duration_h,
                threat=threat,
                intake_data=intake_data,
            ),
        ),
        (
            "E2",
            "meteo",
            lambda: get_meteo_tool_result(threat=threat, intake_data=intake_data),
        ),
        ("E3", "medical", lambda: get_medical_tool_result(event_lat=event_lat, event_lon=event_lon)),
        # Mobility (3)
        ("E4", "traffic", lambda: get_traffic_tool_result()),
        ("E5", "transit", lambda: get_transit_tool_result()),
        ("E6", "parking", lambda: get_parking_tool_result()),
        # Operations (3)
        ("E7", "events", lambda: get_events_tool_result()),
        ("E8", "venues", lambda: get_venues_tool_result(event_lat=event_lat, event_lon=event_lon)),
        ("E9", "civil_protection", lambda: get_civil_protection_tool_result()),
    ]

    for ev_id, sub_dept, tool_fn in steps:
        try:
            result = tool_fn()
            evidence_map[ev_id] = result

            # Record fact into the evidence table
            write_evidence(conn, question_id, ev_id, result)

            # Emit timeline event for live frontend SSE stream
            emit_event(
                conn=conn,
                question_id=question_id,
                actor="staff",
                event_type="fact",
                ref=ev_id,
                payload={
                    "sub_department": result.sub_department_id,
                    "source": result.source,
                    "summary": result.summary,
                    "is_snapshot": result.is_snapshot,
                },
            )
            logger.info(f"Recorded evidence {ev_id} for sub-department {sub_dept}: {result.summary}")
        except Exception as exc:
            logger.error(f"Error gathering evidence for {sub_dept}: {exc}", exc_info=True)

    return evidence_map
