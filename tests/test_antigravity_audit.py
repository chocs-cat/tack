"""What `doctor` says of the plugins in Antigravity, and the automatic path
for tack's own there (design.md *`doctor` checks*, *Offering, switching and
refreshing*). Each finding's advice is followed, each way it offers, to see
the finding go and nothing worse come."""

from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from tack import autopath, cli, config, deploy, doctor, sync
from tack.config import ANTIGRAVITY, Config
from tack.doctor.findings import Finding
from tests.helpers import configure, load, skill, write
from tests.standin import AGY, Standins
from tests.test_antigravity_plugins import (
    UNFIT,
    foreign,
    lost,
    only,
    plugin,
    ran,
    record,
    there,
)
from tests.test_autopath import SHIPPED, installed, manifest, package, tack, tack_on_github

__all__ = ["package"]  # a fixture

OTHERS = "one:claude-code,codex"


@pytest.fixture(autouse=True)
def agy(standins: Standins) -> None:
    standins.add_agy()


def audit(cfg: Config) -> list[Finding]:
    return doctor.run(cfg, project_checks=False).findings


def seen(cfg: Config) -> list[tuple[str, str | None]]:
    return [(f.id, f.harness) for f in audit(cfg)]


def follow(finding: Finding) -> None:
    """Run the command a finding gives, and those its message quotes."""
    quoted = [shlex.split(c) for c in re.findall(r"`((?:agy|tack) [^`]*)`", finding.message)]
    for command in quoted or [finding.command]:
        assert command
        if command[0] == "tack":
            cli.main(list(command[1:]))
        else:
            subprocess.run(command, check=True, capture_output=True)


# --- not-synced -----------------------------------------------------------------------


def _missing(home: Path, standins: Standins) -> Config:
    return only(home, "p")


def _stale(home: Path, standins: Standins) -> Config:
    sync.sync(only(home, "p"))
    plugin(home, "p", "two")
    return only(home, "p")


def _deselected(home: Path, standins: Standins) -> Config:
    sync.sync(only(home, "p"))
    return load(home, "")


def _conflict(home: Path, standins: Standins) -> Config:
    foreign(home, standins)
    return only(home, "p")


def _lost(home: Path, standins: Standins) -> Config:
    lost(home, standins)
    return only(home, "p")


@pytest.mark.parametrize("case", [_missing, _stale, _deselected, _conflict, _lost])
def test_what_the_message_says_clears_it(
    home: Path, standins: Standins, case: Callable[[Path, Standins], Config]
) -> None:
    plugin(home, "p")
    cfg = case(home, standins)
    (found,) = audit(cfg)
    assert (found.id, found.severity, found.harness) == ("not-synced", "warn", ANTIGRAVITY)
    follow(found)
    assert audit(cfg) == []
    assert there(home) in ({}, {"p": "one"}, {"p": "two"})


def test_the_other_way_out_of_a_conflict(home: Path, standins: Standins) -> None:
    plugin(home, "p")
    foreign(home, standins)
    assert "limit the `harnesses` of plugin 'p'" in audit(only(home, "p"))[0].message
    cfg = configure(home, OTHERS, one=["p"])
    sync.sync(cfg)
    assert seen(cfg) == [("unmanaged-plugin", ANTIGRAVITY)]  # as before it was selected
    assert there(home) == {"p": "by hand"}


def test_one_turned_off(home: Path, standins: Standins) -> None:
    plugin(home, "p")
    cfg = only(home, "p")
    sync.sync(cfg)
    standins.agy_switch("p", on=False)
    (found,) = audit(cfg)
    assert "turned off in antigravity; turn it on there" in found.message
    standins.agy_switch("p", on=True)
    assert audit(cfg) == []


@pytest.mark.parametrize("once", [False, True])
@pytest.mark.parametrize("case", UNFIT)
@pytest.mark.parametrize("way", ["limit", "take out"])
def test_a_plugin_that_does_not_fit(home: Path, case: str, once: bool, way: str) -> None:
    prepare, why = UNFIT[case]
    files = plugin(home, "p")
    cfg = configure(home, "one", one=["p"])
    if once:
        sync.sync(cfg)
    prepare(files)
    sync.sync(cfg)
    (found,) = audit(cfg)
    assert (found.id, found.harness, found.command) == ("not-synced", ANTIGRAVITY, None)
    assert why in found.message
    others = {"name": "p", "harnesses": ["claude-code", "codex"]}
    cfg = configure(home, "one", one=[others] if way == "limit" else [])
    sync.sync(cfg)
    assert audit(cfg) == []
    assert there(home) == {}


