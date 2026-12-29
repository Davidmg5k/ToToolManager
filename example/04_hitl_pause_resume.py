"""04 - Human-in-the-loop with pydantic-ai's pause / resume flow.

Mark tools with ``requires_approval=True`` (or an ``approval_required_func``
predicate). Without a handler the agent run **pauses** and finishes with a
``DeferredToolRequests`` output. You inspect the pending calls, ask a human,
build ``DeferredToolResults`` and resume the run with
``deferred_tool_results=...`` and the previous message history.

Run from the repository root::

    python example/04_hitl_pause_resume.py
"""

from __future__ import annotations

import asyncio

from _support import banner, resolve_model
from pydantic_ai import (
    Agent,
    DeferredToolRequests,
    DeferredToolResults,
    RunContext,
    ToolApproved,
    ToolDenied,
)
from pydantic_ai.tools import ToolDefinition

from to_tool_manager import ToToolManager


class Cuenta:
    def __init__(self, saldo: float = 1000.0) -> None:
        self.saldo = saldo

    def transferir(self, destino: str, monto: float) -> str:
        """Transfiere un monto de la cuenta a un destino."""
        self.saldo -= monto
        return f"transferidos {monto} a {destino}; saldo restante {self.saldo}"

    def consultar_saldo(self) -> float:
        """Consulta el saldo actual."""
        return self.saldo


async def _pause(cuenta: Cuenta, calls: list[tuple[str, dict]]) -> tuple[Agent, DeferredToolRequests, list, list]:
    agent = Agent(
        resolve_model(calls),
        capabilities=[ToToolManager(entities=[cuenta], requires_approval=True)],
        output_type=[str, DeferredToolRequests],
    )
    result = await agent.run("Transfiere 200 a Ana.")
    assert isinstance(result.output, DeferredToolRequests), result.output
    return agent, result.output, result.all_messages(), calls


async def main() -> None:
    banner("1. Run pauses with DeferredToolRequests")
    cuenta = Cuenta()
    agent, pending, history, calls = await _pause(
        cuenta, [("transferir", {"destino": "Ana", "monto": 200})]
    )
    for request in pending.approvals:
        print("pending approval:", request.tool_name, request.args_as_dict(), request.tool_call_id)
    print("balance while paused:", cuenta.saldo)

    banner("2. Human approves: resume with DeferredToolResults")
    results: DeferredToolResults = pending.build_results(
        approvals={pending.approvals[0].tool_call_id: True}
    )
    resumed = await agent.run("go", message_history=history, deferred_tool_results=results)
    print("output:", resumed.output)
    print("balance after approval:", cuenta.saldo)

    banner("3. Human approves with modified arguments (ToolApproved)")
    cuenta = Cuenta()
    agent, pending, history, calls = await _pause(
        cuenta, [("transferir", {"destino": "Ana", "monto": 200})]
    )
    results = pending.build_results(
        approvals={
            pending.approvals[0].tool_call_id: ToolApproved(
                override_args={"destino": "Ana", "monto": 50}
            )
        }
    )
    resumed = await agent.run("go", message_history=history, deferred_tool_results=results)
    print("output:", resumed.output)
    print("balance after override:", cuenta.saldo)

    banner("4. Human denies (tool returns the denial message to the model)")
    cuenta = Cuenta()
    agent, pending, history, calls = await _pause(
        cuenta, [("transferir", {"destino": "Ana", "monto": 200})]
    )
    results = pending.build_results(
        approvals={
            pending.approvals[0].tool_call_id: ToolDenied("Transferencia rechazada por el humano.")
        }
    )
    resumed = await agent.run("go", message_history=history, deferred_tool_results=results)
    print("output:", resumed.output)
    print("balance after denial:", cuenta.saldo)

    banner("5. Selective approval with approval_required_func")
    # Only transfers above 100 require approval; small transfers run directly.
    def needs_approval(ctx: RunContext, tool_def: ToolDefinition, args: dict) -> bool:
        return tool_def.name == "transferir" and args["monto"] > 100

    cuenta = Cuenta()
    ttm = ToToolManager(entities=[cuenta], approval_required_func=needs_approval)

    small = Agent(
        resolve_model([("transferir", {"destino": "Luis", "monto": 20})]),
        capabilities=[ttm],
        output_type=[str, DeferredToolRequests],
    )
    small_result = await small.run("Transfiere 20 a Luis.")
    print("small transfer output type:", type(small_result.output).__name__)
    print("output:", small_result.output)

    big = Agent(
        resolve_model([("transferir", {"destino": "Luis", "monto": 500})]),
        capabilities=[ttm],
        output_type=[str, DeferredToolRequests],
    )
    big_result = await big.run("Transfiere 500 a Luis.")
    print("big transfer output type:", type(big_result.output).__name__)
    assert isinstance(big_result.output, DeferredToolRequests)
    print("pending:", [call.tool_name for call in big_result.output.approvals])


if __name__ == "__main__":
    asyncio.run(main())
