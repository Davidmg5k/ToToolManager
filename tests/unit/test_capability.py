"""Tests for ToToolManagerCapability (entity-to-tool exposure)."""

from __future__ import annotations

import asyncio

import pytest
from pydantic_ai.toolsets import ApprovalRequiredToolset

from to_tool_manager import (
    ConfigurationError,
    Entity,
    InvalidMiddlewareError,
    InvalidSourceError,
    Middleware,
    ToToolManagerCapability,
    ToolMiddleware,
    ToolNameConflictError,
    UnknownEntityMethodError,
)


class Carro:
    """Entity under test."""

    def __init__(self) -> None:
        self.km = 0

    def avanzar(self, distancia: int) -> str:
        """Avanza el carro una distancia."""
        self.km += distancia
        return f"avanzado {distancia}"

    def recargar(self, cantidad: int) -> str:
        """Recarga combustible."""
        return f"recargado {cantidad}"

    def _private(self) -> str:
        return "private"

    def sin_doc(self) -> str:
        return "no doc"


class Persona:
    def __init__(self) -> None:
        self.saldo = 50.0

    def pagar(self, monto: float) -> str:
        """Paga un monto."""
        self.saldo -= monto
        return f"pagado {monto}"


class OtraPersona:
    def pagar(self, monto: float) -> str:
        """Otra forma de pagar."""
        return f"otra {monto}"


class Empty:
    def _only_private(self) -> None:
        pass

    VALUE = 42

    @property
    def prop(self) -> int:
        return 1


class Recorder(Middleware):
    def __init__(self, tag: str, log: list[str]) -> None:
        self.tag = tag
        self.log = log

    async def dispatch(self, func, /, *args, **kw):
        self.log.append(f"enter-{self.tag}")
        result = await func(*args, **kw)
        self.log.append(f"exit-{self.tag}")
        return result


class OnlyAvanzar(ToolMiddleware):
    def __init__(self, log: list[str]) -> None:
        super().__init__(include=["avanzar"])
        self.log = log

    async def dispatch(self, func, /, *args, **kw):
        self.log.append("enter-only")
        result = await func(*args, **kw)
        self.log.append("exit-only")
        return result


def _run_tool(capability: ToToolManagerCapability, name: str, **kwargs):
    """Execute a registered tool of ``capability`` synchronously."""

    async def runner():
        toolset = capability.get_toolset()
        tool = toolset.tools[name]
        result = tool.function(**kwargs)
        if hasattr(result, "__await__"):
            result = await result
        return result

    return asyncio.run(runner())


class TestEntityType:
    def test_defaults(self):
        carro = Carro()
        entity = Entity(entity=carro)
        assert entity.include is None
        assert entity.exclude is None
        assert entity.middleware == ()
        assert entity.prefix is None

    def test_normalizes_iterables_to_tuples(self):
        entity = Entity(entity=Carro(), include=["avanzar"], exclude=("recargar",))
        assert entity.include == ("avanzar",)
        assert entity.exclude == ("recargar",)
        assert entity.middleware == ()

    def test_rejects_string_include(self):
        with pytest.raises(TypeError):
            Entity(entity=Carro(), include="avanzar")  # type: ignore[arg-type]

    def test_rejects_string_exclude(self):
        with pytest.raises(TypeError):
            Entity(entity=Carro(), exclude="recargar")  # type: ignore[arg-type]

    def test_is_frozen(self):
        entity = Entity(entity=Carro())
        with pytest.raises(Exception):
            entity.entity = None  # type: ignore[misc]


