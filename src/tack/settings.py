"""`tack config`: the manifest's settings under dotted keys, the ones the
TUI's Settings screen edits and its theme (design.md *Settings*, DEC-33). `tack.edit` writes
them."""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from tack import config, deploy, edit
from tack.config import Config, ConfigError, UsageError
from tack.installed import installed_harnesses
from tack.sync import Note, Result
from tack.text import tilde

Kind = Literal["string", "bool", "list", "paths"]


@dataclass(frozen=True)
class Setting:
    """One setting's value in effect; `set`: whether the manifest has the key."""

    key: str
    value: str | bool | list[str] | None
    set: bool


@dataclass(frozen=True)
class _Field:
    key: str
    place: edit.Key
    kind: Kind
    default: Any
    source: str | None = None
    applies: str | None = None  # the command that applies a change to what is deployed

    @property
    def is_list(self) -> bool:
        return self.kind in ("list", "paths")


def _fields(cfg: Config) -> list[_Field]:
    """Every setting that applies to the manifest as it is."""
    out = [
        _Field("after_save", ("after_save",), "string", None),
        _Field("tui.group_by_source", ("tui", "group_by_source"), "bool", True),
        _Field("tui.theme", ("tui", "theme"), "string", "dark"),
        _Field("plugin.offer", ("plugin", "offer"), "bool", True),
        _Field("upgrade.check", ("upgrade", "check"), "bool", True),
        _Field("projects.roots", ("projects", "roots"), "paths", []),
        _Field("projects.exclude", ("projects", "exclude"), "paths", []),
        _Field("projects.owners", ("projects", "owners"), "list", []),
    ]
    for h in cfg.harnesses:
        place = ("harness", h, "ignore")
        out.append(_Field(f"harness.{h}.ignore", place, "list", [], applies="tack sync"))
    here = list(installed_harnesses(cfg))
    for i, src in enumerate(cfg.sources):

        def field(
            name: str,
            kind: Kind,
            default: Any,
            applies: str | None = None,
            i: int = i,
            source: str = src.name,
        ) -> _Field:
            place = ("source", i, name)
            return _Field(f"source.{source}.{name}", place, kind, default, source, applies)

        if src.git is not None:
            out.append(field("ref", "string", None, f"tack update {src.name}"))
        if not src.shipped:
            out.append(field("subdir", "string", "skills", "tack sync"))
        out.append(field("harnesses", "list", here, "tack sync"))
        if src.path is not None:
            out.append(field("autocommit", "bool", False))
            out.append(field("autopush", "bool", False))
    return out


_SOURCE_KEYS = ("ref", "subdir", "harnesses", "autocommit", "autopush")


def _find(cfg: Config, key: str) -> _Field:
    for f in _fields(cfg):
        if f.key == key:
            return f
    # The name is everything between the first and the last dot.
    table, _, rest = key.partition(".")
    name, _, last = rest.rpartition(".")
    if table == "harness" and name and last == "ignore":
        raise UsageError(f"no harness named {name!r}")
    if table == "source" and name and last in _SOURCE_KEYS:
        src = next((s for s in cfg.sources if s.name == name), None)
        if src is None:
            raise UsageError(f"no source named {name!r}")
        if src.shipped:
            raise UsageError(f"{name!r} is tack's own plugin; only its `harnesses` can be set")
        kind, other = ("path", "git") if src.git is None else ("git", "path")
        raise UsageError(f"{name!r} is a {kind} source; `{last}` applies to {other} sources")
    raise UsageError(f"{key!r} isn't a setting; `tack config get` lists them")


def _raw(cfg: Config) -> dict[str, Any]:
    """The manifest's values as they are now, which `cfg` may be older than."""
    return config.read(cfg.paths.manifest)[1]


