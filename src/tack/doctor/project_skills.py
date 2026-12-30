"""Project skill-directory checks: every harness sees the project's skills, from
one copy.

The durable layout keeps skills in `.agents/skills` (which Codex and Antigravity
read) and makes `.claude/skills` a symlink to it.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

from tack.config import Config
from tack.doctor.commands import command
from tack.doctor.findings import Finding
from tack.text import plural

CODEX_UNREAD = ".codex/skills"  # a plausible guess no agent reads


def _skills(d: Path) -> dict[str, os.DirEntry[str]]:
    try:
        entries = list(os.scandir(d))
    except OSError:
        return {}
    return {e.name: e for e in entries if not e.name.startswith(".") and e.is_dir()}


def _same_dir(a: Path, b: Path) -> bool:
    return a.is_dir() and b.is_dir() and a.resolve() == b.resolve()


def check(cfg: Config, project: Path) -> Iterator[Finding]:
    claude_dir = project / cfg.harnesses["claude-code"].project_skills_dir
    agents_dir = project / cfg.harnesses["codex"].project_skills_dir
    codex_dir = project / CODEX_UNREAD
    claude_rel = cfg.harnesses["claude-code"].project_skills_dir
    agents_rel = cfg.harnesses["codex"].project_skills_dir
    others = cfg.also_reading("project_skills_dir")

    def found(fid: str, message: str, path: Path, *, error: bool) -> Finding:
        severity = "error" if error else "warn"
        return Finding(
            fid,
            severity,
            message,
            path=path,
            project=project,
            fix="skills-dir",
            area="skills",
            command=command(cfg, "fix", project, "skills-dir"),
        )

    def unseen(agent: str, names: list[str], where: str) -> str:
        return f"{agent} can't see {plural(len(names), 'skill')} in {where}: {', '.join(names)}"

    codex_skills = _skills(codex_dir)
    if codex_skills and not _same_dir(codex_dir, agents_dir):
        yield found(
            "codex-skills-dir",
            unseen(others, sorted(codex_skills), f"{CODEX_UNREAD}, which no agent reads"),
            codex_dir,
            error=True,
        )

    if _same_dir(claude_dir, agents_dir):
        return
    claude_skills, agents_skills = _skills(claude_dir), _skills(agents_dir)
    if only := sorted(set(claude_skills) - set(agents_skills)):
        yield found(
            "claude-only-skills",
            unseen(others, only, f"{claude_rel} that {agents_rel} doesn't have"),
            claude_dir,
            error=True,
        )
    if only := sorted(set(agents_skills) - set(claude_skills)):
        yield found(
            "codex-only-skills",
            unseen("Claude Code", only, f"{agents_rel} that {claude_rel} doesn't have"),
            agents_dir,
            error=True,
        )
    copies = sorted(
        n for n, e in claude_skills.items() if n in agents_skills and not e.is_symlink()
    )
    if copies and not claude_dir.is_symlink() and not agents_dir.is_symlink():
        yield found(
            "duplicate-skill-copies",
            f"there are two copies of {plural(len(copies), 'skill')}, Claude Code's in "
            f"{claude_rel} and {others}'s in {agents_rel}, which will drift: {', '.join(copies)}",
            claude_dir,
            error=False,
        )
