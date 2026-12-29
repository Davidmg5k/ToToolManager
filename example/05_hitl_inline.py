"""05 - Human-in-the-loop resolved inline with HumanInTheLoopCapability.

This is the bridge between the two HITL systems:

- tools marked with ``requires_approval`` (or ``approval_required_func``) pause
  the pydantic-ai deferred-approval flow;
- ``HumanInTheLoopCapability`` implements pydantic-ai's
  ``handle_deferred_tool_calls`` hook and resolves each pending approval
  **inside the same run** using ``HumanInTheLoop`` + your ``EventEmitter``
  (emit -> wait -> validate, with retries).

Your logic receives the pending call as the ``approval`` keyword argument
(a ``ToolApprovalRequest``) and returns the decision:

- ``None`` / ``True`` -> approve
- ``False`` -> deny (default denial message)
- ``ToolApproved(override_args=...)`` -> approve with replacement arguments
- ``ToolDenied("message")`` -> deny with a custom message for the model
- raise ``HumanInputRetry`` -> validation failed, repeat (up to ``max_retries``)

Run from the repository root::

    python example/05_hitl_inline.py
"""

from __future__ import annotations

import asyncio

from _support import banner, resolve_model
from pydantic_ai import Agent, ToolApproved, ToolDenied

from to_tool_manager import (
    EventEmitter,
    HumanInTheLoop,
    HumanInTheLoopCapability,
    HumanInputRetry,
    ToToolManager,
    ToolApprovalRequest,
)


class ConsoleEmitter(EventEmitter):
    """Transport that prints every emitted event (SSE/WebSocket in production)."""

    async def emit(self, event_id: str, payload: dict) -> None:
        print(f"  [event {event_id}] {payload}")


class Cuenta:
    def __init__(self, saldo: float = 1000.0) -> None:
        self.saldo = saldo

    def transferir(self, destino: str, monto: float) -> str:
        """Transfiere un monto de la cuenta a un destino."""
        self.saldo -= monto
        return f"transferidos {monto} a {destino}; saldo restante {self.saldo}"


def scenario_logic(answers: list[object]):
    """Build HITL logic that plays back a scripted list of "human" answers."""

    async def logic(emit, event_fn, approval: ToolApprovalRequest, tenant: str):
        await emit("approval_request", {**approval.payload(), "tenant": tenant})
        answer = answers.pop(0)
        if answer == "RETRY":
            raise HumanInputRetry("invalid answer, ask again")
        return answer

    return logic


def build_agent(cuenta: Cuenta, answers: list[object], *, max_retries: int = 3) -> Agent:
    hitl = HumanInTheLoop(ConsoleEmitter(), scenario_logic(answers), tenant="acme")
    return Agent(
        resolve_model([("transferir", {"destino": "Ana", "monto": 200})]),
        capabilities=[
            ToToolManager(
                entities=[cuenta],
                requires_approval=True,
                extras=[HumanInTheLoopCapability(hitl, max_retries=max_retries)],
            )
        ],
    )


async def main() -> None:
    banner("1. Inline approval: human says yes")
    cuenta = Cuenta()
    agent = build_agent(cuenta, [True])
    result = await agent.run("Transfiere 200 a Ana.")
    print("output:", result.output)
    print("balance:", cuenta.saldo)

    banner("2. Inline approval: human retries once, then approves")
    cuenta = Cuenta()
    agent = build_agent(cuenta, ["RETRY", True])
    result = await agent.run("Transfiere 200 a Ana.")
    print("output:", result.output)
    print("balance:", cuenta.saldo)

    banner("3. Inline approval: human overrides the arguments")
    cuenta = Cuenta()
    agent = build_agent(cuenta, [ToolApproved(override_args={"destino": "Ana", "monto": 40})])
    result = await agent.run("Transfiere 200 a Ana.")
    print("output:", result.output)
    print("balance:", cuenta.saldo)

    banner("4. Inline approval: human denies with a message")
    cuenta = Cuenta()
    agent = build_agent(cuenta, [ToolDenied("Supera tu límite diario.")])
    result = await agent.run("Transfiere 200 a Ana.")
    print("output:", result.output)
    print("balance:", cuenta.saldo)

    banner("5. Retries exhausted: tool is denied instead of running")
    cuenta = Cuenta()
    agent = build_agent(cuenta, ["RETRY", "RETRY"], max_retries=2)
    result = await agent.run("Transfiere 200 a Ana.")
    print("output:", result.output)
    print("balance:", cuenta.saldo)


if __name__ == "__main__":
    asyncio.run(main())
