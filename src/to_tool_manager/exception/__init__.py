"""Custom exceptions for to_tool_manager.

All package exceptions inherit from :class:`TTMError`, so a single
``except TTMError`` catches them all while concrete subclasses allow
finer discrimination.

Hierarchy::

    TTMError
    |- ConfigurationError
    |   |- InvalidSourceError
    |   |- UnknownEntityMethodError
    |   |- ToolNameConflictError
    |   `- SelfDisableMiddlewareError
    |- ServiceError
    |- MiddlewareError
    |   `- InvalidMiddlewareError
    `- HitlError
        `- InvalidApprovalDecisionError
"""

from to_tool_manager.exception._ttm_error import TTMError
from to_tool_manager.exception.configuration import (
    ConfigurationError,
    InvalidSourceError,
    SelfDisableMiddlewareError,
    ToolNameConflictError,
    UnknownEntityMethodError,
)
from to_tool_manager.exception.hitl import HitlError, InvalidApprovalDecisionError
from to_tool_manager.exception.middleware import (
    InvalidMiddlewareError,
    MiddlewareError,
)
from to_tool_manager.exception.service import ServiceError

__all__ = [
    "TTMError",
    "ConfigurationError",
    "InvalidSourceError",
    "UnknownEntityMethodError",
    "ToolNameConflictError",
    "SelfDisableMiddlewareError",
    "ServiceError",
    "MiddlewareError",
    "InvalidMiddlewareError",
    "HitlError",
    "InvalidApprovalDecisionError",
]
