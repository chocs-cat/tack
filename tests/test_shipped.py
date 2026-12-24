"""The shipped source: tack's own plugin, from its package (design.md *tack's
own plugin*), against the stand-in agents."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tack import __version__, cli, config, deploy, doctor, plugins, sources, status, sync, update
from tack.config import Config, ConfigError
from tests.helpers import git, load, market, repo, tree, write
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
    for name in AGENTS:
        if name not in present:
            standins.remove(name)
    cfg = load(home, SHIPPED)

    result = sync.sync(cfg)

    assert result.problems == []
    for name in present:
        assert set(standins.state()[name]["plugins"]) == {"tack@tack"}
    assert states(cfg) == {AGENTS[name]: "installed" for name in present}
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
    for name in gone:
        standins.remove(name)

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


# --- the commands -------------------------------------------------------------


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
    code = cli.main(list(args))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_add_shipped_and_remove(
    home: Path, standins: Standins, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = home / ".config" / "tack" / "tack.toml"
    code, out, _ = run(capsys, "add", "--shipped", "--dry-run", "--json")
    assert (code, manifest.exists()) == (0, False)
    assert "install" in [c["action"] for c in json.loads(out)["changes"]]

    assert run(capsys, "add", "--shipped")[0] == 0
    assert manifest.read_text() == SHIPPED
    for cli_name in AGENTS:
        assert set(standins.state()[cli_name]["plugins"]) == {"tack@tack"}
    (source,) = json.loads(run(capsys, "status", "--json")[1])["sources"]
    assert (source["kind"], source["version"]) == ("shipped", __version__)
    assert f"tack's own plugin (version {__version__})" in run(capsys, "status")[1]
    assert json.loads(run(capsys, "doctor", "--global-only", "--json")[1])["findings"] == []

    before = tree(sources.SHIPPED)
    code, out, _ = run(capsys, "remove", "tack", "--json")
    assert (code, json.loads(out)["problems"]) == (0, [])
    for cli_name in AGENTS:
        assert standins.state()[cli_name]["plugins"] == {}
    assert "shipped" not in manifest.read_text()
    assert tree(sources.SHIPPED) == before


@pytest.mark.parametrize(
    ("args", "why"),
    [
        (["add", "--shipped", "https://example.com/x.git"], "takes no GIT_URL|PATH"),
        (["add", "--shipped", "--name", "x"], "takes no --name"),
        (["add", "--shipped", "--skill", "x"], "takes no --skill"),
        (["add", "--shipped", "--plugin", "x"], "takes no --plugin"),
        (["add", "--shipped", "--ref", "x"], "takes no --ref"),
        (["add", "--shipped", "--subdir", "x"], "takes no --subdir"),
        (["add"], "or --shipped"),
    ],
)
def test_add_refuses_arguments(
    home: Path, capsys: pytest.CaptureFixture[str], args: list[str], why: str
) -> None:
    code, _, err = run(capsys, *args)
    assert (code, why in err) == (2, True), err
    assert not (home / ".config" / "tack" / "tack.toml").exists()


@pytest.mark.parametrize(
    ("manifest", "why"),
    [
        (SHIPPED.replace('"tack"', '"own"'), "already source 'own'"),
        ('[[source]]\nname = "tack"\npath = "~/x"\n', "already a source named 'tack'"),
        (
            '[[source]]\nname = "other"\npath = "~/other"\nskills = []\nplugins = ["tack"]\n',
            "already selected by other",
        ),
    ],
)
def test_add_shipped_refuses_a_manifest(
    home: Path, capsys: pytest.CaptureFixture[str], manifest: str, why: str
) -> None:
    market(home / "other", "tack")
    load(home, manifest)

    code, _, err = run(capsys, "add", "--shipped")

    assert (code, why in err) == (2, True), err
    assert (home / ".config" / "tack" / "tack.toml").read_text() == manifest


@pytest.mark.parametrize("command", ["outdated", "update"])
def test_outdated_and_update_leave_it_alone(
    home: Path, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    load(home, SHIPPED)

    code, _, err = run(capsys, command, "tack")

    assert (code, "upgrading tack is what updates it" in err) == (2, True), err
    assert run(capsys, command)[0] == 0


def test_config_offers_only_harnesses(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    load(home, SHIPPED)
    keys = [s["key"] for s in json.loads(run(capsys, "config", "get", "--json")[1])["settings"]]
    assert [k for k in keys if k.startswith("source.")] == ["source.tack.harnesses"]
    code, _, err = run(capsys, "config", "set", "source.tack.subdir", "x")
    assert (code, "only its `harnesses`" in err) == (2, True), err
    assert run(capsys, "config", "set", "source.tack.harnesses", "codex")[0] == 0
    assert 'harnesses = ["codex"]' in (home / ".config" / "tack" / "tack.toml").read_text()
