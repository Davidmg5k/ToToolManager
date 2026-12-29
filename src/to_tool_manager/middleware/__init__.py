"""Ready-made middlewares.

- :class:`HumanInTheLoopMiddleware`: global HITL (applies to every tool).
- :class:`HumanInTheLoopToolMiddleware`: per-method HITL (with filters).
"""

from to_tool_manager.middleware.hitl import (
    HumanInTheLoopMiddleware,
    HumanInTheLoopToolMiddleware,
)

__all__ = ["HumanInTheLoopMiddleware", "HumanInTheLoopToolMiddleware"]
