"""Finding the projects to audit (design.md *`doctor` checks*, *Per project*):
the repository the current directory is in, the git repositories under the
configured roots, and which of them are clones of someone else's project.

Directories compare by what they are, not by how their paths are spelled: git
gives a repository's real path, while a root or an excluded path may reach it
through a symlink, or in another case."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from urllib.parse import urlsplit

from tack import git
from tack.config import Config
from tack.doctor.commands import shown
from tack.text import tilde

PRUNE = frozenset({"node_modules"})

# scp-like remotes: `git@github.com:owner/repo.git`, `host:owner/repo`
_SCP = re.compile(r"(?:[^@/\s]+@)?[\w.-]+:(?!//)(?P<path>\S+)")


def url_owner(url: str) -> str | None:
    """The owner a remote URL names (`<host>/<owner>/<repo>`), or None for a
    local path or a URL without one."""
    if m := _SCP.fullmatch(url):
        path = m.group("path")
    else:
        parts = urlsplit(url)
        if parts.scheme in ("", "file") or not parts.netloc:
            return None
        path = parts.path
    segments = [s for s in path.split("/") if s]
    return segments[0] if len(segments) >= 2 else None


def is_clone(repo: Path, owners: Iterable[str]) -> bool:
    """Whether `repo`'s origin belongs to someone other than `owners`. With no
    owners configured, nothing is a clone."""
    mine = {o.lower() for o in owners}
    if not mine:
        return False
    r = git.run(repo, "remote", "get-url", "origin")
    owner = url_owner(r.stdout.strip()) if r.returncode == 0 else None
    return owner is not None and owner.lower() not in mine


def is_repo(path: Path) -> bool:
    return (path / ".git").exists()  # a file in worktrees and submodules


def discover(starts: Iterable[Path], exclude: Iterable[Path] = ()) -> list[Path]:
    """Every repository at or below `starts`, not descending into a repository,
    a hidden directory, `node_modules`, or an excluded path."""
    return _once(_walk(starts, _identities(exclude)))


def _walk(starts: Iterable[Path], excluded: set[Identity]) -> Iterator[Path]:
    def walk(d: Path) -> Iterator[Path]:
        if is_repo(d):
            yield d
            return
        try:
            entries = sorted(os.scandir(d), key=lambda e: e.name)
        except OSError:
            return
        for e in entries:
            if e.name.startswith(".") or e.name in PRUNE:
                continue
            if e.is_dir(follow_symlinks=False) and not (
                excluded and _identity(Path(e.path)) in excluded
            ):
                yield from walk(Path(e.path))

    for start in starts:
        if start.is_dir() and (is_repo(start) or not _within(start, excluded)):
            yield from walk(Path(os.path.normpath(start)))


def covered(cfg: Config, paths: Sequence[Path] = ()) -> tuple[list[Path], list[Path]]:
    """The projects tack covers, and the clones it skips, each repository once:
    the current one and those under the roots (DEC-38), or those `paths` name
    or hold instead. A path naming a repository covers it even if it is
    excluded or a clone."""
    if paths:
        found, named = discover(paths, cfg.exclude), _identities(paths)
    else:
        excluded, here = _identities(cfg.exclude), current()
        found = [
            repo
            for repo in _once([*discover(cfg.roots, cfg.exclude), *([here] if here else [])])
            if not _within(repo, excluded)
        ]
        named = set()
    projects: list[Path] = []
    clones: list[Path] = []
    for repo in found:
        theirs = _identity(repo) not in named and is_clone(repo, cfg.owners)
        (clones if theirs else projects).append(repo)
    return projects, clones


def uncovered(cfg: Config, paths: Sequence[Path] = ()) -> tuple[str, str]:
    """Why `covered` finds no project and no clone, and what to do about it. An
    exclusion is why wherever it leaves out a repository that is there
    (DEC-42)."""
    under = ", ".join(map(tilde, paths or cfg.roots))
    left_out = any(True for _ in _walk(paths or cfg.roots, set()))
    if paths:
        if left_out:
            why = f"projects.exclude leaves out every git repository under {under}"
            return why, "name a repository itself to check it"
        return f"no git repository under {under}", "name one, or a folder that holds some"

    name = f"{shown(cfg, 'config', 'set', 'projects.roots', 'DIR')} names a folder that holds "
    name += "your projects"
    take_off = shown(cfg, "config", "set", "projects.exclude", "--remove", "DIR")
    take_off += " takes a folder off that list"
    here = current() is not None  # and it isn't covered, so it is excluded
    if left_out:
        return f"projects.exclude leaves out every git repository under {under}", take_off
    if cfg.roots:
        why = f"no git repository under {under}"
        if here:
            return f"{why}, and projects.exclude leaves out the one you are in", take_off
        return why, name
    if here:
        why = "projects.exclude leaves out the repository you are in"
        return f"{why}, and projects.roots isn't set", f"{take_off}, and {name}"
    return "this directory isn't in a git repository, and projects.roots isn't set", name


def current() -> Path | None:
    """The repository the current directory is in, if any."""
    try:
        return git.toplevel(Path.cwd())
    except OSError:  # the directory is gone
        return None


Identity = tuple[int, int]


def _identity(path: Path) -> Identity | None:
    """What directory `path` is, however it is spelled; None if it isn't there."""
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_dev, st.st_ino


def _identities(paths: Iterable[Path]) -> set[Identity]:
    return {i for p in paths if (i := _identity(p)) is not None}


def _within(path: Path, dirs: set[Identity]) -> bool:
    """Whether `path` is one of `dirs` or inside one, as written or resolved."""
    if not dirs:
        return False
    spelled = (Path(os.path.normpath(path)), path.resolve())
    return any(_identity(d) in dirs for p in spelled for d in (p, *p.parents))


def _once(repos: Iterable[Path]) -> list[Path]:
    """Each repository once, by the first path that reaches it."""
    once: dict[Identity | Path, Path] = {}
    for repo in repos:
        once.setdefault(_identity(repo) or repo, repo)
    return list(once.values())
