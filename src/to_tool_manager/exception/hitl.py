"""Human-in-the-loop exceptions.

Hierarchy::

    TTMError
    `- HitlError
        `- InvalidApprovalDecisionError
"""

from __future__ import annotations

from to_tool_manager.exception._ttm_error import TTMError


class HitlError(TTMError):
    """Error raised by the human-in-the-loop approval subsystem."""


class InvalidApprovalDecisionError(HitlError):
    """HITL logic returned a value that is not a valid approval decision.

    Accepted decisions are ``None``, a ``bool``,
    :class:`pydantic_ai.ToolApproved` or :class:`pydantic_ai.ToolDenied`.

    Attributes:
        got_type: Name of the type returned by the logic.
    """

    def __init__(self, got_type: str) -> None:
        self.got_type = got_type
        super().__init__(
            "HITL logic must return None, a bool, ToolApproved or ToolDenied; "
            f"got '{got_type}'."
        )
