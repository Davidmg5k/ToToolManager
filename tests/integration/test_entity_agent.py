"""End-to-end Agent runs with entity-based capabilities (offline models)."""

from __future__ import annotations

from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.capabilities import Hooks
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from tests.conftest import run_single_tool, tool_call_model
from to_tool_manager import (
    Entity,
    ToolMiddleware,
    ToToolManager,
    ToToolManagerCapability,
)


class Carro:
    def __init__(self) -> None:
        self.km = 0
        self.combustible = 80

    def avanzar(self, distancia: int) -> str:
        """Avanza el carro una distancia."""
        self.km += distancia
        return f"avanzado {distancia}"

    def recargar(self, cantidad: int) -> str:
        """Recarga combustible."""
        self.combustible = min(100, self.combustible + cantidad)
        return f"combustible {self.combustible}"

    def romper(self) -> str:
        """Siempre falla."""
        raise ValueError("roto")


class Audit(ToolMiddleware):
    def __init__(self, log: list, include=None) -> None:
        super().__init__(include=include)
        self.log = log

    async def dispatch(self, func, /, *args, **kw):
        self.log.append(("before", kw))
        result = await func(*args, **kw)
        self.log.append(("after", result))
        return result


class TestEntityAgent:
    async def test_entity_tool_executes_through_agent(self):
        carro = Carro()
        ttm = ToToolManager(entities=[carro])
        output = await run_single_tool("avanzar", {"distancia": 15}, [ttm])
        assert carro.km == 15
        assert "avanzado 15" in output

    async def test_only_selected_methods_are_available(self):
        carro = Carro()
        ttm = ToToolManager(entities=[(carro, ["recargar"])])
        output = await run_single_tool("recargar", {"cantidad": 10}, [ttm])
        assert carro.combustible == 90
        assert "combustible 90" in output

    async def test_library_middleware_runs_around_tool(self):
        log: list = []
        carro = Carro()
        ttm = ToToolManager(
            entities=[carro],
            middleware=[Audit(log, include=["avanzar"])],
        )
        output = await run_single_tool("avanzar", {"distancia": 5}, [ttm])
        assert "avanzado 5" in output
        assert log == [("before", {"distancia": 5}), ("after", "avanzado 5")]

    async def test_middleware_not_applied_to_excluded_tool(self):
        log: list = []
        carro = Carro()
        ttm = ToToolManager(
            entities=[carro],
            middleware=[Audit(log, include=["avanzar"])],
        )
        await run_single_tool("recargar", {"cantidad": 5}, [ttm])
        assert log == []


class TestPydanticHooksInExtras:
    async def test_before_tool_execute_can_block_with_model_retry(self):
        carro = Carro()
        hooks = Hooks()

        @hooks.on.before_tool_execute(tools=["avanzar"])
        async def guard(ctx: RunContext, *, call, tool_def, args):
            if args["distancia"] > 50:
                raise ModelRetry("demasiado lejos")
            return args

        ttm = ToToolManager(entities=[carro], extras=[hooks])
        output = await run_single_tool("avanzar", {"distancia": 60}, [ttm])

        assert carro.km == 0
        assert "demasiado lejos" in output

    async def test_before_tool_execute_allows_within_limit(self):
        carro = Carro()
        hooks = Hooks()

        @hooks.on.before_tool_execute(tools=["avanzar"])
        async def guard(ctx: RunContext, *, call, tool_def, args):
            if args["distancia"] > 50:
                raise ModelRetry("demasiado lejos")
            return args

        ttm = ToToolManager(entities=[carro], extras=[hooks])
        output = await run_single_tool("avanzar", {"distancia": 10}, [ttm])

        assert carro.km == 10
        assert "avanzado 10" in output

    async def test_hook_tool_filter_isolates_other_tools(self):
        carro = Carro()
        seen: list[str] = []
        hooks = Hooks()

        @hooks.on.before_tool_execute(tools=["avanzar"])
        async def observe(ctx: RunContext, *, call, tool_def, args):
            seen.append(tool_def.name)
            return args

        ttm = ToToolManager(entities=[carro], extras=[hooks])
        await run_single_tool("recargar", {"cantidad": 1}, [ttm])
        assert seen == []

        await run_single_tool("avanzar", {"distancia": 1}, [ttm])
        assert seen == ["avanzar"]

    async def test_after_tool_execute_can_transform_result(self):
        carro = Carro()
        hooks = Hooks()

        @hooks.on.after_tool_execute(tools=["avanzar"])
        async def decorate(ctx: RunContext, *, call, tool_def, args, result):
            return f"{result}!"

        ttm = ToToolManager(entities=[carro], extras=[hooks])
        output = await run_single_tool("avanzar", {"distancia": 2}, [ttm])
        assert "avanzado 2!" in output

    async def test_wrap_tool_execute_can_inspect_call(self):
        carro = Carro()
        hooks = Hooks()
        calls: list[dict] = []

        @hooks.on.tool_execute(tools=["avanzar"])
        async def wrap(ctx: RunContext, *, call, tool_def, args, handler):
            calls.append(dict(args))
            return await handler(args)

        ttm = ToToolManager(entities=[carro], extras=[hooks])
        output = await run_single_tool("avanzar", {"distancia": 3}, [ttm])

        assert calls == [{"distancia": 3}]
        assert "avanzado 3" in output

    async def test_on_tool_execute_error_can_recover(self):
        carro = Carro()
        hooks = Hooks()
        errors: list[str] = []

        @hooks.on.tool_execute_error(tools=["romper"])
        async def recover(ctx: RunContext, *, call, tool_def, args, error):
            errors.append(type(error).__name__)
            return "recovered"

        ttm = ToToolManager(entities=[carro], extras=[hooks])
        output = await run_single_tool("romper", {}, [ttm])

        assert errors == ["ValueError"]
        assert "recovered" in output


