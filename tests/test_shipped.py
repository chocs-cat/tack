"""The shipped source: tack's own plugin, from its package (design.md *tack's
own plugin*), against the stand-in agents."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tack import __version__, config, deploy, doctor, plugins, sources, status, sync, update
from tack.config import Config, ConfigError
from tests.helpers import git, load, repo, write
from tests.standin import Standins

SHIPPED = '[[source]]\nname = "tack"\nshipped = true\n'
SKILLS = ("instructions-setup", "tack")
ROOT = Path(__file__).parent.parent
AGENTS = {"claude": "claude-code", "codex": "codex"}


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A copy of the packaged plugin, standing in for it, for a test to change."""
    copy = tmp_path / "package"
    shutil.copytree(sources.SHIPPED, copy)
    monkeypatch.setattr(sources, "SHIPPED", copy)
    return copy


def states(cfg: Config) -> dict[str, str]:
    return {h: s for p in status.status(cfg).plugins for h, s in p.harnesses.items()}


def plugin_findings(cfg: Config) -> list[str]:
    found = doctor.run(cfg, project_checks=False).findings
    return [f.message for f in found if "plugin" in f.message]


def test_the_shipped_source_parses(home: Path) -> None:
    cfg = load(home, SHIPPED + 'harnesses = ["codex"]\n')
    (src,) = cfg.sources
    assert (src.kind, src.skills, src.harnesses) == ("shipped", (), ("codex",))
    assert [p.name for p in src.plugins or ()] == ["tack"]


@pytest.mark.parametrize(
    ("manifest", "why"),
    [
        (SHIPPED.replace("true", "false"), "must be true"),
        (SHIPPED.replace("true", '"yes"'), "must be true"),
        (SHIPPED + 'path = "~/x"\n', "only `name` and `harnesses`"),
        (SHIPPED + 'git = "https://example.com/x.git"\n', "only `name` and `harnesses`"),
        (SHIPPED + 'subdir = "skills"\n', "only `name` and `harnesses`"),
        (SHIPPED + 'skills = "*"\n', "only `name` and `harnesses`"),
        (SHIPPED + 'plugins = "*"\n', "only `name` and `harnesses`"),
        (SHIPPED + SHIPPED.replace('"tack"', '"other"'), "at most one"),
        (SHIPPED + "harnesses = []\n", "is empty"),
    ],
)
def test_the_shipped_source_refuses(home: Path, manifest: str, why: str) -> None:
    with pytest.raises(ConfigError, match=why):
        load(home, manifest)


@pytest.mark.parametrize("present", [("claude", "codex"), ("claude",), ("codex",), ()])
def test_sync_deploys_to_the_installed_agents(
    home: Path, standins: Standins, present: tuple[str, ...]
) -> None:
    for cli in AGENTS:
        if cli not in present:
            standins.remove(cli)
    cfg = load(home, SHIPPED)

    result = sync.sync(cfg)

    assert result.problems == []
    for cli in present:
        assert set(standins.state()[cli]["plugins"]) == {"tack@tack"}
    assert states(cfg) == {AGENTS[cli]: "installed" for cli in present}
    assert not (home / ".claude" / "skills").exists()
    assert not (home / ".agents" / "skills").exists()
    assert config.load_lock(cfg.paths) == {}
    assert cfg.paths.marketplace_dir.exists() == bool(present)
    (src,) = status.status(cfg).sources
    assert (src.kind, src.version, src.state) == ("shipped", __version__, "ok")
    assert [p.version for p in status.status(cfg).plugins] == [__version__] * bool(present)
    assert plugin_findings(cfg) == []
    assert sync.sync(cfg).changes == []


def test_a_named_agent_that_is_missing_is_a_problem(home: Path, standins: Standins) -> None:
    standins.remove("codex")
    cfg = load(home, SHIPPED + 'harnesses = ["claude-code", "codex"]\n')

    result = sync.sync(cfg)

    assert [(p.kind, p.harness) for p in result.problems] == [("agent", "codex")]
    assert states(cfg) == {"claude-code": "installed", "codex": "unavailable"}


@pytest.mark.parametrize("gone", [("claude",), ("claude", "codex")])
def test_an_agent_off_path_for_one_run_keeps_what_it_has(
    home: Path, standins: Standins, gone: tuple[str, ...]
) -> None:
    cfg = load(home, SHIPPED)
    sync.sync(cfg)
    before = plugins.catalog_text([]), (cfg.paths.marketplace_dir / plugins.CATALOG).read_text()
    for cli in gone:
        standins.remove(cli)

    result = sync.sync(cfg)

    assert result.problems == []
    assert (cfg.paths.marketplace_dir / plugins.CATALOG).read_text() == before[1] != before[0]
    assert (cfg.paths.marketplace_dir / "plugins" / "tack").is_dir()
    assert "tack" in deploy.load_record(cfg.paths).plugins["claude-code"]


def test_a_changed_package_is_stale_until_sync(home: Path, package: Path) -> None:
    cfg = load(home, SHIPPED)
    sync.sync(cfg)
    write(package / "skills" / "tack" / "SKILL.md", "Changed.\n")

    assert states(cfg) == {"claude-code": "stale", "codex": "stale"}
    result = sync.sync(cfg)

    assert [c.action for c in result.changes] == ["copy", "reinstall"]
    assert states(cfg) == {"claude-code": "installed", "codex": "installed"}


def test_the_plugins_version_is_tacks() -> None:
    manifest = sources.SHIPPED / ".claude-plugin" / "plugin.json"
    assert json.loads(manifest.read_text())["version"] == __version__
    bumped = json.loads((ROOT / "release-please-config.json").read_text())
    extra = [f["path"] for f in bumped["packages"]["."]["extra-files"]]
    assert "src/tack/plugin/.claude-plugin/plugin.json" in extra


def test_a_git_source_keeps_its_skills_across_the_move(home: Path, tmp_path: Path) -> None:
    """A manifest that still has tack's repository as a source: the root
    `skills` link keeps both skills linked when the files move."""
    assert (ROOT / "skills").is_symlink()
    target = str((ROOT / "skills").readlink())
    files = {f"skills/{s}/SKILL.md": f"---\nname: {s}\ndescription: {s}.\n---\n" for s in SKILLS}
    upstream = repo(tmp_path / "upstream", files)
    cfg = load(home, f'[[source]]\nname = "tack"\ngit = "{upstream.as_uri()}"\n')
    sync.sync(cfg)

    (upstream / target).parent.mkdir(parents=True)
    git(upstream, "mv", "skills", target)
    (upstream / "skills").symlink_to(target)
    git(upstream, "add", "-A")
    subprocess.run(["git", "-C", str(upstream), "commit", "-qm", "move"], check=True)
    result = update.update(cfg)

    assert result.problems == []
    for skills in (home / ".claude" / "skills", home / ".agents" / "skills"):
        for s in SKILLS:
            assert (skills / s / "SKILL.md").is_file()
