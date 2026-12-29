"""`sync`'s plugin pass (design.md §9 *Deploying*, *Plugin ownership*),
against the stand-in agents, with selections loaded through the manifest."""

from __future__ import annotations

import dataclasses
import json
import os
import shlex
import shutil
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tack import agents, cli, config, deploy, edit, plugins, sync, text, update
from tack.config import Config
from tack.deploy import Install
from tests.helpers import (
    Elsewhere,
    commit,
    configure,
    elsewhere,
    folder_only,
    link,
    load,
    market,
    repo,
    skill,
    tree,
    write,
)
from tests.standin import Call, Standins

WHEN = datetime(2026, 10, 5, 12, 0, 0, tzinfo=UTC)
NPM = {"source": "npm", "package": "@acme/x"}
SHA = "0123456789abcdef0123456789abcdef01234567"


@pytest.fixture(autouse=True)
def never_enables_or_disables(standins: Standins) -> Iterator[None]:
    """tack never enables or disables a plugin (DEC-5), in any test here."""
    yield
    assert not [c for c in standins.calls() if c.args[1:2] in (["enable"], ["disable"])]


def source(home: Path, name: str, *plugin_names: str, entries: tuple[Any, ...] = ()) -> Path:
    """A `path` source at `~/<name>` with an empty skills directory and a
    catalog listing each plugin (with its files under `plugins/<plugin>`),
    then `entries` as they are."""
    root = home / name
    (root / "skills").mkdir(parents=True, exist_ok=True)
    for p in plugin_names:
        write(root / "plugins" / p / ".claude-plugin" / "plugin.json", json.dumps({"name": p}))
        write(root / "plugins" / p / "skills" / p / "SKILL.md", f"The {p} skill.\n")
    listed = [
        {"name": p, "source": f"./plugins/{p}", "description": f"The {p} plugin", "version": "1.0"}
        for p in plugin_names
    ]
    return market(root, *listed, *entries)


def run(cfg: Config, **kw: Any) -> sync.Result:
    return sync.sync(cfg, now=WHEN, **kw)


def listing(c: Call) -> bool:
    return "list" in c.args[1:3]


def ran(standins: Standins, cli_name: str | None = None, *, since: int = 0) -> list[str]:
    """The commands the stand-ins ran but `list` ones, as command lines."""
    calls = standins.calls(cli_name) if cli_name else standins.calls()[since:]
    return [shlex.join([c.cli, *c.args]) for c in calls if not listing(c)]


def changes(result: sync.Result) -> list[tuple[str, str | None, str]]:
    return [(c.action, c.harness or c.source, c.detail) for c in result.changes]


def installed(standins: Standins, cli_name: str) -> dict[str, dict[str, Any]]:
    """The installs a stand-in holds, by plugin id, then by scope."""
    return standins.state()[cli_name]["plugins"]


def registered(standins: Standins, cli_name: str) -> dict[str, dict[str, Any]]:
    return standins.state()[cli_name]["marketplaces"]


def record(cfg: Config) -> dict[str, dict[str, Install]]:
    return deploy.load_record(cfg.paths).plugins


def h(directory: Path) -> str:
    return plugins.tree_hash(directory)


def claude(*args: str) -> str:
    return shlex.join(["claude", "plugin", *args, "--scope", "user", "--json"])


def codex(*args: str) -> str:
    return shlex.join(["codex", "plugin", *args, "--json"])


# --- a first sync, and a second ---------------------------------------------------------


def test_a_first_sync_registers_and_installs_and_a_second_changes_nothing(
    home: Path, standins: Standins
) -> None:
    one = source(home, "one", "a", "b")
    cfg = configure(home, "one", one="*")
    m = cfg.paths.marketplace_dir

    result = run(cfg)

    assert result.problems == []
    assert ran(standins, "claude") == [
        claude("marketplace", "add", str(m)),
        claude("install", "a@tack"),
        claude("install", "b@tack"),
    ]
    assert ran(standins, "codex") == [
        codex("marketplace", "add", str(m)),
        codex("add", "a@tack"),
        codex("add", "b@tack"),
    ]
    # Each harness is listed before any step runs in it, and Claude Code goes first.
    assert [(c.cli, listing(c)) for c in standins.calls()] == [
        ("claude", True), ("claude", True), ("claude", False), ("claude", False),
        ("claude", False), ("codex", True), ("codex", True), ("codex", False),
        ("codex", False), ("codex", False),
    ]  # fmt: skip
    assert changes(result) == [
        ("copy", "one", f"a from {text.tilde(one / 'plugins' / 'a')}"),
        ("copy", "one", f"b from {text.tilde(one / 'plugins' / 'b')}"),
        ("write", None, text.tilde(m / plugins.CATALOG)),
        ("register", "claude-code", claude("marketplace", "add", str(m))),
        ("install", "claude-code", claude("install", "a@tack")),
        ("install", "claude-code", claude("install", "b@tack")),
        ("register", "codex", codex("marketplace", "add", str(m))),
        ("install", "codex", codex("add", "a@tack")),
        ("install", "codex", codex("add", "b@tack")),
    ]
    assert [c.source for c in result.changes[3:]] == [None, "one", "one", None, "one", "one"]

    # The copies, and tack's catalog keeping the upstream fields.
    for p in ("a", "b"):
        assert tree(m / "plugins" / p) == tree(one / "plugins" / p)
    assert json.loads((m / plugins.CATALOG).read_text()) == {
        "name": "tack",
        "owner": {"name": "tack"},
        "plugins": [
            {
                "name": p,
                "source": f"./plugins/{p}",
                "description": f"The {p} plugin",
                "version": "1.0",
            }
            for p in ("a", "b")
        ],
    }
    # What each agent has, and the record.
    for cli_name in ("claude", "codex"):
        assert set(installed(standins, cli_name)) == {"a@tack", "b@tack"}
        assert registered(standins, cli_name)["tack"]["location"] == str(m)
    data = json.loads((cfg.paths.state_dir / deploy.RECORD).read_text())
    assert data["version"] == 1
    expected = {p: {"source": "one", "hash": h(one / "plugins" / p)} for p in ("a", "b")}
    assert data["plugins"] == {"claude-code": expected, "codex": expected}

    # A second sync runs only the `list` commands and changes nothing.
    before, calls = tree(home), len(standins.calls())
    again = run(cfg)
    assert (again.changes, again.problems) == ([], [])
    assert len(standins.calls()) == calls + 4
    assert ran(standins, since=calls) == []
    assert tree(home) == before


# --- changed files, and what the record knows ----------------------------------------------


