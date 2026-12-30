"""Hook checks: a hook registered for one harness should be registered, the
same way, for every harness.

Every hook file has the same shape once parsed -- Claude Code's
`settings.json` and Codex's `hooks.json` under a `hooks` key, Codex's
`config.toml` in `[[hooks.<Event>]]` tables:
`{event: [{matcher, hooks: [{type, command, ...}]}]}`. Antigravity's has a
shape of its own (`read_antigravity`), and is only compared by which scripts it
runs (DEC-49).

Counterparts are found by *signature*: the command with every path reduced
to its file name, so the same script installed under each harness's own
directory still pairs up. Counterparts then compare as `tack fix`'s hooks fix
writes them: `args` folded into the command, the project directory however
it is named, and `apply_patch` as the `Edit|Write` it stands for.
"""

from __future__ import annotations

import json
import re
import shlex
import tomllib
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from tack.config import ANTIGRAVITY, Config
from tack.doctor.commands import command, explain, shown
from tack.doctor.findings import Finding
from tack.installed import installed_harnesses
from tack.text import tilde


class HookFileError(Exception):
    pass


# How each harness's hooks can name the project directory.
PROJECT_DIR = re.compile(r"\$\{CLAUDE_PROJECT_DIR\}|\$CLAUDE_PROJECT_DIR\b")
GIT_TOPLEVEL = "$(git rev-parse --show-toplevel)"
# Codex's edit tool, and the Claude Code tools its matcher aliases stand for.
APPLY_PATCH, EDIT_TOOLS = "apply_patch", ("Edit", "Write")


@dataclass(frozen=True)
class Hook:
    event: str
    matcher: str
    command: str  # the command with its args, or a description of a non-command hook
    file: Path
    spec: dict[str, Any] = field(default_factory=dict, compare=False, hash=False, repr=False)

    @property
    def signature(self) -> str:
        try:
            tokens = shlex.split(self.command)
        except ValueError:
            return self.command
        return " ".join(PurePosixPath(t).name if "/" in t else t for t in tokens)

    @property
    def normalized(self) -> str:
        """The command as it compares with its counterparts."""
        try:
            tokens = shlex.split(self.command)
        except ValueError:
            return self.command
        project = [PROJECT_DIR.sub("$PROJECT", t).replace(GIT_TOPLEVEL, "$PROJECT") for t in tokens]
        return shlex.join(project)

    @property
    def alternatives(self) -> frozenset[str]:
        alts = {a.strip() for a in self.matcher.split("|")} - {""}
        if APPLY_PATCH in alts:
            alts = (alts - {APPLY_PATCH}) | set(EDIT_TOOLS)
        return frozenset({"*"} if not alts or "*" in alts else alts)


def parse(file: Path) -> Any:
    """A hook or settings file parsed, as TOML for a `.toml` file and JSON
    otherwise; None if it doesn't exist. The project plugin check reads its
    files with this too, so the two agree on what can't be parsed."""
    try:
        text = file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as e:
        raise HookFileError(str(e)) from e
    try:
        return tomllib.loads(text) if file.suffix == ".toml" else json.loads(text)
    except (tomllib.TOMLDecodeError, json.JSONDecodeError) as e:
        raise HookFileError(str(e)) from e


def read(file: Path) -> list[Hook]:
    """The hooks registered in one file; none if it doesn't exist."""
    data = parse(file)
    hooks = data.get("hooks") if isinstance(data, dict) else None
    if not isinstance(hooks, dict):
        return []
    out: list[Hook] = []
    for event, entries in hooks.items():
        if not isinstance(entries, list):  # e.g. Codex's [hooks.state]
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            matcher = entry.get("matcher", "")
            out.extend(
                Hook(event, str(matcher), command_of(h), file, h)
                for h in entry.get("hooks", [])
                if isinstance(h, dict)
            )
    return out


