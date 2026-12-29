"""CLI chat built on pydantic-ai's built-in ``Agent.to_cli()``.

The agent exposes the public methods of :class:`NotesService` through
``Service`` (the capability owns the live instance). Deleting a note is
marked for human approval with ``approval_required_func`` and resolved inline
by ``HumanInTheLoopCapability``: the logic prints the pending call and asks
``y/N`` in the terminal before the tool runs.

Run from ``example/cli`` (or from the repository root with ``--directory``)::

    uv run main.py
    uv run main.py --model groq:openai/gpt-oss-120b

With pip instead of uv, run ``python main.py`` from this directory using an
environment that has the library and ``pydantic-ai-slim[cli,groq]`` installed.
"""

from __future__ import annotations

import argparse
import asyncio
import os
from typing import Any

from pydantic_ai import Agent, RunContext
from pydantic_ai.tools import ToolDefinition

from to_tool_manager import (
    EventEmitter,
    HumanInTheLoop,
    HumanInTheLoopCapability,
    Service,
    ToToolManager,
    ToolApprovalRequest,
)

DEFAULT_MODEL = "groq:openai/gpt-oss-120b"

INSTRUCTIONS = (
    "You are a notes assistant. Use the available tools to add, list and "
    "delete notes. Deleting a note requires the user's approval: wait for the "
    "tool result and tell the user what happened."
)


class NotesService:
    """In-memory notes. Every public method becomes an agent tool."""

    def __init__(self) -> None:
        self._notes: list[str] = []

    def add_note(self, text: str) -> str:
        """Add a note with the given text."""
        self._notes.append(text)
        return f"Added note {len(self._notes)}: {text}"

    def list_notes(self) -> list[str]:
        """List every note with its 1-based index."""
        return [f"{index}. {note}" for index, note in enumerate(self._notes, start=1)]

    def delete_note(self, index: int) -> str:
        """Delete the note at the given 1-based index. Requires human approval."""
        if index < 1 or index > len(self._notes):
            return f"Note {index} not found."
        removed = self._notes.pop(index - 1)
        return f"Deleted note {index}: {removed}"


def needs_approval(
    ctx: RunContext[Any], tool_def: ToolDefinition, args: dict[str, Any]
) -> bool:
    """Only deleting a note requires human approval."""
    return tool_def.name == "delete_note"


class ConsoleEmitter(EventEmitter):
    """Prints every approval event to the terminal."""

    async def emit(self, event_id: str, payload: dict[str, Any]) -> None:
        print(f"\n[event {event_id}] {payload}")


async def confirm(request: ToolApprovalRequest) -> bool:
    """Ask the human in the terminal (``input`` runs in a worker thread)."""
    prompt = f"Allow {request.tool_name} with {request.args}? [y/N] "
    answer = await asyncio.to_thread(input, prompt)
    return answer.strip().lower() in {"y", "yes"}


async def approval_logic(
    emit: Any, event_fn: Any, approval: ToolApprovalRequest
) -> bool:
    """Approval logic for ``HumanInTheLoopCapability``."""
    await emit("approval_request", approval.payload())
    return await confirm(approval)


def build_agent(
    model: Any = None,
    *,
    notes: NotesService | None = None,
) -> Agent[Any, str]:
    """Build the CLI agent.

    Args:
        model: pydantic-ai model, model name or ``None`` to read ``TTM_MODEL``
            (default ``groq:openai/gpt-oss-120b``).
        notes: Optional ready ``NotesService`` instance (useful for tests or
            to inspect state). ``None`` lets the ``Service`` instantiate one.

    Returns:
        The agent with the notes capability and the inline HITL capability.
    """
    service = Service(
        name="notes",
        service=NotesService if notes is None else notes,
        instructions=INSTRUCTIONS,
        approval_required_func=needs_approval,
    )

    hitl = HumanInTheLoop(ConsoleEmitter(), approval_logic)
    ttm = ToToolManager(extras=[HumanInTheLoopCapability(hitl)])

    return Agent(
        model if model is not None else os.getenv("TTM_MODEL", DEFAULT_MODEL),
        capabilities=[
            service.build_as_capability(),
            ttm,
        ],
        output_type=str,
    )


async def run_cli(model: Any = None, *, prog_name: str = "ttm-cli") -> None:
    """Start the interactive CLI chat (``Agent.to_cli``)."""
    agent = build_agent(model)
    await agent.to_cli(prog_name=prog_name)


def main() -> None:
    """Parse arguments and start the CLI chat."""
    parser = argparse.ArgumentParser(
        description="ToToolManager notes assistant using pydantic-ai's agent.to_cli()."
    )
    parser.add_argument(
        "-m",
        "--model",
        default=None,
        help=(
            "pydantic-ai model to use (default: $TTM_MODEL or "
            f"{DEFAULT_MODEL})."
        ),
    )
    args = parser.parse_args()
    asyncio.run(run_cli(args.model))
