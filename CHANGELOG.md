# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Approval markers integrated with pydantic-ai's native deferred approval flow:
  `requires_approval` and `approval_required_func` on `Entity`, `ToToolManager`,
  `ToToolManagerCapability` and `Service`; toolsets use `ApprovalRequiredToolset`
  when a predicate is set. Marked tools pause a run with `DeferredToolRequests`
  until resolved with `DeferredToolResults`.
- `HumanInTheLoopCapability` (`AbstractCapability`): resolves pending approval
  requests inline inside the same run via `handle_deferred_tool_calls`, driven
  by `HumanInTheLoop` + `EventEmitter`, with `max_retries`, optional `tools`
  filter and `deny_message`; unresolved requests bubble up untouched.
- `ToolApprovalRequest` dataclass (passed to HITL logic as the `approval`
  keyword argument) with `tool_name`, `tool_call_id`, `args`, `metadata` and
  `payload()`.
- Decision contract for HITL logic shared by capability and middlewares:
  `None`/`True` approve, `False` deny, `ToolApproved(override_args=...)`,
  `ToolDenied(message=...)`, `HumanInputRetry` retries; anything else raises
  `InvalidApprovalDecisionError`.
- `parse_decision`, `ApprovalDecision`, `DENIED_MESSAGE`, `MAX_RETRIES_MESSAGE`.
- `HumanInTheLoop.execute` now returns the logic's decision and accepts
  `context=` merged over construction kwargs.
- `HitlError` and `InvalidApprovalDecisionError` exceptions.
- Runnable examples in `example/`: entities, service, middleware, HITL
  pause/resume, HITL inline capability, HITL middlewares, a FastAPI website
  example with SSE approvals, a terminal chat built on pydantic-ai's
  `Agent.to_cli()` and a Starlette app built on `Agent.to_web()` with native
  tool-approval streaming — all with offline tests.
- `example/` is a uv workspace member (`example/pyproject.toml`) so every
  example (scripts, CLI, FastAPI website, pydantic-ai web UI) runs with
  `uv run --directory example/... main.py` without manual setup.

### Changed

- HITL middlewares (`HumanInTheLoopMiddleware`, `HumanInTheLoopToolMiddleware`)
  now interpret the logic's return value as a decision: the tool runs only when
  approved (with `ToolApproved.override_args` merged into the call kwargs), and
  denials / exhausted retries return message strings instead of raising.

## [1.0.0] - 2026-12-27

Complete redesign around pydantic-ai capabilities. The library now returns
standard pydantic-ai capabilities instead of orchestrating agents itself.

### Added

- `ToToolManagerCapability` — pydantic-ai `AbstractCapability` that exposes the
  public methods of live objects as tools. Accepts plain objects, bound
  methods, `(object, [method_names])` tuples and `Entity` instances; supports
  `include` / `exclude`, per-entity `middleware`, `prefix`, generated or
  explicit instructions, and produces a fresh `FunctionToolset` per call.
- `ToToolManager` — `CombinedCapability` composing the entity capability with
  any extra pydantic-ai capabilities (`extras`, e.g. `Hooks`).
- `Entity` — frozen dataclass to control `include`, `exclude`, `middleware` and
  `prefix` per source.
- Hook integration: pydantic-ai `Hooks` can be passed in `extras` (for
  `before_tool_execute`, `after_tool_execute`, `wrap_tool_execute`,
  `on_tool_execute_error`, optional `tools=[...]` filter), or
  `ToToolManagerCapability` can be subclassed to override the same hooks.
- `Service.build_as_capability(middleware=None)` returning a pydantic-ai
  `Capability` that owns the live service instance (`Service.instance`),
  accepted ready-made as `service=...` or created once from a zero-argument
  class; `Service.defer_loading` opts into lazy tool loading.
- Typed exception hierarchy rooted at `TTMError`: `ConfigurationError`
  (`InvalidSourceError`, `UnknownEntityMethodError`, `ToolNameConflictError`,
  `SelfDisableMiddlewareError`), `ServiceError` and `MiddlewareError`
  (`InvalidMiddlewareError`).
- `MethodMeta.return_annotation`; `Service` and entity tool schemas resolve
  string annotations (`from __future__ import annotations`) in the user's
  module globals.

### Changed

- `Service.build_as_capability()` now honors `include`, `exclude`, plain
  `Middleware`, `ToolMiddleware` filters and `disable_middlewares`.
