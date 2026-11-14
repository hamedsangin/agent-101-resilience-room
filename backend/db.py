from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Generator
import yaml

from . import config


def get_constitution_hash(path: Path | str | None = None) -> str:
    """Return SHA-256 hash of the constitution.yaml file."""
    c_path = Path(path) if path is not None else config.CONSTITUTION_PATH
    if not c_path.exists():
        return "unknown"
    return hashlib.sha256(c_path.read_bytes()).hexdigest()


def load_constitution_entities(
    path: Path | str | None = None,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """
    Parse departments (ministers) and sub-departments (secretaries)
    directly from constitution.yaml without hardcoding.
    """
    c_path = Path(path) if path is not None else config.CONSTITUTION_PATH
    if not c_path.exists():
        return [], []

    with open(c_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    cabinet = data.get("powers", {}).get("cabinet", {})
    ministers_data = cabinet.get("ministers", {}).get("members", [])
    secretaries_data = cabinet.get("secretaries", {}).get("members", [])

    departments: list[dict[str, str]] = []
    for item in ministers_data:
        if isinstance(item, dict):
            departments.append({"id": item["id"], "name": item.get("name", item["id"].capitalize())})
        elif isinstance(item, str):
            departments.append({"id": item, "name": item.capitalize()})

    sub_departments: list[dict[str, str]] = []
    for item in secretaries_data:
        if isinstance(item, dict):
            sub_departments.append({
                "id": item["id"],
                "department_id": item.get("department_id", ""),
                "name": item.get("name", item["id"].capitalize()),
                "data_source": item.get("data_source", "open-data"),
            })

    return departments, sub_departments


SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- fixed lists, filled once from constitution.yaml
CREATE TABLE IF NOT EXISTS departments (
    id    TEXT PRIMARY KEY,               -- mobility, health, operations
    name  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sub_departments (
    id            TEXT PRIMARY KEY,       -- traffic, transit, parking, weather, venues
    department_id TEXT NOT NULL REFERENCES departments(id),
    name          TEXT NOT NULL,
    data_source   TEXT NOT NULL           -- odh-mobility, gtfs, open-meteo, overpass
);

-- one row per question
CREATE TABLE IF NOT EXISTS questions (
    id                TEXT PRIMARY KEY,   -- Q1
    text              TEXT NOT NULL,
    status            TEXT NOT NULL,      -- intake, waiting for answer, running, needs_human, done
    constitution_hash TEXT NOT NULL,
    asked_at          TEXT NOT NULL
);

-- every agent step: orchestrator, department heads, critic
CREATE TABLE IF NOT EXISTS agent_responses (
    id            INTEGER PRIMARY KEY,
    question_id   TEXT NOT NULL REFERENCES questions(id),
    parent_id     INTEGER REFERENCES agent_responses(id),   -- the call that triggered this one
    role          TEXT NOT NULL CHECK (role IN ('orchestrator', 'head', 'critic')),
    department_id TEXT REFERENCES departments(id),          -- set for heads only
    step          TEXT NOT NULL,          -- route, review + propose, merge, verdict, revise
    prompt        TEXT,
    output        TEXT NOT NULL,          -- the JSON answer
    model         TEXT NOT NULL,          -- qwen3:8b, gemini, or 'rules' for code steps
    tokens_in     INTEGER,
    latency_ms    INTEGER
);

-- facts, written by code only
CREATE TABLE IF NOT EXISTS evidence (
    question_id       TEXT NOT NULL REFERENCES questions(id),
    id                TEXT NOT NULL,      -- E1, E2, ...
    sub_department_id TEXT REFERENCES sub_departments(id),  -- empty for operator answers
    source            TEXT NOT NULL,      -- open-meteo, odh-mobility, operator, injected-event
    fetched_at        TEXT NOT NULL,
    value             TEXT NOT NULL,      -- full JSON, incl. the 7-day series (for the chart)
    summary           TEXT NOT NULL,      -- one line, the only part prompts see
    status            TEXT NOT NULL DEFAULT 'pending'
                      CHECK (status IN ('pending', 'accepted', 'rejected')),
    reason            TEXT,               -- why it was rejected
    reviewed_by       INTEGER REFERENCES agent_responses(id),
    PRIMARY KEY (question_id, id)
);

-- every plan option and every revision
CREATE TABLE IF NOT EXISTS plans (
    question_id       TEXT NOT NULL REFERENCES questions(id),
    id                TEXT NOT NULL,      -- P1, P2
    revision          INTEGER NOT NULL,   -- 0, 1, 2
    made_by           INTEGER NOT NULL REFERENCES agent_responses(id),
    plan              TEXT NOT NULL,      -- JSON: measures and claims, each with cites
    total_cost_eur    REAL NOT NULL,
    verdict           TEXT,               -- pass, block, needs_human, approved
    findings          TEXT,               -- JSON from constitution.py
    judged_by         INTEGER REFERENCES agent_responses(id),
    constitution_hash TEXT,
    PRIMARY KEY (question_id, id, revision)
);

-- the screen's timeline, append only
CREATE TABLE IF NOT EXISTS events (
    seq         INTEGER PRIMARY KEY AUTOINCREMENT,
    question_id TEXT NOT NULL REFERENCES questions(id),
    time        TEXT NOT NULL,
    actor       TEXT NOT NULL,            -- operator, orchestrator, staff, mobility, health, operations, critic, mayor
    type        TEXT NOT NULL,            -- question, intake_question, intake_answer, route, fact, fact_rejected, proposal, plan, verdict, escalation, decision
    ref         TEXT,                     -- E5, #11, P2 ... the row this event is about
    payload     TEXT
);

-- Indexes for performance
CREATE INDEX IF NOT EXISTS idx_agent_responses_question ON agent_responses(question_id);
CREATE INDEX IF NOT EXISTS idx_agent_responses_parent ON agent_responses(parent_id);
CREATE INDEX IF NOT EXISTS idx_evidence_question ON evidence(question_id);
CREATE INDEX IF NOT EXISTS idx_plans_question ON plans(question_id);
CREATE INDEX IF NOT EXISTS idx_events_question ON events(question_id);
"""


def init_db(
    db_path: Path | str | None = None,
    constitution_path: Path | str | None = None,
) -> None:
    """
    Initialize SQLite database and populate departments/sub_departments dynamically
    from constitution.yaml (no hardcoded SQL entries).
    """
    target_path = Path(db_path) if db_path is not None else config.DB_PATH
    target_path.parent.mkdir(parents=True, exist_ok=True)

    departments, sub_departments = load_constitution_entities(constitution_path)

    with sqlite3.connect(target_path) as conn:
        conn.executescript(SCHEMA_SQL)

        # Populate departments dynamically from constitution.yaml
        for d in departments:
            conn.execute(
                "INSERT OR REPLACE INTO departments (id, name) VALUES (?, ?)",
                (d["id"], d["name"]),
            )

        # Populate sub-departments dynamically from constitution.yaml
        for s in sub_departments:
            conn.execute(
                """
                INSERT OR REPLACE INTO sub_departments (id, department_id, name, data_source)
                VALUES (?, ?, ?, ?)
                """,
                (s["id"], s["department_id"], s["name"], s["data_source"]),
            )

        conn.commit()


@contextmanager
def get_conn(db_path: Path | str | None = None) -> Generator[sqlite3.Connection, None, None]:
    target_path = Path(db_path) if db_path is not None else config.DB_PATH
    conn = sqlite3.connect(target_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
    finally:
        conn.close()


def emit_event(
    conn: sqlite3.Connection,
    question_id: str,
    actor: str,
    event_type: str,
    ref: str | None = None,
    payload: Any = None,
    time_str: str | None = None,
) -> int:
    """Helper to append an event to the events table."""
    if time_str is None:
        time_str = datetime.now(timezone.utc).isoformat()

    if isinstance(payload, (dict, list)):
        payload_str = json.dumps(payload, ensure_ascii=False)
    elif payload is not None:
        payload_str = str(payload)
    else:
        payload_str = None

    cursor = conn.execute(
        """
        INSERT INTO events (question_id, time, actor, type, ref, payload)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (question_id, time_str, actor, event_type, ref, payload_str),
    )
    conn.commit()
    return int(cursor.lastrowid)
