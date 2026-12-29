"""Tests for the base Middleware class."""

from __future__ import annotations

import asyncio
import inspect

import pytest

from to_tool_manager import Middleware
from tests.conftest import ConcreteToolMiddleware


class Recorder(Middleware):
    """Middleware that records calls in a log list."""

    def __init__(self, log: list) -> None:
        self.log = log

    async def dispatch(self, func, /, *args, **kw):
        self.log.append(("in", args, kw))
        result = await func(*args, **kw)
        self.log.append(("out", result))
        return result


class TestMiddlewareBasics:
    def test_is_abstract(self):
        with pytest.raises(TypeError):
            Middleware()  # type: ignore[abstract]

    def test_name_defaults_to_class_name(self):
        middleware = ConcreteToolMiddleware()
        assert middleware.name == "ConcreteToolMiddleware"

    def test_name_from_subclass(self):
        class MyFilter(ConcreteToolMiddleware):
            pass

        assert MyFilter().name == "MyFilter"

    def test_explicit_middleware_name_is_kept(self):
        class Renamed(Middleware):
            _middleware_name = "custom-name"

            async def dispatch(self, func, /, *args, **kw):
                return await func(*args, **kw)

        assert Renamed().name == "custom-name"

    def test_call_returns_callable(self):
        middleware = ConcreteToolMiddleware()
        wrapped = middleware(lambda: "value")
        assert callable(wrapped)

    def test_wraps_sync_function_and_awaits_result(self):
        middleware = ConcreteToolMiddleware()

        async def run():
            return await middleware(lambda a, b: a + b)(1, 2)

        assert asyncio.run(run()) == 3

    def test_wraps_async_function(self):
        middleware = ConcreteToolMiddleware()

        async def target(a, b):
            return a * b

        async def run():
            return await middleware(target)(3, 4)

        assert asyncio.run(run()) == 12

    def test_dispatch_receives_args_and_kwargs(self):
        log: list = []
        middleware = Recorder(log)

        async def target(x, y=0):
            return x + y

        result = asyncio.run(middleware(target)(1, y=2))

        assert result == 3
        assert log[0] == ("in", (1,), {"y": 2})
        assert log[1] == ("out", 3)

    def test_dispatch_can_transform_result(self):
        class Doubler(Middleware):
            async def dispatch(self, func, /, *args, **kw):
                return (await func(*args, **kw)) * 2

        assert asyncio.run(Doubler()(lambda x: x)(5)) == 10

    def test_dispatch_can_short_circuit(self):
        calls: list = []

        class Blocker(Middleware):
            async def dispatch(self, func, /, *args, **kw):
                return "blocked"

        async def target():
            calls.append(True)
            return "ran"

        assert asyncio.run(Blocker()(target)()) == "blocked"
        assert calls == []

    def test_sync_dispatch_is_supported(self):
        class SyncDispatch(Middleware):
            def dispatch(self, func, /, *args, **kw):
                return "direct-result"

        async def target():
            return "ran"

        assert asyncio.run(SyncDispatch()(target)()) == "direct-result"

    def test_preserves_function_metadata_and_signature(self):
        class Docs(Middleware):
            async def dispatch(self, func, /, *args, **kw):
                return await func(*args, **kw)

        def target(a: int, b: str = "x") -> bool:
            """Target docstring."""
            return True

        wrapped = Docs()(target)

        assert wrapped.__name__ == "target"
        assert wrapped.__doc__ == "Target docstring."
        sig = inspect.signature(wrapped)
        assert list(sig.parameters) == ["a", "b"]
        assert sig.parameters["b"].default == "x"

    def test_tool_with_parameter_named_func_is_supported(self):
        """dispatch's first parameter is positional-only, so tools may use 'func'."""
        middleware = ConcreteToolMiddleware()

        def target(func: str) -> str:
            return f"got {func}"

        assert asyncio.run(middleware(target)(func="name")) == "got name"


class TestCallFunc:
    def test_awaits_sync_callable(self):
        result = asyncio.run(Middleware.call_func(lambda a, b=0: a + b, 1, b=2))
        assert result == 3

    def test_awaits_async_callable(self):
        async def target(x):
            return x * 2

        assert asyncio.run(Middleware.call_func(target, 5)) == 10
