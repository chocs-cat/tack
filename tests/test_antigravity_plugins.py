"""Plugins in Antigravity (design.md *Plugins in Antigravity*): `sync` and what
shows its work, against the stand-in `agy`. Only tack's record says which
plugins there are tack's, so most of this is about never losing track of one,
and never touching another."""

from __future__ import annotations

import json
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tack import agents, cli, deploy, status, sync
from tack.config import ANTIGRAVITY, Config, ConfigError
from tests.helpers import commit, configure, elsewhere, load, write
from tests.standin import AGY, Standins
from tests.test_sync_plugins import changes, listing, source

Prepare = Callable[[Path], object]


@pytest.fixture(autouse=True)
def agy(standins: Standins) -> None:
    standins.add_agy()


def there(home: Path) -> dict[str, str]:
    """The plugins Antigravity has, each with its README, or whose it is."""
    d = home / ".gemini" / "config" / "plugins"
    found = [p for p in d.iterdir() if not p.name.startswith(".")] if d.exists() else []
    return {p.name: _said(p) for p in found}


def _said(p: Path) -> str:
    readme = p / "README.md"
    return readme.read_text() if readme.exists() else "by hand"


def plugin(home: Path, name: str, text: str = "one", src: str = "one") -> Path:
    d = source(home, src, name) / "plugins" / name
    write(d / "README.md", text)
    return d


def ran(standins: Standins, since: int = 0) -> list[str]:
    """What `agy` was asked to do but `list`: the verb and the plugin."""
    calls = standins.calls(AGY)[since:]
    return [f"{c.args[1]} {Path(c.args[2]).name}" for c in calls if not listing(c)]


def record(cfg: Config) -> dict[str, deploy.Install]:
    return deploy.load_record(cfg.paths).plugins.get(ANTIGRAVITY, {})


def states(cfg: Config) -> dict[str, str]:
    return {p.name: p.harnesses[ANTIGRAVITY] for p in status.status(cfg).plugins}


def only(home: Path, *names: str) -> Config:
    """The source `one`, with these plugins, going to Antigravity alone."""
    return configure(home, "one:antigravity", one=list(names))


def problems(cfg: Config, **kw: Any) -> list[tuple[str, str | None]]:
    return [(p.kind, p.harness) for p in sync.sync(cfg, **kw).problems]


# --- a round --------------------------------------------------------------------------


def test_a_round(home: Path, standins: Standins, capsys: pytest.CaptureFixture[str]) -> None:
    files = plugin(home, "p")
    cfg = configure(home, "one", one="*")
    copy = cfg.paths.marketplace_dir / "plugins" / "p"

    def step(want: list[str], state: str, before: str) -> None:
        assert states(cfg) == {"p": before}
        dry = sync.sync(cfg, dry_run=True)
        since = len(standins.calls(AGY))
        result = sync.sync(cfg)
        assert (dry.problems, result.problems) == ([], [])
        assert changes(dry) == changes(result)
        assert ran(standins, since) == want
        assert states(cfg) == {"p": state}
        assert sync.sync(cfg).changes == []

    step(["install p"], "installed", "missing")
    assert there(home) == {"p": "one"}
    assert ["plugin", "install", str(copy)] in [c.args for c in standins.calls(AGY)]

    write(files / "README.md", "two")
    step(["install p"], "installed", "stale")
    assert there(home) == {"p": "two"}

    # Turned off there, it is brought up to date all the same, and stays off.
    standins.agy_switch("p", on=False)
    write(files / "README.md", "three")
    step(["install p"], "disabled", "disabled")
    assert there(home) == {"p": "three"}
    standins.agy_switch("p", on=True)

    # Uninstalled there by its user: selected, so it comes back.
    shutil.rmtree(home / ".gemini" / "config" / "plugins" / "p")
    step(["install p"], "installed", "missing")

    capsys.readouterr()
    assert cli.main(["status", "--json"]) == 0
    (shown,) = json.loads(capsys.readouterr().out)["plugins"]
    assert shown["harnesses"] == dict.fromkeys(["claude-code", "codex", ANTIGRAVITY], "installed")

    since = len(standins.calls(AGY))
    cfg = configure(home, "one:claude-code,codex", one="*")
    assert sync.sync(cfg).problems == []
    assert (ran(standins, since), there(home), record(cfg)) == (["uninstall p"], {}, {})

    sync.sync(configure(home, "one", one="*"))
    assert there(home) == {"p": "three"}
    assert cli.main(["remove", "one"]) == 0
    assert there(home) == {}
    assert not cfg.paths.marketplace_dir.exists()


