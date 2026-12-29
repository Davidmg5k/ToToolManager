# to-tool-manager

> Turn plain Python objects and service classes into LLM-callable tools for
> pydantic-ai — with middleware and human-in-the-loop approval. No hand-written
> tool schemas.

**Version:** 1.0.0 | **Python:** >=3.12 | **License:** MIT

---

## Table of Contents

- [What it is](#what-it-is)
- [Why it exists](#why-it-exists)
- [Requirements](#requirements)
- [Installation](#installation)
- [Quickstart](#quickstart)
  - [Live objects (entities)](#live-objects-entities)
  - [Classes with dependencies (Service)](#classes-with-dependencies-service)
- [How it works](#how-it-works)
  - [Method discovery rules](#method-discovery-rules)
  - [From Python to tool](#from-python-to-tool)
  - [Tool naming](#tool-naming)
  - [Error handling](#error-handling)
  - [Middleware resolution and ordering](#middleware-resolution-and-ordering)
- [Entities](#entities)
  - [`Entity`](#entity)
  - [Source forms](#source-forms)
- [Capabilities and hooks](#capabilities-and-hooks)
  - [`ToToolManager`](#totoolmanager)
  - [`ToToolManagerCapability`](#totoolmanagercapability)
  - [Hooks with pydantic-ai `Hooks`](#hooks-with-pydantic-ai-hooks)
  - [Subclassing `ToToolManagerCapability`](#subclassing-totoolmanagercapability)
  - [Instructions](#instructions)
- [Middleware](#middleware)
  - [`Middleware`](#middleware-1)
  - [`ToolMiddleware`](#toolmiddleware)
  - [`Include` / `Exclude` / `MethodsType`](#include--exclude--methodstype)
  - [`disable_middlewares`](#disable_middlewares)
- [Service](#service)
  - [Live instance](#live-instance)
- [Human-in-the-Loop](#human-in-the-loop)
  - [Marking tools for approval](#marking-tools-for-approval)
  - [Pause and resume (deferred approvals)](#pause-and-resume-deferred-approvals)
  - [Inline approval with `HumanInTheLoopCapability`](#inline-approval-with-humanintheloopcapability)
  - [`EventEmitter`](#eventemitter)
  - [`HumanInTheLoop`](#humanintheloop)
  - [Decision contract](#decision-contract)
  - [`HumanInputRetry`](#humaninputretry)
  - [`HumanInTheLoopMiddleware`](#humaninthelooptermmiddleware)
  - [`HumanInTheLoopToolMiddleware`](#humaninthelooptoolmmiddleware)
- [Exceptions](#exceptions)
- [Public API](#public-api)
- [Examples and use cases](#examples-and-use-cases)
  - [Runnable examples in `example/`](#runnable-examples-in-example)
  - [Audit middleware with method filters](#audit-middleware-with-method-filters)
  - [Authorization policy with hooks](#authorization-policy-with-hooks)
  - [Per-entity middleware and prefixes](#per-entity-middleware-and-prefixes)
  - [Disabling inherited middleware](#disabling-inherited-middleware)
  - [Approval gates with HITL](#approval-gates-with-hitl)
  - [Offline testing with `FunctionModel`](#offline-testing-with-functionmodel)
- [Migrating from 0.9.x](#migrating-from-09x)
- [License](#license)

---

## What it is

`to-tool-manager` gives you two complementary entry points, both built on
pydantic-ai **capabilities** (pydantic-ai 2.x):

| Entry point | Use it when | Result |
|---|---|---|
| `ToToolManager` / `ToToolManagerCapability` | You already have live objects and want their public methods as tools | A pydantic-ai `CombinedCapability` (or `AbstractCapability` subclass) |
| `Service` | You want a class (or ready instance) exposed as tools, with the capability owning the live instance | A pydantic-ai `Capability` via `Service.build_as_capability()` |

Both accept decorator-style middleware (`Middleware` / `ToolMiddleware`) and
compose with any other pydantic-ai capability — in particular
`pydantic_ai.capabilities.Hooks` for `before_tool_execute` /
`after_tool_execute` / `wrap_tool_execute` / `on_tool_execute_error` hooks.

Cross-cutting concerns (auth, logging, auditing, rate limiting, human approval)
live in middleware, hooks and approval markers — never inside your business
classes.

Human-in-the-loop approval is integrated with pydantic-ai's native deferred
approval flow: mark tools with `requires_approval=True` or an
`approval_required_func` predicate and either **pause** the run with
`DeferredToolRequests` / resume it later with `DeferredToolResults`, or resolve
the pending approvals **inline** with `HumanInTheLoopCapability` driven by the
library's `HumanInTheLoop` + `EventEmitter`. Decorator-style HITL middlewares
remain available for per-call interception.

```
Plain Python object ──► Entity / ToToolManagerCapability ──┐
                                                           ├──► Agent(capabilities=[...])
Service (class or instance) ──► Service.build_as_capability() ──┘
```

## Why it exists

Wiring LLM tools by hand repeats the same loop for every capability:

1. Extract the callable's signature and docstring.
2. Hand-write a JSON schema.
3. Wire the live instance into the agent.
4. Re-implement auth, logging, validation and auditing on every tool.
5. Re-build the pause/approve plumbing for dangerous operations.

`to-tool-manager` removes steps 1–5. Declare the class (or pass the object),
and the library derives schemas from signatures and type hints, runs your
middleware chain and hooks around every call, and returns a standard
pydantic-ai capability.

## Requirements

| Item | Value |
|---|---|
| Python | `>=3.12` |
| Runtime dependency | `pydantic-ai-slim>=2.62.0` (capabilities API) |
| Build backend | `uv_build>=0.8.15,<0.9.0` |

Model provider packages are not bundled. Install the extra for the provider
you use, e.g. `pip install "pydantic-ai-slim[groq]"` or
`pip install "pydantic-ai-slim[openai]"`.

## Installation

```bash
# with uv
uv add to-tool-manager

# with pip
pip install to-tool-manager
```

## Quickstart

### Live objects (entities)

Expose the public methods of live Python objects directly as tools:

```python
import asyncio

from pydantic_ai import Agent
from to_tool_manager import ToToolManager


class Carro:
    def __init__(self, marca: str, combustible: int = 100) -> None:
        self.marca = marca
        self.combustible = combustible
        self.km = 0

    def avanzar(self, distancia: int) -> str:
        """Avanza el carro una distancia en kilómetros y consume combustible."""
        consumo = distancia // 10
        if self.combustible < consumo:
            return f"No hay suficiente combustible ({self.combustible}%)."
        self.km += distancia
        self.combustible -= consumo
        return f"{self.marca} recorrió {distancia} km. Total: {self.km} km"

    def recargar(self, cantidad: int) -> str:
        """Recarga el tanque de combustible del carro."""
        self.combustible = min(100, self.combustible + cantidad)
        return f"Combustible recargado al {self.combustible}%."


carro = Carro("Toyota", 80)

agent = Agent(
    "groq:openai/gpt-oss-120b",          # any pydantic-ai model
    capabilities=[ToToolManager(entities=[carro])],
)

resultado = asyncio.run(agent.run("Avanza 60 km y luego recarga 15%"))
print(resultado.output)
print(carro.km, carro.combustible)       # the live object was mutated
```

Tools operate **directly on the live object**: there is no serialization,
copying or dependency container involved.

### Classes with dependencies (Service)

When the class needs constructor arguments (or you already have a live
instance), declare a `Service`. The capability owns the live instance, so no
dependency container or `deps` argument is needed:

```python
from pydantic_ai import Agent
from to_tool_manager import Service


class UserService:
    def __init__(self, tenant: str) -> None:
        self.tenant = tenant
        self.users: dict[str, str] = {}

    def create(self, name: str) -> str:
        """Create a user in the current tenant."""
        self.users[name] = self.tenant
        return f"Created {name}"

    def list(self) -> list[str]:
        """List the users of the current tenant."""
        return sorted(self.users)


service = Service(
    name="users",                        # capability id
    service=UserService,
    instructions="User management for the current tenant.",
    args=("acme",),                      # forwarded to UserService.__init__
)

agent = Agent(
    "openai:gpt-4o",
    capabilities=[service.build_as_capability()],
)

result = agent.run_sync("Create the user ana and list the users")
print(result.output)                     # "Created ana | ['ana']"
print(service.instance.users)            # {'ana': 'acme'}
```

You can also pass an already-built instance as `service=UserService("acme")`;
inspect it at any time through `service.instance`.

## How it works

### Method discovery rules

**Entities (`ToToolManagerCapability`)**

- Every public bound method of the object is exposed (`inspect.ismethod`,
  name does not start with `_`). Inherited methods are included.
- A bound method source exposes only that method.
- A tuple source `(object, [names])` exposes only the listed methods; a name
  that is not a public method raises `UnknownEntityMethodError`.
- Private methods, class attributes, properties and non-callable attributes
  are never exposed. A class (instead of an instance) is rejected with
  `InvalidSourceError`.

**Services (`Service`)**

- Public **functions** declared directly in the class body are discovered, in
  `inspect.getmembers` order.
- Inherited methods are **not** discovered — declare the method in the class
  if it should be exposed.
- Private (`_` / `__`) methods, class attributes, properties and nested
  classes are skipped.
- `self` is removed from the parameter list.

### From Python to tool

The JSON schema is generated by pydantic-ai from the method's:

- parameter names, annotations and defaults,
- return annotation,
- docstring (becomes the tool description; first line is summarized in
  generated capability instructions).

String annotations produced by `from __future__ import annotations` are
resolved in the method's own module before the wrapper is built, so schemas
stay correct even when the annotations are strings.

### Tool naming

- By default, the tool name is the method name (`avanzar`).
- With `prefix=True` (on `ToToolManager`, `ToToolManagerCapability` or an
  individual `Entity`), the tool name is prefixed with the lowercase class name
  of the entity: `carro_avanzar`.
- Two exposed methods mapping to the same tool name raise
  `ToolNameConflictError` at construction time, with a hint to enable
  `prefix=True` or restrict the methods.
- For `Service` tools, the tool name is the method name.

### Error handling

- **Service**: an exception raised inside a service method is converted into
  the tool result string
  `"Error in <service>.<method>: <ErrorType>: <message>"`. The agent sees the
  error and can recover; the exception does not propagate.
- **Entities**: exceptions raised by the method propagate to pydantic-ai,
  which turns them into a retry prompt for the model. Use an
  `on_tool_execute_error` hook (`Hooks`) to recover or transform them.
- Pydantic-ai also validates arguments before execution; invalid arguments
  never reach your method.

### Middleware resolution and ordering

Decorator-style middleware wraps tools at **capability build time**:

- For an `Entity` source, entity middleware is applied first (innermost), then
  capability-level middleware (outermost).
- For a `Service`, service middleware is applied first, then the outer
  `middleware=[...]` passed to `build_as_capability()`.
- Within any list, middleware is applied in list order — **the last middleware
  in the list is the outermost one and runs first**.
- `ToolMiddleware` only wraps the methods allowed by its `include` / `exclude`
  filters; a plain `Middleware` wraps every method.
- pydantic-ai hooks registered via `Hooks` or by subclassing
  `ToToolManagerCapability` run around tool execution at the capability level,
  independent of decorator-style middleware.

## Entities

### `Entity`

`Entity` is a frozen dataclass describing one source with explicit control:

```python
from to_tool_manager import Entity, ToToolManager

carro = Carro("Toyota")
persona = Persona("Carlos")

ttm = ToToolManager(
    entities=[
        Entity(
            entity=carro,
            include=["avanzar", "recargar"],   # only these methods
            exclude=["recargar"],              # applied after include
            middleware=[AuditMiddleware()],    # only for this entity's tools
            prefix=True,                       # override capability prefix
        ),
        persona.pagar_peaje,                   # bound method source
    ],
)
```

| Field | Type | Default | Description |
|---|---|---|---|
| `entity` | `object` | required | Object instance or bound method to expose |
| `include` | `Sequence[str] \| None` | `None` | Only these methods are exposed |
| `exclude` | `Sequence[str] \| None` | `None` | Methods to skip (applied after `include`) |
| `middleware` | `Sequence[Middleware]` | `()` | Middleware applied only to this entity's tools |
| `prefix` | `bool \| None` | `None` | Override the capability `prefix` flag for this entity |
| `requires_approval` | `bool` | `False` | Tools of this entity require human approval (combined with the capability flag using `or`) |

`include` and `exclude` reject a bare string (`TypeError`) — pass a list, set,
tuple or frozenset.

### Source forms

Every element of `entities` / `sources` can be one of:

| Form | Example | What is exposed |
|---|---|---|
| Plain object | `carro` | Every public bound method |
| Tuple | `(carro, ["avanzar", "recargar"])` | Only the listed methods |
| Bound method | `carro.avanzar` | That single method |
| `Entity` | `Entity(entity=carro, ...)` | Full control (see above) |

Invalid sources raise `InvalidSourceError`:

- a class instead of an instance,
- a tuple that is not `(object, iterable_of_names)`,
- a private bound method,
- an object with no public methods,
- an entity left with no methods after `include` / `exclude`.

## Capabilities and hooks

### `ToToolManager`

`ToToolManager` is a pydantic-ai `CombinedCapability` that bundles:

1. one `ToToolManagerCapability` exposing `entities` as tools, and
2. every capability in `extras`, in order.

It can be passed directly to `Agent(capabilities=[...])` or combined with other
capabilities.

```python
from to_tool_manager import ToToolManager

ttm = ToToolManager(
    entities=[carro],
    instructions="You have tools to drive the car.",
    middleware=[AuditMiddleware()],
    prefix=False,
    requires_approval=False,   # mark every exposed tool as needing approval
    approval_required_func=None,  # or decide per call: (ctx, tool_def, args) -> bool
    extras=[],                 # extra pydantic-ai capabilities (e.g. Hooks, HumanInTheLoopCapability)
)
```

| Field | Type | Default | Description |
|---|---|---|---|
| `entities` | `Sequence[EntitySource]` | `()` | Objects, tuples, bound methods or `Entity` instances |
| `instructions` | `str \| None` | `None` | Overrides the generated capability instructions |
| `middleware` | `Sequence[Middleware]` | `()` | Applied to every exposed entity method |
| `prefix` | `bool` | `False` | Prefix tool names with the entity class name |
| `requires_approval` | `bool` | `False` | Every exposed tool requires human approval before running |
| `approval_required_func` | `ApprovalRequiredFunc \| None` | `None` | Predicate `(ctx, tool_def, args) -> bool` deciding approval per call |
| `extras` | `Sequence[AbstractCapability]` | `()` | Additional pydantic-ai capabilities composed after the entity capability |

Properties:

- `tool_names` — tuple of tool names exposed by the entity capability.
- `capabilities` — the flattened list of capabilities (`ToToolManagerCapability`
  first, then `extras`).

### `ToToolManagerCapability`

A standalone pydantic-ai `AbstractCapability` exposing entity methods as tools.
Use it directly when you want a single capability rather than a combined one:

```python
from pydantic_ai import Agent
from to_tool_manager import ToToolManagerCapability

capability = ToToolManagerCapability(
    sources=[carro, (persona, ["pagar_peaje"])],
    prefix=True,
)

agent = Agent("openai:gpt-4o", capabilities=[capability])
```

| Field | Type | Default | Description |
|---|---|---|---|
| `sources` | `Sequence[EntitySource]` | `()` | Sources in any of the accepted forms |
| `instructions` | `str \| None` | `None` | Explicit instructions; `None` generates a tool summary |
| `middleware` | `Sequence[Middleware]` | `()` | Applied to every exposed method |
| `prefix` | `bool` | `False` | Prefix tool names with the entity class name |
| `requires_approval` | `bool` | `False` | Every exposed tool requires human approval before running |
| `approval_required_func` | `ApprovalRequiredFunc \| None` | `None` | Predicate `(ctx, tool_def, args) -> bool` deciding approval per call |

Properties and methods:

- `tool_names` — tuple of exposed tool names, in registration order.
- `get_instructions()` — explicit instructions or the generated summary.
- `get_toolset()` — a fresh toolset containing one tool per method. Tools
  carry the `requires_approval` flag of their entity/capability; when
  `approval_required_func` is set the toolset is wrapped in pydantic-ai's
  `ApprovalRequiredToolset`.

A non-callable `approval_required_func` raises `ConfigurationError` at
construction.

### Hooks with pydantic-ai `Hooks`

Because `ToToolManager` and `ToToolManagerCapability` are standard pydantic-ai
capabilities, `pydantic_ai.capabilities.Hooks` composes with them. Pass the
`Hooks` capability in `extras` (or alongside the capability in
`Agent(capabilities=[...])`):

```python
from pydantic_ai import ModelRetry, RunContext
from pydantic_ai.capabilities import Hooks
from to_tool_manager import ToToolManager

hooks = Hooks()


@hooks.on.before_tool_execute(tools=["avanzar"])
async def guard(ctx: RunContext, *, call, tool_def, args):
    if args["distancia"] > 200:
        raise ModelRetry("No puedes avanzar más de 200 km en un tramo.")
    return args


@hooks.on.after_tool_execute(tools=["avanzar"])
async def audit(ctx: RunContext, *, call, tool_def, args, result):
    print(f"avanzar {args} -> {result}")
    return result


ttm = ToToolManager(entities=[carro], extras=[hooks])
agent = Agent("openai:gpt-4o", capabilities=[ttm])
```

Available tool-execution hooks:

| `Hooks` decorator | Hook purpose | Returns |
|---|---|---|
| `@hooks.on.before_tool_execute(tools=[...])` | Validate / modify `args` before execution; raise `ModelRetry` to reject | `args` |
| `@hooks.on.after_tool_execute(tools=[...])` | Observe / transform the result | result |
| `@hooks.on.tool_execute(tools=[...])` | Wrap execution (`handler: await handler(args)`) | result |
| `@hooks.on.tool_execute_error(tools=[...])` | Handle a tool exception (return a fallback value) | result or raise |

`tools=[...]` optionally restricts a hook to specific tool names. Hooks apply
to all tools on the agent that match the filter, including `Service` tools when
the `Hooks` capability is attached next to a service capability.

### Subclassing `ToToolManagerCapability`

For reusable hooks, subclass the capability and override the hooks directly
(`before_tool_execute`, `after_tool_execute`, `wrap_tool_execute`,
`on_tool_execute_error`):

```python
from pydantic_ai import ModelRetry
from to_tool_manager import ToToolManagerCapability


class GuardedCapability(ToToolManagerCapability):
    async def before_tool_execute(self, ctx, *, call, tool_def, args):
        if tool_def.name == "avanzar" and args["distancia"] > 200:
            raise ModelRetry("Demasiado lejos.")
        return args


capability = GuardedCapability(sources=[carro])
```

### Instructions

- When `instructions` is `None`, a short summary is generated listing every
  exposed tool and the first line of its docstring:

  ```
  You can act on live objects through these tools:
  - avanzar: Avanza el carro una distancia en kilómetros y consume combustible.
  - recargar: Recarga el tanque de combustible del carro.
  ```

- When `instructions` is set, that text is sent verbatim.
- With no sources and no explicit instructions, nothing is added to the system
  prompt.

## Middleware

### `Middleware`

Abstract base class. Subclass it and implement `dispatch`:

```python
import inspect
from typing import Any
from to_tool_manager import Middleware


class Audit(Middleware):
    async def dispatch(self, func, /, *args, **kw):
        print("before", kw)
        result = await func(*args, **kw)
        print("after", result)
        return result
```

- `__call__(func)` returns an **async** wrapper with the same metadata and
  signature as `func` (`functools.wraps`), so pydantic-ai still generates the
  correct tool schema. Sync and async targets are both supported.
- `dispatch(func, /, *args, **kw)` receives an awaitable `func`; `func` is
  positional-only, so tools may have parameters named `func`, `args` or `kw`.
- `await self.call_func(func, *args, **kw)` invokes any sync or async callable
  (useful when you hold a raw callable outside `dispatch`).
- `name` — the concrete class name by default; matched by `disable_middlewares`.
  Override it with a class attribute `_middleware_name = "audit"`.
- `dispatch` may be sync or async, and may short-circuit by not calling `func`.

### `ToolMiddleware`

Same as `Middleware`, plus method-name filters:

```python
from to_tool_manager import ToolMiddleware


class AuditWrites(ToolMiddleware):
    def __init__(self) -> None:
        super().__init__(include=["create", "delete"])

    async def dispatch(self, func, /, *args, **kw):
        return await func(*args, **kw)
```

- `include` — only these method names are wrapped.
- `exclude` — every method except these is wrapped.
- When both are set, **`include` takes priority** (`exclude` is ignored).
- Filters are matched against the **method name**, not the prefixed tool name.
- Methods that are not allowed simply skip this middleware and remain callable
  without it.
- Passing a bare string raises `TypeError` (it would otherwise be split into
  single-character names).

### `Include` / `Exclude` / `MethodsType`

`Include` and `Exclude` are frozen wrappers around a sequence of method names,
accepted anywhere a filter is accepted (`.include`, `.exclude` of
`ToolMiddleware` and of `HumanInTheLoopToolMiddleware`, and `Service.include` /
`Service.exclude`):

```python
from to_tool_manager import Exclude, Include

mw = AuditWrites(include=Include(["create"]))
service = Service(..., exclude=Exclude(["delete"]))
```

`MethodsType` is `frozenset[str]`; any iterable of strings is accepted where a
filter is expected.

### `disable_middlewares`

`Service.disable_middlewares` is a tuple of middleware **names** (matched
against `Middleware.name`) that must be skipped when outer-layer middleware is
passed to `build_as_capability(middleware=[...])`:

```python
service = Service(
    name="users",
    service=UserService,
    instructions="User management.",
    disable_middlewares=("Audit",),
)

capability = service.build_as_capability(middleware=[Audit(), RateLimit()])
# Audit is skipped for this service; RateLimit is applied.
```

Naming a middleware declared on the service itself raises
`SelfDisableMiddlewareError` at construction time — disable it on the outer
layer instead.

## Service

`Service` declares one class whose public methods become tools.

```python
from to_tool_manager import Service

service = Service(
    name="orders",
    service=OrderService,
    instructions="Order management.",
    middleware=[Audit()],
    include=["create", "list"],
    exclude=["list"],
    args=(db,),
    kwargs={"region": "eu"},
    defer_loading=False,
    requires_approval=False,
    approval_required_func=None,
)
```

| Field | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | required | Capability id and wrapper namespace |
| `service` | `type \| object` | required | Class to wrap (instantiated once with `args`/`kwargs`) or a ready instance |
| `instructions` | `str \| None` | `None` | Guidance for the LLM |
| `middleware` | `list[Middleware] \| None` | `[]` | Applied to the allowed methods |
| `disable_middlewares` | `tuple[str, ...]` | `()` | Names of outer-layer middleware to skip |
| `include` | `MethodsType \| Include \| None` | `None` | Only these methods are exposed |
| `exclude` | `MethodsType \| Exclude \| None` | `None` | Methods to skip (applied after `include`) |
| `args` | `tuple` | `()` | Positional args for `service.__init__` (only when `service` is a class) |
| `kwargs` | `dict` | `{}` | Keyword args for `service.__init__` (only when `service` is a class) |
| `defer_loading` | `bool` | `False` | When `True`, tools stay hidden until the model loads the capability |
| `requires_approval` | `bool` | `False` | Every exposed method requires human approval before running |
| `approval_required_func` | `ApprovalRequiredFunc \| None` | `None` | Predicate `(ctx, tool_def, args) -> bool` deciding approval per call |

Methods and attributes:

- `build_as_capability(*, middleware=None)` → `Capability` with
  `id=self.name`, `instructions=self.instructions`,
  `defer_loading=self.defer_loading` and one `Tool` per allowed method; each
  tool carries `requires_approval`. `middleware` is an optional outer layer
  (names in `disable_middlewares` are skipped). A service with no allowed
  methods yields a capability with no tools. When `approval_required_func` is
  set, the tools are exposed through a `FunctionToolset` wrapped in
  `ApprovalRequiredToolset`.
- `instance` (property) → the live service instance. When `service` is a
  class it is instantiated once on first access as
  `service(*args, **kwargs)` and reused; when `service` is already an
  instance, that instance is returned as-is. Tools are bound to it and
  `build_as_capability()` forces its creation eagerly.
- `add_middleware(middleware)` → appends a middleware (creating the list when
  it was `None`); validates type and self-disable rules.

Validation at construction:

- a non-`Middleware` in `middleware` raises `InvalidMiddlewareError`,
- a non-callable `approval_required_func` raises `ConfigurationError`,
- `args` or `kwargs` with an already-built instance raises
  `ConfigurationError`,
- a name in `disable_middlewares` that matches one of the service's own
  middleware raises `SelfDisableMiddlewareError`.

### Live instance

The capability closes every tool over the service instance, so tools call the
object directly and the agent needs no `deps_type` or `deps=` argument:

```python
from pydantic_ai import Agent
from to_tool_manager import Service

service = Service(name="users", service=UserService, args=("acme",))
agent = Agent("openai:gpt-4o", capabilities=[service.build_as_capability()])

agent.run_sync("Create the user ana")
assert service.instance.users == {"ana": "acme"}

# Or bring your own instance:
existing = UserService("acme")
service = Service(name="users", service=existing)
assert service.instance is existing
```

Tests, routes and hooks read or seed state through `service.instance` (or the
instance you passed in), without a shared mutable dependency container.

## Human-in-the-Loop

HITL suspends a tool call, emits an event to your transport, waits for a human
decision and retries when validation fails. The library integrates with
pydantic-ai's **native deferred approval flow** and keeps the library's
`HumanInTheLoop` coordinator (`EventEmitter` → wait → validate) as the
transport-facing side:

```
                          pydantic-ai deferred approval
LLM ──► Agent ──► tool marked requires_approval ──► DeferredToolRequests
                                                             │
                 ┌───────────────────────────────────────────┴───────────┐
                 ▼                                                       ▼
   no handler: run pauses with a                     HumanInTheLoopCapability
   DeferredToolRequests output                       (resolves inline in the same
   (resume later with DeferredToolResults)           run via HumanInTheLoop)
                 │                                                       │
                 │                                        emit → wait → validate
                 │                                        (HumanInputRetry loops)
                 ▼                                                       ▼
   DeferredToolResults from the caller               DeferredToolResults built
   (True / ToolApproved / ToolDenied)                from the human decision
```

The legacy decorator-style `HumanInTheLoopMiddleware` /
`HumanInTheLoopToolMiddleware` stay available for per-call interception without
the deferred flow. All three paths share the same **decision contract** and the
same `HumanInTheLoop` / `EventEmitter` machinery.

### Marking tools for approval

Approval is declarative: it is never raised inside a wrapped function. Mark
tools at any level:

| Where | Field | Effect |
|---|---|---|
| `Entity` | `requires_approval: bool = False` | Every tool of that entity requires approval |
| `ToToolManagerCapability` / `ToToolManager` | `requires_approval: bool = False` | Every exposed tool requires approval |
| `ToToolManagerCapability` / `ToToolManager` | `approval_required_func: ApprovalRequiredFunc \| None` | Predicate `(ctx, tool_def, args) -> bool` deciding per call |
| `Service` | `requires_approval: bool = False` | Every exposed method requires approval |
| `Service` | `approval_required_func: ApprovalRequiredFunc \| None` | Predicate `(ctx, tool_def, args) -> bool` deciding per call |

- Entity-level and capability-level `requires_approval` combine with `or`.
- `approval_required_func` receives the pydantic-ai `RunContext`, the
  `ToolDefinition` and the validated call arguments; when set, the toolset is
  wrapped in pydantic-ai's `ApprovalRequiredToolset` (this is the same contract
  as `ApprovalRequiredToolset.approval_required_func`).
- A non-callable `approval_required_func` raises `ConfigurationError` at
  construction time.

```python
from pydantic_ai import RunContext
from pydantic_ai.tools import ToolDefinition
from to_tool_manager import Entity, Service, ToToolManager

# All tools of the entity require approval.
ttm = ToToolManager(entities=[Entity(entity=carro, requires_approval=True)])

# Per-call predicate: only large transfers need a human.
def needs_approval(ctx: RunContext, tool_def: ToolDefinition, args: dict) -> bool:
    return tool_def.name == "transferir" and args["monto"] > 100

ttm = ToToolManager(entities=[cuenta], approval_required_func=needs_approval)

service = Service(
    name="tasks",
    service=TaskService,
    instructions="Task management.",
    approval_required_func=lambda ctx, tool_def, args: tool_def.name == "delete_task",
)
```

With no handler attached, any call to a marked tool makes the agent run pause:
the run finishes with a `DeferredToolRequests` output (add it to `output_type`
of the `Agent`).

### Pause and resume (deferred approvals)

```python
from pydantic_ai import (
    Agent,
    DeferredToolRequests,
    RunContext,
    ToolApproved,
    ToolDenied,
)

agent = Agent(
    model,
    capabilities=[ToToolManager(entities=[cuenta], requires_approval=True)],
    output_type=[str, DeferredToolRequests],       # str OR pending approvals
)

result = await agent.run("Transfer 200 to Ana")
if isinstance(result.output, DeferredToolRequests):
    for request in result.output.approvals:
        print(request.tool_name, request.args_as_dict(), request.tool_call_id)
    # balance is untouched while paused

    results = result.output.build_results(
        approvals={
            result.output.approvals[0].tool_call_id: True,  # or ToolApproved / ToolDenied
        }
    )
    resumed = await agent.run(
        "go", message_history=result.all_messages(), deferred_tool_results=results
    )
```

Decision values in `DeferredToolResults`:

- `True` — approve and run with the original arguments.
- `ToolApproved(override_args={...})` — approve and replace the arguments.
- `ToolDenied("message")` — deny; the message is returned to the model as the
  tool result and the tool does not run.

### Inline approval with `HumanInTheLoopCapability`

`HumanInTheLoopCapability` is a pydantic-ai capability implementing the
`handle_deferred_tool_calls(ctx, *, requests)` hook. It resolves each pending
approval **inside the same run** through `HumanInTheLoop.execute`, so the
caller receives the final answer without pausing:

```
LLM ──► Agent ──► requires_approval tool ──► approval request
                                                   │
                                                   ▼
                          HumanInTheLoopCapability.handle_deferred_tool_calls
                                                   │
                     HumanInTheLoop.execute(payload) ──► your EventEmitter
                                                   │
                                       emit → wait → validate (logic)
                                                   │
                     decision: True / False / ToolApproved / ToolDenied
                                                   │
                                                   ▼
                                  DeferredToolResults → tool runs (or denied)
```

```python
from to_tool_manager import (
    EventEmitter,
    HumanInTheLoop,
    HumanInTheLoopCapability,
    ToToolManager,
    ToolApprovalRequest,
)


class MyEmitter(EventEmitter):
    async def emit(self, event_id: str, payload: dict) -> None:
        await push_to_client(event_id, payload)


async def approval_logic(emit, event_fn, approval: ToolApprovalRequest) -> bool:
    await emit("approval_request", approval.payload())   # JSON-ready summary
    answer = await wait_for_human_answer(approval.tool_call_id)
    return answer == "approve"


hitl = HumanInTheLoop(MyEmitter(), approval_logic)

ttm = ToToolManager(
    entities=[cuenta],
    requires_approval=True,
    extras=[HumanInTheLoopCapability(hitl, max_retries=3)],
)
agent = Agent(model, capabilities=[ttm])
result = await agent.run("Transfer 200 to Ana")   # resolved inline
```

- `ToolApprovalRequest(ctx, call, requests)` gives each pending call:
  - `tool_name`, `tool_call_id`, `args`, `metadata`;
  - `payload()` — `{"tool_name", "tool_call_id", "args", "metadata"}`, a new
    dictionary ready to emit.
- The logic receives the request as the `approval` keyword argument (merged
  over any constructor kwargs of the same name).
- `event_fn` passed to the logic is the request's `payload` method: in inline
  mode it only returns the JSON summary and never executes the tool.
- `max_retries` (default `3`, `< 1` raises `ValueError`) bounds the
  emit → wait → validate cycles per pending call. When exhausted the call is
  **denied** with `deny_message` or `"Maximum retries reached."`.
- `deny_message` overrides the default denial message for explicit denials
  (`False`, or exhaustion).
- `tools=[...]` restricts the capability to those tool names. Requests for
  other tools are left untouched: they stay pending and surface as
  `DeferredToolRequests` when that type is in `output_type`, or are handled by
  the next capability. A bare string raises `TypeError`.
- When no approval request applies, `handle_deferred_tool_calls` returns `None`.

### `EventEmitter`

Abstract transport you implement (SSE, WebSocket, in-process callback):

```python
from typing import Any
from to_tool_manager import EventEmitter


class SSEEventEmitter(EventEmitter):
    def __init__(self, send_fn) -> None:
        self._send = send_fn

    async def emit(self, event_id: str, payload: dict[str, Any]) -> None:
        await self._send({"event": event_id, "data": payload})
```

### `HumanInTheLoop`

Coordinates the emit → wait → validate cycle:

```python
from to_tool_manager import HumanInTheLoop, HumanInputRetry


async def approval_logic(emit, event_fn, action: str) -> bool:
    await emit("approval_request", {"action": action, "message": "Approve?"})
    answer = await wait_for_human_answer()      # your transport-specific wait
    if answer == "retry":
        raise HumanInputRetry()                 # restart the cycle
    return answer == "approve"                  # decision (see below)


hitl = HumanInTheLoop(
    emitter=SSEEventEmitter(push_to_client),
    logic=approval_logic,
    action="delete_user",                       # injected into approval_logic
)
```

- `logic(emit, event_fn, *args, **kwargs)` receives an `emit` coroutine, a
  zero-argument `event_fn` that performs the tool call (middleware mode) or
  returns the pending call summary (capability mode), and the injected
  `*args` / `**kwargs`. Sync and async logic are both supported.
- Raise `HumanInputRetry` to request another cycle.
- `execute(event_fn, *, context=None)` is `async`, runs one cycle and returns
  the logic's decision unchanged. `context` values are merged over
  construction-time `**kwargs` (`HumanInTheLoopCapability` passes
  `context={"approval": ToolApprovalRequest(...)}`).

### Decision contract

All HITL paths (`HumanInTheLoopCapability` and both middlewares) interpret the
logic's return value through `parse_decision`:

| Logic returns | Result |
|---|---|
| `None` or `True` | Approve; the tool runs with its original arguments |
| `False` | Deny; the tool does not run and the model receives `"The tool call was denied."` (or `deny_message`) |
| `ToolApproved(override_args={...})` | Approve and replace the arguments (capability mode passes `override_args` through; middleware mode merges them into the call kwargs) |
| `ToolDenied("message")` | Deny with a custom message for the model |
| raises `HumanInputRetry` | Repeat the cycle, up to `max_retries` |

- Anything else raises `InvalidApprovalDecisionError` (`HitlError`).
- When retries are exhausted in **middleware** mode the call returns the string
  `"Maximum retries reached."`; in **capability** mode the call is denied with
  `deny_message` or `"Maximum retries reached."`. Neither raises.
- `parse_decision(decision)` normalizes any of the accepted values into an
  `ApprovalDecision(approved, message, override_args)`.
- `DENIED_MESSAGE = "The tool call was denied."` and
  `MAX_RETRIES_MESSAGE = "Maximum retries reached."` are exported constants.

### `HumanInputRetry`

Plain `Exception` subclass raised by your logic when validation fails. It is
not part of the `TTMError` hierarchy.

### `HumanInTheLoopMiddleware`

Applies the HITL cycle to every tool call of the capability/service it is
attached to. It intercepts per call independently of pydantic-ai's deferred
approval flow (no `requires_approval` and no `DeferredToolRequests` output
needed).

| Argument | Type | Default | Description |
|---|---|---|---|
| `hitl` | `HumanInTheLoop` | required | The coordinator |
| `max_retries` | `int` | `3` | Validation cycles before giving up (`< 1` raises `ValueError`) |

### `HumanInTheLoopToolMiddleware`

`ToolMiddleware` variant restricted to selected methods. `include` and
`exclude` keep the exact position and defaults of `ToolMiddleware.__init__`;
the HITL-specific parameters are keyword-only:

```python
from to_tool_manager import HumanInTheLoopToolMiddleware

middleware = HumanInTheLoopToolMiddleware(
    include=["delete"],            # only 'delete' requires approval
    hitl=hitl,
    max_retries=3,
)
```

## Exceptions

All library exceptions inherit from `TTMError`, so a single `except TTMError`
catches them all while concrete subclasses allow finer discrimination.

```
TTMError
├── ConfigurationError
│   ├── InvalidSourceError
│   ├── UnknownEntityMethodError
│   ├── ToolNameConflictError
│   └── SelfDisableMiddlewareError
├── ServiceError
├── MiddlewareError
│   └── InvalidMiddlewareError
└── HitlError
    └── InvalidApprovalDecisionError
```

| Exception | Raised when | Message / attributes |
|---|---|---|
| `InvalidSourceError` | A source is a class, a malformed tuple, a private bound method, exposes no public methods, or nothing remains after filters | `Unsupported entity source of type '<type>'. <detail>`; attributes `source_type`, `detail` |
| `UnknownEntityMethodError` | `include` names a method that is not a public bound method | `'<method>' is not a public method of <Entity>. Available methods: ...`; attributes `entity_name`, `method_name`, `available` |
| `ToolNameConflictError` | Two exposed methods map to the same tool name | `Duplicate tool name '<name>': ... Set prefix=True ...`; attribute `tool_name` |
| `SelfDisableMiddlewareError` | `disable_middlewares` or `add_middleware` disables a middleware declared on the same service | mentions the middleware name; attribute `middleware_name` |
| `InvalidMiddlewareError` | A middleware list contains a non-`Middleware` object | `Expected a Middleware instance, got '<type>'.`; attribute `got_type` |
| `InvalidApprovalDecisionError` | HITL logic returned anything other than `None`, a `bool`, `ToolApproved` or `ToolDenied` | `HITL logic must return None, a bool, ToolApproved or ToolDenied; got '<type>'.`; attribute `got_type` |
| `ConfigurationError` (direct) | `approval_required_func` is neither callable nor `None`, or `args`/`kwargs` are given with a ready instance | `'approval_required_func' must be callable or None, got '<type>'.` / `'args' and 'kwargs' are only valid when 'service' is a class.` |

`ConfigurationError`, `ServiceError`, `MiddlewareError` and `HitlError` are the
intermediate categories; `HumanInputRetry` is raised by your HITL logic and is
not part of this hierarchy.

## Public API

Everything below is importable from `to_tool_manager`:

| Export | Kind | Summary |
|---|---|---|
| `ToToolManager` | class | `CombinedCapability` exposing entities plus `extras` |
| `ToToolManagerCapability` | class | `AbstractCapability` exposing entity methods |
| `Entity` | dataclass | Entity source specification |
| `EntitySource` | type alias | Accepted source forms |
| `Service` | dataclass | Class-based service declaration (owns its live `instance`) |
| `Middleware` | class | Decorator-style middleware base class |
| `ToolMiddleware` | class | Middleware with `include` / `exclude` filters |
| `Include`, `Exclude` | dataclasses | Filter wrappers |
| `MethodsType` | type alias | `frozenset[str]` |
| `ApprovalRequiredFunc` | type alias | `Callable[[RunContext[Any], ToolDefinition, dict[str, Any]], bool]` |
| `EventEmitter` | class | HITL transport base class |
| `HumanInTheLoop` | class | HITL coordinator |
| `HumanInTheLoopCapability` | class | `AbstractCapability` resolving deferred approvals inline |
| `ToolApprovalRequest` | dataclass | Pending approval passed to HITL logic as `approval` |
| `HumanInputRetry` | exception | Retry signal raised by HITL logic |
| `ApprovalDecision` | dataclass | Normalized decision returned by `parse_decision` |
| `parse_decision` | function | Normalize the logic's return value into an `ApprovalDecision` |
| `DENIED_MESSAGE`, `MAX_RETRIES_MESSAGE` | constants | Default denial and exhaustion messages |
| `HumanInTheLoopMiddleware` | class | Global HITL middleware |
| `HumanInTheLoopToolMiddleware` | class | Per-method HITL middleware |
| `TTMError` | exception | Base class of all library exceptions |
| `ConfigurationError`, `ServiceError`, `MiddlewareError`, `HitlError` | exceptions | Intermediate categories |
| `InvalidSourceError`, `UnknownEntityMethodError`, `ToolNameConflictError`, `SelfDisableMiddlewareError` | exceptions | Configuration errors |
| `InvalidMiddlewareError`, `InvalidApprovalDecisionError` | exceptions | Middleware / HITL errors |

Pydantic-ai types are not re-exported: import `Hooks`, `Capability`,
`ModelRetry`, `RunContext`, etc. from `pydantic_ai`.

## Examples and use cases

### Runnable examples in `example/`

The [`example/`](example/) directory contains complete, runnable scripts and
applications. The scripts work offline through a scripted `FunctionModel`; set
`TTM_MODEL` to a pydantic-ai model string (and its provider key) to let a real
LLM drive them. `example/` is a uv workspace member, so `uv run` provisions
everything automatically:

| Example | What it shows |
|---|---|
| [`01_entities.py`](example/01_entities.py) | Live objects as tools, `Entity` filters, `prefix=True` |
| [`02_service.py`](example/02_service.py) | `Service` owning its instance, sync/async methods, error strings, middleware |
| [`03_middleware.py`](example/03_middleware.py) | Middleware ordering, `ToolMiddleware` filters, `disable_middlewares` |
| [`04_hitl_pause_resume.py`](example/04_hitl_pause_resume.py) | `requires_approval`, `approval_required_func`, `DeferredToolRequests` pause/resume, `ToolApproved`, `ToolDenied` |
| [`05_hitl_inline.py`](example/05_hitl_inline.py) | Inline approval with `HumanInTheLoopCapability`, retries, overrides, denials |
| [`06_hitl_middleware.py`](example/06_hitl_middleware.py) | `HumanInTheLoopMiddleware` / `HumanInTheLoopToolMiddleware` |
| [`cli/`](example/cli/) | Terminal chat with pydantic-ai's `Agent.to_cli()`; `Service` + inline `HumanInTheLoopCapability` asking `y/N` |
| [`website/`](example/website/) | FastAPI website with its own chat UI, SSE approval stream and offline tests |
| [`website-pydantic-ai/`](example/website-pydantic-ai/) | Starlette app from pydantic-ai's `Agent.to_web()` with built-in chat UI, streaming and native tool-approval controls |

```bash
# Scripts (offline via a scripted model unless TTM_MODEL is set)
uv run --directory example 01_entities.py
uv run --directory example 04_hitl_pause_resume.py
uv run --directory example 05_hitl_inline.py

# pydantic-ai built-in CLI
uv run --directory example/cli main.py

# FastAPI website example (custom UI + SSE approvals)
uv run --directory example/website main.py          # http://127.0.0.1:8000

# pydantic-ai built-in web UI (native approval buttons)
uv run --directory example/website-pydantic-ai main.py   # http://127.0.0.1:8000

# Run every example test offline
uv run --directory example pytest
```

The websites also work with `pip` (see [`example/website/requirements.txt`](example/website/requirements.txt)).
See [`example/README.md`](example/README.md) for details on each example.

### Audit middleware with method filters

```python
from to_tool_manager import Middleware, ToToolManager


class AuditWrites(Middleware):
    def __init__(self, log) -> None:
        self.log = log

    async def dispatch(self, func, /, *args, **kw):
        self.log.append(("call", kw))
        result = await func(*args, **kw)
        self.log.append(("result", result))
        return result


audit = AuditWrites(log=[])
ttm = ToToolManager(entities=[carro], middleware=[audit])
agent = Agent("openai:gpt-4o", capabilities=[ttm])
```

Use `ToolMiddleware` instead of `Middleware` with `include=["avanzar"]` to
audit only selected methods.

### Authorization policy with hooks

```python
from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.capabilities import Hooks
from to_tool_manager import ToToolManager

hooks = Hooks()


@hooks.on.before_tool_execute(tools=["delete", "refund"])
async def require_admin(ctx: RunContext[bool], *, call, tool_def, args):
    if not ctx.deps:
        raise ModelRetry(f"'{tool_def.name}' requires administrator privileges.")
    return args


agent = Agent(
    "openai:gpt-4o",
    capabilities=[ToToolManager(entities=[billing], extras=[hooks])],
    deps_type=bool,
)

result = agent.run_sync("Delete the open invoices", deps=True)
```

### Per-entity middleware and prefixes

```python
from to_tool_manager import Entity, ToToolManager

ttm = ToToolManager(
    entities=[
        Entity(entity=carro, middleware=[AuditWrites(log=[])]),
        Entity(entity=persona, include=["pagar_peaje"], prefix=True),
    ],
    prefix=True,
)

print(ttm.tool_names)
# ('carro_avanzar', 'carro_recargar', ..., 'persona_pagar_peaje')
```

### Disabling inherited middleware

```python
from to_tool_manager import Service

shared = [AuditWrites(log=[])]

orders = Service(
    name="orders",
    service=OrderService,
    instructions="Order management.",
    disable_middlewares=("AuditWrites",),
)

capabilities = [
    orders.build_as_capability(middleware=shared),
]
```

### Approval gates with HITL

Inline approval of the destructive tools of a service (marking + capability +
the library's `HumanInTheLoop`/`EventEmitter` transport):

```python
from pydantic_ai import Agent, RunContext
from pydantic_ai.tools import ToolDefinition
from to_tool_manager import (
    EventEmitter,
    HumanInTheLoop,
    HumanInTheLoopCapability,
    Service,
    ToolApprovalRequest,
)


class WaitForAnswerEmitter(EventEmitter):
    def __init__(self, transport) -> None:
        self.transport = transport

    async def emit(self, event_id: str, payload: dict) -> None:
        await self.transport.push({"id": event_id, "payload": payload})


async def approval_logic(emit, event_fn, approval: ToolApprovalRequest) -> bool:
    await emit("approval_request", approval.payload())
    return await wait_for_human_answer(approval.tool_call_id) == "approve"


def destructive(ctx: RunContext, tool_def: ToolDefinition, args: dict) -> bool:
    return tool_def.name in {"delete_task", "complete_task"}


hitl = HumanInTheLoop(WaitForAnswerEmitter(transport), approval_logic)
service = Service(
    name="tasks",
    service=TaskService,
    instructions="Task management.",
    approval_required_func=destructive,
)

agent = Agent(
    "openai:gpt-4o",
    capabilities=[
        service.build_as_capability(),
        HumanInTheLoopCapability(hitl),
    ],
)
```

Or let the run pause instead: omit `HumanInTheLoopCapability`, use
`output_type=[str, DeferredToolRequests]` on the `Agent`, and resume with
`DeferredToolResults` (see [Pause and resume](#pause-and-resume-deferred-approvals)).
For per-call interception without the deferred flow, wrap the capability in
`HumanInTheLoopToolMiddleware(include=["delete_task"], hitl=hitl)` — in that
mode `event_fn` is the tool call itself and can be invoked inside your logic if
the operation must run as part of the approved transaction.

### Offline testing with `FunctionModel`

Tests need no real provider. Use `pydantic_ai.models.function.FunctionModel`
(or `TestModel`) to script tool calls and assert state changes:

```python
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from to_tool_manager import ToToolManager

calls = {"n": 0}


def scripted_model(messages, info: AgentInfo) -> ModelResponse:
    calls["n"] += 1
    if calls["n"] == 1:
        return ModelResponse(parts=[ToolCallPart("avanzar", {"distancia": 10})])
    return ModelResponse(parts=[TextPart("done")])


agent = Agent(
    FunctionModel(scripted_model),
    capabilities=[ToToolManager(entities=[carro])],
)
result = await agent.run("drive")
assert carro.km == 10
```

## Migrating from 0.9.x

Version 1.0.0 redesigns the library around pydantic-ai capabilities.

- **Graph support removed.** `NodeMiddleware`, `NodeWrapper`,
  `GraphMiddlewareRunner` and the direct `pydantic-graph` dependency are gone.
  Use capability hooks (`Hooks`) instead.
- **`ToToolManager` is now a capability, not an agent orchestrator.** Build it
  with `entities=[...]` and pass it to `Agent(capabilities=[...])`. The old
  `Service`-orchestration API, `Module`, `TTMBuilder`, `BaseAgent`, `Manager`,
  sub-agents, skills and MCP export (`to_mcp_tool`) were removed.
- **`Service` exposes `build_as_capability()`** returning a pydantic-ai
  `Capability` that owns the live service instance (`Service.instance`),
  instantiated once from `args`/`kwargs` or accepted ready-made as
  `service=...`. `include`, `exclude`, plain `Middleware` and
  `disable_middlewares` are all honored. `defer_loading=True` reproduces lazy
  tool loading.
- **Middleware** is unchanged in spirit: subclass `Middleware` or
  `ToolMiddleware`, implement `dispatch`, use `Include` / `Exclude`. `dispatch`
  receives an awaitable `func`; wrappers are always async and preserve
  metadata/signatures.
- **Exceptions** are now a typed hierarchy rooted at `TTMError`
  (`ConfigurationError`, `ServiceError`, `MiddlewareError`, ...). See
  [Exceptions](#exceptions).
- **Dependencies** are narrowed to `pydantic-ai-slim`; provider extras are
  installed explicitly.

## License

MIT — see [LICENSE](LICENSE).
