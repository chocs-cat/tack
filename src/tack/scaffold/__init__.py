"""`tack fix`: apply `doctor`'s fixes to one project (design.md *Fixing a
project*), for the command and the TUI. `scaffold` applies a single one, for the
command's old form, `tack scaffold FIX PATH`.

A fix writes, moves and removes files so that the project's findings with
that fix go away, and never commits. Each fix plans before it changes
anything: one it can't apply safely raises a Refusal, and the project is left
as it was. A dry run records the changes, with a diff for each file written,
and makes none.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from pathlib import Path

from tack import doctor
from tack.config import Config, UsageError
from tack.doctor.findings import Finding
from tack.scaffold import hooks, instructions, skills
from tack.scaffold.writer import Failed, Refusal, Writer
from tack.sync import Problem, Result
from tack.text import tilde

FIXES: dict[str, Callable[[Config, Writer, str | None], None]] = {
    "agents-md": instructions.fix,
    "skills-dir": skills.fix,
    "hooks": hooks.fix,
}


@dataclass
class Fixed(Result):
    """What `fix` did to `project`, and the findings it had that no fix covers."""

    project: Path = field(kw_only=True)
    by_hand: list[Finding] = field(kw_only=True)


def fix(
    cfg: Config,
    project: Path,
    fixes: Collection[str] = (),
    *,
    source: str | None = None,
    dry_run: bool = False,
) -> Fixed:
    """Apply every fix `project`'s findings name, or only those of them in
    `fixes`, each on its own: one that is refused, or fails, stops no other.
    `source` is the harness whose hooks win a mismatch."""
    _check(cfg, project, fixes, source)
    findings = doctor.check_project(cfg, project)
    needed = {f.fix for f in findings}
    result = Fixed(dry_run, project=project, by_hand=[f for f in findings if f.fix is None])
    for name in FIXES:
        if name in needed and (not fixes or name in fixes):
            _apply(cfg, name, project, source, result, label=f"{name}: ")
    return result


def scaffold(
    cfg: Config,
    fix: str,
    project: Path,
    *,
    source: str | None = None,
    dry_run: bool = False,
) -> Result:
    """Apply `fix` to `project`; `source` is the harness whose hooks win a mismatch."""
    _check(cfg, project, [fix], source)
    result = Result(dry_run)
    if any(f.fix == fix for f in doctor.check_project(cfg, project)):
        _apply(cfg, fix, project, source, result)
    return result


def _check(cfg: Config, project: Path, fixes: Collection[str], source: str | None) -> None:
    for name in fixes:
        if name not in FIXES:
            raise UsageError(f"no fix named {name!r}; the fixes are {', '.join(FIXES)}")
    if source is not None and fixes and "hooks" not in fixes:
        raise UsageError("--from applies to the hooks fix")
    if source is not None and source not in cfg.harnesses:
        raise UsageError(f"no harness named {source!r}")
    if source is not None and source not in cfg.hook_harnesses:
        raise UsageError(f"tack doesn't copy {source}'s hooks, so --from can't name it (DEC-49)")
    if not project.is_dir():
        raise UsageError(f"there is no directory at {tilde(project)}")


def _apply(
    cfg: Config, name: str, project: Path, source: str | None, result: Result, label: str = ""
) -> None:
    try:
        FIXES[name](cfg, Writer.at(project, result), source)
    except Refusal as e:
        result.problems.append(Problem("refused", f"{label}{e}", path=project))
    except Failed:
        pass  # reported where it happened
