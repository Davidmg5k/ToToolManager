"""HTTP routes for the website example."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from sse_starlette.sse import EventSourceResponse

from app.approvals import ApprovalAnswer, ApprovalHub
from app.schemas import (
    ApprovalDecisionRequest,
    ApprovalDecisionResponse,
    ChatRequest,
    ChatResponse,
    TaskOut,
)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

router = APIRouter()


@router.get("/", include_in_schema=False)
async def index() -> FileResponse:
    """Serve the single-page frontend."""
    return FileResponse(STATIC_DIR / "index.html")


@router.get("/api/tasks", response_model=list[TaskOut])
async def list_tasks(request: Request) -> list[TaskOut]:
    """Current tasks (for the UI, not for the model)."""
    store = request.app.state.store
    return [TaskOut(**task.as_dict()) for task in store.all()]


@router.get("/api/approvals", response_model=list[str])
async def pending_approvals(request: Request) -> list[str]:
    """Call ids currently waiting for a human decision."""
    hub: ApprovalHub = request.app.state.hub
    return hub.pending


@router.post("/api/chat", response_model=ChatResponse)
async def chat(body: ChatRequest, request: Request) -> ChatResponse:
    """Run one agent turn.

    If the model calls a tool that requires approval, this request stays open
    while the HITL capability waits for ``POST /api/approvals/{call_id}``.
    """
    result = await request.app.state.agent.run(body.message)
    return ChatResponse(output=str(result.output))


@router.post("/api/approvals/{call_id}", response_model=ApprovalDecisionResponse)
async def resolve_approval(
    call_id: str,
    body: ApprovalDecisionRequest,
    request: Request,
) -> ApprovalDecisionResponse:
    """Deliver the human decision for one pending approval request."""
    hub: ApprovalHub = request.app.state.hub
    resolved = hub.resolve(
        call_id, ApprovalAnswer(approved=body.approved, message=body.message)
    )
    if not resolved:
        raise HTTPException(
            status_code=404, detail="No pending approval for that call id."
        )
    return ApprovalDecisionResponse(call_id=call_id, resolved=True)


@router.get("/api/events")
async def events(request: Request) -> EventSourceResponse:
    """Server-Sent Events stream carrying ``approval_request`` events."""
    hub: ApprovalHub = request.app.state.hub

    async def stream() -> AsyncIterator[dict[str, Any]]:
        queue = hub.subscribe()
        try:
            yield {"event": "connected", "data": "{}"}
            while True:
                if await request.is_disconnected():
                    break
                event = await queue.get()
                yield {"event": event["event"], "data": json.dumps(event["data"])}
        finally:
            hub.unsubscribe(queue)

    return EventSourceResponse(stream())
