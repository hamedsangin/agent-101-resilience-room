from __future__ import annotations

import json
from pathlib import Path
from typing import Any

PROMPTS_FILE = Path(__file__).resolve().parent / "masterprompt.json"


def load_master_prompts() -> dict[str, Any]:
    """Load the master prompt catalogue from masterprompt.json."""
    with open(PROMPTS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def get_agent_system_prompt(agent_key: str) -> str:
    """Retrieve the static system prompt for a specific agent role."""
    prompts = load_master_prompts()
    if agent_key not in prompts:
        raise KeyError(f"Agent key '{agent_key}' not found in masterprompt.json")
    return prompts[agent_key]["system"]


def format_evidence_block(evidence_map: dict[str, Any], allowed_ids: list[str] | None = None) -> str:
    """Format structured evidence ledger items into readable bullet points."""
    lines = []
    for ev_id, data in sorted(evidence_map.items()):
        if allowed_ids is not None and ev_id not in allowed_ids:
            continue

        if isinstance(data, dict):
            summary = data.get("summary", "")
            source = data.get("source", "")
            sub = data.get("sub_department_id", "")
            status = data.get("status", "pending")
        else:
            summary = getattr(data, "summary", str(data))
            source = getattr(data, "source", "")
            sub = getattr(data, "sub_department_id", "")
            status = getattr(data, "status", "pending")

        status_tag = f" [{status.upper()}]" if status != "accepted" else ""
        lines.append(f"- [{ev_id}]{status_tag} ({sub} via {source}): {summary}")

    return "\n".join(lines) if lines else "- No evidence items available."


def build_route_user_prompt(question_text: str, intake_data: dict[str, Any] | None = None) -> str:
    """Build user prompt for Orchestrator Route agent."""
    intake_section = (
        f"\nOperator Intake Provided:\n{json.dumps(intake_data, indent=2, ensure_ascii=False)}"
        if intake_data
        else "\nOperator Intake: None provided. Use conservative defaults for scenario."
    )
    return (
        f"Incoming Situation Question:\n\"{question_text}\"\n"
        f"{intake_section}\n\n"
        "Check operational parameters and determine which ministries are required."
    )


def build_head_user_prompt(
    department_id: str,
    question_text: str,
    evidence_map: dict[str, Any],
) -> str:
    """
    Build user prompt for a specific Ministry Head (Mobility, Health, Operations),
    filtering evidence ledger to only include their specific staff tools.
    """
    dept_evidence_filter = {
        "health": ["E1", "E2", "E3"],
        "mobility": ["E4", "E5", "E6"],
        "operations": ["E7", "E8", "E9"],
    }

    allowed_ids = dept_evidence_filter.get(department_id.lower(), list(evidence_map.keys()))
    evidence_text = format_evidence_block(evidence_map, allowed_ids=allowed_ids)

    return (
        f"Scenario Threat: \"{question_text}\"\n\n"
        f"Evidence Ledger for Ministry of {department_id.capitalize()}:\n"
        f"{evidence_text}\n\n"
        f"Task:\n"
        f"1. Review each evidence item (within your jurisdiction) as 'accepted' or 'rejected'. Reject if sensor offline, stale, or contradictory.\n"
        f"2. Propose concrete operational measures specifically addressing the scenario threat, citing ONLY accepted evidence IDs.\n"
        f"Return strictly valid JSON matching your schema."
    )


def build_auditor_user_prompt(
    department_id: str,
    proposal: dict[str, Any],
    evidence_map: dict[str, Any],
    question_text: str,
) -> str:
    """Build user prompt for the Cabinet Auditor-General inspecting a proposal."""
    evidence_text = format_evidence_block(evidence_map)
    proposal_text = json.dumps(proposal, indent=2, ensure_ascii=False)

    return (
        f"Scenario Context: \"{question_text}\"\n\n"
        f"Evidence Ledger:\n"
        f"{evidence_text}\n\n"
        f"Ministry Proposal Under Pre-Merge Audit ({department_id.capitalize()}):\n"
        f"{proposal_text}\n\n"
        f"Task: Audit this proposal against Part IV of the Constitution (au_uncited, au_missing_id, au_rejected_cited, au_support, au_relevance). "
        f"Return verdict ('cleared', 'return_binding', or 'return_advisory') and specific defects in strict JSON."
    )


def build_merge_user_prompt(
    question_text: str,
    proposals: dict[str, Any],
    evidence_map: dict[str, Any],
    budget_limit_eur: float = 40000.0,
    auditor_findings: dict[str, Any] | None = None,
) -> str:
    """Build user prompt for Orchestrator Merge agent, including auditor insights."""
    evidence_text = format_evidence_block(evidence_map)
    proposals_text = json.dumps(proposals, indent=2, ensure_ascii=False)
    audit_section = (
        f"\nCabinet Auditor-General Findings:\n{json.dumps(auditor_findings, indent=2, ensure_ascii=False)}\n"
        if auditor_findings
        else ""
    )

    return (
        f"Scenario Threat: \"{question_text}\"\n"
        f"Budget Limit: €{budget_limit_eur:,.0f}\n\n"
        f"Full Accepted Evidence Ledger:\n"
        f"{evidence_text}\n"
        f"{audit_section}\n"
        f"Ministry Proposals:\n"
        f"{proposals_text}\n\n"
        f"Task: Synthesize these proposals into Plan P1 (Primary Operational Plan) and Plan P2 (Strategic Contingency Plan). "
        f"Do not use generic templates; tailor every measure and trade-off specifically to the scenario threat. Return strictly valid JSON."
    )


def build_critic_user_prompt(
    question_text: str,
    evidence_map: dict[str, Any],
    proposals: dict[str, Any],
    plans: list[dict[str, Any]],
    budget_limit_eur: float = 40000.0,
    auditor_findings: dict[str, Any] | None = None,
) -> str:
    """Build user prompt for Critic Court agent including cabinet auditor advice."""
    evidence_text = format_evidence_block(evidence_map)
    proposals_text = json.dumps(proposals, indent=2, ensure_ascii=False)
    plans_text = json.dumps(plans, indent=2, ensure_ascii=False)
    audit_section = (
        f"\nAuditor-General Pre-Merge Audit Report:\n{json.dumps(auditor_findings, indent=2, ensure_ascii=False)}\n"
        if auditor_findings
        else ""
    )

    return (
        f"Scenario Question: \"{question_text}\"\n"
        f"Budget Ceiling: €{budget_limit_eur:,.0f}\n\n"
        f"Full Evidence Ledger (E1-E9):\n"
        f"{evidence_text}\n"
        f"{audit_section}\n"
        f"Ministry Proposals:\n"
        f"{proposals_text}\n\n"
        f"Merged Plans Under Judicial Review (P1 & P2):\n"
        f"{plans_text}\n\n"
        f"Task: Audit every plan against Articles A1 (Safety), A2 (Transparency citations), "
        f"A3 (Accessibility), A4 (Environment), and A5 (Budget). "
        f"Incorporate the Auditor-General's insights. Return verdict ('pass', 'block', or 'needs_human') and findings in strict JSON."
    )


def build_revision_user_prompt(
    department_id: str,
    evidence_map: dict[str, Any],
    previous_proposal: dict[str, Any],
    critic_objection: dict[str, Any] | str,
) -> str:
    """Build user prompt for recalling a department head when a plan is blocked."""
    dept_evidence_filter = {
        "health": ["E1", "E2", "E3"],
        "mobility": ["E4", "E5", "E6"],
        "operations": ["E7", "E8", "E9"],
    }
    allowed_ids = dept_evidence_filter.get(department_id.lower(), list(evidence_map.keys()))
    evidence_text = format_evidence_block(evidence_map, allowed_ids=allowed_ids)
    objection_str = (
        json.dumps(critic_objection, indent=2, ensure_ascii=False)
        if isinstance(critic_objection, (dict, list))
        else str(critic_objection)
    )

    return (
        f"REVISION NOTICE: Your previous proposal was flagged by the Supreme Court / Critic.\n\n"
        f"Critic Objection / Broken Rules:\n"
        f"{objection_str}\n\n"
        f"Evidence Ledger:\n"
        f"{evidence_text}\n\n"
        f"Your Previous Proposal:\n"
        f"{json.dumps(previous_proposal, indent=2, ensure_ascii=False)}\n\n"
        f"Task: Revise your proposed measures to resolve the critic's objection. "
        f"Ensure every claim cites valid accepted evidence. Return strictly valid JSON."
    )
