"""The automatic path (design.md *Offering, switching and refreshing*): what
the TUI at start, and a command run interactively, do to tack's own plugin
and nothing else.

`due` says which of the three applies, from files alone: no agent runs to
find out. `switch`, `install`, `refresh` and `never` then do it. None of them
raises: a failure is one line in the `Report`, and the next run tries again.
None of them syncs another source or auto-commits.
"""

from __future__ import annotations

import copy
import json
import os
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from tack import agents, config, deploy, edit, plugins, sources, sync
from tack.config import Config, Source
from tack.installed import installed_harnesses
from tack.sync import Problem, Result
from tack.text import tilde

# tack's repository on GitHub, by its https and ssh URLs (DEC-35).
_REPOSITORY = re.compile(
    r"(https://github\.com/|ssh://git@github\.com/|git@github\.com:)chocs-cat/tack(\.git)?/?",
    re.IGNORECASE,
)
ASK_EVERY = timedelta(days=1)
# When tack last offered its plugin, beside the ownership record.
ASKED = "offered.json"

Due = Literal["switch", "refresh", "offer"]


@dataclass(frozen=True)
class Report:
    """What to tell the user: a line about what was done, or why it wasn't."""

    notice: str | None = None
    failure: str | None = None


def due(cfg: Config) -> Due | None:
    if (old := _switchable(cfg)) is not None:
        # With none of its agents here there is nothing to switch to yet.
        return "switch" if _installed(cfg, old) else None
    if _shipped(cfg) is not None:
        return "refresh" if _refresh(cfg) is not None else None
    return "offer" if _can_offer(cfg) else None


def switch(cfg: Config) -> Report:
    """Replace a git source that is tack's repository with the shipped source."""
    return _guarded("couldn't switch to tack's own plugin", lambda: _switch(cfg))


def install(cfg: Config) -> Report:
    """The offer's yes: deploy the plugin, then write its entry."""
    return _guarded("couldn't install tack's plugin", lambda: _install(cfg))


def never(cfg: Config) -> Report:
    """The offer's "don't ask again"."""

    def run() -> Report:
        result = edit.settings(cfg, {edit.OFFER: False})
        _raise(result)
        return Report("tack won't offer its plugin again (plugin.offer is false)")

    return _guarded("couldn't save plugin.offer", run)


def refresh(cfg: Config) -> Report:
    """Bring the copy of tack's plugin, and each agent's, up to what this tack
    carries."""

    def run() -> Report:
        found = _refresh(cfg)
        if found is not None:
            _raise(sync.own_plugin(cfg, *found))
        return Report()

    return _guarded("couldn't update tack's plugin", run)


def asked_lately(cfg: Config, now: datetime) -> bool:
    """Whether the offer was made within the last day; no if unreadable."""
    try:
        data = json.loads((cfg.paths.state_dir / ASKED).read_text(encoding="utf-8"))
        since = now - datetime.fromisoformat(data["offered"])
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return timedelta(0) <= since < ASK_EVERY


def record_asked(cfg: Config, now: datetime) -> None:
    """Best effort: a file that can't be written only means asking again."""
    try:
        text = json.dumps({"offered": now.astimezone(UTC).isoformat()})
        config.write_atomic(cfg.paths.state_dir / ASKED, text + "\n")
    except OSError:
        pass


class _Failed(Exception):
    pass


def _guarded(what: str, run: Callable[[], Report]) -> Report:
    try:
        return run()
    except Exception as e:  # whatever it is, the command goes on
        why = " ".join(str(e).split()) or type(e).__name__
        return Report(failure=f"{what}: {why}")


def _raise(result: Result) -> None:
    if result.problems:
        raise _Failed("; ".join(_said(p) for p in result.problems))


def _said(p: Problem) -> str:
    return f"{p.harness}: {p.message}" if p.harness else p.message


def _shipped(cfg: Config) -> Source | None:
    return next((s for s in cfg.sources if s.shipped), None)


def _targets(cfg: Config, src: Source) -> tuple[str, ...]:
    return src.harnesses or tuple(cfg.harnesses)


def _reaches(cfg: Config, src: Source) -> set[str]:
    """The agents the source deploys to here, and those it names."""
    named = (h for e in (*(src.skills or ()), *(src.plugins or ())) for h in e.harnesses or ())
    return {*(src.harnesses or installed_harnesses(cfg)), *named}


def _installed(cfg: Config, src: Source) -> list[str]:
    """The agents the source targets that take plugins and are on PATH."""
    return [h for h in config.PLUGIN_HARNESSES if h in _targets(cfg, src) and agents.available(h)]


def _switchable(cfg: Config) -> Source | None:
    if _shipped(cfg) is not None:
        return None
    return next(
        (
            s
            for s in cfg.sources
            if s.git is not None
            and _REPOSITORY.fullmatch(s.git)
            # A harness that takes no plugins would lose the skills, and so
            # would Antigravity's app and IDE where there is no `agy`.
            and (reaches := _reaches(cfg, s)) <= set(config.PLUGIN_HARNESSES)
            and (config.ANTIGRAVITY not in reaches or agents.available(config.ANTIGRAVITY))
        ),
        None,
    )


def _can_offer(cfg: Config) -> bool:
    name = config.SHIPPED_PLUGIN
    if not cfg.plugin_offer or not any(agents.available(h) for h in config.PLUGIN_HARNESSES):
        return False
    if any(s.name == name for s in cfg.sources):
        return False
    skills = any(s.name == name for st in deploy.plan(cfg).sources for s in st.selected)
    return not skills and not any(
        sel.name == name for st in plugins.plan(cfg).sources for sel in st.selected
    )


