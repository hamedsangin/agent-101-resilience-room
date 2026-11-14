from __future__ import annotations

import json
import sqlite3
import pytest
from pathlib import Path

from backend.db import get_conn, get_constitution_hash, init_db, emit_event, load_constitution_entities
from backend.schemas import (
    Department,
    SubDepartment,
    Question,
    AgentResponse,
    Evidence,
    Plan,
    Event,
)


@pytest.fixture
def test_db(tmp_path: Path):
    db_file = tmp_path / "test.db"
    init_db(db_file)
    return db_file


def test_dynamic_constitution_loading(test_db: Path):
    # Verify entities loaded directly from constitution.yaml
    depts_yaml, sub_depts_yaml = load_constitution_entities()
    assert len(depts_yaml) == 3
    assert len(sub_depts_yaml) == 9

    with get_conn(test_db) as conn:
        depts = conn.execute("SELECT * FROM departments ORDER BY id").fetchall()
        assert len(depts) == len(depts_yaml)
        dept_ids = [d["id"] for d in depts]
        assert dept_ids == ["health", "mobility", "operations"]

        sub_depts = conn.execute("SELECT * FROM sub_departments ORDER BY id").fetchall()
        assert len(sub_depts) == len(sub_depts_yaml)
        sub_dept_ids = [s["id"] for s in sub_depts]
        assert "weather" in sub_dept_ids
        assert "traffic" in sub_dept_ids

        # Ensure no notes table exists
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        assert "notes" not in tables


def test_constitution_hash():
    c_hash = get_constitution_hash()
    assert isinstance(c_hash, str)
    assert len(c_hash) == 64  # SHA-256


def test_foreign_key_enforcement(test_db: Path):
    with get_conn(test_db) as conn:
        # Inserting agent_response without a valid question_id should fail
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO agent_responses (
                    id, question_id, role, step, output, model
                ) VALUES (1, 'NON_EXISTENT_Q', 'orchestrator', 'route', '{}', 'rules')
                """
            )


def test_full_workflow(test_db: Path):
    c_hash = get_constitution_hash()

    with get_conn(test_db) as conn:
        # 1. Insert Question
        conn.execute(
            """
            INSERT INTO questions (id, text, status, constitution_hash, asked_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            ("Q1", "Concert in Piazza Walther with 10k attendees under heatwave", "running", c_hash, "2026-11-14T00:00:00Z"),
        )

        # 2. Add an Event (intake)
        event_seq = emit_event(
            conn,
            question_id="Q1",
            actor="operator",
            event_type="question",
            ref="Q1",
            payload={"attendance": 10000, "venue": "Piazza Walther"},
        )
        assert event_seq == 1

        # 3. Staff tool inserts evidence
        conn.execute(
            """
            INSERT INTO evidence (
                question_id, id, sub_department_id, source, fetched_at, value, summary, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "Q1",
                "E1",
                "weather",
                "open-meteo",
                "2026-11-14T00:01:00Z",
                json.dumps({"apparent_temp_max": 36.5}),
                "Max apparent temperature forecast 36.5°C",
                "pending",
            ),
        )

        # 4. Orchestrator step
        cursor = conn.execute(
            """
            INSERT INTO agent_responses (
                question_id, role, step, prompt, output, model, tokens_in, latency_ms
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "Q1",
                "orchestrator",
                "route",
                "Route intake to ministries",
                json.dumps({"call": ["mobility", "health", "operations"]}),
                "rules",
                120,
                15,
            ),
        )
        orch_call_id = cursor.lastrowid

        # 5. Ministry Head accepts evidence & proposes
        cursor = conn.execute(
            """
            INSERT INTO agent_responses (
                question_id, parent_id, role, department_id, step, prompt, output, model, tokens_in, latency_ms
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "Q1",
                orch_call_id,
                "head",
                "health",
                "review + propose",
                "Propose health measures citing accepted evidence",
                json.dumps({"accepted": ["E1"], "proposals": [{"type": "cooling_station", "cites": ["E1"]}]}),
                "gemini",
                250,
                300,
            ),
        )
        health_call_id = cursor.lastrowid

        # Update evidence review status
        conn.execute(
            """
            UPDATE evidence
            SET status = 'accepted', reviewed_by = ?
            WHERE question_id = 'Q1' AND id = 'E1'
            """,
            (health_call_id,),
        )

        # 6. Orchestrator merge makes Plan P1
        cursor = conn.execute(
            """
            INSERT INTO agent_responses (
                question_id, parent_id, role, step, output, model
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            ("Q1", orch_call_id, "orchestrator", "merge", json.dumps({"plan_id": "P1"}), "gemini"),
        )
        merge_call_id = cursor.lastrowid

        conn.execute(
            """
            INSERT INTO plans (
                question_id, id, revision, made_by, plan, total_cost_eur, verdict, constitution_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "Q1",
                "P1",
                0,
                merge_call_id,
                json.dumps({"measures": ["cooling_station"], "cites": ["E1"]}),
                18500.0,
                "pending",
                c_hash,
            ),
        )

        conn.commit()

        # Verify reads
        q_row = conn.execute("SELECT * FROM questions WHERE id = 'Q1'").fetchone()
        assert q_row is not None
        assert Question.model_validate(dict(q_row)).id == "Q1"

        ev_row = conn.execute("SELECT * FROM evidence WHERE question_id = 'Q1' AND id = 'E1'").fetchone()
        assert ev_row is not None
        ev = Evidence.model_validate(dict(ev_row))
        assert ev.status == "accepted"
        assert ev.reviewed_by == health_call_id

        plan_row = conn.execute("SELECT * FROM plans WHERE question_id = 'Q1' AND id = 'P1'").fetchone()
        assert plan_row is not None
        plan = Plan.model_validate(dict(plan_row))
        assert plan.total_cost_eur == 18500.0
        assert plan.made_by == merge_call_id
