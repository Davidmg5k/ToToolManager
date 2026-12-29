"""Tests for the human-in-the-loop middlewares."""

from __future__ import annotations

import asyncio

import pytest

from pydantic_ai import ToolApproved, ToolDenied

from to_tool_manager import (
    EventEmitter,
    HumanInputRetry,
    HumanInTheLoop,
    HumanInTheLoopMiddleware,
    HumanInTheLoopToolMiddleware,
    InvalidApprovalDecisionError,
)
from to_tool_manager.middleware.hitl import _build_event_func, run_hitl_dispatch


class RecordingEmitter(EventEmitter):
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    async def emit(self, event_id: str, payload: dict) -> None:
        self.events.append((event_id, payload))


def _failing_logic(times: int, counter: dict | None = None):
    """Logic that raises HumanInputRetry on the first ``times`` attempts."""
    counts = counter if counter is not None else {"n": 0}

    async def logic(emit, event_fn, *args, **kwargs):
        counts["n"] += 1
        if counts["n"] <= times:
            raise HumanInputRetry("not approved")

    return logic, counts


def _hitl(times: int, counter: dict | None = None) -> tuple[HumanInTheLoop, RecordingEmitter, dict]:
    emitter = RecordingEmitter()
    logic, counts = _failing_logic(times, counter)
    return HumanInTheLoop(emitter, logic), emitter, counts


class TestBuildEventFunc:
    def test_calls_func_with_bound_kwargs(self):
        def tool(a, b):
            return a + b

        event_fn = _build_event_func(tool, {"a": 2, "b": 3})
        assert event_fn() == 5

    def test_kwargs_are_bound_at_creation(self):
        def tool(name):
            return f"hi {name}"

        event_fn = _build_event_func(tool, {"name": "ana"})
        assert event_fn() == "hi ana"


class TestRunHitlDispatch:
    def test_passes_on_first_attempt(self):
        hitl, emitter, counts = _hitl(0)
        calls: list = []

        def tool(x):
            calls.append(x)
            return f"value={x}"

        result = asyncio.run(run_hitl_dispatch(hitl, tool, 3, x=10))

        assert result == "value=10"
        assert counts["n"] == 1
        assert calls == [10]

    def test_retries_then_succeeds(self):
        hitl, _emitter, counts = _hitl(2)
        calls: list = []

        def tool(x):
            calls.append(x)
            return x * 2

        result = asyncio.run(run_hitl_dispatch(hitl, tool, 3, x=4))

        assert result == 8
        assert counts["n"] == 3
        assert calls == [4]

    def test_exhausted_retries_return_error_string(self):
        hitl, _emitter, counts = _hitl(10)
        calls: list = []

        def tool():
            calls.append(True)
            return "never"

        result = asyncio.run(run_hitl_dispatch(hitl, tool, 3))

        assert result == "Maximum retries reached."
        assert counts["n"] == 3
        assert calls == []

    def test_max_retries_below_one_raises(self):
        hitl, _emitter, _counts = _hitl(0)
        with pytest.raises(ValueError):
            asyncio.run(run_hitl_dispatch(hitl, lambda: None, 0))

    def test_logic_can_preview_tool_through_event_fn(self):
        emitter = RecordingEmitter()
        seen: list = []

        async def logic(emit, event_fn):
            seen.append(event_fn())
            await emit("evt", {"preview": seen[-1]})

        hitl = HumanInTheLoop(emitter, logic)

        def tool(x):
            return f"preview-{x}"

        result = asyncio.run(run_hitl_dispatch(hitl, tool, 2, x=1))

        assert result == "preview-1"
        assert seen == ["preview-1"]
        assert emitter.events == [("evt", {"preview": "preview-1"})]

    def test_async_tool_is_awaited(self):
        hitl, _emitter, _counts = _hitl(0)

        async def tool(x):
            return x + 1

        result = asyncio.run(run_hitl_dispatch(hitl, tool, 2, x=1))
        assert result == 2


