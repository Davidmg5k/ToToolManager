"""Shared helpers for the runnable ToToolManager examples.

Every example script works **offline** out of the box: when the ``TTM_MODEL``
environment variable is not set, a scripted ``FunctionModel`` reproduces the
model's tool calls so you can watch the library work without API keys. Set
``TTM_MODEL`` to any pydantic-ai model string (for example
``groq:openai/gpt-oss-120b`` or ``openai:gpt-4o``) and configure its provider
key to let a real LLM drive the same agent.

Run a script from the repository root::

    python example/01_entities.py
    TTM_MODEL=groq:openai/gpt-oss-120b python example/01_entities.py
"""

from __future__ import annotations

import os
from typing import Any

from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel


class ScriptedModel(FunctionModel):
    """Offline model that issues a fixed list of tool calls, one per step.

    After the scripted calls are exhausted, every later response echoes the
    tool results (or retry prompts) seen in the message history as plain text.
    """

    def __init__(self, calls: list[tuple[str, dict[str, Any]]]) -> None:
        self.calls = list(calls)
        self.step = 0

        def fn(messages, info: AgentInfo) -> ModelResponse:
            if self.step < len(self.calls):
                name, args = self.calls[self.step]
                self.step += 1
                return ModelResponse(parts=[ToolCallPart(name, args)])
            parts = [
                str(part.content)
                for message in messages
                for part in message.parts
                if part.part_kind in ("tool-return", "retry-prompt")
            ]
            return ModelResponse(parts=[TextPart(" | ".join(parts) or "done")])

        super().__init__(fn)


def resolve_model(calls: list[tuple[str, dict[str, Any]]] | None = None) -> Any:
    """Return ``TTM_MODEL`` when configured, else an offline :class:`ScriptedModel`.

    Args:
        calls: Tool calls the offline scripted model should issue, in order.

    Returns:
        A model string (real LLM) or a :class:`ScriptedModel` instance.
    """
    configured = os.getenv("TTM_MODEL")
    if configured:
        return configured
    return ScriptedModel(calls or [])


def banner(title: str) -> None:
    """Print a readable section header between example steps."""
    print(f"\n=== {title} ===")