# Antigravity's events whose entries are `{matcher, hooks}` groups, and those
# whose entries are the handlers themselves (design.md *Harness facts*).
_GROUPED = {"PreToolUse", "PostToolUse"}
_DIRECT = {"SessionStart", "PreInvocation", "PostInvocation", "Stop"}


def read_antigravity(file: Path) -> list[Hook]:
    """The hooks Antigravity runs from its `hooks.json`, an object of named hooks:
    `{name: {enabled, event: [...]}}`. One that is turned off doesn't run, so it
    doesn't count. An event tack doesn't know is read by the shape of its entries."""
    data = parse(file)
    out: list[Hook] = []
    for named in data.values() if isinstance(data, dict) else ():
        if not isinstance(named, dict) or named.get("enabled") is False:
            continue
        for event, entries in named.items():
            for entry in entries if isinstance(entries, list) else ():
                if not isinstance(entry, dict):
                    continue
                if event in _GROUPED or (event not in _DIRECT and "hooks" in entry):
                    matcher, handlers = str(entry.get("matcher", "")), entry.get("hooks")
                else:
                    matcher, handlers = "", [entry]
                out.extend(
                    Hook(event, matcher, command_of(h), file, h)
                    for h in (handlers if isinstance(handlers, list) else ())
                    if isinstance(h, dict)
                    and (isinstance(h.get("command"), str) or h.get("type", "command") != "command")
                )
    return out


def command_of(h: dict[str, Any]) -> str:
    """A hook's command with its args, or a description of a non-command hook."""
    command, args = h.get("command"), h.get("args")
    if isinstance(command, str):
        if isinstance(args, list) and args:
            return shlex.join([command, *map(str, args)])
        return command
    rest = {k: v for k, v in h.items() if k not in ("timeout", "statusMessage")}
    return json.dumps(rest, sort_keys=True)


def describe(hook: Hook) -> str:
    matcher = f" [{hook.matcher}]" if hook.matcher not in ("", "*") else ""
    return f"{hook.event}{matcher} `{hook.command}`"


def _read_all(
    files: dict[str, list[Path]], project: Path | None
) -> tuple[dict[str, list[Hook]], list[Finding]]:
    # Each path is parsed once, and one that can't be is reported once, with
    # the first harness to list it; a file two harnesses list still gives
    # its hooks to both (DEC-28, design.md *`doctor` checks*).
    parsed: dict[Path, list[Hook] | HookFileError] = {}
    hooks: dict[str, list[Hook]] = {}
    errors: list[Finding] = []
    for name, paths in files.items():
        hooks[name] = []
        seen: set[Path] = set()
        for f in paths:
            if f in seen:
                continue
            seen.add(f)
            if f not in parsed:
                try:
                    parsed[f] = read(f)
                except HookFileError as e:
                    parsed[f] = e
                    errors.append(_unreadable(name, f, e, project))
            result = parsed[f]
            if not isinstance(result, HookFileError):
                hooks[name].extend(result)
    return hooks, errors


def _unreadable(harness: str, file: Path, e: HookFileError, project: Path | None) -> Finding:
    return Finding(
        "unreadable-file",
        "error",
        f"{harness} can't read this hook file, which doesn't parse; correct it: {e}",
        path=file,
        harness=harness,
        project=project,
        area="hooks",
    )


def _read_antigravitys(
    files: list[Path], reported: list[Finding], project: Path | None
) -> tuple[list[Hook] | None, list[Finding]]:
    """Antigravity's hooks, None when one of its files can't be read, as nothing
    then tells which it lacks; and a finding for each such file not in `reported`."""
    hooks: list[Hook] = []
    errors: list[Finding] = []
    unreadable = False
    for f in dict.fromkeys(files):
        try:
            hooks += read_antigravity(f)
        except HookFileError as e:
            unreadable = True
            if f not in {r.path for r in reported}:
                errors.append(_unreadable(ANTIGRAVITY, f, e, project))
    return None if unreadable else hooks, errors


