"""tack's own releases (DEC-36): how the running tack was installed, the newest
version that install can get, and upgrading it (design.md *Upgrading tack*).

The install is read from the tack that is running, its environment and its
package's metadata, never from whichever `tack` is on PATH. Homebrew, uv, pipx
and pip installs are upgraded with the tool that made them; any other has a
reason instead. The newest version comes from where that upgrade gets it: the
formula in tack's tap for Homebrew, PyPI for the others.

An installer may delete or replace the files of the process that runs it
(Homebrew removes the old keg, Python and all). So everything `run` needs is
imported up here, and the version afterwards comes from the installed tack, at a
path the upgrade keeps.

tack is used inside projects, cloned ones too, and `python -m` looks for its
module in the current folder first. So every program started here runs in
NEUTRAL, and so do the commands shown to run by hand. `-P` and PYTHONSAFEPATH
come on top and aren't enough alone: Python before 3.11 knows neither, and an
installer may run on one."""

from __future__ import annotations

import http.client
import json
import os
import re
import shlex
import shutil
import signal
import site
import subprocess
import sys
import sysconfig
import termios
import threading
import tomllib
import urllib.error
import urllib.request
from collections.abc import Collection, Generator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path

import tack
from tack import __version__
from tack.text import tilde

PACKAGE = "tack-agents"  # on PyPI
NAME = "tack"  # the command, and the Homebrew formula and keg
FORMULA = f"chocs-cat/tap/{NAME}"
FORMULA_URL = f"https://raw.githubusercontent.com/chocs-cat/homebrew-tap/HEAD/Formula/{NAME}.rb"
PYPI_URL = f"https://pypi.org/pypi/{PACKAGE}/json"
LATEST_TIMEOUT_S = 5
VERSION_TIMEOUT_S = 60  # the first run after an upgrade compiles everything
NEUTRAL = "/"  # always there, and no project's folder


# --- how it was installed ---------------------------------------------------------


@dataclass(frozen=True)
class Install:
    """How the running tack was installed."""

    via: str | None  # homebrew | uv | pipx | pip; None when tack can't upgrade it
    reason: str = ""  # then: why, and what to do instead
    commands: tuple[tuple[str, ...], ...] = ()  # what upgrades it, in order
    ask: tuple[str, ...] = ()  # prints the installed version, also after an upgrade
    env: Mapping[str, str] = field(default_factory=dict)  # for the commands
    place: str = ""  # tells it from other installs; an upgrade doesn't change it


def detect() -> Install:
    """How the tack that is running was installed."""
    package = Path(tack.__file__).resolve().parent
    # Not site.getsitepackages(): in an environment that sees the system's
    # packages, that lists the system's folder too.
    sites = {Path(sysconfig.get_path(scheme)) for scheme in ("purelib", "platlib")}
    user = Path(site.getusersitepackages()) if site.ENABLE_USER_SITE else None
    return detect_in(Path(sys.prefix), package, Path(sys.executable), sites, user)


