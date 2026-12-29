"""Approval hub, SSE emitter and HITL logic bridging agent and browser.

Flow for one approval:

1. The model calls a tool that requires approval; pydantic-ai defers it and
   ``HumanInTheLoopCapability`` invokes :func:`approval_logic`.
2. The logic emits an ``approval_request`` event through
   :class:`SSEEventEmitter`; the browser receives it over ``GET /api/events``.
3. The logic awaits :meth:`ApprovalHub.wait` for the tool call id. The browser
   posts the decision to ``POST /api/approvals/{call_id}``, which calls
   :meth:`ApprovalHub.resolve` and unblocks the run.
4. The logic returns the decision (``True`` to approve, ``False`` or
   ``ToolDenied`` to deny) and the same agent run finishes.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from pydantic_ai import ToolDenied

from to_tool_manager import (
    EventEmitter,
    HumanInTheLoop,
    ToolApprovalRequest,
)


@dataclass(frozen=True, slots=True)
class ApprovalAnswer:
    """Human decision for one pending approval request."""

    approved: bool
    message: str | None = None


class ApprovalHub:
    """Tracks pending approvals and fans out events to SSE subscribers."""

    def __init__(self) -> None:
        self._waiters: dict[str, asyncio.Future[ApprovalAnswer]] = {}
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    @property
    def pending(self) -> list[str]:
        """Call ids currently waiting for a human decision."""
        return list(self._waiters)

    async def wait(self, call_id: str) -> ApprovalAnswer:
        """Wait until :meth:`resolve` is called for ``call_id``."""
        loop = asyncio.get_running_loop()
        future: asyncio.Future[ApprovalAnswer] = loop.create_future()
        self._waiters[call_id] = future
        try:
            return await future
        finally:
            self._waiters.pop(call_id, None)

    def resolve(self, call_id: str, answer: ApprovalAnswer) -> bool:
        """Deliver ``answer`` to the pending ``call_id``.

        Returns:
            ``True`` if a waiting request received the answer, ``False`` when
            the call id is unknown or was already resolved.
        """
        future = self._waiters.get(call_id)
        if future is None or future.done():
            return False
        future.set_result(answer)
        return True

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        """Register a subscriber queue for published events."""
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        """Remove a subscriber queue."""
        self._subscribers.discard(queue)

    async def publish(self, event_id: str, payload: dict[str, Any]) -> None:
        """Send an event to every subscriber without blocking."""
        event = {"event": event_id, "data": payload}
        for queue in list(self._subscribers):
            queue.put_nowait(event)


class SSEEventEmitter(EventEmitter):
    """EventEmitter that publishes approval events to the hub."""

    def __init__(self, hub: ApprovalHub) -> None:
        self._hub = hub

    async def emit(self, event_id: str, payload: dict[str, Any]) -> None:
        await self._hub.publish(event_id, payload)


async def approval_logic(
    emit,
    event_fn,
    approval: ToolApprovalRequest,
    *,
    hub: ApprovalHub,
):
    """HITL logic: announce the pending call and wait for the human answer.

    ``hub`` is injected by ``HumanInTheLoop(..., hub=hub)``.
    """
    await emit("approval_request", approval.payload())
    answer = await hub.wait(approval.tool_call_id)
    if answer.approved:
        return True
    if answer.message:
        return ToolDenied(answer.message)
    return False


def build_hitl(hub: ApprovalHub) -> HumanInTheLoop:
    """Create the HITL coordinator wired to the hub."""
    return HumanInTheLoop(SSEEventEmitter(hub), approval_logic, hub=hub)
