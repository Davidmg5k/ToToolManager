"""Tests for the class-based Service declaration."""

from __future__ import annotations

import asyncio

import pytest

from pydantic_ai.toolsets import ApprovalRequiredToolset

from to_tool_manager import (
    ConfigurationError,
    InvalidMiddlewareError,
    Middleware,
    SelfDisableMiddlewareError,
    Service,
    ToolMiddleware,
)


class UserService:
    """Service under test."""

    def __init__(self, prefix: str = "") -> None:
        self.prefix = prefix
        self.users: dict[str, str] = {}

    def create(self, name: str) -> str:
        """Create a user."""
        self.users[name] = self.prefix + name
        return f"Created {name}"

    def delete(self, name: str) -> str:
        """Delete a user."""
        self.users.pop(name, None)
        return f"Deleted {name}"

    def list(self) -> list[str]:
        """List users."""
        return sorted(self.users)

    async def fetch(self, name: str) -> str:
        """Fetch a user asynchronously."""
        return self.users.get(name, "missing")


class TagA(Middleware):
    def __init__(self, log: list[str]) -> None:
        self.log = log

    async def dispatch(self, func, /, *args, **kw):
        self.log.append("enter-A")
        result = await func(*args, **kw)
        self.log.append("exit-A")
        return result


class TagB(Middleware):
    def __init__(self, log: list[str]) -> None:
        self.log = log

    async def dispatch(self, func, /, *args, **kw):
        self.log.append("enter-B")
        result = await func(*args, **kw)
        self.log.append("exit-B")
        return result


class TagC(Middleware):
    def __init__(self, log: list[str]) -> None:
        self.log = log

    async def dispatch(self, func, /, *args, **kw):
        self.log.append("enter-C")
        result = await func(*args, **kw)
        self.log.append("exit-C")
        return result


class OnlyCreate(ToolMiddleware):
    def __init__(self, log: list[str]) -> None:
        super().__init__(include=["create"])
        self.log = log

    async def dispatch(self, func, /, *args, **kw):
        self.log.append("enter-only-create")
        result = await func(*args, **kw)
        self.log.append("exit-only-create")
        return result


def _make_service(**overrides) -> Service:
    params = dict(
        name="users",
        service=UserService,
        instructions="User management",
    )
    params.update(overrides)
    return Service(**params)


def _tool_names(capability) -> list[str]:
    return [tool.name for tool in capability.tools]


class TestServiceValidation:
    def test_rejects_non_middleware_instance(self):
        with pytest.raises(InvalidMiddlewareError) as exc_info:
            _make_service(middleware=["not-a-middleware"])
        assert exc_info.value.got_type == "str"
        assert "Expected a Middleware instance" in str(exc_info.value)

    def test_rejects_non_middleware_list_type(self):
        with pytest.raises(InvalidMiddlewareError):
            _make_service(middleware=[42])

    def test_self_disable_raises(self):
        with pytest.raises(SelfDisableMiddlewareError) as exc_info:
            _make_service(
                middleware=[TagA([])],
                disable_middlewares=("TagA",),
            )
        assert exc_info.value.middleware_name == "TagA"

    def test_self_disable_checks_explicit_name(self):
        class Renamed(TagA):
            _middleware_name = "audit"

        with pytest.raises(SelfDisableMiddlewareError) as exc_info:
            _make_service(
                middleware=[Renamed([])],
                disable_middlewares=("audit",),
            )
        assert exc_info.value.middleware_name == "audit"

    def test_middleware_none_is_allowed(self):
        service = _make_service(middleware=None)
        assert service.middleware is None

    def test_disable_middlewares_defaults_to_empty_tuple(self):
        service = _make_service()
        assert service.disable_middlewares == ()


class TestServiceAddMiddleware:
    def test_appends_middleware(self):
        log: list[str] = []
        service = _make_service()
        service.add_middleware(TagA(log))
        assert [mw.name for mw in service.middleware] == ["TagA"]

    def test_creates_list_when_none(self):
        service = _make_service(middleware=None)
        service.add_middleware(TagA([]))
        assert service.middleware is not None
        assert len(service.middleware) == 1

    def test_rejects_invalid_type(self):
        service = _make_service()
        with pytest.raises(InvalidMiddlewareError):
            service.add_middleware("nope")  # type: ignore[arg-type]

    def test_rejects_self_disabled_name(self):
        service = _make_service(disable_middlewares=("TagA",))
        with pytest.raises(SelfDisableMiddlewareError):
            service.add_middleware(TagA([]))