def detect_in(
    prefix: Path,
    package: Path,
    python: Path,
    sites: Collection[Path],
    user_site: Path | None = None,
) -> Install:
    """How the tack whose files are in `package` was installed, in the
    environment `prefix` that `python` runs. `sites` are the folders that
    environment installs packages in, which can be outside `prefix` (Homebrew's
    Python), and `user_site` the user's own, when `python` looks there.

    `python` can also run a tack from outside its environment (PYTHONPATH, a
    venv that sees the system's packages). Upgrading the environment would then
    leave that tack as it is, and install another."""
    folder = package.resolve().parent
    here = folder in {s.resolve() for s in sites}
    # Homebrew first: it builds from a local path, as a source install does.
    keg = re.match(rf"(.+)/Cellar/{NAME}/[^/]+(/|$)", prefix.resolve().as_posix())
    if here and (m := keg):
        brew = _brew(Path(m.group(1)))
        return Install(
            "homebrew",
            commands=((brew, "update"), (brew, "upgrade", FORMULA)),
            ask=(f"{m.group(1)}/opt/{NAME}/bin/{NAME}", "--version"),
            place=f"{m.group(1)}/opt/{NAME}",  # not the keg, which is one version's
        )
    dist, elsewhere = _distribution(package)
    if dist is None:
        where = tilde(package.parent)
        return _cannot(f"it runs from source files in {where}, not from an installed package")
    if why := _direct(dist):
        return _cannot(why)
    if elsewhere:
        where = tilde(package.parent)
        return _cannot(f"it runs from files in {where}, not from the installed package")

    # The tools' own files before INSTALLER, which says uv for a pipx that uses uv.
    script = (str(prefix / "bin" / NAME), "--version")
    if here and (prefix / "uv-receipt.toml").is_file():
        return _uv_tool(prefix, script)
    if here and (prefix / "pipx_metadata.json").is_file():
        return _pipx(prefix, script)
    installer = (dist.read_text("INSTALLER") or "").strip()
    user = not here and user_site is not None and folder == user_site.resolve()
    if installer in ("pip", "uv") and not (here or user):
        return _cannot(
            f"its files are in {tilde(folder)}, outside the environment that runs it, "
            f"{tilde(prefix)}: upgrade it where it was installed"
        )
    if installer == "pip":
        flags = ("--upgrade", "--user") if user else ("--upgrade",)
        return Install(
            "pip",
            # -P: not a `pip` or `tack` folder in the current directory.
            commands=((str(python), "-P", "-m", "pip", "install", *flags, PACKAGE),),
            ask=(str(python), "-P", "-m", NAME, "--version"),
            # Not `python`: one environment's has several names, and one folder
            # can hold several versions' interpreters.
            place=str(folder),
        )
    if installer == "uv":
        in_place = ("uv", "pip", "install", "--python", str(prefix), "--upgrade", PACKAGE)
        return _cannot(
            f"uv put it in {tilde(prefix)}, but not as a uv tool: use "
            f"`uvx --from {PACKAGE}@latest {NAME}` for a one-off run, or upgrade that "
            "environment with "
            f"`{_from_neutral(shlex.join(in_place))}`"
        )
    by = f"{installer} installed it" if installer else "nothing says what installed it"
    return _cannot(f"{by}: upgrade it with what you installed it with")


def _cannot(reason: str) -> Install:
    return Install(None, reason=reason)


def _brew(prefix: Path) -> str:
    """The Homebrew that has the install: by name, unless PATH has another one's."""
    own, found = prefix / "bin" / "brew", shutil.which("brew")
    if own.is_file() and not (found and Path(found).samefile(own)):
        return str(own)
    return "brew"


def _distribution(package: Path) -> tuple[metadata.Distribution | None, bool]:
    """The metadata of the installed tack, and whether it is elsewhere than
    beside its files, as an editable install's is."""
    for beside in metadata.distributions(name=PACKAGE, path=[str(package.parent)]):
        return beside, False
    for found in metadata.distributions(name=PACKAGE):
        return found, True
    return None, False


def _direct(dist: metadata.Distribution) -> str:
    """Why an install that didn't come from PyPI can't be upgraded; "" for one
    that did. pip and uv note where the others came from (PEP 610)."""
    text = dist.read_text("direct_url.json")
    if text is None:
        return ""
    try:
        data = json.loads(text)
        url = str(data["url"])
        editable = bool(data.get("dir_info", {}).get("editable"))
        git = "vcs_info" in data
    except (ValueError, KeyError, TypeError, AttributeError):
        return "it wasn't installed from PyPI, and its direct_url.json can't be read"
    where = tilde(Path(urllib.request.url2pathname(url.removeprefix("file://"))))
    if editable:
        return f"it is an editable install of {where}: update that checkout instead"
    if git:
        return f"it was installed from git ({url}): install it from there again"
    if url.startswith("file://"):
        return f"it was installed from {where}, not from PyPI: install it from there again"
    return f"it was installed from {url}, not from PyPI: install it from there again"


def _uv_tool(prefix: Path, script: tuple[str, ...]) -> Install:
    if prefix.name != PACKAGE:
        return _cannot(f"it was added to another uv tool, {prefix.name}: upgrade that one")
    # This tool, wherever uv would look now; and its command stays where it is,
    # which uv would otherwise move to today's directory for commands.
    env = {"UV_TOOL_DIR": str(prefix.parent)}
    try:
        receipt = tomllib.loads((prefix / "uv-receipt.toml").read_text(encoding="utf-8"))
        commands = {e["name"]: e["install-path"] for e in receipt["tool"]["entrypoints"]}
        env["UV_TOOL_BIN_DIR"] = str(Path(commands[NAME]).parent)
    except (OSError, ValueError, LookupError, TypeError):
        pass  # another uv's receipt: uv decides
    return Install(
        "uv",
        commands=(("uv", "tool", "upgrade", PACKAGE),),
        ask=script,
        env=env,
        place=str(prefix),
    )


