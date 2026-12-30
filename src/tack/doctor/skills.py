"""Global skill checks: what is in each harness skills directory against the
manifest's plan, and the health of the sources the skills come from."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from tack import commit, deploy, sources
from tack.config import ANTIGRAVITY, Config, Harness, Source
from tack.deploy import Plan, Record, Selected, State
from tack.doctor.commands import Remedies, explain, shown
from tack.doctor.findings import Command, Finding
from tack.installed import seen_harnesses
from tack.text import tilde


def check(cfg: Config) -> Iterator[Finding]:
    plan = deploy.plan(cfg)
    remedies = Remedies(cfg)
    record = deploy.load_record(cfg.paths)
    yield from _deployments(cfg, plan, record, remedies)
    yield from _shared(cfg, plan, record)
    yield from _sources(cfg, plan, remedies)
    for name, (harnesses, srcs) in plan.collisions.items():
        yield Finding(
            "name-collision",
            "error",
            f"skill {name!r} is selected from sources {', '.join(srcs)} for "
            f"{', '.join(harnesses)}; tack deploys none of them -- deselect all but one",
            path=cfg.manifest,
            area="skills",
            about=tuple((src, name) for src in srcs),
        )
    for state in plan.sources:
        for sel in state.selected:
            if sel.path.is_dir() and (problem := skill_problem(sel.path)):
                message = explain(
                    f"agents may not load skill {sel.name!r}: {problem}",
                    _corrected(state.source),
                )
                yield Finding(
                    "bad-skill",
                    "warn",
                    message,
                    path=sel.path,
                    area="skills",
                    about=((state.source.name, sel.name),),
                )
        if state.present and state.source.path is not None:
            uncommitted, unpushed = sources.edits(state.source, cfg.paths)
            parts = []
            if uncommitted:
                parts.append(f"uncommitted edits to {', '.join(uncommitted)}")
            if unpushed:
                parts.append(f"unpushed commits touching {', '.join(unpushed)}")
            if parts:
                settled = commit.settles(state.source, cfg.paths)
                verbs = [v for v, names in (("commit", uncommitted), ("push", unpushed)) if names]
                by_hand = "" if settled else f"{' and '.join(verbs)} them when they are ready"
                yield Finding(
                    "dirty-source",
                    "info",
                    explain(f"source {state.source.name!r} has {'; '.join(parts)}", by_hand),
                    path=state.root,
                    area="sources",
                    command=remedies.sync if settled else None,
                )


def _corrected(src: Source) -> str:
    """What to do about a bad skill: only its source can correct it, and tack
    owns a git source's checkout."""
    if src.shipped:
        return "it comes with tack, so reinstall or upgrade tack"
    off = "take it out of the source's skills in the manifest"
    if src.git is not None:
        return f"it has to be corrected upstream; until then, you can {off}"
    return f"correct it in source {src.name!r}, or {off}"


def _deployments(cfg: Config, plan: Plan, record: Record, remedies: Remedies) -> Iterator[Finding]:
    visible = seen_harnesses(cfg)
    for h in cfg.harnesses.values():
        want = plan.links[h.name]
        collided = {n for n, (hs, _) in plan.collisions.items() if h.name in hs}
        try:
            entries = sorted(os.scandir(h.skills_dir), key=lambda e: e.name)
        except OSError:
            entries = []
        names = [e.name for e in entries if not h.ignores(e.name)]
        for name in names:
            path = h.skills_dir / name
            if name not in want and _left(cfg, plan, h, path, record, seen=h.name in visible):
                continue
            entry = _Entry(cfg, h, path, want.get(name), name in collided)
            if found := entry.finding(record, remedies):
                yield found
        for name in sorted(set(want) - set(names)):
            sel = want[name]
            command, by_hand = _deploys(sel, remedies)
            if h.ignores(name):  # as `sync` refuses it
                command = None
                by_hand = (
                    f"it is in {h.name}'s ignore list: take it out of the list, or stop "
                    "deploying it there"
                )
            yield Finding(
                "not-synced",
                "warn",
                explain(
                    f"{h.name} can't see skill {name!r}, which the manifest deploys from "
                    f"{sel.source.name} ({tilde(sel.path)}): it isn't linked there",
                    by_hand,
                ),
                path=h.skills_dir / name,
                harness=h.name,
                area="skills",
                command=command,
                about=((sel.source.name, name),),
            )


def _shared(cfg: Config, plan: Plan, record: Record) -> Iterator[Finding]:
    for state in plan.sources:
        for sel in state.selected:
            if not deploy.shared(sel, cfg, plan, record):
                continue
            yield Finding(
                "shared-skill",
                "info",
                f"{ANTIGRAVITY} loads skill {sel.name!r} too, which the manifest deploys to codex "
                f"and not to it: it also reads {tilde(cfg.harnesses['codex'].skills_dir)}, and "
                f"tack can't keep the skill out; if it is meant to have it, add {ANTIGRAVITY} to "
                "its `harnesses`",
                path=cfg.harnesses["codex"].skills_dir / sel.name,
                harness=ANTIGRAVITY,
                area="skills",
                about=((sel.source.name, sel.name),),
            )


def _left(cfg: Config, plan: Plan, h: Harness, path: Path, record: Record, *, seen: bool) -> bool:
    """Whether an entry the manifest doesn't want there is none of the user's
    concern, in a harness that isn't installed: a link tack leaves until its
    skill is deselected, or, where the manifest doesn't name the harness
    either, something tack doesn't own."""
    if plan.passes_over(h.name, path.name):
        return True
    if deploy.state(path, None, cfg, record) != "owned":
        return not seen
    return plan.unknown(h.name, deploy.link_target(path))