class TestSourceForms:
    def test_plain_object_exposes_public_methods(self):
        capability = ToToolManagerCapability(sources=[Carro()])
        assert capability.tool_names == ("avanzar", "recargar", "sin_doc")

    def test_tuple_source_exposes_selected_methods(self):
        capability = ToToolManagerCapability(
            sources=[(Carro(), ["avanzar", "recargar"])]
        )
        assert capability.tool_names == ("avanzar", "recargar")

    def test_bound_method_source_exposes_single_method(self):
        carro = Carro()
        capability = ToToolManagerCapability(sources=[carro.avanzar])
        assert capability.tool_names == ("avanzar",)
        assert _run_tool(capability, "avanzar", distancia=10) == "avanzado 10"
        assert carro.km == 10

    def test_entity_source_with_include(self):
        capability = ToToolManagerCapability(
            sources=[Entity(entity=Carro(), include=["recargar"])]
        )
        assert capability.tool_names == ("recargar",)

    def test_entity_source_with_exclude(self):
        capability = ToToolManagerCapability(
            sources=[Entity(entity=Carro(), exclude=["recargar"])]
        )
        assert capability.tool_names == ("avanzar", "sin_doc")

    def test_entity_include_and_exclude_combined(self):
        capability = ToToolManagerCapability(
            sources=[
                Entity(
                    entity=Carro(),
                    include=["avanzar", "recargar"],
                    exclude=["recargar"],
                )
            ]
        )
        assert capability.tool_names == ("avanzar",)

    def test_include_duplicates_are_removed_keeping_order(self):
        capability = ToToolManagerCapability(
            sources=[(Carro(), ["recargar", "avanzar", "recargar"])]
        )
        assert capability.tool_names == ("recargar", "avanzar")

    def test_sources_are_stored_as_tuple(self):
        capability = ToToolManagerCapability(sources=[Carro()])
        assert isinstance(capability.sources, tuple)

    def test_multiple_sources_combined(self):
        capability = ToToolManagerCapability(
            sources=[
                (Carro(), ["avanzar"]),
                Persona().pagar,
            ]
        )
        assert capability.tool_names == ("avanzar", "pagar")


class TestSourceValidation:
    def test_class_source_is_rejected(self):
        with pytest.raises(InvalidSourceError) as exc_info:
            ToToolManagerCapability(sources=[Carro])
        assert exc_info.value.source_type == "class"
        assert "instance" in str(exc_info.value)

    def test_object_without_public_methods_is_rejected(self):
        with pytest.raises(InvalidSourceError) as exc_info:
            ToToolManagerCapability(sources=[Empty()])
        assert exc_info.value.source_type == "Empty"
        assert "no public methods" in str(exc_info.value)

    def test_private_bound_method_is_rejected(self):
        carro = Carro()
        with pytest.raises(InvalidSourceError) as exc_info:
            ToToolManagerCapability(sources=[carro._private])
        assert exc_info.value.source_type == "bound method"
        assert "_private" in str(exc_info.value)

    def test_malformed_tuple_is_rejected(self):
        with pytest.raises(InvalidSourceError) as exc_info:
            ToToolManagerCapability(sources=[(Carro(),)])  # type: ignore[list-item]
        assert "shape" in str(exc_info.value)

    def test_tuple_with_string_methods_is_rejected(self):
        with pytest.raises(InvalidSourceError) as exc_info:
            ToToolManagerCapability(sources=[(Carro(), "avanzar")])  # type: ignore[list-item]
        assert "iterable" in str(exc_info.value)

    def test_tuple_with_non_iterable_methods_is_rejected(self):
        with pytest.raises(InvalidSourceError):
            ToToolManagerCapability(sources=[(Carro(), 123)])  # type: ignore[list-item]

    def test_include_unknown_method_raises(self):
        with pytest.raises(UnknownEntityMethodError) as exc_info:
            ToToolManagerCapability(sources=[(Carro(), ["missing"])])
        error = exc_info.value
        assert error.entity_name == "Carro"
        assert error.method_name == "missing"
        assert "avanzar" in error.available
        assert "missing" in str(error)

    def test_include_non_callable_attribute_raises(self):
        with pytest.raises(UnknownEntityMethodError):
            ToToolManagerCapability(sources=[(Carro(), ["km"])])

    def test_exclude_everything_is_rejected(self):
        with pytest.raises(InvalidSourceError) as exc_info:
            ToToolManagerCapability(
                sources=[Entity(entity=Carro(), include=["avanzar"], exclude=["avanzar"])]
            )
        assert "No public methods remain" in str(exc_info.value)

    def test_bound_method_include_mismatch_raises(self):
        carro = Carro()
        with pytest.raises(UnknownEntityMethodError) as exc_info:
            ToToolManagerCapability(
                sources=[Entity(entity=carro.avanzar, include=["otro"])]
            )
        assert exc_info.value.entity_name == "Carro"
        assert exc_info.value.available == ("avanzar",)


