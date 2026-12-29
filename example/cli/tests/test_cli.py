"""Offline tests for the CLI example (no API key or terminal required)."""

from __future__ import annotations

from typing import Any

import pydantic_ai._cli
import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

import cli_agent


def scripted_model(calls: list[tuple[str, dict[str, Any]]]) -> FunctionModel:
    """Model that issues ``calls`` in order, then echoes tool results."""
    state = {"step": 0}

    def fn(messages: list[Any], info: AgentInfo) -> ModelResponse:
        if state["step"] < len(calls):
            name, args = calls[state["step"]]
            state["step"] += 1
            return ModelResponse(parts=[ToolCallPart(name, args)])
        parts = [
            str(part.content)
            for message in messages
            for part in message.parts
            if part.part_kind in ("tool-return", "retry-prompt")
        ]
        return ModelResponse(parts=[TextPart(" | ".join(parts) or "done")])

    return FunctionModel(fn)


class TestBuildAgent:
    async def test_add_and_list_notes_run_without_approval(self):
        notes = cli_agent.NotesService()
        agent = cli_agent.build_agent(
            scripted_model(
                [
                    ("add_note", {"text": "buy milk"}),
                    ("list_notes", {}),
                ]
            ),
            notes=notes,
        )
        result = await agent.run("Add a note and list them")
        assert "Added note 1: buy milk" in str(result.output)
        assert "1. buy milk" in str(result.output)
        assert notes.list_notes() == ["1. buy milk"]

    async def test_delete_note_denied_by_human_keeps_the_note(self, monkeypatch):
        async def fake_confirm(request):
            assert request.tool_name == "delete_note"
            assert request.args == {"index": 1}
            return False

        monkeypatch.setattr(cli_agent, "confirm", fake_confirm)
        notes = cli_agent.NotesService()
        notes.add_note("keep me")
        agent = cli_agent.build_agent(
            scripted_model([("delete_note", {"index": 1})]),
            notes=notes,
        )

        result = await agent.run("Delete note 1")
        assert "The tool call was denied." in str(result.output)
        assert notes.list_notes() == ["1. keep me"]

    async def test_delete_note_approved_by_human_removes_the_note(self, monkeypatch):
        async def fake_confirm(request):
            return True

        monkeypatch.setattr(cli_agent, "confirm", fake_confirm)
        notes = cli_agent.NotesService()
        notes.add_note("remove me")
        agent = cli_agent.build_agent(
            scripted_model([("delete_note", {"index": 1})]),
            notes=notes,
        )

        result = await agent.run("Delete note 1")
        assert "Deleted note 1: remove me" in str(result.output)
        assert notes.list_notes() == []

    async def test_approval_request_is_printed_by_console_emitter(
        self, monkeypatch, capsys
    ):
        async def fake_confirm(request):
            return True

        monkeypatch.setattr(cli_agent, "confirm", fake_confirm)
        notes = cli_agent.NotesService()
        notes.add_note("trace me")
        agent = cli_agent.build_agent(
            scripted_model([("delete_note", {"index": 1})]),
            notes=notes,
        )

        await agent.run("Delete note 1")
        captured = capsys.readouterr()
        assert "[event approval_request]" in captured.out
        assert "'tool_name': 'delete_note'" in captured.out


class TestRunCli:
    async def test_run_cli_delegates_to_agent_to_cli(self, monkeypatch):
        captured: dict[str, Any] = {}

        async def fake_run_chat(**kwargs: Any) -> int:
            captured.update(kwargs)
            return 0

        monkeypatch.setattr(pydantic_ai._cli, "run_chat", fake_run_chat)

        await cli_agent.run_cli(model=scripted_model([]), prog_name="test-cli")

        assert captured["stream"] is True
        assert captured["prog_name"] == "test-cli"
        assert isinstance(captured["agent"], Agent)
        assert captured["deps"] is None

    async def test_build_agent_defaults_to_env_model(self, monkeypatch):
        monkeypatch.setenv("TTM_MODEL", "test")
        agent = cli_agent.build_agent()
        assert agent.model is not None and agent.model.model_id == "test:test"


@pytest.mark.parametrize(
    "answer,expected", [("y", True), ("YES", True), ("n", False), ("", False)]
)
async def test_confirm_parses_terminal_answer(monkeypatch, answer, expected):
    async def fake_to_thread(func, *args):
        return answer

    monkeypatch.setattr(cli_agent.asyncio, "to_thread", fake_to_thread)
    request = type("R", (), {"tool_name": "delete_note", "args": {"index": 1}})()
    assert await cli_agent.confirm(request) is expected  # type: ignore[arg-type]
