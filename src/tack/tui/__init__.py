"""The TUI: a Textual app over the same operations as the CLI.

Textual is imported only when the app runs, so the CLI starts as fast as it
did without it.
"""

from __future__ import annotations

from pathlib import Path


def run(config_dir: Path | None = None) -> list[str] | None:
    """Run the app until it quits. After an upgrade of tack: the command that
    starts the new one, which the caller becomes."""
    from tack.tui.app import TackApp

    app = TackApp(config_dir)
    app.run()
    return app.restart
