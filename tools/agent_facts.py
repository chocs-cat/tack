"""Check design.md's *Harness facts* about the agents' plugin CLIs against real ones.

What it verifies: the plugin facts tack's `agents.py` and the test
suite's stand-in CLIs are built on. In a scratch HOME it builds a two-plugin
local marketplace named `tack`, then drives `claude plugin` and `codex plugin`
through the life cycle `sync` uses (register twice, install, reinstall,
uninstall, unregister, the failures in between) and checks each command's exit
code and the JSON fields tack reads: list shapes, `enabled`, `scope`, the
failure forms (Claude Code's JSON `message` and `failureCode`, Codex's
`Error:` line), Claude Code's `marketplace remove` uninstalling and Codex's
not, Codex's `plugin list` hiding a plugin whose catalog entry or
marketplace is gone and listing it again once the marketplace is registered
again (DEC-14), `plugin add` turning a disabled
plugin back on, a second directory under a registered name (Claude Code
repoints the name, Codex refuses), and Codex reading its own catalog before
Claude Code's. Claude Code lists the plugins it ships (`<name>@builtin`) even in
a fresh HOME: their `scope` and `enabled` are checked, and the other checks
leave them out.

It also verifies the project plugin facts `doctor`'s `plugin-one-harness`
rests on: Claude Code's `plugin install --scope project` setting the plugin
in the project's `.claude/settings.json` `enabledPlugins`, and `plugin list`
showing it at `project` scope, `projectEnabled` in the project and not
elsewhere; Claude Code holding a user-scope install beside the project's,
each uninstalled on its own; and Codex's `plugin add` recording the install in the user's
`config.toml` from inside a project, and a trusted project's
`[plugins."<id>"] enabled` overriding the user's either way, a table
without `enabled` and an untrusted project's file changing nothing. Trust is
granted as Codex records it, a `[projects."<path>"]` table in the user's
`config.toml`.

For Antigravity it verifies the facts of `agy plugin` that tack rests on:
`install` naming a plugin by the first manifest it reads, and refusing a
directory whose first is nameless or broken, or that has only Codex's or none;
it replacing a plugin of that name from anywhere without asking, whole, and
leaving it off if it was, where a refused one leaves the old; `uninstall`
forgetting that, and failing for a plugin that isn't there; a name in another
case being the same plugin where the file system says so; `list --json`'s
fields, from inside a project too, and it making `~/.gemini/config`; and
`install` and `uninstall` answering in plain text, `Error: ` first on failure.

What it does not verify: anything about loading a plugin in a session, the
plugin caches' layout, project-scope marketplaces, git marketplaces, or
fields tack doesn't read (extra fields are fine; a missing one fails). It doesn't check the
stdin wait either (that takes a pipe held open); every command here runs with
stdin closed and in a session of its own, as tack runs them (DEC-25).

How to run: `uv run python tools/agent_facts.py`, or with `--claude PATH`,
`--codex PATH` and `--agy PATH` to check other executables. One that isn't
there is skipped, and said to be. To check the test suite's
stand-ins, write them with `python tests/standin.py bin <dir>` and set
STANDIN_AGENTS_DIR to an empty directory for their state; they fail only the
checks that read Codex's `config.toml`, which a stand-in doesn't write (its
state file says the same, and `tests/test_agents.py` checks it there), and
the project scope checks, which need real config files: a stand-in writes no
`settings.json` and reads no project `config.toml`. It
never touches the real HOME: it sets HOME to a temporary directory and
removes it afterwards. Exit 0 when every fact checked holds, 1 when one
doesn't, 2 when none of the CLIs is there.

Why it isn't in the gate: it runs the real agents, which CI doesn't have and
no test may start, and their behavior changes with their releases. Run it
when an agent updates, and when the stand-ins change.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

failures: list[str] = []


def check(label: str, ok: bool, detail: Any = "") -> None:
    print(f"{'ok  ' if ok else 'FAIL'} {label}" + ("" if ok else f": {detail}"))
    if not ok:
        failures.append(label)


class Agent:
    def __init__(self, exe: str, home: Path, cwd: Path) -> None:
        self.exe, self.home, self.cwd = exe, home, cwd

    def run(
        self, *args: str, cwd: Path | None = None, as_json: bool = True
    ) -> tuple[int, str, str]:
        env = {**os.environ, "HOME": str(self.home)}
        for var in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
            env.pop(var, None)
        r = subprocess.run(
            [self.exe, "plugin", *args, *(["--json"] if as_json else [])],
            cwd=cwd or self.cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            start_new_session=True,  # DEC-25
            capture_output=True,
            text=True,
            check=False,
        )
        return r.returncode, r.stdout, r.stderr

    def json(self, label: str, *args: str, code: int = 0, cwd: Path | None = None) -> Any:
        rc, out, err = self.run(*args, cwd=cwd)
        check(f"{label}: exits {code}", rc == code, f"exit {rc}, stderr {err.strip()!r}")
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            check(f"{label}: prints JSON", False, out[:200])
            return None

    def fails_with_error_line(self, label: str, *args: str) -> None:
        rc, out, err = self.run(*args)
        last = (err.strip().splitlines() or [""])[-1]
        check(
            f"{label}: exits 1, nothing on stdout, `Error: …` on stderr",
            rc == 1 and not out.strip() and last.startswith("Error: "),
            (rc, out[:100], last),
        )


def has(label: str, obj: Any, keys: dict[str, Callable[[Any], bool]]) -> None:
    if not isinstance(obj, dict):
        check(label, False, f"not an object: {obj!r}")
        return
    bad = [k for k, ok in keys.items() if k not in obj or not ok(obj[k])]
    check(label, not bad, f"missing or wrong: {bad} in {obj}")


def is_str(v: Any) -> bool:
    return isinstance(v, str)


def is_bool(v: Any) -> bool:
    return isinstance(v, bool)


def own(plugins: Any) -> list[Any]:
    """The entries of Claude Code's `plugin list` for the plugins it ships."""
    return [
        p
        for p in (plugins if isinstance(plugins, list) else [])
        if isinstance(p, dict) and str(p.get("id")).endswith("@builtin")
    ]


