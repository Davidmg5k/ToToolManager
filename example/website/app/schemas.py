"""Request / response models for the HTTP API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, description="User message for the agent.")


class ChatResponse(BaseModel):
    output: str


class ApprovalDecisionRequest(BaseModel):
    approved: bool
    message: str | None = None


class ApprovalDecisionResponse(BaseModel):
    call_id: str
    resolved: bool


class TaskOut(BaseModel):
    id: int
    title: str
    done: bool
