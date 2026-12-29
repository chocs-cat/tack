"""The TUI's notice of a new release, its upgrade of tack, and the restart
(design.md *Upgrading tack*). The app leaves the command that starts the new tack,
and the CLI becomes it."""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from catkit_py import selfupgrade
from catkit_py.selfupgrade import Install, UpgradeResult
from textual.pilot import Pilot
from textual.widgets import Switch

from tack import __version__, cli, deploy, outdated, sync, tui, upgrade
from tack.tui.app import TackApp
from tack.tui.dialogs import ActionScreen
from tack.tui.upgrade import UpgradeScreen
from tests import install_layouts as layouts
from tests.conftest import start_looks_with
from tests.helpers import load, skill, write
from tests.install_layouts import NEW, Machine
from tests.test_settings_tui import open_settings
from tests.test_tui import body, footer, rows, settle
from tests.test_tui_autopath import run_app
from tests.test_tui_dialogs import answer, hints

pytestmark = pytest.mark.usefixtures("no_offer")

MINE = '[[source]]\nname = "mine"\npath = "~/mine"\n'


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """The headless app has no terminal to hand to the installer."""
    monkeypatch.setattr(TackApp, "suspend", lambda self: contextlib.nullcontext())


def notices(said: list[tuple[str, str]]) -> list[str]:
    return [m for _, m in said if "is out" in m]


async def until(pilot: Pilot[None], done: Callable[[], Any]) -> None:
    for _ in range(1500):  # 30 seconds
        if done():
            return
        await pilot.pause(0.02)
    raise AssertionError("it never came")


async def upgrade_screen(app: TackApp, pilot: Pilot[None]) -> UpgradeScreen:
    await pilot.press("U")
    await until(
        pilot, lambda: isinstance(app.screen, UpgradeScreen) and app.screen.state != "looking"
    )
    assert isinstance(app.screen, UpgradeScreen)
    return app.screen


# --- the notice -------------------------------------------------------------------


def test_a_kept_version_and_the_setting(home: Path, uv: layouts.Layout, looks: list[bool]) -> None:
    """Shown at start without another look, and it follows the setting at once."""
    upgrade.notices().keep(uv.install, NEW)

    async def switch(app: TackApp, pilot: Pilot[None], on: bool) -> None:
        screen = await open_settings(app, pilot)
        screen.query_one("#check", Switch).value = on
        await pilot.press("ctrl+s")
        await settle(pilot)
        await pilot.press("y")
        await settle(pilot)
        await pilot.press("n")
        await settle(pilot)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await settle(pilot)
        assert NEW in app.title
        assert "Upgrade tack" in footer(app)
        assert any("is out" in n.message for n in app._notifications)
        await pilot.press("r")
        await settle(pilot)
        await switch(app, pilot, False)
        assert app.title == f"tack {__version__}"
        assert "Upgrade tack" not in footer(app)
        assert not any("is out" in n.message for n in app._notifications)
        await switch(app, pilot, True)
        assert NEW in app.title

    assert len(notices(run_app(scenario))) == 2
    assert looks == []


