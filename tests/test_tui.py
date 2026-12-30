from __future__ import annotations

import asyncio
import json
import re
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from catkit_py.tui import GLYPHS, STYLES, FixedHeader, KeysPanel
from rich.console import Console
from rich.text import Text
from textual.binding import Binding
from textual.coordinate import Coordinate
from textual.message import Message
from textual.pilot import Pilot
from textual.widgets import DataTable, Input, Static, TabbedContent
from textual.widgets._footer import FooterKey
from textual.widgets._header import HeaderTitle
from textual.widgets._tabbed_content import ContentTab, ContentTabs

from tack import __version__, cli, config, doctor, edit, outdated, status, sync
from tack.doctor.findings import Finding
from tack.status import SourceStatus
from tack.text import tilde
from tack.tui import render
from tack.tui.app import GroupedTable, TackApp
from tack.tui.dialogs import ActionScreen, AddScreen
from tests import standin
from tests.helpers import (
    SlowGit,
    alive,
    commit,
    configure,
    elsewhere,
    load,
    market,
    repo,
    skill,
    skill_md,
    slow_git,
    upstream,
    write,
)
from tests.standin import Standins
from tests.test_plugin_plan import PI
from tests.test_status import BOTH, FIXTURES, plugin_source, run_sync

pytestmark = pytest.mark.usefixtures("no_offer")

Scenario = Callable[[TackApp, Pilot[None]], Awaitable[None]]


class Arrived(Message):
    """Sent up from a table, it reaches the app after all the table sent before."""

    def __init__(self, event: asyncio.Event) -> None:
        super().__init__()
        self.event = event


class DrivenApp(TackApp):
    def on_arrived(self, message: Arrived) -> None:
        message.event.set()


def drive(scenario: Scenario) -> None:
    """Run the app headless and hand it to `scenario`. A key press returns once
    the app has seen what it did to a table: the table's events climb through
    every widget above it, and Textual's pilot waits for one step of that."""

    async def main() -> None:
        app = DrivenApp()
        async with app.run_test(size=(160, 34)) as pilot:
            press = pilot.press

            async def pressed(*keys: str) -> None:
                await press(*keys)
                if isinstance(app.focused, DataTable):
                    arrived = asyncio.Event()
                    app.focused.post_message(Arrived(arrived))
                    await asyncio.wait_for(arrived.wait(), 30)

            pilot.press = pressed  # type: ignore[method-assign]
            await settle(pilot)
            await scenario(app, pilot)

    asyncio.run(main())


async def settle(pilot: Pilot[None]) -> None:
    """Wait for the background work, and what it hands back to the app."""
    for _ in range(3):
        await pilot.app.workers.wait_for_complete()
        await pilot.pause()


def tab(app: TackApp) -> str:
    return app.place


def said(shown: object) -> str:
    """What a text says, without its states' glyphs."""
    return re.sub(rf"(?<!\S)[{''.join(GLYPHS.values())}] ", "", str(shown))


def rows(app: TackApp, name: str) -> list[list[str]]:
    table = app.query_one(f"#{name}-table", DataTable)
    return [[said(c) for c in table.get_row_at(i)] for i in range(table.row_count)]


def labels(app: TackApp, name: str) -> list[str]:
    table = app.query_one(f"#{name}-table", DataTable)
    return [str(c.label) for c in table.columns.values()]


def detail(app: TackApp, name: str) -> str:
    return said(app.query_one(f"#{name}-detail", Static).render())


def summary(app: TackApp) -> str:
    return said(app.query_one("#projects-summary", Static).render())


def footer(app: TackApp) -> set[str]:
    return {key.description for key in app.query(FooterKey)}


def attention(app: TackApp, view: str) -> str:
    """What the other view says of this one."""
    return said(app.query_one(f"#{view}-attention", Static).render())


def heading(app: TackApp) -> str:
    """A preview's or a result's title, once it says which."""
    assert isinstance(app.screen, ActionScreen)
    return app.screen.heading


def body(app: TackApp) -> str:
    return said(app.screen.query_one(".body Static", Static).render())


def machine(home: Path, tmp_path: Path, *, project: dict[str, str] | None = None) -> Path:
    """A path source and a git source, synced; a project root if `project`."""
    up = upstream(tmp_path / "up", "x")
    skill(home / "mine" / "skills", "a")
    text = (
        '[[source]]\nname = "mine"\npath = "~/mine"\n'
        f'[[source]]\nname = "up"\ngit = "{up}"\nref = "master"\n'
    )
    if project is not None:
        repo(home / "Code" / "p", project)
        text = '[projects]\nroots = ["~/Code"]\n' + text
    sync.sync(load(home, text))
    return up


def test_opens_on_skills_when_all_is_well(home: Path, tmp_path: Path) -> None:
    machine(home, tmp_path)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        assert tab(app) == "skills"
        assert rows(app, "skills") == [
            ["▾ mine (1 skill)", "", ""],
            ["  a", "linked", "linked"],
            ["▾ up (1 skill)", "", ""],
            ["  x", "linked", "linked"],
        ]
        assert rows(app, "sources") == [["mine", "path", "clean"], ["up", "git", "current"]]
        assert "mine  ~/mine" in str(app.query_one("#skills-detail", Static).render())
        await pilot.press("down")
        assert "from mine" in str(app.query_one("#skills-detail", Static).render())
        assert detail(app, "checks") == "no problems found"
        assert attention(app, "global") == "Global: nothing needs attention"

        app.action_refresh()  # the last answer isn't this one's
        assert attention(app, "global") == "Global: checking..."
        assert attention(app, "projects") == "Projects: checking..."
        assert detail(app, "checks") == "checking what your agents have..."
        assert rows(app, "sources")[1] == ["up", "git", "fetching..."]
        await settle(pilot)

        lock = config.load().paths.lockfile  # what can't be read isn't "all well"
        lock.write_text("{")
        await pilot.press("r")
        await settle(pilot)
        assert attention(app, "global") == "Global: tack can't check this now; press 1 to see why"
        for name in ("skills", "sources", "checks"):
            assert rows(app, name) == []
            assert "tack.lock" in detail(app, name)

    drive(scenario)


