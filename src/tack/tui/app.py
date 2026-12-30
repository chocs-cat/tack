"""The tack app: two views over the CLI's operations, one per scope (DEC-37).
Global has the Skills & Plugins, Sources and Checks tabs; Projects is
tack.tui.projects.

Opening it runs the automatic path for tack's own plugin (tack.autopath).

The local state (status and the audits, global first) and the upstream fetch load in
background threads. Actions run through ActionScreen, which previews them as
a dry run first; an action and a fetch share a lock, so they never work in
one checkout at once. Quitting stops the fetch rather than waiting for it,
and so does a refresh that replaces it. What writes the manifest holds a lock
of its own, which is all a picked theme waits for before it is saved.

It also shows tack's own new releases (tack.upgrade) and upgrades it
(tack.tui.upgrade), after which it exits with the command to restart as.
"""

from __future__ import annotations

import asyncio
import contextlib
import subprocess
import threading
from collections import Counter
from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar, cast

from catkit_py import selfupgrade
from catkit_py.selfupgrade import Install
from catkit_py.tui import BarKeys, Brand, FixedHeader, KeysBar, KeysPanel, LookApp
from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, VerticalScroll
from textual.content import Content
from textual.css.query import NoMatches
from textual.screen import Screen
from textual.timer import Timer
from textual.widgets import DataTable, Static, TabbedContent, TabPane

from tack import (
    __version__,
    agents,
    autopath,
    commit,
    config,
    deploy,
    doctor,
    edit,
    git,
    outdated,
    plugins,
    scaffold,
    settings,
    status,
    sync,
    update,
    upgrade,
)
from tack.config import Config, ConfigError
from tack.doctor.findings import SEVERITIES, Finding
from tack.doctor.projects import uncovered
from tack.installed import seen_harnesses
from tack.sync import Result
from tack.text import plural, tilde
from tack.tui import keys, offers, projects, render
from tack.tui.dialogs import (
    Action,
    ActionScreen,
    AddScreen,
    ChooseScreen,
    FoldersScreen,
    OfferScreen,
    page,
)
from tack.tui.offers import PROJECTS
from tack.tui.settings import SettingsScreen
from tack.tui.upgrade import UpgradeScreen

# Global's tabs, each's id and title. Skills and plugins share the first (DEC-32).
TABS = {"skills": "Skills & Plugins", "sources": "Sources", "checks": "Checks"}
PLACES = (*TABS, PROJECTS)  # PROJECTS is the other view; its table and detail are named alike
GLOBAL_SCOPE = "User-level globally installed extensions managed by tack."
OWN_PLUGIN = "tack's plugin, in Global"  # the title of what tack does with it
# A harness column sorts problems first, whichever kind has them; what doesn't
# go to the harness comes last.
_STATE_ORDER = {
    "conflict": 0, "collision": 0, "stale": 1, "disabled": 2, "unavailable": 3, "missing": 4,
    "shared": 5, "linked": 6, "installed": 6,
}  # fmt: skip
LOOK_POLL_S = 0.2  # how often the app asks whether the look for a release has ended
_FINE = ("linked", "installed", "shared")  # the states a source's row doesn't count

_Item = status.SkillStatus | status.PluginStatus


def _kind(k: _Item) -> str:
    return "skill" if isinstance(k, status.SkillStatus) else "plugin"


def _key(k: _Item) -> str:
    """An item's row key: a source may select a skill and a plugin of one
    name. A source's own row has its bare name, which can't hold a slash."""
    return f"{k.source}/{_kind(k)}/{k.name}"


@dataclass
class _View:
    """The skills and plugins table's sort (the column, and whether it is
    reversed), grouping and folded sources, held through refreshes until the
    app closes."""

    sort: tuple[str, bool] | None = None
    grouped: bool = True  # set from the manifest's [tui] once it has been read
    folded: set[str] = field(default_factory=set)


