"""ToToolManager website example (FastAPI + SSE human-in-the-loop)."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI

from app.agent import build_agent
from app.approvals import ApprovalHub
from app.routes import router
from app.services import TaskStore


def create_app(model: Any = None) -> FastAPI:
    """Create the FastAPI application.

    Args:
        model: pydantic-ai model or model string. ``None`` uses the
            ``TTM_MODEL`` environment variable (default
            ``groq:openai/gpt-oss-120b``). Tests inject an offline
            ``FunctionModel``.

    Returns:
        Configured FastAPI app with ``store``, ``hub``, ``audit_log`` and
        ``agent`` attached to ``app.state``.
    """
    app = FastAPI(title="ToToolManager website example", version="1.0.0")

    store = TaskStore()
    store.seed()
    hub = ApprovalHub()
    audit_log: list[dict[str, Any]] = []
    agent = build_agent(store, hub, audit_log, model=model)

    app.state.store = store
    app.state.hub = hub
    app.state.audit_log = audit_log
    app.state.agent = agent

    app.include_router(router)
    return app
