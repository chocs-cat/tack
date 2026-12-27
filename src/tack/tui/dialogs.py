"""The TUI's dialogs: an action's preview and result, the form for adding a
source, the one for naming project folders, and a choice among a few things."""

from __future__ import annotations

import os
import subprocess
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any, ClassVar

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static, TextArea

from tack import git
from tack.config import ConfigError, UsageError
from tack.sync import Result
from tack.text import plural
from tack.tui import render

Action = Callable[[bool], Result]  # runs the action, as a dry run when given True


class ActionScreen(ModalScreen[bool]):
    """An action's dry run, to confirm; then what it did. Dismissed with
    whether it ran."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("y", "confirm", "Confirm"),
        Binding("n,escape", "close", "Close"),
        Binding("p", "pager", "Pager"),
    ]

    def __init__(
        self,
        title: str,
        run: Action,
        lock: threading.Lock,
        closing: threading.Event,
        at_work: Callable[[], AbstractContextManager[None]],
        *,
        idle: str = "nothing to do",
    ) -> None:
        super().__init__()
        self.heading = title
        self.action = run
        self.checkouts = lock
        self.closing = closing  # set as the app closes
        self.at_work = at_work  # held by each thread: closing the dialog doesn't end one
        self.idle = idle
        # previewing -> ready (to confirm) or idle (nothing to do); ready -> running -> done
        self.state = "previewing"
        self.last: Result | None = None

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(self.heading, id="dialog-title", markup=False)
            with VerticalScroll():
                yield Static("working out what would change...", id="dialog-body")
            with Horizontal(id="dialog-buttons"):
                yield Button("Confirm (y)", id="confirm", variant="primary", disabled=True)
                yield Button("Cancel (n)", id="close")

    def on_mount(self) -> None:
        self._run(dry_run=True)

    @work(thread=True, exclusive=True)
    def _run(self, *, dry_run: bool) -> None:
        with self.at_work():
            self._work(dry_run=dry_run)

    def _work(self, *, dry_run: bool) -> None:
        if not self.checkouts.acquire(blocking=False):
            self.app.call_from_thread(self._show, Text("waiting for the fetch to finish..."))
            self.checkouts.acquire()
        if self.closing.is_set():  # the app closed while it waited: it never starts (DEC-29)
            self.checkouts.release()
            return
        try:
            result: Result | str = self.action(dry_run)
        except (UsageError, ConfigError) as e:
            result = str(e)
        finally:
            self.checkouts.release()
        self.app.call_from_thread(self._finish, result, dry_run)

    def _show(self, body: Text) -> None:
        self.query_one("#dialog-body", Static).update(body)

    def _finish(self, result: Result | str, dry_run: bool) -> None:
        confirm = self.query_one("#confirm", Button)
        if isinstance(result, str):
            self._show(render.marked("error", result))
        else:
            self.last = result
            self._show(render.result(result, "nothing to do" if dry_run else self.idle))
        if dry_run and isinstance(result, Result) and result.changes:
            self.state = "ready"
            confirm.disabled = False
            confirm.focus()
            return
        self.state = "idle" if dry_run else "done"
        self.query_one("#close", Button).label = "Close (n)"
        if isinstance(result, Result) and not dry_run:
            summary = plural(len(result.changes), "change")
            if result.problems:
                summary += f", {plural(len(result.problems), 'problem')}"
            self.notify(
                summary,
                title=self.heading,
                severity="error" if result.problems else "information",
                markup=False,
            )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "confirm":
            self.action_confirm()
        else:
            self.action_close()

    def action_confirm(self) -> None:
        if self.state != "ready":
            return
        self.state = "running"
        self.query_one("#confirm", Button).disabled = True
        self._show(Text("running..."))
        self._run(dry_run=False)

    def action_close(self) -> None:
        if self.state not in ("previewing", "running"):
            self.dismiss(self.state == "done")
        elif self.state == "previewing":
            self.dismiss(False)

    def action_pager(self) -> None:
        if self.last is not None and (patch := render.diffs(self.last)):
            page(self.app, patch)


def page(app: App[Any], patch: str) -> None:
    """Suspend the app and show `patch` in git's pager."""
    pager = git.run(None, "var", "GIT_PAGER").stdout.strip() or "less"
    env = {"LESS": "FRX", "LV": "-c", **os.environ}
    with app.suspend():
        subprocess.run(["sh", "-c", pager], input=patch, text=True, env=env, check=False)


