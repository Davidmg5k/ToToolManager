"""End-to-end Agent runs with human-in-the-loop (offline models)."""

from __future__ import annotations

from typing import Any

from pydantic_ai import (
    Agent,
    DeferredToolRequests,
    DeferredToolResults,
    ToolApproved,
    ToolDenied,
)
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from tests.conftest import run_single_tool, tool_call_model
from to_tool_manager import (
    DENIED_MESSAGE,
    MAX_RETRIES_MESSAGE,
    Entity,
    EventEmitter,
    HumanInTheLoop,
    HumanInTheLoopCapability,
    HumanInTheLoopMiddleware,
    HumanInTheLoopToolMiddleware,
    HumanInputRetry,
    Service,
    ToToolManager,
)


class RecordingEmitter(EventEmitter):
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    async def emit(self, event_id: str, payload: dict) -> None:
        self.events.append((event_id, payload))


class Carro:
    def __init__(self) -> None:
        self.km = 0

    def avanzar(self, distancia: int) -> str:
        """Avanza el carro."""
        self.km += distancia
        return f"avanzado {distancia}"

    def recargar(self, cantidad: int) -> str:
        """Recarga combustible."""
        return f"recargado {cantidad}"


async def _approving_logic(emit, event_fn, action: str = "tool"):
    await emit("approval-request", {"action": action})


def _always_failing_logic():
    async def logic(emit, event_fn, *args, **kwargs):
        raise HumanInputRetry("rejected")

    return logic


class TestHitlAgent:
    async def test_approved_call_executes_tool(self):
        carro = Carro()
        emitter = RecordingEmitter()
        hitl = HumanInTheLoop(emitter, _approving_logic, action="avanzar")

        ttm = ToToolManager(
            entities=[carro],
            middleware=[HumanInTheLoopMiddleware(hitl)],
        )
        output = await run_single_tool("avanzar", {"distancia": 12}, [ttm])

        assert "avanzado 12" in output
        assert carro.km == 12
        assert emitter.events == [("approval-request", {"action": "avanzar"})]

    async def test_exhausted_retries_blocks_tool(self):
        carro = Carro()
        emitter = RecordingEmitter()
        hitl = HumanInTheLoop(emitter, _always_failing_logic())

        ttm = ToToolManager(
            entities=[carro],
            middleware=[HumanInTheLoopMiddleware(hitl, max_retries=2)],
        )
        output = await run_single_tool("avanzar", {"distancia": 12}, [ttm])

        assert "Maximum retries reached." in output
        assert carro.km == 0

    async def test_tool_middleware_filter_applies_only_to_selected(self):
        carro = Carro()
        emitter = RecordingEmitter()
        hitl = HumanInTheLoop(emitter, _approving_logic)

        ttm = ToToolManager(
            entities=[carro],
            middleware=[
                HumanInTheLoopToolMiddleware(include=["avanzar"], hitl=hitl)
            ],
        )

        output = await run_single_tool("recargar", {"cantidad": 5}, [ttm])
        assert "recargado 5" in output
        assert emitter.events == []

        output = await run_single_tool("avanzar", {"distancia": 5}, [ttm])
        assert "avanzado 5" in output
        assert len(emitter.events) == 1


class MultiCallModel(FunctionModel):
    """Model helper: calls several tools in one response, then echoes results."""

    def __init__(self, calls: list[tuple[str, dict]]) -> None:
        self.state = {"n": 0}
        self.calls = calls

        def fn(messages, info: AgentInfo) -> ModelResponse:
            self.state["n"] += 1
            if self.state["n"] == 1:
                return ModelResponse(
                    parts=[ToolCallPart(name, args) for name, args in self.calls]
                )
            parts = [
                str(part.content)
                for message in messages
                for part in message.parts
                if part.part_kind in ("tool-return", "retry-prompt")
            ]
            return ModelResponse(parts=[TextPart(" | ".join(parts))])

        super().__init__(fn)


