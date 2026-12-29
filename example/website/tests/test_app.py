"""Offline tests for the FastAPI website example.

The agent runs against a scripted ``FunctionModel`` so no API key or network
is needed. HTTP calls go through ``httpx.ASGITransport``.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app import create_app


def scripted_model(tool_name: str, args: dict[str, Any]) -> FunctionModel:
    """Model that calls ``tool_name(**args)`` once, then echoes tool results."""
    state = {"step": 0}

    def fn(messages: list[Any], info: AgentInfo) -> ModelResponse:
        if state["step"] == 0:
            state["step"] = 1
            return ModelResponse(parts=[ToolCallPart(tool_name, args)])
        parts = [
            str(part.content)
            for message in messages
            for part in message.parts
            if part.part_kind in ("tool-return", "retry-prompt")
        ]
        return ModelResponse(parts=[TextPart(" | ".join(parts))])

    return FunctionModel(fn)


def make_client(app: Any) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


async def wait_pending(hub: Any, timeout: float = 2.0) -> str:
    """Wait until the hub has a pending approval and return its call id."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if hub.pending:
            return hub.pending[0]
        await asyncio.sleep(0.005)
    raise AssertionError("approval was not requested in time")


class TestPagesAndReads:
    async def test_index_serves_html(self):
        app = create_app(model=scripted_model("list_tasks", {}))
        async with make_client(app) as client:
            response = await client.get("/")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/html")
        assert "Task assistant" in response.text

    async def test_tasks_endpoint_lists_seeded_tasks(self):
        app = create_app(model=scripted_model("list_tasks", {}))
        async with make_client(app) as client:
            response = await client.get("/api/tasks")
        assert response.status_code == 200
        titles = [task["title"] for task in response.json()]
        assert "Write the release notes" in titles

    async def test_list_tasks_tool_runs_without_approval(self):
        app = create_app(model=scripted_model("list_tasks", {}))
        async with make_client(app) as client:
            response = await client.post("/api/chat", json={"message": "list tasks"})
        assert response.status_code == 200
        assert "Write the release notes" in response.json()["output"]
        assert app.state.hub.pending == []
        assert app.state.audit_log

    async def test_create_task_mutates_store(self):
        app = create_app(model=scripted_model("create_task", {"title": "Buy milk"}))
        async with make_client(app) as client:
            response = await client.post(
                "/api/chat", json={"message": "create a task to buy milk"}
            )
        assert response.status_code == 200
        assert "Created task" in response.json()["output"]
        assert any(task.title == "Buy milk" for task in app.state.store.all())

    async def test_empty_message_is_rejected(self):
        app = create_app(model=scripted_model("list_tasks", {}))
        async with make_client(app) as client:
            response = await client.post("/api/chat", json={"message": ""})
        assert response.status_code == 422


class TestApprovalFlow:
    async def test_delete_task_waits_for_approval_and_approve_deletes(self):
        app = create_app(model=scripted_model("delete_task", {"task_id": 1}))
        hub = app.state.hub
        queue = hub.subscribe()
        try:
            async with make_client(app) as client:
                chat = asyncio.create_task(
                    client.post("/api/chat", json={"message": "delete task 1"})
                )
                call_id = await wait_pending(hub)

                event = await asyncio.wait_for(queue.get(), timeout=1.0)
                assert event["event"] == "approval_request"
                assert event["data"] == {
                    "tool_name": "delete_task",
                    "tool_call_id": call_id,
                    "args": {"task_id": 1},
                    "metadata": None,
                }

                pending = await client.get("/api/approvals")
                assert pending.json() == [call_id]

                decision = await client.post(
                    f"/api/approvals/{call_id}", json={"approved": True}
                )
                assert decision.status_code == 200
                assert decision.json() == {"call_id": call_id, "resolved": True}

                chat_response = await chat
                assert chat_response.status_code == 200
                assert "Deleted task 1" in chat_response.json()["output"]

                tasks = (await client.get("/api/tasks")).json()
                assert 1 not in [task["id"] for task in tasks]

                again = await client.post(
                    f"/api/approvals/{call_id}", json={"approved": True}
                )
                assert again.status_code == 404
        finally:
            hub.unsubscribe(queue)

    async def test_denied_with_message_keeps_task(self):
        app = create_app(model=scripted_model("delete_task", {"task_id": 2}))
        hub = app.state.hub
        async with make_client(app) as client:
            chat = asyncio.create_task(
                client.post("/api/chat", json={"message": "delete task 2"})
            )
            call_id = await wait_pending(hub)
            decision = await client.post(
                f"/api/approvals/{call_id}",
                json={"approved": False, "message": "Keep it for now."},
            )
            assert decision.status_code == 200

            chat_response = await chat
            assert "Keep it for now." in chat_response.json()["output"]
            assert 2 in [task.id for task in app.state.store.all()]

    async def test_denied_without_message_uses_default_message(self):
        app = create_app(model=scripted_model("delete_task", {"task_id": 2}))
        hub = app.state.hub
        async with make_client(app) as client:
            chat = asyncio.create_task(
                client.post("/api/chat", json={"message": "delete task 2"})
            )
            call_id = await wait_pending(hub)
            await client.post(f"/api/approvals/{call_id}", json={"approved": False})

            chat_response = await chat
            assert "The tool call was denied." in chat_response.json()["output"]
            assert 2 in [task.id for task in app.state.store.all()]

    async def test_complete_task_requires_approval(self):
        app = create_app(model=scripted_model("complete_task", {"task_id": 3}))
        hub = app.state.hub
        async with make_client(app) as client:
            chat = asyncio.create_task(
                client.post("/api/chat", json={"message": "complete task 3"})
            )
            call_id = await wait_pending(hub)
            await client.post(f"/api/approvals/{call_id}", json={"approved": True})

            chat_response = await chat
            assert "Completed task 3" in chat_response.json()["output"]
            task = app.state.store.get(3)
            assert task is not None and task.done is True

    async def test_unknown_call_id_returns_404(self):
        app = create_app(model=scripted_model("list_tasks", {}))
        async with make_client(app) as client:
            response = await client.post(
                "/api/approvals/does-not-exist", json={"approved": True}
            )
        assert response.status_code == 404

    async def test_hub_publish_fans_out_to_subscribers(self):
        app = create_app(model=scripted_model("list_tasks", {}))
        hub = app.state.hub
        first = hub.subscribe()
        second = hub.subscribe()
        await hub.publish("approval_request", {"tool_name": "delete_task"})
        assert (await first.get()) == {
            "event": "approval_request",
            "data": {"tool_name": "delete_task"},
        }
        assert (await second.get())["event"] == "approval_request"
        hub.unsubscribe(first)
        hub.unsubscribe(second)
        await hub.publish("approval_request", {"ignored": True})
        assert first.empty()
