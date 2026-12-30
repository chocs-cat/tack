"""Instruction-file checks: whether every harness ends up reading the same
instructions, globally and in each project."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from tack import git
from tack.config import ANTIGRAVITY, Config, Harness
from tack.doctor.commands import command
from tack.doctor.findings import Finding, Severity
from tack.installed import installed_harnesses
from tack.text import tilde

LOCAL_MD = "CLAUDE.local.md"  # Claude Code's personal, uncommitted instructions
MAX_DEPTH = 5  # Claude Code follows imports this many hops deep

_FENCE = re.compile(r"\s*(```|~~~)")
_CODE_SPAN = re.compile(r"(`+).*?\1")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_IMPORT = re.compile(r"(?:^|(?<=\s))@(\S+)")
_INCLUDE = re.compile(r"@\[[^\]]*\]\(([^()\s]+)\)")  # Antigravity's


def imports(file: Path, base: Path | None = None) -> list[Path]:
    """The files `file` imports with `@path`, resolved but not necessarily existing.

    `~` is the home directory and a relative path is relative to the
    importing file, or to `base`.
    """
    try:
        text = file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    return [_resolve(token, base or file.parent) for _, token in import_tokens(text)]


def includes(file: Path, base: Path | None = None) -> list[Path]:
    """The files `file` includes as Antigravity does, with `@[label](path)`,
    resolved as `imports` resolves them."""
    text = _text(file) or ""
    return [_resolve(token, base or file.parent) for _, token in _tokens(text, _INCLUDE)]


def import_tokens(text: str) -> list[tuple[int, str]]:
    """Each `@path` import in `text`, with its line number (from 1).

    Claude Code's rules: a token at the start of a line or after whitespace,
    outside code blocks, code spans and HTML comments.
    """
    return _tokens(text, _IMPORT)


def _tokens(text: str, pattern: re.Pattern[str]) -> list[tuple[int, str]]:
    """What `pattern` captures in `text` outside code and comments, by line."""
    # Blank out comments rather than removing them, so line numbers hold.
    text = _COMMENT.sub(lambda m: "\n" * m.group().count("\n"), text)
    out: list[tuple[int, str]] = []
    in_fence = False
    for n, line in enumerate(text.splitlines(), 1):
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        out.extend((n, m.group(1)) for m in pattern.finditer(_CODE_SPAN.sub("", line)))
    return out


def _resolve(token: str, base: Path) -> Path:
    def path(t: str) -> Path:
        try:
            return base / Path(t).expanduser()
        except RuntimeError:  # ~someone who isn't a user: a path that isn't there
            return base / t

    # "see @AGENTS.md." -- punctuation after a path isn't part of it.
    p, trimmed = path(token), path(token.rstrip(".,;:!?)"))
    return trimmed if not p.exists() and trimmed.exists() else p


def reads(src: Path, dst: Path, follow: Callable[[Path], list[Path]] = imports) -> bool:
    """Whether reading `src` also reads `dst`: they are the same file (one is a
    symlink to the other) or `src` imports `dst`, directly or transitively.
    `follow` gives the files one brings in, Claude Code's imports by default."""
    if not src.is_file() or not dst.is_file():
        return False
    target = _real(dst)
    return _real(src) == target or target in _brought(src, follow)


def _real(file: Path) -> Path:
    """`file` with every link followed. Links in a circle stay as they are, where
    `Path.resolve` may raise."""
    return Path(os.path.realpath(file))


def _is(file: Path, place: Path) -> bool:
    """Whether reading `file` reads what is at `place`, itself perhaps a link."""
    at = _real(place.parent) / place.name
    return at in (_real(file.parent) / file.name, _real(file))


def _brought(
    src: Path, follow: Callable[[Path], list[Path]], without: Path | None = None
) -> set[Path]:
    """Every file `src` brings in, directly or transitively, resolved, but for what
    comes by way of `without`."""
    seen = {_real(src)}
    frontier = [src]
    for _ in range(MAX_DEPTH):
        nxt: list[Path] = []
        for f in frontier:
            for imp in follow(f):
                r = _real(imp)
                if without and _is(imp, without):
                    continue
                if r not in seen and r.is_file():
                    seen.add(r)
                    nxt.append(r)
        frontier = nxt
    return seen - {_real(src)}


def _text(file: Path) -> str | None:
    try:
        return file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


