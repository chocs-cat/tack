"""Which actions the TUI offers (design.md *The TUI*, *Which actions are
offered*): one is left out when tack already knows it would do nothing or be
refused. What tack doesn't know doesn't leave one out."""

from __future__ import annotations

from dataclasses import dataclass

from tack.outdated import SourceReport

GLOBAL = ("skills", "sources", "checks")  # Global's tabs, by id
PROJECTS = "projects"
# The actions that depend on where the app is. The others are always offered.
ACTIONS = (
    "sync", "update", "add", "remove", "pager", "fix", "fix_one", "folders", "sort_next",
    "sort_reverse", "group", "settings",
)  # fmt: skip


@dataclass(frozen=True)
class Here:
    """Where the app is, and what it knows there."""

    place: str  # one of GLOBAL, or PROJECTS
    readable: bool = True  # not so once the manifest was found not to load
    items: bool = False  # whether the skills and plugins table has rows
    source: str | None = None  # the kind of the source under the cursor in Sources
    upstream: SourceReport | None = None  # what the last fetch found for it
    fetching: bool = False
    fixes: int = 0  # how many fixes tack has for the project under the cursor
    roots: bool = False  # whether project folders are chosen


def offered(action: str, here: Here) -> bool:
    sources = here.place == "sources"
    up = here.upstream
    match action:
        case "sync":
            return here.place in GLOBAL and here.readable
        case "add":
            return sources and here.readable
        case "remove":
            return sources and here.readable and here.source is not None
        case "update":
            current = up is not None and up.state == "current" and not here.fetching
            return sources and here.readable and here.source == "git" and not current
        case "pager":
            return sources and up is not None and bool(up.diff)
        case "fix":
            return here.place == PROJECTS and here.readable and here.fixes > 0
        case "fix_one":
            return here.place == PROJECTS and here.readable and here.fixes > 1
        case "folders":
            return here.place == PROJECTS and here.readable and not here.roots
        case "sort_next" | "sort_reverse" | "group":
            return here.place == "skills" and here.items
        case "settings":
            return here.readable
    return True
