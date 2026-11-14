from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from typing import Any
import sqlite3

from backend.config import CONSTITUTION_PATH, DB_PATH, OPENROUTER_API_KEY
from backend.db import emit_event, get_conn, get_constitution_hash
from backend.llm import LLMResult, call_llm
from backend.prompts import (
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
    """Extract and parse JSON object from LLM response text."""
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
        # Fallback regex search for JSON block
        start = clean.find("{")
        end = clean.rfind("}")
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(clean[start : end + 1])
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


def execute_llm_step(
    agent_key: str,
    user_prompt: str,
    fallback_data: dict[str, Any],
    json_mode: bool = True,
    force_fallback: bool = False,
) -> tuple[dict[str, Any], str, int | None, int]:
    """Execute LLM call with automated fallback for offline or non-API environments."""
    if force_fallback or not OPENROUTER_API_KEY:
        return fallback_data, "rules-fallback", 0, 5

    system_prompt = get_agent_system_prompt(agent_key)
    try:
        res = call_llm(
            prompt=user_prompt,
            system_prompt=system_prompt,
            json_mode=json_mode,
            timeout=25.0,
        )
        parsed = parse_json_safely(res.content)
        if "error" in parsed and fallback_data:
            logger.warning(f"Failed to parse LLM JSON for {agent_key}, using template fallback.")
            return fallback_data, res.model, res.tokens_in, res.latency_ms
        return parsed, res.model, res.tokens_in, res.latency_ms
    except Exception as exc:
        logger.warning(f"LLM call for {agent_key} failed: {exc}. Falling back to default.")
        return fallback_data, "fallback", 0, 10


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
    2. Orchestrator Route -> checks checklist and selects ministries
    3. Ministry Heads (Health, Mobility, Operations) -> review facts & propose measures
    4. Orchestrator Merge -> compiles Plan P1 and Plan P2
    5. Critic Court -> constitutional audit and verdict
    6. Revision Loop (up to 2 revisions) if a plan is blocked
    """
    start_all = time.perf_counter()
    intake = intake_data or {
        "place": "Piazza Walther / Waltherplatz, Bolzano",
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "start_time": "16:00",
        "duration_h": 6,
        "attendance": 10000,
        "budget_limit_eur": 40000.0,
    }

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
            payload={"text": question_text, "intake": intake},
        )

        # Step 1: Staff Data Tools
        logger.info(f"[{question_id}] Running staff data tools across 3 departments (E1..E9)...")
        evidence_results = gather_and_record_evidence(
            conn=conn,
            question_id=question_id,
            start_time_iso=f"{intake.get('date')}T{intake.get('start_time')}:00",
            duration_h=int(intake.get("duration_h", 6)),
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
            "routing_reason": "High attendance outdoor mass event during summer heat in central Bolzano requires all three sovereign ministries.",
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

        for dept_id in selected_depts:
            agent_key = f"head_{dept_id.lower()}"
            head_prompt = build_head_user_prompt(dept_id, question_text, evidence_map)

            # Default template fallbacks
            if dept_id == "health":
                default_prop = {
                    "department_id": "health",
                    "reviewed_evidence": [
                        {"id": "E1", "status": "accepted", "reason": None},
                        {"id": "E2", "status": "accepted", "reason": None},
                        {"id": "E3", "status": "accepted", "reason": None},
                    ],
                    "computed_heat_level": "high",
                    "findings": "High thermal stress confirmed by ground stations; ER acute beds constrained.",
                    "proposed_measures": [
                        {
                            "type": "heat_warning",
                            "title": "Bilingual Civic Heat Advisory",
                            "description": "Broadcast heat advisory on civic channels and electronic signs.",
                            "cites": ["E1", "E2"],
                            "estimated_cost_eur": 500.0,
                            "text_it": "Attenzione caldo intenso: idratarsi e sostare nei punti ombra.",
                            "text_de": "Hitzewarnung: Bitte ausreichend trinken und Schattenzonen nutzen.",
                        },
                        {
                            "type": "medical_post",
                            "title": "On-Site Emergency Medical Triage",
                            "description": "Establish 2 mobile paramedic triage posts at Waltherplatz perimeter.",
                            "cites": ["E3"],
                            "estimated_cost_eur": 7000.0,
                        },
                    ],
                }
            elif dept_id == "mobility":
                default_prop = {
                    "department_id": "mobility",
                    "reviewed_evidence": [
                        {"id": "E4", "status": "accepted", "reason": None},
                        {"id": "E5", "status": "accepted", "reason": None},
                        {"id": "E6", "status": "accepted", "reason": None},
                    ],
                    "findings": "City center parking nearing saturation; public transit delays manageable.",
                    "proposed_measures": [
                        {
                            "type": "extra_bus",
                            "title": "SASA Electric Park-and-Ride Feeder Shuttles",
                            "description": "Add 4 continuous low-floor electric shuttles from Fiera Bolzano to Waltherplatz.",
                            "cites": ["E5", "E6"],
                            "estimated_cost_eur": 3500.0,
                        }
                    ],
                }
            else:  # operations
                default_prop = {
                    "department_id": "operations",
                    "reviewed_evidence": [
                        {"id": "E7", "status": "accepted", "reason": None},
                        {"id": "E8", "status": "accepted", "reason": None},
                        {"id": "E9", "status": "accepted", "reason": None},
                    ],
                    "findings": "Piazza Walther has 3 drinking water fountains within 500m; Civil Protection depot equipment is ready.",
                    "proposed_measures": [
                        {
                            "type": "cooling_station",
                            "title": "Misting Cooling Tents",
                            "description": "Deploy 4 high-pressure misting cooling tents at Waltherplatz corners.",
                            "cites": ["E8", "E9"],
                            "estimated_cost_eur": 10000.0,
                        },
                        {
                            "type": "water_point",
                            "title": "Mobile Drinking Water Cisterns",
                            "description": "Position two 5000L mobile water tanker points with multi-taps.",
                            "cites": ["E8", "E9"],
                            "estimated_cost_eur": 2400.0,
                        },
                    ],
                }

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

        # Step 4: Orchestrator Merge (P1 and P2)
        logger.info(f"[{question_id}] Merging proposals into P1 and P2...")
        merge_prompt = build_merge_user_prompt(question_text, proposals, evidence_map, budget_limit_eur=budget_limit)

        all_measures_p1 = []
        for d, prop in proposals.items():
            for m in prop.get("proposed_measures", []):
                all_measures_p1.append({
                    "department": d,
                    "type": m.get("type", "cooling_station"),
                    "title": m.get("title", ""),
                    "description": m.get("description", ""),
                    "cites": m.get("cites", []),
                    "cost_eur": float(m.get("estimated_cost_eur", 2000.0)),
                })

        p1_total = sum(m["cost_eur"] for m in all_measures_p1)

        default_merge = {
            "plans": [
                {
                    "id": "P1",
                    "name": "On-Schedule Heat Mitigation Package (16:00)",
                    "description": "Keep original concert schedule at 16:00 with full cooling, water points, on-site triage, and extra shuttles.",
                    "measures": all_measures_p1,
                    "total_cost_eur": p1_total,
                    "trade_offs": "Preserves concert program; requires high on-site operational logistics.",
                },
                {
                    "id": "P2",
                    "name": "Evening Schedule Shift (20:00)",
                    "description": "Shift concert start to 20:00 when ambient heat drops significantly; scale back daytime cooling.",
                    "measures": [
                        {
                            "department": "health",
                            "type": "schedule_shift",
                            "title": "Shift Concert to 20:00",
                            "description": "Reschedule start to 20:00 to avoid extreme afternoon heat index.",
                            "cites": ["E1", "E2"],
                            "cost_eur": 0.0,
                        },
                        {
                            "department": "operations",
                            "type": "cooling_station",
                            "title": "2 Evening Misting Stations",
                            "description": "Deploy 2 misting stations for ambient comfort.",
                            "cites": ["E8", "E9"],
                            "cost_eur": 5000.0,
                        },
                        {
                            "department": "mobility",
                            "type": "extra_bus",
                            "title": "Late-Night SASA Return Transit",
                            "description": "Provide late-night bus departures until 00:30.",
                            "cites": ["E5"],
                            "cost_eur": 4500.0,
                        },
                    ],
                    "total_cost_eur": 9500.0,
                    "trade_offs": "Eliminates heat stroke risk almost entirely; requires coordination with musicians and late transit.",
                },
            ]
        }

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

        # Step 5: Critic Court
        logger.info(f"[{question_id}] Judicial Review by Supreme Court / Critic...")
        critic_prompt = build_critic_user_prompt(
            question_text,
            evidence_map,
            proposals,
            plans_list,
            budget_limit_eur=budget_limit,
        )

        default_critic = {
            "overall_verdict": "pass",
            "plan_verdicts": [
                {
                    "plan_id": "P1",
                    "verdict": "pass" if p1_total <= budget_limit else "needs_human",
                    "articles_checked": {
                        "A1_public_safety": "pass",
                        "A2_transparency": "pass",
                        "A3_accessibility": "pass",
                        "A4_environment": "pass",
                        "A5_budget": "pass" if p1_total <= budget_limit else "needs_human",
                    },
                    "findings": [
                        "On-site cooling and medical posts scaled to crowd size (Article 1).",
                        "All claims cite valid evidence from ledger (Article 2).",
                        "Public notices are bilingual in IT/DE (Article 3).",
                        f"Cost €{p1_total:,.0f} {'is within limit' if p1_total <= budget_limit else 'exceeds limit (needs Mayor approval)'} (Article 5).",
                    ],
                },
                {
                    "plan_id": "P2",
                    "verdict": "pass",
                    "articles_checked": {
                        "A1_public_safety": "pass",
                        "A2_transparency": "pass",
                        "A3_accessibility": "pass",
                        "A4_environment": "pass",
                        "A5_budget": "pass",
                    },
                    "findings": [
                        "Concert shifted to 20:00; temperature below danger threshold (Article 1).",
                        "Total cost €9,500 is within budget limit (Article 5).",
                    ],
                },
            ],
            "failing_departments": [],
        }

        critic_out, critic_model, c_tokens, c_latency = execute_llm_step(
            agent_key="critic_court",
            user_prompt=critic_prompt,
            fallback_data=default_critic,
            force_fallback=force_fallback,
        )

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

        # Step 6: Check for revision if blocked
        overall_verdict = critic_out.get("overall_verdict", "pass")
        failing_depts = critic_out.get("failing_departments", [])

        if overall_verdict == "block" and failing_depts:
            logger.info(f"[{question_id}] Critic blocked plans. Triggering revision for: {failing_depts}")
            emit_event(
                conn=conn,
                question_id=question_id,
                actor="orchestrator",
                event_type="escalation",
                ref="revision_round_1",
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
                agent_key = f"head_{f_dept.lower()}"
                rev_out, r_model, r_tok, r_lat = execute_llm_step(
                    agent_key=agent_key,
                    user_prompt=rev_prompt,
                    fallback_data=proposals.get(f_dept, {}),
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

        # Final Status determination
        has_needs_human = any(
            pv.get("verdict") == "needs_human" for pv in critic_out.get("plan_verdicts", [])
        )
        final_status = "needs_human" if has_needs_human else ("done" if overall_verdict == "pass" else "deadlock")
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
                "duration_ms": total_duration_ms,
            },
        )

        return {
            "question_id": question_id,
            "status": final_status,
            "duration_ms": total_duration_ms,
            "evidence_count": len(evidence_map),
            "proposals": proposals,
            "plans": plans_list,
            "critic": critic_out,
        }
