"""Capability that resolves pydantic-ai deferred approvals through ``HumanInTheLoop``.

This is the bridge between the two HITL systems:

- pydantic-ai marks tool calls as requiring approval (``requires_approval=True``
  or an ``approval_required_func`` predicate exposed by
  :class:`~to_tool_manager.ToToolManagerCapability`,
  :class:`~to_tool_manager.ToToolManager` and
  :class:`~to_tool_manager.Service`). Without a handler the run pauses with a
  ``DeferredToolRequests`` output that the caller resolves later with
  ``DeferredToolResults``.
- :class:`HumanInTheLoopCapability` is a capability handler
  (``handle_deferred_tool_calls``) that resolves those approval requests
  **inline**, inside the same run, using the library's ``EventEmitter`` +
  ``HumanInTheLoop`` coordinator (emit -> wait -> validate + retries).

Your logic receives the pending call as the ``approval`` keyword argument (a
:class:`ToolApprovalRequest`) and returns the decision:

- ``None`` / ``True``: approve (``True``);
- ``False``: deny (``deny_message`` or ``"The tool call was denied."``);
- ``ToolApproved(override_args=...)``: approve with replacement arguments;
- ``ToolDenied(message=...)``: deny with a custom message for the model;
- raise ``HumanInputRetry``: validation failed, repeat the cycle. When
  ``max_retries`` is exhausted the call is denied with
  ``deny_message`` or ``"Maximum retries reached."``.

Calls that the capability does not resolve (external deferred calls, or
approval requests filtered out by ``tools``) are left untouched so another
capability or the stop-the-world flow can handle them.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic_ai import (
    DeferredToolRequests,
    DeferredToolResults,
    RunContext,
    ToolApproved,
    ToolDenied,
)
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ToolCallPart

from to_tool_manager.provider.human_in_the_loop import (
    DENIED_MESSAGE,
    MAX_RETRIES_MESSAGE,
    HumanInTheLoop,
    HumanInputRetry,
    parse_decision,
)


@dataclass(frozen=True, slots=True)
class ToolApprovalRequest:
    """One pending tool call waiting for a human decision.

    Passed to the HITL logic as the ``approval`` keyword argument when the
    approval is driven by :class:`HumanInTheLoopCapability`.

    Attributes:
        ctx: Run context of the pending call.
        call: The model's tool call part (name, raw arguments, call id).
        requests: The full deferred-approval batch emitted by pydantic-ai.
    """

    ctx: RunContext[Any]
    call: ToolCallPart
    requests: DeferredToolRequests

    @property
    def tool_name(self) -> str:
        """Name of the tool waiting for approval."""
        return self.call.tool_name

    @property
    def tool_call_id(self) -> str:
        """Unique id correlating the request with its decision."""
        return self.call.tool_call_id

    @property
    def args(self) -> dict[str, Any]:
        """Arguments sent by the model, as a dictionary."""
        return self.call.args_as_dict()

    @property
    def metadata(self) -> dict[str, Any] | None:
        """Per-call metadata attached when the call was deferred, if any."""
        return self.requests.metadata.get(self.call.tool_call_id)

    def payload(self) -> dict[str, Any]:
        """JSON-serialisable summary of the pending call, ready to emit.

        Precondition: the call arguments are JSON-serialisable.
        Postcondition: returns a new dictionary; mutating it does not affect
        the request.
        """
        return {
            "tool_name": self.tool_name,
            "tool_call_id": self.tool_call_id,
            "args": dict(self.args),
            "metadata": self.metadata,
        }


@dataclass
class HumanInTheLoopCapability(AbstractCapability[Any]):
    """Resolve deferred tool approvals inline with a ``HumanInTheLoop`` coordinator.

    Attach it to the agent (typically in ``ToToolManager(extras=[...])`` or in
    ``Agent(capabilities=[...])``) together with tools marked as requiring
    approval (``requires_approval=True`` or ``approval_required_func``). Each
    pending approval runs the HITL cycle of ``hitl``:

    ```python
    async def approval_logic(emit, event_fn, approval: ToolApprovalRequest):
        await emit("approval_request", approval.payload())
        answer = await wait_for_human_answer(approval.tool_call_id)
        if answer == "deny":
            return False
        return True

    hitl = HumanInTheLoop(emitter, approval_logic)
    ttm = ToToolManager(
        entities=[orders],
        requires_approval=True,
        extras=[HumanInTheLoopCapability(hitl)],
    )
    ```

    Args:
        hitl: Coordinator that runs the emit/wait/validate cycle.
        max_retries: HITL cycles per pending call before denying it with
            ``deny_message`` or ``"Maximum retries reached."``. Defaults to
            ``3``.
        tools: When set, only approval requests for these tool names are
            resolved. Other requests are left untouched so they can bubble up
            as ``DeferredToolRequests`` (add it to ``output_type``) or be
            handled by the next capability. ``None`` resolves every approval
            request.
        deny_message: Message returned to the model when a call is denied
            without an explicit ``ToolDenied`` message (explicit ``False`` or
            exhausted retries).

    Raises:
        TypeError: If ``hitl`` is not a :class:`HumanInTheLoop`, or ``tools``
            is a bare string.
        ValueError: If ``max_retries`` is less than 1.
    """

    hitl: HumanInTheLoop
    max_retries: int = 3
    tools: Sequence[str] | None = None
    deny_message: str | None = None
    _tool_filter: frozenset[str] | None = field(
        init=False, repr=False, default=None
    )

    def __post_init__(self) -> None:
        if not isinstance(self.hitl, HumanInTheLoop):
            raise TypeError(
                "'hitl' must be a HumanInTheLoop instance, "
                f"got '{type(self.hitl).__name__}'."
            )
        if self.max_retries < 1:
            raise ValueError("max_retries must be at least 1")
        if self.tools is not None:
            if isinstance(self.tools, (str, bytes)):
                raise TypeError("'tools' must be an iterable of tool names, not a string.")
            self._tool_filter = frozenset(self.tools)

    def _applies(self, tool_name: str) -> bool:
        """Return whether this capability should resolve ``tool_name``."""
        return self._tool_filter is None or tool_name in self._tool_filter

    async def handle_deferred_tool_calls(
        self,
        ctx: RunContext[Any],
        *,
        requests: DeferredToolRequests,
    ) -> DeferredToolResults | None:
        """Resolve approval requests inline through the HITL coordinator.

        Precondition: ``requests`` holds pending deferred calls.
        Postcondition: returns ``DeferredToolResults`` for the approval
        requests this capability handled, or ``None`` when none applied
        (external calls and filtered tools are never touched).

        Args:
            ctx: Run context of the current run.
            requests: Pending deferred tool calls emitted by pydantic-ai.

        Returns:
            Results for the handled approval requests, or ``None``.
        """
        approvals: dict[str, bool | ToolApproved | ToolDenied] = {}
        for call in requests.approvals:
            if not self._applies(call.tool_name):
                continue
            approvals[call.tool_call_id] = await self._decide(ctx, call, requests)

        if not approvals:
            return None
        return requests.build_results(approvals=approvals)

    async def _decide(
        self,
        ctx: RunContext[Any],
        call: ToolCallPart,
        requests: DeferredToolRequests,
    ) -> bool | ToolApproved | ToolDenied:
        """Run the HITL cycle for one pending call and map its decision."""
        approval = ToolApprovalRequest(ctx=ctx, call=call, requests=requests)
        decision: Any = None
        for attempt in range(self.max_retries):
            try:
                decision = await self.hitl.execute(
                    approval.payload, context={"approval": approval}
                )
                break
            except HumanInputRetry:
                if attempt == self.max_retries - 1:
                    return ToolDenied(self.deny_message or MAX_RETRIES_MESSAGE)
                continue

        parsed = parse_decision(decision)
        if parsed.approved:
            if parsed.override_args is not None:
                return ToolApproved(override_args=parsed.override_args)
            return True
        return ToolDenied(parsed.message or self.deny_message or DENIED_MESSAGE)