def _against_antigravity(
    others: dict[str, list[Hook]],
    its: list[Hook],
    file: Path,
    project: Path | None,
    unknown: bool,
) -> Iterator[Finding]:
    """Each script that runs in Antigravity and in none of the other agents, or the
    other way round, once, whatever its events (DEC-49). `file` is where Antigravity
    registers one; with `unknown`, another agent's hooks couldn't all be read, so
    nothing tells what only Antigravity runs."""
    here: dict[str, list[Hook]] = defaultdict(list)
    for hook in its:
        here[hook.signature].append(hook)
    there: dict[str, dict[str, list[Hook]]] = defaultdict(dict)
    for name, hs in others.items():
        for hook in hs:
            there[hook.signature].setdefault(name, []).append(hook)
    where = file.relative_to(project) if project and file.is_relative_to(project) else tilde(file)

    def found(hooks: list[Hook], runs: str, then: str) -> Finding:
        events = ", ".join(dict.fromkeys(h.event for h in hooks))
        what = "script" if all(map(_copies, hooks)) else "hook"
        return Finding(
            "hook-one-harness",
            "info",
            f"`{hooks[0].command}` ({events}) runs in {runs}; tack doesn't copy it, as "
            f"Antigravity's events, tool names and way of blocking a call are its own: make "
            f"the {what} work {then} by hand",
            path=hooks[0].file,
            harness=ANTIGRAVITY,
            project=project,
            area="hooks",
        )

    for signature, by in there.items():
        if signature not in here:
            yield found(
                [h for hs in by.values() for h in hs],
                f"{', '.join(by)}, not {ANTIGRAVITY}",
                f"there, then register it in {where}",
            )
    for signature, hooks in here.items():
        if others and not unknown and signature not in there:
            names = ", ".join(others)
            yield found(hooks, f"{ANTIGRAVITY}, not {names}", f"in {names}, then register it there")


def check_global(cfg: Config) -> Iterator[Finding]:
    here = [h for h in installed_harnesses(cfg) if h in cfg.hook_harnesses]
    files = {h: list(cfg.harnesses[h].hooks) for h in here}
    hooks, errors = _read_all(files, None)
    yield from errors
    index: dict[tuple[str, str], dict[str, list[Hook]]] = defaultdict(lambda: defaultdict(list))
    for name, hs in hooks.items():
        for hook in hs:
            index[hook.event, hook.signature][name].append(hook)
    for by_harness in index.values():
        lacking = [n for n in here if n not in by_harness]
        if not lacking:
            continue
        have = next(iter(by_harness))
        hook = by_harness[have][0]
        yield Finding(
            "hook-one-harness",
            "info",
            f"{describe(hook)} is registered for {', '.join(by_harness)}, not "
            f"{', '.join(lacking)}; register it there by hand if it should run there too",
            path=hook.file,
            harness=have,
            area="hooks",
        )
    if ANTIGRAVITY in installed_harnesses(cfg):
        paths = list(cfg.harnesses[ANTIGRAVITY].hooks)
        its, unreadable = _read_antigravitys(paths, errors, None)
        yield from unreadable
        if its is not None and paths:
            yield from _against_antigravity(hooks, its, paths[0], None, bool(errors))