def _pipx(prefix: Path, script: tuple[str, ...]) -> Install:
    try:
        data = json.loads((prefix / "pipx_metadata.json").read_text(encoding="utf-8"))
        package = data["main_package"]["package"]
    except (OSError, ValueError, LookupError, TypeError):
        return _cannot(f"pipx's record of it, in {tilde(prefix)}, can't be read")
    if package != PACKAGE:
        return _cannot(f"it was injected into {package}'s pipx environment: upgrade it there")
    if prefix.parent.name != "venvs":
        keep = _from_neutral(f"pipx install {PACKAGE}")
        return _cannot(f"it is a one-off `pipx run`: use `{keep}` to keep it")
    home = prefix.parent.parent
    # pipx up to 1.8 at least runs `python -m pip`, which this keeps from importing
    # the current folder's files on Python 3.11 and later. pipx may run on an older
    # one, whatever tack runs on: only NEUTRAL covers that.
    safe = {"PYTHONSAFEPATH": "1"}
    # The folder's name, not the package's: `pipx install --suffix` adds to it.
    if home == Path(os.environ.get("PIPX_GLOBAL_HOME") or "/opt/pipx"):
        return Install(
            "pipx",
            commands=(("pipx", "upgrade", "--global", prefix.name),),
            ask=script,
            env={**safe, "PIPX_GLOBAL_HOME": str(home)},
            place=str(prefix),
        )
    return Install(
        "pipx",
        commands=(("pipx", "upgrade", prefix.name),),
        ask=script,
        env={**safe, "PIPX_HOME": str(home)},
        place=str(prefix),
    )


# --- the newest version -----------------------------------------------------------


class LookupFailed(Exception):
    """The newest version can't be found out; the message says why."""


def latest(install: Install) -> str:
    """The newest version upgrading `install` would get. LookupFailed when that
    can't be found out, which is not the same as having it."""
    if install.via == "homebrew":
        return _from_formula(_fetch(FORMULA_URL))
    return _from_pypi(_fetch(PYPI_URL), sys.version_info[:3])