def _refresh(cfg: Config) -> tuple[str, list[str]] | None:
    """What a refresh has to do: the shipped source's name and the harnesses
    whose agent must run (none when only tack's copy is stale); None when all
    is current, or another tack keeps the plugin."""
    src = _shipped(cfg)
    assert src is not None
    harnesses = _installed(cfg, src)
    if not harnesses:
        return None
    record = deploy.load_record(cfg.paths)
    if deploy.kept_by_another(record.keeper):
        return None
    digest = plugins.files_hash(sources.SHIPPED)
    if isinstance(digest, plugins.Unreadable):
        raise _Failed(digest.reason)
    visit: list[str] = []
    for h in harnesses:
        install = record.plugins.get(h, {}).get(config.SHIPPED_PLUGIN)
        # Claude Code loads tack's copy in place; the others keep their own.
        if install is None or (h != "claude-code" and install.hash != digest):
            visit.append(h)
    copy_ = cfg.paths.marketplace_dir / "plugins" / config.SHIPPED_PLUGIN
    if not visit and plugins.copy_hash(copy_) == digest:
        return None
    return src.name, visit


def _manifest(cfg: Config) -> tuple[Path, str, dict[str, Any]]:
    """The manifest's file, text and parsed TOML, refusing one tack couldn't
    write, so that nothing is installed for an entry that can't follow."""
    file = cfg.manifest or cfg.paths.manifest
    text = _read(file)
    config.check_writable(file)
    return file, text, tomllib.loads(text)


def _read(file: Path) -> str:
    """The file's text; empty if there is none."""
    try:
        return file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def _unchanged(file: Path, text: str) -> None:
    """Installing takes a while: an edit saved meanwhile is not written over."""
    if _read(file) != text:
        raise _Failed(f"{tilde(file)} changed while the plugin was being installed")


def _deploy(cfg: Config, name: str) -> None:
    """Install the plugin for the source `name`, which `cfg` has and the
    manifest doesn't yet."""
    src = next(s for s in cfg.sources if s.name == name)
    harnesses = _installed(cfg, src)
    if not harnesses:
        raise _Failed("none of the agents it targets is installed")
    _raise(sync.own_plugin(cfg, name, harnesses))


def _install(cfg: Config) -> Report:
    name = config.SHIPPED_PLUGIN
    file, text, data = _manifest(cfg)
    fields: dict[str, Any] = {"name": name, "shipped": True}
    expected = copy.deepcopy(data)
    expected.setdefault("source", []).append(fields)
    new_text = edit.checked(edit.append_source(text, edit.table(fields)), expected, file)
    new_cfg = config.parse(expected, file, cfg.paths)
    _deploy(new_cfg, name)
    _unchanged(file, text)
    result = Result(False)
    edit.write(new_cfg, file, new_text, result)
    _raise(result)
    return Report(f"installed tack's plugin, as source {name!r} in {tilde(file)}")


def _switch(cfg: Config) -> Report:
    file, text, data = _manifest(cfg)
    cfg = config.parse(data, file, cfg.paths)  # as the file is now
    old = _switchable(cfg)
    if old is None:
        return Report()
    index = cfg.sources.index(old)
    expected = copy.deepcopy(data)
    was = expected["source"][index]
    expected["source"][index] = {
        "name": old.name,
        "shipped": True,
        **({"harnesses": was["harnesses"]} if "harnesses" in was else {}),
    }
    new_text = edit.checked(edit.ship_source(text, index), expected, file)
    new_cfg = config.parse(expected, file, cfg.paths)
    lockfile = cfg.paths.lockfile
    config.check_writable(lockfile)
    lock_text = _read(lockfile)
    config.load_lock(cfg.paths)  # one that doesn't load fails here
    deploy.load_record(cfg.paths)  # and so does the record

    _deploy(new_cfg, old.name)
    _unchanged(file, text)
    _unchanged(lockfile, lock_text)

    result = Result(False)
    edit.write(new_cfg, file, new_text, result)
    lock = config.load_lock(cfg.paths)
    if lock.pop(old.name, None) is not None:
        config.save_lock(cfg.paths, lock)
        if error := config.run_after_save(new_cfg, cfg.paths.lockfile):
            result.problems.append(Problem("after-save", error))
    checkout = sources.root(old, cfg.paths)
    record = deploy.load_record(cfg.paths)
    _unlink(cfg, checkout, record, result)
    deploy.save_record(cfg.paths, record)
    edit.delete_source_data(cfg.paths, old.name, result)
    said = f"source {old.name!r} is now tack's own plugin, from this tack, in place of {old.git}"
    if result.problems:
        return Report(said, "; ".join(_said(p) for p in result.problems))
    return Report(said)


def _unlink(cfg: Config, checkout: Path, record: deploy.Record, result: Result) -> None:
    """Remove tack's links into `checkout` from every harness."""
    for h in cfg.harnesses.values():
        try:
            entries = sorted(os.scandir(h.skills_dir), key=lambda e: e.name)
        except OSError:
            continue
        for e in entries:
            entry = Path(e.path)
            if h.ignores(e.name) or not deploy.is_owned(entry, cfg, record):
                continue
            if not deploy.within(deploy.link_target(entry), checkout):
                continue
            try:
                entry.unlink()
            except OSError as err:
                result.problems.append(Problem("error", f"{tilde(entry)}: {err.strerror}"))
            else:
                record.links.pop(str(entry), None)