class TestCapabilitySubclassHooks:
    async def test_subclass_can_override_before_tool_execute(self):
        carro = Carro()

        class Guarded(ToToolManagerCapability):
            async def before_tool_execute(self, ctx, *, call, tool_def, args):
                if tool_def.name == "avanzar" and args["distancia"] > 50:
                    raise ModelRetry("too far")
                return args

        agent = Agent(
            tool_call_model("avanzar", {"distancia": 80}),
            capabilities=[Guarded(sources=[carro])],
        )
        result = await agent.run("go")

        assert carro.km == 0
        assert "too far" in result.output

    async def test_subclass_can_override_after_tool_execute(self):
        carro = Carro()
        observed: list[object] = []

        class Spy(ToToolManagerCapability):
            async def after_tool_execute(self, ctx, *, call, tool_def, args, result):
                observed.append(result)
                return result

        agent = Agent(
            tool_call_model("avanzar", {"distancia": 4}),
            capabilities=[Spy(sources=[Entity(entity=carro, include=["avanzar"])])],
        )
        await agent.run("go")

        assert observed == ["avanzado 4"]


class TestInstructionsReachModel:
    async def test_generated_instructions_are_sent(self):
        carro = Carro()
        seen: dict[str, str] = {}

        def fn(messages, info: AgentInfo) -> ModelResponse:
            seen["instructions"] = info.instructions or ""
            return ModelResponse(parts=[TextPart("ok")])

        agent = Agent(
            FunctionModel(fn),
            capabilities=[ToToolManager(entities=[(carro, ["avanzar"])])],
        )
        await agent.run("hi")

        assert "You can act on live objects through these tools:" in seen["instructions"]
        assert "- avanzar: Avanza el carro una distancia." in seen["instructions"]

    async def test_explicit_instructions_are_sent(self):
        carro = Carro()
        seen: dict[str, str] = {}

        def fn(messages, info: AgentInfo) -> ModelResponse:
            seen["instructions"] = info.instructions or ""
            return ModelResponse(parts=[TextPart("ok")])

        agent = Agent(
            FunctionModel(fn),
            capabilities=[
                ToToolManager(entities=[carro], instructions="Be careful!")
            ],
        )
        await agent.run("hi")

        assert "Be careful!" in seen["instructions"]


class TestEntityInCombinedList:
    async def test_ttm_composes_with_other_capabilities(self):
        carro = Carro()
        ttm = ToToolManager(entities=[carro])
        hooks = Hooks()
        hits: list[str] = []

        @hooks.on.before_tool_execute()
        async def record(ctx: RunContext, *, call, tool_def, args):
            hits.append(tool_def.name)
            return args

        agent = Agent(
            tool_call_model("avanzar", {"distancia": 1}),
            capabilities=[ttm, hooks],
        )
        await agent.run("go")

        assert hits == ["avanzar"]
        assert carro.km == 1
