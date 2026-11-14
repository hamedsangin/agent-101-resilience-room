from __future__ import annotations

import json
from pathlib import Path
import pytest

from backend.db import get_conn, init_db
from backend.tools.base import ToolResult, save_snapshot
from backend.tools.mobility import analyze_parking, analyze_traffic
from backend.tools.transit import analyze_transit
from backend.tools.venues import analyze_infrastructure, haversine_distance_m
from backend.tools.weather import analyze_weather, classify_heat_level
from backend.tools.fetcher import gather_and_record_evidence


def test_classify_heat_level():
    assert classify_heat_level(28.0) == "normal"
    assert classify_heat_level(32.0) == "high"
    assert classify_heat_level(35.5) == "high"
    assert classify_heat_level(39.0) == "danger"
    assert classify_heat_level(42.0) == "danger"


def test_analyze_weather_mock():
    # 7 days past (168h) + 24h forecast
    times = [f"2026-11-14T{h:02d}:00" for h in range(24)]
    temps = [25.0] * 24
    app_temps = [35.0] * 12 + [40.0] * 12  # Reaches danger level
    uvs = [3.0] * 24

    mock_raw = {
        "hourly": {
            "time": times,
            "temperature_2m": temps,
            "apparent_temperature": app_temps,
            "uv_index": uvs,
        }
    }

    res = analyze_weather(mock_raw, start_time_iso="2026-11-14T14:00", duration_h=4)
    assert res["heat_level"] == "danger"
    assert res["window_max_apparent_temperature_c"] == 40.0


def test_analyze_parking_mock():
    mock_raw = {
        "data": [
            {"pcode": "walther", "tname": "free", "mvalue": 150},
            {"pcode": "walther", "tname": "occupied", "mvalue": 350},
            {"pcode": "laurin", "tname": "free", "mvalue": 50},
            {"pcode": "laurin", "tname": "occupied", "mvalue": 50},
        ]
    }
    analysis = analyze_parking(mock_raw)
    assert analysis["total_free_spaces"] == 200
    assert analysis["total_occupied_spaces"] == 400
    assert analysis["total_capacity"] == 600
    assert analysis["occupancy_percentage"] == 66.7


def test_haversine_distance():
    # Distance between Bolzano Waltherplatz (46.4983, 11.3548) and nearby point (~100m)
    dist = haversine_distance_m(46.4983, 11.3548, 46.4990, 11.3548)
    assert 50 < dist < 120


def test_gather_and_record_evidence(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "tools_test.db"
    init_db(test_db)

    # Enable snapshot mode so it uses local samples without network calls
    monkeypatch.setenv("SNAPSHOT", "1")

    # Save mock snapshots into tmp snapshot folder
    snap_dir = tmp_path / "snapshot"
    snap_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("backend.tools.base.SNAPSHOT_DIR", snap_dir)

    save_snapshot("open_meteo_forecast_bolzano.json", {
        "hourly": {
            "time": ["2026-11-14T12:00"],
            "temperature_2m": [30.0],
            "apparent_temperature": [34.0],
            "uv_index": [5.0]
        }
    })
    save_snapshot("odh_mobility_parking_latest.json", {"data": [{"pcode": "p1", "tname": "free", "mvalue": 80}]})
    save_snapshot("odh_mobility_trafficsensor_latest.json", {"data": [{"tname": "CO2-rating", "mvalue": "low"}]})
    save_snapshot("gtfs_rt_service_alerts.json", {"entity": []})
    save_snapshot("gtfs_rt_trip_updates.json", {"entity": []})
    save_snapshot("overpass_bolzano_venues_combined.json", {"elements": []})

    with get_conn(test_db) as conn:
        # Create question Q1 first
        conn.execute(
            "INSERT INTO questions (id, text, status, constitution_hash, asked_at) VALUES ('Q1', 'Heatwave event', 'intake', 'hash', '2026-11-14T00:00:00Z')"
        )
        conn.commit()

        # Run gather_and_record_evidence
        evidence_map = gather_and_record_evidence(
            conn=conn,
            question_id="Q1",
            start_time_iso="2026-11-14T12:00",
            duration_h=4,
        )

        assert "E1" in evidence_map
        assert "E2" in evidence_map

        rows = conn.execute("SELECT id, summary FROM evidence WHERE question_id = 'Q1'").fetchall()
        assert len(rows) == 5
        ev_ids = [r["id"] for r in rows]
        assert set(ev_ids) == {"E1", "E2", "E3", "E4", "E5"}
