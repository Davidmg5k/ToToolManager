# ToToolManager examples

Complete, runnable examples for `to-tool-manager` 1.0.

## Running with uv

`example/` is a uv workspace member declared in `pyproject.toml`. `uv run`
creates/syncs the environment (the library itself, `pydantic-ai-slim[cli,web,groq]`,
FastAPI, uvicorn, SSE and the test tools) automatically — no manual `pip install`
is needed:

```bash
# Scripts (from the repository root; they accept TTM_MODEL to use a real model)
uv run --directory example 01_entities.py

# Interactive CLI built on pydantic-ai's Agent.to_cli()
uv run --directory example/cli main.py

# FastAPI website with SSE approvals
uv run --directory example/website main.py

# Website served by pydantic-ai's Agent.to_web()
uv run --directory example/website-pydantic-ai main.py

# Run every example test offline
uv run --directory example pytest
```

From inside each directory the shorter `uv run main.py` works the same way.
All commands below can also be run with plain `pip`/`python` in an environment
that has the dependencies from `example/pyproject.toml` installed
(`example/website/requirements.txt` covers the FastAPI website).

## Offline by default

Every script in this directory works **without API keys or network access**.
When `TTM_MODEL` is not set, the script builds a scripted
`pydantic_ai.models.function.FunctionModel` (see `_support.py`) that issues the
tool calls shown in the output. Set `TTM_MODEL` to any pydantic-ai model string
to let a real LLM drive the same agent:

```bash
uv run --directory example 01_entities.py

# with a real model and provider (the example extra installs groq)
# PowerShell:
$env:TTM_MODEL="groq:openai/gpt-4o-mini"; uv run --directory example 01_entities.py
# bash:
TTM_MODEL=groq:openai/gpt-4o-mini uv run --directory example 01_entities.py
```

The CLI and both websites also read `TTM_MODEL` (default
`groq:openai/gpt-oss-120b`) or accept a model directly (`--model`, or the
`model=` argument of `create_app`). The websites need network access because
the model runs remotely; their tests are offline.

## Scripts

| File | What it shows |
|---|---|
| `_support.py` | Shared helpers: `ScriptedModel`, `resolve_model`, `banner` |
| `01_entities.py` | Live Python objects as tools via `ToToolManager`; live state mutation; `Entity(include=...)` and `prefix=True` |
| `02_service.py` | `Service` wrapping a class and owning its instance (`service.instance`); sync and async methods; service exceptions become error strings; `Middleware` |
| `03_middleware.py` | Middleware ordering (last in list = outermost), `ToolMiddleware(include=...)`, `disable_middlewares`, capability-level middleware on live objects |
| `04_hitl_pause_resume.py` | `requires_approval` / `approval_required_func`; pause with `DeferredToolRequests`; resume with `DeferredToolResults` using `True`, `ToolApproved(override_args=...)` and `ToolDenied(...)`; selective approval |
| `05_hitl_inline.py` | `HumanInTheLoopCapability` resolving pending approvals inline inside one run: approve, retry (`HumanInputRetry`), override arguments, custom denial message, exhausted retries |
| `06_hitl_middleware.py` | Decorator-style `HumanInTheLoopToolMiddleware` (filtered) and `HumanInTheLoopMiddleware` (every tool), including denial |

## pydantic-ai interfaces

`to-tool-manager` capabilities are standard pydantic-ai capabilities, so they
work with any pydantic-ai interface. Two ready-made examples cover the built-in
UI interfaces from pydantic-ai:

| Directory | Interface | What it shows |
|---|---|---|
| [`cli/`](cli/) | `Agent.to_cli()` | Terminal chat (`cli_agent.py`, entry point `main.py`): `NotesService` via `Service`, deleting a note marked with `approval_required_func` and resolved inline with `HumanInTheLoopCapability` — the logic prints the pending call and asks `y/N` before the tool runs. Tests stub `run_chat` and drive the agent with a scripted model (`tests/test_cli.py`). |
| [`website-pydantic-ai/`](website-pydantic-ai/) | `Agent.to_web()` | Starlette app with pydantic-ai's bundled chat UI, streaming and **native** tool-approval buttons. `TaskService` via `Service` + audit middleware; `complete_task` and `delete_task` require approval (`approval_required_func`) and the agent declares `output_type=[str, DeferredToolRequests]` so the UI renders an approval request and resumes with the user's decision. Tests exercise `/api/health`, `/api/configure`, streaming, approval request/approve/deny offline (`tests/test_web_ui.py`). |

Both need the pydantic-ai extras `cli` (`rich`, `prompt_toolkit`, …) and `web`
(`starlette`, `uvicorn`), already listed in `example/pyproject.toml`.

### CLI example

```bash
uv run --directory example/cli main.py
# with a chosen model:
uv run --directory example/cli main.py --model groq:openai/gpt-4o-mini
```