def _fetch(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": f"tack/{__version__}"})
    host = url.split("/")[2]
    try:
        with urllib.request.urlopen(request, timeout=LATEST_TIMEOUT_S) as response:
            return response.read().decode()
    except urllib.error.HTTPError as e:
        raise LookupFailed(f"{host} answered {e.code}") from e
    except (OSError, http.client.HTTPException) as e:
        raise LookupFailed(f"couldn't reach {host}") from e
    except ValueError as e:
        raise LookupFailed(f"{host} gave an answer tack can't read") from e


def _from_formula(text: str) -> str:
    """The formula has no version line: its sdist's name has it."""
    m = re.search(r'^\s*url "[^"]*/tack_agents-([^/"]+)\.tar\.gz"', text, re.MULTILINE)
    if not m or not is_final(m.group(1)):
        raise LookupFailed("the formula in tack's Homebrew tap names no version tack can read")
    return m.group(1)


def _from_pypi(text: str, python: tuple[int, ...]) -> str:
    """The newest release pip, pipx and uv would install on `python`."""
    try:
        releases = json.loads(text)["releases"]
        usable = [
            version
            for version, files in releases.items()
            if is_final(version)
            and any(
                not f.get("yanked") and _python_ok(f.get("requires_python"), python) for f in files
            )
        ]
    except (ValueError, LookupError, TypeError, AttributeError) as e:
        raise LookupFailed("PyPI gave an answer tack can't read") from e
    if not usable:
        raise LookupFailed("PyPI lists no release for this Python")
    return max(usable, key=_order)


def is_final(version: str) -> bool:
    """Whether it is the version of a release, and not of a pre-release."""
    return re.fullmatch(r"\d+(\.\d+)*(\.post\d+)?", version) is not None


def _order(version: str) -> tuple[tuple[int, ...], int]:
    """Sorts versions: a pre-release before its release, a post-release after."""
    m = re.match(r"(\d+(?:\.\d+)*)(?:\.post(\d+))?(.*)", version)
    if not m:
        return (), 0
    release = _trim(tuple(int(n) for n in m.group(1).split(".")))
    if m.group(3) and not m.group(3).startswith("+"):
        return release, -2
    return release, int(m.group(2)) if m.group(2) else -1


def _trim(release: tuple[int, ...]) -> tuple[int, ...]:
    """1.0 and 1.0.0 are one version."""
    while release and release[-1] == 0:
        release = release[:-1]
    return release


def is_newer(candidate: str, installed: str) -> bool:
    """Whether version `candidate` is newer than `installed`."""
    return _order(candidate) > _order(installed)


def _python_ok(requires: object, python: tuple[int, ...]) -> bool:
    """Whether `python` meets a Requires-Python. One tack can't read isn't
    met: offering a version the upgrade then can't get would be worse."""
    if requires is None or requires == "":
        return True
    if not isinstance(requires, str):
        return False
    clauses = [c.strip() for c in requires.split(",")]
    return all(_clause_ok(c, python) for c in clauses if c)


def _clause_ok(clause: str, python: tuple[int, ...]) -> bool:
    m = re.fullmatch(r"(~=|==|!=|<=|>=|<|>)\s*(\d+(?:\.\d+)*)(\.\*)?", clause)
    if not m or (m.group(3) and m.group(1) not in ("==", "!=")):
        return False
    op, wanted = m.group(1), tuple(int(n) for n in m.group(2).split("."))
    if op == "~=" and len(wanted) < 2:
        return False
    size = max(len(wanted), len(python))

    def pad(v: tuple[int, ...]) -> tuple[int, ...]:
        return v + (0,) * (size - len(v))

    have, want = pad(python), pad(wanted)
    same = have[: len(wanted)] == wanted if m.group(3) else have == want
    return {
        "~=": have >= want and have[: len(wanted) - 1] == wanted[:-1],
        "==": same,
        "!=": not same,
        "<=": have <= want,
        ">=": have >= want,
        "<": have < want,
        ">": have > want,
    }[op]


# --- upgrading --------------------------------------------------------------------


@dataclass
class UpgradeResult:
    """`tack upgrade --json` prints these fields as they are."""

    action: str  # upgraded | current | planned | failed | unsupported
    commands: list[list[str]] = field(default_factory=list)  # run, or to run
    before: str | None = None  # the version installed before
    after: str | None = None  # the one installed now
    latest: str | None = None  # the newest one this install can get, when known
    via: str | None = None  # homebrew | uv | pipx | pip
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.action in ("upgraded", "current", "planned")


def by_hand(install: Install, *commands: Sequence[str]) -> str:
    """`commands`, or all of `install`'s, as one line for a shell, which does
    what `run` does: in NEUTRAL, and with the variables tack sets, without
    which it could upgrade another install."""
    env = [f"{k}={shlex.quote(v)}" for k, v in install.env.items()]
    lines = (" ".join([*env, shlex.join(argv)]) for argv in commands or install.commands)
    return _from_neutral(" && ".join(lines))


def _from_neutral(line: str) -> str:
    """A subshell, so that the user's own shell stays where it is."""
    return f"(cd {NEUTRAL} && {line})"


def told(install: Install, result: UpgradeResult) -> str:
    """What came of `plan` or `run`, for people: the CLI and the TUI say the same."""
    if result.action == "upgraded":
        return f"upgraded tack {result.before} -> {result.after}"
    if result.action == "current":
        text = f"tack {result.before} is up to date (newest: {result.latest})"
        if result.before != __version__:
            text += f"\nthis is an older copy, {__version__}: start the installed tack instead"
        return text
    if result.action == "planned":
        lines = [f"would run  {by_hand(install, argv)}" for argv in result.commands]
        return "\n".join([*lines, f"tack {result.before} -> {result.latest}"])
    return result.error


def plan(install: Install) -> UpgradeResult:
    """What upgrading `install` would do; runs no installer. "planned" when
    there is a newer version to get.

    The install may have been upgraded since this tack started, or this may be
    an old copy of it. So once there is something newer than the running tack,
    the installed one is asked its version, and what it says counts."""
    before = __version__
    if install.via is None:
        why = f"tack can't upgrade this install: {install.reason}"
        return UpgradeResult("unsupported", before=before, after=before, error=why)
    commands = [list(argv) for argv in install.commands]
    result = UpgradeResult("failed", commands, before, before, via=install.via)
    try:
        result.latest = latest(install)
    except LookupFailed as e:
        result.error = (
            f"couldn't find out tack's newest version: {e}. To upgrade anyway: {by_hand(install)}"
        )
        return result
    if not is_newer(result.latest, before):
        result.action, result.commands = "current", []
        return result
    result.before = result.after = _installed_version(install.ask) or before
    if not is_newer(result.latest, result.before):
        result.action, result.commands = "current", []
        return result
    if not shutil.which(commands[0][0]):
        result.error = (
            f"{commands[0][0]} isn't on PATH, and tack was installed with it. To upgrade by "
            f"hand: {by_hand(install)}"
        )
        return result
    result.action, result.after = "planned", None
    return result


def run(install: Install, planned: UpgradeResult, *, stdout: int | None = None) -> UpgradeResult:
    """Do what `plan` planned for `install`. The commands run in NEUTRAL, never in
    the user's folder, whose files they could import. They have the foreground
    and the terminal's stdin, so sudo and confirmation prompts work; `stdout`
    is a file descriptor for their output (the CLI gives stderr's with --json).

    It is "upgraded" only when the installed tack then says a newer version: an
    installer can succeed having done nothing, as uv does for a pinned install.

    Ctrl-C is the installer's to act on: tack waits for it to end, starts no
    further command, and still asks which version is installed now."""
    result = UpgradeResult("failed", planned.commands, planned.before, None, planned.latest)
    result.via = install.via
    env = {**os.environ, "PWD": NEUTRAL, **install.env}
    with ctrl_c_noted() as pressed:
        for argv in planned.commands:
            if pressed:
                result.error = f"interrupted before {shlex.join(argv)}"
                break
            try:
                proc = subprocess.run(argv, stdout=stdout, env=env, cwd=NEUTRAL, check=False)
            except OSError as e:
                result.error = f"couldn't run {shlex.join(argv)}: {e.strerror or e}"
                break
            if proc.returncode != 0:
                result.error = (
                    f"{shlex.join(argv)} was interrupted"
                    if pressed
                    else f"{shlex.join(argv)} exited with status {proc.returncode}"
                )
                break
        interrupted = bool(result.error and pressed)
        result.after = _installed_version(install.ask)
    if interrupted:
        now = f"tack {result.after} is" if result.after else "no tack that says its version is"
        result.error += f"; {now} installed now"
    if result.error:
        return result
    before = result.before or ""
    finished = f"{shlex.join(planned.commands[-1])} finished, but"
    if result.after is None:
        result.error = f"{finished} the installed tack doesn't say its version"
    elif not is_newer(result.after, before):
        result.error = (
            f"{finished} tack is still {result.after}, not {result.latest}: "
            "the install may be pinned to a version"
        )
    else:
        result.action = "upgraded"
    return result


@contextmanager
def ctrl_c_noted() -> Generator[list[int]]:
    """Ctrl-C reaches every program in the terminal's foreground, tack too. Within
    this it only adds to the list, so that tack outlives the installer. A program
    started meanwhile still gets Ctrl-C as usual: exec resets a handler. Where
    tack was told to ignore Ctrl-C, or outside the main thread, which gets no
    signals, nothing changes."""
    pressed: list[int] = []
    before = signal.getsignal(signal.SIGINT)
    if before is signal.SIG_IGN or threading.current_thread() is not threading.main_thread():
        yield pressed
        return
    signal.signal(signal.SIGINT, lambda number, _: pressed.append(number))
    try:
        yield pressed
    finally:
        signal.signal(signal.SIGINT, before or signal.SIG_DFL)


def forget_typing() -> None:
    """Drop what was typed while an installer ran: meant for it, or for nothing,
    it would act in the TUI that comes back."""
    with suppress(OSError, ValueError, AttributeError, termios.error):
        termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)


def restart_command(install: Install, started: Sequence[str], after: str | None) -> list[str]:
    """What starts the installed tack, now at version `after`, once it has replaced
    this one, which `started` runs. By that same command when it leads to the
    installed tack: the plugin's keeper is known by it (design.md *Plugin
    ownership*). The path can be gone, or still be an old copy's, such as a keg
    Homebrew hasn't cleaned up."""
    # -P: not a `tack` folder in the current directory, where it starts.
    same = [started[0], "-P", *started[1:]] if len(started) > 1 else list(started)
    if after is not None and _installed_version((*same, "--version")) == after:
        return same
    return list(install.ask[:-1])


def _installed_version(ask: tuple[str, ...]) -> str | None:
    """The version of the tack that is installed now, or None when it can't say.
    It is asked out of Ctrl-C's reach: pressing it again mustn't lose the answer."""
    try:
        out = subprocess.run(
            ask,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=VERSION_TIMEOUT_S,
            cwd=NEUTRAL,
            check=True,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"\d+\.\d+\S*", out)
    return m.group(0) if m else None
