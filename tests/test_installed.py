"""Everything goes to the agents that are installed (design.md *Installed
agents*, DEC-47): skills and plugins, through `sync`, `status` and `doctor`."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from tack import deploy, doctor, edit, status, sync
from tack.cli import main
from tack.config import Config
from tack.doctor.findings import Finding
from tack.installed import installed_harnesses
from tests.helpers import folder_only, link, load, market, skill, tree, write
from tests.standin import Standins

MINE = '[[source]]\nname = "mine"\npath = "~/mine"\n'
CLI = {"claude-code": "claude", "codex": "codex"}
FOLDER = {"claude-code": ".claude", "codex": ".codex"}
SKILLS = {"claude-code": ".claude/skills", "codex": ".agents/skills"}
OTHER = {"claude-code": "codex", "codex": "claude-code"}

absent_in_turn = pytest.mark.parametrize("absent", CLI)


@pytest.fixture
def mine(home: Path) -> Path:
    for name in ("a", "b"):
        skill(home / "mine" / "skills", name)
    return home / "mine" / "skills"


def ok(cfg: Config) -> list[sync.Change]:
    result = sync.sync(cfg)
    assert result.problems == []
    return result.changes


def links(home: Path, h: str) -> set[str]:
    d = home / SKILLS[h]
    return {p.name for p in d.iterdir()} if d.exists() else set()


def audit(cfg: Config) -> list[Finding]:
    return doctor.run(cfg, project_checks=False).findings


def states(cfg: Config) -> dict[str, dict[str, Any]]:
    return {k.name: dict(k.harnesses) for k in status.status(cfg).skills}


# --- which agents are installed ---------------------------------------------------------


@absent_in_turn
def test_a_cli_or_a_folder_with_more_than_skills(
    home: Path, standins: Standins, absent: str
) -> None:
    cfg = load(home)
    assert installed_harnesses(cfg) == tuple(CLI)
    standins.remove(CLI[absent])
    assert installed_harnesses(cfg) == (OTHER[absent],)
    folder = home / FOLDER[absent]
    folder.mkdir()
    assert installed_harnesses(cfg) == (OTHER[absent],)
    write(folder / "settings", "x")
    assert installed_harnesses(cfg) == tuple(CLI)


@pytest.mark.parametrize("where", [".claude/skills", ".claude/deep/skills"])
def test_a_folder_holding_only_the_skills_directory(
    home: Path, standins: Standins, where: str
) -> None:
    standins.remove("claude")
    cfg = load(home, f'[harness.claude-code]\nskills_dir = "~/{where}"\n')
    skill(home / where, "a")
    assert installed_harnesses(cfg) == ("codex",)
    write(home / where / ".." / "note")
    assert installed_harnesses(cfg) == ("claude-code", "codex")


def test_a_harness_the_manifest_defines_is_installed(home: Path, standins: Standins) -> None:
    for cli in CLI.values():
        standins.remove(cli)
    cfg = load(
        home,
        '[harness.other]\nskills_dir = "~/.other"\nproject_skills_dir = "o"\n'
        'instructions = "~/.o.md"\nproject_instructions = "O.md"\nhooks = []\nproject_hooks = []\n',
    )
    assert installed_harnesses(cfg) == ("other",)


# --- an agent that isn't there ----------------------------------------------------------


@absent_in_turn
def test_a_default_source_passes_over_an_absent_agent(
    home: Path,
    mine: Path,
    standins: Standins,
    capsys: pytest.CaptureFixture[str],
    absent: str,
) -> None:
    standins.remove(CLI[absent])
    here = OTHER[absent]
    write(home / {"claude-code": ".claude/CLAUDE.md", "codex": ".codex/AGENTS.md"}[here], "Hi.\n")
    hook = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "beep"}]}]}}
    name = {"claude-code": ".claude/settings.json", "codex": ".codex/hooks.json"}[here]
    write(home / name, json.dumps(hook))
    load(home, MINE)

    assert main(["sync"]) == 0
    assert links(home, here) == {"a", "b"}
    assert not (home / SKILLS[absent]).exists()
    assert not (home / FOLDER[absent]).exists()
    capsys.readouterr()

    assert main(["status", "--json"]) == 0
    skills = json.loads(capsys.readouterr().out)["skills"]
    assert [k["harnesses"] for k in skills] == [{here: "linked"}] * 2
    for command in (["status"], ["doctor", "--global-only"]):
        assert main(command) == 0
        assert absent not in capsys.readouterr().out


@absent_in_turn
@pytest.mark.parametrize("by", ["source", "skill"])
def test_naming_an_absent_agent_requires_it(
    home: Path,
    mine: Path,
    standins: Standins,
    capsys: pytest.CaptureFixture[str],
    absent: str,
    by: str,
) -> None:
    standins.remove(CLI[absent])
    if by == "source":
        manifest, there = MINE + f'harnesses = ["{absent}"]\n', {"a", "b"}
    else:
        entry = f'{{ name = "a", harnesses = ["{absent}"] }}'
        manifest, there = MINE + f'skills = [{entry}, "b"]\n', {"a"}
    cfg = load(home, manifest)
    assert [f.harness for f in audit(cfg) if f.harness == absent] == [absent] * len(there)

    ok(cfg)
    assert links(home, absent) == there
    assert ok(cfg) == []  # the folder tack made doesn't make the agent installed
    assert links(home, absent) == there
    assert audit(cfg) == []
    assert {n for n, st in states(cfg).items() if absent in st} == there
    assert main(["status"]) == 0
    assert absent in capsys.readouterr().out


@absent_in_turn
def test_links_made_before_the_agent_went(
    home: Path, mine: Path, standins: Standins, absent: str
) -> None:
    """They stay, and raise nothing, until they are deselected; then what
    `doctor` reports is what `sync` removes."""
    cfg = load(home, MINE)
    ok(cfg)
    standins.remove(CLI[absent])
    before = tree(home / SKILLS[absent])

    assert ok(cfg) == []
    assert audit(cfg) == []
    assert all(absent not in st for st in states(cfg).values())
    assert tree(home / SKILLS[absent]) == before

    cfg = load(home, MINE + 'skills = ["a"]\n')
    left = home / SKILLS[absent] / "b"
    found = [f for f in audit(cfg) if f.harness == absent]
    dry = [c for c in sync.sync(cfg, dry_run=True).changes if c.harness == absent]
    assert [(f.id, f.path) for f in found] == [("not-synced", left)]
    assert [(c.action, c.path) for c in dry] == [("unlink", left)]
    assert found[0].command == ("tack", "sync")
    ok(cfg)
    assert links(home, absent) == {"a"}
    assert audit(cfg) == []


@absent_in_turn
def test_a_skill_now_limited_to_the_other_agent_is_left_over(
    home: Path, mine: Path, standins: Standins, absent: str
) -> None:
    ok(load(home, MINE))
    standins.remove(CLI[absent])
    cfg = load(home, MINE + f'harnesses = ["{OTHER[absent]}"]\n')
    assert [f.harness for f in audit(cfg)] == [absent] * 2
    ok(cfg)
    assert links(home, absent) == set()


def test_a_source_that_went_with_the_agent(home: Path, mine: Path, standins: Standins) -> None:
    """Nothing says its skills are deselected, and `sync` leaves their links."""
    cfg = load(home, MINE)
    ok(cfg)
    standins.remove("codex")
    shutil.rmtree(home / "mine")
    assert not [f for f in audit(cfg) if f.harness == "codex"]
    assert not [c for c in sync.sync(cfg).changes if c.harness == "codex"]
    assert links(home, "codex") == {"a", "b"}


def test_what_others_put_in_an_absent_agents_directory(home: Path, standins: Standins) -> None:
    link(home / ".agents" / "skills" / "theirs", home / "gone")
    skill(home / ".agents" / "skills", "by-hand")
    cfg = load(home, "")
    assert {f.harness for f in audit(cfg)} == {"codex"}
    standins.remove("codex")
    assert audit(cfg) == []


def test_an_agent_installed_later_is_filled_at_the_next_sync(
    home: Path, mine: Path, standins: Standins
) -> None:
    standins.remove("codex")
    cfg = load(home, MINE)
    ok(cfg)
    write(home / ".codex" / "config.toml")
    assert {c.harness for c in ok(cfg)} == {"codex"}
    assert links(home, "codex") == {"a", "b"}


def test_no_agent_at_all(
    home: Path, mine: Path, standins: Standins, capsys: pytest.CaptureFixture[str]
) -> None:
    for cli in CLI.values():
        standins.remove(cli)
    cfg = load(home, "")
    assert sync.sync(cfg).notes == []  # nothing to deploy

    # `add` still finds the skills, though they go nowhere yet.
    result = edit.add(cfg, "~/mine")
    assert result.problems == []
    cfg = load(home)
    assert [s.name for s in cfg.sources] == ["mine"]
    assert deploy.load_record(cfg.paths).links == {}
    assert audit(cfg) == []

    capsys.readouterr()
    assert main(["sync", "--json"]) == 0
    (note,) = json.loads(capsys.readouterr().out)["notes"]
    assert "no agent" in note["message"]
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "claude-code" not in out
    assert "codex" not in out


def test_two_sources_collide_only_where_both_go(home: Path, mine: Path, standins: Standins) -> None:
    """What the two of them left in an absent agent stays."""
    ok(load(home, MINE))
    standins.remove("codex")
    skill(home / "two" / "skills", "a")
    cfg = load(home, MINE + '[[source]]\nname = "two"\npath = "~/two"\n')
    result = sync.sync(cfg)
    assert [(p.kind, "codex" in p.message) for p in result.problems] == [("collision", False)]
    assert links(home, "codex") == {"a", "b"}


# --- plugins ----------------------------------------------------------------------------

PLUGINS = MINE + 'skills = []\nplugins = "*"\n'


@pytest.fixture
def plugin(home: Path) -> None:
    """`~/mine` offers the plugin `p`."""
    write(market(home / "mine", "p") / "plugins" / "p" / "README.md", "p\n")


def plugin_states(cfg: Config) -> dict[str, dict[str, Any]]:
    return {p.name: dict(p.harnesses) for p in status.status(cfg).plugins}


@absent_in_turn
def test_a_plugin_passes_over_an_absent_agent(
    home: Path, plugin: None, standins: Standins, absent: str
) -> None:
    standins.remove(CLI[absent])
    cfg = load(home, PLUGINS)
    ok(cfg)
    assert plugin_states(cfg) == {"p": {OTHER[absent]: "installed"}}
    assert audit(cfg) == []


@absent_in_turn
@pytest.mark.parametrize("by", ["folder", "source", "plugin"])
def test_a_plugin_whose_agent_has_no_cli_is_a_problem(
    home: Path, plugin: None, standins: Standins, absent: str, by: str
) -> None:
    """Where the agent has its folder, or the manifest names it."""
    both = 'harnesses = ["claude-code", "codex"]'
    manifest = PLUGINS
    if by == "source":
        manifest += both + "\n"
    elif by == "plugin":
        manifest = manifest.replace('plugins = "*"', f'plugins = [{{ name = "p", {both} }}]')
    if by == "folder":
        folder_only(home, standins, CLI[absent])
    else:
        standins.remove(CLI[absent])
    cfg = load(home, manifest)
    assert [(p.kind, p.harness) for p in sync.sync(cfg).problems] == [("agent", absent)]
    assert plugin_states(cfg) == {"p": {OTHER[absent]: "installed", absent: "unavailable"}}
    assert [(f.id, f.harness) for f in audit(cfg)] == [("not-synced", absent)]


@absent_in_turn
def test_tacks_own_plugin_needs_the_cli(home: Path, standins: Standins, absent: str) -> None:
    folder_only(home, standins, CLI[absent])
    cfg = load(home, '[[source]]\nname = "tack"\nshipped = true\n')
    ok(cfg)
    assert plugin_states(cfg) == {"tack": {OTHER[absent]: "installed"}}
    assert audit(cfg) == []


@pytest.mark.parametrize("gone", [("claude",), ("codex",), ("claude", "codex")])
def test_a_plugin_stays_in_an_agent_that_went(
    home: Path, plugin: None, standins: Standins, gone: tuple[str, ...]
) -> None:
    """Even when no other agent gets it: Claude Code loads tack's copy, by
    tack's catalog. Deselected, it can't be uninstalled there, so its copy
    stays, and the next `sync` that finds the agent uninstalls it."""
    cfg = load(home, PLUGINS)
    ok(cfg)
    market_dir, record = cfg.paths.marketplace_dir, deploy.load_record(cfg.paths)
    before = tree(market_dir)
    executables = {cli: (standins.bin_dir / cli).read_text() for cli in gone}
    for cli in gone:
        standins.remove(cli)

    assert ok(cfg) == []
    assert audit(cfg) == []
    assert tree(market_dir) == before
    assert deploy.load_record(cfg.paths) == record

    cfg = load(home, MINE + "skills = []\n")
    ok(cfg)
    assert (market_dir / "plugins" / "p").is_dir()
    for cli, text in executables.items():
        write(standins.bin_dir / cli, text).chmod(0o755)
    left = {c.harness for c in ok(cfg) if c.action == "uninstall"}
    assert left == {h for h, cli in CLI.items() if cli in gone}
    assert not market_dir.exists()


def test_two_sources_selecting_a_plugin_collide_even_with_no_agent(
    home: Path, plugin: None, standins: Standins
) -> None:
    market(home / "two", "p")
    for cli in CLI.values():
        standins.remove(cli)
    cfg = load(home, PLUGINS + PLUGINS.replace("mine", "two"))
    (problem,) = sync.sync(cfg).problems
    (finding,) = [f for f in audit(cfg) if f.id == "name-collision"]
    for message in (problem.message, finding.message):
        assert message.startswith("plugin 'p' is selected from sources mine, two; ")