def test_sorts_skills_by_any_column(home: Path, tmp_path: Path) -> None:
    machine(home, tmp_path)
    skill(home / "mine" / "skills", "B")
    sync.sync(config.load())
    (home / ".claude" / "skills" / "a").unlink()  # a: missing in claude-code

    def names(app: TackApp) -> list[str]:
        return [r[0] for r in rows(app, "skills")]

    def labels(app: TackApp) -> list[str]:
        return [str(c.label) for c in app.query_one("#skills-table", DataTable).columns.values()]

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await pilot.press("1", "g")  # it opens on Doctor, for the missing link; ungroup
        assert names(app) == ["B", "a", "x"]  # by name, as status orders them
        await pilot.press("o")
        assert names(app) == ["a", "B", "x"]  # ignoring case
        assert labels(app) == ["name ▲", "kind", "source", "claude-code", "codex"]
        await pilot.press("o", "o")
        assert names(app) == ["B", "a", "x"]  # past kind, by source; ties in the default order
        await pilot.press("o")
        assert names(app) == ["a", "B", "x"]  # problems first
        await pilot.press("O")
        assert names(app) == ["B", "x", "a"]
        assert labels(app)[3] == "claude-code ▼"
        await pilot.click("#skills-table", offset=(2, 0))  # the name column's header
        assert names(app) == ["a", "B", "x"]
        await pilot.click("#skills-table", offset=(2, 0))
        assert names(app) == ["x", "B", "a"]
        assert app._selected("skills") == "mine/skill/B"  # the cursor stays on its skill
        await pilot.press("r")
        await settle(pilot)
        assert names(app) == ["x", "B", "a"]
        assert labels(app)[0] == "name ▼"
        await pilot.press("g")  # grouped: sorted within each source
        assert names(app) == ["▾ mine (2 skills)", "  B", "  a", "▾ up (1 skill)", "  x"]
        assert labels(app) == ["name ▼", "claude-code", "codex"]
        await pilot.press("o")  # no kind or source column: on to the first harness
        assert labels(app) == ["name", "claude-code ▲", "codex"]
        await pilot.press("2")
        assert app.check_action("sort_next", ()) is False

    drive(scenario)


def test_groups_skills_by_source(home: Path, tmp_path: Path) -> None:
    machine(home, tmp_path)
    skill(home / "mine" / "skills", "b")
    sync.sync(config.load())
    (home / ".claude" / "skills" / "a").unlink()  # a: missing in claude-code

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await pilot.press("1")
        assert rows(app, "skills") == [
            ["▾ mine (2 skills)", "1 missing", ""],
            ["  a", "missing", "linked"],
            ["  b", "linked", "linked"],
            ["▾ up (1 skill)", "", ""],
            ["  x", "linked", "linked"],
        ]
        await pilot.press("down", "down", "left")  # from b: folds mine, onto its row
        assert rows(app, "skills")[:2] == [
            ["▸ mine (2 skills)", "1 missing", ""],
            ["▾ up (1 skill)", "", ""],
        ]
        assert app._selected("skills") == "mine"
        await pilot.press("right")
        assert len(rows(app, "skills")) == 5
        await pilot.press("space")
        assert len(rows(app, "skills")) == 3
        await pilot.press("enter")
        assert len(rows(app, "skills")) == 5
        await pilot.press("space", "r")
        await settle(pilot)
        assert len(rows(app, "skills")) == 3  # folds hold through a refresh
        await pilot.press("g")  # ungrouped: the cursor goes to mine's first skill
        assert rows(app, "skills")[0] == ["a", "skill", "mine", "missing", "linked"]
        assert app._selected("skills") == "mine/skill/a"
        table = app.query_one("#skills-table", DataTable)
        assert table.check_action("toggle_fold", ()) is False
        await pilot.press("g")  # grouped again, still folded: onto mine's row
        assert len(rows(app, "skills")) == 3
        assert app._selected("skills") == "mine"
        assert "Fold" in footer(app)
        app.query_one("#tabs ContentTabs").focus()  # where space does nothing
        await pilot.pause()
        assert "Fold" not in footer(app)

    drive(scenario)


def test_tui_group_by_source_false_opens_ungrouped(home: Path, tmp_path: Path) -> None:
    machine(home, tmp_path)
    manifest = home / ".config" / "tack" / "tack.toml"
    manifest.write_text("[tui]\ngroup_by_source = false\n" + manifest.read_text())

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        assert rows(app, "skills")[0] == ["a", "skill", "mine", "linked", "linked"]
        assert app.check_action("group", ()) is True

    drive(scenario)


