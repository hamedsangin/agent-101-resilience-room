from __future__ import annotations

import asyncio
import json
import time
from typing import Any
from contextlib import asynccontextmanager
from pathlib import Path
import yaml
from fastapi import FastAPI, HTTPException, Request, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from .config import CONSTITUTION_PATH
from .db import emit_event, get_conn, get_constitution_hash, init_db
from .mock_api import router as mock_api_router
from .orchestrator import inject_event_and_replan, run_orchestration
from .schemas import (
    ConstitutionArticle,
    ConstitutionResponse,
    DebateStep,
    Department,
    Event,
    Evidence,
    HumanDecisionRequest,
    HumanDecisionResponse,
    InjectEventRequest,
    InjectEventResponse,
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

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(mock_api_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "constitution_hash": get_constitution_hash()}


@app.get("/constitution", response_model=ConstitutionResponse)
def get_constitution() -> ConstitutionResponse:
    """Return the 5 Articles, hash, entrenchment, and limits of the Resilience Room Constitution."""
    c_path = Path(CONSTITUTION_PATH)
    if not c_path.exists():
        raise HTTPException(status_code=500, detail="Constitution file not found")

    with open(c_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    articles: list[ConstitutionArticle] = []
    for a in data.get("articles", []):
        raw_id = a.get("id", "A1")
        art_num = int(raw_id[1:]) if raw_id.startswith("A") and raw_id[1:].isdigit() else 1
        action = "veto" if a.get("overridable_by") == "none" else "escalate"
        title = a.get("title", f"Article {art_num}")
        articles.append(
            ConstitutionArticle(
                article=art_num,
                name=title.lower().replace(" ", "_"),
                title=f"Article {art_num}: {title}",
                entrenched=bool(a.get("entrenched", False)),
                description=a.get("text", "").strip(),
                action_on_violation=action,
            )
        )

    cabinet = data.get("powers", {}).get("cabinet", {})
    ministers = cabinet.get("ministers", {}).get("members", [])
    dept_names = [m["id"] if isinstance(m, dict) else str(m) for m in ministers] or [
        "health",
        "mobility",
        "operations",
    ]

    return ConstitutionResponse(
        constitution_hash=get_constitution_hash(),
        articles=articles,
        budget_limit_eur=40000.0,
        duty_officer_ceiling_eur=50000.0,
        departments=dept_names,
    )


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


@app.get("/questions/{question_id}/debate", response_model=list[DebateStep])
def get_question_debate(question_id: str) -> list[DebateStep]:
    """Return the transparent agent dialogue log (who called whom, roles, prompts, outputs, models)."""
    with get_conn() as conn:
        q_row = conn.execute("SELECT id FROM questions WHERE id = ?", (question_id,)).fetchone()
        if not q_row:
            raise HTTPException(status_code=404, detail="Question not found")

        rows = conn.execute(
            """
            SELECT id, question_id, parent_id, role, department_id, step, prompt, output, model, tokens_in, latency_ms
            FROM agent_responses
            WHERE question_id = ?
            ORDER BY id ASC
            """,
            (question_id,),
        ).fetchall()

    steps: list[DebateStep] = []
    for r in rows:
        r_dict = dict(r)
        out_raw = r_dict.get("output", "")
        try:
            parsed_out = json.loads(out_raw)
        except Exception:
            parsed_out = out_raw
        r_dict["output"] = parsed_out
        steps.append(DebateStep.model_validate(r_dict))

    return steps


@app.post("/questions/{question_id}/decide", response_model=HumanDecisionResponse)
def decide_question(question_id: str, req: HumanDecisionRequest) -> HumanDecisionResponse:
    """Human-in-the-Loop decision endpoint for Mayor / Duty Officer escalation."""
    with get_conn() as conn:
        q_row = conn.execute("SELECT id, status FROM questions WHERE id = ?", (question_id,)).fetchone()
        if not q_row:
            raise HTTPException(status_code=404, detail="Question not found")

        target_plan = req.plan_id or "P1"
        if req.action == "approve":
            new_status = "done"
            note_text = f"Approved by {req.decision_by}: {req.reason}"
            new_verdict = "pass"
        elif req.action == "reject":
            new_status = "deadlock"
            note_text = f"Rejected by {req.decision_by}: {req.reason}"
            new_verdict = "blocked"
        elif req.action == "modify_budget":
            new_status = "done"
            budget_val = req.new_budget_limit_eur or 40000.0
            note_text = f"Budget modified to €{budget_val:.0f} by {req.decision_by}: {req.reason}"
            new_verdict = "pass"
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported action: {req.action}")

        # Update matching plan records
        p_rows = conn.execute(
            "SELECT id, revision, findings FROM plans WHERE question_id = ? AND id = ?",
            (question_id, target_plan),
        ).fetchall()
        for p in p_rows:
            f_list = []
            if p["findings"]:
                try:
                    f_list = json.loads(p["findings"])
                    if not isinstance(f_list, list):
                        f_list = [str(f_list)]
                except Exception:
                    f_list = [p["findings"]]
            f_list.append(note_text)
            conn.execute(
                """
                UPDATE plans SET verdict = ?, findings = ?
                WHERE question_id = ? AND id = ? AND revision = ?
                """,
                (new_verdict, json.dumps(f_list, ensure_ascii=False), question_id, target_plan, p["revision"]),
            )

        conn.execute("UPDATE questions SET status = ? WHERE id = ?", (new_status, question_id))

        emit_event(
            conn=conn,
            question_id=question_id,
            actor=req.decision_by,
            event_type="human_decision",
            ref=target_plan,
            payload={
                "action": req.action,
                "reason": req.reason,
                "plan_id": target_plan,
                "new_budget_limit_eur": req.new_budget_limit_eur,
            },
        )
        conn.commit()

    return HumanDecisionResponse(
        status="success",
        question_id=question_id,
        new_status=new_status,
        action=req.action,
        decision_by=req.decision_by,
        reason=req.reason,
        plan_id=target_plan,
    )


@app.post("/questions/{question_id}/inject-event", response_model=InjectEventResponse)
def inject_event(question_id: str, req: InjectEventRequest) -> InjectEventResponse:
    """Inject an unforeseen crisis event live during demo and re-plan dynamically (Mandatory #6)."""
    with get_conn() as conn:
        q_row = conn.execute("SELECT id FROM questions WHERE id = ?", (question_id,)).fetchone()
        if not q_row:
            raise HTTPException(status_code=404, detail="Question not found")

    try:
        result = inject_event_and_replan(
            question_id=question_id,
            headline=req.headline,
            detail=req.detail,
            affected_department=req.affected_department,
            cost_impact_eur=req.cost_impact_eur,
            force_fallback=req.force_fallback,
        )
        return InjectEventResponse.model_validate(result)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/events/stream")
async def stream_events(
    request: Request,
    question_id: str | None = None,
    last_seq: int = 0,
    last_event_id: str | None = Header(None, alias="Last-Event-ID"),
):
    """Real-time Server-Sent Events (SSE) streaming endpoint for live dashboard timeline updates."""
    if last_event_id and last_seq == 0:
        try:
            last_seq = int(last_event_id)
        except ValueError:
            pass

    async def event_generator():
        current_seq = last_seq
        while True:
            if await request.is_disconnected():
                break

            with get_conn() as conn:
                if question_id:
                    rows = conn.execute(
                        """
                        SELECT seq, question_id, time, actor, type, ref, payload
                        FROM events
                        WHERE question_id = ? AND seq > ?
                        ORDER BY seq ASC
                        """,
                        (question_id, current_seq),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT seq, question_id, time, actor, type, ref, payload
                        FROM events
                        WHERE seq > ?
                        ORDER BY seq ASC
                        """,
                        (current_seq,),
                    ).fetchall()

            if rows:
                for r in rows:
                    ev_dict = dict(r)
                    current_seq = max(current_seq, ev_dict["seq"])
                    yield f"id: {ev_dict['seq']}\nevent: {ev_dict['type']}\ndata: {json.dumps(ev_dict, ensure_ascii=False)}\n\n"
            else:
                yield ": ping\n\n"

            await asyncio.sleep(0.5)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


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
