"""The daily look for tack's releases, the line after a command, and the setting
that turns both off (design.md *Upgrading tack*)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from tack import __version__, cli, config, notice, selfupgrade
from tack.config import ConfigError
from tests import install_layouts as layouts
from tests.helpers import load, write
from tests.install_layouts import NEW, Machine

DAY = 24 * 3600
Term = Callable[..., tuple[int, str, str]]


@pytest.fixture
def term(
    no_offer: None, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> Term:
    """Runs a command as on a terminal, but for the stream named; its exit code,
    and what it said on stdout and stderr."""

    def _term(*argv: str, piped: str = "") -> tuple[int, str, str]:
        other = getattr(sys, piped) if piped else None
        monkeypatch.setattr(cli, "_terminal", lambda *streams: other not in streams)
        code = cli.main(list(argv or ["config", "get", "after_save"]))
        return code, *capfd.readouterr()

    return _term


@pytest.fixture
def later(monkeypatch: pytest.MonkeyPatch) -> Callable[[float], None]:
    """Moves a clock that otherwise stands still."""
    at = [1_000_000.0]
    monkeypatch.setattr(notice, "_now", lambda: at[0])

    def _later(seconds: float) -> None:
        at[0] += seconds

    return _later


# --- the command line -----------------------------------------------------------


def test_one_look_and_one_line_a_day(
    term: Term, uv: layouts.Layout, looks: list[bool], later: Callable[[float], None]
) -> None:
    quiet = term()
    assert (quiet[0], quiet[2]) == (0, "")
    assert term() == quiet
    assert len(looks) == 1
    notice._write(uv.detect(), notice.LATEST, NEW)  # as that look does

    code, out, err = term()
    assert (code, out) == quiet[:2]
    assert err.count("\n") == 1
    assert all(word in err for word in (NEW, __version__, "`tack upgrade`"))
    assert term() == quiet
    later(DAY - 1)
    assert term() == quiet
    assert len(looks) == 1
    later(1)
    assert NEW in term()[2]
    assert len(looks) == 2


def test_the_exit_code_stays_the_commands(term: Term, uv: layouts.Layout) -> None:
    notice.keep(uv.detect(), NEW)
    code, _, err = term("config", "get", "nonsense")
    assert code == 2
    assert "nonsense" in err
    assert NEW in err


@pytest.mark.parametrize("found", [__version__, "0.1.0", "99.1.0rc1", "\x1b[31m99", "9" * 5000])
def test_nothing_newer_was_found(term: Term, uv: layouts.Layout, found: str) -> None:
    notice.keep(uv.detect(), found)
    assert term()[2] == ""


GET = ("config", "get", "after_save")


@pytest.mark.parametrize(
    ("manifest", "argv", "piped", "code"),
    [
        ("", GET, "stdin", 0),
        ("", GET, "stdout", 0),
        ("", GET, "stderr", 0),
        ("", (*GET, "--json"), "", 0),
        ("", ("config", "set", "after_save", "x", "--dry-run"), "", 0),
        ("", ("config", "get", "upgrade.check"), "", 0),
        ("", ("config", "set", "upgrade.check", "true"), "", 0),
        ("", ("upgrade", "--dry-run"), "", 0),
        ("[upgrade]\ncheck = false\n", GET, "", 0),
        ("later = true\n", GET, "", 2),  # a newer tack's manifest
    ],
)
def test_silence(
    home: Path,
    term: Term,
    uv: layouts.Layout,
    looks: list[bool],
    manifest: str,
    argv: tuple[str, ...],
    piped: str,
    code: int,
) -> None:
    write(home / ".config/tack/tack.toml", manifest)
    notice._write(uv.detect(), notice.LATEST, NEW)  # and a look is due
    result = term(*argv, piped=piped)
    assert result[0] == code
    assert "is out" not in result[1] + result[2]
    assert looks == []


def test_an_install_it_cant_upgrade_never_looks(term: Term, looks: list[bool]) -> None:
    """An editable one, which the tests themselves run on."""
    assert selfupgrade.detect().via is None
    assert term()[::2] == (0, "")
    assert looks == []


def test_tack_upgrade_keeps_what_it_finds(
    home: Path, term: Term, uv: layouts.Layout, use: Callable[..., None], looks: list[bool]
) -> None:
    """Even with the setting off, and it was the day's look. When it can't find
    out, nothing kept changes."""
    load(home, "[upgrade]\ncheck = false\n")
    term("upgrade", "--dry-run", "--json")
    load(home, "")
    use(uv, None)
    assert term("upgrade")[0] == 1
    assert NEW in term()[2]
    assert looks == []


def test_a_failed_look_keeps_what_was_found(
    uv: layouts.Layout, use: Callable[..., None], machine: Machine
) -> None:
    notice.look()
    assert notice.news(uv.detect()) == NEW
    use(uv, None)
    notice.look()
    assert notice.news(uv.detect()) == NEW


def test_each_install_has_its_own(machine: Machine, uv: layouts.Layout, looks: list[bool]) -> None:
    notice.keep(uv.detect(), NEW)
    brewed = layouts.homebrew(machine.top)
    assert notice.news(brewed.detect()) is None
    notice.look_if_due(brewed.detect())
    assert len(looks) == 1

    notice.keep(brewed.detect(), NEW)
    brewed.prefix.parent.rename(machine.top / f"Cellar/tack/{NEW}")
    upgraded = layouts.Layout(machine.top / f"Cellar/tack/{NEW}/libexec")
    assert notice.news(upgraded.detect()) == NEW


@pytest.mark.parametrize("broken", ["damaged", "a folder", "unwritable"])
def test_files_it_cant_use(
    home: Path, term: Term, uv: layouts.Layout, looks: list[bool], broken: str
) -> None:
    notice.keep(uv.detect(), NEW)
    folder = notice.folder(uv.detect())
    if broken == "unwritable":
        shutil.rmtree(home / ".local/state")
        write(home / ".local/state")
    for name in (notice.LATEST, notice.LOOKED, notice.SAID):
        if broken == "damaged":
            (folder / name).write_bytes(b"\xff\x00nan")
        elif broken == "a folder":
            (folder / name).unlink(missing_ok=True)
            (folder / name).mkdir()
    for _ in range(2):
        assert term()[::2] == (0, "")
    # What it can't note, it doesn't do: it would come back at every command.
    assert len(looks) == (1 if broken == "damaged" else 0)


# --- the process that looks -----------------------------------------------------

COMMAND = """
import sys
from tack import cli
cli._terminal = lambda *streams: True
sys.exit(cli.main(["config", "get", "after_save"]))
"""


def until(done: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 30
    while not done():
        assert time.monotonic() < deadline
        time.sleep(0.02)


def test_the_real_look(machine: Machine, home: Path) -> None:
    """Started by a command of an installed tack, in a cloned project whose files
    have the names of modules, with a relative state directory. The answer from
    PyPI is held back until the command has ended."""
    at = layouts.uv_tool(machine.top)
    layouts.really_installed(at)
    held, trace = machine.top / "held", machine.top / "trace"
    os.mkfifo(held)
    with (at.package / "selfupgrade.py").open("a") as code:
        code.write(f"\n\ndef _fetch(url):\n    return open({str(held)!r}).read()\n")
    project = machine.top / "project"
    for planted in ("tack", "json", "signal"):
        write(project / f"{planted}.py", f"open({str(trace)!r}, 'w')\n")
    env = {**os.environ, "TACK_STATE": "state"}

    subprocess.run([at.python, "-P", "-c", COMMAND], cwd=project, env=env, check=True, timeout=30)

    def answer() -> bool:
        try:
            fd = os.open(held, os.O_WRONLY | os.O_NONBLOCK)
        except OSError:  # the look isn't reading it yet
            return False
        os.write(fd, f'{{"releases": {{"{NEW}": [{{}}]}}}}'.encode())
        os.close(fd)
        return True

    until(answer)
    until(lambda: any((project / "state/releases").glob(f"*/{notice.LATEST}")))
    found = list((project / "state/releases").glob(f"*/{notice.LATEST}"))
    assert found[0].read_text() == f"{NEW}\n"
    assert not trace.exists()


# --- the setting ----------------------------------------------------------------


def test_the_setting(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert load(home, "").upgrade_check
    assert cli.main(["config", "set", "upgrade.check", "false"]) == 0
    assert not config.load().upgrade_check
    capsys.readouterr()
    assert cli.main(["config", "get", "upgrade.check"]) == 0
    assert capsys.readouterr().out == "false\n"
    assert cli.main(["config", "unset", "upgrade.check"]) == 0
    assert config.load().upgrade_check


@pytest.mark.parametrize(
    "bad", ["upgrade = 1\n", '[upgrade]\ncheck = "no"\n', "[upgrade]\nchek = true\n"]
)
def test_the_setting_parses_strictly(home: Path, bad: str) -> None:
    with pytest.raises(ConfigError, match="upgrade"):
        load(home, bad)
