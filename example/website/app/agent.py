"""Agent wiring: Service + ToToolManager + middleware + HITL capability."""

from __future__ import annotations

import os
from typing import Any

from pydantic_ai import Agent, RunContext
from pydantic_ai.tools import ToolDefinition

from app.approvals import ApprovalHub, build_hitl
from app.middleware import AuditMiddleware
from app.services import TaskService, TaskStore
from to_tool_manager import (
    HumanInTheLoopCapability,
    Service,
    ToToolManager,
)

APPROVAL_REQUIRED_TOOLS = frozenset({"complete_task", "delete_task"})

INSTRUCTIONS = (
    "You are the task assistant of the website example. Use the available "
    "tools to list, create, complete and delete tasks. Destructive actions "
    "(complete_task, delete_task) require human approval: wait for the tool "
    "result and tell the user what happened."
)


def requires_approval(
    ctx: RunContext[Any], tool_def: ToolDefinition, args: dict[str, Any]
) -> bool:
    """Selective approval predicate: only destructive tools need a human."""
    return tool_def.name in APPROVAL_REQUIRED_TOOLS


def default_model() -> str:
    """Model string used when no model is injected into ``create_app``."""
    return os.getenv("TTM_MODEL", "groq:openai/gpt-oss-120b")


def build_agent(
    store: TaskStore,
    hub: ApprovalHub,
    audit_log: list[dict[str, Any]],
    *,
    model: Any = None,
) -> Agent[Any, str]:
    """Build the agent for one application.

    The ``Service`` capability owns the ``TaskService`` instance built with
    ``store``; no dependency container is needed.
    """
    service = Service(
        name="tasks",
        service=TaskService,
        instructions=INSTRUCTIONS,
        args=(store,),
        approval_required_func=requires_approval,
    )

    hitl = build_hitl(hub)
    ttm = ToToolManager(extras=[HumanInTheLoopCapability(hitl)])

    return Agent(
        model if model is not None else default_model(),
        capabilities=[
            service.build_as_capability(middleware=[AuditMiddleware(audit_log)]),
            ttm,
        ],
    )
