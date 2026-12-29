"""Shared test helpers."""

from __future__ import annotations

from typing import Any

from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from to_tool_manager import ToolMiddleware


class ConcreteToolMiddleware(ToolMiddleware):
    """Concrete ToolMiddleware for testing (pass-through)."""

    async def dispatch(self, func, /, *args, **kw):
        return await func(*args, **kw)


def tool_call_model(
    tool_name: str,
    args: dict[str, Any],
    *,
    state: dict[str, Any] | None = None,
) -> FunctionModel:
    """Build a FunctionModel that calls one tool and then echoes tool results.

    The first model response calls ``tool_name(**args)``. Every later response
    returns the text of the tool-result (or retry) parts seen in the history.
    ``state["n"]`` counts model requests when ``state`` is provided.
    """
    counter = state if state is not None else {"n": 0}

    def fn(messages, info: AgentInfo) -> ModelResponse:
        counter["n"] = counter.get("n", 0) + 1
        if counter["n"] == 1:
            return ModelResponse(parts=[ToolCallPart(tool_name, args)])
        parts = [
            str(part.content)
            for message in messages
            for part in message.parts
            if part.part_kind in ("tool-return", "retry-prompt")
        ]
        return ModelResponse(parts=[TextPart(" | ".join(parts))])

    return FunctionModel(fn)


async def run_single_tool(
    tool_name: str,
    args: dict[str, Any],
    capabilities: list[Any],
) -> str:
    """Run an Agent built with ``capabilities`` that calls one tool once."""
    model = tool_call_model(tool_name, args)
    agent = Agent(model, capabilities=capabilities)
    result = await agent.run("go")
    return result.output
