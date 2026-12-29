"""Decorator-style middleware for tool calls.

Two classes are provided:

- :class:`Middleware`: abstract base class. Subclass it and implement
  :meth:`dispatch`; calling an instance with a function returns an async
  wrapper that routes every call through ``dispatch``.
- :class:`ToolMiddleware`: same as ``Middleware`` plus ``include`` /
  ``exclude`` method-name filters.

Usage::

    class Audit(Middleware):
        async def dispatch(self, func, /, *args, **kw):
            print("before", args, kw)
            result = await func(*args, **kw)
            print("after", result)
            return result

    wrapped = Audit()(my_tool)
    await wrapped(1, 2)
"""

from __future__ import annotations

import inspect
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from functools import wraps
from typing import Any

from to_tool_manager.infra.types.main.service import Exclude, Include
from to_tool_manager.infra.types.main.signature import MethodsType


def _normalize_names(
    value: MethodsType | Include | Exclude | Iterable[str] | None,
    *,
    parameter: str,
) -> frozenset[str] | None:
    """Convert an include/exclude argument into a frozenset of names.

    ``Include`` and ``Exclude`` wrappers are iterables of names, so they are
    accepted wherever a plain iterable is.

    Raises:
        TypeError: If a bare string is passed (a common mistake that would
            otherwise be split into single-character names) or if the value
            is not iterable.
    """
    if value is None:
        return None
    if isinstance(value, (str, bytes)):
        raise TypeError(
            f"'{parameter}' must be an iterable of method names, not a string."
        )
    try:
        return frozenset(value)
    except TypeError as exc:
        raise TypeError(
            f"'{parameter}' must be an iterable of method names, got {type(value).__name__}."
        ) from exc


class Middleware(ABC):
    """Base middleware. Override :meth:`dispatch` to intercept tool calls.

    Calling an instance with a function decorates it::

        wrapped = MyMiddleware()(func)

    The returned wrapper is always ``async`` and routes through
    :meth:`dispatch`, which receives an awaitable callable for both sync and
    async targets. The original metadata and signature are preserved
    (``functools.wraps``), so pydantic-ai still derives the correct schema
    from the wrapped function.

    The concrete class name becomes :attr:`name`, which is what
    ``disable_middlewares`` matches on services.
    """

    _middleware_name: str = ""

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if "_middleware_name" not in cls.__dict__:
            cls._middleware_name = cls.__name__

    def __call__(self, func: Callable[..., Any]) -> Callable[..., Any]:
        """Return an async wrapper that sends every call through ``dispatch``.

        Precondition: ``func`` is callable (sync or async).
        Postcondition: the returned wrapper is a coroutine function with the
        same ``__name__``, ``__doc__``, annotations and signature as ``func``.

        Args:
            func: Function or bound method to wrap.

        Returns:
            The decorated async wrapper.
        """

        async def _invoke(*args: Any, **kwargs: Any) -> Any:
            result = func(*args, **kwargs)
            if inspect.isawaitable(result):
                return await result
            return result

        @wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            result = self.dispatch(_invoke, *args, **kwargs)
            if inspect.isawaitable(result):
                return await result
            return result

        return wrapper

    @staticmethod
    async def call_func(func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Await a sync or async callable.

        Helper to invoke a sync-or-async target from inside ``dispatch``::

            return await self.call_func(func, *args, **kwargs)

        Args:
            func: Callable to invoke.
            *args: Positional arguments forwarded to ``func``.
            **kwargs: Keyword arguments forwarded to ``func``.

        Returns:
            The resolved return value of ``func``.
        """
        result = func(*args, **kwargs)
        if inspect.isawaitable(result):
            return await result
        return result

    @property
    def name(self) -> str:
        """Middleware name, defaulting to the concrete class name."""
        return self._middleware_name

    @abstractmethod
    async def dispatch(self, func: Callable[..., Any], /, *args: Any, **kw: Any) -> Any:
        """Intercept a call to ``func``.

        Precondition: ``func`` is awaitable, so ``await func(*args, **kw)``
        works for both sync and async targets.
        Postcondition: returns the result that reaches the caller (possibly
        transformed, short-circuited or replaced by an error).

        Args:
            func: Awaitable callable wrapping the original target.
            *args: Positional arguments of the tool call.
            **kw: Keyword arguments of the tool call.
        """
        ...


class ToolMiddleware(Middleware):
    """Middleware with method-name filtering via ``include`` / ``exclude``.

    Subclass and override :meth:`dispatch` exactly like :class:`Middleware`.

    The filters decide whether the middleware wraps a given method at build
    time; methods that are not allowed simply skip this middleware and remain
    available without it.

    Rules:

    - ``include`` takes priority over ``exclude``: when ``include`` is set,
      only the listed methods pass and ``exclude`` is ignored.
    - When only ``exclude`` is set, every method except the listed ones passes.
    - When neither is set, every method passes.

    Usage::

        class Audit(ToolMiddleware):
            async def dispatch(self, func, /, *args, **kw):
                return await func(*args, **kw)

        svc = Service(
            name="Order",
            service=Order,
            instructions="Order management",
            middleware=[Audit(include=["create", "list"])],
        )
    """

    __slots__ = ("__include", "__exclude")

    def __init__(
        self,
        include: MethodsType | Include | None = None,
        exclude: MethodsType | Exclude | None = None,
    ) -> None:
        """Initialize the filters.

        Args:
            include: Only these method names are intercepted.
            exclude: Every method except these names is intercepted.

        Raises:
            TypeError: If ``include`` or ``exclude`` is a bare string.
        """
        super().__init__()
        self.__include = _normalize_names(include, parameter="include")
        self.__exclude = _normalize_names(exclude, parameter="exclude")

    @property
    def include(self) -> frozenset[str] | None:
        """Included method names as a frozenset, or ``None`` when unset."""
        return self.__include

    @property
    def exclude(self) -> frozenset[str] | None:
        """Excluded method names as a frozenset, or ``None`` when unset."""
        return self.__exclude

    def is_allowed(self, method_name: str) -> bool:
        """Return whether the middleware should wrap ``method_name``.

        Precondition: ``method_name`` is a string.
        Postcondition: ``True`` if the middleware applies to the method.

        Args:
            method_name: Name of the method being bound.

        Returns:
            ``True`` when the method passes the filters.
        """
        # include takes priority over exclude
        if self.__include is not None:
            return method_name in self.__include
        if self.__exclude is not None:
            return method_name not in self.__exclude
        return True