class AddScreen(ModalScreen[dict[str, Any] | None]):
    """The form for `tack add`; dismissed with its fields, or None."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", "Cancel")]

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("Add a source to Global", id="dialog-title")
            yield Input(placeholder="a git URL, or a directory", id="spec")
            yield Input(placeholder="name (default: from the URL or directory)", id="name")
            yield Input(
                placeholder="skills to deploy, space-separated (default: all; none with plugins)",
                id="skills",
            )
            yield Input(
                placeholder="plugins to deploy, space-separated (default: none)", id="plugins"
            )
            yield Input(placeholder="ref: branch or tag to follow (git only)", id="ref")
            yield Input(placeholder="subdir holding the skills (default: skills)", id="subdir")
            with Horizontal(id="dialog-buttons"):
                yield Button("Preview", id="submit", variant="primary")
                yield Button("Cancel", id="cancel")

    def _value(self, id: str) -> str | None:
        return self.query_one(f"#{id}", Input).value.strip() or None

    def on_input_submitted(self) -> None:
        self._submit()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "submit":
            self._submit()
        else:
            self.dismiss(None)

    def _submit(self) -> None:
        spec = self._value("spec")
        if spec is None:
            self.notify("a git URL or a directory is needed", severity="warning")
            return
        self.dismiss(
            {
                "spec": spec,
                "name": self._value("name"),
                "skills": (self._value("skills") or "").replace(",", " ").split(),
                "plugins": (self._value("plugins") or "").replace(",", " ").split(),
                "ref": self._value("ref"),
                "subdir": self._value("subdir"),
            }
        )

    def action_cancel(self) -> None:
        self.dismiss(None)


class FoldersScreen(ModalScreen[list[str] | None]):
    """The folders that hold the user's projects, named by them (DEC-38);
    dismissed with them as typed, or None."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("ctrl+s", "preview", "Preview"),
        Binding("escape", "cancel", "Cancel"),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("Which folders hold your projects?", id="dialog-title")
            yield Static(
                "One per line, such as ~/Code. tack checks every git repository in them, and "
                "changes one only when you ask."
            )
            yield TextArea(id="folders")
            with Horizontal(id="dialog-buttons"):
                yield Button("Preview (ctrl+s)", id="submit", variant="primary")
                yield Button("Cancel (esc)", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "submit":
            self.action_preview()
        else:
            self.action_cancel()

    def action_preview(self) -> None:
        lines = self.query_one("#folders", TextArea).text.splitlines()
        if folders := [line.strip() for line in lines if line.strip()]:
            self.dismiss(folders)
        else:
            self.notify("name at least one folder", severity="warning")

    def action_cancel(self) -> None:
        self.dismiss(None)


class OfferScreen(ModalScreen[str]):
    """The offer of tack's own plugin; dismissed with "install", "never" or
    "later"."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("i", "answer('install')", "Install"),
        Binding("n,escape", "answer('later')", "Not now"),
        Binding("d", "answer('never')", "Don't ask again"),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("tack's plugin, in Global", id="dialog-title")
            yield Static(
                "tack has a plugin that teaches your coding agents to use it. Install it, for "
                "every directory you work in?"
            )
            with Horizontal(id="dialog-buttons"):
                yield Button("Install (i)", id="install", variant="primary")
                yield Button("Not now (n)", id="later")
                yield Button("Don't ask again (d)", id="never")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.action_answer(event.button.id or "later")

    def action_answer(self, answer: str) -> None:
        self.dismiss(answer)


class ChooseScreen(ModalScreen[str | None]):
    """A choice among a few names; dismissed with the one picked, or None."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, question: str, choices: list[str], *, stacked: bool = False) -> None:
        super().__init__()
        self.question = question
        self.choices = choices
        self.stacked = stacked  # a choice per line, for long ones

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(self.question, id="dialog-title", markup=False)
            box, classes = (Vertical, "stacked") if self.stacked else (Horizontal, "")
            with box(id="dialog-buttons", classes=classes):
                for i, choice in enumerate(self.choices):
                    yield Button(
                        choice, id=f"choice-{i}", variant="primary" if i == 0 else "default"
                    )
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        self.dismiss(self.choices[int(bid.split("-")[1])] if bid.startswith("choice-") else None)

    def action_cancel(self) -> None:
        self.dismiss(None)