def test_a_changed_file_refreshes_the_copy_and_reinstalls_in_codex_only(
    home: Path, standins: Standins
) -> None:
    one = source(home, "one", "a", "b")
    cfg = configure(home, "one", one="*")
    run(cfg)
    old = h(one / "plugins" / "a")
    write(one / "plugins" / "a" / "skills" / "a" / "SKILL.md", "Changed.\n")
    calls = len(standins.calls())

    result = run(cfg)

    assert result.problems == []
    assert ran(standins, since=calls) == [codex("add", "a@tack")]
    assert [(a, w) for a, w, _ in changes(result)] == [("copy", "one"), ("reinstall", "codex")]
    m = cfg.paths.marketplace_dir
    assert (m / "plugins" / "a" / "skills" / "a" / "SKILL.md").read_text() == "Changed.\n"
    new = h(one / "plugins" / "a")
    assert record(cfg)["codex"]["a"] == Install("one", new)
    # Claude Code loads the copy in place; its record keeps the hash it was installed from.
    assert record(cfg)["claude-code"]["a"] == Install("one", old)


def test_a_stale_recorded_hash_reinstalls_in_codex(home: Path, standins: Standins) -> None:
    one = source(home, "one", "a", "b")
    cfg = configure(home, "one", one="*")
    run(cfg)
    rec = deploy.load_record(cfg.paths)
    rec.plugins["codex"]["a"] = Install("one", "stale")
    rec.plugins["claude-code"]["a"] = Install("one", "stale")
    deploy.save_record(cfg.paths, rec)
    calls = len(standins.calls())

    result = run(cfg)

    assert ran(standins, since=calls) == [codex("add", "a@tack")]
    assert changes(result) == [("reinstall", "codex", codex("add", "a@tack"))]
    assert record(cfg)["codex"]["a"] == Install("one", h(one / "plugins" / "a"))
    assert record(cfg)["claude-code"]["a"] == Install("one", "stale")


def test_installed_but_unrecorded_plugins(home: Path, standins: Standins) -> None:
    # Recorded with no command in Claude Code; reinstalled in Codex, since
    # its copy's age is unknown.
    one = source(home, "one", "a", "b")
    cfg = configure(home, "one", one="*")
    run(cfg)
    deploy.save_record(cfg.paths, deploy.Record(deploy.load_record(cfg.paths).links))
    calls = len(standins.calls())

    result = run(cfg)

    assert result.problems == []
    assert ran(standins, since=calls) == [codex("add", "a@tack"), codex("add", "b@tack")]
    assert [a for a, _, _ in changes(result)] == ["reinstall", "reinstall"]
    expected = {p: Install("one", h(one / "plugins" / p)) for p in ("a", "b")}
    assert record(cfg) == {"claude-code": expected, "codex": expected}


def test_a_recorded_plugin_follows_its_source(home: Path, standins: Standins) -> None:
    # The same files from another source: recorded from there, nothing reinstalled.
    source(home, "one", "a")
    two = home / "two"
    shutil.copytree(home / "one", two)
    run(configure(home, "one", "two", one=["a"]))
    calls = len(standins.calls())
    cfg = configure(home, "one", "two", two=["a"])
    result = run(cfg)
    assert ran(standins, since=calls) == []
    assert [a for a, _, _ in changes(result)] == []
    assert record(cfg)["codex"]["a"] == Install("two", h(two / "plugins" / "a"))
    assert record(cfg)["claude-code"]["a"].source == "two"


# --- deselecting -----------------------------------------------------------------------------


def test_deselecting_one_plugin_uninstalls_it_and_drops_its_copy(
    home: Path, standins: Standins
) -> None:
    source(home, "one", "a", "b")
    run(configure(home, "one", one="*"))
    m = home / ".local" / "share" / "tack" / "marketplace"
    calls = len(standins.calls())

    cfg = configure(home, "one", one=["a"])
    result = run(cfg)

    assert result.problems == []
    assert ran(standins, since=calls) == [claude("uninstall", "b@tack"), codex("remove", "b@tack")]
    assert changes(result) == [
        ("write", None, text.tilde(m / plugins.CATALOG)),
        ("uninstall", "claude-code", claude("uninstall", "b@tack")),
        ("uninstall", "codex", codex("remove", "b@tack")),
        ("delete", None, text.tilde(m / "plugins" / "b")),
    ]
    assert [c.source for c in result.changes[1:3]] == ["one", "one"]
    assert set(record(cfg)["claude-code"]) == set(record(cfg)["codex"]) == {"a"}
    assert set(plugins.copies(cfg.paths)) == {"a"}
    assert set(installed(standins, "claude")) == set(installed(standins, "codex")) == {"a@tack"}


def test_deselecting_the_last_plugin_unregisters_then_deletes_the_marketplace(
    home: Path, standins: Standins
) -> None:
    source(home, "one", "a")
    cfg = configure(home, "one", one="*")
    run(cfg)
    m = cfg.paths.marketplace_dir
    calls = len(standins.calls())

    result = run(configure(home, "one"))

    assert result.problems == []
    # Uninstall before unregister in both: Codex's `marketplace remove` leaves plugins installed.
    assert ran(standins, since=calls) == [
        claude("uninstall", "a@tack"),
        claude("marketplace", "remove", "tack"),
        codex("remove", "a@tack"),
        codex("marketplace", "remove", "tack"),
    ]
    assert changes(result)[-1] == ("delete", None, text.tilde(m))
    assert [a for a, _, _ in changes(result)] == [
        "write", "uninstall", "unregister", "uninstall", "unregister", "delete",
    ]  # fmt: skip
    assert not os.path.lexists(m)
    assert record(cfg) == {}
    assert "plugins" not in json.loads((cfg.paths.state_dir / deploy.RECORD).read_text())
    for cli_name in ("claude", "codex"):
        assert installed(standins, cli_name) == registered(standins, cli_name) == {}

    # Then nothing is involved: no call at all.
    calls = len(standins.calls())
    again = run(configure(home, "one"))
    assert (again.changes, again.problems) == ([], [])
    assert len(standins.calls()) == calls


