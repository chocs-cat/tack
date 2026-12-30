"""What the TUI's Projects view shows and offers (design.md *The TUI*).

Plain functions over the audit's findings: moving through the view reads
nothing and runs nothing.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence

from catkit_py.tui import STYLES
from catkit_py.tui import status as marked
from rich.cells import cell_len
from rich.text import Text

from tack import doctor
from tack.doctor.findings import SEVERITIES, WORDS, Area, Finding, counted, worst
from tack.scaffold import FIXES
from tack.text import plural, tilde
from tack.tui.render import SEVERITY_STATUS

AREAS: tuple[Area, ...] = ("instructions", "skills", "hooks", "plugins")
SCOPE = "Project instructions conformity audit (project extensions are not managed by tack)."
# The columns' padding, a cell each side, and the table's scrollbar.
FRAME = 2 * (1 + len(AREAS)) + 2
ROOM = 20  # what a path gets before the states are shortened for it
LEAST = 8  # and before they lose their words
CHECKING = "checking your projects..."
INVITATION = (
    "No project folders are chosen yet: press c to name the folders that hold your projects, "
    "and tack checks every git repository in them."
)
# What each fix does, in words. Its changes to a project are the preview's.
DOES = {
    "agents-md": "keep the instructions in AGENTS.md, and have CLAUDE.md import it",
    "skills-dir": "keep the skills in .agents/skills, and make .claude/skills a link to it",
    "hooks": "register each hook for both Claude Code and Codex, the same way",
}


def needs_attention(p: doctor.Project) -> bool:
    """Whether `tack doctor` would exit 1 for it."""
    return any(f.severity != "info" for f in p.findings)


def ordered(projects: Iterable[doctor.Project]) -> list[doctor.Project]:
    return sorted(projects, key=lambda p: (not needs_attention(p), str(p.path)))


def table(listed: Sequence[doctor.Project], width: int) -> list[list[Text]]:
    """Each project's cells: its path, then its state in each of `AREAS`. They
    fit in `width`, so that no state is off screen: a path loses its start, as
    its end says which it is, and a state all but its worst severity, then that
    severity's word, which its glyph tells too. The detail has all of both."""
    states: list[list[Text]] = []
    room = 0
    for form, least in (("full", ROOM), ("worst", LEAST), ("glyph", 0)):
        states = [[_state(p, area, form) for area in AREAS] for p in listed]
        columns = zip(AREAS, *states, strict=True)
        room = width - FRAME - sum(max(cell_len(str(c)) for c in column) for column in columns)
        if room >= least:
            break
    return [
        [Text(_end(tilde(p.path), max(room, 1))), *cells]
        for p, cells in zip(listed, states, strict=True)
    ]


def _state(p: doctor.Project, area: Area, form: str) -> Text:
    found = [f for f in p.findings if f.area == area]
    severity = worst(found)
    if severity is None:
        return marked("ok", "in step")
    shown = counted(found)
    if form != "full":
        first = [f for f in found if f.severity == severity]
        rest = len(found) - len(first)
        shown = counted(first) if form == "worst" else str(len(first))
        shown += f" +{rest}" if rest else ""
    return marked(SEVERITY_STATUS[severity], shown)


def _end(path: str, room: int) -> str:
    """The end of `path` that fits in `room` columns."""
    if cell_len(path) <= room:
        return path
    while path and cell_len(path) >= room:
        path = path[1:]
    return f"…{path}"


def summary(audited: doctor.Projects) -> str:
    """What the audit covered, and the clones it skipped; "" for nothing."""
    parts = []
    if audited.projects:
        if n := sum(map(needs_attention, audited.projects)):
            attention = f"{n} {'needs' if n == 1 else 'need'} attention"
        elif any(p.findings for p in audited.projects):  # info alone
            attention = "none needs attention"
        else:
            attention = "all in step"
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


def nothing(why: str, remedy: str) -> Text:
    """In place of a project's detail when tack covers none: `status` and
    `doctor`'s advice (`doctor.projects.uncovered`), whether or not the
    invitation is there too."""
    return Text("\n\n".join(filter(None, (why, remedy))))


def detail(p: doctor.Project) -> Text:
    """A project's findings, worst first, and what fixing it would do."""
    out = Text()
    out.append(f"{tilde(p.path)}\n", style="bold")
    if not p.findings:
        out.append("\n").append_text(marked("ok", "in step: every agent sees the same here\n"))
        return out
    fixes = offered(p.findings)
    for f in sorted(p.findings, key=lambda f: SEVERITIES.index(f.severity)):
        severity = marked(SEVERITY_STATUS[f.severity], WORDS[f.severity][0])
        out.append("\n").append_text(severity)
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
        out.append(f"- {DOES[name]}\n", style=STYLES["ok"])
    if asks_whose(p.findings, fixes):
        out.append("It first asks whose version of the hooks to keep.\n")
    if len(fixes) > 1:
        out.append("F", style="bold")
        out.append(" does only one of these.\n")
    return out
