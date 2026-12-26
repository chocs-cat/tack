from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

Severity = Literal["error", "warn", "info"]
Area = Literal["instructions", "skills", "plugins", "hooks", "sources"]
Command = tuple[str, ...]
SEVERITIES: tuple[Severity, ...] = ("error", "warn", "info")
# Each severity for people: one, and several.
WORDS: dict[Severity, tuple[str, str]] = {
    "error": ("error", "errors"),
    "warn": ("warning", "warnings"),
    "info": ("info", "info"),
}


@dataclass(frozen=True)
class Finding:
    id: str  # stable: scripts match on it
    severity: Severity
    message: str  # the effect; without a `command`, also what to do by hand
    path: Path | None = None  # the file or directory it is about
    harness: str | None = None
    project: Path | None = None  # None for global findings
    fix: str | None = None  # the `tack fix` fix, where one exists
    area: Area = field(kw_only=True)
    # The tack command that makes it go away, run as it is from anywhere (DEC-41).
    command: Command | None = None
    # The skills or plugins (by `area`) of the manifest it is about, each its
    # source and name: the TUI shows it with them. Not part of `--json`.
    about: tuple[tuple[str, str], ...] = field(default=(), compare=False, metadata={"json": False})


def counted(findings: Sequence[Finding]) -> str:
    """How many of each severity, for people; "" for none."""
    counts = {s: sum(f.severity == s for f in findings) for s in SEVERITIES}
    return ", ".join(f"{n} {WORDS[s][n != 1]}" for s, n in counts.items() if n)


def worst(findings: Sequence[Finding]) -> Severity | None:
    return next((s for s in SEVERITIES if any(f.severity == s for f in findings)), None)