class TestToolNamesAndPrefix:
    def test_conflicting_names_raise(self):
        with pytest.raises(ToolNameConflictError) as exc_info:
            ToToolManagerCapability(sources=[Persona(), OtraPersona()])
        assert exc_info.value.tool_name == "pagar"
        assert "prefix=True" in str(exc_info.value)

    def test_prefix_true_disambiguates(self):
        capability = ToToolManagerCapability(
            sources=[Persona(), OtraPersona()],
            prefix=True,
        )
        assert capability.tool_names == ("persona_pagar", "otrapersona_pagar")

    def test_prefix_applies_to_bound_method_owner(self):
        capability = ToToolManagerCapability(
            sources=[Carro().avanzar],
            prefix=True,
        )
        assert capability.tool_names == ("carro_avanzar",)

    def test_entity_prefix_overrides_capability_flag(self):
        capability = ToToolManagerCapability(
            sources=[
                Entity(entity=Persona(), prefix=False),
                Entity(entity=OtraPersona(), prefix=True),
            ],
            prefix=True,
        )
        assert capability.tool_names == ("pagar", "otrapersona_pagar")

    def test_explicit_entity_prefix_true(self):
        capability = ToToolManagerCapability(
            sources=[Entity(entity=Carro(), include=["avanzar"], prefix=True)],
            prefix=False,
        )
        assert capability.tool_names == ("carro_avanzar",)


class TestInstructions:
    def test_generated_instructions_list_tools(self):
        capability = ToToolManagerCapability(
            sources=[(Carro(), ["avanzar", "sin_doc"])]
        )
        instructions = capability.get_instructions()
        assert instructions is not None
        lines = instructions.splitlines()
        assert lines[0] == "You can act on live objects through these tools:"
        assert "- avanzar: Avanza el carro una distancia." in lines
        assert "- sin_doc" in lines

    def test_explicit_instructions_are_returned_verbatim(self):
        capability = ToToolManagerCapability(
            sources=[Carro()],
            instructions="Custom instructions",
        )
        assert capability.get_instructions() == "Custom instructions"

    def test_no_sources_yields_none_instructions(self):
        capability = ToToolManagerCapability()
        assert capability.tool_names == ()
        assert capability.get_instructions() is None

    def test_explicit_instructions_with_no_sources_still_returned(self):
        capability = ToToolManagerCapability(instructions="Only text")
        assert capability.get_instructions() == "Only text"


class TestMiddleware:
    def test_capability_middleware_wraps_all_tools(self):
        log: list[str] = []
        capability = ToToolManagerCapability(
            sources=[Carro()],
            middleware=[Recorder("cap", log)],
        )
        assert _run_tool(capability, "avanzar", distancia=1) == "avanzado 1"
        assert log == ["enter-cap", "exit-cap"]

    def test_entity_middleware_only_affects_its_tools(self):
        log: list[str] = []
        carro = Carro()
        capability = ToToolManagerCapability(
            sources=[
                Entity(entity=carro, include=["avanzar"], middleware=[Recorder("ent", log)]),
                (Persona(), ["pagar"]),
            ],
        )
        _run_tool(capability, "avanzar", distancia=1)
        assert log == ["enter-ent", "exit-ent"]
        log.clear()
        _run_tool(capability, "pagar", monto=1.0)
        assert log == []

    def test_entity_middleware_is_inner_capability_outer(self):
        log: list[str] = []
        capability = ToToolManagerCapability(
            sources=[
                Entity(entity=Carro(), include=["avanzar"], middleware=[Recorder("ent", log)])
            ],
            middleware=[Recorder("cap", log)],
        )
        _run_tool(capability, "avanzar", distancia=1)
        assert log == ["enter-cap", "enter-ent", "exit-ent", "exit-cap"]

    def test_tool_middleware_filters_by_method_name(self):
        log: list[str] = []
        capability = ToToolManagerCapability(
            sources=[Carro()],
            middleware=[OnlyAvanzar(log)],
        )
        _run_tool(capability, "avanzar", distancia=1)
        assert log == ["enter-only", "exit-only"]
        log.clear()
        assert _run_tool(capability, "recargar", cantidad=1) == "recargado 1"
        assert log == []

    def test_tool_middleware_uses_method_name_even_when_prefixed(self):
        log: list[str] = []
        capability = ToToolManagerCapability(
            sources=[Carro()],
            middleware=[OnlyAvanzar(log)],
            prefix=True,
        )
        _run_tool(capability, "carro_avanzar", distancia=1)
        assert log == ["enter-only", "exit-only"]

    def test_capability_rejects_invalid_middleware(self):
        with pytest.raises(InvalidMiddlewareError) as exc_info:
            ToToolManagerCapability(sources=[Carro()], middleware=["bad"])  # type: ignore[list-item]
        assert exc_info.value.got_type == "str"

    def test_entity_rejects_invalid_middleware(self):
        carro = Carro()
        with pytest.raises(InvalidMiddlewareError) as exc_info:
            ToToolManagerCapability(
                sources=[Entity(entity=carro, middleware=["bad"])]  # type: ignore[list-item]
            )
        assert exc_info.value.got_type == "str"


