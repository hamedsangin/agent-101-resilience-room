from __future__ import annotations

import asyncio
import json
import time
from typing import Any
from contextlib import asynccontextmanager
from pathlib import Path
import yaml
from fastapi import FastAPI, HTTPException, Request, Header, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, FileResponse

from .config import CONSTITUTION_PATH
from .db import emit_event, get_conn, get_constitution_hash, init_db
from .mock_api import router as mock_api_router
from .orchestrator import inject_event_and_replan, run_orchestration
from .schemas import (
    ApiAnswerRequest,
    ApiInjectRequest,
    ApiRunRequest,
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
    q_text = req.text or req.question or "A heat wave hits Bolzano tomorrow and an open-air concert for 8,000 people is planned in Piazza Walther at 16:00. What should the city do?"
    return run_orchestration(
        question_id=q_id,
        question_text=q_text,
        intake_data=req.intake,
        force_fallback=req.force_fallback,
    )


# ------------------------------------------------------------------------------
# Frontend Event Transformer & /api Endpoints (Supporting VITE_BACKEND=1)
# ------------------------------------------------------------------------------

BUDGET_LIMIT_EUR = 40000.0

# The public API behind each fact source, so an operator can open the source of any claim.
SOURCE_URLS = {
    "open-meteo": "https://api.open-meteo.com/v1/forecast?latitude=46.4983&longitude=11.3548&hourly=temperature_2m,apparent_temperature,uv_index&timezone=Europe/Rome",
    "odh-meteo": "https://tourism.api.opendatahub.com/v1/Weather?language=en",
    "odh-mobility": "https://mobility.api.opendatahub.com/v2/flat",
    "odh-tourism": "https://tourism.api.opendatahub.com/v1/Event",
    "gtfs": "https://gtfs.api.opendatahub.com/v1/realtime/sta-time-tables",
    "overpass": "https://overpass-api.de/api/interpreter",
    "odh-hydro": "https://mobility.api.opendatahub.com/v2/flat/MeteoStation",
}
# Short labels that fit on the map, per sub-department.
FACT_LABELS = {
    "weather": lambda v: f"Feels like {v.get('window_max_apparent_temperature_c')}°C" if v.get("window_max_apparent_temperature_c") is not None else "Weather forecast",
    "meteo": lambda v: f"{v.get('ground_stations_count', '?')} weather stations",
    "medical": lambda v: "Hospitals + ER (assumed)",
    "traffic": lambda v: f"Traffic {str(v.get('status', '')).lower()}".strip(),
    "transit": lambda v: f"Buses {v.get('average_delay_minutes', '?')} min late",
    "parking": lambda v: f"{v.get('total_free_spaces', '?')} parking spaces free",
    "events": lambda v: "Event registry",
    "venues": lambda v: "Fountains + shelters",
    "civil_protection": lambda v: "Depot list (assumed)",
    "hydro": lambda v: "River level",
}


def _norm_findings(pv: dict[str, Any]) -> list[dict[str, Any]]:
    """The court's findings as the UI reads them: one entry per article the plan fails, with the court's words."""
    import re as _re
    verdict = pv.get("verdict", "pass")
    checked = pv.get("articles_checked") or {}
    failing = [k.split("_")[0] for k, v in checked.items() if str(v).lower() not in ("pass", "ok", "true")]
    severity = "block" if verdict == "block" else "reserved"
    out = []
    for f in pv.get("findings") or []:
        if isinstance(f, dict):
            out.append(f)
            continue
        s = str(f)
        low = s.lower()
        coded = _re.match(r"\s*(A[1-5])\b", s)            # the constitution's code checks start with the article
        if coded and any(b in low for b in ("has no evidence", "non-existent", "rejected by ministry", "requires", "must be", "adds car traffic", "exceeds")):
            reserved = "exceeds" in low or "must_cite" in low
            out.append({"article": coded.group(1), "severity": "reserved" if reserved else severity, "status": "open", "message": s.split(":", 1)[-1].strip()})
            continue
        m = _re.search(r"\b(A[1-5])\b", s)
        art = m.group(1) if m else None
        if art in failing:
            out.append({"article": art, "severity": severity, "status": "open", "message": s})
    for art in failing:
        if not any(x.get("article") == art for x in out):
            out.append({"article": art, "severity": severity, "status": "open", "message": "The court found this article not met."})
    return out


def _source_url(source: str) -> str:
    for key, url in SOURCE_URLS.items():
        if source and source.startswith(key):
            return url
    return ""


def _llm_event(conn: Any, ref: Any, agent: str, seq: float, time_str: str) -> list[dict[str, Any]]:
    """The exact prompt and reply behind a model-written step (ref '#<agent_responses.id>')."""
    if not (isinstance(ref, str) and ref.startswith("#") and ref[1:].isdigit()):
        return []
    row = conn.execute("SELECT prompt, output, model, latency_ms FROM agent_responses WHERE id = ?", (int(ref[1:]),)).fetchone()
    if not row:
        return []
    return [{
        "seq": seq,
        "ts": time_str,
        "type": "llm.call",
        "from": agent,
        "agent": agent,
        "model": row["model"],
        "system": "",
        "user": row["prompt"] or "",
        "response": row["output"] or "",
        "latency_s": round((row["latency_ms"] or 0) / 1000, 1),
    }]


def _norm_measures(ms: Any) -> list[dict[str, Any]]:
    """Measures as the frontend reads them: every measure has cost_eur."""
    out = []
    for m in ms or []:
        if isinstance(m, dict):
            m = dict(m)
            m.setdefault("cost_eur", m.get("estimated_cost_eur") or 0)
            m.setdefault("id", f"M{len(out) + 1}")
            m.setdefault("summary", m.get("title") or m.get("description") or "")
            out.append(m)
    return out


def _latest_plans(conn: Any, q_id: str) -> dict[str, dict[str, Any]]:
    """Latest revision of each plan (P1, P2) for a question, as {id: {label, measures, total}}."""
    plans: dict[str, dict[str, Any]] = {}
    for row in conn.execute(
        "SELECT id, revision, plan, total_cost_eur FROM plans WHERE question_id = ? ORDER BY revision",
        (q_id,),
    ).fetchall():
        try:
            body = json.loads(row["plan"]) if row["plan"] else {}
        except Exception:
            body = {}
        plans[row["id"]] = {
            "id": row["id"],
            "label": body.get("name") or body.get("label") or f"Option {row['id']}",
            "measures": _norm_measures(body.get("measures")),
            "total": float(row["total_cost_eur"] or 0),
        }
    return plans


def _final_events(conn: Any, q_id: str, plan_id: str, seq: float, time_str: str) -> list[dict[str, Any]]:
    """plan.final + run.end for the plan that was actually chosen."""
    chosen = _latest_plans(conn, q_id).get(plan_id)
    if not chosen:
        return []
    return [
        {
            "seq": seq + 0.1,
            "ts": time_str,
            "type": "plan.final",
            "from": "orchestrator",
            "to": "operator",
            "plan": {"id": chosen["id"], "label": chosen["label"], "measures": chosen["measures"]},
            "verdict": {"status": "pass", "total_cost_eur": chosen["total"]},
        },
        {
            "seq": seq + 0.2,
            "ts": time_str,
            "type": "run.end",
            "from": "orchestrator",
            "status": "decided",
            "text": "Plan decided and signed.",
        },
    ]


def format_event_for_frontend(r: dict[str, Any], conn: Any) -> list[dict[str, Any]]:
    """Format SQLite events into the exact event contract consumed by frontend useRoom.js."""
    ev_type = r.get("type", "")
    actor = r.get("actor", "")
    seq = r.get("seq", 0)
    time_str = r.get("time", "")
    q_id = r.get("question_id", "")
    ref = r.get("ref", "")
    payload_raw = r.get("payload", "")

    p: dict[str, Any] = {}
    if isinstance(payload_raw, dict):
        p = payload_raw
    elif isinstance(payload_raw, str) and payload_raw.strip():
        try:
            p = json.loads(payload_raw)
            if not isinstance(p, dict):
                p = {"raw": p}
        except Exception:
            p = {"text": payload_raw}

    # If already a complete event conforming to useRoom.js
    if isinstance(p, dict) and "type" in p and ("from" in p or "actor" in p):
        p.setdefault("seq", seq)
        p.setdefault("ts", time_str)
        return [p]

    events: list[dict[str, Any]] = []

    if ev_type in ("question", "run.start"):
        q_text = p.get("text") or p.get("question") or "Crisis scenario"
        intake_obj = p.get("intake") or {}
        place_val = intake_obj.get("place", "Bolzano/Bozen")
        attendance_val = intake_obj.get("attendance", 5000)

        events.append({
            "seq": seq,
            "ts": time_str,
            "type": "run.start",
            "from": "operator",
            "to": "orchestrator",
            "run_id": q_id,
            "question": q_text,
            "mode": "live",
            "constitution": {"version": "2.0.0", "hash": get_constitution_hash()},
            "text": q_text,
        })
        events.append({
            "seq": seq + 0.01,
            "ts": time_str,
            "type": "intake.check",
            "from": "orchestrator",
            "field": "place",
            "value": place_val,
            "status": "ok",
            "why": "incident site location extracted from the situation report",
        })
        events.append({
            "seq": seq + 0.02,
            "ts": time_str,
            "type": "intake.check",
            "from": "orchestrator",
            "field": "attendance",
            "value": attendance_val,
            "status": "ok",
            "why": "estimated crowd or population in vicinity",
        })

    elif ev_type in ("fact", "evidence.add"):
        sub_dept = p.get("sub_department", "weather")
        val = p.get("value", {})
        summary = p.get("summary", "")
        source = p.get("source", "open-data")
        live = not p.get("is_snapshot", False)

        try:
            row = conn.execute(
                "SELECT id, sub_department_id, source, fetched_at, value, summary, status FROM evidence WHERE question_id = ? AND id = ?",
                (q_id, ref or p.get("id")),
            ).fetchone()
            if row:
                if row["sub_department_id"]:
                    sub_dept = row["sub_department_id"]
                source = row["source"]
                summary = row["summary"]
                raw_v = row["value"]
                try:
                    val = json.loads(raw_v) if isinstance(raw_v, str) else raw_v
                except Exception:
                    val = {"raw": raw_v}
        except Exception:
            pass

        owner = "health" if sub_dept in ("weather", "meteo", "medical") else (
            "mobility" if sub_dept in ("traffic", "transit", "parking") else "operations"
        )

        events.append({
            "seq": seq,
            "ts": time_str,
            "type": "evidence.add",
            "from": f"staff.{sub_dept}",
            "to": owner,
            "evidence": {
                "id": ref or p.get("id", f"E_{seq}"),
                "source": source,
                "url": p.get("url") or _source_url(source),
                "label": FACT_LABELS.get(sub_dept, lambda v: "")(val if isinstance(val, dict) else {}),
                "fetched_at": time_str,
                "summary": summary,
                "value": val,
                "live": live,
                "owner": owner,
            },
        })

    elif ev_type == "route":
        from backend.geocode import locate
        checklist = p.get("checklist", {}) or {}
        site = locate(checklist.get("place"), checklist.get("threat_type"))
        events.extend(_llm_event(conn, ref, "orchestrator", seq - 0.5, time_str))
        depts = p.get("selected_departments", ["health", "mobility", "operations"])
        rule = p.get("routing_reason", "Hazard scenario routed across specialized departments")
        events.append({
            "seq": seq,
            "ts": time_str,
            "type": "route",
            "from": "orchestrator",
            "to": depts,
            "rule": rule,
            "text": f"Calls {len(depts)} ministries.",
            "grounds": rule,
            "site": site,
            "model": "orchestrator",
        })

    elif ev_type == "proposal":
        measures = _norm_measures(p.get("measures") or p.get("proposed_measures"))
        for i, rv in enumerate(p.get("reviewed_evidence") or []):
            if not isinstance(rv, dict) or not rv.get("id"):
                continue
            rejected = rv.get("status") == "rejected"
            events.append({
                "seq": seq - 0.6 + i / 100,
                "ts": time_str,
                "type": "evidence.review",
                "from": actor,
                "to": "orchestrator",
                "evidence_id": rv["id"],
                "decision": "reject" if rejected else "accept",
                "grounds": rv.get("reason") or ("Checked against the scenario and kept." if not rejected else "Thrown out."),
            })
        events.extend(_llm_event(conn, ref, actor, seq - 0.2, time_str))
        cites = sorted({c for m in measures for c in (m.get("cites") or []) if isinstance(c, str)})
        events.append({
            "seq": seq,
            "ts": time_str,
            "type": "proposal",
            "from": actor,
            "to": "orchestrator",
            "measures": measures,
            "cites": cites,
            "revision": p.get("revision", 1),
            "text": p.get("findings") or f"Proposes {len(measures)} measures.",
            "note": p.get("routing_reason", ""),
            "model": actor,
        })

    elif ev_type in ("plan", "plan.merged"):
        if isinstance(ref, str) and (ref == "P1" or ref.startswith("P1_rev")):
            rev = int(ref.split("_rev")[1]) if "_rev" in ref else 0
            mk = conn.execute(
                "SELECT made_by FROM plans WHERE question_id = ? AND id = 'P1' AND revision = ?", (q_id, rev)
            ).fetchone()
            if mk and mk["made_by"]:
                events.extend(_llm_event(conn, f"#{mk['made_by']}", "orchestrator", seq - 0.5, time_str))
        plan_id = p.get("id", ref or "P1")
        label = p.get("name", p.get("label", f"Option {plan_id}"))
        measures = _norm_measures(p.get("measures"))
        cost_eur = p.get("total_cost_eur", 0.0)
        events.append({
            "seq": seq,
            "ts": time_str,
            "type": "plan.merged",
            "from": "orchestrator",
            "to": "critic",
            "plans": [{
                "id": plan_id,
                "label": label,
                "measures": measures,
                "total": cost_eur,
            }],
            "tradeoffs": p.get("tradeoffs", ""),
            "model": "orchestrator",
        })

    elif ev_type == "audit":
        dept = p.get("department_audited", "")
        defects = [d for d in (p.get("defects") or []) if isinstance(d, dict)]
        events.extend(_llm_event(conn, ref, "critic", seq - 0.2, time_str))
        if not defects:
            events.append({
                "seq": seq, "ts": time_str, "type": "audit", "from": "critic", "to": dept,
                "text": f"Auditor-General: {dept} proposal cleared, every measure cites accepted evidence.",
            })
        else:
            binding = p.get("verdict") == "return_binding"
            detail = " ".join(d.get("detail", "") for d in defects)
            events.append({
                "seq": seq, "ts": time_str, "type": "objection", "from": "critic", "to": dept,
                "binding": binding, "text": f"Auditor-General on {dept}: {detail}",
            })
            if not binding:
                events.append({
                    "seq": seq + 0.1, "ts": time_str, "type": "overrule", "from": "orchestrator", "to": "critic",
                    "text": "Advisory only, so the proposal goes ahead. The objection stays on record.",
                })

    elif ev_type == "verdict":
        plan_verdicts = p.get("plan_verdicts", [])
        events.extend(_llm_event(conn, ref, "critic", seq - 0.5, time_str))
        if plan_verdicts:
            totals = {k: v["total"] for k, v in _latest_plans(conn, q_id).items()}
            for i, pv in enumerate(plan_verdicts):
                p_id = pv.get("plan_id", "P1")
                v_stat = pv.get("verdict", "pass")
                events.append({
                    "seq": seq + i / 10,
                    "ts": time_str,
                    "type": "verdict",
                    "from": "critic",
                    "to": "orchestrator",
                    "plan_id": p_id,
                    "verdict": {
                        "status": v_stat,
                        "total_cost_eur": pv.get("total_cost_eur") or totals.get(p_id, 0.0),
                        "findings": _norm_findings(pv),
                        "constitution_hash": get_constitution_hash(),
                    },
                })
        else:
            findings = p.get("findings", [])
            v_stat = p.get("verdict", p.get("status", "pass"))
            events.append({
                "seq": seq,
                "ts": time_str,
                "type": "verdict",
                "from": "critic",
                "to": "orchestrator",
                "plan_id": p.get("plan_id", "P1"),
                "verdict": {
                    "status": v_stat,
                    "total_cost_eur": p.get("total_cost_eur", 0.0),
                    "findings": findings,
                    "constitution_hash": get_constitution_hash(),
                },
            })

    elif ev_type == "escalation" and (str(ref or "").startswith("revision_round") or "failing_departments" in p):
        depts = p.get("failing_departments", [])
        events.append({
            "seq": seq,
            "ts": time_str,
            "type": "revise",
            "from": "orchestrator",
            "to": depts,
            "text": f"The court blocked the plan. Sends {', '.join(depts) or 'the ministries'} back to revise.",
        })

    elif ev_type == "escalation":
        q_text = p.get("question", p.get("reason", "Article 5 budget limit exceeded. The Mayor must decide."))
        why_text = p.get("why") or (
            "\n".join(p.get("blockers", [])) if p.get("blockers") else (
                f"Article 5 budget limit exceeded (€{p.get('total_cost_eur', 0):,.0f} > €{p.get('budget_limit_eur', 40000):,.0f})." if p.get("total_cost_eur") else None
            )
        )
        options = p.get("options") or [
            {
                "plan_id": pid,
                "label": f"{pid}: {pl['label']}",
                "total_cost_eur": pl["total"],
                "over_budget_by": max(0.0, pl["total"] - BUDGET_LIMIT_EUR),
            }
            for pid, pl in sorted(_latest_plans(conn, q_id).items())
        ]
        extra = p.get("extra_options", [{"id": "reject", "label": "Reject both plans"}])
        events.append({
            "seq": seq,
            "ts": time_str,
            "type": "escalation",
            "from": "critic",
            "to": "human",
            "id": ref or f"esc_{seq}",
            "text": q_text,
            "ask": q_text,
            "why": why_text,
            "blockers": p.get("blockers") or ([why_text] if why_text else []),
            "options": options,
            "extra_options": extra,
            "allow_custom_directive": p.get("allow_custom_directive", True),
        })

    elif ev_type in ("human_decision", "human.decision"):
        choice = p.get("choice", p.get("plan_id", "P1"))
        plan_id = p.get("plan_id") or ("P1" if choice in ("custom_directive", "custom") else choice)
        events.append({
            "seq": seq,
            "ts": time_str,
            "type": "human.decision",
            "from": "human",
            "to": "orchestrator",
            "choice": choice,
            "plan_id": plan_id,
            "reason": p.get("reason", f"Chosen by Mayor: {choice}"),
        })
        if p.get("action") != "reject":
            events.extend(_final_events(conn, q_id, plan_id, seq, time_str))

    elif ev_type in ("unforeseen_event", "inject"):
        events.append({
            "seq": seq,
            "ts": time_str,
            "type": "inject",
            "from": "operator",
            "to": "orchestrator",
            "text": p.get("headline", p.get("text", "Unforeseen event sprung live")),
            "affects": [p.get("affected_department", "mobility")],
        })

    elif ev_type == "decision":
        status = p.get("status", "done")
        last_plan = conn.execute(
            "SELECT MAX(seq) AS s FROM events WHERE question_id = ? AND type = 'plan' AND seq < ?", (q_id, seq)
        ).fetchone()["s"] or 0
        judged = conn.execute(
            "SELECT 1 FROM events WHERE question_id = ? AND type = 'verdict' AND seq > ? AND seq < ?", (q_id, last_plan, seq)
        ).fetchone()
        if status in ("done", "deadlock") and not judged:
            latest = {}
            for row in conn.execute(
                "SELECT id, verdict, total_cost_eur FROM plans WHERE question_id = ? ORDER BY revision", (q_id,)
            ).fetchall():
                latest[row["id"]] = row
            for i, (pid, row) in enumerate(sorted(latest.items())):
                events.append({
                    "seq": seq - 0.5 + i / 10,
                    "ts": time_str,
                    "type": "verdict",
                    "from": "critic",
                    "to": "orchestrator",
                    "plan_id": pid,
                    "verdict": {
                        "status": row["verdict"] or "pass",
                        "total_cost_eur": row["total_cost_eur"],
                        "findings": [],
                        "constitution_hash": get_constitution_hash(),
                    },
                })
        if status == "done":
            # the plan the mayor chose earlier (if any) stays the decision; otherwise P1
            row = conn.execute(
                "SELECT ref, payload FROM events WHERE question_id = ? AND type = 'human.decision' AND seq < ? "
                "ORDER BY seq DESC LIMIT 1",
                (q_id, seq),
            ).fetchone()
            choice = row["ref"] if row and row["ref"] in ("P1", "P2") else "P1"
            events.extend(_final_events(conn, q_id, choice, seq, time_str))
        elif status == "deadlock":
            events.append({
                "seq": seq + 0.1,
                "ts": time_str,
                "type": "run.end",
                "from": "orchestrator",
                "status": "deadlock",
                "text": "No plan passed the constitution after the revision rounds. A human must take over.",
            })
            # stop and ask the one question only the mayor may answer
            events.append({
                "seq": seq + 0.2,
                "ts": time_str,
                "type": "escalation",
                "from": "critic",
                "to": "human",
                "id": f"deadlock_{q_id}",
                "text": "The ministries could not fix the court's objections in two revision rounds. "
                        "Approve one plan on your own authority, or reject both?",
                "options": [
                    {"plan_id": pid, "label": f"{pid}: {pl['label']}", "total_cost_eur": pl["total"],
                     "over_budget_by": max(0.0, pl["total"] - BUDGET_LIMIT_EUR)}
                    for pid, pl in sorted(_latest_plans(conn, q_id).items())
                ],
                "extra_options": [{"id": "reject", "label": "Reject both plans"}],
            })
        # needs_human: nothing to add, the escalation already put the question to the mayor

    else:
        events.append({
            "seq": seq,
            "ts": time_str,
            "type": ev_type,
            "from": actor or "orchestrator",
            "to": "operator",
            "text": str(p),
        })

    return events


@app.get("/api/constitution")
def api_get_constitution() -> dict[str, Any]:
    """Return the Constitution representation expected by frontend App.jsx & AgentScreen.jsx."""
    c_path = Path(CONSTITUTION_PATH)
    data: dict[str, Any] = {}
    if c_path.exists():
        with open(c_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}

    raw_articles = data.get("articles", [])
    articles = []
    for a in raw_articles:
        raw_id = a.get("id", "A1")
        title = a.get("title", raw_id)
        why = a.get("why") or a.get("description") or a.get("text", "")
        articles.append({
            "id": raw_id,
            "title": title,
            "why": why.strip(),
        })

    c_hash = get_constitution_hash()
    return {
        "name": data.get("name", "Constitution of the Resilience Room"),
        "version": data.get("version", "2.0.0"),
        "hash": c_hash,
        "constitution_hash": c_hash,
        "articles": articles,
        "powers": data.get("powers", {}),
        "budget_limit_eur": 40000.0,
        "duty_officer_ceiling_eur": 50000.0,
    }


@app.get("/api/stream")
async def api_stream_events(
    request: Request,
    last_event_id: str | None = Header(None, alias="Last-Event-ID"),
):
    """Server-Sent Events (SSE) streaming endpoint consumed by frontend useRoom.js onmessage.

    Only streams events from the LATEST question so old runs don't confuse the UI.
    When a new run.start arrives, the frontend's reduce() resets state automatically.
    """
    last_seq = 0
    if last_event_id:
        try:
            last_seq = int(last_event_id)
        except ValueError:
            pass

    async def event_generator():
        current_seq = last_seq
        current_question: str | None = None
        while True:
            if await request.is_disconnected():
                break

            with get_conn() as conn:
                # Find the latest question to scope events to the current run only.
                if current_question is None:
                    latest_q = conn.execute(
                        "SELECT id FROM questions ORDER BY asked_at DESC LIMIT 1"
                    ).fetchone()
                    if latest_q:
                        current_question = latest_q["id"]

                if current_question:
                    rows = conn.execute(
                        """
                        SELECT seq, question_id, time, actor, type, ref, payload
                        FROM events
                        WHERE question_id = ? AND seq > ?
                        ORDER BY seq ASC
                        """,
                        (current_question, current_seq),
                    ).fetchall()
                else:
                    rows = []

                # Check if a newer question appeared (new /api/run call)
                newest = conn.execute(
                    "SELECT id FROM questions ORDER BY asked_at DESC LIMIT 1"
                ).fetchone()
                if newest and newest["id"] != current_question:
                    current_question = newest["id"]
                    current_seq = 0  # reset so the new run streams from the top
                    rows = conn.execute(
                        """
                        SELECT seq, question_id, time, actor, type, ref, payload
                        FROM events
                        WHERE question_id = ? AND seq > ?
                        ORDER BY seq ASC
                        """,
                        (current_question, current_seq),
                    ).fetchall()

                if rows:
                    for r in rows:
                        row_dict = dict(r)
                        current_seq = max(current_seq, row_dict["seq"])
                        formatted_list = format_event_for_frontend(row_dict, conn)
                        for fev in formatted_list:
                            # CRITICAL: Do NOT send custom "event: ..." line!
                            # Omission defaults to "message", which triggers es.onmessage in useRoom.js!
                            yield f"id: {row_dict['seq']}\ndata: {json.dumps(fev, ensure_ascii=False)}\n\n"
                else:
                    yield ": ping\n\n"

            await asyncio.sleep(0.4)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/api/run")
async def api_run(req: ApiRunRequest, background_tasks: BackgroundTasks) -> dict[str, Any]:
    """Trigger an orchestration run in the background so events stream smoothly to frontend."""
    q_text = req.question or req.text or "A heat wave hits Bolzano tomorrow and an open-air concert for 8,000 people is planned in Piazza Walther at 16:00. What should the city do?"
    q_id = req.id or f"Q_{int(time.time())}"

    background_tasks.add_task(
        run_orchestration,
        question_id=q_id,
        question_text=q_text,
        intake_data=req.intake,
        force_fallback=req.force_fallback,
    )
    return {"status": "started", "question_id": q_id, "text": q_text}


EVENT_MAP = {
    "temp_plus_4": {
        "headline": "Forecast is 4°C hotter",
        "detail": "Open-Meteo extreme peak update: apparent temperature curve shifted +4°C, peaking above 41°C.",
        "affected_department": "health",
        "cost_impact_eur": 5000.0,
    },
    "bridge_closed": {
        "headline": "Talvera bridge closed",
        "detail": "Emergency inspection closed Talvera bridge to vehicular traffic; rerouting via Druso required.",
        "affected_department": "mobility",
        "cost_impact_eur": 3000.0,
    },
    "bus_line_down": {
        "headline": "Bus line 5 is down",
        "detail": "SASAbus line 5 technical failure; transit capacity to central core reduced by 40%.",
        "affected_department": "mobility",
        "cost_impact_eur": 2000.0,
    },
    "garage_full": {
        "headline": "Centre garage is full",
        "detail": "Walther and Portici garages report 100% capacity; park-and-ride shuttles required.",
        "affected_department": "mobility",
        "cost_impact_eur": 1500.0,
    },
}


@app.post("/api/inject")
def api_inject(req: ApiInjectRequest, background_tasks: BackgroundTasks) -> dict[str, Any]:
    """Inject an unforeseen event via the frontend 'Send news' dropdown buttons."""
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM questions ORDER BY asked_at DESC LIMIT 1").fetchone()
        if not row:
            raise HTTPException(status_code=400, detail="No active question to inject event into")
        q_id = row["id"]

    ev_info = EVENT_MAP.get(req.event or "", {})
    headline = req.headline or ev_info.get("headline", req.event or "Unforeseen event")
    detail = req.detail or ev_info.get("detail", "Live situation change sprung during crisis operation.")
    aff_dept = req.affected_department if req.headline else ev_info.get("affected_department", "mobility")
    cost_imp = req.cost_impact_eur or ev_info.get("cost_impact_eur", 0.0)

    background_tasks.add_task(
        inject_event_and_replan,
        question_id=q_id,
        headline=headline,
        detail=detail,
        affected_department=aff_dept,
        cost_impact_eur=cost_imp,
        force_fallback=req.force_fallback,
    )
    return {"status": "ok", "question_id": q_id, "headline": headline}


@app.post("/api/answer")
def api_answer(req: ApiAnswerRequest) -> dict[str, Any]:
    """Human-in-the-Loop decision endpoint for Mayor resolution."""
    with get_conn() as conn:
        row = conn.execute("SELECT id, status FROM questions ORDER BY asked_at DESC LIMIT 1").fetchone()
        if not row:
            raise HTTPException(status_code=400, detail="No active question")
        q_id = row["id"]

        raw_choice = (req.choice or req.plan_id or "").strip()
        custom_text = (req.reason or "").strip()

        is_custom = raw_choice in ("custom_directive", "custom", "executive_directive") or (
            bool(custom_text)
            and custom_text not in ("Chosen on the operator screen", "Answered on the operator screen")
            and raw_choice not in ("P1", "P2", "cancel", "reject")
            and not raw_choice.startswith("Override")
        )

        if raw_choice in ("cancel", "reject"):
            action = "reject"
            new_status = "deadlock"
            verdict = "blocked"
            reason = req.reason or "Event cancelled by municipal authority"
            conn.execute("UPDATE questions SET status = ? WHERE id = ?", (new_status, q_id))
            emit_event(
                conn=conn,
                question_id=q_id,
                actor="human",
                event_type="human.decision",
                ref="reject",
                payload={
                    "choice": "cancel",
                    "action": "reject",
                    "reason": reason,
                    "decision_by": "Mayor of Bolzano",
                },
            )
            emit_event(
                conn=conn,
                question_id=q_id,
                actor="orchestrator",
                event_type="run.end",
                ref=q_id,
                payload={
                    "status": "deadlock",
                    "text": "Operations cancelled by municipal authority.",
                },
            )
        elif is_custom:
            action = "approve"
            new_status = "done"
            verdict = "pass"
            directive_text = custom_text if raw_choice in ("custom_directive", "custom", "executive_directive") else (raw_choice if raw_choice else custom_text)
            if not directive_text:
                directive_text = "Executive Directive issued by Mayor of Bolzano"
            reason = f"Mayor Executive Directive: {directive_text}"

            # Create or update P1 with the Mayor's executive directive
            existing_p1 = conn.execute(
                "SELECT plan, total_cost_eur, made_by, judged_by, revision FROM plans WHERE question_id = ? ORDER BY revision DESC LIMIT 1",
                (q_id,),
            ).fetchone()
            made_by = existing_p1["made_by"] if existing_p1 else 1
            judged_by = existing_p1["judged_by"] if existing_p1 else 1
            rev = (existing_p1["revision"] + 1) if existing_p1 else 0

            custom_measure = {
                "department": "operations",
                "type": "executive_order",
                "title": "Mayor Executive Order",
                "description": directive_text,
                "cites": ["E1"],
                "cost_eur": 0.0,
                "text_it": f"Direttiva Esecutiva del Sindaco: {directive_text}",
                "text_de": f"Bürgermeisterliche Exekutivrichtlinie: {directive_text}",
            }
            measures = [custom_measure]
            if existing_p1 and existing_p1["plan"]:
                try:
                    p1_body = json.loads(existing_p1["plan"])
                    p1_ms = p1_body.get("measures", [])
                    if p1_ms:
                        measures.extend(p1_ms)
                except Exception:
                    pass

            custom_plan_data = {
                "id": "P1",
                "name": f"Executive Directive: {directive_text[:50]}",
                "description": directive_text,
                "measures": measures,
                "total_cost_eur": sum(float(m.get("cost_eur", 0.0)) for m in measures),
                "trade_offs": "Enacted by executive prerogative of the Mayor of Bolzano to resolve constitutional deadlock.",
            }

            conn.execute(
                """
                INSERT OR REPLACE INTO plans (question_id, id, revision, made_by, plan, total_cost_eur, verdict, findings, judged_by, constitution_hash)
                VALUES (?, 'P1', ?, ?, ?, ?, 'pass', ?, ?, ?)
                """,
                (
                    q_id,
                    rev,
                    made_by,
                    json.dumps(custom_plan_data, ensure_ascii=False),
                    custom_plan_data["total_cost_eur"],
                    json.dumps([f"Enacted under Mayor Executive Prerogative: {directive_text}"], ensure_ascii=False),
                    judged_by,
                    get_constitution_hash(),
                ),
            )
            conn.execute("UPDATE questions SET status = ? WHERE id = ?", (new_status, q_id))

            emit_event(
                conn=conn,
                question_id=q_id,
                actor="human",
                event_type="human.decision",
                ref="P1",
                payload={
                    "choice": "custom_directive",
                    "plan_id": "P1",
                    "action": action,
                    "reason": reason,
                    "decision_by": "Mayor of Bolzano",
                    "directive": directive_text,
                },
            )
        else:
            action = "approve"
            new_status = "done"
            verdict = "pass"
            chosen_plan = "P1" if "P1" in raw_choice else ("P2" if "P2" in raw_choice else (raw_choice or "P1"))
            reason = req.reason or f"Approved {chosen_plan} on the operator screen"

            conn.execute(
                "UPDATE plans SET verdict = ? WHERE question_id = ? AND id = ?",
                (verdict, q_id, chosen_plan),
            )
            conn.execute("UPDATE questions SET status = ? WHERE id = ?", (new_status, q_id))

            emit_event(
                conn=conn,
                question_id=q_id,
                actor="human",
                event_type="human.decision",
                ref=chosen_plan,
                payload={
                    "choice": chosen_plan,
                    "plan_id": chosen_plan,
                    "action": action,
                    "reason": reason,
                    "decision_by": "Mayor of Bolzano",
                },
            )

        conn.commit()

    return {"status": "success", "question_id": q_id, "choice": raw_choice, "action": action}


@app.get("/api/logs/demo/demo-heatwave.jsonl")
def api_demo_logs():
    """Serve the rehearsal demonstration event log for frontend replay mode."""
    demo_file = Path(__file__).resolve().parent.parent / "frontend" / "public" / "demo-heatwave.jsonl"
    if not demo_file.exists():
        raise HTTPException(status_code=404, detail="Demo log file not found")
    return FileResponse(demo_file, media_type="application/x-ndjson")
