from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app import app
from backend.db import get_conn, get_constitution_hash, init_db


@pytest.fixture
def client(tmp_path, monkeypatch):
    test_db = tmp_path / "app_test.db"
    monkeypatch.setattr("backend.config.DB_PATH", test_db)
    init_db(test_db)
    with TestClient(app) as test_client:
        yield test_client


def test_health(client: TestClient):
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "constitution_hash" in data


def test_departments_and_subdepartments(client: TestClient):
    res_depts = client.get("/departments")
    assert res_depts.status_code == 200
    depts = res_depts.json()
    assert len(depts) == 3
    assert {d["id"] for d in depts} == {"mobility", "health", "operations"}

    res_sub = client.get("/sub_departments")
    assert res_sub.status_code == 200
    subs = res_sub.json()
    assert len(subs) == 9
    assert {s["id"] for s in subs} == {
        "traffic", "transit", "parking",
        "weather", "meteo", "medical",
        "events", "venues", "civil_protection",
    }


def test_mock_endpoints(client: TestClient):
    res_hosp = client.get("/api/mock/hospital_capacity")
    assert res_hosp.status_code == 200
    hosp_data = res_hosp.json()
    assert "emergency_department" in hosp_data
    assert hosp_data["hospital_id"] == "san_maurizio_bozen"

    res_cp = client.get("/api/mock/civil_protection")
    assert res_cp.status_code == 200
    cp_data = res_cp.json()
    assert "inventory" in cp_data
    assert "cooling_station" in cp_data["inventory"]


def test_get_constitution(client: TestClient):
    res = client.get("/constitution")
    assert res.status_code == 200
    data = res.json()
    assert "constitution_hash" in data
    assert len(data["articles"]) == 5
    assert data["articles"][0]["article"] == 1
    assert data["articles"][0]["entrenched"] is True
    assert data["articles"][3]["entrenched"] is False
    assert data["budget_limit_eur"] == 40000.0
    assert "mobility" in data["departments"]


def test_debate_endpoint_not_found(client: TestClient):
    res = client.get("/questions/NON_EXISTENT_Q/debate")
    assert res.status_code == 404


def test_debate_and_run_flow(client: TestClient):
    run_payload = {
        "id": "Q_DEBATE_TEST",
        "text": "Heat wave outdoor concert in Piazza Walther",
        "intake": {
            "place": "Piazza Walther",
            "date": "2026-11-14",
            "start_time": "14:00",
            "duration_h": 6,
            "attendance": 10000,
        },
        "force_fallback": True,
    }
    run_res = client.post("/runs", json=run_payload)
    assert run_res.status_code == 200

    deb_res = client.get("/questions/Q_DEBATE_TEST/debate")
    assert deb_res.status_code == 200
    steps = deb_res.json()
    assert len(steps) > 0
    roles = {s["role"] for s in steps}
    assert "orchestrator" in roles
    assert "head" in roles
    assert "critic" in roles
    assert any("selected_departments" in s["output"] for s in steps if s["step"] == "route")


