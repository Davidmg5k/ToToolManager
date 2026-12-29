"""Offline tests for the pydantic-ai built-in web UI example."""

from __future__ import annotations

import json
from typing import Any

import httpx
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

import web_agent
from task_service import TaskStore

USER_MESSAGE = {
    "id": "u1",
    "role": "user",
    "parts": [{"type": "text", "text": "do it"}],
}


def streaming_model(calls: list[tuple[str, dict[str, Any]]]) -> FunctionModel:
    """Scripted model that streams ``calls`` in order, then echoes tool results."""
    state = {"step": 0}

    def next_payload(messages: list[Any]) -> tuple[str, Any, Any]:
        if state["step"] < len(calls):
            name, args = calls[state["step"]]
            state["step"] += 1
            return "tool", name, args
        parts = [
            str(part.content)
            for message in messages
            for part in message.parts
            if part.part_kind in ("tool-return", "retry-prompt")
        ]
        return "text", " | ".join(parts) or "done", None

    def fn(messages: list[Any], info: Any) -> ModelResponse:
        kind, name, args = next_payload(messages)
        if kind == "tool":
            return ModelResponse(
                parts=[ToolCallPart(name, args, tool_call_id=f"call_{state['step']}")]
            )
        return ModelResponse(parts=[TextPart(name)])

    async def stream_fn(messages: list[Any], info: Any):
        kind, name, args = next_payload(messages)
        if kind == "tool":
            yield {
                0: DeltaToolCall(
                    name=name,
                    json_args=json.dumps(args),
                    tool_call_id=f"call_{state['step']}",
                )
            }
        else:
            yield name

    return FunctionModel(fn, stream_function=stream_fn)


def chat_body(messages: list[dict[str, Any]]) -> dict[str, Any]:
    return {"id": "c1", "trigger": "submit-message", "messages": messages}


def approval_messages(*, approved: bool, reason: str | None = None) -> list[dict[str, Any]]:
    approval: dict[str, Any] = {"id": "call_1", "approved": approved}
    if reason is not None:
        approval["reason"] = reason
    assistant = {
        "id": "a1",
        "role": "assistant",
        "parts": [
            {
                "type": "tool-delete_task",
                "toolCallId": "call_1",
                "state": "approval-responded",
                "input": {"task_id": 1},
                "approval": approval,
            }
        ],
    }
    return [USER_MESSAGE, assistant]


class TestBuildAgent:
    def test_default_model_reads_environment(self, monkeypatch):
        monkeypatch.setenv("TTM_MODEL", "test")
        store = TaskStore()
        agent = web_agent.build_agent(store, [], model=None)
        assert agent.model is not None and agent.model.model_id == "test:test"

    def test_requires_approval_only_for_destructive_tools(self):
        def tool_def(name: str) -> Any:
            return type("D", (), {"name": name})()

        assert web_agent.requires_approval(None, tool_def("delete_task"), {})  # type: ignore[arg-type]
        assert web_agent.requires_approval(None, tool_def("complete_task"), {})  # type: ignore[arg-type]
        assert not web_agent.requires_approval(None, tool_def("create_task"), {})  # type: ignore[arg-type]
        assert not web_agent.requires_approval(None, tool_def("list_tasks"), {})  # type: ignore[arg-type]


class TestCreateApp:
    async def test_health_and_configure(self):
        store = TaskStore()
        store.seed()
        app = web_agent.create_app(store, model="test")
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            health = await client.get("/api/health")
            configure = await client.get("/api/configure")
        assert health.status_code == 200
        assert health.json() == {"ok": True}
        assert configure.status_code == 200
        assert "models" in configure.json()
        assert app.state.store is store
        assert app.state.audit_log == []
        assert app.state.agent is not None

    async def test_state_is_attached_to_each_app(self):
        first = web_agent.create_app(model="test")
        second = web_agent.create_app(model="test")
        assert first.state.store is not second.state.store
        assert first.state.audit_log is not second.state.audit_log
        assert [task.id for task in first.state.store.all()] == [1, 2, 3]

    async def test_list_tool_result_is_streamed(self):
        store = TaskStore()
        store.seed()
        app = web_agent.create_app(store, model=streaming_model([("list_tasks", {})]))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            response = await client.post(
                "/api/chat", json=chat_body([USER_MESSAGE])
            )
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]
        events = [line for line in response.text.splitlines() if line.startswith("data: ")]
        assert any("tool-output-available" in event for event in events)
        assert "Write the release notes" in response.text

    async def test_destructive_tool_emits_approval_request_and_waits(self):
        store = TaskStore()
        store.seed()
        app = web_agent.create_app(
            store, model=streaming_model([("delete_task", {"task_id": 1})])
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            response = await client.post("/api/chat", json=chat_body([USER_MESSAGE]))
        assert response.status_code == 200
        assert "tool-approval-request" in response.text
        assert [task.id for task in store.all()] == [1, 2, 3]

    async def test_approved_resume_executes_the_tool(self):
        store = TaskStore()
        store.seed()
        app = web_agent.create_app(
            store, model=streaming_model([("delete_task", {"task_id": 1})])
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            response = await client.post(
                "/api/chat",
                json=chat_body(approval_messages(approved=True)),
            )
        assert response.status_code == 200
        assert "Deleted task 1: Write the release notes" in response.text
        assert [task.id for task in store.all()] == [2, 3]

    async def test_denied_resume_keeps_the_task(self):
        store = TaskStore()
        store.seed()
        app = web_agent.create_app(
            store, model=streaming_model([("delete_task", {"task_id": 1})])
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            response = await client.post(
                "/api/chat",
                json=chat_body(approval_messages(approved=False, reason="not now")),
            )
        assert response.status_code == 200
        assert "tool-output-denied" in response.text
        assert [task.id for task in store.all()] == [1, 2, 3]

    async def test_chat_requires_json_content_type(self):
        app = web_agent.create_app(model="test")
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            response = await client.post(
                "/api/chat", content="{}", headers={"content-type": "text/plain"}
            )
        assert response.status_code == 415
