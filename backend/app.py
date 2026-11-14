from __future__ import annotations

import time
from typing import Any
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException

from .db import get_conn, get_constitution_hash, init_db
from .mock_api import router as mock_api_router
from .orchestrator import run_orchestration
from .schemas import (
    Department,
    Event,
    Evidence,
    Plan,
    Question,
    RunRequest,
    SubDepartment,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Resilience Room Backend", version="0.1.0", lifespan=lifespan)
app.include_router(mock_api_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "constitution_hash": get_constitution_hash()}


@app.get("/departments", response_model=list[Department])
def list_departments() -> list[Department]:
    with get_conn() as conn:
        rows = conn.execute("SELECT id, name FROM departments ORDER BY id").fetchall()
    return [Department.model_validate(dict(row)) for row in rows]


@app.get("/sub_departments", response_model=list[SubDepartment])
def list_sub_departments() -> list[SubDepartment]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, department_id, name, data_source FROM sub_departments ORDER BY id"
        ).fetchall()
    return [SubDepartment.model_validate(dict(row)) for row in rows]


@app.get("/questions", response_model=list[Question])
def list_questions() -> list[Question]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, text, status, constitution_hash, asked_at FROM questions ORDER BY asked_at DESC"
        ).fetchall()
    return [Question.model_validate(dict(row)) for row in rows]


@app.get("/questions/{question_id}", response_model=Question)
def get_question(question_id: str) -> Question:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, text, status, constitution_hash, asked_at FROM questions WHERE id = ?",
            (question_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Question not found")
    return Question.model_validate(dict(row))


@app.get("/questions/{question_id}/events", response_model=list[Event])
def list_question_events(question_id: str) -> list[Event]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT seq, question_id, time, actor, type, ref, payload FROM events WHERE question_id = ? ORDER BY seq ASC",
            (question_id,),
        ).fetchall()
    return [Event.model_validate(dict(row)) for row in rows]


@app.get("/questions/{question_id}/evidence", response_model=list[Evidence])
def list_question_evidence(question_id: str) -> list[Evidence]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT question_id, id, sub_department_id, source, fetched_at,
                   value, summary, status, reason, reviewed_by
            FROM evidence
            WHERE question_id = ?
            ORDER BY id ASC
            """,
            (question_id,),
        ).fetchall()
    return [Evidence.model_validate(dict(row)) for row in rows]


@app.get("/questions/{question_id}/plans", response_model=list[Plan])
def list_question_plans(question_id: str) -> list[Plan]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT question_id, id, revision, made_by, plan, total_cost_eur,
                   verdict, findings, judged_by, constitution_hash
            FROM plans
            WHERE question_id = ?
            ORDER BY id ASC, revision ASC
            """,
            (question_id,),
        ).fetchall()
    return [Plan.model_validate(dict(row)) for row in rows]


@app.post("/runs")
def create_run(req: RunRequest) -> dict[str, Any]:
    """Execute a complete multi-agent crisis run through the orchestrator state machine."""
    q_id = req.id or f"Q_{int(time.time())}"
    return run_orchestration(
        question_id=q_id,
        question_text=req.text,
        intake_data=req.intake,
        force_fallback=req.force_fallback,
    )
