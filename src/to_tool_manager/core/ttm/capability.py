"""Capability that exposes the methods of live Python objects as tools."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.toolsets import (
    AbstractToolset,
    ApprovalRequiredToolset,
    FunctionToolset,
)

from to_tool_manager.core.middleware.middleware import Middleware, ToolMiddleware
from to_tool_manager.core.ttm.types import Entity, EntitySource
from to_tool_manager.exception import (
    ConfigurationError,
    InvalidMiddlewareError,
    InvalidSourceError,
    ToolNameConflictError,
    UnknownEntityMethodError,
)
from to_tool_manager.infra.types.main.signature import ApprovalRequiredFunc


@dataclass(frozen=True, slots=True)
class _ResolvedMethod:
    """One method selected for exposure, before middleware is applied."""

    tool_name: str
    method_name: str
    func: Callable[..., Any]
    description: str | None


def _normalize_source(item: EntitySource) -> Entity:
    """Turn any accepted source form into an :class:`Entity`.

    Raises:
        InvalidSourceError: If a tuple source is not ``(entity, method_names)``.
    """
    if isinstance(item, Entity):
        return item
    if isinstance(item, tuple):
        if len(item) != 2:
            raise InvalidSourceError(
                "tuple",
                "A tuple source must have the shape (entity, [method_names]).",
            )
        obj, methods = item
        if isinstance(methods, (str, bytes)) or not isinstance(methods, Iterable):
            raise InvalidSourceError(
                "tuple",
                "The second element of a tuple source must be an iterable of method names.",
            )
        return Entity(entity=obj, include=tuple(methods))
    return Entity(entity=item)


def _validate_middlewares(middlewares: Sequence[object]) -> None:
    """Ensure every item is a Middleware instance.

    Raises:
        InvalidMiddlewareError: If an item is not a :class:`Middleware`.
    """
    for middleware in middlewares:
        if not isinstance(middleware, Middleware):
            raise InvalidMiddlewareError(type(middleware).__name__)


def _owner_label(obj: object) -> str:
    """Return the lowercase class name used as prefix for an entity's tools."""
    owner = obj.__self__ if inspect.ismethod(obj) else obj
    if inspect.isclass(owner):
        return owner.__name__.lower()
    return type(owner).__name__.lower()


def _entity_label(entity: object) -> str:
    """Human-readable entity type name used in error messages."""
    if inspect.isclass(entity):
        return entity.__name__
    if inspect.ismethod(entity):
        owner = entity.__self__
        return owner.__name__ if inspect.isclass(owner) else type(owner).__name__
    return type(entity).__name__


def _public_methods(obj: object) -> dict[str, Callable[..., Any]]:
    """Return the public bound methods of ``obj`` (inherited ones included)."""
    return {
        name: member
        for name, member in inspect.getmembers(obj, predicate=inspect.ismethod)
        if not name.startswith("_")
    }


def _select_methods(source: Entity, label: str) -> list[tuple[str, Callable[..., Any]]]:
    """Resolve the (method_name, bound_method) pairs selected by ``source``.

    Raises:
        InvalidSourceError: If the source cannot be exposed (class instead of
            instance, no public methods, or nothing left after filters).
        UnknownEntityMethodError: If ``include`` names a method that does not
            exist or is not a public bound method.
    """
    obj = source.entity

    if inspect.ismethod(obj):
        available = {obj.__name__: obj}
        if obj.__name__.startswith("_"):
            raise InvalidSourceError(
                "bound method",
                f"'{obj.__name__}' is private; only public methods can be exposed.",
            )
    else:
        if inspect.isclass(obj):
            raise InvalidSourceError(
                "class",
                "Pass an instance of the class instead of the class itself.",
            )
        available = _public_methods(obj)
        if not available:
            raise InvalidSourceError(
                _entity_label(obj),
                "It exposes no public methods.",
            )

    if source.include is not None:
        selected: list[str] = []
        for method_name in source.include:
            if method_name not in available:
                raise UnknownEntityMethodError(
                    label, method_name, sorted(available)
                )
            selected.append(method_name)
        # Remove duplicates while preserving the caller's order.
        selected = list(dict.fromkeys(selected))
    else:
        selected = list(available)

    excluded = set(source.exclude or ())
    selected = [name for name in selected if name not in excluded]

    if not selected:
        raise InvalidSourceError(
            label,
            "No public methods remain after applying include/exclude filters.",
        )

    return [(method_name, available[method_name]) for method_name in selected]


def _apply_middleware(
    func: Callable[..., Any],
    method_name: str,
    middlewares: Sequence[Middleware],
) -> Callable[..., Any]:
    """Wrap ``func`` with each middleware that applies to ``method_name``.

    Middlewares are applied in list order, so the last middleware in the list
    is the outermost one and runs first.
    """
    for middleware in middlewares:
        if isinstance(middleware, ToolMiddleware) and not middleware.is_allowed(method_name):
            continue
        func = middleware(func)
    return func


