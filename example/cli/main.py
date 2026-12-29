"""Entry point for the CLI example.

Run from this directory with uv::

    uv run main.py

or from the repository root::

    uv run --directory example/cli main.py

Try: ``Add a note to buy milk``, ``List my notes``, ``Delete note 1`` (asks
for approval in the terminal).
"""

from __future__ import annotations

from cli_agent import main

if __name__ == "__main__":
    main()
