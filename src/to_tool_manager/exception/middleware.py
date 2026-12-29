"""Middleware exceptions.

Hierarchy::

    MiddlewareError
    `- InvalidMiddlewareError
"""

from to_tool_manager.exception._ttm_error import TTMError


class MiddlewareError(TTMError):
    """Error related to middleware configuration or execution."""


class InvalidMiddlewareError(MiddlewareError):
    """A middleware list contains an object that is not a Middleware.

    Attributes:
        got_type: Name of the offending object's type.
    """

    def __init__(self, got_type: str) -> None:
        self.got_type = got_type
        super().__init__(f"Expected a Middleware instance, got '{got_type}'.")