class TestServiceBuildAsCapability:
    def test_capability_metadata(self):
        capability = _make_service().build_as_capability()
        assert capability.id == "users"
        assert capability.get_instructions() == ["User management"]
        assert capability.defer_loading is False

    def test_defer_loading_can_be_enabled(self):
        capability = _make_service(defer_loading=True).build_as_capability()
        assert capability.defer_loading is True

    def test_instructions_are_optional(self):
        service = Service(name="users", service=UserService)
        capability = service.build_as_capability()
        assert capability.get_instructions() is None

    def test_exposes_one_tool_per_public_method(self):
        capability = _make_service().build_as_capability()
        assert sorted(_tool_names(capability)) == ["create", "delete", "fetch", "list"]

    def test_include_filters_methods(self):
        capability = _make_service(include=["create", "list"]).build_as_capability()
        assert sorted(_tool_names(capability)) == ["create", "list"]

    def test_include_accepts_include_wrapper(self):
        from to_tool_manager import Include

        capability = _make_service(include=Include(["create"])).build_as_capability()
        assert _tool_names(capability) == ["create"]

    def test_exclude_filters_methods(self):
        capability = _make_service(exclude=["delete"]).build_as_capability()
        assert sorted(_tool_names(capability)) == ["create", "fetch", "list"]

    def test_exclude_accepts_exclude_wrapper(self):
        from to_tool_manager import Exclude

        capability = _make_service(exclude=Exclude(["delete"])).build_as_capability()
        assert "delete" not in _tool_names(capability)

    def test_include_then_exclude(self):
        capability = _make_service(
            include=["create", "delete"], exclude=["delete"]
        ).build_as_capability()
        assert _tool_names(capability) == ["create"]

    def test_no_allowed_methods_yields_no_tools(self):
        capability = _make_service(include=["does_not_exist"]).build_as_capability()
        assert capability.tools == []

    def test_outer_middleware_must_be_valid(self):
        service = _make_service()
        with pytest.raises(InvalidMiddlewareError):
            service.build_as_capability(middleware=["bad"])  # type: ignore[list-item]

    def test_plain_middleware_wraps_all_methods(self):
        log: list[str] = []
        service = _make_service(middleware=[TagA(log)])
        capability = service.build_as_capability()
        tools = {tool.name: tool for tool in capability.tools}
        result = asyncio.run(tools["create"].function(name="ana"))
        assert result == "Created ana"
        assert log == ["enter-A", "exit-A"]

    def test_tool_middleware_applies_only_to_allowed_methods(self):
        log: list[str] = []
        service = _make_service(middleware=[OnlyCreate(log)])
        capability = service.build_as_capability()
        tools = {tool.name: tool for tool in capability.tools}

        asyncio.run(tools["create"].function(name="ana"))
        assert log == ["enter-only-create", "exit-only-create"]

        log.clear()
        # 'list' is not allowed: no async wrapper is added, so it stays sync.
        result = tools["list"].function()
        assert result == ["ana"]
        assert log == []

    def test_middleware_ordering_last_in_list_is_outermost(self):
        log: list[str] = []
        own = [TagA(log), TagB(log)]
        outer = [TagC(log)]
        service = _make_service(middleware=own)
        capability = service.build_as_capability(middleware=outer)
        tools = {tool.name: tool for tool in capability.tools}

        asyncio.run(tools["create"].function(name="ana"))

        assert log == [
            "enter-C",
            "enter-B",
            "enter-A",
            "exit-A",
            "exit-B",
            "exit-C",
        ]

    def test_outer_middleware_runs_after_service_middleware(self):
        log: list[str] = []
        service = _make_service(middleware=[TagA(log)])
        capability = service.build_as_capability(middleware=[TagB(log)])
        tool = {t.name: t for t in capability.tools}["create"]
        asyncio.run(tool.function(name="x"))
        assert log == ["enter-B", "enter-A", "exit-A", "exit-B"]

    def test_disabled_outer_middleware_is_skipped(self):
        log: list[str] = []
        service = _make_service(
            middleware=[TagA(log)],
            disable_middlewares=("TagC",),
        )
        capability = service.build_as_capability(middleware=[TagC(log)])
        tool = {t.name: t for t in capability.tools}["create"]
        asyncio.run(tool.function(name="x"))
        assert log == ["enter-A", "exit-A"]

    def test_disabled_name_does_not_disable_other_middlewares(self):
        log: list[str] = []
        service = _make_service(
            middleware=[TagA(log)],
            disable_middlewares=("TagC",),
        )
        capability = service.build_as_capability(middleware=[TagB(log), TagC(log)])
        tool = {t.name: t for t in capability.tools}["create"]
        asyncio.run(tool.function(name="x"))
        assert log == ["enter-B", "enter-A", "exit-A", "exit-B"]

    def test_async_service_method_executes(self):
        service = _make_service()
        capability = service.build_as_capability()
        tool = {t.name: t for t in capability.tools}["fetch"]
        assert asyncio.run(tool.function(name="nobody")) == "missing"

    def test_tool_operates_on_owned_instance(self):
        service = _make_service()
        capability = service.build_as_capability()
        tools = {t.name: t for t in capability.tools}

        tools["create"].function(name="ana")
        assert tools["list"].function() == ["ana"]
        assert service.instance.users == {"ana": "ana"}

    def test_method_exception_becomes_error_string(self):
        class FailingService:
            def explode(self, reason: str) -> str:
                """Explode."""
                raise ValueError(reason)

        service = Service(name="fail", service=FailingService, instructions="Fails")
        capability = service.build_as_capability()
        tool = capability.tools[0]
        assert tool.function(reason="boom") == "Error in fail.explode: ValueError: boom"


