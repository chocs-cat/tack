"""The `agents-md` fix: `AGENTS.md` is a project's instructions, and `CLAUDE.md`
imports it.

With no `AGENTS.md`, `CLAUDE.md` moves there; or `GEMINI.md`, when that is the only
file that says anything (DEC-50). With both, `CLAUDE.md` gains the
import and loses every paragraph `AGENTS.md` has word for word; the rest is
Claude Code's alone. A `CLAUDE.local.md` beside `AGENTS.md` with no `CLAUDE.md`
gets a `CLAUDE.md` that is just the import. Then a `@AGENTS.md` line in
`CLAUDE.local.md` is redundant, and goes.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from tack.config import Config
from tack.doctor.instructions import (
    COMMENT,
    GEMINI_MD,
    LOCAL_MD,
    ProjectFiles,
    import_paths,
    import_tokens,
    include_tokens,
    paragraphs,
    reads,
    resolve,
)
from tack.scaffold.writer import Refusal, Writer

# An agent named in prose, not in a path like `.claude/skills` or `CLAUDE.md`.
_AGENT = re.compile(r"(?<![\w./-])(Claude|Codex|Antigravity)(?![\w-])")
_GEMINI = re.compile(r"(?<![\w./-])Gemini(?![\w-])")


def fix(cfg: Config, w: Writer, source: str | None) -> None:
    claude = cfg.harnesses["claude-code"].project_instructions
    agents = cfg.harnesses["codex"].project_instructions
    claude_md, agents_md = w.project / claude, w.project / agents
    others = cfg.also_reading("project_instructions")
    need = "need" if " and " in others else "needs"
    token = os.path.relpath(agents_md, claude_md.parent)
    line = f"@{token}\n"

    files = ProjectFiles.of(cfg, w.project)
    from_gemini = files.gemini_alone()
    if from_gemini:
        _move_gemini(w, files, line, others)
    elif not agents_md.exists():
        text = _read(w, claude)
        w.move(claude, agents)
        w.write(claude, line)
        _note_moved(w, files, text, others, claude_md)
    elif not claude_md.exists():
        w.write(claude, line)
    elif not reads(claude_md, agents_md) and files.links_to(claude_md, w.project / GEMINI_MD):
        # Written through the link, this would be GEMINI.md's text (DEC-50).
        shared = {_key(p) for _, p in paragraphs(_read(w, agents))}
        copied = all(_key(p) in shared for _, p in paragraphs(_read(w, GEMINI_MD)))
        gemini = os.path.relpath(w.project / GEMINI_MD, claude_md.parent)
        w.write(claude, line if copied else f"{line}@{gemini}\n", unlink=True)
    elif not reads(claude_md, agents_md):
        shared = {_key(p) for _, p in paragraphs(_read(w, agents))}
        kept = [p for _, p in paragraphs(_read(w, claude)) if _key(p) not in shared]
        w.write(claude, line + "".join("\n" + p for p in kept))
        n = 3  # the import, then a blank line
        for p in kept:
            end = n + p.count("\n") - 1
            where = f"{n}" if end == n else f"{n}-{end}"
            w.note(
                f"{claude}:{where} is for Claude Code only; move what {others} {need} to {agents}"
            )
            n = end + 2

    local = w.project / LOCAL_MD
    text = w.read(LOCAL_MD)
    if text is None or any(files.links_to(local, f) for f in (claude_md, agents_md)):
        return  # a link to one of them has no line of its own to lose
    gone = {os.path.relpath(agents_md, local.parent), *([GEMINI_MD] if from_gemini else [])}
    gone |= {f"./{g}" for g in gone}
    imports = {n for n, t in import_tokens(text) if t in gone}
    lines = text.splitlines(keepends=True)
    drop = {n for n in imports if lines[n - 1].strip().lstrip("@") in gone}
    if drop:
        w.write(LOCAL_MD, "".join(li for n, li in enumerate(lines, 1) if n not in drop))


def _move_gemini(w: Writer, files: ProjectFiles, line: str, others: str) -> None:
    """Move the only instructions there are to `AGENTS.md`, and import that in
    `CLAUDE.md`. Either name, and `CLAUDE.local.md`, can be a link that leads
    nowhere, or to the file that moves: nothing is written through one."""
    claude, agents = (os.path.relpath(f, w.project) for f in (files.claude_md, files.agents_md))
    text, had = _read(w, GEMINI_MD), w.read(claude) or ""
    linked = files.claude_md.is_symlink()
    tokens = [] if linked else import_paths(had, files.claude_md)
    imported = files.links_to(files.claude_md, files.agents_md) or (
        bool(tokens) and all(files.names(t, files.agents_md) for t in tokens)
    )
    if files.agents_md.is_symlink():
        w.remove(agents)
    if files.links_to(files.local_md, w.project / GEMINI_MD):
        w.remove(LOCAL_MD)
    w.move(GEMINI_MD, agents)
    if not imported:
        comments = [] if linked else COMMENT.findall(had)
        w.write(claude, line + "".join(f"\n{c}\n" for c in comments), unlink=True)
    _note_moved(w, files, text, others, w.project / GEMINI_MD)


def _note_moved(w: Writer, files: ProjectFiles, text: str, others: str, src: Path) -> None:
    """What to look at in the text moved from `src` to `AGENTS.md`: a line that names
    one agent, and what it brings in for one alone."""
    agents = os.path.relpath(files.agents_md, w.project)
    from_gemini = src.name == GEMINI_MD
    for n, text_line in enumerate(text.splitlines(), 1):
        if _AGENT.search(text_line) or (from_gemini and _GEMINI.search(text_line)):
            w.note(f"{agents}:{n} names one agent: {text_line.strip()}")
    dont = "don't" if " and " in others else "doesn't"
    # The files that make way for AGENTS.md are read as it, or not at all.
    same = (files.agents_md, src, *([files.claude_md] if from_gemini else []))
    included = [
        (n, token)
        for n, token in include_tokens(text)
        if (file := resolve(token, src.parent)).is_file() and not files.names(file, *same)
    ]
    for n, token in import_tokens(text):
        if token.startswith("[") and (from_gemini or n in dict(included)):
            continue  # an include, which only looks like an import
        if not (from_gemini and files.names(resolve(token, src.parent), *same)):
            w.note(f"{agents}:{n} imports {token}, which {others} {dont} follow")
    for n, token in included:
        w.note(f"{agents}:{n} includes {token}, which Claude Code and Codex don't follow")


def _key(paragraph: str) -> str:
    return paragraph.strip()


def _read(w: Writer, rel: str) -> str:
    text = w.read(rel)
    if text is None:
        raise Refusal(f"can't read {rel} as UTF-8 text")
    return text
