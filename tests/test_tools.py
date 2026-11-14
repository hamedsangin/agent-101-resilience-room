from __future__ import annotations

import json
from pathlib import Path
import pytest

from backend.db import get_conn, init_db
from backend.tools.base import ToolResult, save_snapshot
from backend.tools.civil_protection import analyze_civil_protection
from backend.tools.events import analyze_events
from backend.tools.medical import analyze_medical_readiness
from backend.tools.meteo import analyze_provincial_meteo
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
    echarging_raw = {
        "data": [
            {"mvalue": "1"},
            {"mvalue": "0"},
            {"mvalue": "1"},
        ]
    }
    analysis = analyze_parking(mock_raw, echarging_raw)
    assert analysis["total_free_spaces"] == 200
    assert analysis["total_occupied_spaces"] == 400
    assert analysis["total_capacity"] == 600
    assert analysis["occupancy_percentage"] == 66.7
    assert analysis["ev_charging"]["total_plugs"] == 3
    assert analysis["ev_charging"]["available_plugs"] == 2


def test_analyze_traffic_mock():
    traffic_raw = {
        "data": [
            {"tname": "CO2-rating", "mvalue": "low"},
            {"tname": "speed", "mvalue": "45.0"},
        ]
    }
    bt_raw = {
        "data": [
            {"mvalue": 250},
            {"mvalue": 350},
        ]
    }
    res = analyze_traffic(traffic_raw, bt_raw)
    assert res["status"] == "fluid"
    assert res["average_speed_kmh"] == 45.0
    assert res["average_bluetooth_flow_count"] == 300.0


def test_analyze_transit_disruption_scenario():
    alerts_data = {
        "entity": [
            {
                "alert": {
                    "header_text": {
                        "translation": [{"text": "Bus route 10 detoured due to parade in Piazza Walther."}]
                    }
                }
            },
            {
                "alert": {
                    "header_text": {
                        "translation": [{"text": "Temporary stop closure at Via Roma."}]
                    }
                }
            },
        ]
    }
    trip_data = {
        "entity": [
            {
                "trip_update": {
                    "stop_time_update": [
                        {"departure": {"delay": 240}},
                        {"departure": {"delay": 240}},
                    ]
                }
            },
            {
                "trip_update": {
                    "stop_time_update": [
                        {"departure": {"delay": 240}},
                        {"departure": {"delay": 240}},
                    ]
                }
            },
        ]
    }

    res = analyze_transit(alerts_data, trip_data)

    assert res["active_disruptions_count"] == 2
    assert res["average_delay_minutes"] == 4.0
    assert res["monitored_trips_count"] == 2


def test_analyze_meteo_mock():
    meteo_latest = {
        "data": [
            {"tname": "temperature", "mvalue": "34.5"},
            {"tname": "atmospheric-pressure", "mvalue": "990.2"},
        ]
    }
    overview = {
        "evolution": "Intense heat ridge over Bolzano.",
        "Conditions": [{"WeatherCondition": "Sunny and hot"}],
    }
    realtime = [{"name": "Bozen", "t": 34.0, "rh": 45.0, "w": 1.2}]
    res = analyze_provincial_meteo(meteo_latest, overview, realtime)
    assert res["average_ground_temperature_c"] == 34.5
    assert res["provincial_condition"] == "Sunny and hot"


def test_analyze_events_walther_concert_scenario():
    raw_data = {
        "TotalResults": 3,
        "Items": [
            {
                "Id": "EV_WALTHER_CONCERT",
                "Active": True,
                "Detail": {
                    "it": {
                        "Title": "Concerto Sinfonico Estivo Piazza Walther",
                        "BaseText": "Grande concerto all aperto a Piazza Walther, attese 10.000 persone.",
                    },
                    "de": {
                        "Title": "Sommer-Sinfoniekonzert Waltherplatz",
                        "BaseText": "Grosses Freiluftkonzert am Waltherplatz, ca. 10.000 Besucher erwartet.",
                    },
                },
                "DateBegin": "2026-11-14T16:00:00",
                "DateEnd": "2026-11-14T22:00:00",
            },
            {
                "Id": "EV_MARKET",
                "Active": True,
                "Detail": {
                    "it": {"Title": "Mercato del Mercoledì", "BaseText": "Mercato cittadino in piazza."},
                },
            },
        ],
    }

    res = analyze_events(raw_data, event_keyword="concert")

    assert res["total_active_events_in_region"] == 3
    assert res["events_matching_keyword"] == 1
    assert res["events_in_walther_vicinity"] == 1
    assert res["sample_upcoming"][0]["title"] == "Concerto Sinfonico Estivo Piazza Walther"


