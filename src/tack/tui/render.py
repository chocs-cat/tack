"""What the TUI shows for each row and each result, as Rich text.

Plain functions over the same results the CLI prints, so they can be tested
without running the app.
"""

from __future__ import annotations

import shlex
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from rich.text import Text

from tack import catalog, outdated, plugins, text
from tack.doctor.findings import WORDS, Finding
from tack.doctor.plugin_skills import carried
from tack.doctor.skills import frontmatter
from tack.status import PluginStatus, SkillStatus, SourceStatus
from tack.sync import Result
from tack.text import plural, tilde

SEVERITY_STYLE = {"error": "bold red", "warn": "yellow", "info": "cyan"}
# A skill's or a plugin's state in a harness (design.md *The TUI*).
STATE_STYLE = {
    "linked": "green",
    "installed": "green",
    "stale": "yellow",
    "disabled": "yellow",
    "missing": "yellow",
    "unavailable": "red",
    "conflict": "red",
    "collision": "red",
}
_PROBLEM_KINDS = (
    "source", "conflict", "collision", "after-save", "commit", "push", "refused", "error",
)  # fmt: skip


def diff(patch: str) -> Text:
    """A unified diff, colored."""
    out = Text()
    for line in patch.splitlines():
        if line.startswith(("+++", "---")):
            style = "bold"
        elif line.startswith("+"):
            style = "green"
        elif line.startswith("-"):
            style = "red"
        elif line.startswith("@@"):
            style = "cyan"
        elif line.startswith("diff "):
            style = "bold"
        else:
            style = ""
        out.append(line + "\n", style=style)
    return out


# --- skills ---------------------------------------------------------------------


def skill_detail(k: SkillStatus, findings: Iterable[Finding] = ()) -> Text:
    """`findings`: those about it (`concerning`)."""
    out = Text()
    out.append(k.name, style="bold")
    out.append(f"  from {k.source}\n")
    if k.path is not None:
        out.append(f"{tilde(k.path)}\n")
    out.append("\n")
    for harness, state in k.harnesses.items():
        out.append(f"{harness}: ")
        out.append(f"{state}\n", style=STATE_STYLE[state])
    _problems(out, findings)
    if k.path is None:
        return out
    try:
        meta = frontmatter((k.path / "SKILL.md").read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError):
        meta = {}
    if description := meta.get("description"):
        out.append(f"\n{description}\n")
    return out


# --- plugins --------------------------------------------------------------------


@dataclass(frozen=True)
class PluginAbout:
    """What a plugin's detail shows beyond its `status`: its description and
    the skills it supplies, read in the background."""

    description: str | None = None
    skills: list[str] = field(default_factory=list)


def plugin_abouts(plan: plugins.Plan) -> dict[tuple[str, str], PluginAbout]:
    """Each selected plugin's, by source and name. Its description is the first string
    `description` among its `plugin.json` files, else its catalog entry's
    (design.md *The TUI*)."""
    out: dict[tuple[str, str], PluginAbout] = {}
    for state in plan.sources:
        for sel in state.selected:
            read = catalog.files(sel.directory) if sel.directory else lambda _: None
            description = catalog.description(sel.plugin.entry, read)
            skills = sorted(carried(sel.directory, sel.plugin)) if sel.directory else []
            out[sel.source.name, sel.name] = PluginAbout(description, skills)
    return out


def plugin_detail(
    p: PluginStatus,
    source: SourceStatus | None,
    about: PluginAbout,
    findings: Iterable[Finding] = (),
) -> Text:
    """Where a plugin comes from (its source and the source's pin, or a
    `path` source's directory) and, for one from another repository, its
    repository and clone; tack's copy, its version, its state in each
    harness it targets, the `findings` about it (`concerning`), its
    description, and the skills it supplies."""
    out = Text()
    out.append(p.name, style="bold")
    out.append(f"  from {p.source}\n")
    if source is not None:
        pinned = f", {_pin(source)}" if source.kind == "git" else ""
        out.append(f"source: {_location(source)}{pinned}\n")
    if (r := p.repository) is not None:
        where = r.url if r.path is None else f"{r.url} ({r.path})"
        out.append(f"repository: {where} at {r.commit[:12]}\n")
        out.append(f"clone: {tilde(r.clone)} ({r.state})\n")
    if p.path is not None:
        out.append(f"copy: {tilde(p.path)}\n")
    out.append(f"version: {p.version or 'none'}\n\n")
    for harness, state in p.harnesses.items():
        out.append(f"{harness}: ")
        out.append(f"{state}\n", style=STATE_STYLE[state])
    _problems(out, findings)
    if about.description:
        out.append(f"\n{about.description}\n")
    if about.skills:
        out.append(f"\n{plural(len(about.skills), 'skill')}: {', '.join(about.skills)}\n")
    return out