def without_own(plugins: Any) -> Any:
    """`plugin list` without them; anything but a list as it is, for the check to fail on."""
    if not isinstance(plugins, list):
        return plugins
    shipped = own(plugins)
    return [p for p in plugins if p not in shipped]


def marketplace(root: Path, names: list[str]) -> None:
    entries = [
        {"name": n, "source": f"./plugins/{n}", "description": f"The {n} plugin"} for n in names
    ]
    (root / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    catalog = {"name": "tack", "owner": {"name": "tack"}, "plugins": entries}
    (root / ".claude-plugin" / "marketplace.json").write_text(json.dumps(catalog, indent=2))
    for n in names:
        skill = root / "plugins" / n / "skills" / f"{n}-skill"
        skill.mkdir(parents=True, exist_ok=True)
        (skill / "SKILL.md").write_text(f"---\nname: {n}-skill\ndescription: Hi.\n---\nHi.\n")
    (root / "plugins" / "foo" / ".claude-plugin").mkdir(exist_ok=True)
    (root / "plugins" / "foo" / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"name": "foo", "version": "1.3.0"})
    )


def claude_facts(a: Agent, mkt: Path) -> None:
    print("# claude")
    check(
        "marketplace list is [] at first", a.json("marketplace list", "marketplace", "list") == []
    )
    listed = a.json("list", "list")
    rest = without_own(listed)
    check("plugin list has only Claude Code's own plugins at first", rest == [], rest)
    for p in own(listed):
        has(f"list entry {p['id']}", p, {"scope": lambda v: v == "user", "enabled": is_bool})
    for label in ("marketplace add", "marketplace add again"):
        out = a.json(label, "marketplace", "add", str(mkt), "--scope", "user")
        has(f"{label}: outcome ok", out, {"outcome": lambda v: v == "ok", "message": is_str})
    listed = a.json("marketplace list", "marketplace", "list")
    ok = isinstance(listed, list) and len(listed) == 1
    check("marketplace list has one entry", ok, listed)
    if ok:
        has(
            "marketplace list entry",
            listed[0],
            {
                "name": lambda v: v == "tack",
                "source": lambda v: v == "directory",
                "path": lambda v: Path(v).resolve() == mkt.resolve(),
                "installLocation": is_str,
            },
        )
    # Another directory whose catalog is named `tack` takes the name over.
    other = mkt.parent / "other"
    marketplace(other, ["foo"])
    out = a.json("add another tack", "marketplace", "add", str(other), "--scope", "user")
    has("add another tack: outcome ok", out, {"outcome": lambda v: v == "ok"})
    listed = a.json("marketplace list", "marketplace", "list")
    paths = [Path(m.get("path", "")).resolve() for m in listed or [] if isinstance(m, dict)]
    check("tack now points at the other directory", paths == [other.resolve()], listed)
    a.json("marketplace add ours back", "marketplace", "add", str(mkt), "--scope", "user")
    for n in ("foo", "bar", "foo"):
        out = a.json(f"install {n}", "install", f"{n}@tack", "--scope", "user")
        has(f"install {n}: outcome ok", out, {"outcome": lambda v: v == "ok"})
    out = a.json("install a missing plugin", "install", "nope@tack", "--scope", "user", code=1)
    has(
        "install a missing plugin: failed, not_found",
        out,
        {"outcome": lambda v: v == "failed", "message": is_str,
         "failureCode": lambda v: v == "not_found"},
    )  # fmt: skip
    a.json("disable bar", "disable", "bar@tack", "--scope", "user")
    plugins = without_own(a.json("list", "list"))
    by_id = {p.get("id"): p for p in plugins or [] if isinstance(p, dict)}
    check("list shows foo@tack and bar@tack", set(by_id) == {"foo@tack", "bar@tack"}, by_id)
    for pid, enabled in (("foo@tack", True), ("bar@tack", False)):
        has(
            f"list entry {pid}",
            by_id.get(pid),
            {"scope": lambda v: v == "user", "enabled": lambda v, e=enabled: v is e,
             "version": is_str, "installPath": is_str, "readFromFolder": is_str},
        )  # fmt: skip
    # Drop bar's entry and directory, then uninstall it: still listed, still removable.
    marketplace(mkt, ["foo"])
    shutil.rmtree(mkt / "plugins" / "bar")
    plugins = a.json("list after bar's entry is gone", "list")
    ids = {p.get("id") for p in plugins or [] if isinstance(p, dict)}
    check("list still shows bar@tack after its entry is gone", "bar@tack" in ids, ids)
    out = a.json("uninstall bar without its entry", "uninstall", "bar@tack", "--scope", "user")
    has("uninstall bar: outcome ok", out, {"outcome": lambda v: v == "ok"})
    out = a.json("uninstall again", "uninstall", "bar@tack", "--scope", "user", code=1)
    has("uninstall again: not_installed", out, {"failureCode": lambda v: v == "not_installed"})
    out = a.json("marketplace remove", "marketplace", "remove", "tack", "--scope", "user")
    has("marketplace remove: outcome ok", out, {"outcome": lambda v: v == "ok"})
    rest = without_own(a.json("list", "list"))
    check("marketplace remove uninstalled foo", rest == [], rest)
    out = a.json(
        "marketplace remove again", "marketplace", "remove", "tack", "--scope", "user", code=1
    )
    has("marketplace remove again: not_configured", out,
        {"failureCode": lambda v: v == "not_configured"})  # fmt: skip


