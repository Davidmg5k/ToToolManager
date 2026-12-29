"""Tests for the human-in-the-loop provider types."""

from __future__ import annotations

import asyncio

import pytest
from pydantic_ai import ToolApproved, ToolDenied

from to_tool_manager import (
    DENIED_MESSAGE,
    MAX_RETRIES_MESSAGE,
    ApprovalDecision,
    EventEmitter,
    HumanInputRetry,
    HumanInTheLoop,
    InvalidApprovalDecisionError,
    parse_decision,
)


class RecordingEmitter(EventEmitter):
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    async def emit(self, event_id: str, payload: dict) -> None:
        self.events.append((event_id, payload))


class TestPrimitives:
    def test_event_emitter_is_abstract(self):
        with pytest.raises(TypeError):
            EventEmitter()  # type: ignore[abstract]

    def test_emit_records_event(self):
        emitter = RecordingEmitter()
        asyncio.run(emitter.emit("e1", {"ok": True}))
        assert emitter.events == [("e1", {"ok": True})]

    def test_human_input_retry_is_exception(self):
        error = HumanInputRetry("retry")
        assert isinstance(error, Exception)
        assert str(error) == "retry"

    def test_default_messages(self):
        assert DENIED_MESSAGE == "The tool call was denied."
        assert MAX_RETRIES_MESSAGE == "Maximum retries reached."


class TestParseDecision:
    def test_none_and_true_approve(self):
        assert parse_decision(None) == ApprovalDecision(approved=True)
        assert parse_decision(True) == ApprovalDecision(approved=True)

    def test_false_denies(self):
        assert parse_decision(False) == ApprovalDecision(approved=False)

    def test_tool_approved_carries_override_args(self):
        decision = parse_decision(ToolApproved(override_args={"x": 1}))
        assert decision == ApprovalDecision(approved=True, override_args={"x": 1})

    def test_tool_denied_carries_message(self):
        decision = parse_decision(ToolDenied("nope"))
        assert decision == ApprovalDecision(approved=False, message="nope")

    def test_unknown_type_raises(self):
        with pytest.raises(InvalidApprovalDecisionError) as exc_info:
            parse_decision("yes")
        assert exc_info.value.got_type == "str"
        assert "str" in str(exc_info.value)


class TestHumanInTheLoop:
    def test_async_logic_receives_emit_and_event_fn(self):
        emitter = RecordingEmitter()
        seen: dict = {}

        async def logic(emit, event_fn, *args, **kwargs):
            await emit("evt", {"action": kwargs["action"]})
            seen["event_fn"] = event_fn()
            seen["args"] = args
            seen["kwargs"] = kwargs

        hitl = HumanInTheLoop(emitter, logic, "pos", action="delete")

        asyncio.run(hitl.execute(lambda: "tool-result"))

        assert emitter.events == [("evt", {"action": "delete"})]
        assert seen["event_fn"] == "tool-result"
        assert seen["args"] == ("pos",)
        assert seen["kwargs"] == {"action": "delete"}

    def test_sync_logic_is_supported(self):
        emitter = RecordingEmitter()
        seen: list = []

        def logic(emit, event_fn):
            seen.append(event_fn())

        hitl = HumanInTheLoop(emitter, logic)
        asyncio.run(hitl.execute(lambda: "sync-result"))

        assert seen == ["sync-result"]
        assert emitter.events == []

    def test_human_input_retry_propagates_from_logic(self):
        emitter = RecordingEmitter()

        async def logic(emit, event_fn):
            raise HumanInputRetry("invalid")

        hitl = HumanInTheLoop(emitter, logic)
        with pytest.raises(HumanInputRetry):
            asyncio.run(hitl.execute(lambda: None))

    def test_emit_is_awaitable_and_forwards_payload(self):
        emitter = RecordingEmitter()
        captured: list = []

        async def logic(emit, event_fn):
            await emit("id", {"n": 1})
            captured.append(True)

        hitl = HumanInTheLoop(emitter, logic)
        asyncio.run(hitl.execute(lambda: None))

        assert captured == [True]
        assert emitter.events == [("id", {"n": 1})]

    def test_execute_returns_logic_result(self):
        emitter = RecordingEmitter()

        async def logic(emit, event_fn):
            return "decision"

        hitl = HumanInTheLoop(emitter, logic)
        assert asyncio.run(hitl.execute(lambda: None)) == "decision"

    def test_sync_logic_result_is_returned(self):
        hitl = HumanInTheLoop(RecordingEmitter(), lambda emit, event_fn: True)
        assert asyncio.run(hitl.execute(lambda: None)) is True

    def test_context_overrides_constructor_kwargs(self):
        seen: dict = {}

        async def logic(emit, event_fn, **kwargs):
            seen.update(kwargs)

        hitl = HumanInTheLoop(RecordingEmitter(), logic, action="default", tenant="acme")
        asyncio.run(hitl.execute(lambda: None, context={"action": "override"}))

        assert seen == {"action": "override", "tenant": "acme"}

    def test_non_callable_logic_raises(self):
        with pytest.raises(TypeError) as exc_info:
            HumanInTheLoop(RecordingEmitter(), "not-callable")  # type: ignore[arg-type]
        assert "'logic' must be callable" in str(exc_info.value)
