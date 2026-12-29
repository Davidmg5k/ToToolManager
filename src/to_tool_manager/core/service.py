"""Class-based service that becomes a pydantic-ai ``Capability``."""

from __future__ import annotations

import inspect
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic_ai import Capability
from pydantic_ai.tools import Tool
from pydantic_ai.toolsets import ApprovalRequiredToolset, FunctionToolset

from to_tool_manager.core.middleware.middleware import Middleware, ToolMiddleware
from to_tool_manager.core.shared.discover import MethodMeta, discover_methods
from to_tool_manager.core.shared.tool_factory import make_tool
from to_tool_manager.exception import (
    ConfigurationError,
    InvalidMiddlewareError,
    SelfDisableMiddlewareError,
)
from to_tool_manager.infra.types.main.service import Exclude, Include
from to_tool_manager.infra.types.main.signature import (
    ApprovalRequiredFunc,
    MethodsType,
)


@dataclass(slots=True)
class Service:
    """Declaration of one class (or instance) whose public methods become LLM tools.

    A service is not a pydantic-ai type by itself: call
    :meth:`build_as_capability` to obtain a ``Capability`` to attach to an
    ``Agent``. The capability owns the live instance (created from the class
    with ``args``/``kwargs`` or the instance passed as ``service``), so tools
    call it directly and no dependency container or ``deps`` passing is needed.

    Precondition: ``service`` is a class or an already-created instance; its
    public methods may be sync or async and must be declared in its own body
    (inherited methods are not discovered). When ``service`` is an instance,
    ``args`` and ``kwargs`` must be empty.
    Postcondition: :meth:`build_as_capability` returns a ``Capability`` with
    one tool per allowed method; :attr:`instance` exposes the live instance.

    Args:
        name: Unique service identifier. Used as the ``Capability`` id and as
            the namespace in wrapper ``__qualname__`` values.
        service: Class to wrap (instantiated once as ``service(*args, **kwargs)``
            on first :attr:`instance` access) or a ready instance.
        instructions: Guidance for the LLM about when to use this service.
            Optional; ``None`` adds no instructions.
        middleware: Decorator-style middlewares for this service. Plain
            ``Middleware`` applies to every method; ``ToolMiddleware`` applies
            only to the methods it allows.
        disable_middlewares: Names of middlewares (matched against
            ``Middleware.name``) inherited from an outer layer that must be
            skipped for this service. Naming a middleware declared on the
            service itself raises :class:`SelfDisableMiddlewareError`.
        include: Method names to expose. When set, only these methods are
            discovered.
        exclude: Method names to skip. Applied after ``include``.
        args: Positional arguments for ``service.__init__``.
        kwargs: Keyword arguments for ``service.__init__``.
        defer_loading: When ``True``, the capability's tools are deferred and
            the model must load the capability first. Defaults to ``False``
            so the tools are immediately available.
        requires_approval: When ``True``, every exposed method requires human
            approval before running (pydantic-ai deferred approval). Resolve
            it inline with :class:`~to_tool_manager.HumanInTheLoopCapability`
            or let the run pause with ``DeferredToolRequests``.
        approval_required_func: Optional predicate ``(ctx, tool_def, args) ->
            bool`` deciding per call whether approval is required (same
            contract as pydantic-ai's
            ``ApprovalRequiredToolset.approval_required_func``). When set,
            the tools are wrapped in ``ApprovalRequiredToolset``.

    Raises:
        InvalidMiddlewareError: If ``middleware`` contains a non-Middleware.
        SelfDisableMiddlewareError: If ``disable_middlewares`` names one of
            this service's own middlewares.
        ConfigurationError: If ``approval_required_func`` is neither callable
            nor ``None``, or if ``args``/``kwargs`` are given with a ready
            instance.
    """

    name: str
    service: type | object
    instructions: str | None = None
    middleware: list[Middleware] | None = field(default_factory=list)
    disable_middlewares: tuple[str, ...] = field(default_factory=tuple)
    include: MethodsType | Include | None = None
    exclude: MethodsType | Exclude | None = None
    args: tuple[Any, ...] = field(default_factory=tuple)
    kwargs: dict[str, Any] = field(default_factory=dict)
    defer_loading: bool = False
    requires_approval: bool = False
    approval_required_func: ApprovalRequiredFunc | None = None
    _instance: Any = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._validate_middlewares(self.middleware)
        self._validate_no_self_disable()
        if self.approval_required_func is not None and not callable(
            self.approval_required_func
        ):
            raise ConfigurationError(
                "'approval_required_func' must be callable or None, got "
                f"'{type(self.approval_required_func).__name__}'."
            )
        if not isinstance(self.service, type) and (self.args or self.kwargs):
            raise ConfigurationError(
                "'args' and 'kwargs' are only valid when 'service' is a class."
            )

    @property
    def instance(self) -> Any:
        """Live service instance.

        When ``service`` is a class, it is instantiated once on first access
        as ``service(*args, **kwargs)`` and reused afterwards. When
        ``service`` is already an instance, that instance is returned as-is.
        """
        if not isinstance(self.service, type):
            return self.service
        if self._instance is None:
            self._instance = self.service(*self.args, **self.kwargs)
        return self._instance

    def _service_class(self) -> type:
        """Class whose methods are discovered (the class itself or its type)."""
        return self.service if isinstance(self.service, type) else type(self.service)

    @staticmethod
    def _validate_middlewares(middlewares: Sequence[object] | None) -> None:
        for middleware in middlewares or ():
            if not isinstance(middleware, Middleware):
                raise InvalidMiddlewareError(type(middleware).__name__)

    def _validate_no_self_disable(self) -> None:
        if not self.middleware or not self.disable_middlewares:
            return
        disable_set = set(self.disable_middlewares)
        for middleware in self.middleware:
            if middleware.name in disable_set:
                raise SelfDisableMiddlewareError(middleware.name)

    def add_middleware(self, middleware: Middleware) -> None:
        """Append a middleware to this service's list.

        Precondition: ``middleware`` is a :class:`Middleware` instance.
        Postcondition: ``middleware`` is the last element of ``self.middleware``,
        creating the list when it was ``None``.

        Args:
            middleware: Middleware instance to append.

        Raises:
            InvalidMiddlewareError: If ``middleware`` is not a Middleware.
            SelfDisableMiddlewareError: If disabled on this same service.
        """
        if not isinstance(middleware, Middleware):
            raise InvalidMiddlewareError(type(middleware).__name__)
        if middleware.name in set(self.disable_middlewares):
            raise SelfDisableMiddlewareError(middleware.name)
        if self.middleware is None:
            self.middleware = []
        self.middleware.append(middleware)

    def _allows(self, method_name: str) -> bool:
        if self.include is not None and method_name not in set(self.include):
            return False
        if self.exclude is not None and method_name in set(self.exclude):
            return False
        return True

    def build_as_capability(
        self,
        *,
        middleware: Sequence[Middleware] | None = None,
    ) -> Capability[Any]:
        """Convert the service into a pydantic-ai ``Capability``.

        Flow per discovered method: filter by ``include``/``exclude``, wrap
        with each applicable middleware (service middleware first, then the
        outer ``middleware`` layer; the last middleware in each list is the
        outermost), then build the tool wrapper. Each tool carries
        ``requires_approval`` from the service; when
        ``approval_required_func`` is set the tools are wrapped in
        ``ApprovalRequiredToolset``.

        Precondition: ``self.service`` is a class or instance.
        Postcondition: returns ``Capability(id=self.name,
        instructions=self.instructions,
        defer_loading=self.defer_loading)`` holding one ``Tool`` per allowed
        method, each closed over :attr:`instance`. A class with no allowed
        methods yields a capability with no tools; a class is instantiated on
        first use.

        Args:
            middleware: Extra outer-layer middleware (for example global
                middleware shared by several services). Names listed in
                ``self.disable_middlewares`` are skipped.

        Returns:
            The pydantic-ai capability to attach to an ``Agent``.
        """
        self._validate_middlewares(middleware)

        instance = self.instance
        own = list(self.middleware or ())
        disabled = set(self.disable_middlewares)
        outer = [mw for mw in (middleware or ()) if mw.name not in disabled]

        tools: list[Tool[Any]] = []
        for method_meta in discover_methods(self._service_class()):
            if not self._allows(method_meta.name):
                continue

            func: Any = method_meta.func
            for layer in (own, outer):
                for mw in layer:
                    if isinstance(mw, ToolMiddleware) and not mw.is_allowed(method_meta.name):
                        continue
                    func = mw(func)

            decorated_meta = MethodMeta(
                name=method_meta.name,
                func=func,
                is_async=inspect.iscoroutinefunction(func),
                docstring=method_meta.docstring,
                parameters=method_meta.parameters,
                return_annotation=method_meta.return_annotation,
            )
            tools.append(
                Tool(
                    make_tool(self.name, decorated_meta, instance),
                    requires_approval=self.requires_approval,
                )
            )

        if self.approval_required_func is None:
            return Capability(
                id=self.name,
                instructions=self.instructions,
                tools=tools,
                defer_loading=self.defer_loading,
            )

        toolset = FunctionToolset(
            tools,
            requires_approval=self.requires_approval,
            id=self.name,
        )
        wrapped = ApprovalRequiredToolset(
            wrapped=toolset,
            approval_required_func=self.approval_required_func,
        )
        return Capability(
            id=self.name,
            instructions=self.instructions,
            toolsets=[wrapped],
            defer_loading=self.defer_loading,
        )
