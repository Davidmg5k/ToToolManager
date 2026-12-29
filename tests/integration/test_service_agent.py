"""End-to-end Agent runs with class-based Service capabilities (offline models)."""

from __future__ import annotations

from pydantic_ai import ModelRetry, RunContext
from pydantic_ai.capabilities import Hooks

from tests.conftest import run_single_tool
from to_tool_manager import Service


class UserService:
    def __init__(self) -> None:
        self.users: dict[str, str] = {}

    def create(self, name: str) -> str:
        """Create a user."""
        self.users[name] = name
        return f"Created {name}"

    def explode(self) -> str:
        """Always fails."""
        raise ValueError("boom")


class TestServiceAgent:
    async def test_service_tool_executes_with_owned_instance(self):
        service = Service(
            name="users",
            service=UserService,
            instructions="User management",
        )

        output = await run_single_tool(
            "create",
            {"name": "ana"},
            [service.build_as_capability()],
        )

        assert "Created ana" in output
        assert service.instance.users == {"ana": "ana"}

    async def test_service_method_error_is_reported_as_tool_output(self):
        service = Service(
            name="users",
            service=UserService,
            instructions="User management",
        )

        output = await run_single_tool(
            "explode",
            {},
            [service.build_as_capability()],
        )

        assert "Error in users.explode: ValueError: boom" in output

    async def test_deferred_capability_requires_loading(self):
        service = Service(
            name="users",
            service=UserService,
            instructions="User management",
            defer_loading=True,
        )

        output = await run_single_tool(
            "create",
            {"name": "ana"},
            [service.build_as_capability()],
        )

        assert "not available yet" in output
        assert service.instance.users == {}

    async def test_service_capability_composes_with_hooks(self):
        service = Service(
            name="users",
            service=UserService,
            instructions="User management",
        )

        hooks = Hooks()

        @hooks.on.before_tool_execute(tools=["create"])
        async def block(ctx: RunContext, *, call, tool_def, args):
            raise ModelRetry("blocked by policy")

        output = await run_single_tool(
            "create",
            {"name": "ana"},
            [service.build_as_capability(), hooks],
        )

        assert "blocked by policy" in output
        assert service.instance.users == {}
