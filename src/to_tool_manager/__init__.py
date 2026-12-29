"""to_tool_manager -- expose Python objects and classes as pydantic-ai tools.

The library has two complementary entry points, both built on pydantic-ai
capabilities:

- Entity based: :class:`ToToolManager` (a ``CombinedCapability``) wraps
  :class:`ToToolManagerCapability` and exposes the public methods of live
  objects as tools. It composes with any pydantic-ai capability - pass
  ``Hooks`` in ``extras`` for ``before_tool_execute`` /
  ``after_tool_execute`` / ``wrap_tool_execute`` / ``on_tool_execute_error``
  hooks - and accepts decorator-style :class:`Middleware` /
  :class:`ToolMiddleware` instances.
- Class based: :class:`Service` wraps a class (or a ready instance) and
  builds a pydantic-ai ``Capability`` with one tool per public method; the
  capability owns the live instance, so tools need no dependency container.

Human-in-the-loop approval is integrated with pydantic-ai's native deferred
approval flow:

- mark tools with ``requires_approval=True`` or an ``approval_required_func``
  predicate (on :class:`Entity`, :class:`ToToolManager`,
  :class:`ToToolManagerCapability` or :class:`Service`);
- resolve the pending approvals inline with :class:`HumanInTheLoopCapability`
  (driven by :class:`HumanInTheLoop` + :class:`EventEmitter`), or let the run
  pause with a ``DeferredToolRequests`` output and resume later with
  ``DeferredToolResults``;
- the legacy :class:`HumanInTheLoopMiddleware` /
  :class:`HumanInTheLoopToolMiddleware` remain available for
  decorator-style, per-call interception.
"""

from to_tool_manager.core.hitl import (
    HumanInTheLoopCapability,
    ToolApprovalRequest,
)
from to_tool_manager.core.middleware import Middleware, ToolMiddleware
from to_tool_manager.core.service import Service
from to_tool_manager.core.ttm import (
    Entity,
    EntitySource,
    ToToolManager,
    ToToolManagerCapability,
)
from to_tool_manager.exception import (
    ConfigurationError,
    HitlError,
    InvalidApprovalDecisionError,
    InvalidMiddlewareError,
    InvalidSourceError,
    MiddlewareError,
    SelfDisableMiddlewareError,
    ServiceError,
    ToolNameConflictError,
    TTMError,
    UnknownEntityMethodError,
)
from to_tool_manager.infra.types.main.service import Exclude, Include
from to_tool_manager.infra.types.main.signature import (
    ApprovalRequiredFunc,
    MethodsType,
)
from to_tool_manager.middleware.hitl import (
    HumanInTheLoopMiddleware,
    HumanInTheLoopToolMiddleware,
)
from to_tool_manager.provider.human_in_the_loop import (
    DENIED_MESSAGE,
    MAX_RETRIES_MESSAGE,
    ApprovalDecision,
    EventEmitter,
    HumanInputRetry,
    HumanInTheLoop,
    parse_decision,
)

__all__ = [
    # Entity-based tools
    "Entity",
    "EntitySource",
    "ToToolManager",
    "ToToolManagerCapability",
    # Class-based services
    "Service",
    # Middleware
    "Middleware",
    "ToolMiddleware",
    # Filters / type aliases
    "Include",
    "Exclude",
    "MethodsType",
    "ApprovalRequiredFunc",
    # Human-in-the-loop
    "EventEmitter",
    "HumanInTheLoop",
    "HumanInputRetry",
    "ApprovalDecision",
    "parse_decision",
    "DENIED_MESSAGE",
    "MAX_RETRIES_MESSAGE",
    "HumanInTheLoopCapability",
    "ToolApprovalRequest",
    "HumanInTheLoopMiddleware",
    "HumanInTheLoopToolMiddleware",
    # Exceptions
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

__version__ = "1.0.0"