def test_for_antigravity_alone_the_others_hear_nothing(home: Path, standins: Standins) -> None:
    plugin(home, "p")
    standins.remove("claude")
    standins.remove("codex")
    cfg = only(home, "p")
    assert sync.sync(cfg).problems == []
    assert there(home) == {"p": "one"}
    assert {c.cli for c in standins.calls()} == {AGY}
    cfg = load(home, "")
    sync.sync(cfg)
    assert there(home) == {}
    assert not cfg.paths.marketplace_dir.exists()


def test_which_harnesses_a_manifest_may_name(home: Path) -> None:
    assert only(home, "p").sources[0].harnesses == (ANTIGRAVITY,)
    entry = {"name": "p", "harnesses": [ANTIGRAVITY]}
    assert configure(home, "one", one=[entry])
    with pytest.raises(ConfigError, match="claude-code and codex"):
        load(home, '[harness.antigravity]\nignore_marketplaces = ["x"]\n')


# --- what tack didn't install --------------------------------------------------------


def foreign(home: Path, standins: Standins) -> None:
    standins.agy_plugin("p")


def lost(home: Path, standins: Standins) -> None:
    sync.sync(only(home, "p"))
    (home / ".local" / "state" / "tack" / "state.json").unlink()


@pytest.mark.parametrize("how", [foreign, lost])
def test_a_plugin_tack_does_not_own_is_a_conflict(
    home: Path, standins: Standins, how: Callable[[Path, Standins], None]
) -> None:
    files = plugin(home, "p")
    how(home, standins)
    before, since = there(home), len(standins.calls(AGY))
    write(files / "README.md", "two")
    cfg = only(home, "p")
    for dry_run in (True, False, False):
        result = sync.sync(cfg, dry_run=dry_run)
        (problem,) = result.problems
        assert (problem.kind, problem.harness, problem.source) == ("conflict", ANTIGRAVITY, "one")
        assert "`agy plugin uninstall p`" in problem.message
    assert states(cfg) == {"p": "conflict"}
    assert (ran(standins, since), there(home), record(cfg)) == ([], before, {})
    # Deselected, it isn't tack's to uninstall either.
    sync.sync(load(home, ""))
    assert there(home) == before

    # Once it is uninstalled, as the message says, tack's goes in.
    subprocess.run(["agy", "plugin", "uninstall", "p"], check=True, capture_output=True)
    cfg = only(home, "p")
    assert problems(cfg) == []
    assert there(home) == {"p": "two"}


def test_one_whose_name_differs_only_in_case(home: Path, standins: Standins) -> None:
    """Where the file system ignores case, installing `p` would replace `P`."""
    plugin(home, "p")
    theirs = standins.agy_plugin("P")
    same = theirs.with_name("p").exists()
    assert problems(only(home, "p")) == ([("conflict", ANTIGRAVITY)] if same else [])
    assert there(home) == ({"P": "by hand"} if same else {"P": "by hand", "p": "one"})


def test_a_plugin_renamed_only_in_case(home: Path) -> None:
    plugin(home, "P")
    sync.sync(only(home, "P"))
    shutil.rmtree(home / "one")
    plugin(home, "p", "two")
    cfg = only(home, "p")
    assert problems(cfg) == []
    assert there(home) == {"p": "two"}
    assert set(record(cfg)) == {"p"}


def test_one_installed_by_hand_after_tacks_was_uninstalled(home: Path, standins: Standins) -> None:
    """A sync that saw tack's gone has forgotten it, whether it was selected,
    deselected or held."""
    plugin(home, "p")
    sync.sync(only(home, "p"))
    subprocess.run(["agy", "plugin", "uninstall", "p"], check=True, capture_output=True)
    (home / "one").rename(home / "away")
    sync.sync(only(home, "p"))
    standins.agy_plugin("p")
    sync.sync(load(home, ""))
    assert there(home) == {"p": "by hand"}


# --- cut short -----------------------------------------------------------------------


