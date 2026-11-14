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
) -> dict[str, ToolResult]:
    """
    Coordinator function that executes all 5 staff data tools and commits
    observations into the SQLite evidence and events tables.
    Returns a mapping of evidence_id -> ToolResult.
    """
    evidence_map: dict[str, ToolResult] = {}

    # Define the 5 staff collection steps
    steps = [
        (
            "E1",
            "weather",
            lambda: get_weather_tool_result(start_time_iso=start_time_iso, duration_h=duration_h),
        ),
        ("E2", "parking", lambda: get_parking_tool_result()),
        ("E3", "traffic", lambda: get_traffic_tool_result()),
        ("E4", "transit", lambda: get_transit_tool_result()),
        ("E5", "venues", lambda: get_venues_tool_result(event_lat=event_lat, event_lon=event_lon)),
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
