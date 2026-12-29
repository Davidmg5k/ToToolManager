"""Service exceptions.

Hierarchy::

    ServiceError
"""

from to_tool_manager.exception._ttm_error import TTMError


class ServiceError(TTMError):
    """Error related to services."""
