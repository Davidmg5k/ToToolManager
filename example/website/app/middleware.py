"""Library middleware used by the website example: audit every tool call."""

from __future__ import annotations

from typing import Any

from to_tool_manager import Middleware


class AuditMiddleware(Middleware):
    """Append one entry per tool call to a shared in-memory log.

    Decorator-style middleware wraps the service tools at capability build
    time. Tool arguments arrive as keyword arguments.
    """

    def __init__(self, log: list[dict[str, Any]]) -> None:
        super().__init__()
        self._log = log

    async def dispatch(self, func, /, *args, **kw):
        entry: dict[str, Any] = {"args": dict(kw), "ok": True}
        self._log.append(entry)
        try:
            return await func(*args, **kw)
        except Exception:
            entry["ok"] = False
            raise