def codex_config(a: Agent) -> str:
    """Codex's config.toml; empty when there is none, as with the stand-in."""
    try:
        return (a.home / ".codex" / "config.toml").read_text()
    except FileNotFoundError:
        return ""


def codex_facts(a: Agent, mkt: Path) -> None:
    print("# codex")
    has("marketplace list is empty at first", a.json("marketplace list", "marketplace", "list"),
        {"marketplaces": lambda v: v == []})  # fmt: skip
    has("plugin list is empty at first", a.json("list", "list"),
        {"installed": lambda v: v == [], "available": lambda v: isinstance(v, list)})  # fmt: skip
    has("list takes --disable remote_plugin", a.json("list", "list", "--disable", "remote_plugin"),
        {"installed": lambda v: v == []})  # fmt: skip
    for label, again in (("marketplace add", False), ("marketplace add again", True)):
        out = a.json(label, "marketplace", "add", str(mkt))
        has(label, out, {"marketplaceName": lambda v: v == "tack", "installedRoot": is_str,
                         "alreadyAdded": lambda v, x=again: v is x})  # fmt: skip
    listed = a.json("marketplace list", "marketplace", "list")
    entries = listed.get("marketplaces") if isinstance(listed, dict) else None
    ok = isinstance(entries, list) and len(entries) == 1
    check("marketplace list has one entry", ok, listed)
    if ok:
        has(
            "marketplace list entry",
            entries[0],
            {
                "name": lambda v: v == "tack",
                "root": lambda v: Path(v).resolve() == mkt.resolve(),
                "marketplaceSource": lambda v: (
                    isinstance(v, dict) and v.get("sourceType") == "local"
                ),
            },
        )
    other = mkt.parent / "other"
    marketplace(other, ["foo"])
    a.fails_with_error_line("marketplace add another tack", "marketplace", "add", str(other))
    # With both catalogs, Codex reads its own.
    both = mkt.parent / "both"
    for rel, name in ((".claude-plugin", "claude-format"), (".agents/plugins", "codex-format")):
        (both / rel).mkdir(parents=True)
        (both / rel / "marketplace.json").write_text(json.dumps({"name": name, "plugins": []}))
    out = a.json("marketplace add with both catalogs", "marketplace", "add", str(both))
    has("marketplace add with both catalogs: its own", out,
        {"marketplaceName": lambda v: v == "codex-format"})  # fmt: skip
    a.json("marketplace remove it", "marketplace", "remove", "codex-format")
    for n in ("foo", "bar", "foo"):
        out = a.json(f"add {n}", "add", f"{n}@tack")
        has(f"add {n}", out, {"pluginId": lambda v, n=n: v == f"{n}@tack", "version": is_str,
                              "installedPath": is_str})  # fmt: skip
    a.fails_with_error_line("add a missing plugin", "add", "nope@tack")
    # There is no command to disable one, so turn it off as the user would.
    path = a.home / ".codex" / "config.toml"
    on = '[plugins."foo@tack"]\nenabled = true\n'
    config = codex_config(a)
    check("config.toml has foo@tack turned on", on in config, config)
    if on in config:
        path.write_text(config.replace(on, on.replace("true", "false")))

    def foo_enabled(label: str) -> Any:
        listed = a.json(label, "list")
        entries = listed.get("installed") if isinstance(listed, dict) else None
        return next((p.get("enabled") for p in entries or [] if p.get("name") == "foo"), None)

    got = foo_enabled("list with foo turned off")
    check("list shows foo@tack disabled", got is False, got)
    a.json("add foo while it is off", "add", "foo@tack")
    got = foo_enabled("list after adding it again")
    check("add turns a disabled plugin back on", got is True, got)
    listed = a.json("list", "list")
    installed = listed.get("installed") if isinstance(listed, dict) else None
    by_id = {p.get("pluginId"): p for p in installed or [] if isinstance(p, dict)}
    check("list shows foo@tack and bar@tack", set(by_id) == {"foo@tack", "bar@tack"}, listed)
    for pid in by_id:
        has(f"list entry {pid}", by_id[pid],
            {"name": is_str, "marketplaceName": lambda v: v == "tack", "version": is_str,
             "installed": lambda v: v is True, "enabled": is_bool})  # fmt: skip
    # Drop bar's entry: Codex stops listing it, though it is still installed.
    marketplace(mkt, ["foo"])
    shutil.rmtree(mkt / "plugins" / "bar")
    listed = a.json("list after bar's entry is gone", "list")
    ids = {p.get("pluginId") for p in (listed or {}).get("installed", [])}
    check("list hides bar@tack once its entry is gone", ids == {"foo@tack"}, ids)
    config = codex_config(a)
    check("config.toml still has bar@tack", '[plugins."bar@tack"]' in config, config)
    for label, pid in (
        ("remove bar without its entry", "bar@tack"),
        ("remove a missing", "x@tack"),
    ):
        has(label, a.json(label, "remove", pid), {"pluginId": lambda v, p=pid: v == p})
    config = codex_config(a)
    check("remove took bar@tack out of config.toml", "bar@tack" not in config, config)
    has("marketplace remove", a.json("marketplace remove", "marketplace", "remove", "tack"),
        {"marketplaceName": lambda v: v == "tack"})  # fmt: skip
    config = codex_config(a)
    check("marketplace remove left foo@tack installed", '[plugins."foo@tack"]' in config, config)
    listed = a.json("list after marketplace remove", "list")
    check("list hides foo@tack once its marketplace is gone",
          isinstance(listed, dict) and listed.get("installed") == [], listed)  # fmt: skip
    # Registering it again lists the plugin it kept, still installed (DEC-14).
    has("marketplace add after remove", a.json("marketplace add after remove", "marketplace",
        "add", str(mkt)), {"alreadyAdded": lambda v: v is False})  # fmt: skip
    listed = a.json("list after marketplace add", "list")
    installed = listed.get("installed") if isinstance(listed, dict) else None
    by_id = {p.get("pluginId"): p for p in installed or [] if isinstance(p, dict)}
    check("list shows foo@tack installed again once its marketplace is back",
          set(by_id) == {"foo@tack"} and by_id["foo@tack"].get("installed") is True,
          listed)  # fmt: skip
    a.json("marketplace remove once more", "marketplace", "remove", "tack")
    a.fails_with_error_line("marketplace remove again", "marketplace", "remove", "tack")