@dataclass(frozen=True)
class _Reader:
    """An installed harness, and which of its instructions files say something."""

    h: Harness
    files: tuple[Path, ...]

    def follows(self, file: Path, base: Path | None = None) -> list[Path]:
        """The files `file` brings in where this harness reads it."""
        found = imports(file, base) if self.h.imports else []
        return found + (includes(file, base) if self.h.name == ANTIGRAVITY else [])

    @property
    def syntax(self) -> str | None:
        """How a file of this harness brings in another, if it can."""
        if self.h.name == ANTIGRAVITY:
            return "`@[label](path)`"
        return "`@path`" if self.h.imports else None

    @property
    def first(self) -> Path:
        """The file to name: one that says something, else one that is there,
        else the one to create."""
        there = (f for f in self.h.instructions if _text(f) is not None)
        return self.files[0] if self.files else next(there, self.h.instructions[0])

    def brings(self, file: Path, without: Path | None = None) -> set[Path]:
        return _brought(file, self.follows, without)

    def reach(self, without: Path | None = None) -> set[Path]:
        """Every file this harness gets, or would with `without` gone."""
        files = [f for f in self.files if not (without and _is(f, without))]
        return {_real(f) for f in files}.union(*(self.brings(f, without) for f in files))

    def through_link(self, file: Path) -> set[Path]:
        """What `file` would bring in with this harness's first file a link to it:
        its relative paths then start from the link."""
        found = {_real(f) for f in self.follows(file, self.first.parent) if f.is_file()}
        found |= set().union(*(self.brings(f, self.first) for f in found))
        return found - {_real(file)}

    def linked(self, file: Path) -> set[Path]:
        """What it would get with its first file replaced by a link to `file`."""
        return self.reach(self.first) | {_real(file)} | self.through_link(file)

    def agrees(self, other: _Reader, empty: bool = False) -> bool:
        """Whether a file of one is, brings in, or says the same as one of the
        other's; two that both read nothing agree as well. With `empty`, bringing in
        the other's empty file is enough."""
        if not self.files or not other.files:
            return (not self.files and not other.files) or (
                empty
                and (
                    reads(self.first, other.first, self.follows)
                    or reads(other.first, self.first, other.follows)
                )
            )
        return any(not any(self.lost(x, other, y)) for x, y in self.ties(other))

    def ties(self, other: _Reader) -> Iterator[tuple[Path, Path]]:
        """What the two have in common: a file each reads, or two that say the
        same, as this one reads it and as the other does."""
        for a in self.files:
            for b in other.files:
                if _real(a) == _real(b) or (_text(a) or "").strip() == (_text(b) or "").strip():
                    yield a, b
                    continue
                if reads(a, b, self.follows):
                    yield b, b
                if reads(b, a, other.follows):
                    yield a, a

    def lost(self, x: Path, other: _Reader, y: Path) -> tuple[set[Path], set[Path]]:
        """What the same words bring in for one of the two only: for `other`, from
        `y`, and for this one, from `x`.

        Claude Code's `@path` is only a reference to Antigravity, and Antigravity's
        `@[label](path)` is one to the others. Without Antigravity, the same words
        are the same instructions.
        """
        if ANTIGRAVITY not in (self.h.name, other.h.name):
            return set(), set()
        return other.brings(y) - self.reach(), self.brings(x) - other.reach()


def check_global(cfg: Config) -> Iterator[Finding]:
    """`instructions-split`, once per harness out of step with the others.

    Being in step is transitive: Claude Code's file can import Codex's, and
    Antigravity's be a copy of it, though those two never match each other.
    The harnesses fall into groups that agree, and the largest that reads
    anything (the first, of equals) is what the others are held against.
    """
    readers = [
        _Reader(h, tuple(f for f in h.instructions if (_text(f) or "").strip()))
        for h in (cfg.harnesses[name] for name in installed_harnesses(cfg))
    ]
    # Antigravity would be in step with an empty file through it, and miss the rest.
    empty = all(r.h.name != ANTIGRAVITY for r in readers)
    groups: list[list[_Reader]] = []
    for r in readers:
        met = [g for g in groups if any(r.agrees(o, empty) for o in g)]
        groups = [g for g in groups if g not in met]
        groups.append([*(o for g in met for o in g), r])
    order = {r.h.name: n for n, r in enumerate(readers)}
    groups = [sorted(g, key=lambda r: order[r.h.name]) for g in groups]
    spoken = [g for g in groups if any(r.files for r in g)]
    if not spoken:
        return
    main = min(spoken, key=lambda g: (-len(g), order[g[0].h.name]))
    for r in readers:
        if r not in main:
            yield _split(r, main, order)