def _no_agy(home: Path, standins: Standins) -> None:
    write(home / ".gemini" / "config" / "config.json", "{}")
    standins.remove(AGY)


def _failing(home: Path, standins: Standins) -> None:
    standins.fail(AGY, ["plugin", "list"], "broken")


@pytest.mark.parametrize("selected", [True, False])
@pytest.mark.parametrize("how", [_no_agy, _failing])
def test_an_agent_that_cannot_be_read(
    home: Path, standins: Standins, how: Callable[[Path, Standins], None], selected: bool
) -> None:
    """Reported where `sync` reports it, once whatever it stops, beside a
    plugin that doesn't fit, which is reported all the same."""
    for name in ("a", "b", "bad"):
        plugin(home, name)
    UNFIT["no name"][0](home / "one" / "plugins" / "bad")
    source_ = "one" if selected else OTHERS
    # Written after `plugin`, which lists only its own in the catalog.
    listed = [{"name": n, "source": f"./plugins/{n}"} for n in ("a", "b", "bad")]
    write(home / "one" / ".claude-plugin" / "marketplace.json", json.dumps({"plugins": listed}))
    sync.sync(configure(home, OTHERS, one="*"))
    how(home, standins)
    cfg = configure(home, source_, one="*")
    problems = sync.sync(cfg, dry_run=True).problems
    assert [p.kind for p in problems] == (["source", "agent"] if selected else [])
    found = audit(cfg)
    assert [f.about for f in found] == (
        [(("one", "bad"),), (("one", "a"), ("one", "b"))] if selected else []
    )


# --- unmanaged-plugin, duplicate-plugin-skill -----------------------------------------


def test_one_installed_by_hand(home: Path, standins: Standins) -> None:
    plugin(home, "p")
    foreign(home, standins)
    cfg = configure(home, OTHERS, one=["p"])
    sync.sync(cfg)
    (found,) = audit(cfg)
    assert (found.id, found.severity, found.harness) == ("unmanaged-plugin", "info", ANTIGRAVITY)
    follow(found)
    assert audit(cfg) == []
    cfg = configure(home, "one", one=["p"])
    sync.sync(cfg)
    assert audit(cfg) == []
    assert there(home) == {"p": "one"}


@pytest.mark.parametrize("skills_to", [["codex"], [ANTIGRAVITY], ["codex", ANTIGRAVITY]])
@pytest.mark.parametrize("way", ["the skill", "the plugin"])
def test_a_skill_it_gets_twice(home: Path, skills_to: list[str], way: str) -> None:
    """Counting one it reads from Codex's directory. Codex, which the plugin
    doesn't go to, gets it once."""
    skill(plugin(home, "p") / "skills", "s")
    skill(home / "mine" / "skills", "s")

    def manifest_for(harnesses: list[str], plugins: str) -> Config:
        return load(
            home,
            f'[[source]]\nname = "one"\npath = "~/one"\nplugins = {plugins}\nskills = []\n'
            'harnesses = ["antigravity"]\n'
            '[[source]]\nname = "mine"\npath = "~/mine"\n'
            f"harnesses = {json.dumps(harnesses)}\n",
        )

    cfg = manifest_for(skills_to, '["p"]')
    sync.sync(cfg)
    found = [f for f in audit(cfg) if f.id == "duplicate-plugin-skill"]
    assert [f.harness for f in found] == [ANTIGRAVITY]
    where = "there" if skills_to == [ANTIGRAVITY] else f"to {' and '.join(skills_to)}"
    assert f"stop deploying it {where} as a skill, or the plugin" in found[0].message
    cfg = manifest_for(["claude-code"] if way == "the skill" else skills_to,
                       '["p"]' if way == "the skill" else "[]")  # fmt: skip
    sync.sync(cfg)
    assert "duplicate-plugin-skill" not in {f.id for f in audit(cfg)}


# --- tack's own plugin ----------------------------------------------------------------


def alone(standins: Standins) -> None:
    standins.remove("claude")
    standins.remove("codex")


