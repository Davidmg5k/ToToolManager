"""Tests for make_tool and signature/schema preservation."""

from __future__ import annotations

import asyncio
import inspect

import pytest
from pydantic import BaseModel
from pydantic_ai.tools import Tool

from to_tool_manager.core.shared.discover import discover_methods
from to_tool_manager.core.shared.tool_factory import make_tool


class Payload(BaseModel):
    name: str
    count: int = 1


class MathService:
    """Service used to exercise make_tool."""

    def add(self, a: int, b: int = 2) -> int:
        """Add two numbers."""
        return a + b

    async def echo(self, value: str) -> str:
        """Echo a value."""
        return value

    def fail(self, reason: str) -> str:
        """Always fails."""
        raise ValueError(reason)

    async def fail_async(self) -> str:
        """Always fails asynchronously."""
        raise RuntimeError("async boom")


class FutureService:
    """With future annotations, hints are strings until resolved."""

    def handle(self, payload: Payload) -> str:
        """Handle a payload."""
        return payload.name


class CtxCollisionService:
    """Service with a parameter named 'ctx'."""

    def go(self, ctx: int) -> int:
        """Return the received value."""
        return ctx


def _build(service_class: type):
    instance = service_class()
    metas = {m.name: m for m in discover_methods(service_class)}
    return instance, metas


class TestMakeToolExecution:
    def test_sync_method(self):
        instance, metas = _build(MathService)
        wrapper = make_tool("math", metas["add"], instance)
        assert wrapper(a=1, b=3) == 4

    def test_sync_method_defaults(self):
        instance, metas = _build(MathService)
        wrapper = make_tool("math", metas["add"], instance)
        assert wrapper(a=5) == 7

    def test_async_method(self):
        instance, metas = _build(MathService)
        wrapper = make_tool("math", metas["echo"], instance)
        assert asyncio.run(wrapper(value="hi")) == "hi"

    def test_sync_error_becomes_error_string(self):
        instance, metas = _build(MathService)
        wrapper = make_tool("math", metas["fail"], instance)
        result = wrapper(reason="boom")
        assert result == "Error in math.fail: ValueError: boom"

    def test_async_error_becomes_error_string(self):
        instance, metas = _build(MathService)
        wrapper = make_tool("math", metas["fail_async"], instance)
        result = asyncio.run(wrapper())
        assert result == "Error in math.fail_async: RuntimeError: async boom"

    def test_ctx_named_parameter_does_not_collide(self):
        instance, metas = _build(CtxCollisionService)
        wrapper = make_tool("ctxsvc", metas["go"], instance)
        assert wrapper(ctx=9) == 9


class TestMakeToolMetadata:
    def test_name_qualname_module_and_doc(self):
        instance, metas = _build(MathService)
        wrapper = make_tool("math", metas["add"], instance)
        assert wrapper.__name__ == "add"
        assert wrapper.__qualname__ == "math.add"
        assert wrapper.__module__ == __name__
        assert wrapper.__doc__ == "Add two numbers."

    def test_signature_exposes_real_parameters(self):
        instance, metas = _build(MathService)
        wrapper = make_tool("math", metas["add"], instance)
        sig = inspect.signature(wrapper)
        assert list(sig.parameters) == ["a", "b"]
        assert sig.parameters["a"].kind is inspect.Parameter.KEYWORD_ONLY
        assert sig.parameters["b"].default == 2
        assert sig.return_annotation is int

    def test_tool_schema_generated_from_method_signature(self):
        instance, metas = _build(MathService)
        tool = Tool(make_tool("math", metas["add"], instance))
        assert tool.name == "add"
        assert tool.description == "Add two numbers."
        schema = tool.function_schema.json_schema
        assert set(schema["properties"]) == {"a", "b"}
        assert schema["required"] == ["a"]
        assert schema["properties"]["a"]["type"] == "integer"
        assert schema["properties"]["b"]["default"] == 2

    def test_string_annotations_from_future_import_are_resolved(self):
        instance, metas = _build(FutureService)
        tool = Tool(make_tool("future", metas["handle"], instance))
        schema = tool.function_schema.json_schema
        # pydantic-ai inlines a single BaseModel parameter; the schema must be
        # derived from Payload, which only happens if the string annotation
        # 'Payload' was resolved in the user's module globals.
        assert schema["title"] == "Payload"
        assert schema["properties"]["name"]["type"] == "string"
        assert schema["required"] == ["name"]

    def test_async_tool_schema_marks_tool_as_async(self):
        instance, metas = _build(MathService)
        tool = Tool(make_tool("math", metas["echo"], instance))
        assert tool.function_schema.is_async is True

    def test_sync_tool_schema_marks_tool_as_sync(self):
        instance, metas = _build(MathService)
        tool = Tool(make_tool("math", metas["add"], instance))
        assert tool.function_schema.is_async is False

    def test_method_modifying_instance_state(self):
        class Counter:
            def __init__(self) -> None:
                self.value = 0

            def inc(self, by: int = 1) -> int:
                """Increment."""
                self.value += by
                return self.value

        instance = Counter()
        meta = discover_methods(Counter)[0]
        wrapper = make_tool("counter", meta, instance)
        assert wrapper(by=2) == 2
        assert wrapper(by=3) == 5
        assert instance.value == 5
