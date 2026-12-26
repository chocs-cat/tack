"""`tack doctor`: a read-only audit of the harnesses and the projects.

Each check group is a module yielding Findings; `run` collects them.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from tack.config import Config
from tack.doctor import hooks, instructions, plugins, project_plugins, project_skills, skills
from tack.doctor.findings import SEVERITIES, Finding, Severity
from tack.doctor.projects import covered
from tack.plugins import Plan
from tack.status import Inventories

__all__ = ["Finding", "Project", "Projects", "Report", "check_project", "check_projects", "run"]


@dataclass
class Project:
    path: Path
    findings: list[Finding]


@dataclass
class Projects:
    """The projects tack covers, with their findings, and the clones skipped."""

    projects: list[Project]
    clones: list[Path] = field(default_factory=list)


@dataclass
class Report:
    manifest: Path | None
    projects: list[Path]
    findings: list[Finding]
    clones: list[Path] = field(default_factory=list)  # found but skipped

    def count(self, severity: Severity) -> int:
        return sum(f.severity == severity for f in self.findings)

    @property
    def counts(self) -> dict[str, int]:
        return {s: self.count(s) for s in SEVERITIES}

    @property
    def failed(self) -> bool:
        """Errors and warnings fail the run; info alone doesn't."""
        return any(f.severity != "info" for f in self.findings)


def run(
    cfg: Config,
    paths: Sequence[Path] = (),
    *,
    global_checks: bool = True,
    project_checks: bool = True,
    inventories: Inventories | None = None,
    plugin_plan: Plan | None = None,
) -> Report:
    """Audit. `paths`, when given, replaces the projects tack covers
    (`projects.covered`). `inventories`, when
    given, is every agent's inventory, already read (the TUI shares one
    reading with `status`), and `plugin_plan` is `plugins.plan(cfg)`, already
    made (the TUI shares one with `status` too)."""
    findings: list[Finding] = []
    if global_checks:
        findings += skills.check(cfg)
        findings += plugins.check(cfg, inventories, plugin_plan)
        findings += instructions.check_global(cfg)
        findings += hooks.check_global(cfg)
    audited = check_projects(cfg, paths) if project_checks else Projects([])
    for project in audited.projects:
        findings += project.findings
    return Report(cfg.manifest, [p.path for p in audited.projects], findings, audited.clones)


def check_projects(cfg: Config, paths: Sequence[Path] = ()) -> Projects:
    """The per-project checks alone, which `status` shows too."""
    projects, clones = covered(cfg, paths)
    return Projects([Project(p, check_project(cfg, p)) for p in projects], clones)


def check_project(cfg: Config, project: Path) -> list[Finding]:
    """The per-project findings for one project."""
    return [
        *instructions.check_project(cfg, project),
        *project_skills.check(cfg, project),
        *hooks.check_project(cfg, project),
        *project_plugins.check(cfg, project),
    ]