def _split(r: _Reader, main: list[_Reader], order: dict[str, int]) -> Finding:
    """`r` is out of step with the harnesses in `main`."""
    theirs = next(o for o in main if o.files)
    missing = not any(_text(f) is not None for f in r.h.instructions)
    alone = not missing and len(main) == 1  # nothing tells which of the two is wrong
    a, b = sorted((r, theirs), key=lambda x: order[x.h.name])
    path = a.first if alone else r.first

    change: _Change | None = None
    if ANTIGRAVITY in (r.h.name, *(o.h.name for o in main)):
        change = _change(r, main)
        if alone and r.files:  # an agent whose files are empty has nothing to give back
            back, lack = _change(theirs, [r]), _lack(r, main)
            if lack:  # the one that lacks a file is the one to change
                change = change if lack[0] is r else back
            elif change.cost == back.cost == 0 and len(r.files) == len(theirs.files) == 1:
                either = "make one import or link to the other"
                if fixed := next((x for x in (a, b) if not x.syntax), None):
                    o = b if fixed is a else a
                    either = (
                        f"make one a link to the other, or {_verb(o)} {tilde(fixed.first)} "
                        f"in {tilde(o.first)} as {o.syntax}"
                    )
                elif ANTIGRAVITY in (a.h.name, b.h.name):
                    either += f" ({ANTIGRAVITY} includes a file with `@[label](path)`, not `@path`)"
                change = _Change(0, change.file, either)
            elif back.cost < change.cost:
                change = back
        file, how = tilde(change.file), change.how
    else:
        file, how = _named(theirs), "make one import or link to the other"
        if missing:
            how = "make it a link to that file, or import it"

    if missing:
        message = (
            f"{r.h.name} gets none of the instructions in {file}: "
            f"{tilde(r.first)} doesn't exist; {how}"
        )
    elif alone:
        why = _why(a, [b], _named(b))
        message = f"{a.h.name} and {b.h.name} get different instructions: {why}; {how}"
    else:  # the others agree, so this is the one to change
        names = " and ".join(o.h.name for o in main)
        why = _why(
            r, main, file if change is None or change.file not in r.files else _named(theirs)
        )
        message = f"{r.h.name} gets different instructions from {names}: {why}; {how}"
    return Finding(
        "instructions-split",
        "warn",
        message,
        path=path,
        harness=None if alone else r.h.name,
        area="instructions",
    )


@dataclass(frozen=True)
class _Change:
    """A way to put a harness in step with others."""

    cost: int  # 0: a link or an include; 1: an include only; 2: several; 3: moving text
    file: Path  # the file of theirs it is about
    how: str


def _change(r: _Reader, main: list[_Reader]) -> _Change:
    """The least that puts `r` in step with `main`, all of which agree.

    A link, or a new file, takes the place of `r.first`, so what that one brings in
    no longer counts; an include is added to it.
    """
    first, linked = r.first, r.first.is_symlink()
    it = tilde(first) if _text(first) is not None else "it"
    # Not a file that brings in the one to change: the two would go in a circle.
    usable = [(o, f) for o in main for f in o.files if _real(first) not in o.brings(f)]

    def works(
        o: _Reader, f: Path, gets: set[Path], brings: set[Path], without: Path | None = None
    ) -> bool:
        """Whether `r` and `o` agree on `f` once `r` gets the files `gets`, of which
        `f` brings in `brings`."""
        if ANTIGRAVITY not in (r.h.name, o.h.name):  # as in `_Reader.lost`
            return True
        return o.brings(f, without) <= gets and brings <= o.reach(without)

    for o, f in usable:
        if _real(f) == _real(first) or not works(o, f, r.linked(f), r.through_link(f), first):
            continue
        how = f"make {it} a link to {tilde(f) if it != 'it' else 'that file'}"
        if linked:  # an include would be written to the file it links to
            how += " instead" if it != "it" else ""
        elif r.syntax:
            how += f", or {_verb(r)} it as {r.syntax}"
        return _Change(0, f, how)
    for o, f in usable:
        if not r.syntax or linked or _real(f) == _real(first):
            continue
        if works(o, f, r.reach() | {_real(f)} | r.brings(f), r.brings(f)):
            return _Change(1, f, f"{_verb(r)} {tilde(f)} in {it} as {r.syntax}")
    for o, f in usable:
        brought = o.brings(f)
        gets = r.reach(first) | {_real(f)} | r.brings(f, first) | brought
        if (
            not r.syntax
            or (_real(f) == _real(first) and not linked)
            or not works(o, f, gets, r.brings(f, first), first)
        ):
            continue
        files = ", ".join(map(tilde, (f, *sorted(brought))))
        start = f"replace the link {it} with" if linked and it != "it" else f"make {it}"
        return _Change(
            2,
            f,
            f"{start} a file that {_verb(r)}s each of these as {r.syntax}, as {r.h.name} "
            f"doesn't follow {o.syntax}: {files}",
        )
    return _move(r, main)