# --- sources --------------------------------------------------------------------


def source_state(s: SourceStatus, up: outdated.SourceReport | None, *, fetching: bool) -> Text:
    """A source's state, briefly, for its row."""
    if s.kind == "shipped":
        # Its version stands where a git source shows its pin.
        if s.state != "ok":
            return Text(s.state, style="red")
        return Text(f"version {s.version}", style="green")
    if s.kind == "path":
        if s.state != "ok":
            return Text(s.state, style="red")
        edits = []
        if s.uncommitted:
            edits.append(f"{len(s.uncommitted)} uncommitted")
        if s.unpushed:
            edits.append(f"{len(s.unpushed)} unpushed")
        return Text(", ".join(edits), style="yellow") if edits else Text("clean", style="green")
    if up is not None:
        if up.state == "current":
            return Text("current", style="green")
        if up.state == "behind":
            return Text(f"{up.behind} behind", style="yellow")
        return Text(up.state, style="red")
    if s.state != "ok":
        return Text(s.state, style="red")
    return Text("fetching..." if fetching else "pinned", style="dim")


def _location(s: SourceStatus) -> str:
    if s.kind == "shipped":
        return f"tack's own plugin (version {s.version})"
    return tilde(s.location) if s.kind == "path" else f"{s.location} ({s.ref or 'default branch'})"


def _pin(s: SourceStatus) -> str:
    if s.commit and s.locked:
        return f"pinned {s.commit[:12]} on {s.locked.date().isoformat()}"
    return "not pinned"


def source_detail(
    s: SourceStatus,
    up: outdated.SourceReport | None,
    *,
    selects_skills: bool = True,
    selects_plugins: bool = False,
    here: bool = True,
) -> Text:
    """`selects_skills`: whether the source's `skills` isn't `[]`; a source
    that selects none has no skills line (design.md *The TUI*, Sources).
    `selects_plugins`: whether its `plugins` isn't `[]`, which `outdated`'s
    text needs to say what didn't change. `here`: whether it is in Sources,
    where `u` is."""
    update = "u" if here else "u in Sources (2)"

    def keyed(note: str) -> str:
        """A source's state as the CLI words it, with a key for the command."""
        return note.replace("`tack sync`", "s").replace(f"`tack update {s.name}`", update)

    out = Text()
    out.append(s.name, style="bold")
    out.append(f"  {_location(s)}\n")
    if s.kind == "shipped":
        out.append("it comes with tack: upgrading tack (U) updates it\n")
    if s.commit and s.locked:
        out.append(f"{_pin(s)}\n")
    if s.state != "ok":
        out.append(keyed(text.source_note(s.state, s.name, s.root)) + "\n", style="red")
    if selects_skills:
        out.append(f"{plural(len(s.skills), 'skill')}: {', '.join(s.skills)}\n")
    if s.plugins:
        out.append(f"{plural(len(s.plugins), 'plugin')}: {', '.join(s.plugins)}\n")
    if s.uncommitted:
        out.append(f"uncommitted edits to {', '.join(s.uncommitted)}\n", style="yellow")
    if s.unpushed:
        out.append(f"unpushed commits touching {', '.join(s.unpushed)}\n", style="yellow")
    if up is None or up.state == s.state:  # it has nothing to add
        return out
    out.append("\n")
    if up.state == "current":
        out.append("up to date with upstream\n", style="green")
        return out
    if up.state != "behind":
        out.append(f"{keyed(up.message or up.state)}\n", style="red")
        return out
    span = f"{(up.pin or '')[:12]} -> {(up.tip or '')[:12]}"
    out.append(
        f"{plural(up.behind, 'commit')} behind ({span}); {update} updates it\n", style="yellow"
    )
    if up.rewritten:
        out.append("upstream rewrote its history: the tip no longer contains the pin\n", "red")
    for line in text.upstream_changes(up, selects_plugins):
        out.append(f"{line}\n")
    for c in up.commits:
        out.append(f"{c.commit[:12]} ", style="dim")
        out.append(f"{c.subject}\n")
    if up.diff:
        out.append("\n")
        out.append_text(diff(up.diff))
    return out


