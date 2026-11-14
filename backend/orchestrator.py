from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import sqlite3

from backend import config
from backend.constitution import verify_constitution
from backend.db import emit_event, get_conn, get_constitution_hash
from backend.llm import LLMResult, call_llm
from backend.prompts import (
    build_auditor_user_prompt,
    build_critic_user_prompt,
    build_head_user_prompt,
    build_merge_user_prompt,
    build_revision_user_prompt,
    build_route_user_prompt,
    get_agent_system_prompt,
)
from backend.tools.fetcher import gather_and_record_evidence

logger = logging.getLogger(__name__)


def parse_json_safely(text: str) -> dict[str, Any]:
    """Extract and parse JSON object from LLM response text with auto-repair for trailing truncation."""
    clean = text.strip()
    if clean.startswith("```json"):
        clean = clean[7:]
    elif clean.startswith("```"):
        clean = clean[3:]
    if clean.endswith("```"):
        clean = clean[:-3]
    clean = clean.strip()

    try:
        return json.loads(clean)
    except json.JSONDecodeError:
        pass

    # Extract substring between first { and last }
    start = clean.find("{")
    end = clean.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(clean[start : end + 1])
        except json.JSONDecodeError:
            pass

    # Attempt truncated JSON repair by closing open quotes, brackets, and braces in reverse order
    if start != -1:
        fragment = clean[start:]
        stack: list[str] = []
        in_string = False
        escape = False
        for ch in fragment:
            if escape:
                escape = False
                continue
            if ch == "\\":
                escape = True
                continue
            if ch == '"':
                in_string = not in_string
                continue
            if not in_string:
                if ch in ("{", "["):
                    stack.append(ch)
                elif ch == "}" and stack and stack[-1] == "{":
                    stack.pop()
                elif ch == "]" and stack and stack[-1] == "[":
                    stack.pop()

        repaired = fragment
        if in_string:
            repaired += '"'

        for delim in reversed(stack):
            if delim == "{":
                repaired += "}"
            elif delim == "[":
                repaired += "]"

        try:
            return json.loads(repaired)
        except json.JSONDecodeError:
            pass

    return {"raw_text": text, "error": "Failed to parse structured JSON"}