class TestToolset:
    def test_toolset_tools_have_expected_names_and_descriptions(self):
        capability = ToToolManagerCapability(sources=[(Carro(), ["avanzar", "sin_doc"])])
        toolset = capability.get_toolset()
        assert list(toolset.tools) == ["avanzar", "sin_doc"]
        assert toolset.tools["avanzar"].description == "Avanza el carro una distancia."
        assert toolset.tools["sin_doc"].description is None

    def test_tool_schema_comes_from_method_signature(self):
        capability = ToToolManagerCapability(sources=[(Carro(), ["avanzar"])])
        tool = capability.get_toolset().tools["avanzar"]
        schema = tool.function_schema.json_schema
        assert schema["properties"]["distancia"]["type"] == "integer"
        assert schema["required"] == ["distancia"]

    def test_get_toolset_returns_fresh_toolset(self):
        capability = ToToolManagerCapability(sources=[Carro()])
        first = capability.get_toolset()
        second = capability.get_toolset()
        assert first is not second
        assert list(first.tools) == list(second.tools)

    def test_tools_modify_live_object(self):
        carro = Carro()
        capability = ToToolManagerCapability(sources=[carro])
        _run_tool(capability, "avanzar", distancia=25)
        assert carro.km == 25


class TestApproval:
    def test_requires_approval_marks_every_tool(self):
        capability = ToToolManagerCapability(sources=[Carro()], requires_approval=True)
        toolset = capability.get_toolset()
        assert not isinstance(toolset, ApprovalRequiredToolset)
        assert toolset.tools["avanzar"].requires_approval is True
        assert toolset.tools["recargar"].requires_approval is True

    def test_default_does_not_require_approval(self):
        capability = ToToolManagerCapability(sources=[Carro()])
        toolset = capability.get_toolset()
        assert toolset.tools["avanzar"].requires_approval is False

    def test_entity_requires_approval_only_affects_its_tools(self):
        capability = ToToolManagerCapability(
            sources=[
                Entity(entity=Carro(), include=["avanzar"], requires_approval=True),
                (Persona(), ["pagar"]),
            ],
        )
        toolset = capability.get_toolset()
        assert toolset.tools["avanzar"].requires_approval is True
        assert toolset.tools["pagar"].requires_approval is False

    def test_capability_and_entity_flags_combine_with_or(self):
        capability = ToToolManagerCapability(
            sources=[Entity(entity=Carro(), include=["avanzar"], requires_approval=False)],
            requires_approval=True,
        )
        toolset = capability.get_toolset()
        assert toolset.tools["avanzar"].requires_approval is True

    def test_prefix_keeps_approval_flag(self):
        capability = ToToolManagerCapability(
            sources=[Entity(entity=Carro(), include=["avanzar"], requires_approval=True)],
            prefix=True,
        )
        toolset = capability.get_toolset()
        assert toolset.tools["carro_avanzar"].requires_approval is True

    def test_approval_required_func_wraps_toolset(self):
        def predicate(ctx, tool_def, args):
            return args.get("distancia", 0) > 5

        capability = ToToolManagerCapability(
            sources=[(Carro(), ["avanzar", "recargar"])],
            approval_required_func=predicate,
        )
        toolset = capability.get_toolset()
        assert isinstance(toolset, ApprovalRequiredToolset)
        assert toolset.approval_required_func is predicate
        assert list(toolset.wrapped.tools) == ["avanzar", "recargar"]

    def test_approval_required_func_with_requires_approval(self):
        def predicate(ctx, tool_def, args):
            return True

        capability = ToToolManagerCapability(
            sources=[Carro()],
            requires_approval=True,
            approval_required_func=predicate,
        )
        toolset = capability.get_toolset()
        assert isinstance(toolset, ApprovalRequiredToolset)
        assert toolset.wrapped.tools["avanzar"].requires_approval is True

    def test_invalid_approval_required_func_raises(self):
        with pytest.raises(ConfigurationError) as exc_info:
            ToToolManagerCapability(
                sources=[Carro()],
                approval_required_func="not-callable",  # type: ignore[arg-type]
            )
        assert "approval_required_func" in str(exc_info.value)
        assert "'str'" in str(exc_info.value)
