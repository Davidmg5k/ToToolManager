"""Tests for the HITL capability (pydantic-ai deferred approvals)."""

from __future__ import annotations

import asyncio

import pytest
from pydantic_ai import (
    DeferredToolRequests,
    DeferredToolResults,
    ToolApproved,
    ToolDenied,
)
from pydantic_ai.messages import ToolCallPart

from to_tool_manager import (
    DENIED_MESSAGE,
    MAX_RETRIES_MESSAGE,
    EventEmitter,
    HumanInputRetry,
    HumanInTheLoop,
    HumanInTheLoopCapability,
    InvalidApprovalDecisionError,
    ToolApprovalRequest,
)


class RecordingEmitter(EventEmitter):
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    async def emit(self, event_id: str, payload: dict) -> None:
        self.events.append((event_id, payload))


def _call(tool_name: str = "avanzar", args: dict | None = None, call_id: str = "c1") -> ToolCallPart:
    return ToolCallPart(tool_name, args if args is not None else {"distancia": 5}, tool_call_id=call_id)


def _requests(*approvals: ToolCallPart, calls: list[ToolCallPart] | None = None, metadata: dict | None = None) -> DeferredToolRequests:
    return DeferredToolRequests(
        approvals=list(approvals),
        calls=calls or [],
        metadata=metadata or {},
    )


def _hitl(logic, emitter: RecordingEmitter | None = None, **kwargs) -> HumanInTheLoop:
    return HumanInTheLoop(emitter or RecordingEmitter(), logic, **kwargs)


def _const(decision):
    """Build HITL logic that always returns ``decision``."""

    async def logic(emit, event_fn, approval):
        return decision

    return logic


class TestToolApprovalRequest:
    def test_properties_expose_pending_call(self):
        requests = _requests(_call("avanzar", {"distancia": 5}, "c1"))
        approval = ToolApprovalRequest(ctx=None, call=requests.approvals[0], requests=requests)  # type: ignore[arg-type]

        assert approval.tool_name == "avanzar"
        assert approval.tool_call_id == "c1"
        assert approval.args == {"distancia": 5}
        assert approval.metadata is None

    def test_payload_is_json_summary(self):
        requests = _requests(
            _call("avanzar", {"distancia": 5}, "c1"),
            metadata={"c1": {"reason": "high value"}},
        )
        approval = ToolApprovalRequest(ctx=None, call=requests.approvals[0], requests=requests)  # type: ignore[arg-type]

        assert approval.metadata == {"reason": "high value"}
        payload = approval.payload()
        assert payload == {
            "tool_name": "avanzar",
            "tool_call_id": "c1",
            "args": {"distancia": 5},
            "metadata": {"reason": "high value"},
        }
        # Payload is a fresh copy.
        payload["args"]["distancia"] = 99
        assert approval.args == {"distancia": 5}


class TestHumanInTheLoopCapabilityValidation:
    def test_rejects_non_human_in_the_loop_hitl(self):
        with pytest.raises(TypeError):
            HumanInTheLoopCapability(hitl=object())  # type: ignore[arg-type]

    def test_rejects_max_retries_below_one(self):
        hitl = _hitl(_const(None))
        with pytest.raises(ValueError):
            HumanInTheLoopCapability(hitl=hitl, max_retries=0)

    def test_rejects_tools_as_string(self):
        hitl = _hitl(_const(None))
        with pytest.raises(TypeError):
            HumanInTheLoopCapability(hitl=hitl, tools="avanzar")  # type: ignore[arg-type]