def _deploys(sel: Selected, remedies: Remedies) -> tuple[Command | None, str]:
    """What links a selected skill."""
    if sel.path.is_dir():
        return remedies.source(sel.source.name)
    return remedies.lacking(sel.source.name, f"source {sel.source.name!r} doesn't have it")


@dataclass(frozen=True)
class _Entry:
    """One entry in a harness skills dir; `sel` is what the manifest deploys
    under that name, and `collided` whether two sources do."""

    cfg: Config
    h: Harness
    path: Path
    sel: Selected | None
    collided: bool

    def finding(self, record: Record, remedies: Remedies) -> Finding | None:
        link = self.path.is_symlink()
        gone = link and not self.path.exists()
        st = deploy.state(self.path, self.sel, self.cfg, record)
        if st == "ok" and not gone:
            return None
        if link:
            what = f"a link to {tilde(deploy.link_target(self.path))}"
        else:
            what = f"a real {'directory' if self.path.is_dir() else 'file'}"
        command, by_hand = self._fix(st, gone, remedies)
        name, h = self.path.name, self.h.name
        if gone:
            fid = "dangling-link"
            message = f"{h} can't load skill {name!r}: it is {what}, which is gone"
        elif st == "foreign":
            fid = "unmanaged-skill"
            message = f"{h} has skill {name!r} from outside tack ({what})"
        elif self.sel is None:
            fid = "not-synced"
            message = (
                f"{h} still has skill {name!r} ({what}), which the manifest no longer deploys there"
            )
        else:
            fid = "not-synced"
            message = (
                f"{h} has another skill {name!r} ({what}) than the one the manifest deploys "
                f"from {self.sel.source.name} ({tilde(self.sel.path)})"
            )
        return Finding(
            fid,
            "error" if gone else "warn",
            explain(message, by_hand),
            path=self.path,
            harness=h,
            area="skills",
            command=command,
            about=((self.sel.source.name, name),) if self.sel is not None else (),
        )

    def _fix(self, st: State, gone: bool, remedies: Remedies) -> tuple[Command | None, str]:
        """What makes the finding go away, as `sync` treats an entry in this state."""
        if self.sel is not None:
            if st == "conflict":
                adopt = shown(self.cfg, "sync", "--adopt")
                return None, f"{adopt} replaces it, moving a real directory aside"
            return _deploys(self.sel, remedies)
        if st == "foreign":
            if gone:
                return None, "remove the link"
            return None, (
                f"move it into a source, or add it to [harness.{self.h.name}] ignore to keep it"
            )
        if self.collided:
            return None, "deselect it from all sources but one"
        return remedies.leftover_link(deploy.link_target(self.path))


def _sources(cfg: Config, plan: Plan, remedies: Remedies) -> Iterator[Finding]:
    for state in plan.sources:
        src = state.source
        if not state.present:
            skills_dir = sources.skills_dir(src, cfg.paths)
            if src.git is not None and not state.root.exists():
                why = "is not checked out yet"
                command, by_hand = remedies.source(src.name)
            else:
                command, by_hand = remedies.lacking(src.name, "put it back, or remove the source")
                if not state.root.is_dir():  # a file there too, as `text.source_note` says (#43)
                    why = f"has no directory at {tilde(state.root)}"
                else:
                    why = f"has no skills directory at {tilde(skills_dir)}"
            yield Finding(
                "not-synced",
                "warn",
                explain(f"source {src.name!r} {why}, so tack can't deploy from it", by_hand),
                path=state.root,
                area="sources",
                command=command,
            )
        for name in state.missing:
            command, by_hand = remedies.lacking(
                src.name, "take it out of the source's skills in the manifest"
            )
            yield Finding(
                "not-synced",
                "warn",
                explain(
                    f"the manifest selects {name!r} from {src.name!r}, which has no such skill",
                    by_hand,
                ),
                path=sources.skills_dir(src, cfg.paths) / name,
                area="skills",
                command=command,
            )


# --- SKILL.md -------------------------------------------------------------------

_KEY = re.compile(r"([A-Za-z0-9_-]+)\s*:(.*)$")
_BLOCK = re.compile(r"[|>][+-]?\d*")


def skill_problem(skill: Path) -> str | None:
    """What is wrong with a skill directory's SKILL.md, if anything."""
    md = skill / "SKILL.md"
    try:
        text = md.read_text(encoding="utf-8")
    except FileNotFoundError:
        return "no SKILL.md"
    except (OSError, UnicodeDecodeError) as e:
        return f"SKILL.md can't be read: {e}"
    meta = frontmatter(text)
    if meta is None:
        return "SKILL.md has no frontmatter"
    if not meta.get("description"):
        return "SKILL.md frontmatter has no description"
    name = meta.get("name")
    if name and name != skill.name:
        return f"SKILL.md names the skill {name!r}, but its directory is {skill.name!r}"
    return None


def frontmatter(text: str) -> dict[str, str] | None:
    """The top-level keys of a `---`-fenced YAML header, as strings.

    Only as much YAML as SKILL.md headers use: `key: value`, quoted values, and
    block scalars (`key: >`) whose indented lines follow.
    """
    lines = text.lstrip("﻿").splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    try:
        end = next(i for i, line in enumerate(lines[1:], 1) if line.strip() == "---")
    except StopIteration:
        return None
    meta: dict[str, str] = {}
    key = None
    for line in lines[1:end]:
        m = _KEY.match(line)
        if m and not line[:1].isspace():
            key, value = m.group(1), m.group(2).strip()
            if _BLOCK.fullmatch(value):
                value = ""
            elif len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            meta[key] = value
        elif key and line[:1].isspace() and line.strip():
            meta[key] = f"{meta[key]} {line.strip()}".strip()
    return meta
