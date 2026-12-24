"""`tack upgrade` with stub installers on PATH, which change what the installed
tack says its version is (design.md *Upgrading tack*)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
import textual

import tack
from tack import __version__, autopath, cli, commit, config, selfupgrade
from tests import install_layouts as layouts

NEW = "99.1.0"


@dataclass
class Machine:
    """Stub installers on PATH. Each logs its arguments and directory, prints a
    line and exits as told."""

    top: Path

    def script(self, path: Path, body: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    def installer(self, path: Path, then: str = "", code: int = 0) -> None:
        log = f'echo "$(basename "$0") $*" >> "{self.top}/log"\necho "installer output"'
        log += f'\npwd -P >> "{self.top}/folders"'
        self.script(path, f"{log}\n{then}\nexit {code}")

    def installed(self, path: Path) -> None:
        """The installed tack's command."""
        self.script(path, f'echo "tack $(cat "{self.top}/version")"')

    @property
    def sets_new(self) -> str:
        return f'echo {NEW} > "{self.top}/version"'

    @property
    def runs(self) -> list[str]:
        log = self.top / "log"
        return log.read_text().splitlines() if log.exists() else []

    @property
    def folders(self) -> set[str]:
        return set((self.top / "folders").read_text().splitlines())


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
        monkeypatch.setattr(selfupgrade, "detect", at.detect)

        def fetch(url: str) -> str:
            if newest is None:
                raise selfupgrade.LookupFailed("couldn't reach it")
            if url == selfupgrade.FORMULA_URL:
                return f'  url "https://x/tack_agents-{newest}.tar.gz"\n'
            return json.dumps({"releases": {newest: [{"requires_python": ">=3.11"}]}})

        monkeypatch.setattr(selfupgrade, "_fetch", fetch)

    return _use


def layout(route: str, m: Machine) -> layouts.Layout:
    """A layout of `route`, with a stub installer that upgrades it."""
    path = m.top / "path"
    if route == "homebrew":
        at = layouts.homebrew(m.top)
        m.installed(m.top / "opt/tack/bin/tack")
        m.installer(path / "brew", f'[ "$1" = update ] || {m.sets_new}')
    elif route == "uv":
        at = layouts.uv_tool(m.top)
        m.installed(at.prefix / "bin/tack")
        m.installer(path / "uv", m.sets_new)
    elif route == "pipx":
        at = layouts.pipx(m.top)
        m.installed(at.prefix / "bin/tack")
        m.installer(path / "pipx", m.sets_new)
    else:  # the environment's own Python upgrades, and says the version
        at = layouts.environment(m.top / "venv", "pip")
        m.installer(at.python, m.sets_new)
        says = f'case "$*" in *--version) echo "tack $(cat "{m.top}/version")"; exit;; esac'
        at.python.write_text(at.python.read_text().replace("\n", f"\n{says}\n", 1))
    return at


@pytest.fixture
def uv(machine: Machine, use: Callable[..., None]) -> layouts.Layout:
    at = layout("uv", machine)
    use(at)
    return at


def upgrade(capfd: pytest.CaptureFixture[str], *flags: str) -> tuple[int, dict, str]:
    code = cli.main(["upgrade", "--json", *flags])
    out = capfd.readouterr()
    return code, json.loads(out.out), out.err


@pytest.mark.parametrize(
    ("route", "runs"),
    [
        ("homebrew", ["brew update", "brew upgrade chocs-cat/tap/tack"]),
        ("uv", ["uv tool upgrade tack-agents"]),
        ("pipx", ["pipx upgrade tack-agents"]),
        ("pip", ["python -P -m pip install --upgrade tack-agents"]),
    ],
)
def test_upgrades(
    machine: Machine,
    use: Callable[..., None],
    capfd: pytest.CaptureFixture[str],
    route: str,
    runs: list[str],
) -> None:
    use(layout(route, machine))
    code, result, err = upgrade(capfd)
    assert (code, result["action"], result["via"]) == (0, "upgraded", route)
    assert (result["before"], result["after"], result["latest"]) == (__version__, NEW, NEW)
    assert result["error"] == ""
    assert "installer output" in err
    assert machine.runs == runs
    assert machine.folders == {"/"}


