"""Upgrading tack from the TUI (design.md *Upgrading tack*, "From the TUI"): the
commands to confirm, the wait for whatever tack is doing, and the installer, which
has the terminal.

The installer may delete the running tack's files, as Homebrew does. So from there
on nothing may be imported for the first time, and nothing else of tack's may run:
a thread could be in the middle of a change, or import something itself. The app
then exits with the command that starts the new tack, and the CLI becomes it."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any, ClassVar

from catkit_py import selfupgrade
from catkit_py.selfupgrade import Install, UpgradeResult
from catkit_py.tui import status as marked
from rich.text import Text
from textual import work
from textual.app import ComposeResult, SuspendNotSupported
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Label, Static

from tack import upgrade

WAIT_POLL_S = 0.05


class UpgradeScreen(ModalScreen[list[str]]):
    """What upgrading tack would run, to confirm; then it is done. Dismissed with
    the command that starts the new tack, or nothing. It covers the app's keys, so
    nothing starts while it waits."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("y", "confirm", "Confirm"),
        Binding("n,escape", "close", "Close"),
    ]

    def __init__(
        self,
        install: Install,
        started: list[str],
        at_work: Callable[[], AbstractContextManager[None]],
        busy: Callable[[ModalScreen[Any]], bool],
        found: Callable[[], None],
    ) -> None:
        super().__init__()
        self.install = install
        self.started = started  # what runs this tack
        self.at_work = at_work  # held by the thread that looks
        self.busy = busy  # whether anything but this screen is at work
        self.found = found  # called once the newest version is kept
        # looking -> ready (to confirm) or done; ready -> waiting -> done, or exits
        self.state = "looking"
        self.planned: UpgradeResult | None = None

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("Upgrade tack", id="dialog-title")
            with VerticalScroll():
                yield Static("looking for the newest version...", id="dialog-body")
            with Horizontal(id="dialog-buttons"):
                yield Button("Confirm (y)", id="confirm", variant="primary", disabled=True)
                yield Button("Cancel (n)", id="close")

    def on_mount(self) -> None:
        self._look()

    def _show(self, body: str, *, failed: bool = False) -> None:
        shown = marked("error", body) if failed else Text(body)
        self.query_one("#dialog-body", Static).update(shown)

    @work
    async def _look(self) -> None:
        self.planned = planned = await asyncio.to_thread(self._plan)
        self.found()
        if planned.action != "planned":
            self._done(planned)
            return
        text = upgrade.told(self.install, planned)
        self._show(f"{text}\n\nIt runs in this terminal; then tack restarts.")
        self.state = "ready"
        confirm = self.query_one("#confirm", Button)
        confirm.disabled = False
        confirm.focus()

    def _plan(self) -> UpgradeResult:
        with self.at_work():
            planned = selfupgrade.plan(upgrade.TOOL, self.install)
            upgrade.notices().keep(self.install, planned.latest)
            return planned

    def _done(self, result: UpgradeResult) -> None:
        self.state = "done"
        self._show(upgrade.told(self.install, result), failed=not upgrade.ok(result))
        self.query_one("#close", Button).label = "Close (n)"

    @work
    async def _upgrade(self, planned: UpgradeResult) -> None:
        if self.busy(self):
            self._show("waiting for what tack is doing to finish...")
        while self.busy(self):
            await asyncio.sleep(WAIT_POLL_S)
        if self.state != "waiting":  # closed meanwhile
            return
        try:
            # Ctrl-C mustn't end tack between the installer and the restart.
            with self.app.suspend(), selfupgrade.ctrl_c_noted():
                print(f"upgrading tack: {selfupgrade.by_hand(self.install)}", flush=True)
                result = selfupgrade.run(upgrade.TOOL, self.install, planned)
                command = None
                if result.action == "upgraded":
                    command = selfupgrade.restart_command(self.install, self.started, result.after)
                selfupgrade.forget_typing()
        except SuspendNotSupported:
            planned.action = "failed"
            planned.error = "the installer needs a terminal: run `tack upgrade` in one"
            result, command = planned, None
        if command is not None:
            self.dismiss(command)
        else:
            self._done(result)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "confirm":
            self.action_confirm()
        else:
            self.action_close()

    def action_confirm(self) -> None:
        if self.state != "ready" or self.planned is None:
            return
        self.state = "waiting"
        self.query_one("#confirm", Button).disabled = True
        self._upgrade(self.planned)

    def action_close(self) -> None:
        self.state = "closed"
        self.dismiss()
