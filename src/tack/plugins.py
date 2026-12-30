"""Which plugins the manifest selects (`plan`), and tack's marketplace: the
one marketplace tack registers with each agent (DEC-1).

The marketplace lives in `<data>/marketplace`, and only tack writes it:

- `plugins/<name>/` is a copy of each selected plugin: everything but `.git`
  (at any depth), with each symlink copied as the file or directory it points
  to (DEC-2). A copy is refreshed only when its hash differs from the
  plugin's, and is built beside the old one and swapped in, so an agent
  starting a session meanwhile never reads half a copy.
- `.claude-plugin/marketplace.json` is tack's catalog: an entry for each
  wanted plugin with a copy, its upstream entry with `source` pointing at the
  copy, and each kept plugin's entry as it was. Claude Code and Codex read it;
  Antigravity installs from the copies.

Updating the marketplace never deletes a copy: `sync` drops a deselected
plugin's copy only after uninstalling it.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import shlex
import shutil
import stat
import tempfile
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from tack import catalog, config, deploy, sources
from tack.config import Config, Paths, Source
from tack.installed import installed_harnesses
from tack.text import tilde

NAME = "tack"
CATALOG = ".claude-plugin/marketplace.json"
_DROPPED = ("headers", "headersHelper")  # they apply only to sources tack doesn't deploy


class PluginError(Exception):
    """A plugin's directory can't be hashed or copied."""


@dataclass(frozen=True)
class Wanted:
    """A plugin the marketplace should hold."""

    name: str
    directory: Path  # the plugin's files: in a checkout, a `path` source or a clone
    entry: Mapping[str, Any]  # its upstream catalog entry


@dataclass(frozen=True)
class Change:
    action: Literal["copy", "write"]
    detail: str
    plugin: str | None  # None for tack's catalog
    path: Path


@dataclass(frozen=True)
class Failure:
    """A plugin that couldn't be copied; it keeps the copy it had, if any."""

    plugin: str
    message: str
    path: Path  # the plugin's directory


@dataclass
class Update:
    changes: list[Change] = field(default_factory=list)
    failures: list[Failure] = field(default_factory=list)
    # Each wanted plugin's hash but a failed one's: its directory's, which its
    # copy has once copied (a dry run included). `sync` records it.
    hashes: dict[str, str] = field(default_factory=dict)


def update(
    paths: Paths,
    wanted: Iterable[Wanted],
    *,
    keep: Iterable[str] = (),
    dry_run: bool = False,
) -> Update:
    """Bring tack's marketplace up to date for the `wanted` plugins: copy each
    one whose copy is missing or stale, then write the catalog if it changes.

    The plugins named in `keep` stay exactly as they are: their copies are
    neither refreshed nor deleted, and their catalog entries are carried over
    from the catalog on disk (a kept name with no copy, or no entry there, has
    neither). A name both wanted and kept is kept (DEC-12).

    A dry run reports the same changes and writes nothing."""
    out = Update()
    kept = set(keep)
    plugins_dir = paths.marketplace_dir / "plugins"
    if not dry_run:
        _clear_leftovers(plugins_dir)
    listed: list[Wanted] = _kept(paths, kept)
    for w in sorted(wanted, key=lambda w: w.name):
        if w.name in kept:
            continue
        copy = plugins_dir / w.name
        digest = files_hash(w.directory)
        stale = False
        if isinstance(digest, Unreadable):
            out.failures.append(Failure(w.name, digest.reason, w.directory))
        else:
            try:
                stale = digest != copy_hash(copy)
                if stale and not dry_run:
                    _copy(w.directory, copy)
            except (PluginError, OSError) as e:
                out.failures.append(Failure(w.name, _failure(e), w.directory))
                stale = False
            else:
                out.hashes[w.name] = digest
        if stale:
            out.changes.append(Change("copy", f"{w.name} from {tilde(w.directory)}", w.name, copy))
        if stale or copy.is_dir():
            listed.append(w)

    file = paths.marketplace_dir / CATALOG
    text = catalog_text(listed)
    try:
        current = file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        current = None
    if current != text:
        out.changes.append(Change("write", tilde(file), None, file))
        if not dry_run:
            config.write_atomic(file, text)
    return out