def _move(r: _Reader, main: list[_Reader]) -> _Change:
    """Put the text not every agent gets in one file, the one most of them read."""
    everyone = [*main, r]
    file = max(
        (f for x in everyone for f in x.files),
        key=lambda f: (sum(_real(f) in x.reach() for x in everyone), not f.is_symlink()),
    )
    without = [x for x in everyone if _real(file) not in x.reach()]
    gets = [x.linked(file) if x in without else x.reach() for x in everyone]
    # From where each reads it too: a relative path starts from the link.
    places = [(x, f) for x in everyone for f in (file, *x.files) if _real(f) == _real(file)]
    brought = set().union(*(x.brings(f) for x, f in places))
    lost = sorted(brought - set.intersection(*gets))
    steps = []
    if lost:
        files = ", ".join(map(tilde, lost))
        steps.append(
            f"put the text of {files} in {tilde(file)} itself, "
            "as not every agent follows what it says"
        )
    steps += [f"make {tilde(x.first)} a link to {'it' if lost else tilde(file)}" for x in without]
    return _Change(3, file, ", and ".join(steps))


def _verb(r: _Reader) -> str:
    return "include" if r.h.name == ANTIGRAVITY else "import"


def _lack(r: _Reader, main: list[_Reader]) -> tuple[_Reader, set[Path], Path] | None:
    """Where `r` and one of `main` have the same words, but not all they bring in:
    who goes without, which files, and the file that brings them in."""
    for o in main:
        for x, y in r.ties(o):
            for who, lost, file in zip((r, o), r.lost(x, o, y), (y, x), strict=True):
                if lost:
                    return who, lost, file
    return None


def _why(r: _Reader, main: list[_Reader], theirs: str) -> str:
    """How `r`, which has a file, is out of step with `main`."""
    if lack := _lack(r, main):
        who, lost, file = lack
        files = ", ".join(map(tilde, sorted(lost)))
        return f"{who.h.name} doesn't get {files}, which {tilde(file)} brings in"
    return f"{_named(r)} and {theirs} differ, and neither imports the other"


def _named(r: _Reader) -> str:
    return ", ".join(map(tilde, r.files or (r.first,)))


def check_project(cfg: Config, project: Path) -> Iterator[Finding]:
    claude, codex = cfg.harnesses["claude-code"], cfg.harnesses["codex"]
    claude_md = project / claude.project_instructions
    agents_md = project / codex.project_instructions
    local_md = project / LOCAL_MD
    c_name, a_name = claude.project_instructions, codex.project_instructions
    others = cfg.also_reading("project_instructions")
    get = "get" if " and " in others else "gets"

    def found(
        fid: str, severity: Severity, message: str, path: Path, fix: str | None = None
    ) -> Finding:
        return Finding(
            fid,
            severity,
            message,
            path=path,
            project=project,
            fix=fix,
            area="instructions",
            command=command(cfg, "fix", project, fix) if fix else None,
        )

    if (_text(claude_md) or "").strip() and not agents_md.exists():
        yield found(
            "agents-md-missing",
            "error",
            f"{others} {get} no instructions: {c_name} has some, but there is no {a_name}",
            claude_md,
            "agents-md",
        )
    if claude_md.exists() and agents_md.exists() and not reads(claude_md, agents_md):
        yield found(
            "claude-md-no-import",
            "warn",
            f"Claude Code doesn't read {a_name}: {c_name} doesn't import it, so the two will drift",
            claude_md,
            "agents-md",
        )
    if claude_md.exists() and agents_md.exists():
        tracked = git.tracked(project, c_name, a_name)
        if len(tracked) == 1:
            untracked = a_name if c_name in tracked else c_name
            yield found(
                "instructions-untracked",
                "warn",
                f"nobody else gets {untracked}: {next(iter(tracked))} is committed but "
                f"{untracked} isn't; commit it",
                project / untracked,
            )
    if (
        local_md.exists()
        and agents_md.exists()
        and not reads(local_md, agents_md)
        and not reads(claude_md, agents_md)
    ):
        yield found(
            "local-md-suppresses-agents",
            "error",
            f"Claude Code doesn't read {a_name}: {LOCAL_MD} takes its place, and nothing "
            f"imports {a_name}",
            local_md,
            "agents-md",
        )