def test_for_people(
    machine: Machine, uv: layouts.Layout, capfd: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["upgrade"]) == 0
    out = capfd.readouterr().out
    assert out.index("uv tool upgrade") < out.index("installer output")
    assert f"{__version__} -> {NEW}" in out


def test_the_installer_gets_the_terminals_stdin(
    machine: Machine, uv: layouts.Layout, capfd: pytest.CaptureFixture[str]
) -> None:
    typed = machine.top / "typed"
    typed.write_text(NEW + "\n")
    machine.installer(machine.top / "path/uv", f'read v; echo "$v" > "{machine.top}/version"')
    saved = os.dup(0)
    try:
        with typed.open() as f:
            os.dup2(f.fileno(), 0)
        assert upgrade(capfd)[1]["after"] == NEW
    finally:
        os.dup2(saved, 0)
        os.close(saved)


def test_dry_run(
    machine: Machine, use: Callable[..., None], capfd: pytest.CaptureFixture[str]
) -> None:
    use(layout("homebrew", machine))
    code, result, _ = upgrade(capfd, "--dry-run")
    assert (code, result["action"], result["after"]) == (0, "planned", None)
    assert result["commands"] == [
        ["brew", "update"],
        ["brew", "upgrade", "chocs-cat/tap/tack"],
    ]
    assert cli.main(["upgrade", "--dry-run"]) == 0
    out = capfd.readouterr().out
    assert "would run  (cd / && brew update)" in out
    assert machine.runs == []


