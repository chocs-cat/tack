"""Noticing tack's new releases (DEC-36, design.md *Upgrading tack*): one look a
day for each install, shared by the TUI and the command line, and what it found.

Nothing waits for a look. The tack that finds one due notes the time and starts
it in a process of its own, detached from the terminal and from the user's
folder. Whoever reads the kept version next shows it: the TUI once the process
has ended, or the next command.

It is all kept beside the ownership record, in a folder for each install. A file
that is missing, damaged or can't be written only means that nothing is said."""

from __future__ import annotations

import fcntl
import hashlib
import os
import secrets
import signal
import subprocess
import sys
import time
from pathlib import Path

from tack import __version__, selfupgrade
from tack.config import Paths
from tack.selfupgrade import NEUTRAL, Install

EVERY_S = 24 * 3600
GIVE_UP_S = 60  # a look that hangs ends then
LATEST = "latest"  # the newest version a look, or an upgrade, found
LOOKED, SAID = "looked", "said"  # when tack last looked, and when a command last said it
_UNUSABLE = (OSError, ValueError, RuntimeError)  # the last: there is no home directory


def folder(install: Install) -> Path:
    """Where `install`'s files are, whichever version of it asks."""
    name = hashlib.sha256(f"{install.via} {install.place}".encode()).hexdigest()[:16]
    return Paths.from_env().state_dir / "releases" / name


def _read(install: Install, name: str) -> str:
    try:
        return (folder(install) / name).read_text(encoding="utf-8").strip()
    except _UNUSABLE:
        return ""


def _write(install: Install, name: str, text: str) -> bool:
    """Replace a file whole; whether that worked. The temporary name is this
    writer's own: a look and a command can write at once."""
    try:
        file = folder(install) / name
        tmp = file.with_name(f".{name}.{secrets.token_hex(4)}.tmp")
        file.parent.mkdir(parents=True, exist_ok=True)
        try:
            tmp.write_text(f"{text}\n", encoding="utf-8")
            tmp.replace(file)
        finally:
            tmp.unlink(missing_ok=True)
    except _UNUSABLE:
        return False
    return True


# --- once a day -------------------------------------------------------------------


def _now() -> float:
    return time.time()


def _due(install: Install, what: str) -> bool:
    try:
        last = float(_read(install, what))
    except ValueError:
        return True
    return not 0 <= _now() - last < EVERY_S


def _claim(install: Install, what: str) -> bool:
    """Take the day's turn at `what`. False when it is taken, by another tack
    this moment too, or can't be noted: it would come back at every command."""
    if not _due(install, what):
        return False
    try:
        where = folder(install)
        where.mkdir(parents=True, exist_ok=True)
        with (where / "lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return _due(install, what) and _write(install, what, str(_now()))
    except _UNUSABLE:
        return False


# --- what was found ---------------------------------------------------------------


def news(install: Install) -> str | None:
    """The release newer than this tack that an earlier look found, if any."""
    found = _read(install, LATEST)
    if install.via is None or len(found) > 50 or not selfupgrade.is_final(found):
        return None  # the length: Python won't read a number of any size
    return found if selfupgrade.is_newer(found, __version__) else None


def line(install: Install) -> str | None:
    """What a command says about it, once a day."""
    found = news(install)
    if found is None or not _claim(install, SAID):
        return None
    return f"version {found} is out (this is {__version__}); `tack upgrade` installs it"


def keep(install: Install, latest: str | None) -> None:
    """Keep what an upgrade found, which counts as the day's look. None, when it
    couldn't tell, changes nothing."""
    if install.via is not None and latest and _write(install, LATEST, latest):
        _write(install, LOOKED, str(_now()))


# --- the look ---------------------------------------------------------------------


def look_if_due(install: Install) -> subprocess.Popen[bytes] | None:
    """Start the day's look, if there is one to make, without waiting for it."""
    if install.via is None or not _claim(install, LOOKED):
        return None
    return start_look()


def start_look() -> subprocess.Popen[bytes] | None:
    """Run `main` in a process of its own, which outlives this one, says nothing
    and imports nothing from the user's folder."""
    try:
        # A relative directory is relative to the user's folder, which it leaves.
        env = {**os.environ, "PWD": NEUTRAL, "TACK_STATE": str(Paths.from_env().state_dir)}
        return subprocess.Popen(
            [sys.executable, "-P", "-c", "from tack import notice; notice.main()"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=NEUTRAL,
            env=env,
            start_new_session=True,
        )
    except _UNUSABLE:
        return None


def main() -> None:
    """The process `start_look` starts. The alarm ends it, whatever hangs."""
    signal.alarm(GIVE_UP_S)
    look()


def look() -> None:
    """Look for the newest release the install this runs from can get, and keep
    it. A failed look leaves what an earlier one found."""
    install = selfupgrade.detect()
    if install.via is None:
        return
    try:
        found = selfupgrade.latest(install)
    except selfupgrade.LookupFailed:
        return
    _write(install, LATEST, found)
