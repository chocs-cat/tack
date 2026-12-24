"""The keeper of tack's own plugin, and the `plugin.offer` setting (design.md
*Plugin ownership*, *Plugin and upgrade fields*)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tack import cli, config, deploy, sync
from tack.config import ConfigError
from tests.helpers import load, write

SHIPPED = '[[source]]\nname = "tack"\nshipped = true\n'


def fake_tack(monkeypatch: pytest.MonkeyPatch, path: Path) -> Path:
    write(path, "")
    monkeypatch.setattr(sys, "argv", [str(path)])
    return path


def test_sync_records_the_tack_that_deployed_the_plugin(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    one = fake_tack(monkeypatch, home / "one" / "tack")
    cfg = load(home, SHIPPED)
    sync.sync(cfg)
    assert deploy.load_record(cfg.paths).keeper == [str(one)]

    two = fake_tack(monkeypatch, home / "two" / "tack")
    assert sync.sync(cfg).changes == []
    assert deploy.load_record(cfg.paths).keeper == [str(two)]

    sync.sync(load(home, ""))
    record = deploy.load_record(cfg.paths)
    assert (record.keeper, record.plugins.get("codex", {})) == (None, {})
    assert "keeper" not in (cfg.paths.state_dir / deploy.RECORD).read_text()


def test_a_tack_run_as_a_module_is_recorded_so(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["/somewhere/tack/__main__.py"])
    assert deploy.own_command() == [sys.executable, "-m", "tack"]


def test_who_keeps_the_plugin(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    other = write(home / "other" / "tack")
    me = fake_tack(monkeypatch, home / "me" / "tack")
    alias = home / "alias" / "tack"
    alias.parent.mkdir()
    alias.symlink_to(me)

    assert not deploy.kept_by_another(None)
    assert not deploy.kept_by_another([str(me)])
    assert not deploy.kept_by_another([str(alias)])
    assert deploy.kept_by_another([str(other)])
    assert deploy.kept_by_another([sys.executable, "-m", "tack"])
    other.unlink()
    assert not deploy.kept_by_another([str(other)])


def test_a_record_without_a_keeper_loads(home: Path) -> None:
    cfg = load(home, "")
    write(cfg.paths.state_dir / deploy.RECORD, json.dumps({"version": 1, "links": {}}))
    assert deploy.load_record(cfg.paths).keeper is None
    write(
        cfg.paths.state_dir / deploy.RECORD,
        json.dumps({"version": 1, "links": {}, "keeper": "tack"}),
    )
    with pytest.raises(ConfigError):
        deploy.load_record(cfg.paths)


@pytest.mark.parametrize("bad", ["plugin = 1\n", '[plugin]\noffer = "no"\n', "[plugin]\nx = 1\n"])
def test_the_setting_parses_strictly(home: Path, bad: str) -> None:
    with pytest.raises(ConfigError):
        load(home, bad)


def test_the_setting_through_the_cli(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert load(home, "").plugin_offer
    assert cli.main(["config", "set", "plugin.offer", "false"]) == 0
    assert not config.load().plugin_offer
    capsys.readouterr()
    assert cli.main(["config", "get", "plugin.offer"]) == 0
    assert capsys.readouterr().out == "false\n"
    assert cli.main(["config", "unset", "plugin.offer"]) == 0
    assert config.load().plugin_offer


@pytest.mark.parametrize(
    "offer", ["", "[plugin]\noffer = true # mine\n\n", "[plugin]\noffer = false\n\n"]
)
def test_removing_the_shipped_source_stops_the_offer(home: Path, offer: str) -> None:
    saves = home / "saves"
    before = f"after_save = \"echo {{path}} >> '{saves}'\"\n\n{offer}{SHIPPED}"
    cfg = load(home, before)
    sync.sync(cfg)
    manifest = cfg.paths.manifest

    assert cli.main(["remove", "tack", "--dry-run"]) == 0
    assert (manifest.read_text(), saves.exists()) == (before, False)

    assert cli.main(["remove", "tack"]) == 0
    after = config.load()
    assert (after.sources, after.plugin_offer) == ((), False)
    assert saves.read_text().splitlines() == [str(manifest)]
    assert ("# mine" in manifest.read_text()) == ("# mine" in offer)


def test_removing_another_source_leaves_the_offer(home: Path) -> None:
    load(home, '[[source]]\nname = "x"\npath = "~/x"\nskills = []\n')
    assert cli.main(["remove", "x"]) == 0
    assert "plugin" not in (home / ".config" / "tack" / "tack.toml").read_text()