@dataclass
class ToToolManagerCapability(AbstractCapability[Any]):
    """Expose the public methods of live objects as pydantic-ai tools.

    Each source contributes bound methods as tools. Schemas are derived by
    pydantic-ai from each method's signature, type hints and docstring, so the
    tools operate directly on the live objects you pass in - no dependency
    container is needed.

    The capability is a standard pydantic-ai
    :class:`~pydantic_ai.capabilities.AbstractCapability`, so it composes with
    any other capability (for example ``pydantic_ai.capabilities.Hooks`` for
    ``before_tool_execute`` / ``after_tool_execute`` /
    ``wrap_tool_execute`` / ``on_tool_execute_error`` hooks), and it can be
    subclassed to override those hooks.

    Decorator-style :class:`Middleware` / :class:`ToolMiddleware` instances
    listed in ``middleware`` wrap the exposed methods directly.

    Tools can require human approval through pydantic-ai's native deferred
    approval flow: set ``requires_approval=True`` (all tools, or per
    :class:`Entity`) and/or pass an ``approval_required_func`` predicate to
    decide per call. Resolve the pending approval inline with
    :class:`~to_tool_manager.HumanInTheLoopCapability` in ``extras``, or let
    the run pause with a ``DeferredToolRequests`` output.

    Args:
        sources: Objects, bound methods, ``(object, methods)`` tuples or
            :class:`Entity` instances to expose.
        instructions: Instructions for the LLM. When ``None``, a short summary
            listing each tool and its docstring's first line is generated.
        middleware: Decorator-style middlewares applied to every exposed
            method (subject to ``ToolMiddleware`` filters). Applied after
            entity-level middleware, so they are the outermost layer.
        prefix: When ``True``, tool names are prefixed with the lowercase class
            name of their entity (``carro_avanzar``), which avoids conflicts
            when two entities share method names.
        requires_approval: When ``True``, every exposed tool requires human
            approval before running. An entity can also opt in with
            :attr:`Entity.requires_approval`; both are combined with ``or``.
        approval_required_func: Optional predicate
            ``(ctx, tool_def, args) -> bool`` deciding per call whether
            approval is required (same contract as pydantic-ai's
            ``ApprovalRequiredToolset.approval_required_func``). When set, the
            toolset is wrapped in ``ApprovalRequiredToolset``; the predicate
            receives the validated call arguments.

    Raises:
        InvalidSourceError: If a source is invalid or exposes no methods.
        UnknownEntityMethodError: If an ``include`` names a missing method.
        ToolNameConflictError: If two methods map to the same tool name.
        InvalidMiddlewareError: If a middleware is not a ``Middleware``.
        ConfigurationError: If ``approval_required_func`` is neither callable
            nor ``None``.
    """

    sources: Sequence[EntitySource] = ()
    instructions: str | None = None
    middleware: Sequence[Middleware] = ()
    prefix: bool = False
    requires_approval: bool = False
    approval_required_func: ApprovalRequiredFunc | None = None
    _registered: dict[str, Callable[..., Any]] = field(
        init=False, repr=False, default_factory=dict
    )
    _descriptions: dict[str, str | None] = field(
        init=False, repr=False, default_factory=dict
    )
    _approval: dict[str, bool] = field(
        init=False, repr=False, default_factory=dict
    )

    def __post_init__(self) -> None:
        self.sources = tuple(self.sources)
        self.middleware = tuple(self.middleware)
        _validate_middlewares(self.middleware)
        if self.approval_required_func is not None and not callable(
            self.approval_required_func
        ):
            raise ConfigurationError(
                "'approval_required_func' must be callable or None, got "
                f"'{type(self.approval_required_func).__name__}'."
            )
        self._build_registry()

    def _build_registry(self) -> None:
        registered: dict[str, Callable[..., Any]] = {}
        descriptions: dict[str, str | None] = {}
        approval: dict[str, bool] = {}

        for raw_source in self.sources:
            source = _normalize_source(raw_source)
            _validate_middlewares(source.middleware)

            label = _entity_label(source.entity)
            use_prefix = self.prefix if source.prefix is None else source.prefix
            prefix_label = _owner_label(source.entity)
            entity_approval = self.requires_approval or source.requires_approval

            for method_name, method in _select_methods(source, label):
                tool_name = f"{prefix_label}_{method_name}" if use_prefix else method_name
                if tool_name in registered:
                    raise ToolNameConflictError(tool_name)

                func = _apply_middleware(method, method_name, source.middleware)
                func = _apply_middleware(func, method_name, self.middleware)

                registered[tool_name] = func
                approval[tool_name] = entity_approval
                doc = inspect.getdoc(method)
                descriptions[tool_name] = doc.splitlines()[0].strip() if doc else None

        self._registered = registered
        self._descriptions = descriptions
        self._approval = approval

    @property
    def tool_names(self) -> tuple[str, ...]:
        """Tool names exposed by this capability, in registration order."""
        return tuple(self._registered)

    def get_instructions(self) -> str | None:
        """Return explicit instructions or a generated tool summary."""
        if self.instructions is not None:
            return self.instructions
        if not self._registered:
            return None
        lines = ["You can act on live objects through these tools:"]
        for name in self._registered:
            description = self._descriptions.get(name)
            lines.append(f"- {name}: {description}" if description else f"- {name}")
        return "\n".join(lines)

    def get_toolset(self) -> AbstractToolset[Any]:
        """Build a fresh toolset with the exposed methods.

        Postcondition: returns a :class:`FunctionToolset` whose tools carry
        the ``requires_approval`` flag of their entity/capability, wrapped in
        ``ApprovalRequiredToolset`` when ``approval_required_func`` is set.
        """
        toolset: FunctionToolset[Any] = FunctionToolset()
        for name, func in self._registered.items():
            toolset.add_function(
                func,
                takes_ctx=False,
                name=name,
                requires_approval=self._approval.get(name, False),
            )
        if self.approval_required_func is not None:
            return ApprovalRequiredToolset(
                wrapped=toolset,
                approval_required_func=self.approval_required_func,
            )
        return toolset
