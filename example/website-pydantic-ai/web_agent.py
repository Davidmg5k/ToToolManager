"""Agent wiring served by pydantic-ai's built-in ``Agent.to_web()``.

``agent.to_web(...)`` returns a Starlette application with:

- ``GET /`` — the pydantic-ai chat UI (fetched from the CDN and cached, or
  served from a local file passed as ``html_source``);
- ``GET /api/configure``, ``GET /api/health`` and ``POST /api/chat``.

Tools come from :class:`~task_service.TaskService` through ``Service`` (with
an audit middleware) and pydantic-ai's native deferred approval flow:

- ``list_tasks`` and ``create_task`` run directly;
- ``complete_task`` and ``delete_task`` are marked for approval through
  ``approval_required_func``, so pydantic-ai pauses the run, the web UI shows
  an approval request and the run resumes with the user's decision
  (``DeferredToolResults``) handled by the adapter.

No custom routes or frontend are needed: the UI, streaming and approval
protocol come from pydantic-ai. Because the run pauses with deferred approvals,
the agent declares ``output_type=[str, DeferredToolRequests]``; the web adapter
streams ``tool-approval-request`` and resumes with the user's decision.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from pydantic_ai import Agent, DeferredToolRequests, RunContext
from pydantic_ai.tools import ToolDefinition
from starlette.applications import Starlette

from task_service import TaskService, TaskStore
from to_tool_manager import Middleware, Service

APPROVAL_REQUIRED_TOOLS = frozenset({"complete_task", "delete_task"})
DEFAULT_MODEL = "groq:openai/gpt-oss-120b"

INSTRUCTIONS = (
    "You are the task assistant. Use the available tools to list, create, "
    "complete and delete tasks. Destructive actions (complete_task, "
    "delete_task) require human approval: wait for the tool result and tell "
    "the user what happened."
)


def requires_approval(
    ctx: RunContext[Any], tool_def: ToolDefinition, args: dict[str, Any]
) -> bool:
    """Selective approval predicate: only destructive tools need a human."""
    return tool_def.name in APPROVAL_REQUIRED_TOOLS


class AuditMiddleware(Middleware):
    """Append one entry per tool call to a shared in-memory log."""

    def __init__(self, log: list[dict[str, Any]]) -> None:
        super().__init__()
        self._log = log

    async def dispatch(self, func: Any, /, *args: Any, **kw: Any) -> Any:
        entry: dict[str, Any] = {"args": dict(kw), "ok": True}
        self._log.append(entry)
        try:
            return await func(*args, **kw)
        except Exception:
            entry["ok"] = False
            raise


def default_model() -> str:
    """Model string used when no model is injected into ``create_app``."""
    return os.getenv("TTM_MODEL", DEFAULT_MODEL)


def build_agent(
    store: TaskStore,
    audit_log: list[dict[str, Any]],
    *,
    model: Any = None,
) -> Agent[Any, Any]:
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

    return Agent(
        model if model is not None else default_model(),
        capabilities=[
            service.build_as_capability(middleware=[AuditMiddleware(audit_log)])
        ],
        output_type=[str, DeferredToolRequests],
    )


def create_app(
    store: TaskStore | None = None,
    *,
    model: Any = None,
    html_source: str | Path | None = None,
) -> Starlette:
    """Create the Starlette app served by pydantic-ai's ``Agent.to_web()``.

    Args:
        store: Task store to use. ``None`` creates and seeds a new one.
        model: pydantic-ai model or model string. ``None`` uses the
            ``TTM_MODEL`` environment variable.
        html_source: Optional local HTML file or URL for the chat UI. ``None``
            uses the UI fetched from the pydantic-ai CDN (cached locally).

    Returns:
        Starlette application with ``store``, ``audit_log`` and ``agent``
        attached to ``app.state``.
    """
    if store is None:
        store = TaskStore()
        store.seed()
    audit_log: list[dict[str, Any]] = []
    agent = build_agent(store, audit_log, model=model)

    app = agent.to_web(html_source=html_source)
    app.state.store = store
    app.state.audit_log = audit_log
    app.state.agent = agent
    return app