def claude_project_facts(a: Agent, mkt: Path) -> None:
    print("# claude, project scope")
    project = a.cwd.parent / "project"
    project.mkdir()
    a.json("marketplace add", "marketplace", "add", str(mkt), "--scope", "user")
    out = a.json("install at project scope", "install", "foo@tack", "--scope", "project",
                 cwd=project)  # fmt: skip
    has("install at project scope: outcome ok", out, {"outcome": lambda v: v == "ok"})
    try:
        settings = json.loads((project / ".claude" / "settings.json").read_text())
    except (OSError, json.JSONDecodeError) as e:
        settings = repr(e)
    check(
        "install at project scope sets enabledPlugins in the project's settings.json",
        isinstance(settings, dict) and settings.get("enabledPlugins") == {"foo@tack": True},
        settings,
    )
    for where, cwd, on in (("in the project", project, True), ("elsewhere", a.cwd, False)):
        plugins = a.json(f"list {where}", "list", cwd=cwd)
        by_id = {p.get("id"): p for p in plugins or [] if isinstance(p, dict)}
        has(f"list {where}: foo@tack at project scope, enabled and projectEnabled "
            f"{str(on).lower()}",
            by_id.get("foo@tack"),
            {"scope": lambda v: v == "project", "enabled": lambda v, e=on: v is e,
             "projectEnabled": lambda v, e=on: v is e})  # fmt: skip

    def scopes(label: str) -> list[Any]:
        listed = a.json(label, "list", cwd=project)
        return sorted(p.get("scope") for p in listed or [] if p.get("id") == "foo@tack")

    user = ("foo@tack", "--scope", "user")
    for verb in ("uninstall", "disable"):
        out = a.json(f"{verb} at user scope without an install there", verb, *user,
                     code=1, cwd=project)  # fmt: skip
        has(f"{verb} at user scope: failed", out, {"outcome": lambda v: v == "failed"})
    a.json("install at user scope too", "install", *user, cwd=project)
    found = scopes("list with both")
    check("foo@tack is listed once per scope", found == ["project", "user"], found)
    a.json("uninstall at user scope", "uninstall", *user, cwd=project)
    found = scopes("list after the uninstall")
    check("the project install stays", found == ["project"], found)
    a.json("install at user scope again", "install", *user, cwd=project)
    a.json("marketplace remove", "marketplace", "remove", "tack", "--scope", "user", cwd=a.cwd)
    found = scopes("list after marketplace remove")
    check("marketplace remove uninstalls foo@tack at both scopes", found == [], found)


