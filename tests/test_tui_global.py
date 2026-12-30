"""The TUI's Global view (design.md *The TUI*): what it shows and says, as
plain functions in tables. What needs the app is in test_tui.py (#146)."""

from __future__ import annotations

import shutil
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

import pytest
from catkit_py.tui import GLYPHS, STYLES
from rich.text import Text

from tack import doctor, outdated, plugins, sources, status, sync
from tack.catalog import InRepository
from tack.config import Config
from tack.doctor.findings import Command, Finding, Severity
from tack.sources import Clone
from tack.status import SourceStatus
from tack.tui import keys, offers, render
from tack.tui.offers import Here
from tests.helpers import configure, elsewhere, link, load, skill, write
from tests.test_status import NPM, WHEN, plugin_source, run_sync
from tests.test_tui import said

# A finding's severity and command, its row's status and word, and what its detail ends with.
REMEDIES: dict[str, tuple[Severity, Command | None, str, str]] = {
    "sync": ("error", ("tack", "sync"), "✗ error", "press s to fix it\n"),
    "update": (
        "warn", ("tack", "update", "up"), "! warning", "in Sources (2), press u on up to fix it\n",
    ),
    "by hand": ("info", None, "○ info", "do this\n"),
}  # fmt: skip


def test_a_finding_says_what_is_wrong_and_what_fixes_it() -> None:
    for case, (severity, command, word, ending) in REMEDIES.items():
        f = Finding("some-id", severity, "x is\nwrong; do this", area="skills", command=command)
        assert [str(c) for c in render.finding_row(f)] == [word, "x is wrong; do this"], case
        shown = render.finding_detail(f).plain
        assert shown.startswith(f"{word}  x is\nwrong; do this\n"), case
        assert shown.endswith(ending), case
        assert ("press" in shown) is (command is not None), case
        shown = render.finding_detail(replace(f, path=Path("/p/q"))).plain
        assert shown.endswith("\nin: /p/q\n"), case
        assert "some-id" not in shown, case


def details(cfg: Config) -> dict[tuple[str, str], str]:
    """Each selected skill's and plugin's detail, by source and name."""
    st, found = status.status(cfg), doctor.run(cfg, project_checks=False).findings
    abouts = render.plugin_abouts(plugins.plan(cfg))
    out = {(k.source, k.name): render.skill_detail(k, render.concerning(k, found)).plain
           for k in st.skills}  # fmt: skip
    for p in st.plugins:
        about = abouts[p.source, p.name]
        shown = render.plugin_detail(p, None, about, render.concerning(p, found))
        out[p.source, p.name] = shown.plain
    return out


def test_a_skills_detail_says_what_is_wrong_with_it(home: Path) -> None:
    mine, claude = home / "mine" / "skills", home / ".claude" / "skills"
    for name in ("fine", "missing", "stale", "conflict", "both", "bad"):
        skill(mine, name)
    skill(home / "other" / "skills", "both")
    cfg = load(home, '[[source]]\nname = "mine"\npath = "~/mine"\n')
    sync.sync(cfg)
    (claude / "missing").unlink()
    (claude / "stale").unlink()
    link(claude / "stale", mine / "fine")
    (claude / "conflict").unlink()
    skill(claude, "conflict")
    write(mine / "bad" / "SKILL.md", "no frontmatter\n")
    cfg = configure(home, "mine", "other")
    shown = details(cfg)
    press = "press s to fix it\n"
    # What each says, and whether `s` fixes it.
    for (source, name), (says, fixed) in {
        ("mine", "missing"): ("warning  claude-code can't see skill 'missing'", True),
        ("mine", "stale"): ("warning  claude-code has another skill 'stale'", True),
        ("mine", "conflict"): ("`tack sync --adopt` replaces it", False),
        ("mine", "both"): ("deselect all but one", False),
        ("other", "both"): ("deselect all but one", False),
        ("mine", "bad"): ("agents may not load skill 'bad': SKILL.md has no frontmatter", False),
    }.items():
        assert says in shown[source, name], name
        assert (press in shown[source, name]) is fixed, name
    assert not any(word in shown["mine", "fine"] for word in ("warning", "error", "press"))


def test_a_plugins_detail_gives_each_problem_sync_reports(home: Path) -> None:
    """One tack can't deploy, one whose directory is gone, a name two sources
    select, and one from another repository whose clone has local changes."""
    r = elsewhere(home.parent / "r", "r")
    entries = ({"name": "u", "source": NPM}, "gone", r.entry())
    plugin_source(home, "one", "a", entries=entries)
    plugin_source(home, "two", "a")
    cfg = configure(home, "one", "two", one=["u", "gone", "a", "r"], two=["a"])
    clone = Clone.of(cfg.paths, "one", "r", InRepository(r.repo.as_uri(), None, r.older))
    sources.sync_clone(clone)
    write(clone.path / "README.md", "edited\n")
    assert len(sync.sync(cfg, dry_run=True, now=WHEN).problems) == 4
    shown = details(cfg)
    for name, says in {
        "a": "error  plugin 'a' is selected from sources one, two",
        "gone": "warning  plugin 'gone' from 'one' can't be copied",
        "r": "warning  plugin 'r' from 'one' can't be brought to its commit",
        "u": "take it out of the source's plugins in the manifest",
    }.items():
        assert says in shown["one", name], name
        assert "press" not in shown["one", name], name