Try `Add a note to buy milk`, `List my notes`, `Delete note 1` (asks `y/N` in
the terminal).

### pydantic-ai web UI example

```bash
uv run --directory example/website-pydantic-ai main.py
# http://127.0.0.1:8000
```

Try `List the tasks`, `Create a task: …`, `Delete task 1`: the built-in UI
streams the tool call and shows approve/reject controls before it runs.

## Client-side website example (FastAPI)

`website/` is a task-manager app with its own FastAPI routes and HTML/JS chat
UI instead of pydantic-ai's bundled UI:

- `TaskService` is exposed as agent tools via `Service.build_as_capability()`
  with an `AuditMiddleware` outer layer.
- `complete_task` and `delete_task` require human approval (`approval_required_func`).
- `HumanInTheLoopCapability` resolves the approval inline: it emits an
  `approval_request` event over SSE (`GET /api/events`), waits for the browser
  to `POST /api/approvals/{call_id}` (`approved` + optional denial `message`)
  and returns the decision to the agent run.

```bash
# with uv (recommended)
uv run --directory example/website main.py      # http://127.0.0.1:8000

# or with pip
cd example/website
pip install -r requirements.txt
python main.py
```

Set `TTM_MODEL` (default `groq:openai/gpt-oss-120b`) before starting, e.g.:

```bash
$env:TTM_MODEL="groq:openai/gpt-oss-120b"
uv run --directory example/website main.py
```

### Offline tests

Every example ships offline tests that inject a scripted `FunctionModel`
(`cli/tests`, `website/tests`, `website-pydantic-ai/tests`):

```bash
# from the repository root with uv
uv run --directory example pytest

# or with the root environment
pytest example
```

### Layout

```
example/
├── _support.py                     # ScriptedModel, resolve_model, banner
├── 01_entities.py … 06_hitl_middleware.py
├── pyproject.toml                  # uv workspace member with the example deps + tests
├── cli/
│   ├── cli_agent.py                # NotesService + HumanInTheLoopCapability + Agent.to_cli()
│   ├── main.py                     # entry point
│   ├── conftest.py
│   └── tests/test_cli.py
├── website/
│   ├── main.py                     # ASGI entry point (uvicorn main:app)
│   ├── requirements.txt            # pip alternative for this example
│   ├── conftest.py                 # makes `app` importable in the example tests
│   ├── app/
│   │   ├── __init__.py             # create_app(model=None)
│   │   ├── agent.py                # Service + ToToolManager + middleware + HITL capability
│   │   ├── approvals.py            # ApprovalHub, SSEEventEmitter, approval_logic, build_hitl
│   │   ├── middleware.py           # AuditMiddleware
│   │   ├── routes.py               # GET /, /api/tasks, /api/approvals, /api/events; POST /api/chat, /api/approvals/{call_id}
│   │   ├── schemas.py              # pydantic request/response models
│   │   └── services.py             # TaskStore and TaskService (agent tools)
│   ├── static/index.html           # single-page chat + approval UI
│   └── tests/test_app.py           # offline tests (11 tests)
└── website-pydantic-ai/
    ├── main.py                     # serves create_app() with uvicorn
    ├── task_service.py             # TaskStore and TaskService (agent tools)
    ├── web_agent.py                # Service + middleware + Agent.to_web()
    ├── conftest.py
    └── tests/test_web_ui.py        # offline tests
```

## HITL at a glance

The library merges two HITL paths:

1. **pydantic-ai native deferred approvals (pause / resume)** — mark tools with
   `requires_approval=True` or `approval_required_func=...` on `Entity`,
   `ToToolManager`, `ToToolManagerCapability` or `Service`. Without a handler
   the run stops with a `DeferredToolRequests` output; resume it with
   `DeferredToolResults` (`True`, `ToolApproved`, `ToolDenied`). With the
   built-in web UI (`website-pydantic-ai/`), the adapter streams the approval
   request and supplies `DeferredToolResults` from the browser's decision.
   See `04_hitl_pause_resume.py`.
2. **Inline approval with `HumanInTheLoopCapability`** — the same marked tools,
   but the pending approvals are resolved inside the same run by
   `HumanInTheLoop` + `EventEmitter` (emit → wait → validate → retry). The
   logic receives the pending call as `approval: ToolApprovalRequest` and
   returns the decision (`None`/`True` approve, `False` deny, `ToolApproved`
   override, `ToolDenied` deny with message, or raise `HumanInputRetry`).
   See `05_hitl_inline.py`, `cli/` and `website/`.
3. **Legacy decorator middlewares** — `HumanInTheLoopMiddleware` and
   `HumanInTheLoopToolMiddleware` intercept tool calls per call without the
   deferred flow, using the same decision contract. See `06_hitl_middleware.py`.
