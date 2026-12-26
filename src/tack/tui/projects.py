"""What the TUI's Projects view shows and offers (design.md *The TUI*).

Plain functions over the audit's findings: moving through the view reads
nothing and runs nothing.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable

from rich.text import Text

from tack import doctor
from tack.doctor.findings import SEVERITIES, WORDS, Area, Finding, counted, worst
from tack.scaffold import FIXES
from tack.text import plural, tilde
from tack.tui.render import SEVERITY_STYLE

AREAS: tuple[Area, ...] = ("instructions", "skills", "hooks", "plugins")
SCOPE = (
    "The repository you are in, and those in the folders you choose. "
    "tack checks them, and changes one only when you ask."
)
WIDEST = 40  # a path in a row; the detail has all of it
CHECKING = "checking your projects..."
INVITATION = (
    "No project folders are chosen yet: press c to name the folders that hold your projects, "
    "and tack checks every git repository in them."
)
# What each fix does, in words. Its changes to a project are the preview's.
DOES = {
    "agents-md": "keep the instructions in AGENTS.md, and have CLAUDE.md import it",
    "skills-dir": "keep the skills in .agents/skills, and make .claude/skills a link to it",
    "hooks": "register each hook for every agent, the same way",
}


def needs_attention(p: doctor.Project) -> bool:
    """Whether `tack doctor` would exit 1 for it."""
    return any(f.severity != "info" for f in p.findings)


def ordered(projects: Iterable[doctor.Project]) -> list[doctor.Project]:
    return sorted(projects, key=lambda p: (not needs_attention(p), str(p.path)))


def row(p: doctor.Project) -> list[Text]:
    """A project's cells: its path, then its state in each of `AREAS`."""
    path = tilde(p.path)  # its end says which it is, and leaves the states room
    cells = [Text(path if len(path) <= WIDEST else f"…{path[1 - WIDEST :]}")]
    for area in AREAS:
        found = [f for f in p.findings if f.area == area]
        style = SEVERITY_STYLE[severity] if (severity := worst(found)) else "green"
        cells.append(Text(counted(found) or "in step", style=style))
    return cells


def summary(audited: doctor.Projects) -> str:
    """What the audit covered, and the clones it skipped; "" for nothing."""
    parts = []
    if audited.projects:
        n = sum(map(needs_attention, audited.projects))
        attention = f"{n} {'needs' if n == 1 else 'need'} attention" if n else "all in step"
        parts.append(f"{plural(len(audited.projects), 'project')}, {attention}")
    if audited.clones:
        parts.append(f"{plural(len(audited.clones), 'clone')} of others' projects skipped")
    return "; ".join(parts)


# --- fixes ----------------------------------------------------------------------


def offered(findings: Iterable[Finding]) -> list[str]:
    """The fixes tack has something to do for: those of a finding with a
    `command`, or of a `hook-mismatch`, for which the app asks whose version to
    keep (DEC-43). Another finding with a `fix` can be one it can't help."""
    names = {f.fix for f in findings if f.command is not None or f.id == "hook-mismatch"}
    return [name for name in FIXES if name in names]


def asks_whose(findings: Iterable[Finding], fixes: Collection[str]) -> bool:
    """Whether applying `fixes` needs to know whose version of a hook to keep."""
    return "hooks" in fixes and any(f.id == "hook-mismatch" for f in findings)


# --- the detail -----------------------------------------------------------------


def detail(p: doctor.Project) -> Text:
    """A project's findings, worst first, and what fixing it would do."""
    out = Text()
    out.append(f"{tilde(p.path)}\n", style="bold")
    if not p.findings:
        out.append("\nin step: every agent sees the same here\n", style="green")
        return out
    fixes = offered(p.findings)
    for f in sorted(p.findings, key=lambda f: SEVERITIES.index(f.severity)):
        out.append(f"\n{WORDS[f.severity][0]}", style=SEVERITY_STYLE[f.severity])
        out.append(f"  {f.message}\n")
        if f.path is not None:
            inside = f.path.is_relative_to(p.path)
            out.append(f"in: {f.path.relative_to(p.path) if inside else tilde(f.path)}\n", "dim")
    if not fixes:
        out.append("\ntack has no fix for this project; what is left is yours to do by hand\n")
        return out
    out.append("\nf", style="bold")
    out.append(" fixes this project, after showing you the changes. It would:\n")
    for name in fixes:
        out.append(f"- {DOES[name]}\n", style="green")
    if asks_whose(p.findings, fixes):
        out.append("It first asks whose version of the hooks to keep.\n")
    if len(fixes) > 1:
        out.append("F", style="bold")
        out.append(" does only one of these.\n")
    return out
