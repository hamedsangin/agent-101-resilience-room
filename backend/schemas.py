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
    text: str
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
