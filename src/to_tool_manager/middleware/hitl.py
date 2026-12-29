"""Human-in-the-loop middlewares.

- :class:`HumanInTheLoopMiddleware`: applies the HITL cycle to every tool call.
- :class:`HumanInTheLoopToolMiddleware`: same, restricted to selected methods
  via ``include`` / ``exclude``.

The HITL logic's return value is the decision (see
:mod:`to_tool_manager.provider.human_in_the_loop`):

- ``None`` / ``True`` / ``ToolApproved``: run the tool (``override_args``
  replaces the matching keyword arguments of the call);
- ``False`` / ``ToolDenied``: skip the tool and return the denial message
  (``"The tool call was denied."`` unless ``ToolDenied.message`` is set);
- raise ``HumanInputRetry``: repeat the cycle; when retries are exhausted the
  middleware returns the string ``"Maximum retries reached."``.

The middleware never raises on exhaustion or denial.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from to_tool_manager.core.middleware.middleware import Middleware, ToolMiddleware
from to_tool_manager.infra.types.main.service import Exclude, Include
from to_tool_manager.infra.types.main.signature import MethodsType
from to_tool_manager.provider.human_in_the_loop import (
    DENIED_MESSAGE,
    MAX_RETRIES_MESSAGE,
    HumanInputRetry,
    HumanInTheLoop,
    parse_decision,
)


def _build_event_func(
    func: Callable[..., Any],
    kwargs: dict[str, Any],
) -> Callable[[], Any]:
    """Build ``event_fn`` that wraps the tool call.

    Contract note: during HITL validation, ``event_fn`` receives only the
    keyword arguments (``func(**kwargs)``); positional ``*args`` are applied
    only on the final ``Middleware.call_func(func, *args, **kw)`` call.

    Precondition: ``func`` is callable.
    Postcondition: returns a zero-argument callable invoking ``func(**kwargs)``.
    """

    def event_fn() -> Any:
        return func(**kwargs)

    return event_fn


async def run_hitl_dispatch(
    hitl: HumanInTheLoop,
    func: Callable[..., Any],
    max_retries: int,
    /,
    *args: Any,
    **kw: Any,
) -> Any:
    """Shared dispatch for HITL middlewares.

    Flow:

    1. Loop up to ``max_retries`` attempts.
    2. Each attempt calls ``hitl.execute(event_fn)`` and interprets the
       returned decision.
    3. On :class:`HumanInputRetry`, retry; when the last attempt fails return
       ``"Maximum retries reached."``.
    4. Denied decisions (``False`` / ``ToolDenied``) return the denial message
       without running the tool.
    5. Approved decisions run ``func(*args, **kw)``; ``ToolApproved`` may
       override keyword arguments.

    Precondition: ``hitl`` is a :class:`HumanInTheLoop`, ``func`` is callable.
    Postcondition: the tool executed if approved (or the denial / exhaustion
    message was returned).

    Args:
        hitl: Coordinator that runs the emit/wait/validate cycle.
        func: Tool callable to execute after approval.
        max_retries: Number of validation attempts.
        *args: Positional arguments forwarded to the final tool call.
        **kw: Keyword arguments forwarded to validation and the final call.

    Returns:
        The tool result, the denial message, or ``"Maximum retries reached."``.

    Raises:
        InvalidApprovalDecisionError: If the logic returns anything other than
            ``None``, a ``bool``, ``ToolApproved`` or ``ToolDenied``.
    """
    if max_retries < 1:
        raise ValueError("max_retries must be at least 1")

    decision: Any = None
    for attempt in range(max_retries):
        try:
            decision = await hitl.execute(_build_event_func(func, kw))
            break
        except HumanInputRetry:
            if attempt == max_retries - 1:
                return MAX_RETRIES_MESSAGE
            continue

    parsed = parse_decision(decision)
    if not parsed.approved:
        return parsed.message or DENIED_MESSAGE
    if parsed.override_args:
        kw = {**kw, **parsed.override_args}
    return await Middleware.call_func(func, *args, **kw)


class HumanInTheLoopMiddleware(Middleware):
    """Global HITL middleware -- applies to all tools.

    Intercepts tool calls and executes the HITL cycle
    (emit -> wait -> validate) before allowing the tool to execute. Retries
    internally when validation fails.

    The logic's return value decides the outcome: ``None`` / ``True`` /
    ``ToolApproved`` run the tool (``ToolApproved.override_args`` overrides
    matching keyword arguments), ``False`` / ``ToolDenied`` skip it and return
    the denial message.

    Args:
        hitl: Coordinator that runs the HITL cycle.
        max_retries: Validation cycles before giving up. Defaults to ``3``.

    Raises:
        ValueError: If ``max_retries`` is less than 1.
    """

    __slots__ = ("_hitl", "_max_retries")

    def __init__(self, hitl: HumanInTheLoop, max_retries: int = 3) -> None:
        super().__init__()
        if max_retries < 1:
            raise ValueError("max_retries must be at least 1")
        self._hitl = hitl
        self._max_retries = max_retries

    async def dispatch(self, func: Callable[..., Any], /, *args: Any, **kw: Any) -> Any:
        """Run the HITL cycle, then execute (or deny) the tool."""
        return await run_hitl_dispatch(self._hitl, func, self._max_retries, *args, **kw)


class HumanInTheLoopToolMiddleware(ToolMiddleware):
    """Per-method HITL middleware -- with ``include`` / ``exclude`` filters.

    Same as :class:`HumanInTheLoopMiddleware` but restricted to the methods
    allowed by :class:`ToolMiddleware`.

    Signature contract: ``include`` and ``exclude`` keep the exact position
    and defaults of ``ToolMiddleware.__init__`` (LSP). The HITL-specific
    parameters are keyword-only so positional calls valid for
    ``ToolMiddleware`` remain valid here.

    Args:
        include: Only these methods require approval.
        exclude: These methods skip approval.
        hitl: Coordinator that runs the HITL cycle.
        max_retries: Validation cycles before giving up. Defaults to ``3``.

    Raises:
        ValueError: If ``max_retries`` is less than 1.
    """

    __slots__ = ("__hitl", "__max_retries")

    def __init__(
        self,
        include: MethodsType | Include | None = None,
        exclude: MethodsType | Exclude | None = None,
        *,
        hitl: HumanInTheLoop,
        max_retries: int = 3,
    ) -> None:
        super().__init__(include=include, exclude=exclude)
        if max_retries < 1:
            raise ValueError("max_retries must be at least 1")
        self.__hitl = hitl
        self.__max_retries = max_retries

    async def dispatch(self, func: Callable[..., Any], /, *args: Any, **kw: Any) -> Any:
        """Run the HITL cycle for allowed methods, then execute (or deny) the tool."""
        return await run_hitl_dispatch(self.__hitl, func, self.__max_retries, *args, **kw)
