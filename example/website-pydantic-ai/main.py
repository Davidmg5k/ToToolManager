"""Entry point for the pydantic-ai built-in web UI example.

Run from this directory with uv::

    uv run main.py

or from the repository root::

    uv run --directory example/website-pydantic-ai main.py

Then open http://127.0.0.1:8000 and try ``Delete task 1``: the built-in UI
shows an approval request before the tool runs.
"""

from __future__ import annotations

from web_agent import create_app

app = create_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