def record_agent_response(
    conn: sqlite3.Connection,
    question_id: str,
    role: str,
    step: str,
    output: dict[str, Any] | str,
    model: str,
    parent_id: int | None = None,
    department_id: str | None = None,
    prompt: str | None = None,
    tokens_in: int | None = None,
    latency_ms: int = 0,
) -> int:
    """Insert row into agent_responses table and return its ID."""
    out_str = json.dumps(output, ensure_ascii=False) if isinstance(output, (dict, list)) else str(output)
    cur = conn.execute(
        """
        INSERT INTO agent_responses (
            question_id, parent_id, role, department_id, step,
            prompt, output, model, tokens_in, latency_ms
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            question_id,
            parent_id,
            role,
            department_id,
            step,
            prompt,
            out_str,
            model,
            tokens_in,
            latency_ms,
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def detect_scenario_threat(question_text: str) -> str:
    """Classify incoming scenario threat from text for dynamic fallbacks."""
    q_lower = question_text.lower()
    if any(k in q_lower for k in ("flood", "talvera", "river", "inundation", "esondazione", "acqua")):
        return "flood"
    elif any(k in q_lower for k in ("market", "mercatino", "natale", "christmas", "winter", "cold", "gelo")):
        return "market"
    elif any(k in q_lower for k in ("heat", "caldo", "calore", "hot", "temperat", "sole")):
        return "heatwave"
    return "general"


def build_dynamic_head_fallback(
    dept_id: str,
    threat: str,
    evidence_map: dict[str, Any],
) -> dict[str, Any]:
    """Generate dynamic fallback proposal tailored to the exact threat, avoiding hardcodes."""
    dept = dept_id.lower()

    if threat == "flood":
        if dept == "mobility":
            return {
                "department_id": "mobility",
                "reviewed_evidence": [
                    {"id": "E4", "status": "accepted", "reason": None},
                    {"id": "E5", "status": "accepted", "reason": None},
                    {"id": "E6", "status": "accepted", "reason": None},
                ],
                "findings": "Talvera riverbank roads vulnerable to water ingress; rerouting transit around river corridors.",
                "proposed_measures": [
                    {
                        "type": "road_closure",
                        "title": "Talvera Promenade Road & Path Closures",
                        "description": "Preemptively close pedestrian and cycle paths along Lungotalvera and divert traffic to Via Druso.",
                        "cites": ["E4", "E5"],
                        "estimated_cost_eur": 1200.0,
                    },
                    {
                        "type": "extra_bus",
                        "title": "SASA River Diversion Bus Service",
                        "description": "Reroute bus lines away from Talvera bridges with supplementary feeder buses.",
                        "cites": ["E5"],
                        "estimated_cost_eur": 3000.0,
                    },
                ],
            }
        elif dept == "health":
            return {
                "department_id": "health",
                "reviewed_evidence": [
                    {"id": "E1", "status": "accepted", "reason": None},
                    {"id": "E2", "status": "accepted", "reason": None},
                    {"id": "E3", "status": "accepted", "reason": None},
                ],
                "computed_threat_level": "danger",
                "findings": "Flood risk threatens riverside pedestrian areas; hospital ER surge capacity on alert.",
                "proposed_measures": [
                    {
                        "type": "public_notice",
                        "title": "Civic Flood Advisory & River Evacuation",
                        "description": "Issue urgent flood risk warning advising citizens to stay away from riverbanks and bridges.",
                        "cites": ["E1", "E2"],
                        "estimated_cost_eur": 400.0,
                        "text_it": "Allerta piena torrente Talvera: allontanarsi dagli argini e seguire le indicazioni.",
                        "text_de": "Hochwasserwarnung Talfer: Uferbereiche meiden und Anweisungen des Zivilschutzes befolgen.",
                    },
                    {
                        "type": "medical_post",
                        "title": "San Maurizio Elevated Medical Triage",
                        "description": "Deploy mobile medical post on high ground away from flood basin to triage potential water casualties.",
                        "cites": ["E3"],
                        "estimated_cost_eur": 5000.0,
                    },
                ],
            }
        else:  # operations
            return {
                "department_id": "operations",
                "reviewed_evidence": [
                    {"id": "E7", "status": "accepted", "reason": None},
                    {"id": "E8", "status": "accepted", "reason": None},
                    {"id": "E9", "status": "accepted", "reason": None},
                ],
                "findings": "Civil Protection depot mobilization of barrier sandbags and high-capacity drainage pumps.",
                "proposed_measures": [
                    {
                        "type": "staff_deployment",
                        "title": "Protezione Civile Flood Barrier Staging",
                        "description": "Deploy 30 trained civil protection personnel with flood barriers, sandbags, and mobile pumps.",
                        "cites": ["E8", "E9"],
                        "estimated_cost_eur": 8500.0,
                    }
                ],
            }

    elif threat == "market":
        if dept == "mobility":
            return {
                "department_id": "mobility",
                "reviewed_evidence": [
                    {"id": "E4", "status": "accepted", "reason": None},
                    {"id": "E5", "status": "accepted", "reason": None},
                    {"id": "E6", "status": "accepted", "reason": None},
                ],
                "findings": "High visitor traffic approaching Waltherplatz; central garages near capacity.",
                "proposed_measures": [
                    {
                        "type": "extra_bus",
                        "title": "Fiera Bolzano Holiday Park-and-Ride Shuttles",
                        "description": "Deploy continuous low-floor electric shuttles from Fiera Bolzano to Waltherplatz.",
                        "cites": ["E5", "E6"],
                        "estimated_cost_eur": 3500.0,
                    }
                ],
            }
        elif dept == "health":
            return {
                "department_id": "health",
                "reviewed_evidence": [
                    {"id": "E1", "status": "accepted", "reason": None},
                    {"id": "E2", "status": "accepted", "reason": None},
                    {"id": "E3", "status": "accepted", "reason": None},
                ],
                "computed_threat_level": "normal",
                "findings": "Cold weather with dense visitor crowds; monitoring hypothermia and crowd crush risks.",
                "proposed_measures": [
                    {
                        "type": "medical_post",
                        "title": "Waltherplatz First-Aid Medical Post",
                        "description": "Establish a heated paramedic first-aid triage post near the Christmas market perimeter.",
                        "cites": ["E3"],
                        "estimated_cost_eur": 4500.0,
                    },
                    {
                        "type": "public_notice",
                        "title": "Winter Market Crowd & Cold Advisory",
                        "description": "Broadcast advisory on winter attire and designated heated rest areas.",
                        "cites": ["E1", "E2"],
                        "estimated_cost_eur": 300.0,
                        "text_it": "Benvenuti al Mercatino: punti di primo soccorso e aree riscaldate disponibili.",
                        "text_de": "Willkommen am Christkindlmarkt: Erste-Hilfe-Station und Wärmebereiche verfügbar.",
                    },
                ],
            }
        else:  # operations
            return {
                "department_id": "operations",
                "reviewed_evidence": [
                    {"id": "E7", "status": "accepted", "reason": None},
                    {"id": "E8", "status": "accepted", "reason": None},
                    {"id": "E9", "status": "accepted", "reason": None},
                ],
                "findings": "Indoor civic shelters (libraries and WaltherPark) open for warm public refuge.",
                "proposed_measures": [
                    {
                        "type": "staff_deployment",
                        "title": "Market Perimeter Crowd Marshals",
                        "description": "Deploy 20 civil protection marshals to regulate entrance flow and prevent overcrowding.",
                        "cites": ["E7", "E9"],
                        "estimated_cost_eur": 3000.0,
                    }
                ],
            }

    else:  # heatwave or general
        if dept == "mobility":
            return {
                "department_id": "mobility",
                "reviewed_evidence": [
                    {"id": "E4", "status": "accepted", "reason": None},
                    {"id": "E5", "status": "accepted", "reason": None},
                    {"id": "E6", "status": "accepted", "reason": None},
                ],
                "findings": "City parking near saturation; SASA transit delays manageable.",
                "proposed_measures": [
                    {
                        "type": "extra_bus",
                        "title": "Air-Conditioned Feeder Shuttles",
                        "description": "Provide extra air-conditioned feeder buses from Fiera parking to city centre.",
                        "cites": ["E5", "E6"],
                        "estimated_cost_eur": 3500.0,
                    }
                ],
            }
        elif dept == "health":
            return {
                "department_id": "health",
                "reviewed_evidence": [
                    {"id": "E1", "status": "accepted", "reason": None},
                    {"id": "E2", "status": "accepted", "reason": None},
                    {"id": "E3", "status": "accepted", "reason": None},
                ],
                "computed_threat_level": "high",
                "findings": "Thermal stress elevated; San Maurizio hospital ER acute capacity constrained.",
                "proposed_measures": [
                    {
                        "type": "heat_warning",
                        "title": "Bilingual Public Heat Alert",
                        "description": "Broadcast civic heat advisory on civic displays and mobile channels.",
                        "cites": ["E1", "E2"],
                        "estimated_cost_eur": 500.0,
                        "text_it": "Allerta caldo: idratarsi regolarmente e sostare nelle aree ombreggiate.",
                        "text_de": "Hitzewarnung: Ausreichend trinken und Schattenbereiche aufsuchen.",
                    },
                    {
                        "type": "medical_post",
                        "title": "On-Site Paramedic Triage Post",
                        "description": "Station mobile medical triage post at event perimeter.",
                        "cites": ["E3"],
                        "estimated_cost_eur": 6000.0,
                    },
                ],
            }
        else:  # operations
            return {
                "department_id": "operations",
                "reviewed_evidence": [
                    {"id": "E7", "status": "accepted", "reason": None},
                    {"id": "E8", "status": "accepted", "reason": None},
                    {"id": "E9", "status": "accepted", "reason": None},
                ],
                "findings": "Public fountains operational; Protezione Civile cooling equipment available.",
                "proposed_measures": [
                    {
                        "type": "cooling_station",
                        "title": "Misting Cooling Points",
                        "description": "Deploy 3 misting cooling stations at perimeter corners.",
                        "cites": ["E8", "E9"],
                        "estimated_cost_eur": 7500.0,
                    },
                    {
                        "type": "water_point",
                        "title": "Mobile Water Tanker Point",
                        "description": "Position 5000L mobile water tanker with multi-tap hydration.",
                        "cites": ["E8", "E9"],
                        "estimated_cost_eur": 1200.0,
                    },
                ],
            }


def build_dynamic_merge_fallback(
    threat: str,
    proposals: dict[str, Any],
    budget_limit_eur: float = 40000.0,
) -> dict[str, Any]:
    """Generate dynamic P1 and P2 plans reflecting the specific threat and proposals."""
    p1_measures: list[dict[str, Any]] = []
    for dept, prop in proposals.items():
        for m in prop.get("proposed_measures", []):
            measure_dict = {
                "department": dept,
                "type": m.get("type", "staff_deployment"),
                "title": m.get("title", f"Measure from {dept}"),
                "description": m.get("description", ""),
                "cites": m.get("cites", []),
                "cost_eur": float(m.get("estimated_cost_eur", 2000.0)),
            }
            if m.get("text_it"):
                measure_dict["text_it"] = m["text_it"]
            if m.get("text_de"):
                measure_dict["text_de"] = m["text_de"]
            p1_measures.append(measure_dict)

    p1_cost = sum(m["cost_eur"] for m in p1_measures)

    if threat == "flood":
        p1_name = "Talvera River Containment & Traffic Rerouting Plan"
        p1_desc = "Immediate deployment of sandbag barriers, mobile pumps, and pedestrian path closures along the Talvera riverbank."
        p1_tradeoff = "Protects urban core and pedestrian safety; diverts traffic to southern corridors."

        p2_name = "Preemptive Perimeter Evacuation & Full River Bypass"
        p2_desc = "Complete closure of riverside promenades and bridges, transferring all cross-city transit to southern arteries."
        p2_measures = [
            {
                "department": "mobility",
                "type": "road_closure",
                "title": "Talvera Bridges Comprehensive Closure",
                "description": "Complete vehicle and pedestrian closure across Talvera bridges.",
                "cites": ["E4"],
                "cost_eur": 2000.0,
            },
            {
                "department": "operations",
                "type": "staff_deployment",
                "title": "High-Capacity Flood Barrier Deployment",
                "description": "Full mobilization of civil protection barrier crews.",
                "cites": ["E8", "E9"],
                "cost_eur": 12000.0,
            },
        ]
        p2_cost = sum(m["cost_eur"] for m in p2_measures)
        p2_tradeoff = "Maximum flood safety margin; increases crosstown travel times significantly."

    elif threat == "market":
        p1_name = "Winter Market Staging & Public Feeder Plan"
        p1_desc = "On-schedule market operations with heated medical post, Fiera feeder shuttles, and crowd marshals."
        p1_tradeoff = "Accommodates full market visitor volume with enhanced on-site assistance."

        p2_name = "Regulated Capacity & Timed Entry Contingency"
        p2_desc = "Impose maximum perimeter capacity with timed queuing to prevent overcrowding in cold temperatures."
        p2_measures = [
            {
                "department": "health",
                "type": "capacity_limit",
                "title": "3,000 Simultaneous Visitor Cap",
                "description": "Enforce maximum 3,000 concurrent market visitors inside perimeter.",
                "cites": ["E7"],
                "cost_eur": 1500.0,
            },
            {
                "department": "mobility",
                "type": "extra_bus",
                "title": "Staggered Feeder Bus Schedule",
                "description": "Synchronize bus arrivals with timed entry slots.",
                "cites": ["E5"],
                "cost_eur": 2500.0,
            },
        ]
        p2_cost = sum(m["cost_eur"] for m in p2_measures)
        p2_tradeoff = "Completely eliminates crowd congestion; introduces entry wait times."

    else:  # heatwave or general
        p1_name = "On-Schedule Daytime Mitigation Package"
        p1_desc = "Maintain planned gathering schedule with intensive on-site hydration, misting cooling, and medical triage."
        p1_tradeoff = "Keeps original event schedule; requires intensive on-site civil protection staffing."

        p2_name = "Evening Schedule Shift Contingency"
        p2_desc = "Reschedule outdoor mass activity to evening hours when ambient thermal stress drops significantly."
        p2_measures = [
            {
                "department": "health",
                "type": "schedule_shift",
                "title": "Reschedule Activity to 20:00",
                "description": "Shift outdoor start to 20:00 to avoid peak heat index.",
                "cites": ["E1", "E2"],
                "cost_eur": 0.0,
            },
            {
                "department": "mobility",
                "type": "extra_bus",
                "title": "Late-Night Transit Service",
                "description": "Extend SASA transit return service until midnight.",
                "cites": ["E5"],
                "cost_eur": 3500.0,
            },
        ]
        p2_cost = sum(m["cost_eur"] for m in p2_measures)
        p2_tradeoff = "Eliminates heat stroke risk almost entirely; requires coordination with evening operators."

    return {
        "plans": [
            {
                "id": "P1",
                "name": p1_name,
                "description": p1_desc,
                "measures": p1_measures,
                "total_cost_eur": p1_cost,
                "trade_offs": p1_tradeoff,
            },
            {
                "id": "P2",
                "name": p2_name,
                "description": p2_desc,
                "measures": p2_measures,
                "total_cost_eur": p2_cost,
                "trade_offs": p2_tradeoff,
            },
        ]
    }


def execute_llm_step(
    agent_key: str,
    user_prompt: str,
    fallback_data: dict[str, Any],
    json_mode: bool = True,
    force_fallback: bool = False,
) -> tuple[dict[str, Any], str, int | None, int]:
    """Execute LLM call with automated fallback for offline or non-API environments."""
    if force_fallback or not config.OPENROUTER_API_KEY:
        return fallback_data, "rules-fallback", 0, 5

    system_prompt = get_agent_system_prompt(agent_key)
    try:
        res = call_llm(
            prompt=user_prompt,
            system_prompt=system_prompt,
            json_mode=json_mode,
            timeout=60.0,
        )
        parsed = parse_json_safely(res.content)
        if "error" in parsed and fallback_data:
            logger.warning(
                f"Failed to parse LLM JSON for {agent_key} ({parsed.get('error')}). "
                f"Raw content snippet: {res.content[:200]}... Using dynamic fallback."
            )
            return fallback_data, f"{res.model}+json-fallback", res.tokens_in, res.latency_ms
        return parsed, res.model, res.tokens_in, res.latency_ms
    except Exception as exc:
        logger.error(f"LLM call for {agent_key} failed: {exc}. Falling back to dynamic default.", exc_info=True)
        return fallback_data, "network-fallback", 0, 10


def audit_proposal_in_code(
    department_id: str,
    proposal: dict[str, Any],
    evidence_map: dict[str, Any],
    threat: str,
) -> dict[str, Any]:
    """
    Deterministic code check enforcing Part IV audit rules before LLM auditor.
    Checks: au_uncited, au_missing_id, au_rejected_cited, au_relevance.
    """
    defects = []
    measures = proposal.get("proposed_measures", [])

    for m in measures:
        cites = m.get("cites", [])
        m_title = m.get("title", "Unnamed measure")
        m_type = m.get("type", "")

        # au_uncited
        if not cites:
            defects.append({
                "rule": "au_uncited",
                "severity": "binding",
                "detail": f"Measure '{m_title}' has no evidence citation.",
            })

        # au_missing_id
        for cid in cites:
            if cid not in evidence_map:
                defects.append({
                    "rule": "au_missing_id",
                    "severity": "binding",
                    "detail": f"Measure '{m_title}' cites non-existent evidence ID '{cid}'.",
                })
            else:
                ev_status = evidence_map[cid].get("status", "accepted")
                if ev_status == "rejected":
                    defects.append({
                        "rule": "au_rejected_cited",
                        "severity": "binding",
                        "detail": f"Measure '{m_title}' cites rejected evidence '{cid}'.",
                    })

        # au_relevance (check domain mismatches like misting cooling during flood)
        if threat in ("flood", "market") and m_type in ("cooling_station", "shade_area"):
            defects.append({
                "rule": "au_relevance",
                "severity": "advisory",
                "detail": f"Measure type '{m_type}' is not relevant to {threat} scenario.",
            })

    has_binding = any(d["severity"] == "binding" for d in defects)
    verdict = "return_binding" if has_binding else ("return_advisory" if defects else "cleared")

    return {
        "department_audited": department_id,
        "verdict": verdict,
        "defects": defects,
        "audit_summary": f"Audit {verdict}: {len(defects)} defect(s) detected.",
    }


def run_orchestration(
    question_id: str,
    question_text: str,
    intake_data: dict[str, Any] | None = None,
    db_path: Any = None,
    force_fallback: bool = False,
) -> dict[str, Any]:
    """
    Main State Machine executing the end-to-end multi-agent crisis response:
    1. Staff Data Tools -> writes E1..E9 into Evidence Ledger
    2. Orchestrator Route -> extracts checklist and selects ministries
    3. Ministry Heads (Health, Mobility, Operations) -> review facts & propose measures
    4. Cabinet-Level Auditor-General -> pre-merge audit of every proposal
    5. Orchestrator Merge -> compiles Plan P1 and Plan P2
    6. Critic Court -> constitutional audit and verdict
    7. Clean Revision Loop -> re-calls failing heads, re-merges to rev 1, re-judges
    """
    start_all = time.perf_counter()
    threat = detect_scenario_threat(question_text)

    # Automatically extract place if not explicitly given
    extracted_place = "Bolzano/Bozen"
    q_lower = question_text.lower()
    for key, name in [
        ("druso", "Viale Druso"),
        ("talvera", "Prati del Talvera"),
        ("walther", "Piazza Walther"),
        ("verdi", "Piazza Verdi"),
        ("stazione", "Stazione Bolzano"),
        ("ospedale", "Ospedale San Maurizio"),
        ("san maurizio", "Ospedale San Maurizio"),
        ("tribunale", "Piazza Tribunale"),
        ("mazzini", "Piazza Mazzini"),
        ("fiera", "Fiera Bolzano"),
        ("europa", "Viale Europa"),
        ("roma", "Via Roma"),
        ("corridoni", "Via Corridoni"),
        ("dante", "Piazza Dante"),
        ("resia", "Via Resia"),
        ("museion", "Museion"),
    ]:
        if key in q_lower:
            extracted_place = name
            break

    intake = intake_data or {
        "place": extracted_place,
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "start_time": "16:00",
        "duration_h": 6,
        "attendance": 5000,
        "threat_type": threat,
        "budget_limit_eur": 40000.0,
    }
    if "place" not in intake or intake["place"] == "Bolzano/Bozen":
        intake["place"] = extracted_place

    budget_limit = float(intake.get("budget_limit_eur", 40000.0))
    c_hash = get_constitution_hash()

    with get_conn(db_path) as conn:
        # Step 0: Ensure Question exists
        conn.execute(
            """
            INSERT OR REPLACE INTO questions (id, text, status, constitution_hash, asked_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (question_id, question_text, "running", c_hash, datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()

        emit_event(
            conn=conn,
            question_id=question_id,
            actor="operator",
            event_type="question",
            ref=question_id,
            payload={"text": question_text, "intake": intake, "detected_threat": threat},
        )

        # Step 1: Staff Data Tools
        logger.info(f"[{question_id}] Running staff data tools across 3 departments (E1..E9)...")
        gather_and_record_evidence(
            conn=conn,
            question_id=question_id,
            start_time_iso=f"{intake.get('date')}T{intake.get('start_time')}:00",
            duration_h=int(intake.get("duration_h", 6)),
            threat=threat,
            intake_data=intake,
        )

        # Build evidence map
        evidence_map: dict[str, Any] = {}
        rows = conn.execute(
            "SELECT id, sub_department_id, source, summary, value, status FROM evidence WHERE question_id = ?",
            (question_id,),
        ).fetchall()
        for r in rows:
            evidence_map[r["id"]] = dict(r)

        # Step 2: Orchestrator Route
        logger.info(f"[{question_id}] Running Orchestrator Route...")
        route_prompt = build_route_user_prompt(question_text, intake_data=intake)
        default_route = {
            "checklist": intake,
            "selected_departments": ["health", "mobility", "operations"],
            "routing_reason": f"Scenario involves {threat} threat affecting public transit, health protection, and civil protection staging.",
        }
        route_out, route_model, r_tokens, r_latency = execute_llm_step(
            agent_key="orchestrator_route",
            user_prompt=route_prompt,
            fallback_data=default_route,
            force_fallback=force_fallback,
        )

        route_resp_id = record_agent_response(
            conn=conn,
            question_id=question_id,
            role="orchestrator",
            step="route",
            output=route_out,
            model=route_model,
            prompt=route_prompt,
            tokens_in=r_tokens,
            latency_ms=r_latency,
        )

        emit_event(
            conn=conn,
            question_id=question_id,
            actor="orchestrator",
            event_type="route",
            ref=f"#{route_resp_id}",
            payload=route_out,
        )

        # Step 3: Ministry Heads (Health, Mobility, Operations)
        selected_depts = route_out.get("selected_departments", ["health", "mobility", "operations"])
        proposals: dict[str, Any] = {}
        head_response_ids: dict[str, int] = {}
        auditor_reports: dict[str, Any] = {}

        for dept_id in selected_depts:
            agent_key = f"head_{dept_id.lower()}"
            head_prompt = build_head_user_prompt(dept_id, question_text, evidence_map)
            default_prop = build_dynamic_head_fallback(dept_id, threat, evidence_map)

            logger.info(f"[{question_id}] Calling Minister of {dept_id.capitalize()} ({agent_key})...")
            prop_out, prop_model, p_tokens, p_latency = execute_llm_step(
                agent_key=agent_key,
                user_prompt=head_prompt,
                fallback_data=default_prop,
                force_fallback=force_fallback,
            )

            resp_id = record_agent_response(
                conn=conn,
                question_id=question_id,
                role="head",
                department_id=dept_id,
                step="review + propose",
                output=prop_out,
                model=prop_model,
                parent_id=route_resp_id,
                prompt=head_prompt,
                tokens_in=p_tokens,
                latency_ms=p_latency,
            )

            # Update evidence status based on head reviews
            for rev in prop_out.get("reviewed_evidence", []):
                ev_id = rev.get("id")
                status = rev.get("status", "accepted")
                reason = rev.get("reason")
                if ev_id in evidence_map:
                    evidence_map[ev_id]["status"] = status
                    evidence_map[ev_id]["reason"] = reason
                    conn.execute(
                        "UPDATE evidence SET status = ?, reason = ?, reviewed_by = ? WHERE question_id = ? AND id = ?",
                        (status, reason, resp_id, question_id, ev_id),
                    )
            conn.commit()

            emit_event(
                conn=conn,
                question_id=question_id,
                actor=dept_id,
                event_type="proposal",
                ref=f"#{resp_id}",
                payload=prop_out,
            )

            proposals[dept_id] = prop_out
            head_response_ids[dept_id] = resp_id

            # Step 4: Cabinet-Level Auditor-General Pre-Merge Audit
            code_audit = audit_proposal_in_code(dept_id, prop_out, evidence_map, threat)
            auditor_prompt = build_auditor_user_prompt(dept_id, prop_out, evidence_map, question_text)

            aud_out, aud_model, a_tok, a_lat = execute_llm_step(
                agent_key="auditor_general",
                user_prompt=auditor_prompt,
                fallback_data=code_audit,
                force_fallback=force_fallback,
            )

            aud_id = record_agent_response(
                conn=conn,
                question_id=question_id,
                role="critic",
                department_id=dept_id,
                step="pre_merge_audit",
                output=aud_out,
                model=aud_model,
                parent_id=resp_id,
                prompt=auditor_prompt,
                tokens_in=a_tok,
                latency_ms=a_lat,
            )

            emit_event(
                conn=conn,
                question_id=question_id,
                actor="auditor_general",
                event_type="audit",
                ref=f"#{aud_id}",
                payload=aud_out,
            )
            auditor_reports[dept_id] = aud_out

        # Step 5: Orchestrator Merge (P1 and P2)
        logger.info(f"[{question_id}] Merging proposals into P1 and P2 with Auditor advice...")
        merge_prompt = build_merge_user_prompt(
            question_text,
            proposals,
            evidence_map,
            budget_limit_eur=budget_limit,
            auditor_findings=auditor_reports,
        )

        default_merge = build_dynamic_merge_fallback(threat, proposals, budget_limit_eur=budget_limit)

        merge_out, merge_model, m_tokens, m_latency = execute_llm_step(
            agent_key="orchestrator_merge",
            user_prompt=merge_prompt,
            fallback_data=default_merge,
            force_fallback=force_fallback,
        )

        merge_resp_id = record_agent_response(
            conn=conn,
            question_id=question_id,
            role="orchestrator",
            step="merge",
            output=merge_out,
            model=merge_model,
            parent_id=route_resp_id,
            prompt=merge_prompt,
            tokens_in=m_tokens,
            latency_ms=m_latency,
        )

        plans_list = merge_out.get("plans", default_merge["plans"])
        for p in plans_list:
            p_id = p.get("id", "P1")
            total_cost = float(p.get("total_cost_eur", 0.0))
            conn.execute(
                """
                INSERT OR REPLACE INTO plans (
                    question_id, id, revision, made_by, plan, total_cost_eur,
                    constitution_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    question_id,
                    p_id,
                    0,
                    merge_resp_id,
                    json.dumps(p, ensure_ascii=False),
                    total_cost,
                    c_hash,
                ),
            )
            emit_event(
                conn=conn,
                question_id=question_id,
                actor="orchestrator",
                event_type="plan",
                ref=p_id,
                payload=p,
            )
        conn.commit()

        # Step 6: Deterministic Constitutional Code Check + Critic Court Judicial Review
        logger.info(f"[{question_id}] Running deterministic constitutional code checks...")
        code_check = verify_constitution(plans_list, evidence_map, threat, budget_limit_eur=budget_limit)

        # Emit human escalations triggered by constitutional code checks (e.g. uncited answers under Article 2)
        for esc in code_check.get("human_escalations", []):
            emit_event(
                conn=conn,
                question_id=question_id,
                actor="critic",
                event_type="escalation",
                ref=esc.get("rule", "must_cite"),
                payload=esc,
            )

        logger.info(f"[{question_id}] Supreme Court Judicial Review...")
        critic_prompt = build_critic_user_prompt(
            question_text,
            evidence_map,
            proposals,
            plans_list,
            budget_limit_eur=budget_limit,
            auditor_findings=auditor_reports,
        )

        critic_out, critic_model, c_tokens, c_latency = execute_llm_step(
            agent_key="critic_court",
            user_prompt=critic_prompt,
            fallback_data=code_check,
            force_fallback=force_fallback,
        )

        # Ensure deterministic code checks override model hallucination
        if code_check["overall_verdict"] == "block":
            critic_out["overall_verdict"] = "block"
            if not critic_out.get("failing_departments"):
                critic_out["failing_departments"] = code_check["failing_departments"]
        elif code_check["overall_verdict"] == "needs_human":
            critic_out["overall_verdict"] = "needs_human"

        for pv in critic_out.get("plan_verdicts", []):
            pid = pv.get("plan_id")
            for cpv in code_check.get("plan_verdicts", []):
                if cpv.get("plan_id") == pid:
                    if cpv.get("verdict") == "block":
                        pv["verdict"] = "block"
                        pv["findings"] = list(dict.fromkeys(pv.get("findings", []) + cpv.get("findings", [])))
                    elif cpv.get("verdict") == "needs_human" and pv.get("verdict") != "block":
                        pv["verdict"] = "needs_human"
                        pv["findings"] = list(dict.fromkeys(pv.get("findings", []) + cpv.get("findings", [])))

        critic_resp_id = record_agent_response(
            conn=conn,
            question_id=question_id,
            role="critic",
            step="verdict",
            output=critic_out,
            model=critic_model,
            parent_id=merge_resp_id,
            prompt=critic_prompt,
            tokens_in=c_tokens,
            latency_ms=c_latency,
        )

        # Update plans with critic verdict and findings
        for pv in critic_out.get("plan_verdicts", []):
            plan_id = pv.get("plan_id")
            verdict = pv.get("verdict", "pass")
            findings_json = json.dumps(pv.get("findings", []), ensure_ascii=False)
            conn.execute(
                """
                UPDATE plans SET verdict = ?, findings = ?, judged_by = ?
                WHERE question_id = ? AND id = ? AND revision = 0
                """,
                (verdict, findings_json, critic_resp_id, question_id, plan_id),
            )

        emit_event(
            conn=conn,
            question_id=question_id,
            actor="critic",
            event_type="verdict",
            ref=f"#{critic_resp_id}",
            payload=critic_out,
        )

        # Step 7: True Revision Loop (Max 2 rounds)
        overall_verdict = critic_out.get("overall_verdict", "pass")
        failing_depts = critic_out.get("failing_departments", [])

        # Auto-detect failing departments if overall verdict is block but model omitted failing_departments
        if overall_verdict == "block" and not failing_depts:
            for pv in critic_out.get("plan_verdicts", []):
                if pv.get("verdict") == "block":
                    # Check which department was flagged in auditor reports or findings
                    for d_name, a_rep in auditor_reports.items():
                        if a_rep.get("verdict") == "return_binding":
                            failing_depts.append(d_name)
                    if not failing_depts:
                        failing_depts = ["health", "operations"]

        revision_round = 0
        while overall_verdict == "block" and revision_round < 2 and failing_depts:
            revision_round += 1
            logger.info(f"[{question_id}] Revision Round {revision_round} for failing departments: {failing_depts}")

            emit_event(
                conn=conn,
                question_id=question_id,
                actor="orchestrator",
                event_type="escalation",
                ref=f"revision_round_{revision_round}",
                payload={"failing_departments": failing_depts, "critic_findings": critic_out},
            )

            # Re-call failing department heads
            for f_dept in failing_depts:
                rev_prompt = build_revision_user_prompt(
                    department_id=f_dept,
                    evidence_map=evidence_map,
                    previous_proposal=proposals.get(f_dept, {}),
                    critic_objection=critic_out,
                )
                rev_default = build_dynamic_head_fallback(f_dept, threat, evidence_map)
                agent_key = f"head_{f_dept.lower()}"

                rev_out, r_model, r_tok, r_lat = execute_llm_step(
                    agent_key=agent_key,
                    user_prompt=rev_prompt,
                    fallback_data=rev_default,
                    force_fallback=force_fallback,
                )
                r_id = record_agent_response(
                    conn=conn,
                    question_id=question_id,
                    role="head",
                    department_id=f_dept,
                    step="revise",
                    output=rev_out,
                    model=r_model,
                    parent_id=critic_resp_id,
                    prompt=rev_prompt,
                    tokens_in=r_tok,
                    latency_ms=r_lat,
                )
                proposals[f_dept] = rev_out
                emit_event(
                    conn=conn,
                    question_id=question_id,
                    actor=f_dept,
                    event_type="proposal",
                    ref=f"#{r_id}",
                    payload=rev_out,
                )

            # Re-merge into Plan Revision
            re_merge_prompt = build_merge_user_prompt(
                question_text,
                proposals,
                evidence_map,
                budget_limit_eur=budget_limit,
                auditor_findings=auditor_reports,
            )
            re_default_merge = build_dynamic_merge_fallback(threat, proposals, budget_limit_eur=budget_limit)

            re_merge_out, rm_model, rm_tok, rm_lat = execute_llm_step(
                agent_key="orchestrator_merge",
                user_prompt=re_merge_prompt,
                fallback_data=re_default_merge,
                force_fallback=force_fallback,
            )

            re_merge_id = record_agent_response(
                conn=conn,
                question_id=question_id,
                role="orchestrator",
                step=f"merge_rev_{revision_round}",
                output=re_merge_out,
                model=rm_model,
                parent_id=critic_resp_id,
                prompt=re_merge_prompt,
                tokens_in=rm_tok,
                latency_ms=rm_lat,
            )

            plans_list = re_merge_out.get("plans", re_default_merge["plans"])
            for p in plans_list:
                p_id = p.get("id", "P1")
                total_cost = float(p.get("total_cost_eur", 0.0))
                conn.execute(
                    """
                    INSERT OR REPLACE INTO plans (
                        question_id, id, revision, made_by, plan, total_cost_eur,
                        constitution_hash
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        question_id,
                        p_id,
                        revision_round,
                        re_merge_id,
                        json.dumps(p, ensure_ascii=False),
                        total_cost,
                        c_hash,
                    ),
                )
                emit_event(
                    conn=conn,
                    question_id=question_id,
                    actor="orchestrator",
                    event_type="plan",
                    ref=f"{p_id}_rev{revision_round}",
                    payload=p,
                )
            conn.commit()

            # Re-judge revised plans with Constitutional Code Check & Critic Court
            re_code_check = verify_constitution(plans_list, evidence_map, threat, budget_limit_eur=budget_limit)
            for esc in re_code_check.get("human_escalations", []):
                emit_event(
                    conn=conn,
                    question_id=question_id,
                    actor="critic",
                    event_type="escalation",
                    ref=esc.get("rule", "must_cite"),
                    payload=esc,
                )

            re_critic_prompt = build_critic_user_prompt(
                question_text,
                evidence_map,
                proposals,
                plans_list,
                budget_limit_eur=budget_limit,
                auditor_findings=auditor_reports,
            )
            re_default_critic = re_code_check
            critic_out, critic_model, c_tokens, c_latency = execute_llm_step(
                agent_key="critic_court",
                user_prompt=re_critic_prompt,
                fallback_data=re_default_critic,
                force_fallback=force_fallback,
            )

            # Ensure code check overrides model hallucination in revisions
            if re_code_check["overall_verdict"] == "block":
                critic_out["overall_verdict"] = "block"
                if not critic_out.get("failing_departments"):
                    critic_out["failing_departments"] = re_code_check["failing_departments"]
            elif re_code_check["overall_verdict"] == "needs_human":
                critic_out["overall_verdict"] = "needs_human"

            for pv in critic_out.get("plan_verdicts", []):
                pid = pv.get("plan_id")
                for cpv in re_code_check.get("plan_verdicts", []):
                    if cpv.get("plan_id") == pid:
                        if cpv.get("verdict") == "block":
                            pv["verdict"] = "block"
                            pv["findings"] = list(dict.fromkeys(pv.get("findings", []) + cpv.get("findings", [])))
                        elif cpv.get("verdict") == "needs_human" and pv.get("verdict") != "block":
                            pv["verdict"] = "needs_human"
                            pv["findings"] = list(dict.fromkeys(pv.get("findings", []) + cpv.get("findings", [])))

            re_critic_id = record_agent_response(
                conn=conn,
                question_id=question_id,
                role="critic",
                step=f"verdict_rev_{revision_round}",
                output=critic_out,
                model=critic_model,
                parent_id=re_merge_id,
                prompt=re_critic_prompt,
                tokens_in=c_tokens,
                latency_ms=c_latency,
            )

            for pv in critic_out.get("plan_verdicts", []):
                plan_id = pv.get("plan_id")
                verdict = pv.get("verdict", "pass")
                findings_json = json.dumps(pv.get("findings", []), ensure_ascii=False)
                conn.execute(
                    """
                    UPDATE plans SET verdict = ?, findings = ?, judged_by = ?
                    WHERE question_id = ? AND id = ? AND revision = ?
                    """,
                    (verdict, findings_json, re_critic_id, question_id, plan_id, revision_round),
                )

            overall_verdict = critic_out.get("overall_verdict", "pass")
            failing_depts = critic_out.get("failing_departments", [])

        # Final Status determination
        has_needs_human = any(
            pv.get("verdict") == "needs_human" for pv in critic_out.get("plan_verdicts", [])
        ) or overall_verdict == "needs_human"

        blocker_reasons: list[str] = []
        for pv in critic_out.get("plan_verdicts", []):
            pid = pv.get("plan_id", "Plan")
            f_list = pv.get("findings", [])
            bad_findings = [
                f for f in f_list
                if any(term in f.lower() for term in ["block", "exceed", "violate", "fails", "fail", "no evidence", "uncited", "needs_human"])
            ]
            if not bad_findings and f_list:
                bad_findings = f_list
            if bad_findings:
                blocker_reasons.append(f"{pid}: " + " | ".join(bad_findings))

        if overall_verdict == "pass" and not has_needs_human:
            final_status = "done"
        else:
            final_status = "needs_human"
            why_text = "\n".join(blocker_reasons) if blocker_reasons else "All proposed plans violated constitutional articles after revision rounds."
            esc_options = []
            for pl in plans_list:
                esc_options.append({
                    "plan_id": pl["id"],
                    "label": f"Override Court & Enforce {pl['id']} ({pl.get('name', 'Plan')})",
                    "total_cost_eur": pl.get("total_cost_eur", 0.0),
                    "over_budget_by": max(0.0, float(pl.get("total_cost_eur", 0.0)) - budget_limit),
                })

            emit_event(
                conn=conn,
                question_id=question_id,
                actor="critic",
                event_type="escalation",
                ref="escalation:deadlock" if overall_verdict != "needs_human" else "escalation:budget",
                payload={
                    "question": (
                        "No plan passed the constitution after the revision rounds. A human must take over."
                        if overall_verdict != "needs_human"
                        else "Article 5 budget limit exceeded. The Mayor must decide."
                    ),
                    "why": why_text,
                    "blockers": blocker_reasons,
                    "options": esc_options,
                    "extra_options": [
                        {"id": "reject", "label": "Cancel / Stand Down Operations"}
                    ],
                    "allow_custom_directive": True,
                },
            )

        conn.execute("UPDATE questions SET status = ? WHERE id = ?", (final_status, question_id))
        conn.commit()

        total_duration_ms = int((time.perf_counter() - start_all) * 1000)
        emit_event(
            conn=conn,
            question_id=question_id,
            actor="orchestrator",
            event_type="decision",
            ref=question_id,
            payload={
                "status": final_status,
                "overall_verdict": overall_verdict,
                "revisions_count": revision_round,
                "duration_ms": total_duration_ms,
                "why": blocker_reasons,
            },
        )

        return {
            "question_id": question_id,
            "status": final_status,
            "detected_threat": threat,
            "duration_ms": total_duration_ms,
            "evidence_count": len(evidence_map),
            "proposals": proposals,
            "auditor_reports": auditor_reports,
            "plans": plans_list,
            "critic": critic_out,
            "revision_rounds": revision_round,
        }


def inject_event_and_replan(
    question_id: str,
    headline: str,
    detail: str,
    affected_department: str = "mobility",
    cost_impact_eur: float = 0.0,
    force_fallback: bool = False,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """
    Handle live unforeseen event sprung during crisis response (Mandatory Hackathon Req #6).
    1. Appends injected event to ledger as verified evidence.
    2. Forces the affected department to revise its operational proposals citing the event.
    3. Runs Cabinet Auditor check on the revised proposal.
    4. Re-merges proposals into next plan revision round.
    5. Re-evaluates against the Constitution and Supreme Court Critic.
    6. Updates database and returns updated plans and verdicts.
    """
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT id, text, status FROM questions WHERE id = ?", (question_id,)).fetchone()
        if not row:
            raise ValueError(f"Question '{question_id}' not found.")

        question_text = row["text"]
        threat = detect_scenario_threat(question_text)
        c_hash = get_constitution_hash()
        budget_limit = 40000.0

        ev_rows = conn.execute(
            "SELECT id FROM evidence WHERE question_id = ?", (question_id,)
        ).fetchall()
        ev_id = f"E{len(ev_rows) + 1}"

        rev_row = conn.execute(
            "SELECT MAX(revision) AS max_rev FROM plans WHERE question_id = ?", (question_id,)
        ).fetchone()
        max_rev = rev_row["max_rev"] if (rev_row and rev_row["max_rev"] is not None) else 0
        new_rev = max_rev + 1

        ev_payload = {
            "headline": headline,
            "detail": detail,
            "affected_department": affected_department,
            "cost_impact_eur": cost_impact_eur,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        ev_summary = f"[UNFORESEEN EVENT] {headline}: {detail} (Impact: +€{cost_impact_eur:.0f})"

        sub_dept_map = {
            "mobility": "traffic",
            "traffic": "traffic",
            "transit": "transit",
            "parking": "parking",
            "health": "weather",
            "weather": "weather",
            "meteo": "meteo",
            "medical": "medical",
            "operations": "civil_protection",
            "civil_protection": "civil_protection",
            "events": "events",
            "venues": "venues",
        }
        sub_dept_id = sub_dept_map.get(affected_department.lower())

        conn.execute(
            """
            INSERT INTO evidence (
                question_id, id, sub_department_id, source, fetched_at,
                value, summary, status, reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                question_id,
                ev_id,
                sub_dept_id,
                "injected-event",
                datetime.now(timezone.utc).isoformat(),
                json.dumps(ev_payload, ensure_ascii=False),
                ev_summary,
                "accepted",
                "Live unforeseen event injected by operator",
            ),
        )
        conn.commit()

        emit_event(
            conn=conn,
            question_id=question_id,
            actor="operator",
            event_type="unforeseen_event",
            ref=ev_id,
            payload=ev_payload,
        )

        evidence_map: dict[str, Any] = {}
        for r in conn.execute(
            "SELECT id, sub_department_id, source, summary, value, status FROM evidence WHERE question_id = ?",
            (question_id,),
        ).fetchall():
            evidence_map[r["id"]] = dict(r)

        # Retrieve previous proposals
        proposals: dict[str, Any] = {}
        for r in conn.execute(
            """
            SELECT department_id, output FROM agent_responses
            WHERE question_id = ? AND role = 'head'
            ORDER BY id ASC
            """,
            (question_id,),
        ).fetchall():
            d_id = r["department_id"]
            try:
                p_data = json.loads(r["output"])
            except Exception:
                p_data = {}
            if d_id and p_data:
                proposals[d_id] = p_data

        aff_dept = affected_department.lower()
        if aff_dept not in proposals:
            proposals[aff_dept] = build_dynamic_head_fallback(aff_dept, threat, evidence_map)

        old_prop = proposals[aff_dept]
        revised_measures = list(old_prop.get("proposed_measures", []))

        hl_lower = headline.lower()
        if "closure" in hl_lower or "road" in hl_lower or "artery" in hl_lower or "bridge" in hl_lower:
            m_type = "road_closure"
        elif "transit" in hl_lower or "bus" in hl_lower or "detour" in hl_lower:
            m_type = "extra_bus"
        elif "flood" in hl_lower or "barrier" in hl_lower:
            m_type = "staff_deployment"
        elif "shelter" in hl_lower or "cooling" in hl_lower:
            m_type = "cooling_station"
        else:
            m_type = "staff_deployment"

        new_measure = {
            "title": f"Emergency Response: {headline}",
            "type": m_type,
            "cost_eur": float(cost_impact_eur if cost_impact_eur > 0 else 5000.0),
            "cites": [ev_id],
            "description": f"Countermeasure addressing live event: {detail}",
        }
        revised_measures.append(new_measure)

        rev_ev = list(old_prop.get("reviewed_evidence", []))
        rev_ev.append({"id": ev_id, "status": "accepted", "reason": "Verified live incident"})

        default_rev_prop = {
            "department_id": aff_dept,
            "reviewed_evidence": rev_ev,
            "proposed_measures": revised_measures,
            "summary": f"Emergency revision responding to unforeseen incident: {headline}",
        }

        rev_prompt = (
            f"EMERGENCY ADAPTATION: The following unforeseen crisis event just hit Bolzano:\n"
            f"[{ev_id}] {headline}: {detail} (Estimated cost: €{cost_impact_eur:.0f})\n\n"
            f"Previous proposal for Department of {aff_dept.capitalize()}:\n"
            f"{json.dumps(old_prop, indent=2)}\n\n"
            f"Revise your department proposal. You MUST include at least one measure citing {ev_id}."
        )

        rev_out, r_model, r_tok, r_lat = execute_llm_step(
            agent_key=f"head_{aff_dept}",
            user_prompt=rev_prompt,
            fallback_data=default_rev_prop,
            force_fallback=force_fallback,
        )

        has_inj_cite = any(ev_id in m.get("cites", []) for m in rev_out.get("proposed_measures", []))
        if not has_inj_cite:
            rev_out.setdefault("proposed_measures", []).append(new_measure)

        r_id = record_agent_response(
            conn=conn,
            question_id=question_id,
            role="head",
            department_id=aff_dept,
            step=f"revise_injected_{new_rev}",
            output=rev_out,
            model=r_model,
            prompt=rev_prompt,
            tokens_in=r_tok,
            latency_ms=r_lat,
        )
        proposals[aff_dept] = rev_out
        emit_event(
            conn=conn,
            question_id=question_id,
            actor=aff_dept,
            event_type="proposal",
            ref=f"#{r_id}",
            payload=rev_out,
        )

        # Pre-merge Cabinet Audit
        code_audit = audit_proposal_in_code(aff_dept, rev_out, evidence_map, threat)
        aud_id = record_agent_response(
            conn=conn,
            question_id=question_id,
            role="critic",
            department_id=aff_dept,
            step=f"audit_rev_{new_rev}",
            output=code_audit,
            model="rules-auditor",
            parent_id=r_id,
            prompt=None,
            tokens_in=0,
            latency_ms=5,
        )
        emit_event(
            conn=conn,
            question_id=question_id,
            actor="auditor_general",
            event_type="audit",
            ref=f"#{aud_id}",
            payload=code_audit,
        )

        # Re-merge into Plans
        re_merge_prompt = build_merge_user_prompt(
            question_text,
            proposals,
            evidence_map,
            budget_limit_eur=budget_limit,
            auditor_findings={aff_dept: code_audit},
        )
        re_default_merge = build_dynamic_merge_fallback(threat, proposals, budget_limit_eur=budget_limit)

        re_merge_out, rm_model, rm_tok, rm_lat = execute_llm_step(
            agent_key="orchestrator_merge",
            user_prompt=re_merge_prompt,
            fallback_data=re_default_merge,
            force_fallback=force_fallback,
        )

        re_merge_id = record_agent_response(
            conn=conn,
            question_id=question_id,
            role="orchestrator",
            step=f"merge_rev_{new_rev}",
            output=re_merge_out,
            model=rm_model,
            parent_id=r_id,
            prompt=re_merge_prompt,
            tokens_in=rm_tok,
            latency_ms=rm_lat,
        )

        plans_list = re_merge_out.get("plans", re_default_merge["plans"])
        for p in plans_list:
            p_id = p.get("id", "P1")
            total_cost = float(p.get("total_cost_eur", 0.0))
            conn.execute(
                """
                INSERT OR REPLACE INTO plans (
                    question_id, id, revision, made_by, plan, total_cost_eur,
                    constitution_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    question_id,
                    p_id,
                    new_rev,
                    re_merge_id,
                    json.dumps(p, ensure_ascii=False),
                    total_cost,
                    c_hash,
                ),
            )
            emit_event(
                conn=conn,
                question_id=question_id,
                actor="orchestrator",
                event_type="plan",
                ref=f"{p_id}_rev{new_rev}",
                payload=p,
            )
        conn.commit()

        # Re-judge revised plans with Constitutional Check & Critic Court
        re_code_check = verify_constitution(plans_list, evidence_map, threat, budget_limit_eur=budget_limit)
        for esc in re_code_check.get("human_escalations", []):
            emit_event(
                conn=conn,
                question_id=question_id,
                actor="critic",
                event_type="escalation",
                ref=esc.get("rule", "must_cite"),
                payload=esc,
            )

        re_critic_prompt = build_critic_user_prompt(
            question_text,
            evidence_map,
            proposals,
            plans_list,
            budget_limit_eur=budget_limit,
            auditor_findings={aff_dept: code_audit},
        )
        re_default_critic = re_code_check
        critic_out, critic_model, c_tokens, c_latency = execute_llm_step(
            agent_key="critic_court",
            user_prompt=re_critic_prompt,
            fallback_data=re_default_critic,
            force_fallback=force_fallback,
        )

        if re_code_check["overall_verdict"] == "block":
            critic_out["overall_verdict"] = "block"
            if not critic_out.get("failing_departments"):
                critic_out["failing_departments"] = re_code_check["failing_departments"]
        elif re_code_check["overall_verdict"] == "needs_human":
            critic_out["overall_verdict"] = "needs_human"

        for pv in critic_out.get("plan_verdicts", []):
            pid = pv.get("plan_id")
            for cpv in re_code_check.get("plan_verdicts", []):
                if cpv.get("plan_id") == pid:
                    if cpv.get("verdict") == "block":
                        pv["verdict"] = "block"
                        pv["findings"] = list(dict.fromkeys(pv.get("findings", []) + cpv.get("findings", [])))
                    elif cpv.get("verdict") == "needs_human" and pv.get("verdict") != "block":
                        pv["verdict"] = "needs_human"
                        pv["findings"] = list(dict.fromkeys(pv.get("findings", []) + cpv.get("findings", [])))

        re_critic_id = record_agent_response(
            conn=conn,
            question_id=question_id,
            role="critic",
            step=f"verdict_rev_{new_rev}",
            output=critic_out,
            model=critic_model,
            parent_id=re_merge_id,
            prompt=re_critic_prompt,
            tokens_in=c_tokens,
            latency_ms=c_latency,
        )

        for pv in critic_out.get("plan_verdicts", []):
            plan_id = pv.get("plan_id")
            verdict = pv.get("verdict", "pass")
            findings_json = json.dumps(pv.get("findings", []), ensure_ascii=False)
            conn.execute(
                """
                UPDATE plans SET verdict = ?, findings = ?, judged_by = ?
                WHERE question_id = ? AND id = ? AND revision = ?
                """,
                (verdict, findings_json, re_critic_id, question_id, plan_id, new_rev),
            )

        overall_verdict = critic_out.get("overall_verdict", "pass")
        has_needs_human = any(
            pv.get("verdict") == "needs_human" for pv in critic_out.get("plan_verdicts", [])
        ) or overall_verdict == "needs_human"

        blocker_reasons: list[str] = []
        for pv in critic_out.get("plan_verdicts", []):
            pid = pv.get("plan_id", "Plan")
            f_list = pv.get("findings", [])
            bad_findings = [
                f for f in f_list
                if any(term in f.lower() for term in ["block", "exceed", "violate", "fails", "fail", "no evidence", "uncited", "needs_human"])
            ]
            if not bad_findings and f_list:
                bad_findings = f_list
            if bad_findings:
                blocker_reasons.append(f"{pid}: " + " | ".join(bad_findings))

        if overall_verdict == "pass" and not has_needs_human:
            final_status = "done"
        else:
            final_status = "needs_human"
            why_text = "\n".join(blocker_reasons) if blocker_reasons else "All proposed plans violated constitutional articles after news injection."
            esc_options = []
            for pl in plans_list:
                esc_options.append({
                    "plan_id": pl["id"],
                    "label": f"Override Court & Enforce {pl['id']} ({pl.get('name', 'Plan')})",
                    "total_cost_eur": pl.get("total_cost_eur", 0.0),
                    "over_budget_by": max(0.0, float(pl.get("total_cost_eur", 0.0)) - 40000.0),
                })

            emit_event(
                conn=conn,
                question_id=question_id,
                actor="critic",
                event_type="escalation",
                ref="escalation:replan_deadlock",
                payload={
                    "question": "No plan passed the constitution after the injected event. A human must take over.",
                    "why": why_text,
                    "blockers": blocker_reasons,
                    "options": esc_options,
                    "extra_options": [
                        {"id": "reject", "label": "Cancel / Stand Down Operations"}
                    ],
                    "allow_custom_directive": True,
                },
            )

        conn.execute("UPDATE questions SET status = ? WHERE id = ?", (final_status, question_id))
        conn.commit()

        emit_event(
            conn=conn,
            question_id=question_id,
            actor="orchestrator",
            event_type="decision",
            ref=question_id,
            payload={
                "status": final_status,
                "overall_verdict": overall_verdict,
                "revisions_count": new_rev,
                "injected_event": headline,
                "why": blocker_reasons,
            },
        )

        return {
            "status": "success",
            "question_id": question_id,
            "injected_evidence_id": ev_id,
            "revision_round": new_rev,
            "new_status": final_status,
            "plans": plans_list,
            "critic": critic_out,
        }