@pytest.mark.parametrize("three", [True, False])
def test_the_offer(home: Path, standins: Standins, three: bool) -> None:
    if not three:
        alone(standins)
    run = tack("config", "get", "after_save", answer="i")
    assert (run.code, run.asked) == (0, True), run.out
    assert manifest(home).read_text() == SHIPPED
    assert set(there(home)) == {"tack"}
    assert all(installed(standins).values()) is three
    assert tack("config", "get", "after_save").out == ""


def to_every_agent(home: Path) -> Path:
    """tack from GitHub, for every agent there is; Antigravity's link to it."""
    tack_on_github(home)
    text = manifest(home).read_text().replace('harnesses = ["claude-code", "codex"]\n', "")
    sync.sync(load(home, text))
    return home / ".gemini" / "config" / "skills" / "tack"


@pytest.mark.parametrize("three", [True, False])
def test_the_switch(home: Path, standins: Standins, three: bool) -> None:
    link = to_every_agent(home)
    assert link.is_symlink()
    if not three:
        alone(standins)
        shutil.rmtree(home / ".claude")

    run = tack("config", "get", "after_save")

    assert "is now tack's own plugin" in run.out
    assert set(there(home)) == {"tack"}
    assert not link.is_symlink()
    assert "shipped = true" in manifest(home).read_text()
    assert audit(config.load()) == []


def test_no_switch_where_only_its_folder_is(home: Path, standins: Standins) -> None:
    link = to_every_agent(home)
    write(home / ".gemini" / "config" / "config.json", "{}")
    standins.remove(AGY)
    text = manifest(home).read_text()
    assert "own plugin" not in tack("config", "get", "after_save").out
    assert (manifest(home).read_text(), link.is_symlink()) == (text, True)


def test_a_foreign_tack_there_stops_the_switch(home: Path, standins: Standins) -> None:
    link = to_every_agent(home)
    standins.agy_plugin("tack")
    paths = config.load().paths
    before = (paths.manifest.read_text(), paths.lockfile.read_text())
    run = tack("config", "get", "after_save")
    assert (run.code, "couldn't switch to tack's own plugin: antigravity:" in run.out) == (0, True)
    assert (paths.manifest.read_text(), paths.lockfile.read_text()) == before
    assert (there(home), link.is_symlink()) == ({"tack": "by hand"}, True)


def quiet(standins: Standins) -> None:
    """Nothing is out of date, so nothing runs."""
    since = len(standins.calls())
    run = tack("config", "get", "after_save")
    assert (run.code, run.out, standins.calls()[since:]) == (0, "", [])


@pytest.mark.parametrize("on", [True, False])
def test_the_refresh_after_an_upgrade(
    home: Path, standins: Standins, package: Path, on: bool
) -> None:
    sync.sync(load(home, SHIPPED))
    quiet(standins)
    standins.agy_switch("tack", on=on)
    since = len(standins.calls(AGY))
    for _ in range(2):
        run = tack("config", "get", "after_save", package=package)
        assert (run.code, run.out) == (0, "")
    assert ran(standins, since) == ["install tack"]
    assert len(standins.calls(AGY)) == since + 2
    skill_md = Path("skills", "tack", "SKILL.md")
    d = home / ".gemini" / "config" / "plugins" / "tack"
    assert (d / skill_md).read_text() == (package / skill_md).read_text()
    off = [f for f in audit(config.load()) if "turned off" in f.message]
    assert [f.harness for f in off] == ([] if on else [ANTIGRAVITY])


def test_an_agent_that_came_later_gets_it(home: Path, standins: Standins) -> None:
    standins.remove(AGY)
    sync.sync(load(home, SHIPPED))
    standins.add_agy()
    assert tack("config", "get", "after_save").out == ""
    assert set(there(home)) == {"tack"}
    quiet(standins)


@pytest.mark.parametrize("after", [False, True])
def test_the_refresh_finishes_an_install_that_was_cut_short(
    home: Path, standins: Standins, after: bool
) -> None:
    cfg = load(home, SHIPPED)
    standins.cut_short(AGY, ["plugin", "install"], after=after, tack=True)
    subprocess.run([sys.executable, "-m", "tack", "sync"], capture_output=True, check=False)
    assert set(record(cfg)) == {"tack"}
    assert autopath.due(cfg) == "refresh"
    assert autopath.refresh(cfg) == autopath.Report()
    assert set(there(home)) == {"tack"}
    assert autopath.due(cfg) is None
    assert deploy.load_record(cfg.paths).plugins[ANTIGRAVITY]["tack"].hash