def test_human_decision_endpoints(client: TestClient):
    run_payload = {
        "id": "Q_DECIDE_TEST",
        "text": "Flood on the Talvera River",
        "intake": {
            "place": "Talvera",
            "date": "2026-11-14",
            "start_time": "10:00",
            "duration_h": 8,
            "attendance": 5000,
        },
        "force_fallback": True,
    }
    client.post("/runs", json=run_payload)

    # Approve
    dec_res = client.post(
        "/questions/Q_DECIDE_TEST/decide",
        json={
            "action": "approve",
            "decision_by": "Mayor of Bolzano",
            "reason": "Emergency funds approved",
            "plan_id": "P1",
        },
    )
    assert dec_res.status_code == 200
    d_data = dec_res.json()
    assert d_data["new_status"] == "done"
    assert d_data["decision_by"] == "Mayor of Bolzano"

    q_res = client.get("/questions/Q_DECIDE_TEST")
    assert q_res.status_code == 200
    assert q_res.json()["status"] == "done"

    # Reject
    run_payload2 = {
        "id": "Q_REJECT_TEST",
        "text": "Flood on the Talvera River",
        "intake": {"place": "Talvera", "date": "2026-11-14", "start_time": "10:00", "duration_h": 8, "attendance": 5000},
        "force_fallback": True,
    }
    client.post("/runs", json=run_payload2)
    rej_res = client.post(
        "/questions/Q_REJECT_TEST/decide",
        json={
            "action": "reject",
            "decision_by": "Duty Officer",
            "reason": "Exceeds tolerable flood barrier radius",
            "plan_id": "P1",
        },
    )
    assert rej_res.status_code == 200
    assert rej_res.json()["new_status"] == "deadlock"

    # Modify budget
    run_payload3 = {
        "id": "Q_BUDGET_TEST",
        "text": "Christmas Market opening",
        "intake": {"place": "Waltherplatz", "date": "2026-11-14", "start_time": "10:00", "duration_h": 8, "attendance": 5000},
        "force_fallback": True,
    }
    client.post("/runs", json=run_payload3)
    mod_res = client.post(
        "/questions/Q_BUDGET_TEST/decide",
        json={
            "action": "modify_budget",
            "decision_by": "City Council",
            "reason": "Supplemental winter allocation",
            "plan_id": "P1",
            "new_budget_limit_eur": 60000.0,
        },
    )
    assert mod_res.status_code == 200
    assert mod_res.json()["new_status"] == "done"


def test_inject_event_and_replan_flow(client: TestClient):
    run_payload = {
        "id": "Q_INJECT_TEST",
        "text": "Traffic disruption during Walther concert",
        "intake": {
            "place": "Piazza Walther",
            "date": "2026-11-14",
            "start_time": "16:00",
            "duration_h": 6,
            "attendance": 10000,
        },
        "force_fallback": True,
    }
    client.post("/runs", json=run_payload)

    # Inject live unforeseen event
    inj_res = client.post(
        "/questions/Q_INJECT_TEST/inject-event",
        json={
            "headline": "Talferbrücke embankment collapse",
            "detail": "Sudden road erosion blocking bridge access towards Walther",
            "affected_department": "mobility",
            "cost_impact_eur": 12000.0,
            "force_fallback": True,
        },
    )
    assert inj_res.status_code == 200
    inj_data = inj_res.json()
    assert inj_data["status"] == "success"
    assert inj_data["question_id"] == "Q_INJECT_TEST"
    assert inj_data["injected_evidence_id"].startswith("E")
    assert inj_data["revision_round"] >= 1
    assert len(inj_data["plans"]) > 0

    # Verify event logged in events table
    ev_res = client.get("/questions/Q_INJECT_TEST/events")
    assert ev_res.status_code == 200
    evs = ev_res.json()
    inj_events = [e for e in evs if e["type"] == "unforeseen_event"]
    assert len(inj_events) == 1
    assert "Talferbrücke" in inj_events[0]["payload"]


def test_events_sse_stream(client: TestClient):
    run_payload = {
        "id": "Q_SSE_TEST",
        "text": "Heat wave test",
        "intake": {"place": "Piazza Walther", "date": "2026-11-14", "start_time": "14:00", "duration_h": 6, "attendance": 10000},
        "force_fallback": True,
    }
    client.post("/runs", json=run_payload)

    with client.stream("GET", "/events/stream?question_id=Q_SSE_TEST&last_seq=0") as response:
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]
        lines = []
        for line in response.iter_lines():
            if line:
                lines.append(line)
            if len(lines) >= 6:
                break
        assert any(l.startswith("id:") for l in lines)
        assert any(l.startswith("event:") for l in lines)
        assert any(l.startswith("data:") for l in lines)
