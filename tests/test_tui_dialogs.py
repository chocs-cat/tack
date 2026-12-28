"""How the TUI's dialogs are answered: by key and by click (design.md *The TUI*).
What each action does is tested where the app opens it. One app serves them all
(#146)."""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from catkit_py.tui import KeyHints
from textual.pilot import Pilot
from textual.screen import ModalScreen
from textual.widgets import Label, OptionList

from tack.sync import Change, Result
from tack.tui.app import TackApp
from tack.tui.dialogs import ActionScreen, AddScreen, ChooseScreen, FoldersScreen, OfferScreen
from tests.test_tui import body, drive, settle

pytestmark = pytest.mark.usefixtures("no_offer")


def hints(app: TackApp) -> str:
    return str(app.screen.query_one(KeyHints).render())


async def click(pilot: Pilot[None], hint: str) -> None:
    """Click on a dialog's key hint."""
    line = pilot.app.screen.query_one(KeyHints)
    assert await pilot.click(line, offset=(str(line.render()).index(hint), 0))
    await pilot.pause()


async def answer(pilot: Pilot[None], how: str) -> None:
    """A key, or the text of a hint to click."""
    await (click(pilot, how.removeprefix("click ")) if " " in how else pilot.press(how))
    await settle(pilot)


OFFER = {
    "i": "install", "enter": "install", "click i install": "install",
    "n": "later", "escape": "later", "click n not now": "later",
    "d": "never", "click d don't ask again": "never",
}  # fmt: skip
CHOICES = ["[b]one[/b]", "two[/]"]  # not markup
CHOOSE = {
    "enter": CHOICES[0], "click enter choose": CHOICES[0], "escape": None,
    "click esc cancel": None,
}  # fmt: skip


def test_each_way_to_answer(home: Path) -> None:
    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        got: list[Any] = []

        async def ask(screen: ModalScreen[Any], *how: str) -> Any:
            app.push_screen(screen, got.append)
            await settle(pilot)
            for step in how:
                assert app.screen is screen, step
                await answer(pilot, step)
            assert app.screen is app.default_screen, how
            return got.pop()

        for how, expected in OFFER.items():
            assert await ask(OfferScreen(), how) == expected, how

        for how, expected in CHOOSE.items():
            assert await ask(ChooseScreen("Which?", CHOICES), how) == expected, how
        assert await ask(ChooseScreen("Which?", CHOICES), "down", "enter") == CHOICES[1]
        app.push_screen(ChooseScreen("[b]Which?", CHOICES), got.append)
        await settle(pilot)
        assert str(app.screen.query_one(Label).render()) == "[b]Which?"
        options = app.screen.query_one(OptionList)
        assert [str(o.prompt) for o in options.options] == CHOICES
        await pilot.click(options, offset=(5, 2))  # the second, below the border
        await settle(pilot)
        assert got.pop() == CHOICES[1]

        for form, submits in ((AddScreen, "enter"), (FoldersScreen, "ctrl+s")):
            for how in ("escape", "click esc cancel"):
                assert await ask(form(), how) is None
            app.push_screen(form(), got.append)
            await settle(pilot)
            await pilot.press("x")
            await answer(pilot, f"click {submits} preview")
            assert got.pop() == ["x"] if form is FoldersScreen else got.pop()["spec"] == "x"

    drive(scenario)


def test_each_way_to_answer_a_preview(home: Path) -> None:
    ran: list[bool] = []
    go = threading.Event()

    def preview(run: Callable[[bool], Result]) -> ActionScreen:
        def recorded(dry_run: bool) -> Result:
            ran.append(dry_run)
            return run(dry_run)

        return ActionScreen(
            "[b]Do it",
            recorded,
            threading.Lock(),
            threading.Lock(),
            threading.Event(),
            contextlib.nullcontext,
        )

    def changes(dry_run: bool) -> Result:
        patch = "--- a\n+++ b\n" + "+more\n" * 60
        return Result(dry_run, [Change("write", "x", diff=patch if dry_run else "")])

    def held(dry_run: bool) -> Result:
        assert go.wait(30)
        return changes(dry_run)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        got: list[Any] = []

        async def opened(run: Callable[[bool], Result]) -> ActionScreen:
            ran.clear()
            screen = preview(run)
            app.push_screen(screen, got.append)
            if run is not held:
                await settle(pilot)
            return screen

        for confirm in ("y", "enter", "click y confirm"):
            for close in ("n", "escape", "enter", "click n close"):
                await opened(changes)
                assert hints(app) == "y confirm   n cancel   p pager"
                await answer(pilot, confirm)
                assert ran == [True, False], confirm
                assert hints(app) == "n close"
                await answer(pilot, close)
                assert got.pop() is True, close
        for cancel in ("n", "escape", "click n cancel"):
            await opened(changes)
            await answer(pilot, cancel)
            assert (got.pop(), ran) == (False, [True]), cancel

        # Nothing to confirm: only closing it does something.
        screen = await opened(Result)
        assert hints(app) == "n close"
        for key in ("y", "enter"):
            await answer(pilot, key)
            assert (app.screen, ran) == (screen, [True])
        await answer(pilot, "n")
        assert got.pop() is False

        # Nothing is confirmed before the preview is there, nor twice.
        screen = await opened(held)
        try:
            await pilot.pause()
            assert hints(app) == "n cancel"
            await pilot.press("y", "enter")
            assert screen.state == "previewing"
            go.set()
            await settle(pilot)
            assert (screen.state, ran) == ("ready", [True])
            go.clear()
            await pilot.press("enter")
            await pilot.pause()
            assert hints(app) == ""
            await pilot.press("enter", "y", "n")
            assert (app.screen, screen.state) == (screen, "running")
        finally:
            go.set()
        await settle(pilot)
        assert ran == [True, False]
        await answer(pilot, "n")

        # Too long for a small window, its title and keys stay in view.
        await pilot.resize_terminal(80, 24)
        await opened(changes)
        assert body(app).count("+more") == 60
        window = app.screen.region
        for part in (app.screen.query_one(".title"), app.screen.query_one(KeyHints)):
            assert part.region.height == 1
            assert window.contains_region(part.region)
        await answer(pilot, "click y confirm")
        assert ran == [True, False]

    drive(scenario)
