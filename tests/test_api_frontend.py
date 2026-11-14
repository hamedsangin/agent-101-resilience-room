from __future__ import annotations

import json
import pytest
from fastapi.testclient import TestClient

from backend.app import app
from backend.db import init_db


@pytest.fixture
def client(tmp_path, monkeypatch):
    test_db = tmp_path / "api_test.db"
    monkeypatch.setattr("backend.config.DB_PATH", test_db)
    init_db(test_db)
    with TestClient(app) as test_client:
        yield test_client


def test_api_constitution(client: TestClient):
    res = client.get("/api/constitution")
    assert res.status_code == 200
    data = res.json()
    assert "articles" in data
    assert len(data["articles"]) == 5
    assert "powers" in data
    assert "hash" in data


def test_api_logs(client: TestClient):
    res = client.get("/api/logs/demo/demo-heatwave.jsonl")
    assert res.status_code == 200
    first_line = res.text.strip().split("\n")[0]
    ev = json.loads(first_line)
    assert ev.get("type") == "run.start"


def test_api_run_and_answer_and_inject(client: TestClient):
    # 1. POST /api/run
    run_res = client.post("/api/run", json={"question": "Heat wave in Bolzano", "force_fallback": True})
    assert run_res.status_code == 200
    q_data = run_res.json()
    assert q_data["status"] == "started"
    q_id = q_data["question_id"]

    # 2. POST /api/inject
    inj_res = client.post("/api/inject", json={"event": "temp_plus_4", "force_fallback": True})
    assert inj_res.status_code == 200
    assert inj_res.json()["status"] == "ok"

    # 3. POST /api/answer
    ans_res = client.post("/api/answer", json={"escalation_id": "esc_1", "choice": "P1", "reason": "Approved by Mayor"})
    assert ans_res.status_code == 200
    assert ans_res.json()["status"] == "success"
    assert ans_res.json()["choice"] == "P1"


def test_api_answer_custom_human_directive(client: TestClient):
    # Start a run
    client.post("/api/run", json={"question": "Accident in Viale Druso with traffic block", "force_fallback": True})

    # Mayor enters custom executive prompt
    custom_directive = "Authorize €10,000 emergency fund and deploy Civil Protection marshals to Via Druso"
    ans_res = client.post(
        "/api/answer",
        json={
            "escalation_id": "esc_deadlock",
            "choice": "custom_directive",
            "reason": custom_directive,
        },
    )
    assert ans_res.status_code == 200
    data = ans_res.json()
    assert data["status"] == "success"
    assert data["action"] == "approve"


def test_api_answer_reject_stand_down(client: TestClient):
    # Start a run
    client.post("/api/run", json={"question": "Severe weather alert", "force_fallback": True})

    ans_res = client.post(
        "/api/answer",
        json={
            "escalation_id": "esc_deadlock",
            "choice": "reject",
            "reason": "Mayor stood down operations",
        },
    )
    assert ans_res.status_code == 200
    data = ans_res.json()
    assert data["status"] == "success"
    assert data["action"] == "reject"
