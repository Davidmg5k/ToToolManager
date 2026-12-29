"""Core types for the human-in-the-loop (HITL) approval flow.

HITL suspends a tool call, emits an event to your transport, waits for a human
decision and retries when validation fails. The pieces are:

- :class:`EventEmitter`: abstract transport you implement (SSE, WebSocket,
  in-process callback, ...).
- :class:`HumanInTheLoop`: coordinator that runs your
  ``logic(emit, event_fn, ...)`` and retries while it raises
  :class:`HumanInputRetry`.
- :class:`HumanInputRetry`: exception your logic raises to request a retry.
- :class:`ApprovalDecision`: normalized human decision returned by the logic.
- ``HumanInTheLoopMiddleware`` / ``HumanInTheLoopToolMiddleware`` (in
  ``to_tool_manager.middleware.hitl``): middleware that wires the coordinator
  into tool calls.
- ``HumanInTheLoopCapability`` (in ``to_tool_manager.core.hitl``): capability
  that wires the coordinator into pydantic-ai's native tool-approval flow
  (``DeferredToolRequests`` / ``DeferredToolResults``).

Logic contract
--------------

Your logic receives ``emit``, ``event_fn`` and the injected arguments, and
communicates the decision through its return value:

===================  ==========================================================
Return value         Meaning
===================  ==========================================================
``None`` / ``True``  approve: the tool call may run
``False``            deny: the tool call is blocked
``ToolApproved``     approve, optionally with ``override_args`` (pydantic-ai)
``ToolDenied``       deny with a custom ``message`` for the model (pydantic-ai)
raise ``HumanInputRetry``  validation failed: repeat the cycle (up to
                     ``max_retries``)
===================  ==========================================================

Any other return value raises
:class:`~to_tool_manager.exception.InvalidApprovalDecisionError`.
"""

from __future__ import annotations

import inspect
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from pydantic_ai import ToolApproved, ToolDenied

from to_tool_manager.exception import InvalidApprovalDecisionError

#: Message returned to the model when the human denies a tool call without an
#: explicit ``ToolDenied`` message.
DENIED_MESSAGE = "The tool call was denied."

#: Message returned when the HITL cycle keeps failing until ``max_retries``.
MAX_RETRIES_MESSAGE = "Maximum retries reached."


class EventEmitter(ABC):
    """Protocol that the framework implements to emit events to the client.

    Implementation examples:

    - FastAPI + SSE: send event via Server-Sent Events.
    - Django + WebSocket: send via a WebSocket channel.
    - Any transport: a custom callback.
    """

    @abstractmethod
    async def emit(self, event_id: str, payload: dict[str, Any]) -> None:
        """Emit a human input event to the client.

        Precondition: ``event_id`` is valid and ``payload`` contains the event
        data.
        Postcondition: the event was sent to the client.

        Args:
            event_id: Identifier of the event.
            payload: JSON-serialisable event data.
        """
        ...


class HumanInputRetry(Exception):
    """Exception raised by HITL logic when validation fails.

    The middleware or capability catches it and retries the HITL cycle
    (emit -> wait for response -> validate) up to ``max_retries`` times.
    """


@dataclass(frozen=True, slots=True)
class ApprovalDecision:
    """Normalized human decision produced by :func:`parse_decision`.

    Attributes:
        approved: ``True`` when the tool call may run.
        message: Denial message for the model, when one was provided.
        override_args: Replacement arguments approved by the human, if any.
    """

    approved: bool
    message: str | None = None
    override_args: dict[str, Any] | None = None


def parse_decision(decision: Any) -> ApprovalDecision:
    """Normalize the value returned by HITL logic into an :class:`ApprovalDecision`.

    Precondition: ``decision`` is ``None``, a ``bool``, ``ToolApproved`` or
    ``ToolDenied``.
    Postcondition: returns the equivalent :class:`ApprovalDecision`.

    Args:
        decision: Raw return value of the HITL logic.

    Returns:
        The normalized decision.

    Raises:
        InvalidApprovalDecisionError: If ``decision`` is of any other type.
    """
    if decision is None or decision is True:
        return ApprovalDecision(approved=True)
    if decision is False:
        return ApprovalDecision(approved=False)
    if isinstance(decision, ToolApproved):
        return ApprovalDecision(approved=True, override_args=decision.override_args)
    if isinstance(decision, ToolDenied):
        return ApprovalDecision(approved=False, message=decision.message)
    raise InvalidApprovalDecisionError(type(decision).__name__)


class HumanInTheLoop:
    """Coordinator of the human-in-the-loop flow.

    Coordinates event emission and validation of tools that require human
    input before execution.

    Precondition: ``emitter`` is an :class:`EventEmitter` and ``logic`` is
    callable.
    Postcondition: the instance is ready for :meth:`execute`.

    Args:
        emitter: Transport implementation for emitting events.
        logic: ``logic(emit, event_fn, *args, **kwargs) -> Any`` (sync or
            async). It handles the full cycle: emit, wait, validate and return
            the decision (``None``/``True`` approve, ``False`` deny,
            ``ToolApproved`` / ``ToolDenied``). On failed validation it raises
            :class:`HumanInputRetry`.
        *args: Positional arguments injected into ``logic``.
        **kwargs: Named arguments injected into ``logic``. Use this to
            parameterise one coordinator per action, e.g.
            ``HumanInTheLoop(emitter, logic, action="delete_user")``.
    """

    __slots__ = ("_emitter", "_logic", "_args", "_kwargs", "_is_async_logic")

    def __init__(
        self,
        emitter: EventEmitter,
        logic: Callable[..., Any],
        *args: Any,
        **kwargs: Any,
    ) -> None:
        if not callable(logic):
            raise TypeError(f"'logic' must be callable, got '{type(logic).__name__}'.")
        self._emitter = emitter
        self._logic = logic
        self._args = args
        self._kwargs = kwargs
        self._is_async_logic = inspect.iscoroutinefunction(logic)

    async def execute(
        self,
        event_fn: Callable[[], Any],
        /,
        *,
        context: Mapping[str, Any] | None = None,
    ) -> Any:
        """Execute one complete HITL cycle.

        Flow:

        1. Build an ``emit`` coroutine bound to the emitter.
        2. Call ``logic(emit, event_fn, *args, **kwargs, **context)``.
        3. If ``logic`` raises :class:`HumanInputRetry`, the exception
           propagates so the caller retries the cycle.
        4. Otherwise the logic's return value is returned unchanged so the
           caller can interpret the decision (:func:`parse_decision`).

        Precondition: ``event_fn`` is a zero-argument callable; ``context``
        values override construction-time ``**kwargs`` on key collision.
        Postcondition: ``logic`` ran with ``emit``, ``event_fn`` and the merged
        arguments.

        Args:
            event_fn: Zero-argument callable describing the pending action. In
                middleware mode it performs the tool call; when driven by
                ``HumanInTheLoopCapability`` it returns the JSON-serialisable
                summary of the pending call and never executes anything.
            context: Per-call keyword arguments injected into ``logic``. Used
                by ``HumanInTheLoopCapability`` to pass ``approval`` (a
                ``ToolApprovalRequest``).

        Returns:
            Whatever ``logic`` returned (the raw approval decision).
        """

        async def emit_fn(event_id: str, payload: dict[str, Any]) -> None:
            await self._emitter.emit(event_id, payload)

        kwargs: dict[str, Any] = {**self._kwargs, **(context or {})}
        if self._is_async_logic:
            return await self._logic(emit_fn, event_fn, *self._args, **kwargs)
        return self._logic(emit_fn, event_fn, *self._args, **kwargs)