def test_a_look_that_ends_while_it_is_open(
    uv: layouts.Layout, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[subprocess.Popen[bytes]] = []

    def start() -> subprocess.Popen[bytes]:
        started.append(subprocess.Popen(["/bin/cat"], stdin=subprocess.PIPE))
        return started[-1]

    start_looks_with(monkeypatch, start)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await settle(pilot)
        assert app.title == f"tack {__version__}"
        upgrade.notices().keep(uv.install, NEW)
        started[0].communicate()  # it ends
        await until(pilot, lambda: NEW in app.title)

    assert len(notices(run_app(scenario))) == 1
    assert len(started) == 1


@pytest.mark.parametrize("manifest", ["[upgrade]\ncheck = false\n", "later = true\n"])
def test_no_notice(home: Path, uv: layouts.Layout, looks: list[bool], manifest: str) -> None:
    """Turned off, or with a manifest that can't say."""
    write(home / ".config/tack/tack.toml", manifest)
    upgrade.notices().keep(uv.install, NEW)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await settle(pilot)
        assert app.title == f"tack {__version__}"

    assert notices(run_app(scenario)) == []
    assert looks == []


# --- the upgrade --------------------------------------------------------------------


@pytest.mark.parametrize("manifest", ["", "later = true\n"])
def test_an_upgrade(
    home: Path,
    machine: Machine,
    uv: layouts.Layout,
    looks: list[bool],
    terminal: None,
    monkeypatch: pytest.MonkeyPatch,
    manifest: str,
) -> None:
    """With a manifest a newer tack wrote, too. The app exits, to start again by
    the name it was started by, a link to the tool's own command."""
    write(home / ".config/tack/tack.toml", manifest)
    link = machine.top / "started/tack"
    link.parent.mkdir()
    link.symlink_to(uv.prefix / "bin/tack")
    monkeypatch.setattr(sys, "argv", [str(link)])
    apps: list[TackApp] = []

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        apps.append(app)
        await settle(pilot)
        await upgrade_screen(app, pilot)
        assert "uv tool upgrade tack-agents" in body(app)
        assert f"{__version__} -> {NEW}" in body(app)
        assert machine.runs == []
        await pilot.press("y")
        await until(pilot, lambda: app._exit)

    run_app(scenario)
    assert apps[0].restart == [str(link)]
    assert machine.runs == ["uv tool upgrade tack-agents"]
    assert upgrade.notices().news(uv.install) == NEW


def test_cancelled_and_failed_upgrades(
    home: Path, machine: Machine, uv: layouts.Layout, looks: list[bool], terminal: None
) -> None:
    skill(home / "mine/skills", "a")
    load(home, MINE + 'harnesses = ["codex"]\n')  # this machine has no agent
    machine.installer(machine.top / "path/uv", code=3)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await settle(pilot)
        for cancel in ("n", "escape", "click n cancel"):
            await upgrade_screen(app, pilot)
            assert hints(app) == "y confirm   n cancel"
            await answer(pilot, cancel)
            assert app.screen is app.default_screen
        assert machine.runs == []

        for confirm, close in (("enter", "enter"), ("click y confirm", "click n close")):
            screen = await upgrade_screen(app, pilot)
            await answer(pilot, confirm)
            await until(pilot, lambda screen=screen: screen.state == "done")
            assert "exited with status 3" in body(app)
            assert hints(app) == "n close"
            await answer(pilot, close)
            assert app.screen is app.default_screen
        await pilot.press("s")  # the app works on
        await settle(pilot)
        assert isinstance(app.screen, ActionScreen)
        await pilot.press("y")
        await settle(pilot)
        await pilot.press("n")
        await settle(pilot)
        assert "linked" in rows(app, "skills")[1]
        assert app.restart is None

    run_app(scenario)
    assert machine.runs == ["uv tool upgrade tack-agents"] * 2


@pytest.mark.parametrize("why", ["current", "no answer", "unsupported"])
def test_nothing_to_run(
    machine: Machine,
    uv: layouts.Layout,
    use: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    looks: list[bool],
    why: str,
) -> None:
    """The dialog says what `tack upgrade` says."""
    use(uv, None if why == "no answer" else __version__)
    if why == "unsupported":
        monkeypatch.setattr(selfupgrade, "detect", lambda tool: Install(None, "it's odd"))
    cli.main(["upgrade"])
    said = "".join(capsys.readouterr()).removeprefix("tack: ").strip()

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await settle(pilot)
        screen = await upgrade_screen(app, pilot)
        assert body(app) == said
        await pilot.press("y", "enter")
        assert (app.screen, screen.state) == (screen, "done")

    run_app(scenario)
    assert machine.runs == []


@pytest.mark.parametrize("held", ["fetch", "action"])
def test_the_installer_waits(
    home: Path,
    machine: Machine,
    uv: layouts.Layout,
    looks: list[bool],
    terminal: None,
    monkeypatch: pytest.MonkeyPatch,
    held: str,
) -> None:
    """For a fetch, and for the dry run of an action whose dialog was closed. No
    key starts anything meanwhile, and closing the dialog calls it off."""
    skill(home / "mine/skills", "a")
    load(home, MINE)
    gate, began = threading.Event(), threading.Event()
    module, name = (outdated, "outdated") if held == "fetch" else (sync, "sync")
    real = getattr(module, name)

    def waits(*args: Any, **kwargs: Any) -> Any:
        began.set()
        assert gate.wait(30)
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, waits)
    order: list[str] = []
    run = selfupgrade.run

    def ran(*args: Any, **kwargs: Any) -> UpgradeResult:
        order.append("done waiting" if gate.is_set() else "too early")
        return run(*args, **kwargs)

    monkeypatch.setattr(selfupgrade, "run", ran)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        try:
            if held == "action":
                await settle(pilot)
                await pilot.press("s")
                await until(pilot, began.is_set)
                await pilot.press("n")
            await until(pilot, began.is_set)
            for key in ("n", "y"):  # called off, then not
                screen = await upgrade_screen(app, pilot)
                await pilot.press("y")
                await until(pilot, lambda: "waiting for what tack is doing" in body(app))
                await pilot.press("s", "r", "comma", "U")
                assert app.screen is screen
                if key == "n":
                    await pilot.press("n")
                    await until(pilot, lambda screen=screen: app.screen is not screen)
            assert order == []
        finally:
            gate.set()
        await until(pilot, lambda: app._exit)

    run_app(scenario)
    assert order == ["done waiting"]