def test_stays_on_skills_and_applies_a_fix(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    machine(home, tmp_path, project={"CLAUDE.md": "Rules.\n"})
    project = home / "Code" / "p"
    monkeypatch.chdir(project)  # under a root too
    checked: list[Path] = []
    check = doctor.check_project

    def counted(cfg: config.Config, p: Path) -> list[Finding]:
        checked.append(p)
        return check(cfg, p)

    monkeypatch.setattr(doctor, "check_project", counted)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        assert checked == [project]
        assert tab(app) == "skills"  # though a project has an error
        assert rows(app, "checks") == []
        assert attention(app, "projects") == ("Projects: 1 needs attention; press 4 to see it")
        await pilot.press("4")
        assert tab(app) == "projects"
        assert rows(app, "projects") == [["~/Code/p", "1 error", "in step", "in step", "in step"]]
        assert "Codex and Antigravity get no instructions" in detail(app, "projects")
        assert "agents-md" not in detail(app, "projects")  # an id is for scripts
        assert summary(app) == "1 project, 1 needs attention"
        await pilot.press("f")
        await settle(pilot)
        assert isinstance(app.screen, ActionScreen)
        assert app.screen.heading == "Fix ~/Code/p"
        assert "would move CLAUDE.md -> AGENTS.md" in body(app)
        assert not (project / "AGENTS.md").exists()
        await pilot.press("y")
        await settle(pilot)
        assert "moved CLAUDE.md -> AGENTS.md" in body(app)
        assert (project / "AGENTS.md").read_text() == "Rules.\n"
        await pilot.press("n")
        await settle(pilot)
        assert not isinstance(app.screen, ActionScreen)
        assert rows(app, "projects") == [["~/Code/p", *["in step"] * 4]]
        assert attention(app, "projects") == "Projects: nothing needs attention"
        assert app.check_action("fix", ()) is False
        assert checked == [project] * 4  # the audits, the preview and the fix

    drive(scenario)


def test_late_tab_events_do_not_swap_the_tabs(home: Path, tmp_path: Path) -> None:
    """On a slow machine the first tab's activation can arrive after you
    have moved to another tab. Acting on it would focus its table, which
    activates that tab again; with two such events in flight the tabs used
    to swap back and forth for good."""
    machine(home, tmp_path)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        views, tabs = app.query_one("#views", TabbedContent), app.query_one("#tabs", TabbedContent)

        def late(tabbed: TabbedContent, *names: str) -> None:
            bar = tabbed.get_child_by_type(ContentTabs)
            for name in names:
                tabbed.post_message(TabbedContent.TabActivated(tabbed, bar.get_content_tab(name)))

        for key, name in (("3", "checks"), ("4", "projects"), ("3", "checks")):
            await pilot.press(key)
            late(tabs, "skills", "checks")
            late(views, "projects", "global")
            late(tabs, "skills")
            await asyncio.wait_for(pilot.pause(), timeout=5)
            await settle(pilot)
            assert tab(app) == name
            assert app.focused is app.query_one(f"#{name}-table")

    drive(scenario)


def test_stays_on_skills_and_updates_a_source(home: Path, tmp_path: Path) -> None:
    up = machine(home, tmp_path)
    tip = commit(up, {"skills/x/SKILL.md": skill_md("x") + "more\n"}, "improve x")

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        assert tab(app) == "skills"  # though a source is behind
        await pilot.press("2")
        assert tab(app) == "sources"
        assert rows(app, "sources")[1] == ["up", "git", "1 behind"]
        for action in ("update", "pager"):  # on `mine`, a path source
            assert app.check_action(action, ()) is False
        await pilot.press("down")
        assert {"Update", "Pager"} <= footer(app)
        detail = str(app.query_one("#sources-detail", Static).render())
        assert "1 commit behind" in detail
        assert "improve x" in detail
        assert "+more" in detail
        await pilot.press("u")
        await settle(pilot)
        assert "would update" in body(app)
        assert heading(app) == "Update up in Global"
        await pilot.press("y")
        await settle(pilot)
        assert config.load_lock(config.load().paths)["up"].commit == tip
        await pilot.press("n")
        await settle(pilot)
        assert rows(app, "sources")[1] == ["up", "git", "current"]
        for action in ("update", "pager"):  # the fetch found nothing more
            assert app.check_action(action, ()) is False
        app.action_refresh()  # until it ends, nobody knows
        assert app.check_action("update", ()) is True
        await settle(pilot)
        assert app.check_action("update", ()) is False
        await pilot.press("x")
        await settle(pilot)
        assert heading(app) == "Remove up from Global"
        await pilot.press("n")

    drive(scenario)


def test_sync_shows_its_dry_run_first(home: Path, tmp_path: Path) -> None:
    machine(home, tmp_path)
    link = home / ".claude" / "skills" / "a"
    link.unlink()

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await pilot.press("s")
        await settle(pilot)
        assert "would link a" in body(app)
        assert heading(app) == "Sync Global"
        assert attention(app, "global") == "Global: 1 needs attention; press 3 to see it"
        await pilot.press("n")  # cancel: nothing happens
        await settle(pilot)
        assert not link.exists()
        await pilot.press("s")
        await settle(pilot)
        await pilot.press("y")
        await settle(pilot)
        assert link.is_symlink()
        await pilot.press("n")
        await settle(pilot)
        assert attention(app, "global") == "Global: nothing needs attention"

    drive(scenario)


def test_nothing_to_do_cannot_be_confirmed(home: Path, tmp_path: Path) -> None:
    machine(home, tmp_path)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await pilot.press("s")
        await settle(pilot)
        assert "nothing to do" in body(app)
        screen = app.screen
        assert isinstance(screen, ActionScreen)
        await pilot.press("y")
        await settle(pilot)
        assert screen.state == "idle"

    drive(scenario)


def test_adds_a_source(home: Path, tmp_path: Path) -> None:
    machine(home, tmp_path)
    skill(home / "more" / "skills", "b")

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await pilot.press("2", "a")
        await settle(pilot)
        assert isinstance(app.screen, AddScreen)
        app.screen.query_one("#spec", Input).value = str(home / "more")
        await pilot.press("enter")
        await settle(pilot)
        assert "would write ~/.config/tack/tack.toml" in body(app)
        assert heading(app) == f"Add {home / 'more'} to Global"
        await pilot.press("y")
        await settle(pilot)
        await pilot.press("n")
        await settle(pilot)
        assert [s.name for s in config.load().sources] == ["mine", "up", "more"]
        assert rows(app, "skills")[-2:] == [
            ["▾ more (1 skill)", "", ""],
            ["  b", "linked", "linked"],
        ]

    drive(scenario)


def test_adds_a_source_of_plugins(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The form's plugins field, split as the skills field is, reaches the add."""
    machine(home, tmp_path)
    write(home / "plugged" / "plugins" / "p" / "README.md", "p\n")
    write(home / "plugged" / "plugins" / "q" / "README.md", "q\n")
    market(home / "plugged", "p", "q")
    adds: list[dict[str, Any]] = []
    real = edit.add

    def add(cfg: config.Config, spec: str, **fields: Any) -> sync.Result:
        adds.append(fields)
        return real(cfg, spec, **fields)

    monkeypatch.setattr(edit, "add", add)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await pilot.press("2", "a")
        await settle(pilot)
        assert isinstance(app.screen, AddScreen)
        app.screen.query_one("#spec", Input).value = str(home / "plugged")
        app.screen.query_one("#plugins", Input).value = "p, q"
        await pilot.press("enter")
        await settle(pilot)
        assert "would write ~/.config/tack/tack.toml" in body(app)
        await pilot.press("y")
        await settle(pilot)
        await pilot.press("n")
        await settle(pilot)
        assert [a["plugins"] for a in adds] == [["p", "q"], ["p", "q"]]  # the preview, the add
        source = config.load().sources[-1]
        assert (source.name, source.skills, [p.name for p in source.plugins or ()]) == (
            "plugged",
            (),
            ["p", "q"],
        )

    drive(scenario)


# --- quitting during the fetch (design.md *The TUI*, DEC-29) ------------------------

QUIT_BOUND = 5  # seconds; the stand-in git sleeps 30


def quit_during_fetch(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    before: Scenario | None = None,
    slow: SlowGit | None = None,
) -> tuple[float, int, list[str]]:
    """Open the app with its fetch held up by a slow `ls-remote`, run
    `before`, press `q`, and time from the key to the whole run ending (the
    app's threads joined). Returns that time, the last slow git's pid, and what
    the app notified or showed of the fetch."""
    slow = slow or slow_git(tmp_path, monkeypatch, "ls-remote")
    seen: list[str] = []
    monkeypatch.setattr(TackApp, "notify", lambda self, message, **kw: seen.append(message))
    monkeypatch.setattr(
        TackApp, "_show_upstream", lambda self, report, stop: seen.append("upstream")
    )
    pressed = 0.0

    async def main() -> None:
        nonlocal pressed
        app = TackApp()
        async with app.run_test(size=(160, 48)) as pilot:
            await asyncio.to_thread(slow.wait_for, 1)
            if before is not None:
                await before(app, pilot)
            pressed = time.monotonic()
            await pilot.press("q")

    asyncio.run(main())
    return time.monotonic() - pressed, slow.started()[-1], seen


def test_quitting_stops_the_fetch(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    machine(home, tmp_path)
    took, pid, seen = quit_during_fetch(monkeypatch, tmp_path)
    assert took < QUIT_BOUND
    assert not alive(pid)
    assert seen == []


def test_an_action_waiting_for_the_fetch_does_not_start_on_quitting(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    machine(home, tmp_path)
    ran: list[bool] = []

    def recording(cfg: config.Config, *, dry_run: bool = False) -> sync.Result:
        ran.append(dry_run)
        return sync.Result(dry_run=dry_run)

    monkeypatch.setattr(sync, "sync", recording)

    async def preview(app: TackApp, pilot: Pilot[None]) -> None:
        await pilot.press("s")
        for _ in range(100):
            await pilot.pause(0.02)
            if isinstance(app.screen, ActionScreen) and "waiting" in body(app):
                break
        assert body(app) == "waiting for the fetch to finish..."

    took, pid, _ = quit_during_fetch(monkeypatch, tmp_path, preview)
    assert took < QUIT_BOUND
    assert not alive(pid)
    assert ran == []


def test_refreshing_stops_the_running_fetch(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`r` during a fetch ends the old fetch's git, so the new fetch starts
    at once rather than wait for the old one to finish (#89)."""
    machine(home, tmp_path)
    took: list[float] = []

    async def refresh(app: TackApp, pilot: Pilot[None]) -> None:
        pressed = time.monotonic()
        await pilot.press("r")
        await asyncio.to_thread(slow.wait_for, 2)
        took.append(time.monotonic() - pressed)

    slow = slow_git(tmp_path, monkeypatch, "ls-remote")
    _, _, seen = quit_during_fetch(monkeypatch, tmp_path, refresh, slow)
    first, second = slow.started()
    assert took[0] < QUIT_BOUND
    assert not alive(first)
    assert not alive(second)
    assert seen == []  # neither the replaced fetch nor the quit one showed anything


# --- plugins, beside the skills (design.md *The TUI*) -----------------------------------------

# A harness column's order: conflict and collision, stale, disabled,
# unavailable, missing, installed; then plugins that don't go there.
RANK = {
    "conflict": 0, "collision": 0, "stale": 1, "disabled": 2, "unavailable": 3, "missing": 4,
    "installed": 5,
}  # fmt: skip
STATUS = {
    "installed": "ok",
    **dict.fromkeys(("stale", "disabled", "missing"), "warn"),
    **dict.fromkeys(("unavailable", "conflict", "collision"), "error"),
}


def told(state: str, text: str = "") -> tuple[str, str]:
    """A cell for a plugin's state: what it shows, and its style."""
    word = STATUS[state]
    return f"{GLYPHS[word]} {text or state}", str(STYLES[word])


def test_the_tabs_and_their_keys(home: Path, tmp_path: Path) -> None:
    machine(home, tmp_path)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        assert tab(app) == "skills"

        def bar(tabbed: str) -> dict[str, ContentTab]:
            tabs = app.query_one(tabbed, TabbedContent).get_child_by_type(ContentTabs)
            return {str(t.label_text): t for t in tabs.query(ContentTab)}

        views, tabs = bar("#views"), bar("#tabs")
        assert (list(views), list(tabs)) == (
            ["Global", "Projects"],
            ["Skills & Plugins", "Sources", "Checks"],
        )
        for step, name in (
            ("2", "sources"), ("4", "projects"), ("3", "checks"), ("4", "projects"),
            (views["Global"], "checks"),  # the tab it was left on
            (tabs["Sources"], "sources"), (views["Projects"], "projects"), ("1", "skills"),
        ):  # fmt: skip
            await (pilot.press(step) if isinstance(step, str) else pilot.click(step))
            await pilot.pause()
            assert tab(app) == name
            assert app.focused is app.query_one(f"#{name}-table")
            assert app.check_action("sync", ()) is (name != "projects")
            assert app.check_action("add", ()) is (name == "sources")
            assert app.check_action("fix", ()) is False  # there is nothing to fix
        await pilot.press("2", "u", "4", "s")  # `mine` is a path source; Projects has no sync
        await settle(pilot)
        assert not isinstance(app.screen, ActionScreen)

    drive(scenario)


def plugin_cells(app: TackApp) -> dict[tuple[str, str], dict[str, tuple[str, str]]]:
    """The ungrouped table's plugins: each plugin's state, as shown, and its style
    in each harness it goes to."""
    table = app.query_one("#skills-table", DataTable)
    out = {}
    for i in range(table.row_count):
        name, kind, source, *cells = table.get_row_at(i)
        if kind != "plugin":
            continue
        out[name, source] = {
            h: (str(c), str(c.style)) for h, c in zip(BOTH, cells, strict=True) if str(c) != "-"
        }
    return out


@pytest.mark.parametrize("fixture", FIXTURES)
def test_shows_every_plugin_state(home: Path, standins: Standins, fixture: str) -> None:
    """Each cell is the state `status` gives, in its color; each source's
    row counts what isn't `installed` by state, in the column's order,
    colored as the worst."""
    cfg = FIXTURES[fixture][0](home, standins)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        plugins = status.status(cfg).plugins
        await pilot.press("1")
        table = app.query_one("#skills-table", DataTable)
        groups = {}
        for i in range(table.row_count):
            key = table.coordinate_to_cell_key(Coordinate(i, 0)).row_key.value or ""
            if "/" not in key:
                groups[key] = [(str(c), str(c.style) if c else "") for c in table.get_row_at(i)[1:]]
        expected = {}
        for source in sorted({p.source for p in plugins}):
            cells = []
            for h in BOTH:
                states = Counter(
                    st
                    for p in plugins
                    if p.source == source and (st := p.harnesses.get(h)) not in (None, "installed")
                )
                order = sorted(states, key=lambda st: (RANK[st], st))
                summary = ", ".join(f"{states[st]} {st}" for st in order)
                cells.append(told(order[0], summary) if order else ("", ""))
            expected[source] = cells
        assert groups == expected
        await pilot.press("g")
        assert plugin_cells(app) == {
            (p.name, p.source): {h: told(st) for h, st in p.harnesses.items()} for p in plugins
        }

    drive(scenario)


def test_sorts_plugins_by_a_harness_column(home: Path, standins: Standins) -> None:
    """In claude-code: f a collision, d stale, b disabled, c missing, e
    installed, and a not there at all."""
    plugin_source(home, "one", "a", "b", "c", "d", "e", "f")
    plugin_source(home, "two", "f")
    only_codex = {"name": "a", "harnesses": ["codex"]}
    run_sync(configure(home, "one", one=[only_codex, "b", "d", "e"]))
    standins.plugin("claude", "b@tack", enabled=False)
    write(home / "one" / "plugins" / "d" / "skills" / "d" / "SKILL.md", "Edited.\n")
    configure(home, "one", "two", one=[only_codex, "b", "c", "d", "e", "f"], two=["f"])

    def order(app: TackApp) -> list[str]:
        return [f"{r[0]}/{r[2]}" for r in rows(app, "skills")]

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await pilot.press("1", "g")
        assert order(app) == ["a/one", "b/one", "c/one", "d/one", "e/one", "f/one", "f/two"]
        await pilot.press("o", "o", "o", "o")
        assert labels(app, "skills") == ["name", "kind", "source", "claude-code ▲", "codex"]
        assert order(app) == ["f/one", "f/two", "d/one", "b/one", "c/one", "e/one", "a/one"]
        await pilot.press("O")
        assert labels(app, "skills")[3] == "claude-code ▼"
        assert order(app) == ["a/one", "e/one", "c/one", "b/one", "d/one", "f/one", "f/two"]
        await pilot.click("#skills-table", offset=(2, 0))  # the name column's header
        assert labels(app, "skills")[0] == "name ▲"
        await pilot.click("#skills-table", offset=(2, 0))
        assert order(app) == ["f/one", "f/two", "e/one", "d/one", "c/one", "b/one", "a/one"]

    drive(scenario)


def test_groups_skills_and_plugins_by_source(home: Path, standins: Standins) -> None:
    """One row for each source, whichever kind it supplies, counting both;
    a skill and a plugin of one name are two rows (DEC-32)."""
    plugin_source(home, "one", "a", "b", "c")
    skill(home / "one" / "skills", "a")
    plugin_source(home, "two", "x")
    skill(home / "three" / "skills", "s")
    run_sync(configure(home, "one", "two", "three", one=["a", "b"]))
    standins.plugin("claude", "b@tack", enabled=False)
    (home / ".claude" / "skills" / "a").unlink()
    configure(home, "one", "two", "three", one=["a", "b", "c"], two=["x"])

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        assert rows(app, "skills") == [
            ["▾ one (1 skill, 3 plugins)", "1 disabled, 2 missing", "1 missing"],
            ["  a", "missing", "linked"],
            ["  a  plugin", "installed", "installed"],
            ["  b  plugin", "disabled", "installed"],
            ["  c  plugin", "missing", "missing"],
            ["▾ two (1 plugin)", "1 missing", "1 missing"],
            ["  x  plugin", "missing", "missing"],
            ["▾ three (1 skill)", "", ""],
            ["  s", "linked", "linked"],
        ]
        assert "one  ~/one" in detail(app, "skills")  # a source's row: its detail
        await pilot.press("down")
        assert "claude-code: missing" in detail(app, "skills")
        await pilot.press("down")
        assert "claude-code: installed" in detail(app, "skills")
        await pilot.press("g")
        assert app._selected("skills") == "one/plugin/a"
        await pilot.press("o", "o")
        assert labels(app, "skills")[1] == "kind ▲"
        assert [r[:2] for r in rows(app, "skills")] == [
            ["a", "plugin"], ["b", "plugin"], ["c", "plugin"], ["x", "plugin"],
            ["a", "skill"], ["s", "skill"],
        ]  # fmt: skip
        await pilot.press("o", "o")  # claude-code: problems first, of either kind
        assert [r[3] for r in rows(app, "skills")] == [
            "disabled", "missing", "missing", "missing", "linked", "installed",
        ]  # fmt: skip
        for key, shown in (("1", True), ("2", False), ("3", False)):
            await pilot.press(key)
            for action in ("sort_next", "sort_reverse", "group"):
                assert app.check_action(action, ()) is shown, (key, action)

    drive(scenario)


def test_a_plugin_only_source_detail_has_no_skills_line(home: Path, standins: Standins) -> None:
    """#52: a source whose `skills` is `[]` shows no skills line
    in its group row's detail; one whose `"*"` finds no skills keeps it."""
    plugin_source(home, "one", "a")
    plugin_source(home, "two", "x")
    cfg = load(
        home,
        '[[source]]\nname = "one"\npath = "~/one"\nskills = []\nplugins = "*"\n'
        '[[source]]\nname = "two"\npath = "~/two"\nplugins = "*"\n',
    )
    run_sync(cfg)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await pilot.press("1")
        assert [r[0] for r in rows(app, "skills")] == [
            "▾ one (1 plugin)", "  a  plugin", "▾ two (1 plugin)", "  x  plugin",
        ]  # fmt: skip
        assert app._selected("skills") == "one"
        lines = detail(app, "skills").splitlines()
        assert lines[1] == "1 plugin: a"
        assert not any("skill" in line for line in lines)
        await pilot.press("down", "down")
        assert app._selected("skills") == "two"
        assert detail(app, "skills").splitlines()[1:3] == ["0 skills: ", "1 plugin: x"]

    drive(scenario)


def test_each_refresh_lists_each_agents_plugins_once(home: Path, standins: Standins) -> None:
    """The plugins' rows and the audit share one reading of each agent: count
    the stand-ins' calls after a refresh, not after the app opens
    (review-checklist §1)."""
    FIXTURES["installed"][0](home, standins)  # `a`, for both agents

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        (standins.directory / standin.CALLS).unlink()
        await pilot.press("r")
        await settle(pilot)
        assert sorted(" ".join([c.cli, *c.args]) for c in standins.calls()) == [
            "claude plugin list --json",
            "claude plugin marketplace list --json",
            "codex plugin list --disable remote_plugin --json",
            "codex plugin marketplace list --json",
        ]
        assert rows(app, "skills")[1] == ["  a  plugin", "installed", "installed"]

    drive(scenario)


def test_a_plugins_detail(home: Path, tmp_path: Path, standins: Standins) -> None:
    """Where it comes from (the source, its pin or directory, tack's copy),
    its version and description, the skills it supplies, and its state in
    each harness, colored."""
    write(
        home / "one" / "plugins" / "a" / ".claude-plugin" / "plugin.json",
        json.dumps({"name": "a", "version": "3.1", "description": "A, from plugin.json."}),
    )
    skill(home / "one" / "plugins" / "a" / "skills", "s2")
    skill(home / "one" / "plugins" / "a" / "skills", "s1")
    write(home / "one" / "plugins" / "b" / "README.md", "b\n")
    market(
        home / "one",
        {"name": "a", "source": "./plugins/a", "version": "1.0", "description": "From the entry."},
        {"name": "b", "source": "./plugins/b", "description": "B, from the entry."},
    )
    up = repo(
        tmp_path / "up",
        {
            "plugins/g/README.md": "g\n",
            ".claude-plugin/marketplace.json": json.dumps(
                {"plugins": [{"name": "g", "source": "./plugins/g", "version": "2.0"}]}
            ),
        },
    )
    cfg = load(
        home,
        '[[source]]\nname = "one"\npath = "~/one"\nskills = []\nplugins = ["a", "b"]\n'
        f'[[source]]\nname = "up"\ngit = "{up}"\nref = "master"\nskills = []\nplugins = ["g"]\n',
    )
    run_sync(cfg)
    standins.plugin("claude", "b@tack", enabled=False)
    copies = tilde(cfg.paths.marketplace_dir / "plugins")
    pin = config.load_lock(cfg.paths)["up"]

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await pilot.press("1", "down")
        assert detail(app, "skills") == (
            "a  from one\n"
            "source: ~/one\n"
            f"copy: {copies}/a\n"
            "version: 3.1\n\n"
            "claude-code: installed\n"
            "codex: installed\n\n"
            "A, from plugin.json.\n\n"
            "2 skills: s1, s2\n"
        )
        await pilot.press("down")
        shown = app.query_one("#skills-detail", Static).content
        assert isinstance(shown, Text)
        assert shown.plain.splitlines()[3:] == [
            "version: none",
            "",
            "claude-code: ! disabled",
            "codex: ✓ installed",
            "",
            "! warning  plugin 'b' from 'one' is turned off in claude-code; turn it on there, or "
            "limit its `harnesses` in the manifest",
            "",
            "B, from the entry.",
        ]
        colors = {shown.plain[x.start : x.end].strip(): str(x.style) for x in shown.spans}
        assert (colors["! disabled"], colors["✓ installed"]) == ("yellow", "green")
        await pilot.press("down", "down")
        assert detail(app, "skills") == (
            "g  from up\n"
            f"source: {up} (master), pinned {pin.commit[:12]} on {pin.locked.date().isoformat()}\n"
            f"copy: {copies}/g\n"
            "version: 2.0\n\n"
            "claude-code: installed\n"
            "codex: installed\n"
        )

    drive(scenario)


def test_a_plugins_detail_names_its_repository(home: Path, standins: Standins) -> None:
    """A plugin from another repository gives, after its source, its
    repository at its commit (with a `git-subdir`'s path) and its clone with
    the clone's state (design.md *The TUI*)."""
    r = elsewhere(home.parent / "r", "r")
    s = elsewhere(home.parent / "s", "s", path="plugins/s")
    plugin_source(home, "one", entries=(r.entry(), s.entry()))
    cfg = configure(home, "one", one=["r", "s"])
    run_sync(cfg)
    write(cfg.paths.clones_dir / "one" / "s" / "OTHER.md", "edited\n")
    clones = tilde(cfg.paths.clones_dir / "one")

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await pilot.press("1", "down")
        assert detail(app, "skills").splitlines()[:4] == [
            "r  from one",
            "source: ~/one",
            f"repository: {r.repo.as_uri()} at {r.older[:12]}",
            f"clone: {clones}/r (ok)",
        ]
        await pilot.press("down")
        assert detail(app, "skills").splitlines()[:4] == [
            "s  from one",
            "source: ~/one",
            f"repository: {s.repo.as_uri()} (plugins/s) at {s.older[:12]}",
            f"clone: {clones}/s (local changes)",
        ]

    drive(scenario)


def test_a_harness_that_takes_no_plugins_shows_none(home: Path) -> None:
    """Every harness has a column; a plugin has no state in one the manifest
    defines (DEC-8)."""
    plugin_source(home, "one", "a")
    load(home, PI + '[[source]]\nname = "one"\npath = "~/one"\nplugins = ["a"]\n')

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        assert labels(app, "skills") == ["name", "claude-code", "codex", "pi"]
        assert rows(app, "skills")[1][3] == "-"

    drive(scenario)


@pytest.mark.parametrize("change", ["plugins", "a broken catalog"])
def test_the_sources_detail_gives_what_outdated_does(
    home: Path, tmp_path: Path, change: str
) -> None:
    """A git source behind upstream: its changed plugins, or its
    `plugins_error`, line for line as `outdated`'s text; and the plugins it
    selects, after its skills."""

    def catalog(*names: str) -> str:
        return json.dumps({"plugins": [{"name": n, "source": f"./plugins/{n}"} for n in names]})

    up = repo(
        tmp_path / "up",
        {
            "plugins/m/plugin.json": json.dumps({"version": "1.0"}),
            "plugins/r/README.md": "r\n",
            ".claude-plugin/marketplace.json": catalog("m", "r"),
        },
    )
    cfg = load(
        home,
        f'[[source]]\nname = "up"\ngit = "{up}"\nref = "master"\nskills = []\nplugins = "*"\n',
    )
    run_sync(cfg)
    if change == "plugins":
        files = {
            "plugins/m/plugin.json": json.dumps({"version": "1.1"}),
            "plugins/n/README.md": "n\n",
            ".claude-plugin/marketplace.json": catalog("m", "n"),
        }
    else:
        files = {".claude-plugin/marketplace.json": "{"}
    commit(up, files, "change the plugins")
    report = outdated.outdated(cfg, diff=True)
    (source,) = report.sources
    printed = cli._outdated_text(report, {"up"}).splitlines()
    shas = tuple(c.commit[:12] for c in source.commits)
    changes = [line.strip() for line in printed[1:]]
    # The source's lines up to its commits (none touch a plugin of a broken
    # catalog's), then a blank line and the summary.
    changes = changes[
        : next(i for i, line in enumerate(changes) if not line or line.startswith(shas))
    ]
    expected = {
        "plugins": ["plugins modified: m (1.0 -> 1.1)", "plugins added: n", "plugins removed: r"],
        "a broken catalog": [source.plugins_error, "no selected skill changed"],
    }
    assert changes == expected[change]

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await pilot.press("2")
        lines = detail(app, "sources").splitlines()
        assert lines[2] == "2 plugins: m, r"  # `skills = []`: no skills line
        assert not any(line.startswith("0 skills") for line in lines)
        at = next(i for i, line in enumerate(lines) if "1 commit behind" in line) + 1
        assert lines[at : at + len(changes)] == changes
        commits = [f"{c.commit[:12]} {c.subject}" for c in source.commits]
        assert lines[at + len(changes) :][: len(commits)] == commits

    drive(scenario)


def test_sync_previews_plugin_commands(home: Path, standins: Standins) -> None:
    FIXTURES["missing"][0](home, standins)  # `a`, for both agents

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await pilot.press("s")
        await settle(pilot)
        assert "would run claude plugin install a@tack --scope user --json" in body(app)
        assert "would run codex plugin add a@tack --json" in body(app)

    drive(scenario)


def test_header_shows_the_version_and_manifest_and_stays_one_line(
    home: Path, tmp_path: Path
) -> None:
    machine(home, tmp_path)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        title = app.format_title(app.title, app.sub_title).plain
        assert title == f"tack {__version__} • ~/.config/tack/tack.toml"
        await pilot.click(HeaderTitle)
        await pilot.pause()
        assert app.query_one(FixedHeader).size.height == 1

        # The palette offers tack's two themes and no others, and switches between them.
        assert set(app.available_themes) == {"tack-dark", "tack-light"}
        for theme in ("tack-light", "tack-dark"):
            await pilot.press("ctrl+p", *"theme", "enter")
            await pilot.pause()
            await pilot.press(*theme.removeprefix("tack-"), "enter")
            await pilot.pause()
            assert app.theme == theme
            assert app.screen is app.default_screen

    drive(scenario)


def test_the_list_of_keys_has_every_binding(home: Path) -> None:
    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        for close in ("question_mark", "escape"):
            await pilot.press("question_mark")
            await pilot.pause()
            assert isinstance(app.screen, KeysPanel)
            console = Console(width=200, force_terminal=False, no_color=True)
            with console.capture() as listed:
                console.print(app.screen.query_one(".body Static", Static).content)
            rows = [re.split(r"\s{2,}", line.strip()) for line in listed.get().splitlines()]
            does = {key: row[-1] for row in rows for key in row[0].split(", ")}
            for binding in Binding.make_bindings([*TackApp.BINDINGS, *GroupedTable.BINDINGS]):
                assert binding.tooltip, binding
                assert does[app.get_key_display(binding)] == binding.tooltip
            assert "ctrl+p" in does or "^p" in does
            assert ["Mouse"] in rows
            assert ["Other"] not in rows  # each is in a group
            await pilot.press(close)
            await pilot.pause()
            assert app.screen is app.default_screen

    drive(scenario)


def test_a_bad_manifest_is_shown(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest = write(home / ".config" / "tack" / "tack.toml", "nonsense = 1\n")
    go, read = threading.Event(), status.status

    def held(*args: Any) -> status.Status:
        assert go.wait(30)
        return read(*args)

    monkeypatch.setattr(status, "status", held)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        assert "unknown key 'nonsense'" in str(app.query_one("#skills-detail", Static).render())
        assert app.sub_title == "~/.config/tack/tack.toml"
        for view in ("global", "projects"):
            assert "tack can't check this now" in attention(app, view)
        assert footer(app) == {"Refresh", "Keys", "Quit"}
        await pilot.press("s", "comma")  # nothing to act on
        await settle(pilot)
        assert app.screen is app.default_screen

        manifest.write_text("")
        try:
            await pilot.press("r")
            await pilot.pause()
            assert app.status is None  # Global isn't read yet
            assert footer(app) == {"Sync", "Refresh", "Keys", "Settings", "Quit"}
        finally:
            go.set()

    drive(scenario)


# --- rendering --------------------------------------------------------------------


PATH_SOURCE = SourceStatus("s", "path", "/x", None, Path("/x"), "ok")


def test_source_state() -> None:
    plain = said
    assert plain(render.source_state(PATH_SOURCE, None, fetching=False)) == "clean"
    edited = replace(PATH_SOURCE, uncommitted=["a", "b"], unpushed=["c"])
    assert plain(render.source_state(edited, None, fetching=False)) == "2 uncommitted, 1 unpushed"
    git_source = replace(
        PATH_SOURCE, kind="git", commit="0" * 40, locked=datetime(2026, 9, 27, tzinfo=UTC)
    )
    assert plain(render.source_state(git_source, None, fetching=True)) == "fetching..."
    behind = outdated.SourceReport("s", "u", None, "behind", behind=3)
    assert plain(render.source_state(git_source, behind, fetching=False)) == "3 behind"
    missing = replace(PATH_SOURCE, state="missing")
    assert plain(render.source_state(missing, None, fetching=False)) == "missing"


def test_source_detail_says_which_directory_a_missing_source_lacks(tmp_path: Path) -> None:
    """#40: a `path` source whose root is gone says its directory isn't there."""
    gone = replace(PATH_SOURCE, root=tmp_path / "gone", state="missing")
    assert "its directory isn't there\n" in render.source_detail(gone, None).plain
    (tmp_path / "gone").mkdir()
    assert "its skills directory isn't there\n" in render.source_detail(gone, None).plain


def test_source_detail_keeps_the_skills_line_of_a_source_that_finds_none() -> None:
    """A `"*"` source over an empty skills directory still says `0 skills`;
    only one whose `skills` is `[]` leaves the line out."""
    assert "\n0 skills: \n" in render.source_detail(PATH_SOURCE, None).plain
    plain = render.source_detail(PATH_SOURCE, None, selects_skills=False).plain
    assert "skills" not in plain


def test_diff_colors() -> None:
    t = render.diff("--- a/x\n+++ b/x\n@@ -1 +1 @@\n-old\n+new\n")
    assert t.plain == "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-old\n+new\n"
    styles = {t.plain[s.start : s.end].strip(): str(s.style) for s in t.spans}
    assert (styles["-old"], styles["+new"], styles["@@ -1 +1 @@"]) == (
        "red",
        "green",
        "bright_black",
    )


def test_bare_tack_outside_a_terminal_prints_usage(home: Path) -> None:
    r = subprocess.run([sys.executable, "-m", "tack"], capture_output=True, text=True)
    assert r.returncode == 2
    assert "usage: tack" in r.stderr


def test_the_sources_tab_shows_the_shipped_source(home: Path) -> None:
    sync.sync(load(home, '[[source]]\nname = "tack"\nshipped = true\n'))

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        assert rows(app, "sources") == [["tack", "shipped", f"version {__version__}"]]
        await pilot.press("2")
        await settle(pilot)
        lines = detail(app, "sources").splitlines()
        assert lines[0] == f"tack  tack's own plugin (version {__version__})"
        assert "1 plugin: tack" in lines
        await pilot.press("u")  # nothing to update
        await settle(pilot)
        assert not isinstance(app.screen, ActionScreen)

    drive(scenario)


def test_no_column_for_an_agent_this_machine_lacks(home: Path, standins: Standins) -> None:
    """Nor a problem; naming it for one skill brings its column."""
    for name in ("a", "b"):
        skill(home / "mine" / "skills", name)
    standins.remove("codex")
    source = '[[source]]\nname = "mine"\npath = "~/mine"\n'

    def columns(cfg: config.Config) -> list[str]:
        sync.sync(cfg)
        found: list[str] = []

        async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
            assert app.audit is not None
            assert app.audit.findings == []
            found.extend(str(c.value) for c in app.query_one("#skills-table", DataTable).columns)

        drive(scenario)
        return found

    assert columns(load(home, source)) == ["name", "claude-code"]
    named = 'skills = [{ name = "a", harnesses = ["codex"] }, "b"]\n'
    assert columns(load(home, source + named)) == ["name", "claude-code", "codex"]
