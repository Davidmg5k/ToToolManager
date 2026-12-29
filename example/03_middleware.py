"""03 - Middleware: ordering, filters and disable_middlewares.

Middlewares are decorator-style wrappers applied when the capability is built:

- entity/service middleware is applied first (innermost);
- capability-level / outer middleware is applied last (outermost);
- within a list, the **last middleware is the outermost** and runs first;
- ``ToolMiddleware`` only wraps the methods allowed by ``include``/``exclude``.

Run from the repository root::

    python example/03_middleware.py
"""

from __future__ import annotations

import asyncio

from _support import banner, resolve_model
from pydantic_ai import Agent

from to_tool_manager import (
    Middleware,
    Service,
    ToToolManager,
    ToolMiddleware,
)


class Audit(Middleware):
    """Logs every entered/exited tool call it wraps."""

    def __init__(self, tag: str, log: list[str]) -> None:
        self.tag = tag
        self.log = log

    async def dispatch(self, func, /, *args, **kw):
        self.log.append(f"{self.tag}:enter")
        result = await func(*args, **kw)
        self.log.append(f"{self.tag}:exit")
        return result


class Redact(ToolMiddleware):
    """ToolMiddleware that only wraps the ``include``d methods."""

    def __init__(self, log: list[str]) -> None:
        super().__init__(include=["create", "delete"])
        self.log = log

    async def dispatch(self, func, /, *args, **kw):
        self.log.append("redact:enter")
        result = await func(*args, **kw)
        self.log.append("redact:exit")
        return result


class OrderService:
    def __init__(self) -> None:
        self.orders: list[str] = []

    def create(self, item: str) -> str:
        """Create an order."""
        self.orders.append(item)
        return f"created {item}"

    def list(self) -> list[str]:
        """List orders."""
        return list(self.orders)


class Carro:
    def avanzar(self, distancia: int) -> str:
        """Avanza el carro."""
        return f"avanzado {distancia}"


async def main() -> None:
    log: list[str] = []
    service = Service(
        name="orders",
        service=OrderService,
        instructions="Order management.",
        middleware=[Audit("service", log), Redact(log)],
    )

    banner("Middleware order and filters")
    agent = Agent(
        resolve_model([("create", {"item": "book"}), ("list", {})]),
        capabilities=[service.build_as_capability(middleware=[Audit("outer", log)])],
    )
    result = await agent.run("Crea el pedido 'book' y luego lista los pedidos.")
    print("output:", result.output)
    print("log:", log)
    # ``create`` is wrapped by outer -> redact -> service.
    # ``list`` is not in ``Redact.include`` so it is wrapped by outer -> service.

    banner("disable_middlewares")
    # A service can opt out of an outer (global) middleware by its class name.
    # It cannot disable a middleware it declares itself -- that raises
    # SelfDisableMiddlewareError at construction time.
    log.clear()
    opted_out = Service(
        name="orders",
        service=OrderService,
        instructions="Order management.",
        disable_middlewares=("Audit",),
    )
    agent2 = Agent(
        resolve_model([("list", {})]),
        capabilities=[opted_out.build_as_capability(middleware=[Audit("global", log)])],
    )
    await agent2.run("Lista los pedidos.")
    print("log (service opts out of global Audit):", log)

    log.clear()
    opted_in = Service(name="orders", service=OrderService, instructions="Order management.")
    agent2b = Agent(
        resolve_model([("list", {})]),
        capabilities=[opted_in.build_as_capability(middleware=[Audit("global", log)])],
    )
    await agent2b.run("Lista los pedidos.")
    print("log (service without opt-out):", log)

    banner("Capability-level middleware on live objects")
    log.clear()
    ttm = ToToolManager(
        entities=[Carro()],
        middleware=[Audit("capability", log)],
    )
    agent3 = Agent(resolve_model([("avanzar", {"distancia": 5})]), capabilities=[ttm])
    result = await agent3.run("Avanza 5 km.")
    print("output:", result.output)
    print("log:", log)


if __name__ == "__main__":
    asyncio.run(main())
