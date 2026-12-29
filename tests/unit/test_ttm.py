"""Tests for the composite ToToolManager capability."""

from __future__ import annotations

import asyncio

import pytest
from pydantic_ai.capabilities import CombinedCapability

from pydantic_ai.toolsets import ApprovalRequiredToolset

from to_tool_manager import (
    ConfigurationError,
    Entity,
    InvalidSourceError,
    Middleware,
    ToToolManager,
    ToToolManagerCapability,
    ToolNameConflictError,
)


class Carro:
    def __init__(self) -> None:
        self.km = 0

    def avanzar(self, distancia: int) -> str:
        """Avanza el carro."""
        self.km += distancia
        return f"avanzo {distancia}"

    def recargar(self, cantidad: int) -> str:
        """Recarga combustible."""
        return f"recargo {cantidad}"


class Persona:
    def pagar(self, monto: float) -> str:
        """Paga un monto."""
        return f"pago {monto}"


class OtraPersona:
    def pagar(self, monto: float) -> str:
        """Otra forma de pagar."""
        return f"otro {monto}"


class DummyCapability(ToToolManagerCapability):
    """Extra capability used only to check composition order."""


class Tag(Middleware):
    def __init__(self, log: list[str]) -> None:
        self.log = log

    async def dispatch(self, func, /, *args, **kw):
        self.log.append("enter")
        result = await func(*args, **kw)
        self.log.append("exit")
        return result


class TestToToolManagerComposition:
    def test_is_combined_capability(self):
        ttm = ToToolManager(entities=[Carro()])
        assert isinstance(ttm, CombinedCapability)

    def test_exposes_entity_tool_names(self):
        ttm = ToToolManager(entities=[(Carro(), ["avanzar"]), Persona()])
        assert ttm.tool_names == ("avanzar", "pagar")

    def test_empty_manager_has_no_tools(self):
        ttm = ToToolManager()
        assert ttm.tool_names == ()

    def test_capabilities_start_with_entity_capability(self):
        ttm = ToToolManager(entities=[Carro()])
        assert len(ttm.capabilities) == 1
        assert isinstance(ttm.capabilities[0], ToToolManagerCapability)

    def test_extras_follow_entity_capability_in_order(self):
        extra_a = DummyCapability(sources=[Carro()])
        extra_b = DummyCapability(sources=[Persona()])
        ttm = ToToolManager(entities=[Carro()], extras=[extra_a, extra_b])
        assert ttm.capabilities[1] is extra_a
        assert ttm.capabilities[2] is extra_b
        assert len(ttm.capabilities) == 3

    def test_instructions_forwarded_to_entity_capability(self):
        ttm = ToToolManager(entities=[Carro()], instructions="Be careful")
        entity_capability = ttm.capabilities[0]
        assert isinstance(entity_capability, ToToolManagerCapability)
        assert entity_capability.instructions == "Be careful"

    def test_prefix_forwarded(self):
        ttm = ToToolManager(entities=[Carro()], prefix=True)
        assert ttm.tool_names == ("carro_avanzar", "carro_recargar")

    def test_entity_prefix_overrides(self):
        ttm = ToToolManager(
            entities=[Entity(entity=Carro(), prefix=False)],
            prefix=True,
        )
        assert ttm.tool_names == ("avanzar", "recargar")

    def test_entities_stored_as_tuple(self):
        ttm = ToToolManager(entities=[Carro()])
        assert isinstance(ttm.entities, tuple)

    def test_middleware_stored_as_tuple_and_forwarded(self):
        log: list[str] = []
        ttm = ToToolManager(entities=[Carro()], middleware=[Tag(log)])
        entity_capability = ttm.capabilities[0]
        assert isinstance(entity_capability, ToToolManagerCapability)
        assert len(entity_capability.middleware) == 1

        tool = entity_capability.get_toolset().tools["recargar"]

        async def runner():
            result = tool.function(cantidad=1)
            if hasattr(result, "__await__"):
                result = await result
            return result

        assert asyncio.run(runner()) == "recargo 1"
        assert log == ["enter", "exit"]

    def test_duplicate_names_raise(self):
        with pytest.raises(ToolNameConflictError):
            ToToolManager(entities=[Persona(), OtraPersona()])

    def test_prefix_disambiguates_different_classes(self):
        ttm = ToToolManager(entities=[Persona(), OtraPersona()], prefix=True)
        assert ttm.tool_names == ("persona_pagar", "otrapersona_pagar")

    def test_same_class_twice_still_collides_with_prefix(self):
        with pytest.raises(ToolNameConflictError):
            ToToolManager(entities=[Carro(), Carro()], prefix=True)

    def test_invalid_source_propagates(self):
        with pytest.raises(InvalidSourceError):
            ToToolManager(entities=[Carro])


class TestToToolManagerApproval:
    def test_requires_approval_forwarded_to_entity_capability(self):
        ttm = ToToolManager(entities=[Carro()], requires_approval=True)
        entity_capability = ttm.capabilities[0]
        assert isinstance(entity_capability, ToToolManagerCapability)
        assert entity_capability.requires_approval is True

    def test_requires_approval_marks_tools(self):
        ttm = ToToolManager(entities=[Carro()], requires_approval=True)
        toolset = ttm.capabilities[0].get_toolset()
        assert toolset.tools["avanzar"].requires_approval is True
        assert toolset.tools["recargar"].requires_approval is True

    def test_approval_required_func_forwarded(self):
        def predicate(ctx, tool_def, args):
            return True

        ttm = ToToolManager(entities=[Carro()], approval_required_func=predicate)
        toolset = ttm.capabilities[0].get_toolset()
        assert isinstance(toolset, ApprovalRequiredToolset)
        assert toolset.approval_required_func is predicate

    def test_invalid_approval_required_func_propagates(self):
        with pytest.raises(ConfigurationError):
            ToToolManager(
                entities=[Carro()],
                approval_required_func="bad",  # type: ignore[arg-type]
            )

    def test_helpers_preserve_combined_capability(self):
        ttm = ToToolManager(entities=[Carro()], requires_approval=True)
        assert ttm.tool_names == ("avanzar", "recargar")
