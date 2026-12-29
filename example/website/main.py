"""ASGI entry point for the website example.

With uv (recommended), from the repository root or from this directory::

    uv run --directory example/website main.py
    # or: cd example/website && uv run main.py

With an ASGI server::

    uv run --directory example/website uvicorn main:app --reload

With pip instead of uv, install ``requirements.txt`` and run ``python main.py``.
Set ``TTM_MODEL`` (default ``groq:openai/gpt-oss-120b``) to choose the model.
"""

from __future__ import annotations

from app import create_app

app = create_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
