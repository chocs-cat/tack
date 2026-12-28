"""The TUI's dialogs: an action's preview and result, the form for adding a
source, the one for naming project folders, and a choice among a few things."""

from __future__ import annotations

import os
import subprocess
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from typing import Any, ClassVar

from catkit_py.tui import KeyHints
from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, OptionList, Static, TextArea

from tack import git
from tack.config import ConfigError, UsageError
from tack.sync import Result
from tack.text import plural
from tack.tui import render

Action = Callable[[bool], Result]  # runs the action, as a dry run when given True
Hint = tuple[str, str]  # a key and what it does, and the action a click runs


class ActionScreen(ModalScreen[bool]):
    """An action's dry run, to confirm; then what it did. Dismissed with
    whether it ran."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("y", "confirm", "Confirm"),
        Binding("n,escape", "close", "Close"),
        Binding("enter", "enter", "Go on"),
        Binding("p", "pager", "Pager"),
    ]

    def __init__(
        self,
        title: str,
        run: Action,
        checkouts: threading.Lock,
        manifest: threading.Lock,
        closing: threading.Event,
        at_work: Callable[[], AbstractContextManager[None]],
        *,
        idle: str = "nothing to do",
    ) -> None:
        super().__init__()
        self.heading = title
        self.action = run
        self.checkouts = checkouts
        self.manifest = manifest  # taken after `checkouts`, and only by what isn't a dry run
        self.closing = closing  # set as the app closes
        self.at_work = at_work  # held by each thread: closing the dialog doesn't end one
        self.idle = idle
        # previewing -> ready (to confirm) or idle (nothing to do); ready -> running -> done
        self.state = "previewing"
        self.last: Result | None = None

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Label(self.heading, classes="title strong", markup=False)
            with VerticalScroll(classes="body"):
                yield Static("working out what would change...")
            yield KeyHints(*self._hints())

    def _hints(self) -> list[Hint]:
        """The keys that answer the dialog in its state: none while it runs."""
        if self.state == "running":
            return []
        hints = [("[b]n[/b] cancel", "close")]
        if self.state == "ready":
            hints.insert(0, ("[b]y[/b] confirm", "confirm"))
        elif self.state != "previewing":
            hints = [("[b]n[/b] close", "close")]
        if self.last is not None and render.diffs(self.last):
            hints.append(("[b]p[/b] pager", "pager"))
        return hints

    def _enter_state(self, state: str) -> None:
        self.state = state
        self.query_one(KeyHints).show(*self._hints())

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
        try:
            with nullcontext() if dry_run else self.manifest:
                if self.closing.is_set():  # it closed while this waited: never start (DEC-29)
                    return
                result: Result | str = self.action(dry_run)
        except (UsageError, ConfigError) as e:
            result = str(e)
        finally:
            self.checkouts.release()
        self.app.call_from_thread(self._finish, result, dry_run)

    def _show(self, body: Text) -> None:
        body.rstrip()  # the keys have a gap of their own above them
        self.query_one(".body Static", Static).update(body)

    def _finish(self, result: Result | str, dry_run: bool) -> None:
        if isinstance(result, str):
            self._show(render.marked("error", result))
        else:
            self.last = result
            self._show(render.result(result, "nothing to do" if dry_run else self.idle))
        if dry_run and isinstance(result, Result) and result.changes:
            self._enter_state("ready")
            return
        self._enter_state("idle" if dry_run else "done")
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

    def action_confirm(self) -> None:
        if self.state != "ready":
            return
        self._enter_state("running")
        self._show(Text("running..."))
        self._run(dry_run=False)

    def action_close(self) -> None:
        if self.state not in ("previewing", "running"):
            self.dismiss(self.state == "done")
        elif self.state == "previewing":
            self.dismiss(False)

    def action_enter(self) -> None:
        """Confirm, then close the result. A preview with nothing to confirm stays
        until it is closed: the enter that opened it may still be held down."""
        if self.state == "ready":
            self.action_confirm()
        elif self.state == "done":
            self.action_close()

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
    CSS = """
    AddScreen .form .row { margin-top: 0; }
    AddScreen .form .field { width: 10; }
    """
    # Each field's id, label and placeholder.
    FIELDS = (
        ("spec", "Source", "a git URL, or a directory"),
        ("name", "Name", "default: from the URL or directory"),
        ("skills", "Skills", "space-separated; default: all, none with plugins"),
        ("plugins", "Plugins", "space-separated; default: none"),
        ("ref", "Ref", "the branch or tag to follow (git only)"),
        ("subdir", "Subdir", "the directory of the skills; default: skills"),
    )

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog form"):
            yield Label("Add a source to Global", classes="title strong")
            with VerticalScroll(classes="body", can_focus=False):
                for wid, label, placeholder in self.FIELDS:
                    with Horizontal(classes="row"):
                        yield Label(label, classes="field")
                        yield Input(placeholder=placeholder, id=wid)
            with Horizontal(classes="foot"):
                yield KeyHints(
                    ("[b]enter[/b] preview", "submit"),
                    ("[b]esc[/b] cancel", "cancel"),
                    classes="dim",
                )
                yield Button("Preview", id="submit", variant="primary")
                yield Button("Cancel", id="cancel")

    def _value(self, id: str) -> str | None:
        return self.query_one(f"#{id}", Input).value.strip() or None

    def on_input_submitted(self) -> None:
        self.action_submit()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "submit":
            self.action_submit()
        else:
            self.action_cancel()

    def action_submit(self) -> None:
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
    CSS = "FoldersScreen TextArea { height: 6; }"

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog form"):
            yield Label("Which folders hold your projects?", classes="title strong")
            with VerticalScroll(classes="body", can_focus=False):
                yield Static(
                    "One per line, such as ~/Code. tack checks every git repository in them, and "
                    "changes one only when you ask.",
                    classes="note",
                )
                yield TextArea(id="folders")
            with Horizontal(classes="foot"):
                yield KeyHints(
                    ("[b]ctrl+s[/b] preview", "preview"),
                    ("[b]esc[/b] cancel", "cancel"),
                    classes="dim",
                )
                yield Button("Preview", id="submit", variant="primary")
                yield Button("Cancel", id="cancel")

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
        Binding("i,enter", "answer('install')", "Install"),
        Binding("n,escape", "answer('later')", "Not now"),
        Binding("d", "answer('never')", "Don't ask again"),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label("tack's plugin, in Global", classes="title strong")
            yield Static(
                "tack has a plugin that teaches your coding agents to use it. Install it, for "
                "every directory you work in?"
            )
            yield KeyHints(
                ("[b]i[/b] install", "answer('install')"),
                ("[b]n[/b] not now", "answer('later')"),
                ("[b]d[/b] don't ask again", "answer('never')"),
            )

    def action_answer(self, answer: str) -> None:
        self.dismiss(answer)


class ChooseScreen(ModalScreen[str | None]):
    """A choice among a few names; dismissed with the one picked, or None."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, question: str, choices: list[str]) -> None:
        super().__init__()
        self.question = question
        self.choices = choices

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(self.question, classes="title strong", markup=False)
            # As texts: a list takes strings as markup, and a harness's name is the manifest's.
            yield OptionList(*map(Text, self.choices), classes="body")
            yield KeyHints(("[b]enter[/b] choose", "choose"), ("[b]esc[/b] cancel", "cancel"))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.choices[event.option_index])

    def action_choose(self) -> None:
        self.query_one(OptionList).action_select()

    def action_cancel(self) -> None:
        self.dismiss(None)