def test_a_plugins_detail_gives_no_problem_for_a_name_sync_keeps(home: Path) -> None:
    """#51: `two`, whose catalog is now broken, installed `a`, which `one`
    selects from a directory that is gone. `sync` keeps `a` as it is
    (DEC-12), copying nothing, so it reports nothing about `a`, and neither
    does `a`'s detail."""
    plugin_source(home, "one", "a")
    plugin_source(home, "two", "a", "b")
    run_sync(configure(home, "two", two=["a", "b"]))
    write(home / "two" / ".claude-plugin" / "marketplace.json", "{")
    shutil.rmtree(home / "one" / "plugins" / "a")
    cfg = configure(home, "one", "two", one=["a"], two=["b"])
    problems = sync.sync(cfg, dry_run=True, now=WHEN).problems
    assert [p.source for p in problems] == ["two"]  # its broken catalog
    assert "plugin 'a'" not in details(cfg)["one", "a"]


def _found(*severities: Severity) -> list[Finding]:
    return [Finding("x", s, "x", area="skills") for s in severities]


def test_counts_what_needs_attention() -> None:
    assert render.needing(_found()) == render.needing(_found("info", "info")) == 0
    assert render.needing(_found("error", "warn", "info")) == 2

    def line(known: render.Known, needing: int, **kw: bool) -> str:
        return said(render.attention("Global", known, needing, "3", **kw))

    assert line("known", 0) == "Global: nothing needs attention"
    assert line("known", 1) == "Global: 1 needs attention; press 3 to see it"
    assert line("known", 2) == "Global: 2 need attention; press 3 to see them"
    assert line("known", 0, covered=False) == "Global: none to check; press 3 to see why"
    # An old answer isn't "all well", nor is it a count.
    for needing in (0, 2):
        assert line("checking", needing) == "Global: checking..."
        assert line("failed", needing) == "Global: tack can't check this now; press 3 to see why"


def test_each_states_status() -> None:
    """Every state in a row or a line, and the status that gives its glyph and colour."""

    def shows(shown: Text, word: str, text: str) -> None:
        assert shown.plain == f"{GLYPHS[word]} {text}"
        assert shown.style == STYLES[word]

    # A skill's and a plugin's, in a harness.
    states = {*get_args(status.LinkStatus), *get_args(status.PluginState)}
    assert {s: render.STATE_STATUS[s] for s in states} == {
        **dict.fromkeys(("linked", "installed"), "ok"),
        **dict.fromkeys(("missing", "stale", "disabled"), "warn"),
        **dict.fromkeys(("conflict", "collision", "unavailable"), "error"),
        "shared": "muted",
    }

    # A source's, by its kind; with what the fetch found, and while it runs.
    path = SourceStatus("s", "path", "/x", None, Path("/x"), "ok")
    git, shipped = replace(path, kind="git"), replace(path, kind="shipped", version="1.0")
    found = outdated.SourceReport("s", "u", None, "current")
    for s, up, fetching, word, text in (
        (path, None, False, "ok", "clean"),
        (replace(path, uncommitted=["a"], unpushed=["b"]), None, False, "warn",
         "1 uncommitted, 1 unpushed"),
        (shipped, None, False, "ok", "version 1.0"),
        (git, None, True, "busy", "fetching..."),
        (git, None, False, "muted", "pinned"),
        (git, found, False, "ok", "current"),
        (git, replace(found, state="behind", behind=3), False, "warn", "3 behind"),
        (git, replace(found, state="error"), False, "error", "error"),
        *((replace(s, state="missing"), None, False, "error", "missing")
          for s in (path, git, shipped)),
    ):  # fmt: skip
        shows(render.source_state(s, up, fetching=fetching), word, text)

    # What needs attention in a view, after its name.
    for known, needing, covered, word in (
        ("checking", 1, True, "muted"), ("failed", 1, True, "error"), ("known", 0, False, "muted"),
        ("known", 1, True, "warn"), ("known", 0, True, "ok"),
    ):  # fmt: skip
        line = render.attention("Global", known, needing, "3", covered=covered)
        assert line.plain.startswith(f"Global: {GLYPHS[word]} ")
        assert line.spans[0].style == STYLES[word]

    # A result's notes and problems.
    result = sync.Result(dry_run=True)
    result.notes.append(sync.Note("told"))
    result.problems.append(sync.Problem("refused", "no"))
    lines = render.result(result, "nothing to do").plain.splitlines()
    assert lines[:2] == ["○ note: told", "✗ refused: no"]


