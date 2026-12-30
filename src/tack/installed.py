"""Which agents this machine has (design.md *Installed agents*, DEC-47).

What names no harness goes to the installed ones; one that isn't is passed
over: nothing is created there, and nothing is reported. Naming a harness
requires it, installed or not.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from tack import config
from tack.config import Config, Harness


def installed_harnesses(cfg: Config) -> tuple[str, ...]:
    """The harnesses that are installed, in the manifest's order. One the
    manifest defines always is."""
    return tuple(name for name, h in cfg.harnesses.items() if _installed(h))


def seen_harnesses(cfg: Config) -> tuple[str, ...]:
    """The harnesses to show: those installed, and those the manifest names."""
    named = {h for s in cfg.sources for h in s.harnesses or ()}
    for s in cfg.sources:
        named.update(h for e in (*(s.skills or ()), *(s.plugins or ())) for h in e.harnesses or ())
    here = installed_harnesses(cfg)
    return tuple(h for h in cfg.harnesses if h in here or h in named)


def _installed(h: Harness) -> bool:
    if h.name not in config.BUILTIN_HARNESSES:
        return True
    if shutil.which(config.HARNESS_CLIS[h.name]) is not None:
        return True
    return _holds_more(config.expand(config.HARNESS_FOLDERS[h.name]), h.skills_dir)


def _holds_more(folder: Path, skills_dir: Path) -> bool:
    """Whether an agent's folder holds anything but its skills directory,
    which tack makes itself where the harness is named."""
    try:
        entries = [Path(e) for e in os.scandir(folder)]
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True  # it is there, and can't be read
    return any(
        e != skills_dir and not (e in skills_dir.parents and not _holds_more(e, skills_dir))
        for e in entries
    )