def test_a_failed_unregister_leaves_a_catalog_matching_the_remaining_copies(
    home: Path, standins: Standins
) -> None:
    source(home, "one", "a")
    cfg = configure(home, "one", one="*")
    assert run(cfg).problems == []
    m = cfg.paths.marketplace_dir
    assert set(plugins.copies(cfg.paths)) == {"a"}
    standins.fail("codex", ["plugin", "marketplace", "remove", "tack"], "busy")
    calls = len(standins.calls())

    result = run(configure(home, "one"))

    (problem,) = result.problems
    assert (problem.kind, problem.harness, problem.message) == (
        "agent",
        "codex",
        "unregistering tack's marketplace failed: busy",
    )
    assert changes(result)[0] == ("write", None, text.tilde(m / plugins.CATALOG))
    assert ran(standins, since=calls) == [
        claude("uninstall", "a@tack"),
        claude("marketplace", "remove", "tack"),
        codex("remove", "a@tack"),
        codex("marketplace", "remove", "tack"),
    ]
    assert m.is_dir()
    assert (
        set(plugins.copies(cfg.paths))
        == {p["name"] for p in json.loads((m / plugins.CATALOG).read_text())["plugins"]}
        == set()
    )
    assert record(cfg) == {}
    assert "tack" in registered(standins, "codex")
    for cli_name in ("claude", "codex"):
        assert installed(standins, cli_name) == {}


def test_a_plugin_limited_to_codex_leaves_claude_code_unregistered(
    home: Path, standins: Standins
) -> None:
    source(home, "one", "a")
    cfg = configure(home, "one", one=[{"name": "a", "harnesses": ["codex"]}])
    result = run(cfg)
    assert result.problems == []
    assert standins.calls("claude") == []  # not involved: nothing targets it yet
    assert ran(standins, "codex") == [
        codex("marketplace", "add", str(cfg.paths.marketplace_dir)),
        codex("add", "a@tack"),
    ]
    again = run(cfg)  # the marketplace exists now, so Claude Code is listed, no more
    assert (again.changes, again.problems) == ([], [])
    assert ran(standins, "claude") == []
    assert registered(standins, "claude") == {}
    assert set(record(cfg)) == {"codex"}

    # Limiting a plugin installed in both to Codex takes it out of Claude Code.
    run(configure(home, "one", one="*"))
    calls = len(standins.calls())
    run(cfg)
    assert ran(standins, since=calls) == [
        claude("uninstall", "a@tack"),
        claude("marketplace", "remove", "tack"),
    ]
    assert set(installed(standins, "codex")) == {"a@tack"}
    assert registered(standins, "claude") == {}


def test_hidden_and_vanished_installs_when_deselected(home: Path, standins: Standins) -> None:
    source(home, "one", "a", "b")
    run(configure(home, "one", one="*"))
    # Claude Code's `b` was uninstalled by hand: its list doesn't show it.
    state = standins.state()
    del state["claude"]["plugins"]["b@tack"]
    (standins.directory / "state.json").write_text(json.dumps(state))
    calls = len(standins.calls())

    cfg = configure(home, "one", one=["a"])
    result = run(cfg)

    # Claude Code's is forgotten with no command; Codex's is uninstalled.
    assert ran(standins, since=calls) == [codex("remove", "b@tack")]
    assert result.problems == []
    assert set(record(cfg)["claude-code"]) == set(record(cfg)["codex"]) == {"a"}
    assert set(installed(standins, "codex")) == {"a@tack"}


def test_codex_list_hides_a_recorded_plugin(home: Path, standins: Standins) -> None:
    # A plugin the record lists but `codex plugin list` doesn't show (its
    # catalog entry is gone) is uninstalled when deselected.
    source(home, "one", "a", "b")
    cfg = configure(home, "one", one="*")
    run(cfg)
    m = cfg.paths.marketplace_dir
    catalog_file = m / plugins.CATALOG
    doc = json.loads(catalog_file.read_text())
    doc["plugins"] = [p for p in doc["plugins"] if p["name"] != "b"]
    catalog_file.write_text(json.dumps(doc))
    shown = agents.inventory("codex", cfg.paths)
    assert isinstance(shown, agents.Inventory)
    assert [p.name for p in shown.plugins] == ["a"]
    calls = len(standins.calls())

    run(configure(home, "one", one=["a"]))

    assert codex("remove", "b@tack") in ran(standins, since=calls)
    assert set(installed(standins, "codex")) == {"a@tack"}


# --- what tack leaves alone -----------------------------------------------------------


def test_a_disabled_plugin_is_neither_installed_again_nor_enabled(
    home: Path, standins: Standins
) -> None:
    source(home, "one", "a")
    cfg = configure(home, "one", one="*")
    run(cfg)
    standins.plugin("claude", "a@tack", enabled=False)
    standins.plugin("codex", "a@tack", enabled=False)
    calls = len(standins.calls())
    result = run(cfg)
    assert (result.changes, result.problems) == ([], [])
    assert ran(standins, since=calls) == []
    assert installed(standins, "claude")["a@tack"]["user"]["enabled"] is False
    assert installed(standins, "codex")["a@tack"]["user"]["enabled"] is False


@pytest.mark.parametrize("unregistered", [False, True])
def test_a_changed_plugin_off_in_codex_is_reinstalled_once_it_is_on(
    home: Path, standins: Standins, unregistered: bool
) -> None:
    one = source(home, "one", "a")
    cfg = configure(home, "one", one="*")
    run(cfg)
    before = record(cfg)["codex"]["a"].hash
    standins.plugin("codex", "a@tack", enabled=False)
    write(one / "plugins" / "a" / "skills" / "a" / "SKILL.md", "Changed.\n")
    if unregistered:
        assert agents.run(agents.unregister("codex"), cfg.paths).ok
    calls = len(standins.calls())

    first, second = run(cfg), run(cfg)

    assert (first.problems, second.problems, second.changes) == ([], [], [])
    assert h(cfg.paths.marketplace_dir / "plugins" / "a") == h(one / "plugins" / "a") != before
    market_add = codex("marketplace", "add", str(cfg.paths.marketplace_dir))
    assert ran(standins, since=calls) == ([market_add] if unregistered else [])
    assert installed(standins, "codex")["a@tack"]["user"]["enabled"] is False
    assert record(cfg)["codex"]["a"].hash == before

    standins.plugin("codex", "a@tack", enabled=True)
    calls = len(standins.calls())
    result = run(cfg)

    assert [c.action for c in result.changes] == ["reinstall"]
    assert ran(standins, since=calls) == [codex("add", "a@tack")]
    assert record(cfg)["codex"]["a"].hash == h(one / "plugins" / "a")


def test_a_claude_code_install_at_another_scope_is_not_tacks(
    home: Path, standins: Standins
) -> None:
    source(home, "one", "a")
    standins.plugin("claude", "a@tack", scope="project")
    cfg = configure(home, "one", one="*")
    run(cfg)
    assert claude("install", "a@tack") in ran(standins, "claude")
    assert set(installed(standins, "claude")["a@tack"]) == {"project", "user"}

    # The user install is there now, so a second sync has nothing to do.
    calls = len(standins.calls())
    assert run(cfg).changes == []
    assert ran(standins, since=calls) == []


