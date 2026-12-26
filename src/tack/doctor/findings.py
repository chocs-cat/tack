from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

Severity = Literal["error", "warn", "info"]
Area = Literal["instructions", "skills", "plugins", "hooks", "sources"]
Command = tuple[str, ...]
SEVERITIES: tuple[Severity, ...] = ("error", "warn", "info")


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