def _kept(paths: Paths, kept: set[str]) -> list[Wanted]:
    """The kept plugins with both a copy and an entry in tack's catalog on
    disk, each with that entry as it is."""
    if not kept:
        return []
    try:
        data = json.loads((paths.marketplace_dir / CATALOG).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return []
    entries = data.get("plugins") if isinstance(data, dict) else None
    out: dict[str, Wanted] = {}
    for entry in entries if isinstance(entries, list) else []:
        name = entry.get("name") if isinstance(entry, dict) else None
        if not isinstance(name, str) or name not in kept or name in out:
            continue
        copy = paths.marketplace_dir / "plugins" / name
        if copy.is_dir():
            out[name] = Wanted(name, copy, entry)
    return list(out.values())


def catalog_text(plugins: Iterable[Wanted]) -> str:
    """tack's catalog for these plugins: each upstream entry, by name, with its
    `source` replaced by the copy and `headers` and `headersHelper` dropped."""
    entries: list[dict[str, Any]] = []
    for w in sorted(plugins, key=lambda w: w.name):
        entry = {k: v for k, v in w.entry.items() if k not in _DROPPED}
        entry["source"] = f"./plugins/{w.name}"
        entries.append(entry)
    doc = {"name": NAME, "owner": {"name": NAME}, "plugins": entries}
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def copies(paths: Paths) -> dict[str, Path]:
    """The plugins with a copy in tack's marketplace, by name."""
    try:
        with os.scandir(paths.marketplace_dir / "plugins") as it:
            entries = sorted(it, key=lambda e: e.name)
    except (FileNotFoundError, NotADirectoryError):
        return {}
    return {
        e.name: Path(e.path)
        for e in entries
        if not e.name.startswith(".") and e.is_dir(follow_symlinks=False)
    }


def copy_of(paths: Paths, name: str) -> Path:
    """Where a plugin's copy is, or would be."""
    return paths.marketplace_dir / "plugins" / name


def drop(paths: Paths, name: str) -> bool:
    """Delete one plugin's copy; whether there was one."""
    copy = paths.marketplace_dir / "plugins" / name
    if not os.path.lexists(copy):
        return False
    _remove(copy)
    return True


def remove(paths: Paths) -> bool:
    """Delete tack's marketplace; whether it was there."""
    if not os.path.lexists(paths.marketplace_dir):
        return False
    _remove(paths.marketplace_dir)
    return True


# --- the hash and the copy ------------------------------------------------------


def tree_hash(directory: Path) -> str:
    """A SHA-256 over the plugin's files, in order of their paths relative to
    `directory`: each file's path, whether it is executable, and its contents.
    Symlinks count as what they point to, `.git` is left out, and directories
    count only through their files, so a plugin and its copy hash the same.

    Raises PluginError for a missing directory, a symlink that points nowhere,
    or a loop; OSError for a file it can't read.
    """
    _, files = _walk(directory)
    h = hashlib.sha256()
    for rel, path in files:
        with path.open("rb") as f:
            executable = os.fstat(f.fileno()).st_mode & 0o111 != 0
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        h.update(os.fsencode(rel) + b"\0" + (b"x" if executable else b"-") + b"\0")
        h.update(digest.encode() + b"\0")
    return h.hexdigest()


@dataclass(frozen=True)
class Unreadable:
    """Why a plugin's files can't be read, so that its copy would fail."""

    reason: str


def files_hash(directory: Path) -> str | Unreadable:
    """The plugin's `tree_hash`, or why its files can't be read: the message
    `update` gives the plugin's failure, which `doctor` reports too."""
    try:
        return tree_hash(directory)
    except (PluginError, OSError) as e:
        return Unreadable(_failure(e))


def copy_hash(copy: Path) -> str | None:
    """The hash of a plugin's copy in tack's marketplace; None when there is
    no copy, or one that can't be read, which is stale either way."""
    if not copy.is_dir():
        return None
    try:
        return tree_hash(copy)
    except (PluginError, OSError):
        return None  # a damaged copy is stale


def _walk(directory: Path) -> tuple[list[str], list[tuple[str, Path]]]:
    """The directories and the files under `directory`, by POSIX path relative
    to it, following symlinks and leaving `.git` out; files sorted by path."""
    try:
        top = directory.stat()
    except OSError as e:
        raise PluginError(f"no plugin directory at {tilde(directory)}") from e
    if not stat.S_ISDIR(top.st_mode):
        raise PluginError(f"{tilde(directory)} isn't a directory")
    dirs: list[str] = []
    files: list[tuple[str, Path]] = []

    def walk(d: Path, prefix: str, ancestors: frozenset[tuple[int, int]]) -> None:
        with os.scandir(d) as it:
            entries = sorted(it, key=lambda e: e.name)
        for e in entries:
            if e.name == ".git":
                continue
            rel, path = prefix + e.name, Path(e.path)
            try:
                st = path.stat()
            except FileNotFoundError as err:
                if path.is_symlink():
                    raise PluginError(f"{rel} is a link to nowhere ({path.readlink()})") from err
                raise
            except OSError as err:
                if err.errno == errno.ELOOP:
                    raise PluginError(f"{rel} is a symlink loop") from err
                raise
            if stat.S_ISDIR(st.st_mode):
                key = (st.st_dev, st.st_ino)
                if key in ancestors:
                    raise PluginError(f"{rel} is a link to a directory that contains it")
                dirs.append(rel)
                walk(path, rel + "/", ancestors | {key})
            elif stat.S_ISREG(st.st_mode):
                files.append((rel, path))
            # Anything else (a socket, a FIFO) has no contents to copy.

    walk(directory, "", frozenset({(top.st_dev, top.st_ino)}))
    files.sort()
    return dirs, files


def _copy(directory: Path, dest: Path) -> None:
    """Copy the plugin at `directory` to `dest`: built under a dot-named
    temporary directory beside it, then swapped in."""
    dirs, files = _walk(directory)
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Plugin names can't start with a dot (config.valid_name), so the
    # temporary directories never collide with a copy.
    tmp = Path(tempfile.mkdtemp(prefix=f".{dest.name}.", dir=dest.parent))
    try:
        tmp.chmod(0o755)
        for rel in dirs:
            (tmp / rel).mkdir()
        for rel, path in files:
            shutil.copy2(path, tmp / rel)  # follows a symlink: its target is copied
        if os.path.lexists(dest):
            old = tmp.with_name(tmp.name + ".old")
            dest.rename(old)
            try:
                tmp.rename(dest)
            except OSError:
                old.rename(dest)
                raise
            _remove(old)
        else:
            tmp.rename(dest)
    except BaseException:
        if tmp.exists():
            _remove(tmp)
        raise


def _clear_leftovers(plugins_dir: Path) -> None:
    """Remove temporary directories an interrupted copy left behind."""
    try:
        with os.scandir(plugins_dir) as it:
            leftovers = [Path(e.path) for e in it if e.name.startswith(".")]
    except (FileNotFoundError, NotADirectoryError):
        return
    for path in leftovers:
        _remove(path)


def _remove(path: Path) -> None:
    if path.is_symlink() or not path.is_dir():
        path.unlink()
    else:
        shutil.rmtree(path)


def _failure(e: PluginError | OSError) -> str:
    """What a plugin's failed hash or copy is reported as."""
    if isinstance(e, PluginError):
        return str(e)
    where = f"{tilde(e.filename)}: " if e.filename else ""
    return f"{where}{e.strerror or e}"


# --- the plan ------------------------------------------------------------------------

# What a source that selects plugins has for a catalog (design.md *Selecting
# plugins*):
#   found       its plugins can be selected
#   no-catalog  no catalog file: it selects nothing, and lacks every name it lists
#   no-root     its root isn't there (a missing `path`, a git source not cloned
#               yet): it selects and lacks nothing
#   broken      the catalog can't be read: it selects and lacks nothing
CatalogState = Literal["found", "no-catalog", "no-root", "broken"]


@dataclass(frozen=True)
class Selected:
    """One plugin a source selects, and the harnesses it targets: none, where
    it names none and no agent is installed."""

    source: Source
    plugin: catalog.Plugin
    harnesses: tuple[str, ...]  # only harnesses that take plugins (DEC-8)
    # The plugin's files: an `InSource` plugin's in its source; an
    # `InRepository` plugin's in its clone, only while the clone was `ok` as
    # the plan was made (design.md *Plugins from other repositories*); None
    # for any other, which has no directory to compare and is kept.
    directory: Path | None
    clone: sources.Clone | None = None  # an `InRepository` plugin's
    # The clone's state as the plan read it, so `status` doesn't read it again.
    clone_state: sources.CloneState | None = None
    # The harnesses it would go to if they were installed (DEC-47).
    passed_over: tuple[str, ...] = ()
    # Why Antigravity, one of `harnesses`, can't take it, though others can.
    unfit: str | None = None

    @property
    def name(self) -> str:
        return self.plugin.name

    @property
    def deployable(self) -> bool:
        return not isinstance(self.plugin.where, catalog.Undeployable)


@dataclass
class SourceState:
    """A source that selects plugins, and what its catalog gives it."""

    source: Source
    root: Path
    catalog_state: CatalogState
    error: str | None  # a broken catalog's CatalogError message
    # One per name: under "*" in catalog order, else in the manifest's. A name
    # the catalog lists twice is its first entry, undeployable as every one is.
    selected: list[Selected]
    missing: list[str]  # listed in the manifest but not in the catalog
    ignored: tuple[catalog.Ignored, ...]  # catalog entries that name no plugin


@dataclass
class Plan:
    sources: list[SourceState]  # the sources that select plugins
    # harness -> plugin -> the one deployable plugin it gets, for each harness
    # that takes plugins; collided names and undeployable plugins left out,
    # and in Antigravity those that don't fit there
    plugins: dict[str, dict[str, Selected]]
    # plugin -> (harnesses, sources) where two or more sources select it,
    # deployable or not, whatever harnesses each targets (DEC-11): every
    # harness any of them targets, in config.PLUGIN_HARNESSES order
    collisions: dict[str, tuple[list[str], list[str]]] = field(default_factory=dict)


def plan(cfg: Config) -> Plan:
    """Which plugin each harness gets from which source (design.md *Selecting
    plugins*). It reads the catalogs of the sources that select plugins and
    nothing else: it copies nothing, runs no agent and writes nothing."""
    states = [_source_state(src, cfg) for src in cfg.sources if src.plugins != ()]

    by_name: dict[str, list[Selected]] = defaultdict(list)
    for state in states:
        for sel in state.selected:
            by_name[sel.name].append(sel)

    # A name two sources select collides whatever harnesses each targets:
    # tack's marketplace holds one plugin per name for every harness (DEC-11).
    wanted: dict[str, dict[str, Selected]] = {h: {} for h in config.PLUGIN_HARNESSES}
    collisions: dict[str, tuple[list[str], list[str]]] = {}
    for name, sels in by_name.items():
        if len(sels) > 1:  # a source selects each name once
            targeted = {h for s in sels for h in s.harnesses}
            hs = [h for h in config.PLUGIN_HARNESSES if h in targeted]
            collisions[name] = (hs, [s.source.name for s in sels])
            continue
        (sel,) = sels
        if sel.deployable:
            for h in sel.harnesses:
                if h != config.ANTIGRAVITY or sel.unfit is None:
                    wanted[h][name] = sel
    return Plan(states, wanted, collisions)


def misfits(plan: Plan) -> dict[str, Selected]:
    """The selected plugins Antigravity can't take, by name (design.md
    *Plugins in Antigravity*). One it has from tack is kept there as it is:
    in the other agents they are plugins like any other."""
    return {
        sel.name: sel
        for state in plan.sources
        for sel in state.selected
        if sel.unfit is not None and sel.name not in plan.collisions
    }


def misfit(sel: Selected) -> str:
    """What `sync` and `doctor` say of one, to follow its name."""
    return f"can't be deployed to {config.ANTIGRAVITY}: {sel.unfit}"


def in_the_way(name: str, theirs: str) -> str:
    """What `sync` and `doctor` say of a plugin `name` where Antigravity has
    `theirs`, one of that name that tack didn't install."""
    return (
        f"{config.ANTIGRAVITY} has a plugin {theirs!r} that tack didn't install, and installing "
        f"{name!r} would replace it; uninstall it there "
        f"(`{shlex.join([config.PLUGIN_CLIS[config.ANTIGRAVITY], 'plugin', 'uninstall', theirs])}`)"
    )


def undeployable(plugin: catalog.Plugin) -> str | None:
    """Why `sync` can't deploy a selected plugin, to follow its name: one tack
    can't deploy (design.md *Catalogs*); None for one in the source or from
    another repository. `sync`, `doctor` and `add` all say it this way, each
    with its own prefix."""
    where = plugin.where
    if isinstance(where, catalog.Undeployable):
        return f"can't be deployed: {where.reason}"
    return None


def collided(name: str, harnesses: Sequence[str], srcs: Sequence[str]) -> str:
    """What `sync` and `doctor` say of a plugin name two sources select. It is
    an error even where neither goes to an agent (DEC-11)."""
    where = f" for {', '.join(harnesses)}" if harnesses else ""
    return f"plugin {name!r} is selected from sources {', '.join(srcs)}{where}"


def collision(name: str, harnesses: Sequence[str], srcs: Sequence[str]) -> str:
    """A plugin name two sources select, as `sync` reports it (DEC-11)."""
    said = collided(name, harnesses, srcs)
    return f"{said}; none of them is deployed -- deselect all but one"


def kept(plan: Plan, record: deploy.Record, held: Collection[str] = ()) -> set[str]:
    """The plugins `sync` keeps as they are wherever they are installed
    (DEC-12), short of those whose copy fails: a collided name, a plugin from
    another repository whose clone isn't `ok` as the plan reads it (it has
    no directory), each plugin a source selects, or the record lists from it,
    when `sync` holds that source (`held`) or can't read its catalog (its root
    isn't there, or the catalog is broken), and one that a passed-over agent
    has and no other gets. `doctor` and the TUI read each source as it is now
    (DEC-17), so they name none `held`."""
    unread = set(held) | {
        s.source.name for s in plan.sources if s.catalog_state in ("no-root", "broken")
    }
    out = set(plan.collisions)
    out.update(sel.name for s in plan.sources if s.source.name in unread for sel in s.selected)
    out.update(
        name
        for by_name in record.plugins.values()
        for name, install in by_name.items()
        if install.source in unread
    )
    for by_name in plan.plugins.values():
        out.update(name for name, sel in by_name.items() if sel.directory is None)
    # What a passed-over agent has installed, and no other agent gets, stays
    # as it is: Claude Code loads tack's copy in place, so dropping it because
    # one run had a shorter PATH would break it.
    wanted = {name for by_name in plan.plugins.values() for name in by_name}
    out.update(
        sel.name
        for state in plan.sources
        for sel in state.selected
        if sel.name not in wanted
        and any(sel.name in record.plugins.get(h, {}) for h in sel.passed_over)
    )
    return out


def brought(plan: Plan, held: Collection[str] = ()) -> dict[str, Selected]:
    """The plugins whose clones `sync` brings to their commits, by name, in
    name order: each it would copy (in the plan, so selected for a harness
    that takes plugins, deployable and a name no other source selects) from
    another repository, from a source it doesn't hold (design.md *Plugins
    from other repositories*). `doctor` and the TUI name none `held`
    (DEC-17)."""
    out: dict[str, Selected] = {}
    for by_name in plan.plugins.values():
        for name, sel in by_name.items():
            if sel.clone is not None and sel.source.name not in held:
                out.setdefault(name, sel)
    return dict(sorted(out.items()))


def bring(
    sel: Selected, *, dry_run: bool = False
) -> tuple[list[tuple[sources.Step, str]], str | None]:
    """Bring a plugin's clone to its commit (`sources.sync_clone`): the steps
    taken, or, in a dry run, which brings nothing, those it would take; and,
    when it can't, why, which `sync` reports as `plugin '<name>': <why>`. A
    dry run can't only for a clone in the way or with local changes, which
    `blocked` gives from the plan's reading for `doctor` and the TUI
    (DEC-19)."""
    assert sel.clone is not None
    try:
        return sources.sync_clone(sel.clone, dry_run=dry_run), None
    except sources.SourceError as e:
        return [], str(e)


def blocked(sel: Selected) -> str | None:
    """Why `sync` can't bring a plugin's clone, as `bring` says it, when the
    plan found the clone in the way or with local changes: the only ways a
    dry run fails (DEC-19). It uses the state the plan read, so `doctor` and
    the TUI run no second `git status`."""
    if sel.clone is None:
        return None
    return sources.refusal(sel.clone.path, sel.clone_state)


def _source_state(src: Source, cfg: Config) -> SourceState:
    root = sources.root(src, cfg.paths)
    if not root.is_dir():
        return SourceState(src, root, "no-root", None, [], [], ())
    try:
        found = catalog.read(root)
    except catalog.CatalogError as e:
        return SourceState(src, root, "broken", str(e), [], [], ())
    listed = src.plugins or ()  # None ("*") lists no names
    if found is None:
        return SourceState(src, root, "no-catalog", None, [], [s.name for s in listed], ())

    first: dict[str, catalog.Plugin] = {}
    for p in found.plugins:
        first.setdefault(p.name, p)
    if src.harnesses:
        default = src.harnesses
    elif src.shipped:  # the folder alone isn't enough (design.md *The shipped source*)
        default = tuple(
            h for h in config.PLUGIN_HARNESSES if shutil.which(config.PLUGIN_CLIS[h]) is not None
        )
    else:
        default = installed_harnesses(cfg)
    absent = () if src.harnesses else tuple(h for h in cfg.harnesses if h not in default)
    if src.plugins is None:
        chosen = [(p, default, absent) for p in first.values()]
    else:
        chosen = [
            (first[s.name], *((s.harnesses, ()) if s.harnesses else (default, absent)))
            for s in listed
            if s.name in first
        ]
    selected: list[Selected] = []
    for p, goes, passed in chosen:
        directory, clone, state = _files(cfg.paths, src, root, p)
        unfit = None
        if config.ANTIGRAVITY in goes and directory is not None:
            unfit = _unfit(directory, p.name)
        selected.append(
            Selected(
                src, p, _take_plugins(goes), directory, clone, state, _take_plugins(passed), unfit
            )
        )
    missing = [s.name for s in listed if s.name not in first]
    return SourceState(src, root, "found", None, selected, missing, found.ignored)


def _take_plugins(harnesses: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(h for h in harnesses if h in config.PLUGIN_HARNESSES)  # DEC-8


# The manifests Antigravity reads, the first there is alone (design.md *Harness
# facts*).
_MANIFESTS = (
    ".antigravity-plugin/plugin.json",
    ".gemini-plugin/plugin.json",
    "plugin.json",
    "gemini-extension.json",
    ".claude-plugin/plugin.json",
)


def _unfit(directory: Path, name: str) -> str | None:
    """Why Antigravity can't take the plugin at `directory` as `name`; None
    when it can, or when its files can't be read, which fails its copy."""
    if not directory.is_dir():
        return None
    rel = next((m for m in _MANIFESTS if os.path.lexists(directory / m)), None)
    if rel is None:
        return "it has no manifest that agent reads, such as `.claude-plugin/plugin.json`"
    try:
        doc = json.loads((directory / rel).read_bytes(), parse_constant=_not_json)
    except OSError:
        return None
    except ValueError:
        doc = None
    if not isinstance(doc, dict):
        return f"its `{rel}`, which that agent reads first, isn't a JSON object"
    named = [v for k, v in doc.items() if k.lower() == "name"]  # agy ignores the case
    if not named or not isinstance(named[-1], str) or not named[-1]:
        return f"its `{rel}`, which that agent reads first, has no `name`"
    if named[-1] != name:
        return f"its `{rel}`, which that agent reads first, names it {named[-1]!r}"
    return None


def _not_json(constant: str) -> None:
    raise ValueError(constant)  # NaN and the infinities, which only Python takes


def _files(
    paths: Paths, src: Source, root: Path, p: catalog.Plugin
) -> tuple[Path | None, sources.Clone | None, sources.CloneState | None]:
    """A selected plugin's directory, clone and the clone's state, as
    `Selected` holds them. A clone's state runs `git status`, so it is read
    once here, per plugin."""
    where = p.where
    if isinstance(where, catalog.InSource):
        return (root if where.path == "." else root / where.path), None, None
    if isinstance(where, catalog.InRepository):
        clone = sources.Clone.of(paths, src.name, p.name, where)
        state = clone.state()
        return (clone.directory if state == "ok" else None), clone, state
    return None, None, None
