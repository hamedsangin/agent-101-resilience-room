from __future__ import annotations

import os
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from backend.app import app
from backend.db import get_conn, init_db
from backend.orchestrator import run_orchestration
from backend.prompts import (
    build_critic_user_prompt,
    build_head_user_prompt,
    build_merge_user_prompt,
    build_revision_user_prompt,
    build_route_user_prompt,
    get_agent_system_prompt,
    load_master_prompts,
)


def test_master_prompts_catalogue():
    prompts = load_master_prompts()
    expected_agents = {
        "orchestrator_route",
        "head_mobility",
        "head_health",
        "head_operations",
        "orchestrator_merge",
        "critic_court",
    }
    assert expected_agents.issubset(set(prompts.keys()))

    for key in expected_agents:
        sys_prompt = get_agent_system_prompt(key)
        assert len(sys_prompt) > 50
        assert "Bolzano" in sys_prompt or "Resilience" in sys_prompt or "Minister" in sys_prompt or "Court" in sys_prompt


def test_prompt_builders():
    evidence_sample = {
        "E1": {"sub_department_id": "weather", "source": "open-meteo", "summary": "34C apparent temp"},
        "E4": {"sub_department_id": "traffic", "source": "odh-mobility", "summary": "Moderate flow"},
        "E7": {"sub_department_id": "events", "source": "odh-tourism", "summary": "10000 expected"},
    }

    # Route prompt
    route_prompt = build_route_user_prompt("Concert in Piazza Walther", {"attendance": 8000})
    assert "Concert in Piazza Walther" in route_prompt
    assert "8000" in route_prompt

    # Health head prompt should only show E1
    health_prompt = build_head_user_prompt("health", "Concert question", evidence_sample)
    assert "[E1]" in health_prompt
    assert "[E4]" not in health_prompt

    # Mobility head prompt should only show E4
    mob_prompt = build_head_user_prompt("mobility", "Concert question", evidence_sample)
    assert "[E4]" in mob_prompt
    assert "[E1]" not in mob_prompt

    # Revision prompt
    rev_prompt = build_revision_user_prompt(
        department_id="health",
        evidence_map=evidence_sample,
        previous_proposal={"proposed_measures": []},
        critic_objection={"broken_article": "A1"},
    )
    assert "REVISION NOTICE" in rev_prompt
    assert "broken_article" in rev_prompt


def test_end_to_end_orchestration(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "orch_test.db"
    init_db(test_db)
    monkeypatch.setenv("SNAPSHOT", "1")

    # Run full orchestration in fallback/offline mode
    result = run_orchestration(
        question_id="Q_UNIT_TEST",
        question_text="Outdoor heatwave concert at Piazza Walther",
        intake_data={
            "place": "Piazza Walther",
            "date": "2026-11-14",
            "start_time": "16:00",
            "attendance": 10000,
            "budget_limit_eur": 40000.0,
        },
        db_path=test_db,
        force_fallback=True,
    )

    assert result["question_id"] == "Q_UNIT_TEST"
    assert result["status"] in ("done", "needs_human")
    assert result["evidence_count"] >= 9
    assert "health" in result["proposals"]
    assert "mobility" in result["proposals"]
    assert "operations" in result["proposals"]
    assert len(result["plans"]) >= 2
    assert "plan_verdicts" in result["critic"]

    # Verify database state
    with get_conn(test_db) as conn:
        q_row = conn.execute("SELECT * FROM questions WHERE id = 'Q_UNIT_TEST'").fetchone()
        assert q_row is not None

        # Verify evidence recorded
        ev_rows = conn.execute("SELECT * FROM evidence WHERE question_id = 'Q_UNIT_TEST'").fetchall()
        assert len(ev_rows) == 9

        # Verify agent responses (route, 3 heads, merge, critic)
        resp_rows = conn.execute("SELECT role, step FROM agent_responses WHERE question_id = 'Q_UNIT_TEST'").fetchall()
        assert len(resp_rows) >= 6
        roles = {r["role"] for r in resp_rows}
        assert {"orchestrator", "head", "critic"}.issubset(roles)

        # Verify plans recorded
        plan_rows = conn.execute("SELECT id, total_cost_eur, verdict FROM plans WHERE question_id = 'Q_UNIT_TEST'").fetchall()
        assert len(plan_rows) >= 2
        p_ids = {p["id"] for p in plan_rows}
        assert {"P1", "P2"}.issubset(p_ids)

        # Verify events timeline
        event_rows = conn.execute("SELECT seq, actor, type FROM events WHERE question_id = 'Q_UNIT_TEST' ORDER BY seq ASC").fetchall()
        assert len(event_rows) >= 10
        event_types = {e["type"] for e in event_rows}
        assert {"question", "fact", "route", "proposal", "plan", "verdict", "decision"}.issubset(event_types)


def test_api_create_run(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "api_run_test.db"
    init_db(test_db)
    monkeypatch.setattr("backend.config.DB_PATH", test_db)
    monkeypatch.setenv("SNAPSHOT", "1")

    with TestClient(app) as client:
        resp = client.post(
            "/runs",
            json={
                "id": "Q_API_TEST",
                "text": "Concert in Waltherplatz with extreme heat",
                "intake": {"attendance": 9000, "budget_limit_eur": 40000.0},
                "force_fallback": True,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["question_id"] == "Q_API_TEST"
        assert len(data["plans"]) >= 2
        assert data["status"] in ("done", "needs_human")