class TestDeferredApprovalPauseResume:
    async def _pause(
        self,
        entity: object,
        tool_name: str,
        args: dict,
        *,
        ttm_kwargs: dict | None = None,
    ) -> tuple[Agent[Any, Any], DeferredToolRequests, Any]:
        model = tool_call_model(tool_name, args)
        ttm_kwargs = ttm_kwargs or {}
        agent = Agent(
            model,
            capabilities=[ToToolManager(entities=[entity], **ttm_kwargs)],
            output_type=[str, DeferredToolRequests],
        )
        result = await agent.run("go")
        assert isinstance(result.output, DeferredToolRequests)
        return agent, result.output, result.all_messages()

    async def test_pause_returns_pending_approval(self):
        carro = Carro()
        _agent, requests, _history = await self._pause(
            carro, "avanzar", {"distancia": 7}, ttm_kwargs={"requires_approval": True}
        )

        assert [call.tool_name for call in requests.approvals] == ["avanzar"]
        assert requests.calls == []
        assert carro.km == 0

    async def test_resume_approved_executes_tool(self):
        carro = Carro()
        agent, requests, history = await self._pause(carro, "avanzar", {"distancia": 7}, ttm_kwargs={"requires_approval": True})
        call_id = requests.approvals[0].tool_call_id
        results: DeferredToolResults = requests.build_results(approvals={call_id: True})

        resumed = await agent.run("go", message_history=history, deferred_tool_results=results)

        assert "avanzado 7" in resumed.output
        assert carro.km == 7

    async def test_resume_denied_blocks_tool(self):
        carro = Carro()
        agent, requests, history = await self._pause(carro, "avanzar", {"distancia": 7}, ttm_kwargs={"requires_approval": True})
        call_id = requests.approvals[0].tool_call_id
        results = requests.build_results(approvals={call_id: False})

        resumed = await agent.run("go", message_history=history, deferred_tool_results=results)

        assert DENIED_MESSAGE in resumed.output
        assert carro.km == 0

    async def test_resume_tool_approved_override_args(self):
        carro = Carro()
        agent, requests, history = await self._pause(carro, "avanzar", {"distancia": 7}, ttm_kwargs={"requires_approval": True})
        call_id = requests.approvals[0].tool_call_id
        results = requests.build_results(
            approvals={call_id: ToolApproved(override_args={"distancia": 3})}
        )

        resumed = await agent.run("go", message_history=history, deferred_tool_results=results)

        assert "avanzado 3" in resumed.output
        assert carro.km == 3

    async def test_resume_tool_denied_custom_message(self):
        carro = Carro()
        agent, requests, history = await self._pause(carro, "avanzar", {"distancia": 7}, ttm_kwargs={"requires_approval": True})
        call_id = requests.approvals[0].tool_call_id
        results = requests.build_results(
            approvals={call_id: ToolDenied("Fuera de horario.")}
        )

        resumed = await agent.run("go", message_history=history, deferred_tool_results=results)

        assert "Fuera de horario." in resumed.output
        assert carro.km == 0

    async def test_entity_level_requires_approval_only_pauses_that_entity(self):
        carro = Carro()
        ttm = ToToolManager(
            entities=[
                Entity(entity=carro, include=["avanzar"], requires_approval=True),
                Entity(entity=carro, include=["recargar"]),
            ]
        )
        model = tool_call_model("recargar", {"cantidad": 5})
        agent = Agent(model, capabilities=[ttm], output_type=[str, DeferredToolRequests])
        result = await agent.run("go")
        assert isinstance(result.output, str)
        assert "recargado 5" in result.output

        model = tool_call_model("avanzar", {"distancia": 2})
        agent = Agent(model, capabilities=[ttm], output_type=[str, DeferredToolRequests])
        result = await agent.run("go")
        assert isinstance(result.output, DeferredToolRequests)
        assert [call.tool_name for call in result.output.approvals] == ["avanzar"]

    async def test_approval_required_func_selects_calls(self):
        carro = Carro()
        ttm = ToToolManager(
            entities=[carro],
            approval_required_func=lambda ctx, tool_def, args: args.get("distancia", 0) > 5,
        )

        model = tool_call_model("avanzar", {"distancia": 2})
        agent = Agent(model, capabilities=[ttm], output_type=[str, DeferredToolRequests])
        result = await agent.run("go")
        assert isinstance(result.output, str)
        assert "avanzado 2" in result.output

        model = tool_call_model("avanzar", {"distancia": 9})
        agent = Agent(model, capabilities=[ttm], output_type=[str, DeferredToolRequests])
        result = await agent.run("go")
        assert isinstance(result.output, DeferredToolRequests)
        assert [call.tool_name for call in result.output.approvals] == ["avanzar"]

    async def test_service_requires_approval_pauses_and_resumes(self):
        class OrderService:
            def __init__(self) -> None:
                self.items: list[str] = []

            def create_order(self, item: str) -> str:
                """Create an order."""
                self.items.append(item)
                return f"created {item}"

        service = Service(
            name="orders",
            service=OrderService,
            requires_approval=True,
        )
        model = tool_call_model("create_order", {"item": "x"})
        agent = Agent(
            model,
            capabilities=[service.build_as_capability()],
            output_type=[str, DeferredToolRequests],
        )

        result = await agent.run("go")
        assert isinstance(result.output, DeferredToolRequests)
        call_id = result.output.approvals[0].tool_call_id
        results = result.output.build_results(approvals={call_id: True})

        resumed = await agent.run(
            "go",
            message_history=result.all_messages(),
            deferred_tool_results=results,
        )
        assert "created x" in resumed.output
        assert service.instance.items == ["x"]

    async def test_service_predicate_only_marks_matching_tools(self):
        class OrderService:
            def ping(self) -> str:
                """Ping."""
                return "pong"

            def create_order(self, item: str) -> str:
                """Create an order."""
                return f"created {item}"

        service = Service(
            name="orders",
            service=OrderService,
            approval_required_func=lambda ctx, tool_def, args: tool_def.name == "create_order",
        )

        model = tool_call_model("ping", {})
        agent = Agent(
            model,
            capabilities=[service.build_as_capability()],
            output_type=[str, DeferredToolRequests],
        )
        result = await agent.run("go")
        assert isinstance(result.output, str)
        assert "pong" in result.output

        model = tool_call_model("create_order", {"item": "y"})
        agent = Agent(
            model,
            capabilities=[service.build_as_capability()],
            output_type=[str, DeferredToolRequests],
        )
        result = await agent.run("go")
        assert isinstance(result.output, DeferredToolRequests)
        assert [call.tool_name for call in result.output.approvals] == ["create_order"]