def test_a_sources_state_names_the_key_that_fixes_it() -> None:
    s = SourceStatus("up", "git", "u", None, Path("/x"), "ok", "0" * 40, datetime.now(UTC))
    behind = outdated.SourceReport("up", "u", None, "behind", behind=3)
    for state, up, here, elsewhere_ in (
        ("not pinned", None, "; s pins it\n", "; s pins it\n"),
        ("manifest changed", None, "; u re-pins it\n", "; u in Sources (2) re-pins it\n"),
        ("ok", behind, "; u updates it\n", "; u in Sources (2) updates it\n"),
    ):
        for in_sources, says in ((True, here), (False, elsewhere_)):
            shown = render.source_detail(replace(s, state=state), up, here=in_sources).plain
            assert says in shown, state
            assert "`tack" not in shown, state


@pytest.mark.parametrize("state", ["not pinned", "manifest changed", "not checked out"])
def test_a_sources_state_is_said_once(state: outdated.State) -> None:
    s = SourceStatus("up", "git", "u", None, Path("/x"), "ok")
    up = outdated.SourceReport("up", "u", None, state, message="told")
    assert "told" in render.source_detail(s, up).plain
    assert "told" not in render.source_detail(replace(s, state=state), up).plain


UP = outdated.SourceReport("up", "u", None, "current")
BEHIND = replace(UP, state="behind", behind=1, diff="+x\n")
SKILLS, SOURCES, CHECKS, PROJECTS = (Here(p) for p in ("skills", "sources", "checks", "projects"))
GIT = replace(SOURCES, source="git")
ALWAYS = {"settings"}
IN_SOURCES = {"sync", "add", "remove", *ALWAYS}
ITEMS = {"sort_next", "sort_reverse", "group"}
# Where the app is and what it knows, and what it offers beside what it always does.
OFFERS = [
    (SKILLS, {"sync", *ALWAYS}),
    (replace(SKILLS, items=True), {"sync", *ITEMS, *ALWAYS}),
    (CHECKS, {"sync", *ALWAYS}),
    (SOURCES, {"sync", "add", *ALWAYS}),  # no source yet
    (replace(SOURCES, source="path"), IN_SOURCES),
    (replace(SOURCES, source="shipped"), IN_SOURCES),
    (GIT, {"update", *IN_SOURCES}),  # the fetch failed as a whole
    (replace(GIT, fetching=True), {"update", *IN_SOURCES}),
    (replace(GIT, upstream=UP), IN_SOURCES),
    (replace(GIT, upstream=UP, fetching=True), {"update", *IN_SOURCES}),
    (replace(GIT, upstream=BEHIND), {"update", "pager", *IN_SOURCES}),
    (replace(GIT, upstream=replace(BEHIND, diff=None)), {"update", *IN_SOURCES}),
    *(
        (replace(GIT, upstream=replace(UP, state=state)), {"update", *IN_SOURCES})
        for state in ("not pinned", "manifest changed", "not checked out", "error")
    ),
    (PROJECTS, {"folders", *ALWAYS}),
    (replace(PROJECTS, roots=True), ALWAYS),
    (replace(PROJECTS, roots=True, fixes=1), {"fix", *ALWAYS}),
    (replace(PROJECTS, roots=True, fixes=2), {"fix", "fix_one", *ALWAYS}),
    *((replace(here, readable=False), set()) for here in (SKILLS, SOURCES, CHECKS, PROJECTS)),
]


def test_only_actions_that_apply_are_offered() -> None:
    for here, expected in OFFERS:
        assert {a for a in offers.ACTIONS if offers.offered(a, here)} == expected, here
        for always in ("refresh", "upgrade", "quit", "tab"):
            assert offers.offered(always, here), here


LIST = ("toggle_fold", "group", "sort_next")
EVERYWHERE = ("keys", "settings", "quit")
# Where the app is, and what the bar shows there, first the most useful, without a release.
BARS = [
    (SKILLS, ("sync", "refresh"), EVERYWHERE),
    (replace(SKILLS, items=True), ("sync", *LIST, "refresh"), EVERYWHERE),
    (SOURCES, ("sync", "add", "refresh"), EVERYWHERE),
    (replace(GIT, upstream=BEHIND), ("update", "sync", "add", "remove", "pager", "refresh"),
     EVERYWHERE),
    (CHECKS, ("sync", "refresh"), EVERYWHERE),
    (PROJECTS, ("folders", "refresh"), EVERYWHERE),
    (replace(PROJECTS, roots=True, fixes=2), ("fix", "fix_one", "refresh"), EVERYWHERE),
    *((replace(here, readable=False), ("refresh",), ("keys", "quit"))
      for here in (SKILLS, SOURCES, CHECKS, PROJECTS)),
]  # fmt: skip


def test_what_the_keys_bar_shows() -> None:
    for here, useful, right in BARS:
        shown = keys.bar(here, folds=here.items, release=False)
        assert (shown.useful, shown.right) == (useful, right), here
        shown = keys.bar(here, folds=here.items, release=True)
        assert (shown.useful, shown.right) == ((*useful[:-1], "upgrade", "refresh"), right), here
