"""06 - Legacy HITL middlewares (decorator-style, per-call interception).

``HumanInTheLoopMiddleware`` wraps every tool call and
``HumanInTheLoopToolMiddleware`` restricts the interception to selected
methods with ``include`` / ``exclude``. Both run the same
emit -> wait -> validate cycle through ``HumanInTheLoop`` and accept the same
decision return values (``None``/``True`` approve, ``False``/``ToolDenied``
deny, ``ToolApproved`` override arguments, ``HumanInputRetry`` retry).

The middleware path is independent of pydantic-ai's deferred approvals: it
does not need ``requires_approval`` nor ``output_type=[..., DeferredToolRequests]``.
Use ``HumanInTheLoopCapability`` (example 05) when you want approval tied to
pydantic-ai's native deferred flow; keep these middlewares when you want
per-call interception around specific methods.

Run from the repository root::

    python example/06_hitl_middleware.py
"""

from __future__ import annotations

import asyncio

from _support import banner, resolve_model
from pydantic_ai import Agent

from to_tool_manager import (
    EventEmitter,
    HumanInTheLoop,
    HumanInTheLoopMiddleware,
    HumanInTheLoopToolMiddleware,
    ToToolManager,
)


class ConsoleEmitter(EventEmitter):
    async def emit(self, event_id: str, payload: dict) -> None:
        print(f"  [event {event_id}] {payload}")


def console_logic(decision: bool):
    async def logic(emit, event_fn, action: str = "tool"):
        await emit("approval_request", {"action": action})
        return decision

    return logic


class Inventario:
    def __init__(self) -> None:
        self.items: list[str] = []

    def agregar(self, item: str) -> str:
        """Agrega un item al inventario."""
        self.items.append(item)
        return f"agregado {item}"

    def eliminar(self, item: str) -> str:
        """Elimina un item del inventario."""
        self.items.remove(item)
        return f"eliminado {item}"


async def main() -> None:
    banner("1. HumanInTheLoopToolMiddleware with include filter")
    inventario = Inventario()
    hitl = HumanInTheLoop(ConsoleEmitter(), console_logic(True), action="eliminar")
    ttm = ToToolManager(
        entities=[inventario],
        middleware=[HumanInTheLoopToolMiddleware(include=["eliminar"], hitl=hitl)],
    )
    agent = Agent(
        resolve_model(
            [
                ("agregar", {"item": "tornillo"}),
                ("eliminar", {"item": "tornillo"}),
            ]
        ),
        capabilities=[ttm],
    )
    result = await agent.run("Agrega tornillo y luego elimínalo.")
    print("output:", result.output)
    print("inventario:", inventario.items)

    banner("2. HumanInTheLoopMiddleware (every tool) with a denial")
    inventario = Inventario()
    inventario.items.append("tuerca")
    hitl = HumanInTheLoop(ConsoleEmitter(), console_logic(False))
    ttm = ToToolManager(
        entities=[inventario],
        middleware=[HumanInTheLoopMiddleware(hitl, max_retries=2)],
    )
    agent = Agent(
        resolve_model([("eliminar", {"item": "tuerca"})]),
        capabilities=[ttm],
    )
    result = await agent.run("Elimina tuerca.")
    print("output:", result.output)
    print("inventario:", inventario.items)


if __name__ == "__main__":
    asyncio.run(main())
