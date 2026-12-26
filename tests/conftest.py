from __future__ import annotations

import os
import subprocess
import urllib.request
from argparse import ArgumentParser
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from catkit_py import notice, selfupgrade

from tack import __version__, autopath
from tack.cli import build_parser
from tack.doctor.findings import Finding
from tack.scaffold import FIXES
from tests import install_layouts as layouts
from tests import standin
from tests.install_layouts import NEW, Machine

REAL_HOME = Path.home()

_ENV = (
    "TACK_CONFIG",
    "TACK_DATA",
    "TACK_STATE",
    "TACK_NO_COMMIT",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "GIT_DIR",
    "GIT_WORK_TREE",
)


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A scratch home directory, and git configured only from a scratch file,
    so nothing in the suite reads or writes the real ones. Each test starts
    outside any repository, wherever pytest runs and puts its directories:
    tack covers the one it is in (DEC-38)."""
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("SHELL", "/bin/sh")  # commands to run by hand are written for it
    for var in _ENV:
        monkeypatch.delenv(var, raising=False)
    gitconfig = tmp_path / "gitconfig"
    # No automatic maintenance: a commit or fetch would start it in the
    # background, changing a .git a test compares (review-checklist §3).
    gitconfig.write_text(
        "[user]\n\tname = Test\n\temail = test@example.com\n[init]\n\tdefaultBranch = master\n"
        "[maintenance]\n\tauto = false\n"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.resolve().parent))
    monkeypatch.chdir(tmp_path)
    assert Path.home() != REAL_HOME
    return h


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test that fetches with urllib fails: a stub was forgotten. `pytest.fail`
    raises what no `except OSError` or `except Exception` swallows. That holds in
    this process only: in one a test starts, a closed port is the proxy."""
    for var in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
        monkeypatch.setenv(var, "http://127.0.0.1:9")

    def fetched(self: object, url: object, *args: object, **kwargs: object) -> None:
        pytest.fail(f"a test reached for the network: {getattr(url, 'full_url', url)}")

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", fetched)


@pytest.fixture(scope="session")
def _agentless_path(tmp_path_factory: pytest.TempPathFactory) -> str:
    """PATH without the real agents, built once: see `standin.isolate`."""
    return standin.isolate(os.environ.get("PATH", ""), tmp_path_factory.mktemp("path"))


@pytest.fixture(autouse=True)
def standins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _agentless_path: str
) -> standin.Standins:
    """Stand-in `claude` and `codex` first on PATH, and no other `claude` or
    `codex` on it, so no test can start a real agent."""
    bin_dir = tmp_path / "bin"
    standin.write_bin(bin_dir)
    monkeypatch.setenv("PATH", os.pathsep.join([str(bin_dir), _agentless_path]))
    monkeypatch.setenv(standin.ENV, str(tmp_path / "agents"))
    return standin.Standins(tmp_path / "agents", bin_dir)


@pytest.fixture
def no_offer(monkeypatch: pytest.MonkeyPatch) -> None:
    """The TUI without the offer of tack's plugin in front of it, for the
    tests of everything else."""
    monkeypatch.setattr(autopath, "_can_offer", lambda cfg: False)


def start_looks_with(monkeypatch: pytest.MonkeyPatch, start: Callable[[], object]) -> None:
    """Has `start` stand in for starting the process that looks for a release."""
    popen = SimpleNamespace(DEVNULL=subprocess.DEVNULL, Popen=lambda *args, **kwargs: start())
    monkeypatch.setattr(notice, "subprocess", popen)


@pytest.fixture(autouse=True)
def _no_look(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test that starts the process looking for a release fails, unless it asks
    for `looks`: `_no_network` doesn't reach into another process."""
    start_looks_with(monkeypatch, lambda: pytest.fail("a test started a look"))


@pytest.fixture
def looks(_no_look: None, monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """The looks for a release that would have been started."""
    started: list[bool] = []

    def start() -> SimpleNamespace:
        started.append(True)
        return SimpleNamespace(poll=lambda: 0)  # it has ended, having found nothing

    start_looks_with(monkeypatch, start)
    return started


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Machine:
    m = Machine(tmp_path.resolve())
    (m.top / "path").mkdir()
    (m.top / "version").write_text(__version__)
    # No installer of the machine's own is on this PATH.
    monkeypatch.setenv("PATH", f"{m.top / 'path'}:/usr/bin:/bin")
    (m.top / "project").mkdir()
    monkeypatch.chdir(m.top / "project")
    return m


@pytest.fixture
def use(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Makes `tack upgrade` that of a layout, with `newest` out."""

    def _use(at: layouts.Layout, newest: str | None = NEW) -> None:
        def latest(tool: selfupgrade.Tool, install: selfupgrade.Install) -> str:
            if newest is None:
                raise selfupgrade.LookupFailed("couldn't reach it")
            return newest

        monkeypatch.setattr(selfupgrade, "detect", lambda tool: at.install)
        monkeypatch.setattr(selfupgrade, "latest", latest)

    return _use


@pytest.fixture
def uv(machine: Machine, use: Callable[..., None]) -> layouts.Layout:
    at = layouts.layout("uv", machine)
    use(at)
    return at


@pytest.fixture(autouse=True)
def _no_exec(monkeypatch: pytest.MonkeyPatch) -> None:
    """The TUI's restart would replace the process running the tests."""
    monkeypatch.setattr(os, "execv", lambda *args: pytest.fail(f"a test would become {args}"))


@pytest.fixture(scope="session")
def _parser() -> ArgumentParser:
    return build_parser()


@pytest.fixture(autouse=True)
def _sound_findings(monkeypatch: pytest.MonkeyPatch, _parser: ArgumentParser) -> None:
    """Every finding any test produces has an `area`, and a `command` tack's
    own parser takes and that means the same in another directory (design.md
    *`doctor` checks*)."""
    make = Finding.__init__

    def checked(self: Finding, *args: Any, **kwargs: Any) -> None:
        make(self, *args, **kwargs)
        assert self.area in ("instructions", "skills", "plugins", "hooks", "sources")
        if self.command is None:
            return
        assert self.command[0] == "tack"
        try:
            parsed = _parser.parse_args(self.command[1:])
        except SystemExit:
            raise AssertionError(f"tack can't parse {self.command}") from None
        assert parsed.config is None or Path(parsed.config).is_absolute()
        if self.project is None:
            assert parsed.command in ("sync", "update")
        else:
            assert (parsed.path, parsed.fixes) == (str(self.project), [self.fix])
            assert self.project.is_absolute()
            assert self.fix in FIXES

    monkeypatch.setattr(Finding, "__init__", checked)
