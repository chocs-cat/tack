from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import pytest
from textual.pilot import Pilot
from textual.widgets import Checkbox, Input, Switch, TextArea

from tack import config
from tack.tui.app import TackApp
from tack.tui.dialogs import ActionScreen, ChooseScreen
from tack.tui.settings import SettingsScreen
from tests.helpers import write
from tests.standin import Standins
from tests.test_tui import body, drive, machine, rows, settle

pytestmark = pytest.mark.usefixtures("no_offer")


def manifest(home: Path) -> dict[str, Any]:
    return tomllib.loads((home / ".config" / "tack" / "tack.toml").read_text())


async def open_settings(app: TackApp, pilot: Pilot[None]) -> SettingsScreen:
    await pilot.press("comma")
    await pilot.pause()
    assert isinstance(app.screen, SettingsScreen)
    return app.screen


def test_saves_through_a_preview(home: Path, tmp_path: Path) -> None:
    machine(home, tmp_path)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        screen = await open_settings(app, pilot)
        assert screen.query_one("#group", Switch).value
        screen.query_one("#after-save", Input).value = "true"
        screen.query_one("#group", Switch).value = False
        screen.query_one("#roots", TextArea).load_text("~/Code\n\n~/Work\n")
        screen.query_one("#installed-0", Switch).value = False
        screen.query_one("#harness-0-1", Checkbox).value = False  # mine: not to codex
        screen.query_one("#autocommit-0", Switch).value = True
        screen.query_one("#ref-1", Input).value = "main"
        await pilot.press("ctrl+s")
        await settle(pilot)
        assert isinstance(app.screen, ActionScreen)
        assert "would write ~/.config/tack/tack.toml" in body(app)
        assert app.screen.heading == "Save settings to tack.toml"
        assert manifest(home).get("after_save") is None  # nothing yet
        await pilot.press("y")
        await settle(pilot)
        await pilot.press("n")
        await settle(pilot)
        assert not isinstance(app.screen, SettingsScreen)
        saved = manifest(home)
        assert saved["after_save"] == "true"
        assert saved["tui"] == {"group_by_source": False}
        assert saved["projects"] == {"roots": ["~/Code", "~/Work"]}
        mine, up = saved["source"]
        assert mine == {
            "name": "mine",
            "path": "~/mine",
            "harnesses": ["claude-code"],
            "autocommit": True,
        }
        assert up["ref"] == "main"
        assert rows(app, "skills")[0][:3] == ["a", "skill", "mine"]  # applies at once

    drive(scenario)


def test_values_back_at_their_defaults_are_removed(home: Path, tmp_path: Path) -> None:
    machine(home, tmp_path)
    file = home / ".config" / "tack" / "tack.toml"
    text = file.read_text().replace(
        'path = "~/mine"\n', 'path = "~/mine"\nharnesses = ["claude-code"]\n'
    )
    file.write_text("[tui]\ngroup_by_source = false\n\n" + text)
    assert not config.load().tui.group_by_source

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        screen = await open_settings(app, pilot)
        screen.query_one("#group", Switch).value = True
        screen.query_one("#installed-0", Switch).value = True
        await pilot.press("ctrl+s")
        await settle(pilot)
        await pilot.press("y")
        await settle(pilot)
        await pilot.press("n")
        await settle(pilot)
        saved = manifest(home)
        assert saved["tui"] == {}
        assert "harnesses" not in saved["source"][0]

    drive(scenario)


def test_ignore_marketplaces_is_edited_by_hand_and_kept(home: Path, tmp_path: Path) -> None:
    """The Harnesses tab says `ignore_marketplaces` is edited in tack.toml, and
    saving an `ignore` list beside it leaves it alone (design.md *The TUI*)."""
    machine(home, tmp_path)
    file = home / ".config" / "tack" / "tack.toml"
    file.write_text('[harness.codex]\nignore_marketplaces = ["mine"]\n\n' + file.read_text())

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        screen = await open_settings(app, pilot)
        notes = [str(n.render()) for n in screen.query("#tab-harnesses .note")]
        assert any("ignore_marketplaces" in n and "by hand" in n for n in notes)
        screen.query_one("#ignore-1", TextArea).load_text("codebase-memory\n")
        await pilot.press("ctrl+s")
        await settle(pilot)
        await pilot.press("y")
        await settle(pilot)
        await pilot.press("n")
        await settle(pilot)
        assert manifest(home)["harness"]["codex"] == {
            "ignore_marketplaces": ["mine"],
            "ignore": ["codebase-memory"],
        }

    drive(scenario)


def test_cancelling_asks_before_discarding(home: Path, tmp_path: Path) -> None:
    machine(home, tmp_path)
    before = (home / ".config" / "tack" / "tack.toml").read_text()

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        screen = await open_settings(app, pilot)
        await pilot.press("escape")  # nothing changed: it just closes
        await pilot.pause()
        assert not isinstance(app.screen, SettingsScreen)
        screen = await open_settings(app, pilot)
        screen.query_one("#after-save", Input).value = "true"
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ChooseScreen)
        await pilot.press("escape")  # keep editing
        await pilot.pause()
        assert app.screen is screen
        await pilot.press("escape")
        await pilot.pause()
        await pilot.press("enter")  # discard
        await pilot.pause()
        assert not isinstance(app.screen, SettingsScreen)
        assert (home / ".config" / "tack" / "tack.toml").read_text() == before

    drive(scenario)