@pytest.mark.parametrize("before", ["new", "reinstall"])
@pytest.mark.parametrize("after", [False, True])
@pytest.mark.parametrize("how", ["ctrl-c", "kill", "agy dies"])
def test_an_install_cut_short_is_still_tacks(
    home: Path,
    standins: Standins,
    monkeypatch: pytest.MonkeyPatch,
    how: str,
    after: bool,
    before: str,
) -> None:
    files = plugin(home, "p")
    cfg = only(home, "p")
    if before == "reinstall":
        sync.sync(cfg)
        write(files / "README.md", "two")
    install = ["plugin", "install"]
    if how == "ctrl-c":
        run = agents.run

        def interrupted(command: agents.Command, paths: Any) -> agents.Outcome:
            if command.kind != "install":
                return run(command, paths)
            if after:
                run(command, paths)
            raise KeyboardInterrupt

        with monkeypatch.context() as m:
            m.setattr(agents, "run", interrupted)
            with pytest.raises(KeyboardInterrupt):
                sync.sync(cfg)
    elif how == "kill":
        standins.cut_short(AGY, install, after=after, tack=True)
        r = subprocess.run([sys.executable, "-m", "tack", "sync"], capture_output=True, check=False)
        assert r.returncode == -signal.SIGKILL
    else:
        standins.cut_short(AGY, install, after=after)
        assert problems(cfg) == [("agent", ANTIGRAVITY)]

    if before == "reinstall":  # whatever is there now, it isn't known to be current
        write(files / "README.md", "one")
    assert states(cfg) == {"p": "stale" if after or before == "reinstall" else "missing"}
    assert problems(cfg) == []
    assert there(home) == {"p": "one"}
    assert states(cfg) == {"p": "installed"}
    assert sync.sync(cfg).changes == []


def test_a_refused_install_claims_nothing(home: Path, standins: Standins) -> None:
    """One the user then installs there by hand isn't tack's."""
    plugin(home, "p")
    cfg = only(home, "p")
    standins.fail(AGY, ["plugin", "install"], "no room")
    (problem,) = sync.sync(cfg).problems
    assert (problem.kind, problem.message) == ("agent", "installing p failed: no room")
    assert record(cfg) == {}
    standins.agy_plugin("p")
    assert problems(cfg) == [("conflict", ANTIGRAVITY)]


def test_an_uninstall_cut_short(home: Path, standins: Standins) -> None:
    plugin(home, "p")
    sync.sync(only(home, "p"))
    cfg = load(home, "")
    standins.cut_short(AGY, ["plugin", "uninstall"], after=True, tack=True)
    subprocess.run([sys.executable, "-m", "tack", "sync"], capture_output=True, check=False)
    assert there(home) == {}
    assert sync.sync(cfg).problems == []
    assert record(cfg) == {}
    assert not cfg.paths.marketplace_dir.exists()


# --- plugins that don't fit -----------------------------------------------------------


def manifests(**files: str | None) -> Prepare:
    """Give the plugin these manifests, by the start of their paths, and no other."""

    def prepare(d: Path) -> None:
        shutil.rmtree(d / ".claude-plugin", ignore_errors=True)
        for key, name in files.items():
            rel = "plugin.json" if key == "root" else f".{key}-plugin/plugin.json"
            write(d / rel, "{}" if name is None else json.dumps({"name": name}))

    return prepare


UNFIT = {
    "codex's alone": (manifests(codex="p"), "no manifest"),
    "only a catalog entry": (manifests(), "no manifest"),
    "no name": (manifests(claude=None), "has no `name`"),
    "another name": (manifests(claude="q"), "names it 'q'"),
    "a better-placed one": (manifests(root="q", claude="p"), "names it 'q'"),
    "broken": (
        lambda d: write(d / "plugin.json", "not JSON"),
        "`plugin.json`, which that agent reads first, isn't a JSON object",
    ),
}


@pytest.mark.parametrize("once", [False, True], ids=["new", "once installed"])
@pytest.mark.parametrize("case", UNFIT)
def test_a_plugin_that_does_not_fit(home: Path, standins: Standins, case: str, once: bool) -> None:
    prepare, why = UNFIT[case]
    files = plugin(home, "p")
    cfg = configure(home, "one", one=["p"])
    if once:
        sync.sync(cfg)
    prepare(files)
    write(files / "README.md", "two")
    since = len(standins.calls(AGY))
    for dry_run in (True, False, False):
        (problem,) = sync.sync(cfg, dry_run=dry_run).problems
        assert (problem.kind, problem.harness, problem.source) == ("source", ANTIGRAVITY, "one")
        assert why in problem.message
    assert ran(standins, since) == []
    assert there(home) == ({"p": "one"} if once else {})
    (shown,) = status.status(cfg).plugins
    assert shown.harnesses == {
        "claude-code": "installed",
        "codex": "installed",
        ANTIGRAVITY: "stale" if once else "missing",
    }

    # Limiting its harnesses settles it, and an old one goes.
    settled = configure(home, "one:claude-code,codex", one=["p"])
    assert problems(settled) == []
    assert there(home) == {}

    # So does a version that fits.
    shutil.rmtree(files)
    plugin(home, "p", "three")
    assert problems(configure(home, "one", one=["p"])) == []
    assert there(home) == {"p": "three"}


