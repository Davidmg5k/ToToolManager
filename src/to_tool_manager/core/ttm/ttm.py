"""Composite capability that bundles entity exposure with extra capabilities."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic_ai.capabilities import AbstractCapability, CombinedCapability

from to_tool_manager.core.middleware.middleware import Middleware
from to_tool_manager.core.ttm.capability import ToToolManagerCapability
from to_tool_manager.core.ttm.types import EntitySource
from to_tool_manager.infra.types.main.signature import ApprovalRequiredFunc


@dataclass
class ToToolManager(CombinedCapability[Any]):
    """A ready-to-attach pydantic-ai capability for entity-based tools.

    ``ToToolManager`` composes:

    1. one :class:`ToToolManagerCapability` exposing the methods of
       ``entities`` as tools;
    2. every capability passed in ``extras``, in order.

    Because it is a :class:`~pydantic_ai.capabilities.CombinedCapability`, it
    can be passed directly to ``Agent(capabilities=[...])`` and combined with
    any pydantic-ai capability. In particular, pydantic-ai's ``Hooks``
    capability can be supplied in ``extras`` to register
    ``before_tool_execute`` / ``after_tool_execute`` / ``wrap_tool_execute`` /
    ``on_tool_execute_error`` hooks (optionally filtered by ``tools=[...]``)::

        hooks = Hooks()

        @hooks.on.before_tool_execute(tools=["avanzar"])
        async def guard(ctx, *, call, tool_def, args):
            if args["distancia"] > 200:
                raise ModelRetry("too far")
            return args

        agent = Agent(model, capabilities=[ToToolManager(entities=[car], extras=[hooks])])

    Put :class:`~to_tool_manager.HumanInTheLoopCapability` in ``extras`` to
    resolve approval requests inline with the library's HITL coordinator, or
    finish the run with ``DeferredToolRequests`` to approve later.

    Args:
        entities: Objects, bound methods, ``(object, methods)`` tuples or
            :class:`Entity` instances whose public methods are exposed.
        instructions: Instructions for the LLM. When ``None``, a summary of
            the exposed tools is generated.
        middleware: Decorator-style middleware applied to every exposed
            method (subject to ``ToolMiddleware`` filters).
        prefix: When ``True``, prefix tool names with the lowercase class
            name of their entity.
        requires_approval: When ``True``, every exposed tool requires human
            approval before running. An :class:`Entity` may also opt in.
        approval_required_func: Optional predicate ``(ctx, tool_def, args) ->
            bool`` deciding per call whether approval is required.
        extras: Additional pydantic-ai capabilities composed after the entity
            capability (for example ``Hooks`` or
            :class:`~to_tool_manager.HumanInTheLoopCapability`).
    """

    entities: Sequence[EntitySource] = ()
    instructions: str | None = None
    middleware: Sequence[Middleware] = ()
    prefix: bool = False
    requires_approval: bool = False
    approval_required_func: ApprovalRequiredFunc | None = None
    extras: Sequence[AbstractCapability[Any]] = ()
    capabilities: Sequence[AbstractCapability[Any]] = field(init=False)

    def __post_init__(self) -> None:
        self.entities = tuple(self.entities)
        self.middleware = tuple(self.middleware)
        self.extras = tuple(self.extras)
        self.capabilities = [
            ToToolManagerCapability(
                sources=self.entities,
                instructions=self.instructions,
                middleware=self.middleware,
                prefix=self.prefix,
                requires_approval=self.requires_approval,
                approval_required_func=self.approval_required_func,
            ),
            *self.extras,
        ]
        super().__post_init__()

    @property
    def tool_names(self) -> tuple[str, ...]:
        """Tool names exposed by the entity capability, in registration order."""
        names: list[str] = []
        for capability in self.capabilities:
            if isinstance(capability, ToToolManagerCapability):
                names.extend(capability.tool_names)
        return tuple(names)
