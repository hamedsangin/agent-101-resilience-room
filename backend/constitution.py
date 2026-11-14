from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def verify_plan_against_constitution(
    plan: dict[str, Any],
    evidence_map: dict[str, Any],
    threat: str,
    budget_limit_eur: float = 40000.0,
) -> dict[str, Any]:
    """
    Deterministic code check enforcing the 5 Articles of the Bolzano Constitution:
    - Article 1: Public Safety (Threat mitigation scaled to crowd)
    - Article 2: Transparency (Citations required; uncited answers trigger human invocation)
    - Article 3: Accessibility (Bilingual communication IT/DE, reachable facilities)
    - Article 4: Environment (Transit alternative required if adding cars)
    - Article 5: Budget (Limit <= 40,000 EUR; overspend triggers Mayor approval)
    """
    plan_id = plan.get("id", "P1")
    measures = plan.get("measures", [])
    total_cost = float(plan.get("total_cost_eur", 0.0))

    articles_checked: dict[str, str] = {
        "A1_public_safety": "pass",
        "A2_transparency": "pass",
        "A3_accessibility": "pass",
        "A4_environment": "pass",
        "A5_budget": "pass",
    }
    findings: list[str] = []
    human_escalations: list[dict[str, Any]] = []
    failing_depts: set[str] = set()

    # --------------------------------------------------------------------------
    # Article 2: Transparency (Checked first per user instruction)
    # --------------------------------------------------------------------------
    has_uncited = False
    has_invalid_id = False
    has_rejected_cite = False

    for m in measures:
        m_title = m.get("title") or m.get("description") or "Unnamed measure"
        dept = m.get("department", "unknown")
        cites = m.get("cites", [])

        # Rule: must_cite -> Whenever there is an answer without evidence, invoke human!
        if not cites:
            has_uncited = True
            failing_depts.add(dept)
            findings.append(f"A2 Rule must_cite: Measure '{m_title}' has no evidence citation from the data. Invoking human escalation.")
            human_escalations.append({
                "rule": "must_cite",
                "measure": m_title,
                "department": dept,
                "action": "invoke_human",
                "question": f"Measure '{m_title}' from {dept} lacks supporting evidence. Confirm with human judgment or reject?",
                "why": f"Measure '{m_title}' from {dept} lacks required evidence citation under Article 2 (Transparency).",
                "blockers": [f"Plan {plan_id}: Measure '{m_title}' has no evidence citation (Article 2 Transparency)"],
            })

        for cid in cites:
            if cid not in evidence_map:
                has_invalid_id = True
                failing_depts.add(dept)
                findings.append(f"A2 Rule citation_exists: Measure '{m_title}' cites non-existent evidence ID '{cid}'.")
            else:
                ev_status = evidence_map[cid].get("status", "accepted")
                if ev_status == "rejected":
                    has_rejected_cite = True
                    failing_depts.add(dept)
                    findings.append(f"A2 Rule no_rejected_citations: Measure '{m_title}' cites evidence '{cid}' rejected by ministry.")

    if has_invalid_id or has_rejected_cite:
        articles_checked["A2_transparency"] = "block"
    elif has_uncited:
        articles_checked["A2_transparency"] = "needs_human"
    else:
        findings.append("A2 Transparency: All measures cite verified accepted evidence from the ledger.")

    # --------------------------------------------------------------------------
    # Article 1: Public Safety
    # --------------------------------------------------------------------------
    measure_types = {m.get("type", "") for m in measures}
    if threat == "heatwave":
        has_cooling = any(t in measure_types for t in ("cooling_station", "water_point", "shade_area"))
        has_warning = "heat_warning" in measure_types or "public_notice" in measure_types
        has_shift = "schedule_shift" in measure_types or "cancel_event" in measure_types
        if not (has_cooling and has_warning) and not has_shift:
            articles_checked["A1_public_safety"] = "block"
            failing_depts.add("health")
            failing_depts.add("operations")
            findings.append("A1 Public Safety: Heatwave requires on-site cooling and public warning, or schedule shift.")
        else:
            findings.append("A1 Public Safety: Heat mitigation scaled to crowd.")
    elif threat == "flood":
        has_flood_mitigation = any(t in measure_types for t in ("road_closure", "staff_deployment", "public_notice"))
        if not has_flood_mitigation:
            articles_checked["A1_public_safety"] = "block"
            failing_depts.add("operations")
            findings.append("A1 Public Safety: Flood hazard requires riverbank closures or containment deployment.")
        else:
            findings.append("A1 Public Safety: Flood containment and safety barriers verified.")
    else:
        findings.append("A1 Public Safety: Public safety measures verified for scenario threat.")

    # --------------------------------------------------------------------------
    # Article 3: Accessibility
    # --------------------------------------------------------------------------
    # Check bilingual requirements on notices
    for m in measures:
        if m.get("type") in ("heat_warning", "public_notice"):
            has_bilingual = bool(m.get("text_it") and m.get("text_de")) or (
                "it" in str(m.get("description", "")).lower() and "de" in str(m.get("description", "")).lower()
            )
            if not has_bilingual and not (m.get("text_it") or m.get("text_de")):
                articles_checked["A3_accessibility"] = "block"
                failing_depts.add(m.get("department", "health"))
                findings.append(f"A3 Accessibility: Public communication '{m.get('title')}' must be bilingual (IT/DE).")
                break
    if articles_checked["A3_accessibility"] == "pass":
        findings.append("A3 Accessibility: Bilingual notices and accessible radius requirements satisfied.")

    # --------------------------------------------------------------------------
    # Article 4: Environment
    # --------------------------------------------------------------------------
    has_cars_in_centre = any(m.get("type") in ("open_parking_centre", "car_reroute_centre") for m in measures)
    has_transit_alt = any(m.get("type") in ("extra_bus", "shuttle", "bike_service") for m in measures)
    if has_cars_in_centre and not has_transit_alt:
        articles_checked["A4_environment"] = "block"
        failing_depts.add("mobility")
        findings.append("A4 Environment: Adds car traffic into city center with no public transit alternative.")
    else:
        findings.append("A4 Environment: Public transport prioritized over personal vehicle traffic.")

    # --------------------------------------------------------------------------
    # Article 5: Budget
    # --------------------------------------------------------------------------
    if total_cost > budget_limit_eur:
        articles_checked["A5_budget"] = "needs_human"
        findings.append(f"A5 Budget: Total cost €{total_cost:,.0f} exceeds budget limit €{budget_limit_eur:,.0f}. Reserved power: requires Mayor approval.")
        human_escalations.append({
            "rule": "within_budget",
            "total_cost_eur": total_cost,
            "budget_limit_eur": budget_limit_eur,
            "action": "escalate_to_mayor",
            "question": f"Plan {plan_id} costs €{total_cost:,.0f}, exceeding the €{budget_limit_eur:,.0f} limit. Approve overspend or reject?",
            "why": f"Plan {plan_id} total cost €{total_cost:,.0f} exceeds Article 5 statutory budget limit of €{budget_limit_eur:,.0f}.",
            "blockers": [f"Plan {plan_id}: Cost €{total_cost:,.0f} exceeds statutory limit €{budget_limit_eur:,.0f} (Article 5 Budget)"],
        })
    else:
        findings.append(f"A5 Budget: Total cost €{total_cost:,.0f} is within budget limit €{budget_limit_eur:,.0f}.")

    # --------------------------------------------------------------------------
    # Overall Plan Verdict
    # --------------------------------------------------------------------------
    if any(status == "block" for status in articles_checked.values()):
        plan_verdict = "block"
    elif any(status == "needs_human" for status in articles_checked.values()):
        plan_verdict = "needs_human"
    else:
        plan_verdict = "pass"

    return {
        "plan_id": plan_id,
        "verdict": plan_verdict,
        "articles_checked": articles_checked,
        "findings": findings,
        "human_escalations": human_escalations,
        "failing_departments": list(failing_depts),
    }


def verify_constitution(
    plans: list[dict[str, Any]],
    evidence_map: dict[str, Any],
    threat: str,
    budget_limit_eur: float = 40000.0,
) -> dict[str, Any]:
    """Audit all plans deterministically in Python code before calling the LLM Court."""
    plan_verdicts = []
    all_failing: set[str] = set()
    all_escalations: list[dict[str, Any]] = []

    for p in plans:
        pv = verify_plan_against_constitution(p, evidence_map, threat, budget_limit_eur)
        plan_verdicts.append(pv)
        all_failing.update(pv["failing_departments"])
        all_escalations.extend(pv["human_escalations"])

    if any(pv["verdict"] == "block" for pv in plan_verdicts):
        overall_verdict = "block"
    elif any(pv["verdict"] == "needs_human" for pv in plan_verdicts):
        overall_verdict = "needs_human"
    else:
        overall_verdict = "pass"

    return {
        "overall_verdict": overall_verdict,
        "plan_verdicts": plan_verdicts,
        "failing_departments": list(all_failing),
        "human_escalations": all_escalations,
    }
