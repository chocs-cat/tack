"""Which of the main screen's keys its bar shows, and how `?` lists them all
(design.md *The TUI*, *The look*)."""

from __future__ import annotations

from catkit_py.tui import BarKeys

from tack.tui import offers
from tack.tui.offers import Here

# What the bar has room for on each tab, most useful first, while it applies.
USEFUL = {
    "skills": ("sync", "toggle_fold", "group", "sort_next", "upgrade", "refresh"),
    "sources": ("update", "sync", "add", "remove", "pager", "upgrade", "refresh"),
    "checks": ("sync", "upgrade", "refresh"),
    offers.PROJECTS: ("fix", "fix_one", "folders", "upgrade", "refresh"),
}
ALWAYS = ("keys", "settings", "quit")  # at the bar's right end

GROUPS = {
    "Global": ("sync", "update", "add", "remove", "pager"),
    "Projects": ("fix", "fix_one", "folders"),
    "Skills & Plugins": (
        "toggle_fold", "select_cursor", "fold", "unfold", "group", "sort_next", "sort_reverse",
    ),
    "Go to": ("tab('skills')", "tab('sources')", "tab('checks')", "tab('projects')"),
    "App": ("refresh", "settings", "upgrade", "keys", "command_palette", "quit"),
}  # fmt: skip
MOUSE = (
    ("click a row", "Select it; a source that is selected folds or unfolds"),
    ("click a heading", "In Skills & Plugins, sort by that column; again, reverse it"),
    ("click a key", "In the footer or a dialog, do what it does"),
)


def bar(here: Here, *, folds: bool, release: bool) -> BarKeys:
    """`folds`: whether `space` would fold a source. `release`: whether there is a
    newer tack; without one, `U` works all the same."""
    others = {"toggle_fold": folds, "upgrade": release}

    def applies(action: str) -> bool:
        return others.get(action, True) and offers.offered(action, here)

    return BarKeys(
        useful=tuple(filter(applies, USEFUL[here.place])), right=tuple(filter(applies, ALWAYS))
    )