@pytest.mark.parametrize("adopt", [False, True])
def test_a_foreign_tack_marketplace_is_a_conflict(
    home: Path, standins: Standins, adopt: bool
) -> None:
    source(home, "one", "a")
    elsewhere = home / "elsewhere"
    market(elsewhere, name="tack")
    standins.marketplace("codex", "tack", elsewhere)
    # Another marketplace's plugin, in both: never touched.
    for cli_name in ("claude", "codex"):
        standins.marketplace(cli_name, "other", "acme/other", kind="github", plugins=["z"])
        standins.plugin(cli_name, "z@other")
    cfg = configure(home, "one", one="*")

    result = run(cfg, adopt=adopt)

    (problem,) = result.problems
    assert (problem.kind, problem.harness) == ("conflict", "codex")
    assert text.tilde(elsewhere) in problem.message
    assert ran(standins, "codex") == []
    assert set(installed(standins, "claude")) == {"a@tack", "z@other"}
    assert registered(standins, "codex")["tack"]["location"] == str(elsewhere)
    assert set(record(cfg)) == {"claude-code"}

    # Deselecting everything uninstalls tack's only.
    run(configure(home, "one"))
    for cli_name in ("claude", "codex"):
        assert set(installed(standins, cli_name)) == {"z@other"}
        assert "other" in registered(standins, cli_name)
    assert not [line for line in ran(standins) if "other" in line]


def test_a_foreign_tack_makes_the_cli_exit_1(home: Path, standins: Standins) -> None:
    # The manifest selects no plugin, but the record lists one in Codex.
    cfg = configure(home, "one")
    (home / "one" / "skills").mkdir(parents=True)
    deploy.save_record(cfg.paths, deploy.Record({}, {"codex": {"a": Install("one", "h")}}))
    standins.marketplace("codex", "tack", home / "elsewhere")
    assert cli.main(["sync", "--no-commit"]) == 1
    assert ran(standins) == []
    assert standins.calls("claude") == []
    assert record(cfg) == {"codex": {"a": Install("one", "h")}}


# --- missing and failing agents ----------------------------------------------------------


def test_a_missing_cli_where_a_plugin_goes(home: Path, standins: Standins) -> None:
    one = source(home, "one", "a")
    skill(one / "skills", "s")
    folder_only(home, standins, "codex")
    cfg = configure(home, "one", one="*")

    result = run(cfg)

    (problem,) = result.problems
    assert (problem.kind, problem.harness) == ("agent", "codex")
    assert "`codex` isn't on PATH" in problem.message
    assert (home / ".claude" / "skills" / "s").is_symlink()  # the skills still link
    assert (home / ".agents" / "skills" / "s").is_symlink()
    assert set(installed(standins, "claude")) == {"a@tack"}
    assert set(record(cfg)) == {"claude-code"}