# --- problems -------------------------------------------------------------------


def finding_row(f: Finding) -> list[Text]:
    """A global finding's cells: how bad it is, and what is wrong."""
    severity = Text(WORDS[f.severity][0], style=SEVERITY_STYLE[f.severity])
    return [severity, Text(" ".join(f.message.split()))]


def finding_detail(f: Finding) -> Text:
    """A global finding's; a project's are in its detail (tack.tui.projects)."""
    out = _finding(f)
    if f.path is not None:
        out.append(f"\nin: {tilde(f.path)}\n", style="dim")
    return out


def _finding(f: Finding) -> Text:
    """What is wrong, and the key that fixes it; with none, the message says
    what to do by hand."""
    out = Text()
    out.append(WORDS[f.severity][0], style=SEVERITY_STYLE[f.severity])
    out.append(f"  {f.message}\n")
    match f.command:
        case ("tack", "sync", *_):
            out.append("press s to fix it\n", style="green")
        case ("tack", "update", name, *_):
            out.append(f"in Sources (2), press u on {name} to fix it\n", style="green")
        case (*command,) if command:
            out.append(f"{shlex.join(command)} fixes it\n", style="green")
    return out


def concerning(k: SkillStatus | PluginStatus, findings: Iterable[Finding]) -> list[Finding]:
    """The findings about a skill or a plugin."""
    area = "skills" if isinstance(k, SkillStatus) else "plugins"
    return [
        f
        for f in findings
        if f.area == area
        and (k.source, k.name) in f.about
        and (f.harness is None or f.harness in k.harnesses)
    ]


def _problems(out: Text, findings: Iterable[Finding]) -> None:
    for f in findings:
        out.append("\n")
        out.append_text(_finding(f))


# --- what needs attention in the other view ---------------------------------------


Known = Literal["checking", "failed", "known"]  # whether a scope's last answer stands


def attention(scope: str, known: Known, needing: int, key: str, *, covered: bool = True) -> Text:
    """How many things need attention in a scope, for the view of the other
    one (design.md *The TUI*, DEC-44); `key` shows them. `covered`: whether
    there was anything to check."""
    see = "it" if needing == 1 else "them"
    if known == "checking":
        said, style = "checking...", "dim"
    elif known == "failed":
        said, style = f"tack can't check this now; press {key} to see why", "red"
    elif not covered:
        said, style = f"none to check; press {key} to see why", "dim"
    elif needing:
        verb = "needs" if needing == 1 else "need"
        said, style = f"{needing} {verb} attention; press {key} to see {see}", "yellow"
    else:
        said, style = "nothing needs attention", "green"
    return Text.assemble(f"{scope}: ", (said, style))


def needing(findings: Iterable[Finding]) -> int:
    """How many findings `doctor` exits 1 for."""
    return sum(f.severity != "info" for f in findings)


# --- results --------------------------------------------------------------------


def result(r: Result, idle: str) -> Text:
    """A changing command's result, as the CLI prints it, colored."""
    out = Text()
    in_diff = False
    for line in text.result_text(r, idle).splitlines():
        if line.startswith(("--- ", "+++ ")):
            in_diff = True
        if in_diff and line[:1] in "+-@ " and line:
            out.append_text(diff(line))
            continue
        in_diff = False
        if line.startswith("note: "):
            out.append(line + "\n", style="cyan")
        elif line.split(":", 1)[0] in _PROBLEM_KINDS:
            out.append(line + "\n", style="red")
        else:
            out.append(line + "\n")
    return out


def diffs(r: Result) -> str:
    """Every diff in a result, for a pager."""
    return "".join(c.diff for c in r.changes if c.diff)