def test_nothing_newer(
    machine: Machine,
    uv: layouts.Layout,
    use: Callable[..., None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    use(uv, __version__)
    code, result, _ = upgrade(capfd)
    assert (code, result["action"], result["commands"]) == (0, "current", [])
    assert (result["after"], result["latest"]) == (__version__, __version__)
    assert cli.main(["upgrade"]) == 0
    assert "up to date" in capfd.readouterr().out
    assert machine.runs == []


def test_the_install_was_upgraded_already(
    machine: Machine,
    uv: layouts.Layout,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Elsewhere, while this older tack ran, or this is an old copy."""
    (machine.top / "version").write_text(NEW)
    code, result, _ = upgrade(capfd)
    assert (code, result["action"], result["commands"]) == (0, "current", [])
    assert (result["before"], result["after"], result["latest"]) == (NEW, NEW, NEW)
    assert cli.main(["upgrade"]) == 0
    assert f"older copy, {__version__}" in capfd.readouterr().out
    assert machine.runs == []


def test_the_install_moved_on_but_not_to_the_newest(
    machine: Machine,
    uv: layouts.Layout,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """An installer that then changes nothing didn't upgrade it."""
    (machine.top / "version").write_text("98.0.0")
    machine.installer(machine.top / "path/uv")
    code, result, _ = upgrade(capfd)
    assert (code, result["action"]) == (1, "failed")
    assert (result["before"], result["after"], result["latest"]) == ("98.0.0", "98.0.0", NEW)
    assert machine.runs == ["uv tool upgrade tack-agents"]


def test_no_answer(
    machine: Machine,
    uv: layouts.Layout,
    use: Callable[..., None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The command shown to run by hand does what tack would."""
    use(uv, None)
    code, result, _ = upgrade(capfd)
    assert (code, result["action"], result["latest"]) == (1, "failed", None)
    assert machine.runs == []
    line = result["error"].split("To upgrade anyway: ")[1]
    where = f"UV_TOOL_DIR={uv.prefix.parent} UV_TOOL_BIN_DIR={machine.top}/bin"
    assert line == f"(cd / && {where} uv tool upgrade tack-agents)"
    subprocess.run(["/bin/sh", "-c", line], check=True, capture_output=True)
    assert machine.folders == {"/"}


@pytest.mark.parametrize(
    ("then", "code", "after", "error"),
    [
        ("", 3, __version__, "exited with status 3"),
        ("", 0, __version__, "may be pinned"),  # as uv does for a pinned install
        ('rm "{bin}"', 0, None, "doesn't say its version"),
    ],
)
def test_the_installer_fails(
    machine: Machine,
    uv: layouts.Layout,
    capfd: pytest.CaptureFixture[str],
    then: str,
    code: int,
    after: str | None,
    error: str,
) -> None:
    machine.installer(machine.top / "path/uv", then.format(bin=uv.prefix / "bin/tack"), code)
    status, result, _ = upgrade(capfd)
    assert (status, result["action"], result["after"]) == (1, "failed", after)
    assert error in result["error"]


def test_the_installer_is_missing(
    machine: Machine, uv: layouts.Layout, capfd: pytest.CaptureFixture[str]
) -> None:
    (machine.top / "path/uv").unlink()
    # /usr/bin and /bin hold no uv; a machine that has one there can't run this.
    assert shutil.which("uv") is None
    code, result, _ = upgrade(capfd)
    assert (code, result["action"]) == (1, "failed")
    assert "uv isn't on PATH" in result["error"]


def test_an_install_it_cant_upgrade(machine: Machine, capfd: pytest.CaptureFixture[str]) -> None:
    """What the tests themselves run on."""
    code, result, _ = upgrade(capfd)
    assert (code, result["action"], result["via"]) == (1, "unsupported", None)
    assert result["commands"] == []
    assert cli.main(["upgrade"]) == 1
    assert "editable" in capfd.readouterr().err


def test_it_reads_no_manifest_and_does_nothing_else(
    machine: Machine,
    uv: layouts.Layout,
    home: Path,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (home / ".config/tack").mkdir(parents=True)
    (home / ".config/tack/tack.toml").write_text("not toml [")
    monkeypatch.setattr(cli, "_interactive", lambda args: True)
    for module, name in ((config, "load"), (autopath, "due"), (commit, "autocommit")):
        monkeypatch.setattr(module, name, lambda *a, **k: pytest.fail("ran"))
    assert upgrade(capfd)[1]["action"] == "upgraded"


@pytest.mark.parametrize("route", ["pip", "pipx"])
def test_code_in_the_current_folder_isnt_imported(
    machine: Machine,
    use: Callable[..., None],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    route: str,
) -> None:
    """`python -m pip` would run a `pip` there. pipx up to 1.8 runs just that,
    and on Python 3.10 PYTHONSAFEPATH means nothing: its stub does without it."""
    if route == "pip":
        at = layouts.environment(machine.top / "venv", "pip")
    else:
        at = layout("pipx", machine)
        stub = f'unset PYTHONSAFEPATH\n"{at.python}" -m pip install || exit 1'
        machine.installer(machine.top / "path/pipx", stub)
    python = Path(sys.executable).resolve()
    at.python.parent.mkdir(exist_ok=True)
    at.python.symlink_to(python)
    (at.prefix / "pyvenv.cfg").write_text(f"home = {python.parent}\n")
    version = machine.top / "version"
    (at.package / "__main__.py").write_text(f"print('tack', open({str(version)!r}).read())\n")
    (at.package.parent / "pip.py").write_text(f"open({str(version)!r}, 'w').write({NEW!r})\n")
    trace = machine.top / "trace"
    for planted in ("pip", "tack"):
        folder = machine.top / "project" / planted
        folder.mkdir()
        (folder / "__init__.py").write_text(f"open({str(trace)!r}, 'w')\n")
        (folder / "__main__.py").write_text("")
    monkeypatch.delenv("PYTHONSAFEPATH", raising=False)
    use(at)
    code, result, _ = upgrade(capfd)
    assert not trace.exists()
    assert (code, result["action"], result["via"]) == (0, "upgraded", route)


def really_installed(at: layouts.Layout) -> None:
    """The real tack in `at`, and a real Python for it."""
    shutil.rmtree(at.package)
    shutil.copytree(Path(tack.__file__).parent, at.package)
    python = Path(sys.executable).resolve()
    at.python.parent.mkdir(exist_ok=True)
    at.python.symlink_to(python)
    (at.prefix / "pyvenv.cfg").write_text(f"home = {python.parent}\n")
    (at.package.parent / "dependencies.pth").write_text(f"{DEPENDENCIES}\n")


def test_a_real_python_running_another_environments_tack(machine: Machine) -> None:
    ours, other = (layouts.environment(machine.top / name, "pip") for name in ("a", "b"))
    really_installed(ours)
    really_installed(other)
    code = "from tack import selfupgrade; i = selfupgrade.detect(); print(i.via, i.reason)"

    def detected(**env: str) -> str:
        return subprocess.run(
            [other.python, "-c", code],
            capture_output=True,
            text=True,
            check=True,
            env={**os.environ, **env},
        ).stdout

    assert detected().startswith("pip")
    seen = detected(PYTHONPATH=str(ours.package.parent))
    assert seen.startswith("None")
    assert str(ours.package.parent) in seen


INTERRUPTED = """
import json, os, signal, sys
from tack import cli, selfupgrade
# A shell ignores it in what it runs in the background, such as these tests.
signal.signal(signal.SIGINT, signal.default_int_handler)
os.environ["GROUP"] = str(os.getpgrp())  # what Ctrl-C reaches
install = json.loads(sys.argv[1])
selfupgrade.detect = lambda: selfupgrade.Install(**install)
selfupgrade.latest = lambda install: sys.argv[2]
sys.exit(cli.main(["upgrade", "--json"]))
"""


@pytest.mark.parametrize(
    ("then", "code", "action", "after", "runs"),
    [
        # It dies of it: the command left isn't started.
        ("kill -INT -$GROUP; exec sleep 30", 1, "failed", __version__, 1),
        # It finishes anyway, and the command left still isn't started.
        ("trap : INT; kill -INT -$GROUP; {new}", 1, "failed", NEW, 1),
        # The same as the last command: the upgrade is as good as any.
        (
            '[ "$1" = first ] && exit; trap : INT; kill -INT -$GROUP; {new}',
            0,
            "upgraded",
            NEW,
            2,
        ),
    ],
    ids=["dies", "finishes-first", "finishes-last"],
)
def test_ctrl_c_while_an_installer_runs(
    machine: Machine, then: str, code: int, action: str, after: str, runs: int
) -> None:
    """In a process group of its own, which the stubs interrupt as the terminal
    would. `ended` is written only by an installer that ended by itself."""
    stub, says = machine.top / "path/stub", machine.top / "says"
    machine.installer(stub, then.format(new=machine.sets_new) + f'\necho > "{machine.top}/ended"')
    # Ctrl-C is often pressed again, which must not lose the answer after the upgrade.
    again = f'[ -f "{machine.top}/log" ] && kill -INT -$GROUP'
    machine.script(says, f'{again}\necho "tack $(cat "{machine.top}/version")"')
    install = {"via": "uv", "commands": [["stub", "first"], ["stub", "last"]], "ask": [str(says)]}
    done = subprocess.run(
        [sys.executable, "-c", INTERRUPTED, json.dumps(install), NEW],
        capture_output=True,
        text=True,
        check=False,
        start_new_session=True,
        timeout=30,
    )
    assert "Traceback" not in done.stderr
    result = json.loads(done.stdout)
    assert (done.returncode, result["action"], result["after"]) == (code, action, after)
    assert ("interrupted" in result["error"]) == (action == "failed")
    assert len(machine.runs) == runs
    assert (machine.top / "ended").exists() == ("trap" in then)


DEPENDENCIES = Path(textual.__file__).parent.parent
DRIVER = f"""
import sys
from tack import cli, selfupgrade
selfupgrade._fetch = lambda url: '  url "https://x/tack_agents-{NEW}.tar.gz"'
sys.exit(cli.main(["upgrade", "--json"]))
"""


def test_homebrew_deletes_the_running_tack(machine: Machine) -> None:
    """A real tack in a keg, run by the keg's Python; the upgrade deletes the
    keg, as `brew upgrade` does, and the tack that runs on still reports it."""
    at = layouts.homebrew(machine.top)
    really_installed(at)
    opt = machine.top / "opt/tack/bin/tack"
    keg = machine.top / "Cellar/tack/0.8.0"
    machine.installer(
        machine.top / "path/brew",
        f'[ "$1" = update ] && exit\nrm -rf "{keg}"\nmkdir -p "{opt.parent}"\n'
        f'printf "#!/bin/sh\\necho tack {NEW}\\n" > "{opt}"\nchmod +x "{opt}"',
    )
    done = subprocess.run([at.python, "-c", DRIVER], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    assert (result["action"], result["after"], result["via"]) == ("upgraded", NEW, "homebrew")
    assert not keg.exists()