def test_analyze_medical_and_civil_protection():
    raw_osm = {
        "elements": [
            {"id": 1, "amenity": "hospital", "lat": 46.5015, "lon": 11.3142, "tags": {"name": "San Maurizio"}},
            {"id": 2, "amenity": "pharmacy", "lat": 46.4985, "lon": 11.3540, "tags": {"name": "Farmacia Walther"}},
        ]
    }
    er_data = {
        "emergency_department": {
            "acute_occupancy_pct": 89.0,
            "available_acute_beds": 12,
            "status": "near_capacity",
            "heat_stroke_admissions_today": 9,
        }
    }
    med_res = analyze_medical_readiness(raw_osm, er_data)
    assert med_res["total_hospitals_nearby"] == 1
    assert med_res["total_pharmacies_nearby"] == 1
    assert med_res["er_acute_occupancy_pct"] == 89.0

    cp_data = {
        "facility_name": "Protezione Civile Bolzano",
        "inventory": {
            "cooling_station": {"available_units": 6, "cost_per_unit_eur": 2500.0},
            "water_point": {"available_units": 4, "cost_per_unit_eur": 1200.0},
        },
        "standard_heat_packages": {
            "extreme_danger_heat": {"total_estimated_eur": 31000.0}
        }
    }
    cp_res = analyze_civil_protection(cp_data)
    assert cp_res["available_cooling_stations"] == 6
    assert cp_res["within_budget_ceiling"] is True


def test_haversine_distance():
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
    save_snapshot("odh_mobility_meteo_latest.json", {"data": [{"tname": "temperature", "mvalue": "31.0"}]})
    save_snapshot("odh_tourism_weather_overview.json", {"evolution": "Sunny", "Conditions": [{"WeatherCondition": "Fair"}]})
    save_snapshot("odh_tourism_weather_realtime.json", [])
    save_snapshot("overpass_bolzano_medical.json", {"elements": []})
    save_snapshot("mock_san_maurizio_er.json", {"emergency_department": {"acute_occupancy_pct": 88.0, "available_acute_beds": 14, "status": "near_capacity"}})
    save_snapshot("odh_mobility_trafficsensor_latest.json", {"data": [{"tname": "CO2-rating", "mvalue": "low"}]})
    save_snapshot("odh_mobility_bluetooth_latest.json", {"data": []})
    save_snapshot("gtfs_rt_service_alerts.json", {"entity": []})
    save_snapshot("gtfs_rt_trip_updates.json", {"entity": []})
    save_snapshot("odh_mobility_parking_latest.json", {"data": [{"pcode": "p1", "tname": "free", "mvalue": 80}]})
    save_snapshot("odh_mobility_echarging_plug_latest.json", {"data": []})
    save_snapshot("odh_tourism_events_bolzano.json", {"Items": [], "TotalResults": 5})
    save_snapshot("overpass_bolzano_venues_combined.json", {"elements": []})
    save_snapshot("mock_civil_protection_depot.json", {"facility_name": "Depot", "inventory": {}, "standard_heat_packages": {}})

    with get_conn(test_db) as conn:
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
        assert "E9" in evidence_map

        rows = conn.execute("SELECT id, summary FROM evidence WHERE question_id = 'Q1'").fetchall()
        assert len(rows) == 9
        ev_ids = [r["id"] for r in rows]
        assert set(ev_ids) == {"E1", "E2", "E3", "E4", "E5", "E6", "E7", "E8", "E9"}


def test_flood_evidence_hydro_data(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "hydro_test.db"
    init_db(test_db)
    monkeypatch.setenv("SNAPSHOT", "1")

    with get_conn(test_db) as conn:
        conn.execute(
            "INSERT INTO questions (id, text, status, constitution_hash, asked_at) VALUES ('Q_FLOOD', 'Talvera flood', 'intake', 'hash', '2026-11-14T00:00:00Z')"
        )
        conn.commit()

        evidence_map = gather_and_record_evidence(
            conn=conn,
            question_id="Q_FLOOD",
            threat="flood",
        )

        assert "E1" in evidence_map
        assert "E2" in evidence_map
        assert "precipitation" in evidence_map["E1"].summary.lower() or "talvera" in evidence_map["E1"].summary.lower()
        assert "talvera" in evidence_map["E2"].summary.lower()
        assert "82910PG" in evidence_map["E2"].summary or "water level" in evidence_map["E2"].summary.lower()


def test_heatwave_simulation_overlay(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "heat_test.db"
    init_db(test_db)
    monkeypatch.setenv("SNAPSHOT", "1")

    with get_conn(test_db) as conn:
        conn.execute(
            "INSERT INTO questions (id, text, status, constitution_hash, asked_at) VALUES ('Q_HEAT', 'Heatwave concert', 'intake', 'hash', '2026-11-14T00:00:00Z')"
        )
        conn.commit()

        evidence_map = gather_and_record_evidence(
            conn=conn,
            question_id="Q_HEAT",
            threat="heatwave",
        )

        assert "E1" in evidence_map
        assert "Heatwave Simulation Overlay" in evidence_map["E1"].summary or "DANGER" in evidence_map["E1"].summary


def test_parse_json_safely_repair_truncated():
    from backend.orchestrator import parse_json_safely

    # Truncated JSON missing trailing braces and quotes
    truncated_text = '{"plans": [{"id": "P1", "name": "Talvera River Containment", "measures": [{"title": "Sandbag barrier'
    repaired = parse_json_safely(truncated_text)
    assert "error" not in repaired
    assert "plans" in repaired
    assert repaired["plans"][0]["id"] == "P1"