class GroupedTable(DataTable[Any]):
    """The skills and plugins table, whose source rows fold while it is
    grouped."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("space", "toggle_fold", "Fold", tooltip="Fold or unfold the source"),
        Binding("left,h", "fold", "Fold", tooltip="Fold the source"),
        Binding("right,l", "unfold", "Unfold", tooltip="Unfold the source"),
    ]

    @property
    def tack(self) -> TackApp:
        return cast("TackApp", self.app)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return action != "toggle_fold" or (self.tack.view.grouped and self.row_count > 0)

    def action_toggle_fold(self) -> None:
        self.tack.fold(None)

    def action_fold(self) -> None:
        if self.tack.view.grouped:
            self.tack.fold(True)
        else:
            self.action_cursor_left()

    def action_unfold(self) -> None:
        if self.tack.view.grouped:
            self.tack.fold(False)
        else:
            self.action_cursor_right()


class TackApp(LookApp[None]):
    TITLE = "tack"
    BRAND = Brand("tack", "┬", accent="#39c5cf", accent_light="#08666f")
    CSS = """
    TabPane { padding: 0; }
    .scope { height: auto; padding: 0 1; }
    .pane { height: 1fr; }
    DataTable { width: 1fr; height: 1fr; }
    .detail { width: 1fr; height: 1fr; }
    .stacked { layout: vertical; }
    .stacked DataTable { height: auto; max-height: 50%; }
    /* A column each for three agents needs more than half a screen that isn't wide. */
    .-narrow .many, .-medium .many {
        layout: vertical;
        DataTable { height: auto; max-height: 50%; }
        .detail { border-left: none; border-top: solid $panel; }
    }
    .dialog .strong { text-style: bold; }
    #invitation { display: none; color: $text-accent; }
    """
    # Each one's label is for the bar, and its tooltip for the list of keys (tack.tui.keys).
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("s", "sync", "Sync", tooltip="Make your agents match tack.toml"),
        Binding("u", "update", "Update", tooltip="Take the source's upstream changes"),
        Binding("a", "add", "Add", tooltip="Add a source"),
        Binding("x", "remove", "Remove", tooltip="Remove the source, and what it deployed"),
        Binding("f", "fix", "Fix project", tooltip="Fix all tack can in the project"),
        Binding("F", "fix_one", "Fix one thing", tooltip="Fix one thing in it, which you choose"),
        Binding("c", "folders", "Choose folders", tooltip="Name the folders of your projects"),
        Binding("p", "pager", "Pager", tooltip="Show the source's upstream diff in your pager"),
        Binding("o", "sort_next", "Sort", tooltip="Sort by the next column"),
        Binding("O", "sort_reverse", "Reverse sort", tooltip="Reverse the sort"),
        Binding("g", "group", "Group", tooltip="Group by source, or stop grouping"),
        Binding("r", "refresh", "Refresh", tooltip="Check everything again"),
        Binding("comma", "settings", "Settings", tooltip="Change tack's settings"),
        Binding("U", "upgrade", "Upgrade tack", tooltip="Upgrade tack to its newest release"),
        Binding("1", "tab('skills')", "Skills & Plugins", tooltip="Global, Skills & Plugins"),
        Binding("2", "tab('sources')", "Sources", tooltip="Global, Sources"),
        Binding("3", "tab('checks')", "Checks", tooltip="Global, Checks"),
        Binding("4", "tab('projects')", "Projects", tooltip="Projects"),
        Binding("question_mark", "keys", "Keys", tooltip="Show this list"),
        Binding("q", "quit", "Quit", tooltip="Quit tack"),
    ]
    # Every key of the main screen: Textual's own that matter here, too.
    MAIN_KEYS: ClassVar[list[BindingType]] = [
        *GroupedTable.BINDINGS,
        *BINDINGS,
        Binding("enter", "select_cursor", tooltip="On a source, fold or unfold it"),
        Binding("ctrl+p", "command_palette", tooltip="Pick a theme, and other commands"),
        Binding("ctrl+q", "quit"),
    ]

    def __init__(self, config_dir: Path | None = None) -> None:
        try:
            theme = config.load(config_dir).tui.theme
        except ConfigError:
            theme = "dark"  # the refresh reports it
        super().__init__(look_theme=theme)
        self.config_dir = config_dir
        self.cfg: Config | None = None
        self.readable = True  # whether the manifest loads, as far as tack knows
        self.status: status.Status | None = None
        self.harnesses: tuple[str, ...] = ()  # a column each, as of `status`
        self.abouts: dict[tuple[str, str], render.PluginAbout] = {}  # by source and plugin
        self.audit: doctor.Report | None = None  # the global one
        self.projects: doctor.Projects | None = None
        self.uncovered = ("", "")  # with no project: why, and what to do
        # Whether each view's last answer stands: a refresh keeps the rows, but
        # an old answer isn't "all well".
        self.known: dict[str, render.Known] = {"global": "checking", PROJECTS: "checking"}
        self._drawn: BarKeys | None = None  # what the keys bar shows
        self.upstream: outdated.Report | None = None
        self.fetching = False
        self.checkouts = threading.Lock()  # held by an action or a fetch, never both
        # Held by what writes the manifest, so that a picked theme waits for that
        # and not for a preview or a fetch. What needs both takes `checkouts` first.
        self.manifest = threading.Lock()
        self._picked = theme  # the theme picked last
        self.closing = threading.Event()  # set as the app closes: the fetch stops (DEC-29)
        # The latest fetch's stop: quitting or the next refresh sets it (DEC-29).
        self._fetch_stop = threading.Event()
        self.view = _View()
        self._grouping_set = False
        self.automating = False  # the automatic path is changing things
        self.started = deploy.own_command()  # before an upgrade changes what is there
        self.restart: list[str] | None = None  # the command, once tack was upgraded
        try:
            self.install = selfupgrade.detect(upgrade.TOOL)
        except Exception as e:  # the app opens whatever is wrong here
            self.install = Install(None, f"couldn't tell how it was installed: {e}")
        self.release: str | None = None  # the newer release shown, if any
        self._checking = False  # whether `upgrade.check` was on when last read
        self._look: subprocess.Popen[bytes] | None = None
        self._look_timer: Timer | None = None
        self._working = 0  # threads at work
        self._count = threading.Lock()

    def format_title(self, title: str, sub_title: str) -> Content:
        if not sub_title:
            return Content(title)
        return Content.assemble(title, (" • ", "dim"), (sub_title, "dim"))

    def compose(self) -> ComposeResult:
        yield FixedHeader()
        with TabbedContent(id="views", initial="global"):
            with TabPane("Global", id="global"):
                yield Static(GLOBAL_SCOPE, classes="scope")
                yield Static(id="projects-attention", classes="scope")
                with TabbedContent(id="tabs", initial="skills"):
                    for tab, title in TABS.items():
                        with TabPane(title, id=tab):
                            yield from self._table_and_detail(tab)
            with TabPane("Projects", id=PROJECTS):
                yield Static(projects.SCOPE, classes="scope")
                yield Static(id="global-attention", classes="scope")
                yield Static(projects.INVITATION, id="invitation", classes="scope")
                yield Static(id="projects-summary", classes="scope")
                yield from self._table_and_detail(PROJECTS)
        yield KeysBar(self.MAIN_KEYS, self._draw_bar)

    def _table_and_detail(self, place: str) -> ComposeResult:
        # A project's states need the whole width, and so does a problem.
        stacked = place in ("checks", PROJECTS)
        with Horizontal(classes="pane stacked" if stacked else "pane"):
            kind = GroupedTable if place == "skills" else DataTable
            table: DataTable[Any] = kind(id=f"{place}-table", cursor_type="row")
            table.zebra_stripes = True
            yield table
            with VerticalScroll(classes=f"detail divided-{'top' if stacked else 'left'}"):
                yield Static(id=f"{place}-detail")

    def on_mount(self) -> None:
        self.title = f"tack {__version__}"
        for view in self.known:
            self._know(view, "checking")
        self._open()

    def _open(self) -> None:
        """Load the tabs, and take the automatic path (design.md *Offering,
        switching and refreshing*): a switch or a refresh before the fetch
        starts, so the two never work in one checkout at once; the offer as a
        dialog."""
        cfg = due = None
        try:
            cfg = config.load(self.config_dir)
            due = autopath.due(cfg)
        except ConfigError:
            pass  # the refresh reports it
        except Exception as e:  # the app opens whatever is wrong here
            self.notify(f"couldn't check tack's plugin: {e}", severity="error", timeout=30)
        self._check_releases(cfg)
        if cfg is not None and due in ("switch", "refresh"):
            act = autopath.switch if due == "switch" else autopath.refresh
            # The tabs load once the path is done, so they show the result.
            for place in PLACES:
                self._detail(place, render.marked("muted", "updating tack's plugin..."))
            self._start_automatic(act, cfg)
            return
        self.action_refresh()
        if cfg is not None and due == "offer":
            self._offer(cfg)

    def _offer(self, cfg: Config) -> None:
        autopath.record_asked(cfg, datetime.now(UTC))  # commands then wait a day

        def answered(answer: str | None) -> None:
            if answer == "install":
                self._start_automatic(autopath.install, cfg)
            elif answer == "never":
                self._start_automatic(autopath.never, cfg)

        self.push_screen(OfferScreen(), answered)

    def _start_automatic(self, act: Callable[[Config], autopath.Report], cfg: Config) -> None:
        self.automating = True
        self._automatic(act, cfg)

    @work(thread=True, group="automatic")
    def _automatic(self, act: Callable[[Config], autopath.Report], cfg: Config) -> None:
        # Not cut short by quitting: the app waits for the thread. One still
        # waiting for the fetch then doesn't start (DEC-29).
        with self.at_work(), self.checkouts, self.manifest:
            if self.closing.is_set():
                return
            report = act(cfg)
        if not self.closing.is_set():
            self.call_from_thread(self._automated, report)

    def _automated(self, report: autopath.Report) -> None:
        self.automating = False
        if report.notice:
            self.notify(report.notice, title=OWN_PLUGIN, timeout=15)
        if report.failure:
            self.notify(report.failure, title=OWN_PLUGIN, severity="error", timeout=30)
        with contextlib.suppress(NoMatches):  # the app is closing
            self.action_refresh()  # the tabs show the result

    def look_theme_picked(self, theme: str) -> None:
        """Save the theme picked, at once and with no dry run (DEC-46)."""
        self._picked = theme
        # The thread is asked for here and not by a worker, which quitting could
        # cancel before it had started one: the app waits for it on the way out.
        saving = asyncio.get_running_loop().run_in_executor(None, self._save_theme)
        self._theme_saved(saving)

    def _save_theme(self) -> str | None:
        """Runs in a thread; what went wrong, if anything."""
        with self.at_work(), self.manifest:
            # Threads needn't get the lock in the order of the picks, so each
            # saves the last one.
            theme = None if self._picked == "dark" else self._picked
            try:
                cfg = config.load(self.config_dir)
                result = edit.settings(cfg, {("tui", "theme"): theme})
            except Exception as e:  # whatever it is, the app goes on
                return f"couldn't save the theme: {' '.join(str(e).split()) or type(e).__name__}"
        if result.problems:
            return f"saved the theme, but {result.problems[0].message}"
        return None

    @work(group="theme")
    async def _theme_saved(self, saving: asyncio.Future[str | None]) -> None:
        """Until the theme is saved, this worker is work in progress, which an
        upgrade's restart waits for."""
        # Cancelling the worker, as quitting does, mustn't cancel the save.
        if failure := await asyncio.shield(saving):
            self.notify(failure, title="tack.toml", severity="error", timeout=30, markup=False)
        if self.cfg is not None and self.cfg.manifest is None and self.cfg.paths.manifest.is_file():
            with contextlib.suppress(NoMatches):  # the app is closing
                self.action_refresh()  # there is a manifest now

    def _busy(self) -> bool:
        """Whether an action must wait: the automatic path is changing the
        manifest the action would have read."""
        if self.automating:
            self.notify("tack is updating its plugin; try again when it has finished")
        return self.automating

    def on_unmount(self) -> None:
        # Every way out passes here before the app waits for its threads.
        self.closing.set()
        self._fetch_stop.set()

    # --- tack's own releases ---------------------------------------------------

    def _check_releases(self, cfg: Config | None) -> None:
        """Follow `upgrade.check` (design.md *Upgrading tack*). At start, and when
        it is turned on, start the day's look; what one found is shown at once.
        With a manifest that can't be read, the setting is unknown: say nothing."""
        on = cfg is not None and cfg.upgrade_check
        if on and not self._checking and self._look is None:
            self._look = upgrade.notices().look_if_due(self.install)
            if self._look is not None:
                self._look_timer = self.set_interval(LOOK_POLL_S, self._looked)
        self._checking = on
        self._show_release()

    def _looked(self) -> None:
        if self._look is None or self._look.poll() is None:
            return
        self._look = None
        if self._look_timer is not None:
            self._look_timer.stop()
        self._show_release()

    def _show_release(self, *, notify: bool = True) -> None:
        """The mark in the title, which stays, and a notification when it is new."""
        found = upgrade.notices().news(self.install) if self._checking else None
        if found == self.release:
            return
        self.release = found
        with contextlib.suppress(NoMatches):  # the app is closing
            self._offer_actions()
        self.title = f"tack {__version__}" + (f" ({found} is out: U upgrades)" if found else "")
        if found is None:
            self.clear_notifications()  # the setting was turned off
        elif notify:
            self.notify(
                f"version {found} is out (this is {__version__}); press U to upgrade",
                title="tack",
                timeout=15,
            )

    def action_upgrade(self) -> None:
        """Works without a manifest tack can read, which can be the reason to."""
        if self._busy():
            return

        def closed(command: list[str] | None) -> None:
            if command is not None:
                self.restart = command
                self.exit()

        self.push_screen(
            UpgradeScreen(
                self.install,
                self.started,
                self.at_work,
                self._others_at_work,
                lambda: self._show_release(notify=False),
            ),
            closed,
        )

    @contextlib.contextmanager
    def at_work(self) -> Generator[None]:
        """Around what a thread does. A worker that was cancelled is gone at once,
        and its thread goes on."""
        with self._count:
            self._working += 1
        try:
            yield
        finally:
            with self._count:
                self._working -= 1

    def _others_at_work(self, screen: Screen[Any]) -> bool:
        """Whether a thread is at work, or a worker about to start one, but for
        `screen`'s own."""
        return self._working > 0 or any(
            not w.is_finished and w.node is not screen for w in self.workers
        )

    # --- loading --------------------------------------------------------------

    def action_refresh(self) -> None:
        manifest = config.Paths.from_env(self.config_dir and self.config_dir.absolute()).manifest
        self.sub_title = tilde(manifest) + ("" if manifest.is_file() else " (no file yet)")
        try:
            self.cfg, self.readable = config.load(self.config_dir), True
        except ConfigError as e:
            self.cfg, self.readable = None, False
            self._check_releases(None)
            self.notify(str(e), title="tack.toml", severity="error", timeout=30)
            self._fetch_stop.set()  # what it would bring belongs to the old manifest
            self.fetching = False
            self._global_failed(str(e))
            self.projects = None
            self._invite(False)
            self._table(PROJECTS).clear()  # so that the error stays in the detail
            self._detail(PROJECTS, render.marked("error", str(e)))
            self._projects_line("")
            self._know(PROJECTS, "failed")
            self._offer_actions()
            return
        self._check_releases(self.cfg)
        if not self._grouping_set:  # g changes it from then on
            self.view.grouped = self.cfg.tui.group_by_source
            self._grouping_set = True
        self.fetching, self.upstream = True, None
        self._fill_sources()
        self._know("global", "checking")
        self._know(PROJECTS, "checking")
        for tab in TABS:
            if not self._table(tab).row_count:
                self._detail(tab, render.marked("muted", "checking what your agents have..."))
        self._invite(not self.cfg.roots)
        self._projects_line(projects.CHECKING)
        if not self._table(PROJECTS).row_count:
            self._detail(PROJECTS, render.marked("muted", projects.CHECKING))
        self._load_local(self.cfg)
        # A refresh replaces the running fetch: stopped, it gives up the
        # checkouts lock at once rather than finish first (DEC-29).
        self._fetch_stop.set()
        self._fetch_stop = threading.Event()
        self._load_upstream(self.cfg, self._fetch_stop)
        self._offer_actions()  # a corrected manifest's, before anything is read (#172)

    @work(thread=True, exclusive=True, group="local")
    def _load_local(self, cfg: Config) -> None:
        with self.at_work():
            self._read_local(cfg)

    def _read_local(self, cfg: Config) -> None:
        self._read_global(cfg)
        # The projects are read last, as they take longest, and whatever is
        # wrong with the sources.
        audited, why = doctor.check_projects(cfg), ("", "")
        if not audited.projects and not audited.clones:
            why = uncovered(cfg)
        self.call_from_thread(self._show_projects, cfg, audited, why)

    def _read_global(self, cfg: Config) -> None:
        try:
            # Each agent's plugins are listed once, and the plugin plan made
            # once (it reads each plugin clone's state), for the plugins'
            # rows and the audit both (design.md *The TUI*).
            inventories = agents.inventories(cfg.paths, config.PLUGIN_HARNESSES)
            plan = plugins.plan(cfg)
            st = status.status(cfg, inventories, plan)
            audit = doctor.run(cfg, project_checks=False, inventories=inventories, plugin_plan=plan)
            abouts = render.plugin_abouts(plan)
        except ConfigError as e:
            self.call_from_thread(self._local_failed, cfg, str(e))
            return
        self.call_from_thread(self._show_local, cfg, st, audit, abouts)

    @work(thread=True, exclusive=True, group="upstream")
    def _load_upstream(self, cfg: Config, stop: threading.Event) -> None:
        with self.at_work(), self.checkouts:
            try:
                # Quitting or a refresh ends the fetch's git, not an
                # action's (DEC-29).
                with git.stopping(stop):
                    report: outdated.Report | None = outdated.outdated(cfg, diff=True)
            except git.Stopped:
                return  # the app is closing, or a newer fetch replaced this one
            except ConfigError as e:
                if not stop.is_set():
                    self.call_from_thread(self.notify, str(e), severity="error")
                report = None
        self.call_from_thread(self._show_upstream, report, stop)

    def _show_local(
        self,
        cfg: Config,
        st: status.Status,
        audit: doctor.Report,
        abouts: dict[tuple[str, str], render.PluginAbout],
    ) -> None:
        if cfg is not self.cfg:  # a refresh replaced this reading
            return
        audit.findings.sort(key=lambda f: SEVERITIES.index(f.severity))
        self.status, self.audit, self.abouts = st, audit, abouts
        self.harnesses = seen_harnesses(cfg)
        with contextlib.suppress(NoMatches):  # the app quit while this was loading
            self._fill_skills()
            self._fill_sources()
            self._fill_checks()
            self._know("global", "known")

    def _local_failed(self, cfg: Config, why: str) -> None:
        if cfg is not self.cfg:  # a refresh replaced this reading
            return
        self.notify(why, severity="error")
        with contextlib.suppress(NoMatches):  # the app quit while this was loading
            self._global_failed(why)

    def _global_failed(self, why: str) -> None:
        """Global can't be read: say why in place of an answer that may no
        longer be so."""
        self.status = self.audit = self.upstream = None
        for tab in TABS:
            self._table(tab).clear()
            self._detail(tab, render.marked("error", why))
        self._know("global", "failed")
        self._offer_actions()

    def _know(self, view: str, known: render.Known) -> None:
        """Say in the other view how many things need attention in `view`."""
        self.known[view] = known
        if view == PROJECTS:
            listed = self.projects.projects if self.projects is not None else []
            n = sum(map(projects.needs_attention, listed))
            line = render.attention("Projects", known, n, "4", covered=bool(listed))
        else:
            n = render.needing(self.audit.findings) if self.audit is not None else 0
            line = render.attention("Global", known, n, "3" if known == "known" else "1")
        self.query_one(f"#{view}-attention", Static).update(line)

    def _show_projects(self, cfg: Config, audited: doctor.Projects, why: tuple[str, str]) -> None:
        if cfg is not self.cfg:  # a refresh replaced this reading
            return
        self.projects, self.uncovered = audited, why
        with contextlib.suppress(NoMatches):  # the app quit while this was loading
            self._fill_projects()
            self._know(PROJECTS, "known")

    def _show_upstream(self, report: outdated.Report | None, stop: threading.Event) -> None:
        if stop.is_set():  # a newer fetch replaced this one as it finished
            return
        self.upstream, self.fetching = report, False
        with contextlib.suppress(NoMatches):  # the app quit while this was fetching
            self._fill_sources()

    @property
    def place(self) -> str:
        """The one of `PLACES` on screen."""
        view = self.query_one("#views", TabbedContent).active
        return self.query_one("#tabs", TabbedContent).active if view == "global" else view

    def _show_place(self, place: str) -> None:
        """Activate a place and focus its table. Focusing a table queues
        messages that activate the tab and the view it's in; one still queued
        from earlier would undo what is set directly, but not this, which
        queues after it."""
        if place in TABS:
            self.query_one("#tabs", TabbedContent).active = place
        self.query_one("#views", TabbedContent).active = "global" if place in TABS else place
        self._table(place).focus()

    @on(TabbedContent.TabActivated)
    def _tab_activated(self, event: TabbedContent.TabActivated) -> None:
        if event.tabbed_content.id not in ("views", "tabs"):  # another screen's
            return
        with contextlib.suppress(NoMatches):  # the app is closing
            # A late event for a view or a tab that is no longer on screen is
            # ignored: focusing its table would activate it again, and two such
            # events would swap the two back and forth for good.
            place = self.place
            if event.pane.id not in (place, "global" if place in TABS else None):
                return
            self._table(place).focus()
            self._offer_actions()

    def _offer_actions(self) -> None:
        """Have the keys bar show the actions that apply. It is built anew each
        time, so only when they have changed."""
        if self._bar() != self._drawn:
            self.default_screen.refresh_bindings()  # its bar, also behind a dialog

    def _bar(self) -> BarKeys:
        table = self._table("skills")
        # The key is the table's: with the focus on the tabs, it does nothing.
        focused = self.default_screen.focused is table
        folds = focused and bool(table.check_action("toggle_fold", ()))
        return keys.bar(self._here(), folds=folds, release=self.release is not None)

    def _draw_bar(self) -> BarKeys:
        """For the bar, which also draws itself: when the focus moves, for one."""
        try:
            self._drawn = self._bar()
        except NoMatches:  # the app is closing
            return BarKeys()
        return self._drawn

    def action_keys(self) -> None:
        self.push_screen(KeysPanel(self.MAIN_KEYS, keys.GROUPS, {"Mouse": keys.MOUSE}))

    # --- the tables -----------------------------------------------------------

    def _table(self, tab: str) -> DataTable[Any]:
        return self.query_one(f"#{tab}-table", DataTable)

    def _detail(self, tab: str, body: Text) -> None:
        self.query_one(f"#{tab}-detail", Static).update(body)

    def _selected(self, tab: str) -> str | None:
        table = self._table(tab)
        if not table.row_count:
            return None
        return table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value

    def _refill(
        self,
        tab: str,
        columns: list[str],
        rows: list[tuple[str, list[Any]]],
        labels: list[str] | None = None,
        keep: str | None = None,
    ) -> None:
        """Replace a table's rows, keeping the cursor on the same key (or on
        `keep`). Each column's key is its name in `columns`, and its label that
        or `labels`'."""
        table = self._table(tab)
        keep = keep or self._selected(tab)
        table.clear(columns=True)
        for key, label in zip(columns, labels or columns, strict=True):
            table.add_column(label, key=key)
        for key, cells in rows:
            table.add_row(*cells, key=key)
        keys = [k for k, _ in rows]
        if keep in keys:
            table.move_cursor(row=keys.index(keep))
        self._show_detail(tab)

    def _columns(self) -> list[str]:
        """Grouped, a plugin's name is marked and its source is the row above,
        so neither needs a column."""
        about = [] if self.view.grouped else ["kind", "source"]
        return ["name", *about, *self.harnesses]

    def _fill_skills(self, keep: str | None = None) -> None:
        """Fill the skills and plugins table: grouped, a row per source (in
        the manifest's order) with its skills and then its plugins beneath,
        unless it is folded."""
        if self.status is None or self.cfg is None:
            return
        view = self.view
        items = self._sorted([*self.status.skills, *self.status.plugins])
        rows: list[tuple[str, list[Any]]] = []
        if view.grouped:
            for source in self.status.sources:
                group = [k for k in items if k.source == source.name]
                rows.append((source.name, self._group_cells(source.name, group)))
                if source.name not in view.folded:
                    rows += [(_key(k), self._cells(k)) for k in group]
        else:
            rows = [(_key(k), self._cells(k)) for k in items]
        # The cursor stays on its row; when that row is gone (folded away,
        # or a source row after ungrouping), it goes to the nearest one.
        keys = [key for key, _ in rows]
        keep = keep or self._selected("skills")
        if keep is not None and keep not in keys:
            name = keep.split("/")[0]
            keep = (
                name
                if name in keys
                else next((key for key in keys if key.startswith(f"{name}/")), None)
            )
        table = self._table("skills")
        assert table.parent is not None
        table.parent.set_class(len(self.harnesses) > 2, "many")
        columns = self._columns()
        labels = list(columns)
        if view.sort is not None and view.sort[0] in columns:
            column, reverse = view.sort
            labels[columns.index(column)] += " ▼" if reverse else " ▲"
        self._refill("skills", columns, rows, labels, keep)
        if not rows:
            self._detail("skills", Text("nothing is deployed yet: in Sources (2), a adds a source"))

    def _cells(self, k: _Item) -> list[Any]:
        kind = _kind(k)
        if self.view.grouped:
            mark = "  plugin" if kind == "plugin" else ""
            cells: list[Any] = [Text.assemble(f"  {k.name}", (mark, "dim"))]
        else:
            cells = [k.name, kind, k.source]
        for h in self.harnesses:
            state = k.harnesses.get(h)
            cells.append(render.marked(render.STATE_STATUS[state], state) if state else "-")
        return cells

    def _group_cells(self, name: str, group: list[_Item]) -> list[Any]:
        """A source's row: its name and how many skills and plugins it
        selects, and per harness how many of them aren't linked or installed
        there, by state in the column's sort order."""
        arrow = "▸" if name in self.view.folded else "▾"
        kinds = Counter(_kind(k) for k in group)
        count = ", ".join(plural(kinds[kind], kind) for kind in ("skill", "plugin") if kinds[kind])
        cells: list[Any] = [Text.assemble(f"{arrow} ", (name, "bold"), f" ({count or 'none'})")]
        for h in self.harnesses:
            states = Counter(
                st for k in group if (st := k.harnesses.get(h)) is not None and st not in _FINE
            )
            order = sorted(states, key=lambda st: (_STATE_ORDER[st], st))
            summary = ", ".join(f"{states[st]} {st}" for st in order)
            cells.append(render.marked(render.STATE_STATUS[order[0]], summary) if order else "")
        return cells

    def _sorted(self, items: list[_Item]) -> list[_Item]:
        """`items` in the table's sort; ties, like the unsorted table, skills
        before plugins, each by name and then source (as status gives them)."""
        if self.view.sort is None:
            return items
        column, reverse = self.view.sort

        def key(k: _Item) -> str | int:
            if column == "name":
                return k.name.casefold()
            if column == "kind":
                return _kind(k)
            if column == "source":
                return k.source.casefold()
            state = k.harnesses.get(column)
            return _STATE_ORDER[state] if state else len(_STATE_ORDER)

        return sorted(items, key=key, reverse=reverse)  # stable, reversed or not

    def _sort_by(self, column: str) -> None:
        """Sort the table by `column`; if it already is, reverse it."""
        sort = self.view.sort
        self.view.sort = (column, sort is not None and sort[0] == column and not sort[1])
        self._fill_skills()

    def fold(self, fold: bool | None) -> None:
        """Fold (True), unfold (False) or toggle (None) the source group under
        the cursor; folding from an item's row moves the cursor to its
        source."""
        key = self._selected("skills")
        if not self.view.grouped or key is None:
            return
        source, on_source = key.split("/")[0], "/" not in key
        fold = source not in self.view.folded if fold is None else fold
        if not fold and not on_source:
            return
        if fold:
            self.view.folded.add(source)
        else:
            self.view.folded.discard(source)
        self._fill_skills(keep=source)

    @on(DataTable.RowSelected, "GroupedTable")
    def _row_selected(self, event: DataTable.RowSelected) -> None:
        if "/" not in str(event.row_key.value):  # enter, or a click on the selected row
            self.fold(None)

    def action_group(self) -> None:
        self.view.grouped = not self.view.grouped
        self._fill_skills()

    @on(DataTable.HeaderSelected, "GroupedTable")
    def _header_selected(self, event: DataTable.HeaderSelected) -> None:
        self._sort_by(str(event.column_key.value))

    def action_sort_next(self) -> None:
        sort, columns = self.view.sort, self._columns()
        at = columns.index(sort[0]) + 1 if sort and sort[0] in columns else 0
        self.view.sort = None
        self._sort_by(columns[at % len(columns)])

    def action_sort_reverse(self) -> None:
        if self.view.sort is None:  # the default order is by name
            self.view.sort = ("name", False)
        self._sort_by(self.view.sort[0])

    def _fill_sources(self) -> None:
        if self.status is None:
            return
        rows = []
        for s in self.status.sources:
            state = render.source_state(s, self._upstream(s.name), fetching=self.fetching)
            rows.append((s.name, [s.name, s.kind, state]))
        self._refill("sources", ["source", "kind", "state"], rows)
        if not rows:
            self._detail("sources", Text("no sources yet: a adds one"))

    def _fill_checks(self) -> None:
        if self.audit is None:
            return
        rows = [(str(i), render.finding_row(f)) for i, f in enumerate(self.audit.findings)]
        self._refill("checks", ["severity", "problem"], rows)
        if not rows:
            self._detail("checks", render.marked("ok", "no problems found"))

    def _invite(self, invite: bool) -> None:
        self.query_one("#invitation", Static).display = invite

    def _projects_line(self, text: str) -> None:
        self.query_one("#projects-summary", Static).update(text)

    def _fill_projects(self) -> None:
        if self.projects is None or self.cfg is None:
            return
        self._fill_project_rows()
        self._projects_line(projects.summary(self.projects))
        if not self.projects.projects:
            self._detail(PROJECTS, projects.nothing(*self.uncovered))

    def _fill_project_rows(self) -> None:
        if self.projects is None:
            return
        listed = projects.ordered(self.projects.projects)
        cells = projects.table(listed, self.size.width)
        rows = [(str(p.path), c) for p, c in zip(listed, cells, strict=True)]
        self._refill(PROJECTS, ["project", *projects.AREAS], rows)

    def on_resize(self) -> None:
        def resized() -> None:
            with contextlib.suppress(NoMatches):  # the app is closing
                self._fill_project_rows()

        self.call_later(resized)  # once the app has its new size

    def _project(self) -> doctor.Project | None:
        """The project under the cursor."""
        key = self._selected(PROJECTS)
        found = self.projects.projects if self.projects is not None else []
        return next((p for p in found if str(p.path) == key), None)

    def _upstream(self, name: str) -> outdated.SourceReport | None:
        if self.upstream is None:
            return None
        return next((r for r in self.upstream.sources if r.name == name), None)

    def _finding(self) -> Finding | None:
        key = self._selected("checks")
        return self.audit.findings[int(key)] if self.audit is not None and key else None

    @on(DataTable.RowHighlighted)
    def _row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        with contextlib.suppress(NoMatches):  # the app is closing
            self._show_detail((event.data_table.id or "").removesuffix("-table"))

    def _show_detail(self, tab: str) -> None:
        self._fill_detail(tab)
        self._offer_actions()  # what applies to the row

    def _fill_detail(self, tab: str) -> None:
        if tab == PROJECTS:
            if (p := self._project()) is not None:
                self._detail(tab, projects.detail(p))
            return
        key = self._selected(tab)
        if key is None or self.status is None:
            return
        if tab == "skills" and "/" in key:
            item = next(k for k in (*self.status.skills, *self.status.plugins) if _key(k) == key)
            found = self.audit.findings if self.audit is not None else []
            found = render.concerning(item, found)
            if isinstance(item, status.SkillStatus):
                self._detail(tab, render.skill_detail(item, found))
                return
            source = next((s for s in self.status.sources if s.name == item.source), None)
            about = self.abouts.get((item.source, item.name), render.PluginAbout())
            self._detail(tab, render.plugin_detail(item, source, about, found))
        elif tab in ("skills", "sources"):
            source = next(s for s in self.status.sources if s.name == key)
            sources = self.cfg.sources if self.cfg is not None else ()
            spec = next((s for s in sources if s.name == key), None)
            detail = render.source_detail(
                source,
                self._upstream(key),
                selects_skills=spec is None or spec.skills != (),
                selects_plugins=spec is not None and spec.plugins != (),
                here=tab == "sources",
            )
            self._detail(tab, detail)
        elif tab == "checks" and (f := self._finding()) is not None:
            self._detail(tab, render.finding_detail(f))

    # --- actions --------------------------------------------------------------

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Show an action, and let its key work, only where it applies."""
        return offers.offered(action, self._here())

    def _here(self) -> offers.Here:
        place, cfg = self.place, self.cfg
        name = self._selected("sources") if place == "sources" else None
        p = self._project() if place == PROJECTS else None
        return offers.Here(
            place,
            readable=self.readable,
            items=self._table("skills").row_count > 0,
            source=next((s.kind for s in cfg.sources if s.name == name), None) if cfg else None,
            upstream=self._upstream(name) if name else None,
            fetching=self.fetching,
            fixes=len(projects.offered(p.findings)) if p is not None else 0,
            roots=cfg is not None and bool(cfg.roots),
        )

    def action_tab(self, tab: str) -> None:
        self._show_place(tab)

    def _act(
        self,
        title: str,
        run: Action,
        idle: str = "nothing to do",
        then: Callable[[bool], None] | None = None,
        fixing: Path | None = None,
    ) -> None:
        """Preview an action, run it once confirmed, then auto-commit as the CLI
        does (but not in `fixing`, a project being fixed: DEC-40), and refresh
        the tabs; `then` hears whether it ran."""
        cfg = self.cfg
        if cfg is None:
            return

        def with_commit(dry_run: bool) -> Result:
            result = run(dry_run)
            if not commit.disabled():
                result.extend(commit.autocommit(cfg, dry_run=dry_run, fixing=fixing))
            return result

        def done(ran: bool | None) -> None:
            if ran:
                self.action_refresh()
            if then is not None:
                then(bool(ran))

        self.push_screen(
            ActionScreen(
                title,
                with_commit,
                self.checkouts,
                self.manifest,
                self.closing,
                self.at_work,
                idle=idle,
            ),
            done,
        )

    def action_sync(self) -> None:
        if self._busy():
            return
        cfg = self.cfg
        if cfg is not None:
            self._act(
                "Sync Global", lambda dry: sync.sync(cfg, dry_run=dry), idle="already in sync"
            )

    def action_update(self) -> None:
        if self._busy():
            return
        name, cfg = self._selected("sources"), self.cfg
        if name is None or cfg is None:
            return
        self._act(
            f"Update {name} in Global",
            lambda dry: update.update(cfg, [name], dry_run=dry),
            idle="already up to date",
        )

    def action_add(self) -> None:
        if self._busy():
            return
        cfg = self.cfg
        if cfg is None:
            return

        def added(fields: dict[str, Any] | None) -> None:
            if fields is not None:
                spec = fields.pop("spec")
                self._act(
                    f"Add {spec} to Global",
                    lambda dry: edit.add(cfg, spec, **fields, dry_run=dry),
                )

        self.push_screen(AddScreen(), added)

    def action_remove(self) -> None:
        if self._busy():
            return
        name, cfg = self._selected("sources"), self.cfg
        if name is not None and cfg is not None:
            self._act(f"Remove {name} from Global", lambda dry: edit.remove(cfg, name, dry_run=dry))

    def action_fix(self) -> None:
        """All of a project's fixes."""
        if (p := self._project()) is not None:
            self._fix(p, projects.offered(p.findings))

    def action_fix_one(self) -> None:
        p = self._project()
        if p is None:
            return
        does = {projects.DOES[name]: name for name in projects.offered(p.findings)}

        def chosen(what: str | None) -> None:
            if what is not None:
                self._fix(p, [does[what]], what)

        question = f"Which fix should tack make in {tilde(p.path)}?"
        self.push_screen(ChooseScreen(question, list(does)), chosen)

    def action_folders(self) -> None:
        """The invitation to choose the folders that hold projects (DEC-38)."""
        cfg = self.cfg
        if self._busy() or cfg is None:
            return

        def named(folders: list[str] | None) -> None:
            if folders:
                self._act(
                    "Save project folders to tack.toml",
                    lambda dry: settings.set_value(cfg, "projects.roots", folders, dry_run=dry),
                )

        self.push_screen(FoldersScreen(), named)

    def _fix(self, p: doctor.Project, fixes: list[str], what: str = "") -> None:
        """Apply `fixes` as `tack fix` does, first asking whose hooks to keep
        when they differ (DEC-43)."""
        cfg = self.cfg
        if self._busy() or cfg is None or not fixes:
            return
        where = tilde(p.path)

        def fixed(source: str | None) -> None:
            self._act(
                f"Fix {where}: {what}" if what else f"Fix {where}",
                lambda dry: scaffold.fix(cfg, p.path, fixes, source=source, dry_run=dry),
                idle="nothing to fix",
                fixing=p.path,
            )

        if not projects.asks_whose(p.findings, fixes):
            fixed(None)
            return

        def chosen(source: str | None) -> None:
            if source is not None:
                fixed(source)

        question = f"A hook differs between the agents in {where}. Whose version should tack keep?"
        self.push_screen(ChooseScreen(question, list(cfg.hook_harnesses)), chosen)

    def action_settings(self) -> None:
        if self._busy():
            return
        cfg = self.cfg
        if cfg is None:
            return

        def save(changes: dict[edit.Key, Any], then: Callable[[bool], None]) -> None:
            def saved(ran: bool) -> None:
                # A new default for grouping applies at once; otherwise g's
                # choice for this session stands.
                if ran and ("tui", "group_by_source") in changes and self.cfg is not None:
                    self.view.grouped = self.cfg.tui.group_by_source
                    self._fill_skills()
                then(ran)

            self._act(
                "Save settings to tack.toml",
                lambda dry: edit.settings(cfg, changes, dry_run=dry),
                idle="nothing to change",
                then=saved,
            )

        self.push_screen(SettingsScreen(cfg, save))

    def action_pager(self) -> None:
        name = self._selected("sources")
        up = self._upstream(name) if name else None
        if up is not None and up.diff:
            page(self, up.diff)
