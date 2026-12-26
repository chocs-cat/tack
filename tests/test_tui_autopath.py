"""The automatic path at TUI start (design.md *Offering, switching and
refreshing*, *The TUI*)."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from textual.pilot import Pilot

from tack import agents, autopath, config, deploy, sources, sync
from tack.tui.app import TackApp
from tack.tui.dialogs import OfferScreen
from tests.helpers import load, write
from tests.standin import Standins
from tests.test_autopath import BOTH, NEITHER, SHIPPED, installed, manifest, tack_on_github
from tests.test_tui import rows, settle


def run_app(scenario: Callable[[TackApp, Pilot[None]], Awaitable[None]]) -> list[tuple[str, str]]:
    """Run the app; the notifications it made, as (severity, message)."""
    said: list[tuple[str, str]] = []

    class Recording(TackApp):
        def notify(self, message: str, **kwargs: Any) -> None:
            said.append((kwargs.get("severity", "information"), message))
            super().notify(message, **kwargs)

    async def main() -> None:
        app = Recording()
        async with app.run_test(size=(160, 48)) as pilot:
            await scenario(app, pilot)

    asyncio.run(main())
    return said


def answering(key: str) -> Callable[[TackApp, Pilot[None]], Awaitable[None]]:
    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await settle(pilot)
        assert isinstance(app.screen, OfferScreen)
        await pilot.press(key)
        await settle(pilot)
        assert not isinstance(app.screen, OfferScreen)

    return scenario


def test_the_offer_installs(home: Path, standins: Standins) -> None:
    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await answering("i")(app, pilot)
        assert [r[0] for r in rows(app, "sources")] == ["tack"]

    said = run_app(scenario)

    assert manifest(home).read_text() == SHIPPED
    assert installed(standins) == BOTH
    assert any("installed tack's plugin" in m for _, m in said)


def test_not_now_asks_at_each_start(home: Path, standins: Standins) -> None:
    autopath.record_asked(config.load(), datetime.now(UTC))  # the daily limit is commands'
    run_app(answering("n"))
    run_app(answering("escape"))
    assert (manifest(home).exists(), installed(standins)) == (False, NEITHER)


def test_dont_ask_again(home: Path, standins: Standins) -> None:
    run_app(answering("d"))
    assert not config.load().plugin_offer
    assert installed(standins) == NEITHER

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await settle(pilot)
        assert not isinstance(app.screen, OfferScreen)

    run_app(scenario)


def test_the_switch(home: Path, standins: Standins) -> None:
    checkout = tack_on_github(home)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await settle(pilot)
        assert rows(app, "sources")[0][:2] == ["own", "shipped"]

    said = run_app(scenario)

    assert installed(standins) == BOTH
    assert not checkout.exists()
    assert any("source 'own' is now tack's own plugin" in m for _, m in said)


def test_a_failed_switch_is_a_notification(home: Path, standins: Standins) -> None:
    tack_on_github(home)
    before = manifest(home).read_text()
    standins.fail("claude", ["plugin", "install"], "no room")

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await settle(pilot)
        assert rows(app, "sources")[0][:2] == ["own", "git"]

    said = run_app(scenario)

    assert manifest(home).read_text() == before
    assert [s for s, m in said if "couldn't switch" in m] == ["error"]


def stale(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> config.Config:
    """tack's plugin deployed, then a tack that carries another version of it."""
    cfg = load(home, SHIPPED)
    sync.sync(cfg)
    package = tmp_path / "package"
    write(package / ".claude-plugin" / "plugin.json", '{"name": "tack", "version": "9"}')
    write(
        package / ".claude-plugin" / "marketplace.json",
        (sources.SHIPPED / ".claude-plugin" / "marketplace.json").read_text(),
    )
    write(package / "skills" / "tack" / "SKILL.md", "---\nname: tack\ndescription: New.\n---\n")
    monkeypatch.setattr(sources, "SHIPPED", package)
    return cfg


def test_a_refresh(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = stale(home, tmp_path, monkeypatch)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await settle(pilot)

    run_app(scenario)

    copy = cfg.paths.marketplace_dir / "plugins" / "tack" / "skills" / "tack" / "SKILL.md"
    assert "New." in copy.read_text()


def test_an_agent_that_hangs_does_not_hold_the_app(
    home: Path, tmp_path: Path, standins: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    stale(home, tmp_path, monkeypatch)
    monkeypatch.setattr(agents, "LIST_TIMEOUT_S", 2.0)
    standins.hang("codex", tmp_path / "child")

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await settle(pilot)
        assert [r[0] for r in rows(app, "sources")] == ["tack"]  # the tabs loaded

    said = run_app(scenario)

    assert any(s == "error" and "codex" in m and "didn't answer" in m for s, m in said)


def test_quitting_does_not_cut_it_short(
    home: Path, standins: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    tack_on_github(home)
    started, quitting, waited = threading.Event(), threading.Event(), []
    real, unmount = sync.own_plugin, TackApp.on_unmount

    def unmounted(app: TackApp) -> None:
        unmount(app)
        quitting.set()

    def held(*args: Any) -> sync.Result:
        started.set()
        waited.append(quitting.wait(30))  # go on only once the app is quitting
        return real(*args)

    monkeypatch.setattr(sync, "own_plugin", held)
    monkeypatch.setattr(TackApp, "on_unmount", unmounted)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        assert await asyncio.to_thread(started.wait, 30)
        await pilot.press("s")  # an action waits: it would read the old manifest
        await pilot.press("q")

    said = run_app(scenario)

    assert waited == [True]
    assert config.load().sources[0].shipped
    assert installed(standins) == BOTH
    assert deploy.load_record(config.load().paths).keeper
    assert any("try again" in m for _, m in said)