def test_a_missing_cli_nothing_targets(
    home: Path, standins: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    source(home, "one", "a")
    standins.remove("codex")
    tried: list[agents.Command] = []
    real = agents.run

    def spy(command: agents.Command, paths: Any) -> agents.Outcome:
        tried.append(command)
        return real(command, paths)

    monkeypatch.setattr(agents, "run", spy)
    result = run(configure(home, "one", one=[{"name": "a", "harnesses": ["claude-code"]}]))
    assert result.problems == []
    assert {c.harness for c in tried} == {"claude-code"}

    # Once the marketplace exists Codex is involved, and its missing CLI is passed over.
    tried.clear()
    result = run(configure(home, "one", one=[{"name": "a", "harnesses": ["claude-code"]}]))
    assert result.problems == []
    assert [c.kind for c in tried if c.harness == "codex"] == ["list"]


def test_a_failed_install(home: Path, standins: Standins) -> None:
    source(home, "one", "a", "b")
    standins.fail("codex", ["plugin", "add", "a@tack"], "the cache is read-only")
    cfg = configure(home, "one", one="*")

    result = run(cfg)

    (problem,) = result.problems
    assert (problem.kind, problem.source, problem.harness) == ("agent", "one", "codex")
    assert problem.message == "installing a failed: the cache is read-only"
    assert ("install", "codex", codex("add", "a@tack")) not in changes(result)
    assert set(installed(standins, "codex")) == {"b@tack"}
    assert set(record(cfg)["codex"]) == {"b"}
    assert set(record(cfg)["claude-code"]) == {"a", "b"}


def test_a_failed_list_stops_that_harness(home: Path, standins: Standins) -> None:
    source(home, "one", "a")
    standins.fail("claude", ["plugin", "list"], "not logged in")
    cfg = configure(home, "one", one="*")

    result = run(cfg)

    (problem,) = result.problems
    assert (problem.kind, problem.harness) == ("agent", "claude-code")
    assert problem.message == "listing its plugins failed: not logged in"
    assert [c.args[:2] for c in standins.calls("claude")] == [["plugin", "list"]]
    assert set(installed(standins, "codex")) == {"a@tack"}
    assert set(record(cfg)) == {"codex"}


def test_a_failed_uninstall_keeps_the_copy_and_the_record(home: Path, standins: Standins) -> None:
    source(home, "one", "a", "b")
    run(configure(home, "one", one="*"))
    standins.fail("claude", ["plugin", "uninstall", "b@tack"], "busy")
    cfg = configure(home, "one", one=["a"])

    result = run(cfg)

    (problem,) = result.problems
    assert (problem.kind, problem.source, problem.message) == (
        "agent",
        "one",
        "uninstalling b failed: busy",
    )
    assert set(record(cfg)["claude-code"]) == {"a", "b"}
    assert set(record(cfg)["codex"]) == {"a"}
    assert set(plugins.copies(cfg.paths)) == {"a", "b"}


# --- collisions, and plugins tack can't deploy ------------------------------------------------


def test_collisions_deploy_neither_and_leave_the_name_as_it_was(
    home: Path, standins: Standins
) -> None:
    source(home, "one", "a", "x")
    source(home, "two", "x")
    cfg = configure(home, "one", "two", one=["x"], two=["x"])
    result = run(cfg)
    assert [(p.kind, p.path) for p in result.problems] == [("collision", cfg.manifest)]
    assert result.problems[0].message.startswith("plugin 'x' is selected from sources one, two")
    assert ran(standins) == [  # registered, as a selected plugin targets each harness
        claude("marketplace", "add", str(cfg.paths.marketplace_dir)),
        codex("marketplace", "add", str(cfg.paths.marketplace_dir)),
    ]
    assert plugins.copies(cfg.paths) == {}

    # An earlier copy, catalog entry and installs of that name are left as they were.
    cfg = configure(home, "one", "two", one=["a", "x"])
    run(cfg)
    m = cfg.paths.marketplace_dir
    write(home / "one" / "plugins" / "x" / "skills" / "x" / "SKILL.md", "Changed.\n")
    before = (tree(m), record(cfg)["codex"]["x"])
    calls = len(standins.calls())
    cfg = configure(home, "one", "two", one=["a", "x"], two=["x"])
    result = run(cfg)
    assert [p.kind for p in result.problems] == ["collision"]
    assert result.changes == []
    assert ran(standins, since=calls) == []
    assert (tree(m), record(cfg)["codex"]["x"]) == before
    for cli_name in ("claude", "codex"):
        assert set(installed(standins, cli_name)) == {"a@tack", "x@tack"}


def test_claude_code_stays_registered_while_a_kept_plugin_is_installed(
    home: Path, standins: Standins
) -> None:
    # `x` collides in Codex only, and Claude Code still has it: unregistering
    # there would uninstall it (DEC-13).
    source(home, "one", "x")
    source(home, "two", "x")
    run(configure(home, "one", "two", one=["x"]))
    calls = len(standins.calls())
    only_codex = [{"name": "x", "harnesses": ["codex"]}]
    result = run(configure(home, "one", "two", one=only_codex, two=only_codex))
    assert [p.kind for p in result.problems] == ["collision"]
    assert ran(standins, since=calls) == []
    assert "tack" in registered(standins, "claude")
    assert set(installed(standins, "claude")) == {"x@tack"}


def test_plugins_tack_cannot_deploy(home: Path, standins: Standins) -> None:
    source(home, "one", "a", entries=({"name": "n", "source": NPM},))
    broken = home / "broken"
    (broken / "skills").mkdir(parents=True)
    write(broken / ".claude-plugin" / "marketplace.json", "{")
    cfg = configure(home, "one", "broken", one="*", broken="*")

    result = run(cfg)

    catalog_file = home / "one" / ".claude-plugin" / "marketplace.json"
    assert [(p.kind, p.source, p.path) for p in result.problems] == [
        ("source", "one", catalog_file),
        ("source", "broken", broken / ".claude-plugin" / "marketplace.json"),
    ]
    n, b = (p.message for p in result.problems)
    assert n == "plugin 'n' can't be deployed: `npm` sources can't be pinned"
    assert b.startswith(str(broken / ".claude-plugin" / "marketplace.json"))
    for cli_name in ("claude", "codex"):
        assert set(installed(standins, cli_name)) == {"a@tack"}
    assert set(plugins.copies(cfg.paths)) == {"a"}


def test_a_broken_plugin_fails_alone_and_keeps_its_copy_and_installs(
    home: Path, standins: Standins
) -> None:
    one = source(home, "one", "a", "b")
    elsewhere = write(home / "shared" / "notes.md", "Shared notes.\n")
    link(one / "plugins" / "b" / "notes.md", elsewhere)
    cfg = configure(home, "one", one="*")
    run(cfg)
    copy_b = cfg.paths.marketplace_dir / "plugins" / "b" / "notes.md"
    assert not copy_b.is_symlink()
    assert copy_b.read_text() == "Shared notes.\n"

    write(one / "plugins" / "a" / "skills" / "a" / "SKILL.md", "Changed.\n")
    link(one / "plugins" / "a" / "dangling", home / "nowhere")
    write(one / "plugins" / "b" / "skills" / "b" / "SKILL.md", "Changed too.\n")
    before = (tree(cfg.paths.marketplace_dir / "plugins" / "a"), record(cfg)["codex"]["a"])
    calls = len(standins.calls())

    result = run(cfg)

    (problem,) = result.problems
    assert (problem.kind, problem.source, problem.path) == ("source", "one", one / "plugins" / "a")
    assert "dangling is a link to nowhere" in problem.message
    assert ran(standins, since=calls) == [codex("add", "b@tack")]  # a is left alone
    assert (tree(cfg.paths.marketplace_dir / "plugins" / "a"), record(cfg)["codex"]["a"]) == before
    for cli_name in ("claude", "codex"):
        assert set(installed(standins, cli_name)) == {"a@tack", "b@tack"}


# --- sources that keep their plugins (DEC-12) ------------------------------------------------


@pytest.mark.parametrize("broken", ["missing-path", "broken-catalog", "missing-skills"])
def test_an_unavailable_path_source_keeps_its_recorded_plugins(
    home: Path, standins: Standins, broken: str
) -> None:
    one = source(home, "one", "a", "b")
    cfg = configure(home, "one", one="*")
    assert run(cfg).problems == []
    m = cfg.paths.marketplace_dir
    before = tree(m), record(cfg), (cfg.paths.state_dir / deploy.RECORD).read_bytes()
    moved = home / "one-moved"
    if broken == "missing-path":
        one.rename(moved)
    elif broken == "missing-skills":
        (one / "skills").rmdir()
    else:
        write(one / ".claude-plugin" / "marketplace.json", "{")
    calls = len(standins.calls())
    cfg = configure(home, "one", one=["a"])  # b is deselected while the source is unavailable

    result = run(cfg)

    assert [(p.kind, p.source) for p in result.problems] == [("source", "one")]
    if broken == "broken-catalog":
        assert result.problems[0].path == one / ".claude-plugin" / "marketplace.json"
    assert (tree(m), record(cfg), (cfg.paths.state_dir / deploy.RECORD).read_bytes()) == before
    for cli_name in ("claude", "codex"):
        assert set(installed(standins, cli_name)) == {"a@tack", "b@tack"}
    assert "tack" in registered(standins, "claude")  # removing it would uninstall (DEC-13)
    if broken == "missing-skills":
        assert ran(standins, since=calls) == []  # selected plugins still target both agents
    else:
        assert ran(standins, since=calls) == [codex("marketplace", "remove", "tack")]
        assert registered(standins, "codex") == {}

    if broken == "missing-path":
        moved.rename(one)
        preview = run(cfg, dry_run=True)
        assert not {"install", "reinstall"} & {c.action for c in preview.changes}
        calls = len(standins.calls())
        result = run(cfg)
        assert result.problems == []
        assert ran(standins, since=calls) == [
            claude("uninstall", "b@tack"),
            codex("marketplace", "add", str(m)),
            codex("remove", "b@tack"),
        ]  # unchanged a is neither installed nor reinstalled on recovery
        for cli_name in ("claude", "codex"):
            assert set(installed(standins, cli_name)) == {"a@tack"}
            assert "tack" in registered(standins, cli_name)
        assert set(record(cfg)["claude-code"]) == set(record(cfg)["codex"]) == {"a"}
        assert set(plugins.copies(cfg.paths)) == {"a"}


def test_recovery_installs_a_recorded_codex_plugin_removed_while_unregistered(
    home: Path, standins: Standins
) -> None:
    one = source(home, "one", "a")
    cfg = configure(home, "one", one=["a"])
    assert run(cfg).problems == []
    moved = home / "one-moved"
    one.rename(moved)
    assert [p.kind for p in run(cfg).problems] == ["source"]
    assert registered(standins, "codex") == {}
    state = standins.state()
    del state["codex"]["plugins"]["a@tack"]
    write(standins.directory / "state.json", json.dumps(state))
    moved.rename(one)
    calls = len(standins.calls())

    result = run(cfg)

    assert result.problems == []
    assert ran(standins, since=calls) == [
        codex("marketplace", "add", str(cfg.paths.marketplace_dir)),
        codex("add", "a@tack"),
    ]
    assert set(installed(standins, "codex")) == {"a@tack"}


@pytest.mark.parametrize("failure", ["refused-checkout", "failed-fetch"])
def test_a_held_git_source_keeps_recorded_and_newly_selected_plugins(
    home: Path, tmp_path: Path, standins: Standins, failure: str
) -> None:
    one = source(home, "one", "a", "b", "c")
    up = repo(tmp_path / "up", {p: v for p, v in tree(one).items() if v != "/"})
    cfg = configure(home, "one", one=["a", "b"])
    src = dataclasses.replace(cfg.sources[0], path=None, git=str(up))
    cfg = dataclasses.replace(cfg, sources=(src,))
    assert run(cfg).problems == []
    before = tree(cfg.paths.marketplace_dir), record(cfg)
    checkout = cfg.paths.sources_dir / "one"
    if failure == "refused-checkout":
        write(checkout / "plugins" / "a" / "skills" / "a" / "SKILL.md", "Local edit.\n")
    else:
        tip = commit(up, {"README.md": "New pin.\n"})
        lock = config.load_lock(cfg.paths)
        lock["one"] = dataclasses.replace(lock["one"], commit=tip)
        config.save_lock(cfg.paths, lock)
        up.rename(tmp_path / "up-moved")
    cfg = configure(home, "one", one=["a", "c"])
    cfg = dataclasses.replace(
        cfg, sources=(dataclasses.replace(cfg.sources[0], path=None, git=str(up)),)
    )
    calls = len(standins.calls())

    result = run(cfg)

    assert [(p.kind, p.source) for p in result.problems] == [("source", "one")]
    assert ("local changes" if failure == "refused-checkout" else "can't fetch") in (
        result.problems[0].message
    )
    assert result.changes == []
    assert ran(standins, since=calls) == []
    assert (tree(cfg.paths.marketplace_dir), record(cfg)) == before
    assert not (cfg.paths.marketplace_dir / "plugins" / "c").exists()
    for cli_name in ("claude", "codex"):
        assert set(installed(standins, cli_name)) == {"a@tack", "b@tack"}


def test_a_dry_run_keeps_recorded_plugins_from_a_git_source_not_yet_cloned(
    home: Path, tmp_path: Path, standins: Standins
) -> None:
    one = source(home, "one", "a")
    up = repo(tmp_path / "up", {p: v for p, v in tree(one).items() if v != "/"})
    cfg = configure(home, "one", one=["a"])
    cfg = dataclasses.replace(
        cfg, sources=(dataclasses.replace(cfg.sources[0], path=None, git=str(up), skills=()),)
    )
    assert run(cfg).problems == []
    shutil.rmtree(cfg.paths.sources_dir / "one")
    before, agent_before, calls = tree(home), standins.state(), len(standins.calls())

    result = run(cfg, dry_run=True)

    assert result.problems == []
    assert not {"uninstall", "delete"} & {c.action for c in result.changes}
    assert all(listing(c) for c in standins.calls()[calls:])
    assert tree(home) == before
    assert standins.state() == agent_before


# --- plugins from other repositories (design.md *Plugins from other repositories*) ----------
# Every remote is a `file://` repository: nothing here reaches a host.


def from_elsewhere(home: Path, tmp_path: Path, path: str | None = None) -> tuple[Config, Elsewhere]:
    """A `path` source `one` selecting `r`, a plugin in another repository
    whose catalog entry names the older of its two commits."""
    r = elsewhere(tmp_path / "r", "r", path)
    source(home, "one", entries=(r.entry(),))
    return configure(home, "one", one=["r"]), r


def clone_of(cfg: Config, src: str = "one", name: str = "r") -> Path:
    return cfg.paths.clones_dir / src / name


@pytest.mark.parametrize("path", [None, "sub/r"], ids=["url", "git-subdir"])
def test_a_plugin_from_another_repository_is_cloned_copied_and_installed(
    home: Path, tmp_path: Path, standins: Standins, path: str | None
) -> None:
    cfg, r = from_elsewhere(home, tmp_path, path)
    clone = clone_of(cfg)
    directory = clone if path is None else clone / path
    m = cfg.paths.marketplace_dir

    result = run(cfg)

    assert result.problems == []
    assert changes(result) == [
        ("clone", "one", r.repo.as_uri()),
        ("checkout", "one", r.older[:12]),
        ("copy", "one", f"r from {text.tilde(directory)}"),
        ("write", None, text.tilde(m / plugins.CATALOG)),
        ("register", "claude-code", claude("marketplace", "add", str(m))),
        ("install", "claude-code", claude("install", "r@tack")),
        ("register", "codex", codex("marketplace", "add", str(m))),
        ("install", "codex", codex("add", "r@tack")),
    ]
    assert [c.path for c in result.changes[:2]] == [clone, clone]
    # tack's copy: the older commit's files, only the plugin's, and no `.git`.
    assert tree(m / "plugins" / "r") == {
        ".claude-plugin": "/",
        ".claude-plugin/plugin.json": json.dumps({"name": "r", "version": "1.0"}),
        "README.md": "r 1.0\n",
    }
    for cli_name in ("claude", "codex"):
        assert set(installed(standins, cli_name)) == {"r@tack"}
    assert record(cfg)["codex"]["r"] == Install("one", h(directory))
    assert json.loads((m / plugins.CATALOG).read_text())["plugins"] == [
        {**r.entry(), "source": "./plugins/r"}
    ]

    # A second sync brings nothing and changes nothing, with the remote gone.
    shutil.rmtree(r.repo)
    again = run(cfg)
    assert (again.changes, again.problems) == ([], [])


def test_an_update_moving_the_commit_checks_out_copies_and_reinstalls_in_codex(
    home: Path, tmp_path: Path, standins: Standins
) -> None:
    """D8's Done-when, walked (brief-checklist §4): the first sync clones the
    older commit, copies it and records its hash in both agents. `update`
    pins the source's newer catalog; its sync reads the entry's newer
    commit, finds the clone off it (no directory yet), checks it out, reads
    the plan again, and copies the newer files: Codex's recorded hash is the
    older one's, so Codex reinstalls; Claude Code loads the copy in place."""
    r = elsewhere(tmp_path / "r", "r")
    up = repo(tmp_path / "up", {plugins.CATALOG: json.dumps({"plugins": [r.entry()]})})
    cfg = load(
        home,
        f'[[source]]\nname = "one"\ngit = "{up.as_uri()}"\nskills = []\nplugins = ["r"]\n',
    )
    assert run(cfg).problems == []
    older = h(clone_of(cfg))
    commit(up, {plugins.CATALOG: json.dumps({"plugins": [r.entry(r.newer)]})})
    calls = len(standins.calls())

    result = update.update(cfg, now=WHEN)

    assert result.problems == []
    plugin_steps = [(c.action, c.detail) for c in result.changes if c.path == clone_of(cfg)]
    assert plugin_steps == [("checkout", r.newer[:12])]
    assert [a for a, _, _ in changes(result)] == [
        "update", "checkout", "write", "checkout", "copy", "reinstall",
    ]  # fmt: skip
    assert ran(standins, since=calls) == [codex("add", "r@tack")]
    copy = cfg.paths.marketplace_dir / "plugins" / "r"
    assert (copy / "README.md").read_text() == "r 2.0\n"
    newer = h(clone_of(cfg))
    assert record(cfg)["codex"]["r"] == Install("one", newer)
    assert record(cfg)["claude-code"]["r"] == Install("one", older)


def test_a_clone_with_local_changes_fails_its_plugin_and_keeps_it(
    home: Path, tmp_path: Path, standins: Standins
) -> None:
    cfg, _ = from_elsewhere(home, tmp_path)
    assert run(cfg).problems == []
    clone = clone_of(cfg)
    write(clone / "README.md", "edited\n")
    m = cfg.paths.marketplace_dir
    before = tree(m), record(cfg), standins.state()
    calls = len(standins.calls())

    result = run(cfg)

    assert [(p.kind, p.source, p.path, p.message) for p in result.problems] == [
        (
            "source",
            "one",
            clone,
            f"plugin 'r': tack's checkout at {text.tilde(clone)} has local changes; "
            "discard or move them",
        )
    ]
    assert result.changes == []
    assert ran(standins, since=calls) == []
    assert cli.main(["sync", "--no-commit"]) == 1
    assert (tree(m), record(cfg), standins.state()) == before
    assert (clone / "README.md").read_text() == "edited\n"


def test_a_clone_deleted_after_a_sync_is_cloned_again_and_nothing_else(
    home: Path, tmp_path: Path, standins: Standins
) -> None:
    cfg, r = from_elsewhere(home, tmp_path)
    assert run(cfg).problems == []
    shutil.rmtree(clone_of(cfg))
    calls = len(standins.calls())

    result = run(cfg)

    assert result.problems == []
    assert changes(result) == [
        ("clone", "one", r.repo.as_uri()),
        ("checkout", "one", r.older[:12]),
    ]
    assert ran(standins, since=calls) == []


def test_a_first_dry_run_lists_the_clone_and_keeps_the_plugin(
    home: Path, tmp_path: Path, standins: Standins
) -> None:
    """As a git source's first dry run lists no skill links: nothing is
    cloned, so the plugin has no files to copy or install."""
    cfg, r = from_elsewhere(home, tmp_path)
    before = tree(home)

    result = run(cfg, dry_run=True)

    assert result.problems == []
    acted = [(a, d) for a, _, d in changes(result) if a in ("clone", "checkout", "copy", "install")]
    assert acted == [("clone", r.repo.as_uri()), ("checkout", r.older[:12])]
    assert all(listing(c) for c in standins.calls())
    assert tree(home) == before


def test_a_collided_name_and_a_held_sources_plugin_are_not_cloned(
    home: Path, tmp_path: Path, standins: Standins
) -> None:
    r = elsewhere(tmp_path / "r", "r")
    q = elsewhere(tmp_path / "q", "q")
    source(home, "one", entries=(r.entry(),))
    source(home, "two", entries=(r.entry(),))
    held = source(home, "three", entries=(q.entry(),))
    shutil.rmtree(held / "skills")  # a `path` source with no skills directory is held
    cfg = configure(home, "one", "two", "three", one=["r"], two=["r"], three=["q"])

    result = run(cfg)

    assert sorted((p.kind, p.source) for p in result.problems) == [
        ("collision", None),
        ("source", "three"),
    ]
    assert not {"clone", "checkout"} & {c.action for c in result.changes}
    assert not cfg.paths.clones_dir.exists()


def test_remove_uninstalls_the_plugin_then_deletes_its_clone(
    home: Path, tmp_path: Path, standins: Standins
) -> None:
    cfg, _ = from_elsewhere(home, tmp_path)
    assert run(cfg).problems == []
    calls = len(standins.calls())

    result = edit.remove(load(home), "one", now=WHEN)

    assert result.problems == []
    assert ran(standins, since=calls) == [
        claude("uninstall", "r@tack"),
        claude("marketplace", "remove", "tack"),
        codex("remove", "r@tack"),
        codex("marketplace", "remove", "tack"),
    ]
    assert [(c.action, c.path) for c in result.changes][-1] == ("delete", clone_of(cfg))
    assert not (cfg.paths.clones_dir / "one").exists()


# --- a dry run, and a manifest without plugins ------------------------------------------------


def test_a_dry_run_runs_only_list_and_writes_nothing(home: Path, standins: Standins) -> None:
    one = source(home, "one", "a", "b", "c")
    cfg = configure(home, "one", one=["a", "b"])
    run(cfg)
    write(one / "plugins" / "a" / "skills" / "a" / "SKILL.md", "Changed.\n")
    cfg = configure(home, "one", one=["a", "c"])
    before, agents_before, calls = tree(home), standins.state(), len(standins.calls())

    result = run(cfg, dry_run=True)

    assert result.problems == []
    assert all(listing(c) for c in standins.calls()[calls:])
    assert len(standins.calls()) == calls + 4
    assert tree(home) == before
    assert standins.state() == agents_before
    assert [(a, w, d) for a, w, d in changes(result) if a not in ("copy", "write", "delete")] == [
        ("install", "claude-code", claude("install", "c@tack")),
        ("uninstall", "claude-code", claude("uninstall", "b@tack")),
        ("reinstall", "codex", codex("add", "a@tack")),
        ("install", "codex", codex("add", "c@tack")),
        ("uninstall", "codex", codex("remove", "b@tack")),
    ]
    m = cfg.paths.marketplace_dir
    assert [
        (a, d.split(" ")[0]) for a, _, d in changes(result) if a in ("copy", "write", "delete")
    ] == [
        ("copy", "a"),
        ("copy", "c"),
        ("write", text.tilde(m / plugins.CATALOG)),
        ("delete", text.tilde(m / "plugins" / "b")),
    ]


def test_a_first_dry_run(home: Path, standins: Standins) -> None:
    source(home, "one", "a")
    cfg = configure(home, "one", one="*")
    before = tree(home)
    result = run(cfg, dry_run=True)
    assert result.problems == []
    assert all(listing(c) for c in standins.calls())
    assert tree(home) == before
    m = str(cfg.paths.marketplace_dir)
    assert [d for a, _, d in changes(result) if a in ("register", "install")] == [
        claude("marketplace", "add", m),
        claude("install", "a@tack"),
        codex("marketplace", "add", m),
        codex("add", "a@tack"),
    ]


def test_a_manifest_without_plugins_runs_no_agent(home: Path, standins: Standins) -> None:
    # The `plugins` key a skills-only sync writes is no different from before.
    one = source(home, "one", "a")
    skill(one / "skills", "s")
    write(home / "two" / ".claude-plugin" / "marketplace.json", "{")  # never read
    (home / "two" / "skills").mkdir(parents=True)
    cfg = configure(home, "one", "two")

    result = run(cfg)

    assert result.problems == []
    assert [c.action for c in result.changes] == ["link", "link"]
    assert standins.calls() == []
    assert not os.path.lexists(cfg.paths.marketplace_dir)
    file = cfg.paths.state_dir / deploy.RECORD
    links = {
        str(home / d / "skills" / "s"): str(one / "skills" / "s") for d in (".agents", ".claude")
    }
    assert file.read_text() == json.dumps({"version": 1, "links": links}, indent=2) + "\n"


# --- the text output -----------------------------------------------------------------------


def lines(result: sync.Result) -> list[str]:
    return [" ".join(line.split()) for line in text.result_text(result, "idle").splitlines()]


def test_the_text_output(home: Path, standins: Standins) -> None:
    one = source(home, "one", "a", "b")
    cfg = configure(home, "one", one="*")
    m = cfg.paths.marketplace_dir

    out = lines(run(cfg, dry_run=True))
    assert f"one would copy a from {text.tilde(one / 'plugins' / 'a')}" in out
    assert f"claude-code would run {claude('marketplace', 'add', str(m))}" in out
    assert f"codex would run {codex('add', 'a@tack')}" in out

    run(cfg)
    write(one / "plugins" / "a" / "skills" / "a" / "SKILL.md", "Changed.\n")
    out = lines(run(configure(home, "one", one=["a"])))
    assert f"one copied a from {text.tilde(one / 'plugins' / 'a')}" in out
    assert f"codex ran {codex('add', 'a@tack')}" in out  # a reinstall
    assert f"claude-code ran {claude('uninstall', 'b@tack')}" in out

    out = lines(run(configure(home, "one")))
    assert f"claude-code ran {claude('marketplace', 'remove', 'tack')}" in out
    assert f"codex ran {codex('marketplace', 'remove', 'tack')}" in out
    assert f"deleted {text.tilde(m)}" in out


# --- the manifest through the CLI ----------------------------------------------------------


@pytest.fixture
def plugin_config(home: Path) -> Config:
    one = source(home, "one", "a")
    (one / "skills").rmdir()  # a plugin-only source needs no skills directory
    return load(
        home,
        '[[source]]\nname = "one"\npath = "~/one"\nskills = []\nplugins = ["a"]\n',
    )


def test_cli_sync_deploys_manifest_plugins_as_json(
    plugin_config: Config, capsys: pytest.CaptureFixture[str], standins: Standins
) -> None:
    assert cli.main(["sync", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    m = str(plugin_config.paths.marketplace_dir)
    assert data["problems"] == []
    assert [(c["action"], c["harness"], c["detail"]) for c in data["changes"] if c["harness"]] == [
        ("register", "claude-code", claude("marketplace", "add", m)),
        ("install", "claude-code", claude("install", "a@tack")),
        ("register", "codex", codex("marketplace", "add", m)),
        ("install", "codex", codex("add", "a@tack")),
    ]
    for cli_name in ("claude", "codex"):
        assert set(installed(standins, cli_name)) == {"a@tack"}


def test_cli_plugin_dry_run_lists_commands_and_writes_nothing(
    home: Path, plugin_config: Config, capsys: pytest.CaptureFixture[str], standins: Standins
) -> None:
    before, agent_before = tree(home), standins.state()

    assert cli.main(["sync", "--dry-run"]) == 0

    out = " ".join(capsys.readouterr().out.split())
    m = str(plugin_config.paths.marketplace_dir)
    assert f"claude-code would run {claude('marketplace', 'add', m)}" in out
    assert f"codex would run {codex('add', 'a@tack')}" in out
    assert tree(home) == before
    assert standins.state() == agent_before
    assert all(listing(c) for c in standins.calls())


@pytest.mark.parametrize("missing", [False, True])
def test_cli_remove_uninstalls_the_sources_plugins_even_if_its_path_is_gone(
    home: Path,
    plugin_config: Config,
    capsys: pytest.CaptureFixture[str],
    standins: Standins,
    missing: bool,
) -> None:
    assert cli.main(["sync", "--json"]) == 0
    capsys.readouterr()
    assert set(record(plugin_config)) == {"claude-code", "codex"}
    one = home / "one"
    before = tree(one)
    if missing:
        moved = home / "one-moved"
        one.rename(moved)
        one = moved
    calls = len(standins.calls())

    assert cli.main(["remove", "one"]) == 0

    assert ran(standins, since=calls) == [
        claude("uninstall", "a@tack"),
        claude("marketplace", "remove", "tack"),
        codex("remove", "a@tack"),
        codex("marketplace", "remove", "tack"),
    ]
    for cli_name in ("claude", "codex"):
        assert installed(standins, cli_name) == registered(standins, cli_name) == {}
    assert not plugin_config.paths.marketplace_dir.exists()
    assert "plugins" not in json.loads((plugin_config.paths.state_dir / deploy.RECORD).read_text())
    assert config.load().sources == ()
    assert tree(one) == before  # a path source's files are never removed
