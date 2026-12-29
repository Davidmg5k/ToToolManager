"""02 - Classes with dependencies (Service) as agent tools.

A ``Service`` declares a class whose public methods become tools. The class is
instantiated with your arguments and the resulting capability owns the live
instance (also exposed as ``service.instance``). Methods may be sync or async.

Run from the repository root::

    python example/02_service.py
"""

from __future__ import annotations

import asyncio

from _support import banner, resolve_model
from pydantic_ai import Agent

from to_tool_manager import Middleware, Service


class UserService:
    def __init__(self, tenant: str) -> None:
        self.tenant = tenant
        self.users: dict[str, str] = {}

    def create(self, name: str) -> str:
        """Create a user in the current tenant."""
        self.users[name] = self.tenant
        return f"Created {name} in {self.tenant}"

    async def fetch(self, name: str) -> str:
        """Fetch a user by name (async method)."""
        return f"{name} belongs to {self.users[name]}" if name in self.users else "missing"

    def list(self) -> list[str]:
        """List the users of the current tenant."""
        return sorted(self.users)

    def explode(self) -> str:
        """Always raise: service exceptions become error strings for the model."""
        raise ValueError("boom")


class PrintCalls(Middleware):
    """Decorator-style middleware: runs around every wrapped tool call."""

    async def dispatch(self, func, /, *args, **kw):
        # Tool arguments arrive as keyword arguments.
        print(f"  [middleware] call {kw}")
        result = await func(*args, **kw)
        print(f"  [middleware] result {result!r}")
        return result


async def main() -> None:
    service = Service(
        name="users",  # capability id
        service=UserService,
        instructions="User management for the current tenant.",
        middleware=[PrintCalls()],
        args=("acme",),  # forwarded to UserService.__init__
    )

    agent = Agent(
        resolve_model(
            [
                ("create", {"name": "ana"}),
                ("fetch", {"name": "ana"}),
                ("list", {}),
                ("explode", {}),
            ]
        ),
        capabilities=[service.build_as_capability()],
    )

    banner("Agent calling service methods")
    result = await agent.run("Crea a ana, consulta su estado y lista los usuarios.")
    print("output:", result.output)
    print("users:", service.instance.users)

    banner("Service errors become tool strings")
    # ``explode`` raises ValueError; the wrapper returns
    # "Error in users.explode: ValueError: boom" so the model can recover.
    print("last chunk of output above contains the error string")


if __name__ == "__main__":
    asyncio.run(main())