class TestDecisionHandling:
    def _hitl(self, decision, emitter=None) -> tuple[HumanInTheLoop, RecordingEmitter]:
        recorder = emitter or RecordingEmitter()

        async def logic(emit, event_fn, *args, **kwargs):
            return decision

        return HumanInTheLoop(recorder, logic), recorder

    def test_false_denies_and_skips_tool(self):
        hitl, _emitter = self._hitl(False)
        calls: list = []

        def tool(**kwargs):
            calls.append(kwargs)
            return "ran"

        result = asyncio.run(run_hitl_dispatch(hitl, tool, 2, x=1))
        assert result == "The tool call was denied."
        assert calls == []

    def test_tool_denied_uses_its_message(self):
        hitl, _emitter = self._hitl(ToolDenied("Not allowed here."))
        calls: list = []

        def tool(**kwargs):
            calls.append(kwargs)
            return "ran"

        result = asyncio.run(run_hitl_dispatch(hitl, tool, 2, x=1))
        assert result == "Not allowed here."
        assert calls == []

    def test_tool_approved_overrides_kwargs(self):
        hitl, _emitter = self._hitl(ToolApproved(override_args={"x": 99}))
        calls: list = []

        def tool(x, y=0):
            calls.append((x, y))
            return x + y

        result = asyncio.run(run_hitl_dispatch(hitl, tool, 2, x=1, y=2))
        assert result == 101
        assert calls == [(99, 2)]

    def test_invalid_decision_raises(self):
        hitl, _emitter = self._hitl("maybe")
        with pytest.raises(InvalidApprovalDecisionError):
            asyncio.run(run_hitl_dispatch(hitl, lambda x: x, 2, x=1))

    def test_middleware_returns_denial_message(self):
        hitl, _emitter = self._hitl(False)
        middleware = HumanInTheLoopMiddleware(hitl)
        wrapped = middleware(lambda x: x)
        assert asyncio.run(wrapped(x=1)) == "The tool call was denied."

    def test_tool_middleware_returns_denial_message(self):
        hitl, _emitter = self._hitl(ToolDenied("Nope."))
        middleware = HumanInTheLoopToolMiddleware(hitl=hitl)
        wrapped = middleware(lambda x: x)
        assert asyncio.run(wrapped(x=1)) == "Nope."


class TestHumanInTheLoopMiddleware:
    def test_rejects_invalid_max_retries(self):
        hitl, _emitter, _counts = _hitl(0)
        with pytest.raises(ValueError):
            HumanInTheLoopMiddleware(hitl, max_retries=0)

    def test_name_is_class_name(self):
        hitl, _emitter, _counts = _hitl(0)
        middleware = HumanInTheLoopMiddleware(hitl)
        assert middleware.name == "HumanInTheLoopMiddleware"

    def test_dispatch_executes_tool_after_approval(self):
        hitl, emitter, _counts = _hitl(0)
        middleware = HumanInTheLoopMiddleware(hitl)

        wrapped = middleware(lambda x: x + 1)
        result = asyncio.run(wrapped(x=1))

        assert result == 2
        assert emitter.events == []

    def test_dispatch_returns_error_when_retries_exhausted(self):
        hitl, _emitter, _counts = _hitl(5)
        middleware = HumanInTheLoopMiddleware(hitl, max_retries=2)

        wrapped = middleware(lambda: "never-run")
        result = asyncio.run(wrapped())

        assert result == "Maximum retries reached."


class TestHumanInTheLoopToolMiddleware:
    def test_include_accepts_positional_argument(self):
        hitl, _emitter, _counts = _hitl(0)
        middleware = HumanInTheLoopToolMiddleware(["create"], hitl=hitl)
        assert middleware.include == frozenset({"create"})
        assert middleware.is_allowed("create") is True
        assert middleware.is_allowed("delete") is False

    def test_exclude_filter(self):
        hitl, _emitter, _counts = _hitl(0)
        middleware = HumanInTheLoopToolMiddleware(exclude=["delete"], hitl=hitl)
        assert middleware.is_allowed("delete") is False
        assert middleware.is_allowed("create") is True

    def test_rejects_invalid_max_retries(self):
        hitl, _emitter, _counts = _hitl(0)
        with pytest.raises(ValueError):
            HumanInTheLoopToolMiddleware(hitl=hitl, max_retries=0)

    def test_dispatch_executes_tool_after_approval(self):
        hitl, emitter, _counts = _hitl(0)
        middleware = HumanInTheLoopToolMiddleware(hitl=hitl)

        wrapped = middleware(lambda x: x * 3)
        result = asyncio.run(wrapped(x=3))

        assert result == 9
        assert emitter.events == []

    def test_dispatch_exhausted_returns_error_string(self):
        hitl, _emitter, _counts = _hitl(5)
        middleware = HumanInTheLoopToolMiddleware(hitl=hitl, max_retries=2)

        wrapped = middleware(lambda: "never-run")
        assert asyncio.run(wrapped()) == "Maximum retries reached."
