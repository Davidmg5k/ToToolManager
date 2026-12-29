"""Entity source specifications for :class:`ToToolManagerCapability`."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from to_tool_manager.core.middleware.middleware import Middleware


@dataclass(frozen=True, slots=True)
class Entity:
    """Specification of one object whose methods are exposed as tools.

    A source passed to :class:`~to_tool_manager.core.ttm.capability.ToToolManagerCapability`
    can be:

    - a plain object: every public method becomes a tool;
    - a bound method (``instance.method``): that single method becomes a tool;
    - a tuple ``(object, [method_names])``: only those methods are exposed;
    - an :class:`Entity` instance: explicit control over ``include``,
      ``exclude``, ``middleware`` and ``prefix``.

    Args:
        entity: Object instance (or bound method) to expose.
        include: Method names to expose. When set, only these methods are
            considered.
        exclude: Method names to skip. Applied after ``include``.
        middleware: Decorator-style middlewares applied only to the methods
            of this entity, before the capability-level middleware.
        prefix: Override the capability-level ``prefix`` flag for this entity.
            ``None`` inherits the capability setting.
        requires_approval: When ``True``, the tools of this entity require
            human approval before running (pydantic-ai deferred approval).
            Combined with the capability-level flag using logical ``or``.

    Attributes:
        include: Normalized tuple of included method names, or ``None``.
        exclude: Normalized tuple of excluded method names, or ``None``.
        middleware: Normalized tuple of middleware instances.
    """

    entity: object
    include: Sequence[str] | None = None
    exclude: Sequence[str] | None = None
    middleware: Sequence[Middleware] = ()
    prefix: bool | None = None
    requires_approval: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "middleware", tuple(self.middleware))
        if self.include is not None:
            if isinstance(self.include, (str, bytes)):
                raise TypeError("'include' must be an iterable of method names, not a string.")
            object.__setattr__(self, "include", tuple(self.include))
        if self.exclude is not None:
            if isinstance(self.exclude, (str, bytes)):
                raise TypeError("'exclude' must be an iterable of method names, not a string.")
            object.__setattr__(self, "exclude", tuple(self.exclude))


#: Accepted source forms for a capability.
EntitySource = Entity | tuple[object, Iterable[str]] | object