def check_project(cfg: Config, project: Path) -> Iterator[Finding]:
    files = {h.name: [project / f for f in h.project_hooks] for h in cfg.hook_harnesses.values()}
    hooks, errors = _read_all(files, project)
    yield from errors
    # Kept apart: the `hooks` fix leaves Antigravity's file alone, readable or not.
    paths = [project / f for f in cfg.harnesses[ANTIGRAVITY].project_hooks]
    its, unreadable = _read_antigravitys(paths, errors, project)
    yield from unreadable

    # signature -> harness -> its hooks with that signature
    index: dict[str, dict[str, list[Hook]]] = defaultdict(dict)
    for name, hs in hooks.items():
        for hook in hs:
            index[hook.signature].setdefault(name, []).append(hook)

    # The `hooks` fix changes nothing while a hook file can't be read, or while
    # it has to be told whose version of a hook wins.
    choose = shown(cfg, "fix", project, "hooks", "--from", "HARNESS")
    differ = any(len({variant(hs) for hs in by.values()}) > 1 for by in index.values())
    for by_harness in index.values():
        have = next(iter(by_harness))
        hook = by_harness[have][0]
        lacking = [n for n in cfg.hook_harnesses if n not in by_harness]
        if lacking:
            by_hand = ""
            if errors:
                by_hand = "correct the hook file that can't be parsed first"
            elif differ:
                by_hand = f"another hook differs between them, so say whose to keep: {choose}"
            elif not all(_copies(h) for hs in by_harness.values() for h in hs):
                by_hand = "tack copies only command hooks, so register it there by hand"
            elif no_json := [n for n in lacking if not _writable(cfg, n)]:
                by_hand = f"tack has no JSON hook file to write for {', '.join(no_json)}"
            yield Finding(
                "hook-one-harness",
                "warn",
                explain(
                    f"{describe(hook)} doesn't run in {', '.join(lacking)}, only in "
                    f"{', '.join(by_harness)}",
                    by_hand,
                ),
                path=hook.file,
                project=project,
                fix="hooks",
                area="hooks",
                command=None if by_hand else command(cfg, "fix", project, "hooks"),
            )
            continue
        if len({variant(hs) for hs in by_harness.values()}) > 1:
            detail = "; ".join(f"{n}: {_summary(hs)}" for n, hs in by_harness.items())
            yield Finding(
                "hook-mismatch",
                "warn",
                f"the same hook runs differently -- {detail}; say whose to keep: {choose}",
                path=hook.file,
                project=project,
                fix="hooks",
                area="hooks",
            )

    if its is not None and paths and ANTIGRAVITY in installed_harnesses(cfg):
        yield from _against_antigravity(hooks, its, paths[0], project, bool(errors))

    seen: set[tuple[Path, str]] = set()
    for hs in (*hooks.values(), its or []):
        for hook in hs:
            if (hook.file, hook.command) not in seen and _hardcodes_home(hook.command):
                seen.add((hook.file, hook.command))
                yield Finding(
                    "hook-hardcoded-home",
                    "info",
                    f"{describe(hook)} names a home directory, so it breaks on another "
                    "machine or clone; name the script from the repository's root instead",
                    path=hook.file,
                    project=project,
                    area="hooks",
                )


def _copies(hook: Hook) -> bool:
    """Whether the `hooks` fix can copy a hook to another harness."""
    return hook.spec.get("type", "command") == "command" and isinstance(
        hook.spec.get("command"), str
    )


def _writable(cfg: Config, harness: str) -> bool:
    return any(f.endswith(".json") for f in cfg.harnesses[harness].project_hooks)


def variant(hooks: list[Hook]) -> frozenset[tuple[str, str, frozenset[str]]]:
    """One harness's registrations of a hook, as they compare with another's:
    each event and command with its matchers' alternatives merged."""
    merged: dict[tuple[str, str], set[str]] = defaultdict(set)
    for h in hooks:
        merged[h.event, h.normalized] |= h.alternatives
    return frozenset((e, c, frozenset(alts)) for (e, c), alts in merged.items())


def _summary(hooks: list[Hook]) -> str:
    merged: dict[tuple[str, str], set[str]] = {}
    for h in hooks:
        merged.setdefault((h.event, h.command), set()).update(h.alternatives)
    return ", ".join(
        f"{event} [{'|'.join(sorted(alts))}] `{command}`"
        for (event, command), alts in merged.items()
    )


_HOME_PATH = re.compile(r"(?<![\w.$-])/(?:Users|home)/[^/\s'\"]+")


def _hardcodes_home(command: str) -> bool:
    home = str(Path.home())
    return (home != "/" and home in command) or bool(_HOME_PATH.search(command))