- `Service` validates its middleware list at construction and raises
  `InvalidMiddlewareError` / `SelfDisableMiddlewareError` eagerly.
  `Service.instructions` is now optional (`str | None = None`).
- `Middleware.__call__` always returns an async wrapper that preserves the
  target's metadata and signature; `dispatch` receives an awaitable `func`.
  Synchronous `dispatch` implementations remain supported.
- Middleware ordering is documented and uniform: the last middleware in a list
  is the outermost; entity/service middleware is inner, capability/outer
  middleware is outer.
- Runtime dependencies narrowed to `pydantic-ai-slim>=2.62.0`.
- Tests rewritten against the capabilities API with offline `FunctionModel`
  runs; README rewritten for the new API.

### Removed

- Graph support: `NodeMiddleware`, `NodeWrapper`, `GraphMiddlewareRunner`, the
  graph tests and the direct `pydantic-graph` dependency.
- Dependency container layer: `Dependency`, `service_to_dependency` and
  `DependencyNotSetError`. Tools bind to the instance owned by `Service`
  (exposed as `Service.instance`); agents no longer need `deps_type`/`deps`.
- Old orchestrator/builder API: `TTMBuilder`, `Module`, `BaseAgent`, `Manager`,
  sub-agents, skills and MCP export (`to_mcp_tool`, `FastMCPNotInstalledError`),
  along with the `pydantic-ai-harness`, `pydantic-ai-skills`,
  `subagents-pydantic-ai` and `fastmcp` dependencies.
- Legacy exception classes replaced by the `TTMError` hierarchy.

### Fixed

- Duplicate exposed tool names now fail fast with `ToolNameConflictError`
  (with a hint about `prefix=True`) instead of surfacing as a pydantic-ai
  `UserError` later.
- Tool wrapper parameter names no longer collide with a method parameter named
  `ctx`.
- Missing `inspect` import and stale demo-specific logic in the new capability
  are gone.

## [0.9.6] - 2026-11-03

First release published to PyPI as `to-tool-manager`.

### Added

- `BaseAgent` (`to_tool_manager.util.base_agent`) — abstract base class that hides the `TTMBuilder`
  lifecycle behind a two-step construct → `init_agent()` flow, so a concrete agent is defined by a
  single `_composer()` hook.
- `TTMBuilder.add_sub_agent()` — register an already-built `Agent` on the parent's roster for
  delegation by name.
- `Dependency` (`to_tool_manager.core.main.shared.dependency`) — dynamic attribute-bag container for
  service instances. It replaces the previous `DinamicDepend` class; the name survives only in the
  legacy `DependencyNotSetError` message.
- Contract tests covering the optional `fastmcp` dependency group.

### Changed

- `pydantic-ai-slim` is now installed without the optional `openai` extra, shrinking the install
  surface for consumers that do not use OpenAI. Install your provider explicitly, e.g.
  `pip install "pydantic-ai-slim[openai]"`.
- `FastMCPNotInstalledError` message states explicitly that `TTMBuilder.to_mcp_tool()` requires the
  server side of the `fastmcp` group, while the rest of the package keeps working without it.
- `HumanInTheLoopToolMiddleware` accepts its HITL parameters keyword-only.
- Type hints tightened across the builder and middleware modules; `pytest-asyncio` added to the dev
  dependency group.

### Fixed

- Sub-agent registration now forwards the built `Agent` directly and raises a typed error when a
  delegate name is missing from the roster.
- Example application stores timezone-aware datetimes, so chat session endpoints no longer return
  HTTP 500 (`Datetime values must have timezone information`).
- README quickstart runs on a fresh install: it now uses pydantic-ai's built-in test model instead of
  `openai:gpt-4o`, which required a provider package this distribution does not ship.

### Notes for consumers

- `fastmcp` remains a PEP 735 dependency group and is **never** installed by
  `pip install to-tool-manager`. Install it explicitly (`uv add "fastmcp>=4.0.9"`) only if you use
  `TTMBuilder.to_mcp_tool()`.
- No model provider package is installed by default. `to-tool-manager` only declares
  `pydantic-ai-slim[cli]`; install the extra for the provider you actually use.
- `cryptography>=50.0.0` is pinned as a transitive override to pick up the PYSEC-2026-3552 fix
  (Bleichenbacher oracle) regardless of what the auth stack resolves to.

[Unreleased]: https://github.com/Davidmg5k/ToToolManager/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/Davidmg5k/ToToolManager/compare/v0.9.6...v1.0.0
[0.9.6]: https://github.com/Davidmg5k/ToToolManager/releases/tag/v0.9.6