def test_refuses_a_source_without_harnesses(home: Path, tmp_path: Path) -> None:
    machine(home, tmp_path)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        screen = await open_settings(app, pilot)
        screen.query_one("#installed-0", Switch).value = False
        for j in range(2):
            screen.query_one(f"#harness-0-{j}", Checkbox).value = False
        await pilot.press("ctrl+s")
        await settle(pilot)
        assert app.screen is screen

    drive(scenario)


def test_autopush_needs_autocommit(home: Path, tmp_path: Path) -> None:
    machine(home, tmp_path)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        screen = await open_settings(app, pilot)
        push = screen.query_one("#autopush-0", Switch)
        assert push.disabled
        screen.query_one("#autocommit-0", Switch).value = True
        await pilot.pause()
        assert not push.disabled
        push.value = True
        screen.query_one("#autocommit-0", Switch).value = False
        await pilot.pause()
        assert push.disabled
        assert not push.value

    drive(scenario)


def test_the_apps_keys_do_nothing_behind_settings(home: Path, tmp_path: Path) -> None:
    machine(home, tmp_path)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        screen = await open_settings(app, pilot)
        screen.query_one("#group", Switch).focus()
        await pilot.press("s", "2", "q")
        await pilot.pause()
        assert app.screen is screen
        assert app.is_running

    drive(scenario)


def test_needs_a_manifest_that_loads(home: Path) -> None:
    write(home / ".config" / "tack" / "tack.toml", "nonsense = 1\n")

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await pilot.press("comma")
        await pilot.pause()
        assert not isinstance(app.screen, SettingsScreen)

    drive(scenario)


def test_the_shipped_source_has_only_harnesses(home: Path) -> None:
    write(home / ".config" / "tack" / "tack.toml", '[[source]]\nname = "tack"\nshipped = true\n')

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        screen = await open_settings(app, pilot)
        for wid in ("#subdir-0", "#ref-0", "#autocommit-0"):
            assert not screen.query(wid)
        assert screen.changes() == {}
        screen.query_one("#installed-0", Switch).value = False
        screen.query_one("#harness-0-0", Checkbox).value = False
        assert screen.changes() == {("source", 0, "harnesses"): ["codex"]}

    drive(scenario)


def test_the_offer_is_a_setting(home: Path, tmp_path: Path) -> None:
    write(home / ".config" / "tack" / "tack.toml", "[plugin]\noffer = false\n")

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        screen = await open_settings(app, pilot)
        switch = screen.query_one("#offer", Switch)
        assert not switch.value
        switch.value = True
        await pilot.pause()
        assert screen.changes() == {("plugin", "offer"): None}

    drive(scenario)


def test_every_installed_harness_or_a_list_of_every_one(home: Path, standins: Standins) -> None:
    """Two settings, told apart and saved as either, for each kind of source
    (DEC-47, #132)."""
    kinds = ('path = "~/mine"', 'git = "https://example.com/x.git"', "shipped = true")
    tables = [f'[[source]]\nname = "s{i}"\n{kind}\n' for i, kind in enumerate(kinds)]
    listed = 'harnesses = ["codex", "claude-code"]\n'
    file = home / ".config" / "tack" / "tack.toml"
    write(file, "".join(t + listed for t in tables))
    both = ["claude-code", "codex"]
    keys = [("source", i, "harnesses") for i in range(len(kinds))]

    async def from_a_list(app: TackApp, pilot: Pilot[None]) -> None:
        screen = await open_settings(app, pilot)
        assert screen.changes() == {}
        for i in range(len(kinds)):
            switch = screen.query_one(f"#installed-{i}", Switch)
            assert not switch.value
            assert not screen.query_one(f"#harness-{i}-0", Checkbox).disabled
            switch.value = True
        await pilot.pause()
        assert screen.query_one("#harness-0-0", Checkbox).disabled
        assert screen.changes() == dict.fromkeys(keys)

    async def from_no_list(app: TackApp, pilot: Pilot[None]) -> None:
        screen = await open_settings(app, pilot)
        assert screen.changes() == {}
        for i in range(len(kinds)):
            assert screen.query_one(f"#installed-{i}", Switch).value
            # The list it would start from names no agent this machine lacks.
            assert screen.query_one(f"#harness-{i}-0", Checkbox).value
            assert not screen.query_one(f"#harness-{i}-1", Checkbox).value
            screen.query_one(f"#installed-{i}", Switch).value = False
            screen.query_one(f"#harness-{i}-1", Checkbox).value = True
        await pilot.pause()
        assert screen.changes() == dict.fromkeys(keys, both)

    drive(from_a_list)
    write(file, "".join(tables))
    standins.remove("codex")
    drive(from_no_list)
