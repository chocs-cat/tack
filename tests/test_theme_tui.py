"""The TUI's theme, remembered in the manifest (design.md *The TUI*, *The theme*, DEC-46)."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from textual.pilot import Pilot
from textual.widgets import TextArea

from tack import autopath, config, edit, outdated, sync
from tack.tui.app import TackApp
from tack.tui.dialogs import ActionScreen, FoldersScreen
from tests.helpers import write
from tests.test_tui import body, detail, drive, settle

pytestmark = pytest.mark.usefixtures("no_offer")

LIGHT = '[tui]\ntheme = "light"\n'
SAVES = 'after_save = "echo saved >> {path}.log"  # my dotfiles\n'
GROUP = ("tui", "group_by_source")


@pytest.fixture
def file(home: Path) -> Path:
    return home / ".config" / "tack" / "tack.toml"


def saves(file: Path) -> int:
    """How often `after_save` ran."""
    log = file.with_name("tack.toml.log")
    return len(log.read_text().splitlines()) if log.exists() else 0


async def pick(app: TackApp, pilot: Pilot[None], theme: str) -> None:
    """Pick a theme in the palette's list of them, which `test_tui` opens by its keys."""
    app.search_themes()
    await pilot.pause()
    await pilot.press(theme[0], "enter")  # enough to find it
    await pilot.pause()
    assert app.theme == f"tack-{theme}"


async def until(pilot: Pilot[None], so: Callable[[], bool]) -> None:
    async with asyncio.timeout(30):
        while not so():
            await pilot.pause(0.02)