def test_alone_there_a_plugin_that_does_not_fit_is_kept(home: Path) -> None:
    files = plugin(home, "p")
    cfg = only(home, "p")
    sync.sync(cfg)
    UNFIT["no name"][0](files)
    assert problems(cfg) == [("source", ANTIGRAVITY)]
    assert there(home) == {"p": "one"}
    assert set(record(cfg)) == {"p"}


def test_one_from_another_repository_is_judged_by_its_clone(home: Path, tmp_path: Path) -> None:
    other = elsewhere(tmp_path / "r", "r")
    bad = commit(other.repo, {".claude-plugin/plugin.json": '{"name": "q"}'})
    source(home, "one", entries=(other.entry(bad),))
    cfg = only(home, "r")
    assert problems(cfg, dry_run=True) == []  # it isn't there to read
    assert problems(cfg) == [("source", ANTIGRAVITY)]
    source(home, "one", entries=(other.entry(),))
    assert problems(cfg) == []
    assert there(home) == {"r": "r 1.0\n"}


def test_add_takes_one_that_only_antigravity_cannot(home: Path) -> None:
    prepare, _ = UNFIT["another name"]
    prepare(plugin(home, "p"))
    load(home, "")
    assert cli.main(["add", str(home / "one"), "--plugin", "p", "--dry-run"]) == 1
    assert cli.main(["add", str(home / "one"), "--plugin", "p"]) == 1
    assert "one" in (home / ".config" / "tack" / "tack.toml").read_text()


# --- kept, and not run ----------------------------------------------------------------


def test_a_held_sources_plugin_is_kept(home: Path, standins: Standins) -> None:
    plugin(home, "p")
    cfg = only(home, "p")
    sync.sync(cfg)
    (home / "one").rename(home / "away")
    since = len(standins.calls(AGY))
    assert problems(cfg) == [("source", None)]
    assert (ran(standins, since), there(home)) == ([], {"p": "one"})
    (home / "away").rename(home / "one")
    assert sync.sync(cfg).changes == []


@pytest.mark.parametrize("selected", [True, False])
@pytest.mark.parametrize("how", ["no agy", "its list fails"])
def test_an_agent_that_cannot_be_read(
    home: Path, standins: Standins, how: str, selected: bool
) -> None:
    plugin(home, "p")
    cfg = configure(home, "one" if selected else "one:claude-code,codex", one="*")
    if how == "no agy":
        write(home / ".gemini" / "config" / "config.json", "{}")  # its folder alone
        standins.remove(AGY)
    else:
        standins.fail(AGY, ["plugin", "list"], "broken")
    result = sync.sync(cfg)
    assert [(p.kind, p.harness) for p in result.problems] == (
        [("agent", ANTIGRAVITY)] if selected else []
    )
    assert bool(standins.calls(AGY)) is (selected and how != "no agy")
    (shown,) = status.status(cfg).plugins
    assert shown.harnesses.get(ANTIGRAVITY) == ("unavailable" if selected else None)


def test_a_shorter_path_uninstalls_nothing(home: Path, standins: Standins) -> None:
    plugin(home, "p")
    cfg = configure(home, "one", one="*")
    sync.sync(cfg)
    standins.remove(AGY)
    assert problems(cfg) == [("agent", ANTIGRAVITY)]
    assert there(home) == {"p": "one"}
    assert set(record(cfg)) == {"p"}


def test_nothing_selected_or_recorded_there_runs_no_agy(home: Path, standins: Standins) -> None:
    plugin(home, "p")
    cfg = configure(home, "one:claude-code,codex", one="*")
    sync.sync(cfg)
    status.status(cfg)
    sync.sync(load(home, ""))
    assert standins.calls(AGY) == []