class TestHandleDeferredToolCalls:
    def _run(self, capability: HumanInTheLoopCapability, requests: DeferredToolRequests):
        return asyncio.run(capability.handle_deferred_tool_calls(None, requests=requests))  # type: ignore[arg-type]

    def test_none_when_no_pending_approvals(self):
        capability = HumanInTheLoopCapability(hitl=_hitl(_const(None)))
        assert self._run(capability, _requests()) is None

    def test_none_when_tools_filter_excludes_everything(self):
        emitter = RecordingEmitter()
        hitl = _hitl(_const(True), emitter)
        capability = HumanInTheLoopCapability(hitl=hitl, tools=["recargar"])
        assert self._run(capability, _requests(_call("avanzar"))) is None
        assert emitter.events == []

    def test_logic_receives_approval_and_event_fn_payload(self):
        seen: dict = {}

        async def logic(emit, event_fn, approval: ToolApprovalRequest):
            await emit("approval_request", approval.payload())
            seen["preview"] = event_fn()
            return None

        emitter = RecordingEmitter()
        capability = HumanInTheLoopCapability(hitl=_hitl(logic, emitter))
        results = self._run(capability, _requests(_call("avanzar", {"distancia": 5}, "c1")))

        assert isinstance(results, DeferredToolResults)
        assert results.approvals == {"c1": True}
        assert seen["preview"]["tool_name"] == "avanzar"
        assert emitter.events == [
            (
                "approval_request",
                {
                    "tool_name": "avanzar",
                    "tool_call_id": "c1",
                    "args": {"distancia": 5},
                    "metadata": None,
                },
            )
        ]

    def test_none_decision_approves(self):
        capability = HumanInTheLoopCapability(hitl=_hitl(_const(None)))
        results = self._run(capability, _requests(_call()))
        assert results is not None
        assert results.approvals == {"c1": True}

    def test_false_decision_denies_with_default_message(self):
        capability = HumanInTheLoopCapability(hitl=_hitl(_const(False)))
        results = self._run(capability, _requests(_call()))
        assert results is not None
        denied = results.approvals["c1"]
        assert isinstance(denied, ToolDenied)
        assert denied.message == DENIED_MESSAGE

    def test_false_decision_uses_capability_deny_message(self):
        capability = HumanInTheLoopCapability(
            hitl=_hitl(_const(False)),
            deny_message="Blocked by policy.",
        )
        results = self._run(capability, _requests(_call()))
        assert results is not None
        denied = results.approvals["c1"]
        assert isinstance(denied, ToolDenied)
        assert denied.message == "Blocked by policy."

    def test_tool_denied_keeps_its_message(self):
        capability = HumanInTheLoopCapability(
            hitl=_hitl(_const(ToolDenied("No eres admin."))),
            deny_message="Blocked by policy.",
        )
        results = self._run(capability, _requests(_call()))
        assert results is not None
        denied = results.approvals["c1"]
        assert isinstance(denied, ToolDenied)
        assert denied.message == "No eres admin."

    def test_tool_approved_override_args_is_forwarded(self):
        capability = HumanInTheLoopCapability(
            hitl=_hitl(_const(ToolApproved(override_args={"distancia": 2})))
        )
        results = self._run(capability, _requests(_call()))
        assert results is not None
        approved = results.approvals["c1"]
        assert isinstance(approved, ToolApproved)
        assert approved.override_args == {"distancia": 2}

    def test_tool_approved_without_override_maps_to_true(self):
        capability = HumanInTheLoopCapability(
            hitl=_hitl(_const(ToolApproved()))
        )
        results = self._run(capability, _requests(_call()))
        assert results is not None
        assert results.approvals == {"c1": True}

    def test_retry_then_approve(self):
        counts = {"n": 0}

        async def logic(emit, event_fn, approval):
            counts["n"] += 1
            if counts["n"] == 1:
                raise HumanInputRetry("invalid answer")
            return True

        capability = HumanInTheLoopCapability(hitl=_hitl(logic), max_retries=2)
        results = self._run(capability, _requests(_call()))
        assert results is not None
        assert results.approvals == {"c1": True}
        assert counts["n"] == 2

    def test_exhausted_retries_deny_with_default_message(self):
        async def logic(emit, event_fn, approval):
            raise HumanInputRetry("never valid")

        capability = HumanInTheLoopCapability(hitl=_hitl(logic), max_retries=2)
        results = self._run(capability, _requests(_call()))
        assert results is not None
        denied = results.approvals["c1"]
        assert isinstance(denied, ToolDenied)
        assert denied.message == MAX_RETRIES_MESSAGE

    def test_exhausted_retries_use_custom_deny_message(self):
        async def logic(emit, event_fn, approval):
            raise HumanInputRetry("never valid")

        capability = HumanInTheLoopCapability(
            hitl=_hitl(logic),
            max_retries=1,
            deny_message="Operator did not answer in time.",
        )
        results = self._run(capability, _requests(_call()))
        assert results is not None
        denied = results.approvals["c1"]
        assert isinstance(denied, ToolDenied)
        assert denied.message == "Operator did not answer in time."

    def test_invalid_decision_raises(self):
        capability = HumanInTheLoopCapability(hitl=_hitl(_const("maybe")))
        with pytest.raises(InvalidApprovalDecisionError):
            self._run(capability, _requests(_call()))

    def test_only_selected_tools_are_resolved(self):
        capability = HumanInTheLoopCapability(
            hitl=_hitl(_const(True)),
            tools=["avanzar"],
        )
        requests = _requests(
            _call("avanzar", {"distancia": 5}, "c1"),
            _call("recargar", {"cantidad": 2}, "c2"),
        )
        results = self._run(capability, requests)
        assert results is not None
        assert results.approvals == {"c1": True}

    def test_multiple_calls_are_all_resolved(self):
        capability = HumanInTheLoopCapability(hitl=_hitl(_const(True)))
        requests = _requests(
            _call("avanzar", {"distancia": 5}, "c1"),
            _call("recargar", {"cantidad": 2}, "c2"),
        )
        results = self._run(capability, requests)
        assert results is not None
        assert results.approvals == {"c1": True, "c2": True}

    def test_sync_logic_is_supported(self):
        seen: list[str] = []

        def logic(emit, event_fn, approval: ToolApprovalRequest):
            seen.append(approval.tool_name)
            return True

        capability = HumanInTheLoopCapability(hitl=_hitl(logic))
        results = self._run(capability, _requests(_call("avanzar")))
        assert results is not None
        assert results.approvals == {"c1": True}
        assert seen == ["avanzar"]

    def test_construction_kwargs_reach_logic(self):
        seen: list[str] = []

        async def logic(emit, event_fn, approval: ToolApprovalRequest, tenant: str):
            seen.append(tenant)
            return True

        capability = HumanInTheLoopCapability(hitl=_hitl(logic, tenant="acme"))
        results = self._run(capability, _requests(_call()))
        assert results is not None
        assert results.approvals == {"c1": True}
        assert seen == ["acme"]
