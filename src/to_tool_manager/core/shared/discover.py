"""Discovery of the public methods a service class declares."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class MethodMeta:
    """Metadata of a discovered service method.

    Attributes:
        name: Method name as declared on the class.
        func: The raw function object found in the class body.
        is_async: Whether calling the method returns a coroutine.
        docstring: Cleaned docstring of the method, if any.
        parameters: Signature parameters with ``self`` already removed and
            annotations resolved to real types when possible.
        return_annotation: Resolved return annotation (``NoneType`` default).
    """

    name: str
    func: Callable[..., Any]
    is_async: bool
    docstring: str | None
    parameters: dict[str, inspect.Parameter]
    return_annotation: Any = type(None)


def _resolved_signature(func: Callable[..., Any]) -> inspect.Signature:
    """Return the signature of ``func`` with string annotations evaluated.

    Modules using ``from __future__ import annotations`` store annotations as
    strings. pydantic-ai later resolves them with ``get_type_hints`` against
    the wrapper function's globals, which is not the user's module. Resolving
    them here, in the function's own globals, keeps the JSON schema correct.

    Falls back to the unresolved signature when an annotation cannot be
    evaluated (for example names imported only under ``TYPE_CHECKING``).
    """
    try:
        return inspect.signature(func, eval_str=True)
    except Exception:  # noqa: BLE001 - unresolvable annotation: keep raw signature
        return inspect.signature(func)


def discover_methods(service_class: type) -> list[MethodMeta]:
    """Discover the public methods declared directly on ``service_class``.

    Rules (all must hold for a member to be kept):

    - Name does not start with ``_`` (excludes private and dunder methods).
    - Member is a function, not a class attribute, property or nested class.
    - Member is defined in the class body itself; methods inherited from a
      base class are not exposed.
    - ``self`` is removed from the parameter list.

    Precondition: ``service_class`` is a class.
    Postcondition: returns one :class:`MethodMeta` per public method declared
    in ``service_class.__dict__``, in ``inspect.getmembers`` order.

    Args:
        service_class: Class whose public methods should be discovered.

    Returns:
        List of :class:`MethodMeta` entries, possibly empty.
    """
    methods: list[MethodMeta] = []
    for name, func in inspect.getmembers(service_class, predicate=inspect.isfunction):
        if name.startswith("_"):
            continue

        # Only methods defined in the class itself (not inherited from bases).
        if name not in service_class.__dict__:
            continue

        sig = _resolved_signature(func)
        params = {k: v for k, v in sig.parameters.items() if k != "self"}
        return_annotation = (
            type(None)
            if sig.return_annotation is inspect.Signature.empty
            else sig.return_annotation
        )

        methods.append(
            MethodMeta(
                name=name,
                func=func,
                is_async=inspect.iscoroutinefunction(func),
                docstring=inspect.getdoc(func),
                parameters=params,
                return_annotation=return_annotation,
            )
        )

    return methods