def _setting(f: _Field, raw: dict[str, Any]) -> Setting:
    node: Any = raw
    for part in f.place[:-1]:
        node = node[part] if isinstance(part, int) else node.get(part, {})
    name = f.place[-1]
    if name not in node:
        return Setting(f.key, f.default, False)
    value = node[name]
    # An empty after_save runs nothing.
    return Setting(f.key, None if value == "" else value, True)


def get(cfg: Config, key: str) -> Setting:
    return _setting(_find(cfg, key), _raw(cfg))


def get_all(cfg: Config) -> list[Setting]:
    raw = _raw(cfg)
    return [_setting(f, raw) for f in _fields(cfg)]


def set_value(
    cfg: Config,
    key: str,
    values: Sequence[str] = (),
    *,
    add: Sequence[str] = (),
    remove: Sequence[str] = (),
    dry_run: bool = False,
) -> Result:
    """Set a setting to `values`, or `add` and `remove` a list's entries. A
    value that is the default removes the key, but for a source's `harnesses`."""
    f = _find(cfg, key)
    current = _setting(f, _raw(cfg))
    if values and (add or remove):
        raise UsageError("give the whole list, or --add and --remove, not both")
    if not (values or add or remove):
        raise UsageError(f"{key} needs a value; `tack config unset {key}` restores its default")
    if f.is_list:
        new: Any
        if values:
            new = _with(cfg, f, [], values)
        else:
            was = current.value
            assert isinstance(was, list)
            gone = [_entry(f, v) for v in remove]
            new = [e for e in _with(cfg, f, was, add) if not any(_same(cfg, f, e, g) for g in gone)]
            if new == was:
                return Result(dry_run)
        # A source's `harnesses` requires each one it names, every one of them
        # included, so only `unset` removes it (DEC-47).
        default = not new and f.place[-1] != "harnesses"
    else:
        if add or remove:
            raise UsageError(f"{key} isn't a list; --add and --remove change a list's entries")
        if len(values) > 1:
            raise UsageError(f"{key} takes one value")
        new = _bool(key, values[0]) if f.kind == "bool" else values[0]
        default = new == f.default or (f.key == "after_save" and not new)
    return _change(cfg, f, current, None if default else new, dry_run=dry_run)


def unset(cfg: Config, key: str, *, dry_run: bool = False) -> Result:
    """Remove a setting's key from the manifest."""
    f = _find(cfg, key)
    return _change(cfg, f, _setting(f, _raw(cfg)), None, dry_run=dry_run)


def _change(cfg: Config, f: _Field, current: Setting, new: Any, *, dry_run: bool) -> Result:
    if new is None and not current.set:
        return Result(dry_run)
    try:
        result = edit.settings(cfg, {f.place: new}, dry_run=dry_run)
    except ConfigError as e:  # the manifest was valid, so the change isn't
        raise UsageError(f"can't change {f.key}: {e}") from e
    if result.changes and f.applies:
        result.notes.append(Note(f"`{f.applies}` applies this", f.source))
    return result


def _bool(key: str, value: str) -> bool:
    if value not in ("true", "false"):
        raise UsageError(f"{key} is true or false, not {value!r}")
    return value == "true"


def _with(cfg: Config, f: _Field, entries: Sequence[str], more: Sequence[str]) -> list[str]:
    """`entries` and those of `more` that aren't among them yet."""
    out = list(entries)
    for value in more:
        entry = _entry(f, value)
        if not any(_same(cfg, f, entry, e) for e in out):
            out.append(entry)
    return out


def _entry(f: _Field, value: str) -> str:
    """An argument as the manifest holds it: a path is read as `add` reads one."""
    if not value:
        raise UsageError(f"an entry of {f.key} can't be empty")
    if f.kind != "paths":
        return value
    return tilde(os.path.normpath(config.expand(value).absolute()))


def _same(cfg: Config, f: _Field, a: str, b: str) -> bool:
    if f.kind != "paths":
        return a == b
    base = cfg.paths.config_dir
    return deploy.same_path(config.manifest_path(a, base), config.manifest_path(b, base))
