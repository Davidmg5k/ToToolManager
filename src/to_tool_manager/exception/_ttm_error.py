"""Base class for every exception raised by to_tool_manager."""


class TTMError(Exception):
    """Base class for all to_tool_manager exceptions.

    Catch ``TTMError`` to handle any library-specific failure, or catch a
    concrete subclass for finer discrimination.
    """
