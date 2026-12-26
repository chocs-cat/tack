"""The command that fixes a finding (design.md *`doctor` checks*, `command`).

A finding has one only when running it as it is, from any directory, makes the
finding go away (DEC-41). For a global finding that is `tack sync`, unless
`sync` would hold the source it depends on: then it is what brings that source
back, or nothing, with what to do by hand.
"""

from __future__ import annotations

import shlex
from functools import cached_property
from pathlib import Path

from tack import config, deploy, sources
from tack.config import Config, ConfigError, LockEntry, Source
from tack.doctor.findings import Command
from tack.text import tilde


def command(cfg: Config, *args: object) -> Command:
    """`tack args...`, with the `--config` this run was given, made absolute."""
    where = ("--config", str(cfg.paths.config_dir)) if cfg.explicit else ()
    return ("tack", *map(str, args), *where)


def shown(cfg: Config, *args: object) -> str:
    """A command for a message to name."""
    return f"`{shlex.join(command(cfg, *args))}`"


class Remedies:
    """What brings what a source deploys up to date. Each answer is a command
    and "", or None and what has to be done by hand first. A source's checkout
    is read only when a finding asks about it, and once."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.sync = command(cfg, "sync")
        self._sources = {s.name: s for s in cfg.sources}
        self._known: dict[str, tuple[Command | None, str]] = {}

    @cached_property
    def _lock(self) -> dict[str, LockEntry] | None:
        try:
            return config.load_lock(self.cfg.paths)
        except ConfigError:
            return None

    def source(self, name: str) -> tuple[Command | None, str]:
        """For something the source has: `sync`, unless it would hold it."""
        if name not in self._known:
            self._known[name] = self._source(self._sources[name])
        return self._known[name]

    def _source(self, src: Source) -> tuple[Command | None, str]:
        if self._lock is None:
            return None, f"{tilde(self.cfg.paths.lockfile)} can't be read; restore it first"
        if src.git is None:
            if sources.present(src, self.cfg.paths):
                return self.sync, ""
            return None, f"source {src.name!r} isn't there; put it back, or remove it"
        if why := sources.held_back(sources.root(src, self.cfg.paths)):
            return None, why
        entry = self._lock.get(src.name)
        if entry is not None and not entry.matches(src):
            return command(self.cfg, "update", src.name), ""
        return self.sync, ""

    def lacking(self, name: str, by_hand: str) -> tuple[Command | None, str]:
        """For something the source doesn't have as it is now: only bringing
        its checkout to its pin, when it isn't there, can help."""
        src = self._sources[name]
        if src.git is not None and self._lock is not None:
            entry = self._lock.get(name)
            at_pin = (
                entry is not None
                and entry.matches(src)
                and sources.head(sources.root(src, self.cfg.paths)) == entry.commit
            )
            if not at_pin:
                return self.source(name)
        return None, by_hand

    def leftover(self, *names: str) -> tuple[Command | None, str]:
        """For something `sync` removes, unless it holds one of these sources."""
        for name in names:
            if name in self._sources and (fix := self.source(name))[0] != self.sync:
                return fix
        return self.sync, ""

    def leftover_link(self, target: Path) -> tuple[Command | None, str]:
        """For a link tack no longer wants: `sync` leaves one into a source it
        holds."""
        paths = self.cfg.paths
        into = [s.name for s in self.cfg.sources if deploy.within(target, sources.root(s, paths))]
        return self.leftover(*into)


def explain(message: str, by_hand: str) -> str:
    return f"{message}; {by_hand}" if by_hand else message