# --- becoming the new tack ----------------------------------------------------------


@pytest.mark.parametrize("route", ["homebrew", "uv", "pipx", "pip"])
def test_each_route_starts_the_new_tack(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    """By the command it was started with, so its plugin's keeper stays the same;
    by the installed one where that is gone, or is still an old copy's."""
    at = layouts.layout(route, machine)
    install = at.install
    (machine.top / "version").write_text(NEW)
    link = machine.top / "started/tack"
    machine.installed(link)
    monkeypatch.setattr(sys, "argv", [str(link)])
    started = deploy.own_command()
    installed = list(install.ask[:-1])
    assert selfupgrade.restart_command(install, started, NEW) == [str(link)] == started

    machine.script(link, f"echo tack {__version__}")
    assert selfupgrade.restart_command(install, started, NEW) == installed
    link.unlink()
    assert selfupgrade.restart_command(install, started, NEW) == installed


def test_started_as_a_module(machine: Machine) -> None:
    at = layouts.layout("pip", machine)
    (machine.top / "version").write_text(NEW)
    python = str(at.python)
    command = selfupgrade.restart_command(at.install, [python, "-m", "tack"], NEW)
    assert command == [python, "-P", "-m", "tack"]


def test_a_restart_that_cant_start(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def execv(path: str, argv: list[str]) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "execv", execv)
    monkeypatch.setattr(cli, "_terminal", lambda *streams: True)
    monkeypatch.setattr(tui, "run", lambda: ["/x/tack"])
    assert cli.main([]) == 1
    err = capsys.readouterr().err
    assert err.count("\n") == 1
    assert "tack was upgraded" in err
    assert "`tack`" in err


TACK = f"""
import contextlib, os, sys
from catkit_py import selfupgrade
from tack import cli
from tack.tui.app import TackApp

late = []  # what is first imported once the old files are gone


class Late:
    def find_spec(self, name, path=None, target=None):
        late.append(name)


def run(*args, _run=selfupgrade.run, **kwargs):
    done = _run(*args, **kwargs)
    sys.meta_path.insert(0, Late())
    return done


def execv(path, argv, _execv=os.execv):
    os.environ["LATE"] = " ".join(late)
    _execv(path, argv)


async def pilot(p):
    async def until(check):
        while not check():
            await p.pause(0.02)
    await until(lambda: NEW in p.app.title)
    await p.press("U")
    await until(lambda: getattr(p.app.screen, "state", "") == "ready")
    await p.press("y")


NEW = "{NEW}"
cli._terminal = lambda *streams: True
selfupgrade.latest = lambda tool, install: NEW
selfupgrade.run, os.execv = run, execv
real = TackApp.run
TackApp.run = lambda self: real(self, headless=True, auto_pilot=pilot)
TackApp.suspend = lambda self: contextlib.nullcontext()
sys.exit(cli.main([]))
"""


def test_a_real_restart_after_homebrew_deleted_the_old_one(machine: Machine) -> None:
    """The whole way, headless: a tack in a keg upgrades itself, which deletes its
    files and its dependencies, and becomes a stub that notes how it is started."""
    at = layouts.homebrew(machine.top)
    layouts.really_installed(at)
    dependencies = at.prefix / "dependencies"
    dependencies.symlink_to(layouts.DEPENDENCIES)
    (at.package.parent / "dependencies.pth").write_text(f"{dependencies}\n")
    script = write(at.prefix / "bin/tack", TACK)
    new, opt = machine.top / "new", machine.top / "opt/tack/bin/tack"
    machine.script(
        new,
        f'[ "$1" = --version ] && echo "tack {NEW}" && exit\n'
        f'exec > "{machine.top}/seen"\npwd -P; echo "$TACK_CONFIG"; echo "$0 $*"; echo "$LATE"',
    )
    machine.installer(
        machine.top / "path/brew",
        f'[ "$1" = update ] && exit\nrm -rf "{machine.top}/Cellar/tack/0.8.0"\n'
        f'mkdir -p "{opt.parent}"\ncp "{new}" "{opt}"',
    )
    write(machine.top / "project/conf/tack.toml", "[plugin]\noffer = false\n")
    upgrade.notices().keep(at.install, NEW)
    done = subprocess.run(
        [at.python, "-P", script],
        env={**os.environ, "TACK_CONFIG": "conf"},
        cwd=machine.top / "project",
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    folder, manifest, started, late = (machine.top / "seen").read_text().splitlines()
    assert (folder, manifest) == (str(machine.top / "project"), "conf")
    assert started.strip() == str(opt)
    assert late == ""
    assert not at.prefix.exists()