def notified(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """The notifications made from now on, as (severity, message)."""
    said: list[tuple[str, str]] = []

    def notify(app: TackApp, message: str, **kwargs: Any) -> None:
        said.append((kwargs.get("severity", "information"), message))

    monkeypatch.setattr(TackApp, "notify", notify)
    return said


@pytest.mark.parametrize(
    ("text", "theme"),
    [(LIGHT, "tack-light"), (LIGHT + "nope = 1\n", "tack-dark")],  # the second is reported, as ever
)
def test_starts_in_the_manifests_theme(file: Path, text: str, theme: str) -> None:
    write(file, text)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        assert app.theme == theme
        assert ("unknown key 'nope'" in detail(app, "skills")) == ("nope" in text)

    drive(scenario)


def test_a_pick_is_saved_and_changes_nothing_else(file: Path) -> None:
    before = SAVES + "\n# Mine.\n[tui]\ngroup_by_source = false  # flat\n# the end\n"
    write(file, before)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await pick(app, pilot, "dark")  # as it is: nothing to write
        await settle(pilot)
        assert (file.read_text(), saves(file)) == (before, 0)
        await pick(app, pilot, "light")
        await settle(pilot)
        flat = "group_by_source = false  # flat\n"
        assert file.read_text() == before.replace(flat, flat + 'theme = "light"\n')
        await pick(app, pilot, "dark")
        await settle(pilot)
        assert (file.read_text(), saves(file)) == (before, 2)
        assert app.screen is app.default_screen  # nothing asked

    drive(scenario)


def test_quick_picks_save_the_last(file: Path) -> None:
    write(file, SAVES)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        with app.manifest:
            for theme in ("light", "dark", "light"):
                await pick(app, pilot, theme)
            assert app._others_at_work(app.screen)  # an upgrade's restart would wait
        await settle(pilot)
        assert config.load().tui.theme == "light"
        assert saves(file) == 1  # whichever thread came first had the last pick
        assert not app._others_at_work(app.screen)

    drive(scenario)


def test_a_pick_waits_for_an_action_that_is_writing(
    file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(file, SAVES)
    writing, go, real = threading.Event(), threading.Event(), config.write_file

    def held(to: Path, text: str) -> None:
        if not writing.is_set():  # the action's: it has read the file, and not written it
            writing.set()
            assert go.wait(30)
        real(to, text)

    monkeypatch.setattr(config, "write_file", held)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        cfg = config.load()
        app._act("Group", lambda dry: edit.settings(cfg, {GROUP: False}, dry_run=dry))
        await settle(pilot)
        await pilot.press("y")
        assert await asyncio.to_thread(writing.wait, 30)
        await pick(app, pilot, "light")
        await until(pilot, lambda: app._working == 2)  # both threads are there
        assert file.read_text() == SAVES
        go.set()
        await settle(pilot)
        tui = config.load().tui
        assert (tui.group_by_source, tui.theme, saves(file)) == (False, "light", 2)

    drive(scenario)


def test_a_pick_does_not_wait_for_a_preview_or_a_fetch(
    file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(file, SAVES)
    go, real = threading.Event(), outdated.outdated

    def held(*args: Any, **kwargs: Any) -> outdated.Report:
        assert go.wait(30)
        return real(*args, **kwargs)

    def preview(dry_run: bool) -> sync.Result:
        assert go.wait(30)
        return sync.Result(dry_run)

    def saved(theme: str) -> bool:
        return config.load().tui.theme == theme

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        app._act("Previewed", preview)
        await until(pilot, app.checkouts.locked)
        await pick(app, pilot, "light")
        await until(pilot, lambda: saved("light"))
        assert app.checkouts.locked()
        go.set()
        await settle(pilot)
        await pilot.press("n")

        go.clear()
        monkeypatch.setattr(outdated, "outdated", held)
        await pilot.press("r")
        await until(pilot, app.checkouts.locked)
        await pilot.press("s")  # it waits for the fetch, and the pick not for it
        await until(pilot, lambda: isinstance(app.screen, ActionScreen) and "waiting" in body(app))
        await pick(app, pilot, "dark")
        await until(pilot, lambda: saved("dark"))
        assert app.fetching
        go.set()
        await settle(pilot)  # closing under the sync's result fails the app

    drive(scenario)


def test_a_first_manifest_and_an_action_begun_before_it(file: Path) -> None:
    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        assert app.theme == "tack-dark"
        assert "(no file yet)" in app.sub_title
        app.action_folders()
        await pilot.pause()
        assert isinstance(app.screen, FoldersScreen)
        app.screen.query_one("#folders", TextArea).load_text("~/Code")
        await pilot.press("ctrl+s")
        await settle(pilot)
        await pick(app, pilot, "light")
        await settle(pilot)
        assert file.read_text() == LIGHT
        assert "(no file yet)" not in app.sub_title
        assert app.cfg is not None
        assert app.cfg.manifest == file
        await pilot.press("y")
        await settle(pilot)
        assert file.read_text() == LIGHT + '\n[projects]\nroots = ["~/Code"]\n'

    drive(scenario)


def test_a_pick_waits_for_the_install_of_tacks_plugin(
    file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Saved in the middle, it would have the install refuse a manifest that changed."""
    installing, go, real = threading.Event(), threading.Event(), sync.own_plugin
    said = notified(monkeypatch)

    def held(*args: Any) -> sync.Result:
        installing.set()
        assert go.wait(30)
        return real(*args)

    monkeypatch.setattr(sync, "own_plugin", held)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        app._start_automatic(autopath.install, config.load())
        assert await asyncio.to_thread(installing.wait, 30)
        await pick(app, pilot, "light")
        await until(pilot, lambda: app._working == 2)
        assert not file.exists()
        go.set()
        await settle(pilot)
        cfg = config.load()
        assert (cfg.tui.theme, [s.name for s in cfg.sources]) == ("light", ["tack"])
        assert [m for severity, m in said if severity == "error"] == []

    drive(scenario)


def test_a_failed_save_is_a_notification(file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(file, "")
    said = notified(monkeypatch)

    def fails(*args: Any, **kwargs: Any) -> sync.Result:
        raise OSError("no room")

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        write(file, 'after_save = "echo not today >&2; exit 3"\n')
        await pick(app, pilot, "light")
        await settle(pilot)
        ((severity, why),) = said
        assert (severity, config.load().tui.theme) == ("error", "light")
        assert "after_save" in why
        assert "not today" in why

        for broken in (
            lambda: write(file, "[tui\n"),
            lambda: monkeypatch.setattr(edit, "settings", fails),
        ):
            said.clear()
            write(file, LIGHT)
            broken()
            text = file.read_text()
            await pick(app, pilot, "dark")
            await settle(pilot)
            ((severity, why),) = said
            assert (severity, file.read_text()) == ("error", text)
            assert why.startswith("couldn't save the theme: ")
            assert app.theme == "tack-dark"

    drive(scenario)


def test_quitting_right_after_a_pick_saves_it(file: Path) -> None:
    """Even one no thread has begun to save."""
    go = threading.Event()

    async def main() -> None:
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(1))
        app = TackApp()
        async with app.run_test() as pilot:
            await settle(pilot)
            loop.run_in_executor(None, go.wait, 30)  # the only thread
            app.action_toggle_dark()  # a pick
            await pilot.pause()
            app.exit()
        assert not file.exists()
        go.set()

    asyncio.run(main())
    assert config.load().tui.theme == "light"