class TestHumanInTheLoopCapabilityInline:
    def _agent(self, carro: Carro, logic, *, tools=None, max_retries=3, deny_message=None):
        emitter = RecordingEmitter()
        hitl = HumanInTheLoop(emitter, logic)
        ttm = ToToolManager(
            entities=[carro],
            requires_approval=True,
            extras=[
                HumanInTheLoopCapability(
                    hitl,
                    max_retries=max_retries,
                    tools=tools,
                    deny_message=deny_message,
                )
            ],
        )
        return ttm, emitter

    async def test_inline_approval_executes_tool_without_pause(self):
        seen: list[dict] = []

        async def logic(emit, event_fn, approval):
            await emit("approval_request", approval.payload())
            seen.append(event_fn())
            return True

        carro = Carro()
        ttm, emitter = self._agent(carro, logic)
        model = tool_call_model("avanzar", {"distancia": 9})
        agent = Agent(model, capabilities=[ttm])

        result = await agent.run("go")

        assert isinstance(result.output, str)
        assert "avanzado 9" in result.output
        assert carro.km == 9
        assert len(emitter.events) == 1
        event_id, payload = emitter.events[0]
        assert event_id == "approval_request"
        assert payload["tool_name"] == "avanzar"
        assert payload["args"] == {"distancia": 9}
        assert seen[0]["tool_name"] == "avanzar"

    async def test_inline_none_decision_approves(self):
        async def logic(emit, event_fn, approval):
            return None

        carro = Carro()
        ttm, _emitter = self._agent(carro, logic)
        model = tool_call_model("avanzar", {"distancia": 4})
        agent = Agent(model, capabilities=[ttm])
        result = await agent.run("go")
        assert "avanzado 4" in result.output
        assert carro.km == 4

    async def test_inline_denial_blocks_tool(self):
        async def logic(emit, event_fn, approval):
            return False

        carro = Carro()
        ttm, _emitter = self._agent(carro, logic)
        model = tool_call_model("avanzar", {"distancia": 4})
        agent = Agent(model, capabilities=[ttm])
        result = await agent.run("go")
        assert DENIED_MESSAGE in result.output
        assert carro.km == 0

    async def test_inline_tool_denied_message(self):
        async def logic(emit, event_fn, approval):
            return ToolDenied("No autorizado.")

        carro = Carro()
        ttm, _emitter = self._agent(carro, logic)
        model = tool_call_model("avanzar", {"distancia": 4})
        agent = Agent(model, capabilities=[ttm])
        result = await agent.run("go")
        assert "No autorizado." in result.output
        assert carro.km == 0

    async def test_inline_override_args(self):
        async def logic(emit, event_fn, approval):
            return ToolApproved(override_args={"distancia": 1})

        carro = Carro()
        ttm, _emitter = self._agent(carro, logic)
        model = tool_call_model("avanzar", {"distancia": 9})
        agent = Agent(model, capabilities=[ttm])
        result = await agent.run("go")
        assert "avanzado 1" in result.output
        assert carro.km == 1

    async def test_inline_retry_then_approve(self):
        counts = {"n": 0}

        async def logic(emit, event_fn, approval):
            counts["n"] += 1
            if counts["n"] == 1:
                raise HumanInputRetry("answer invalid")
            return True

        carro = Carro()
        ttm, _emitter = self._agent(carro, logic, max_retries=2)
        model = tool_call_model("avanzar", {"distancia": 6})
        agent = Agent(model, capabilities=[ttm])
        result = await agent.run("go")
        assert "avanzado 6" in result.output
        assert carro.km == 6
        assert counts["n"] == 2

    async def test_inline_exhausted_retries_deny_with_default_message(self):
        async def logic(emit, event_fn, approval):
            raise HumanInputRetry("never")

        carro = Carro()
        ttm, _emitter = self._agent(carro, logic, max_retries=2)
        model = tool_call_model("avanzar", {"distancia": 6})
        agent = Agent(model, capabilities=[ttm])
        result = await agent.run("go")
        assert MAX_RETRIES_MESSAGE in result.output
        assert carro.km == 0

    async def test_inline_exhausted_retries_use_custom_deny_message(self):
        async def logic(emit, event_fn, approval):
            raise HumanInputRetry("never")

        carro = Carro()
        ttm, _emitter = self._agent(
            carro, logic, max_retries=1, deny_message="Sin respuesta del operador."
        )
        model = tool_call_model("avanzar", {"distancia": 6})
        agent = Agent(model, capabilities=[ttm])
        result = await agent.run("go")
        assert "Sin respuesta del operador." in result.output
        assert carro.km == 0

    async def test_inline_resolves_multiple_calls_in_one_response(self):
        async def logic(emit, event_fn, approval):
            await emit("approval_request", approval.payload())
            return True

        carro = Carro()
        ttm, emitter = self._agent(carro, logic)
        model = MultiCallModel(
            [("avanzar", {"distancia": 3}), ("recargar", {"cantidad": 5})]
        )
        agent = Agent(model, capabilities=[ttm])
        result = await agent.run("go")
        assert "avanzado 3" in result.output
        assert "recargado 5" in result.output
        assert carro.km == 3
        assert len(emitter.events) == 2

    async def test_tool_filter_leaves_other_approvals_pending(self):
        async def logic(emit, event_fn, approval):
            await emit("approval_request", approval.payload())
            return True

        carro = Carro()
        ttm, emitter = self._agent(carro, logic, tools=["avanzar"])
        model = tool_call_model("recargar", {"cantidad": 5})
        agent = Agent(model, capabilities=[ttm], output_type=[str, DeferredToolRequests])

        result = await agent.run("go")
        assert isinstance(result.output, DeferredToolRequests)
        assert [call.tool_name for call in result.output.approvals] == ["recargar"]
        assert emitter.events == []

        model = tool_call_model("avanzar", {"distancia": 3})
        agent = Agent(model, capabilities=[ttm], output_type=[str, DeferredToolRequests])
        result = await agent.run("go")
        assert isinstance(result.output, str)
        assert "avanzado 3" in result.output
        assert len(emitter.events) == 1