class TestServiceInstance:
    def test_instance_created_from_class_with_args(self):
        service = _make_service(args=("pre-",))
        assert isinstance(service.instance, UserService)
        assert service.instance.prefix == "pre-"

    def test_keyword_arguments_forwarded(self):
        service = _make_service(kwargs={"prefix": "kw-"})
        assert service.instance.prefix == "kw-"

    def test_class_instance_is_created_once_and_reused(self):
        service = _make_service()
        first = service.instance
        assert service.instance is first
        service.build_as_capability()
        assert service.instance is first

    def test_ready_instance_is_used_as_is(self):
        instance = UserService(prefix="ready-")
        service = _make_service(service=instance)
        assert service.instance is instance

    def test_tool_uses_ready_instance(self):
        instance = UserService(prefix="ready-")
        service = _make_service(service=instance)
        tool = {t.name: t for t in service.build_as_capability().tools}["create"]
        assert tool.function(name="ana") == "Created ana"
        assert instance.users == {"ana": "ready-ana"}

    def test_args_with_ready_instance_raises(self):
        with pytest.raises(ConfigurationError) as exc_info:
            _make_service(service=UserService(), args=("x",))
        assert "only valid when 'service' is a class" in str(exc_info.value)

    def test_kwargs_with_ready_instance_raises(self):
        with pytest.raises(ConfigurationError):
            _make_service(service=UserService(), kwargs={"prefix": "x"})


class TestServiceApproval:
    def test_requires_approval_marks_tools(self):
        service = _make_service(requires_approval=True)
        capability = service.build_as_capability()
        assert all(tool.requires_approval for tool in capability.tools)
        assert capability.toolsets == ()

    def test_default_does_not_require_approval(self):
        service = _make_service()
        capability = service.build_as_capability()
        assert all(not tool.requires_approval for tool in capability.tools)

    def test_approval_required_func_wraps_toolset(self):
        def predicate(ctx, tool_def, args):
            return tool_def.name == "create"

        service = _make_service(approval_required_func=predicate)
        capability = service.build_as_capability()
        assert capability.tools == ()
        assert len(capability.toolsets) == 1
        wrapped = capability.toolsets[0]
        assert isinstance(wrapped, ApprovalRequiredToolset)
        assert wrapped.approval_required_func is predicate
        assert wrapped.wrapped.id == "users"
        assert set(wrapped.wrapped.tools) == {"create", "delete", "list", "fetch"}

    def test_approval_required_func_with_requires_approval(self):
        service = _make_service(
            requires_approval=True,
            approval_required_func=lambda ctx, tool_def, args: True,
        )
        capability = service.build_as_capability()
        wrapped = capability.toolsets[0]
        assert isinstance(wrapped, ApprovalRequiredToolset)
        assert all(tool.requires_approval for tool in wrapped.wrapped.tools.values())

    def test_approval_required_func_respects_filters(self):
        service = _make_service(
            include=["create"],
            approval_required_func=lambda ctx, tool_def, args: True,
        )
        capability = service.build_as_capability()
        wrapped = capability.toolsets[0]
        assert isinstance(wrapped, ApprovalRequiredToolset)
        assert list(wrapped.wrapped.tools) == ["create"]

    def test_invalid_approval_required_func_raises(self):
        with pytest.raises(ConfigurationError) as exc_info:
            _make_service(approval_required_func="nope")
        assert "approval_required_func" in str(exc_info.value)

    def test_defer_loading_preserved_with_predicate(self):
        service = _make_service(
            defer_loading=True,
            approval_required_func=lambda ctx, tool_def, args: True,
        )
        capability = service.build_as_capability()
        assert capability.defer_loading is True