def codex_project_facts(a: Agent, mkt: Path) -> None:
    """A trusted project's `[plugins."<id>"] enabled` overrides the user's;
    trust is granted the way Codex records it, in the user's config.toml."""
    print("# codex, project scope")
    trusted, untrusted = a.cwd.parent / "trusted", a.cwd.parent / "untrusted"
    for d in (trusted, untrusted):
        (d / ".codex").mkdir(parents=True)
    a.json("marketplace add", "marketplace", "add", str(mkt))
    a.json("add foo in a project", "add", "foo@tack", cwd=trusted)
    on = '[plugins."foo@tack"]\nenabled = true\n'
    off = on.replace("true", "false")
    config = codex_config(a)
    check("add records foo@tack in the user's config.toml", on in config, config)
    check("add writes nothing in the project", not (trusted / ".codex" / "config.toml").exists())
    # Edit the file Codex wrote, so the install it recorded stays.
    path = a.home / ".codex" / "config.toml"
    path.parent.mkdir(exist_ok=True)  # a stand-in writes none
    path.write_text(f'{config}\n[projects.{json.dumps(str(trusted.resolve()))}]\n'
                    'trust_level = "trusted"\n')  # fmt: skip

    def enabled(cwd: Path) -> Any:
        listed = a.json(f"list in {cwd.name}", "list", cwd=cwd)
        installed = listed.get("installed") if isinstance(listed, dict) else None
        by_id = {p.get("pluginId"): p for p in installed or [] if isinstance(p, dict)}
        return by_id.get("foo@tack", {}).get("enabled")

    for user, project, want in (
        (True, "enabled = false\n", False),
        (False, "enabled = true\n", True),
        (True, "", True),
        (False, "", False),
    ):
        path.write_text(path.read_text().replace(off if user else on, on if user else off))
        for d in (trusted, untrusted):
            (d / ".codex" / "config.toml").write_text(f'[plugins."foo@tack"]\n{project}')
        what = f"`{project.strip()}`" if project else "table without `enabled`"
        got = enabled(trusted)
        check(f"a trusted project's {what} over the user's {str(user).lower()}: "
              f"enabled {str(want).lower()}", got is want, got)  # fmt: skip
        got = enabled(untrusted)
        check(f"an untrusted project's {what} leaves the user's {str(user).lower()}",
              got is user, got)  # fmt: skip


