"""Configuration exceptions.

Hierarchy::

    ConfigurationError
    |- InvalidSourceError
    |- UnknownEntityMethodError
    |- ToolNameConflictError
    `- SelfDisableMiddlewareError
"""

from __future__ import annotations

from collections.abc import Sequence

from to_tool_manager.exception._ttm_error import TTMError


class ConfigurationError(TTMError):
    """Invalid configuration of a capability, entity, service or middleware."""


class InvalidSourceError(ConfigurationError):
    """A source cannot be exposed as tools.

    Raised when a source is a class instead of an instance, when a tuple
    source is malformed, or when an entity exposes no public methods.

    Attributes:
        source_type: Name of the offending source type.
        detail: Optional human-readable explanation.
    """

    def __init__(self, source_type: str, detail: str | None = None) -> None:
        self.source_type = source_type
        self.detail = detail
        message = f"Unsupported entity source of type '{source_type}'."
        if detail:
            message = f"{message} {detail}"
        super().__init__(message)


class UnknownEntityMethodError(ConfigurationError):
    """A requested method does not exist, is not public or is not callable.

    Attributes:
        entity_name: Class name of the entity that was inspected.
        method_name: The method name requested by the caller.
        available: Public method names the entity does expose.
    """

    def __init__(
        self,
        entity_name: str,
        method_name: str,
        available: Sequence[str] = (),
    ) -> None:
        self.entity_name = entity_name
        self.method_name = method_name
        self.available = tuple(available)
        available_text = ", ".join(self.available) or "<none>"
        super().__init__(
            f"'{method_name}' is not a public method of {entity_name}. "
            f"Available methods: {available_text}."
        )


class ToolNameConflictError(ConfigurationError):
    """Two exposed methods would register the same tool name.

    Attributes:
        tool_name: The duplicated tool name.
    """

    def __init__(self, tool_name: str, detail: str = "") -> None:
        self.tool_name = tool_name
        message = (
            f"Duplicate tool name '{tool_name}': more than one method would be exposed under it. "
            "Set prefix=True to prefix tool names with the class name, or restrict the methods."
        )
        if detail:
            message = f"{message} {detail}"
        super().__init__(message)


class SelfDisableMiddlewareError(ConfigurationError):
    """An object tries to disable a middleware it declares itself.

    Attributes:
        middleware_name: Name of the middleware that cannot be disabled.
    """

    def __init__(self, middleware_name: str) -> None:
        self.middleware_name = middleware_name
        super().__init__(
            f"Cannot disable middleware '{middleware_name}' in the same object that declares it. "
            "Disable it on the outer layer (the capability or ToToolManager) instead."
        )
