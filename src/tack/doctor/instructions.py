"""Instruction-file checks: whether every harness ends up reading the same
instructions, globally and in each project."""

from __future__ import annotations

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


def imports(file: Path) -> list[Path]:
    """The files `file` imports with `@path`, resolved but not necessarily existing.

    `~` is the home directory and a relative path is relative to the
    importing file.
    """
    try:
        text = file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    return [_resolve(token, file.parent) for _, token in import_tokens(text)]


def includes(file: Path) -> list[Path]:
    """The files `file` includes as Antigravity does, with `@[label](path)`,
    resolved as `imports` resolves them."""
    text = _text(file) or ""
    return [_resolve(token, file.parent) for _, token in _tokens(text, _INCLUDE)]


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
    target = dst.resolve()
    if src.resolve() == target:
        return True
    seen = {src.resolve()}
    frontier = [src]
    for _ in range(MAX_DEPTH):
        nxt: list[Path] = []
        for f in frontier:
            for imp in follow(f):
                r = imp.resolve()
                if r == target:
                    return True
                if r not in seen and r.is_file():
                    seen.add(r)
                    nxt.append(r)
        frontier = nxt
    return False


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

    def follows(self, file: Path) -> list[Path]:
        """The files `file` brings in where this harness reads it."""
        found = imports(file) if self.h.imports else []
        return found + (includes(file) if self.h.name == ANTIGRAVITY else [])

    def agrees(self, other: _Reader) -> bool:
        """Whether a file of one is, brings in, or says the same as one of the
        other's; two that both read nothing agree as well."""
        if not self.files or not other.files:
            return not self.files and not other.files
        return any(self._match(a, other, b) for a in self.files for b in other.files)

    def _match(self, a: Path, other: _Reader, b: Path) -> bool:
        if a.resolve() == b.resolve() or (_text(a) or "").strip() == (_text(b) or "").strip():
            # The same words are the same instructions, unless they bring in a file
            # for one and not for the other: Claude Code's `@path` is only a
            # reference to Antigravity.
            if ANTIGRAVITY not in (self.h.name, other.h.name):
                return True
            return self._brings(a) == other._brings(b)
        return reads(a, b, self.follows) or reads(b, a, other.follows)

    def _brings(self, file: Path) -> set[Path]:
        return {f.resolve() for f in self.follows(file) if f.is_file()}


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
    groups: list[list[_Reader]] = []
    for r in readers:
        met = [g for g in groups if any(r.agrees(o) for o in g)]
        groups = [g for g in groups if g not in met]
        groups.append([*(o for g in met for o in g), r])
    order = {r.h.name: n for n, r in enumerate(readers)}
    groups = [sorted(g, key=lambda r: order[r.h.name]) for g in groups]
    spoken = [g for g in groups if g[0].files]
    if not spoken:
        return
    main = min(spoken, key=lambda g: (-len(g), order[g[0].h.name]))
    for r in readers:
        if r not in main:
            yield _split(r, main, order)


def _split(r: _Reader, main: list[_Reader], order: dict[str, int]) -> Finding:
    """`r` is out of step with the harnesses in `main`."""
    theirs = main[0]
    if not any(_text(f) is not None for f in r.h.instructions):
        first = r.h.instructions[0]
        how = "include it as `@[label](path)`" if r.h.name == ANTIGRAVITY else "import it"
        return Finding(
            "instructions-split",
            "warn",
            f"{r.h.name} gets none of the instructions in {_named(theirs)}: "
            f"{tilde(first)} doesn't exist; make it a link to that file, or {how}",
            path=first,
            harness=r.h.name,
            area="instructions",
        )
    if len(main) > 1:  # the others agree, so this is the one to change
        names = " and ".join(o.h.name for o in main)
        return Finding(
            "instructions-split",
            "warn",
            f"{r.h.name} gets different instructions from {names}: {_named(r)} and "
            f"{_named(theirs)} differ, and neither imports the other; make one import or link "
            f"to the other{_how(r)}",
            path=_first(r),
            harness=r.h.name,
            area="instructions",
        )
    a, b = sorted((r, theirs), key=lambda x: order[x.h.name])
    return Finding(
        "instructions-split",
        "warn",
        f"{a.h.name} and {b.h.name} get different instructions: {_named(a)} and "
        f"{_named(b)} differ, and neither imports the other; make one import or link "
        f"to the other{_how(a, b)}",
        path=_first(a),
        area="instructions",
    )


def _how(*readers: _Reader) -> str:
    if not any(r.h.name == ANTIGRAVITY for r in readers):
        return ""
    return f" ({ANTIGRAVITY} includes a file with `@[label](path)`, not `@path`)"


def _first(r: _Reader) -> Path:
    """The file to name: one that says something, else one that is there."""
    there = (f for f in r.h.instructions if _text(f) is not None)
    return r.files[0] if r.files else next(there)


def _named(r: _Reader) -> str:
    return ", ".join(map(tilde, r.files or (_first(r),)))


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
