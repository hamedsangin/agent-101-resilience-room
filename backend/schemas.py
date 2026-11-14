from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict


# ------------------------------------------------------------------------------
# Departments & Sub-departments
# ------------------------------------------------------------------------------

class Department(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str


class SubDepartment(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    department_id: str
    name: str
    data_source: str


# ------------------------------------------------------------------------------
# Questions (Runs)
# ------------------------------------------------------------------------------

class QuestionCreate(BaseModel):
    id: str
    text: str
    status: str = "intake"
    constitution_hash: str | None = None
    asked_at: str | None = None


class RunRequest(BaseModel):
    id: str | None = None
    text: str | None = None
    question: str | None = None
    intake: dict[str, Any] | None = None
    force_fallback: bool = False


class ApiRunRequest(BaseModel):
    id: str | None = None
    question: str | None = None
    text: str | None = None
    intake: dict[str, Any] | None = None
    force_fallback: bool = False


class Question(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    text: str
    status: str
    constitution_hash: str
    asked_at: str


# ------------------------------------------------------------------------------
# Agent Responses
# ------------------------------------------------------------------------------

class AgentResponseCreate(BaseModel):
    question_id: str
    parent_id: int | None = None
    role: Literal["orchestrator", "head", "critic"]
    department_id: str | None = None
    step: str
    prompt: str | None = None
    output: str | dict[str, Any]
    model: str
    tokens_in: int | None = None
    latency_ms: int | None = None


class AgentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    question_id: str
    parent_id: int | None = None
    role: Literal["orchestrator", "head", "critic"]
    department_id: str | None = None
    step: str
    prompt: str | None = None
    output: str
    model: str
    tokens_in: int | None = None
    latency_ms: int | None = None


# ------------------------------------------------------------------------------
# Evidence
# ------------------------------------------------------------------------------

class EvidenceCreate(BaseModel):
    question_id: str
    id: str
    sub_department_id: str | None = None
    source: str
    fetched_at: str | None = None
    value: str | dict[str, Any] | list[Any]
    summary: str
    status: Literal["pending", "accepted", "rejected"] = "pending"
    reason: str | None = None
    reviewed_by: int | None = None


class EvidenceReview(BaseModel):
    status: Literal["accepted", "rejected"]
    reason: str | None = None
    reviewed_by: int | None = None


class Evidence(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    question_id: str
    id: str
    sub_department_id: str | None = None
    source: str
    fetched_at: str
    value: str
    summary: str
    status: Literal["pending", "accepted", "rejected"]
    reason: str | None = None
    reviewed_by: int | None = None


# ------------------------------------------------------------------------------
# Plans
# ------------------------------------------------------------------------------

class PlanCreate(BaseModel):
    question_id: str
    id: str
    revision: int = 0
    made_by: int
    plan: str | dict[str, Any]
    total_cost_eur: float
    verdict: str | None = None
    findings: str | dict[str, Any] | list[Any] | None = None
    judged_by: int | None = None
    constitution_hash: str | None = None


class Plan(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    question_id: str
    id: str
    revision: int
    made_by: int
    plan: str
    total_cost_eur: float
    verdict: str | None = None
    findings: str | None = None
    judged_by: int | None = None
    constitution_hash: str | None = None


# ------------------------------------------------------------------------------
# Events (Timeline)
# ------------------------------------------------------------------------------

class EventCreate(BaseModel):
    question_id: str
    actor: str
    type: str
    ref: str | None = None
    payload: str | dict[str, Any] | list[Any] | None = None
    time: str | None = None


class Event(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    seq: int
    question_id: str
    time: str
    actor: str
    type: str
    ref: str | None = None
    payload: str | None = None


# ------------------------------------------------------------------------------
# Human-in-the-Loop & Decision (Mandatory #3)
# ------------------------------------------------------------------------------

class HumanDecisionRequest(BaseModel):
    action: Literal["approve", "reject", "modify_budget"]
    decision_by: str = "Mayor of Bolzano"
    reason: str = "Approved by municipal authority"
    plan_id: str | None = "P1"
    new_budget_limit_eur: float | None = None


class ApiAnswerRequest(BaseModel):
    escalation_id: str | None = None
    choice: str | None = None
    reason: str = "Chosen on the operator screen"
    action: str | None = None
    plan_id: str | None = None


class HumanDecisionResponse(BaseModel):
    status: str
    question_id: str
    new_status: str
    action: str
    decision_by: str
    reason: str
    plan_id: str | None = None


# ------------------------------------------------------------------------------
# Re-Plan on Unforeseen Event (Mandatory #6)
# ------------------------------------------------------------------------------

class InjectEventRequest(BaseModel):
    headline: str | None = None
    detail: str | None = None
    affected_department: str = "mobility"
    cost_impact_eur: float = 0.0
    force_fallback: bool = False


class ApiInjectRequest(BaseModel):
    event: str | None = None
    headline: str | None = None
    detail: str | None = None
    affected_department: str = "mobility"
    cost_impact_eur: float = 0.0
    force_fallback: bool = False


class InjectEventResponse(BaseModel):
    status: str
    question_id: str
    injected_evidence_id: str
    revision_round: int
    new_status: str
    plans: list[dict[str, Any]]
    critic: dict[str, Any]


# ------------------------------------------------------------------------------
# Constitution & Transparent Debate (Mandatory #4)
# ------------------------------------------------------------------------------

class ConstitutionArticle(BaseModel):
    article: int
    name: str
    title: str
    entrenched: bool
    description: str
    action_on_violation: str


class ConstitutionResponse(BaseModel):
    constitution_hash: str
    articles: list[ConstitutionArticle]
    budget_limit_eur: float
    duty_officer_ceiling_eur: float
    departments: list[str]


class DebateStep(BaseModel):
    id: int
    question_id: str
    parent_id: int | None = None
    role: str
    department_id: str | None = None
    step: str
    prompt: str | None = None
    output: Any
    model: str
    tokens_in: int | None = None
    latency_ms: int | None = None

