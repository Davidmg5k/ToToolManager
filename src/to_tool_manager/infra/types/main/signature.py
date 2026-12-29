"""Shared type aliases used across middleware, services and entities."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from pydantic_ai import RunContext, ToolDefinition

#: A set of method names, typically used to declare ``include`` / ``exclude`` filters.
MethodsType = frozenset[str]

#: Anything that can be used where a collection of method names is expected.
MethodNames = MethodsType | Iterable[str]

#: Predicate deciding whether a tool call needs human approval.
#:
#: Mirrors ``ApprovalRequiredToolset.approval_required_func`` from pydantic-ai:
#: it receives the run context, the tool definition and the validated call
#: arguments, and returns ``True`` when that call must be approved by a human.
ApprovalRequiredFunc = Callable[[RunContext[Any], ToolDefinition, dict[str, Any]], bool]