def agy_facts(a: Agent, mkt: Path) -> None:
    print("# agy")
    base = mkt.parent
    config = a.home / ".gemini" / "config"

    def plugin(at: str, *manifests: tuple[str, str], **files: str) -> Path:
        d = base / "src" / at
        for rel, text in (*manifests, *files.items()):
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            (d / rel).write_text(text)
        return d

    def named(name: str, **more: Any) -> str:
        return json.dumps({"name": name, **more})

    def listed(label: str, cwd: Path | None = None) -> dict[str, dict[str, Any]]:
        out = a.json(label, "list", cwd=cwd)
        check(f"{label}: an array of objects",
              isinstance(out, list) and all(isinstance(p, dict) for p in out), out)  # fmt: skip
        return {p.get("name", ""): p for p in out or []}

    def says(label: str, *args: str, ok: bool) -> None:
        rc, out, err = a.run(*args, as_json=False)
        if ok:
            check(f"{label}: exits 0", rc == 0, (rc, err))
            return
        last = (err.strip().splitlines() or [""])[-1]
        check(f"{label}: exits 1 with `Error: …` on stderr",
              rc == 1 and last.startswith("Error: "), (rc, out[:100], last))  # fmt: skip

    check("list is [] at first", listed("list") == {})
    check("list makes ~/.gemini/config", config.is_dir())

    order = (".antigravity-plugin/plugin.json", ".gemini-plugin/plugin.json", "plugin.json",
             "gemini-extension.json", ".claude-plugin/plugin.json")  # fmt: skip
    for i, rel in enumerate(order):
        name = f"first-{i}"
        after = [(later, named("later")) for later in order[i + 1 :]]
        says(f"install by {rel}", "install", str(plugin(name, (rel, named(name)), *after)), ok=True)
    found = listed("list after them")
    check("each plugin has the name in the first manifest there is",
          set(found) == {f"first-{i}" for i in range(len(order))}, set(found))  # fmt: skip
    for name in found:
        says(f"uninstall {name}", "uninstall", name, ok=True)

    claude, good = ".claude-plugin/plugin.json", (".claude-plugin/plugin.json", named("bad"))
    for label, d in (
        ("nameless", plugin("nameless", ("plugin.json", "{}"), good)),
        ("broken", plugin("broken", ("plugin.json", "not JSON"), good)),
        ("a name that isn't a string", plugin("number", (claude, '{"name": 5}'))),
        ("only Codex's manifest", plugin("codexs", (".codex-plugin/plugin.json", named("bad")))),
        ("no manifest", plugin("none", ("README.md", "hello"))),
        ("no directory", base / "src" / "nowhere"),
    ):
        says(f"install refuses {label}", "install", str(d), ok=False)
    check("nothing is installed from them", listed("list after the refusals") == {})

    foo = plugin("foo", (claude, named("foo", version="1.3.0")), ("one.md", "one"))
    says("install foo", "install", str(foo), ok=True)
    where = config / "plugins" / "foo"
    has("list entry foo", listed("list with foo").get("foo"),
        {"enabled": lambda v: v is True, "version": lambda v: v == "1.3.0",
         "source": lambda v: v == "claude-code",
         "path": lambda v: Path(v).resolve() == where.resolve()})  # fmt: skip
    project = base / "project"
    (project / ".agents" / "plugins" / "local").mkdir(parents=True)
    (project / ".agents" / "plugins" / "local" / "plugin.json").write_text(named("local"))
    check("a project's plugins aren't listed",
          set(listed("list in a project", cwd=project)) == {"foo"})  # fmt: skip

    says("disable foo", "disable", "foo", ok=True)
    check("foo is off", listed("list with foo off").get("foo", {}).get("enabled") is False)
    (where / "mine.md").write_text("an edit")
    other = plugin("other", ("plugin.json", named("foo")), ("two.md", "two"))
    says("install another foo", "install", str(other), ok=True)
    names = {p.name for p in where.iterdir()}
    check("it replaces foo whole", "two.md" in names and not {"one.md", "mine.md"} & names, names)
    check("foo is still off", listed("list after it").get("foo", {}).get("enabled") is False)
    says("install a broken foo", "install", str(plugin("broken-foo", ("plugin.json", "{"))),
         ok=False)  # fmt: skip
    check("a refused install leaves the old one", (where / "two.md").exists())
    says("uninstall foo", "uninstall", "foo", ok=True)
    says("uninstall foo again", "uninstall", "foo", ok=False)
    says("install foo once more", "install", str(foo), ok=True)
    check("uninstalling forgot it was off",
          listed("list once more").get("foo", {}).get("enabled") is True)  # fmt: skip

    upper = plugin("upper", (claude, named("FOO")))
    same = (config / "plugins" / "FOO").exists()  # whether this file system ignores case
    says("install FOO", "install", str(upper), ok=True)
    want = {"FOO"} if same else {"foo", "FOO"}
    found = listed("list with FOO")
    check(f"FOO {'replaces' if same else 'is beside'} foo", set(found) == want, set(found))
    says("uninstall foo, where FOO is", "uninstall", "foo", ok=True)
    check("which is gone", "foo" not in listed("list at the end"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--claude", default=shutil.which("claude"))
    parser.add_argument("--codex", default=shutil.which("codex"))
    parser.add_argument("--agy", default=shutil.which("agy"))
    args = parser.parse_args()
    exes = {"claude": args.claude, "codex": args.codex, "agy": args.agy}
    if not any(exes.values()):
        print("needs `claude`, `codex` or `agy` (on PATH, or by its option)", file=sys.stderr)
        return 2
    for exe in filter(None, exes.values()):
        print(subprocess.run([exe, "--version"], capture_output=True, text=True).stdout.strip())
    skipped = [f"`{cli}`" for cli, exe in exes.items() if not exe]
    with tempfile.TemporaryDirectory(prefix="tack-agent-facts-") as tmp:
        base = Path(tmp)
        for name, exe, facts in (("claude", args.claude, claude_facts),
                                 ("claude-project", args.claude, claude_project_facts),
                                 ("codex", args.codex, codex_facts),
                                 ("codex-project", args.codex, codex_project_facts),
                                 ("agy", args.agy, agy_facts)):  # fmt: skip
            if not exe:
                continue
            home, cwd, mkt = base / name / "home", base / name / "data", base / name / "mkt"
            for d in (home, cwd):
                d.mkdir(parents=True)
            marketplace(mkt, ["foo", "bar"])
            facts(Agent(exe, home, cwd), mkt)
    if skipped:
        print(f"\nskipped, as it isn't there: {', '.join(skipped)}")
    print(f"\n{len(failures)} fact(s) failed" if failures else "\nevery fact checked holds")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
