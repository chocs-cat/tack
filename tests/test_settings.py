"""`tack config` (design.md *Settings*, DEC-33), through the CLI."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

import pytest

from tack import settings
from tack.cli import main
from tests.helpers import link, load, skill, tree, write
from tests.standin import Standins

MANIFEST = """\
# How it gets back to my dotfiles.
after_save = "true"

[projects]
roots = ["~/Code", "../work"]   # mine

[harness.codex]
ignore = ["theirs"]

[[source]]
name = "mine"
path = "~/mine"

[[source]]
name = "v.endor"
git = "https://example.com/vendor.git"
ref = "main"
"""

SHIPPED = '\n[[source]]\nname = "tack"\nshipped = true\n'


@pytest.fixture
def file(home: Path) -> Path:
    return write(home / ".config" / "tack" / "tack.toml", MANIFEST)


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = main(["config", *argv])
    out, err = capsys.readouterr()
    return code, out, err


def data(file: Path) -> dict[str, Any]:
    return tomllib.loads(file.read_text())


def test_get_prints_the_bare_value(file: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for key, text in {
        "after_save": "true\n",
        "tui.group_by_source": "true\n",
        "tui.theme": "dark\n",
        "plugin.offer": "true\n",
        "upgrade.check": "true\n",
        "projects.roots": "~/Code\n../work\n",
        "projects.owners": "",
        "harness.codex.ignore": "theirs\n",
        "harness.claude-code.ignore": "",  # not the built-in entries
        "source.v.endor.ref": "main\n",
        "source.mine.subdir": "skills\n",
        "source.mine.harnesses": "claude-code\ncodex\n",
        "source.mine.autopush": "false\n",
    }.items():
        assert run(capsys, "get", key) == (0, text, ""), key


def test_get_json(file: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _, out, _ = run(capsys, "get", "source.v.endor.ref", "--json")
    assert json.loads(out) == {"key": "source.v.endor.ref", "value": "main", "set": True}
    _, out, _ = run(capsys, "get", "--json")
    every = {s["key"]: (s["value"], s["set"]) for s in json.loads(out)["settings"]}
    assert every == {
        "after_save": ("true", True),
        "tui.group_by_source": (True, False),
        "tui.theme": ("dark", False),
        "plugin.offer": (True, False),
        "upgrade.check": (True, False),
        "projects.roots": (["~/Code", "../work"], True),
        "projects.exclude": ([], False),
        "projects.owners": ([], False),
        "harness.claude-code.ignore": ([], False),
        "harness.codex.ignore": (["theirs"], True),
        "harness.antigravity.ignore": ([], False),
        "source.mine.subdir": ("skills", False),
        "source.mine.harnesses": (["claude-code", "codex"], False),
        "source.mine.autocommit": (False, False),
        "source.mine.autopush": (False, False),
        "source.v.endor.ref": ("main", True),
        "source.v.endor.subdir": ("skills", False),
        "source.v.endor.harnesses": (["claude-code", "codex"], False),
    }
    code, out, _ = run(capsys, "get")
    assert code == 0
    assert len(out.splitlines()) == len(every)


def test_without_a_manifest(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Defaults are read, putting one back writes nothing, and a change
    creates the file."""
    file = home / ".config" / "tack" / "tack.toml"
    _, out, _ = run(capsys, "get", "after_save", "--json")
    assert json.loads(out) == {"key": "after_save", "value": None, "set": False}
    assert run(capsys, "unset", "projects.roots")[0] == 0
    assert run(capsys, "set", "tui.group_by_source", "true")[0] == 0
    assert not file.exists()
    assert run(capsys, "set", "projects.owners", "me", "you")[0] == 0
    assert file.read_text() == '[projects]\nowners = ["me", "you"]\n'


def test_set_changes_only_its_line(file: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "set", "source.v.endor.ref", "v2", "--dry-run", "--json")
    dry = json.loads(out)
    assert code == 0
    assert file.read_text() == MANIFEST
    assert set(dry) == {"dry_run", "changes", "problems", "notes"}
    assert '-ref = "main"\n+ref = "v2"\n' in dry["changes"][0]["diff"]
    assert "tack update v.endor" in dry["notes"][0]["message"]
    assert run(capsys, "set", "source.v.endor.ref", "v2")[0] == 0
    assert file.read_text() == MANIFEST.replace('"main"', '"v2"')


def test_the_theme(file: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Setting the default removes the key, as `unset` does."""
    for back in (("set", "tui.theme", "dark"), ("unset", "tui.theme")):
        assert run(capsys, "set", "tui.theme", "light")[0] == 0
        assert data(file)["tui"] == {"theme": "light"}
        _, out, _ = run(capsys, "get", "tui.theme", "--json")
        assert json.loads(out) == {"key": "tui.theme", "value": "light", "set": True}
        assert run(capsys, *back)[0] == 0
        assert data(file)["tui"] == {}
        assert run(capsys, "get", "tui.theme") == (0, "dark\n", "")


def test_a_list_is_edited_as_the_manifest_has_it_now(home: Path) -> None:
    """As when the TUI's Config was loaded before there was a manifest."""
    cfg = load(home)
    file = write(home / ".config" / "tack" / "tack.toml", MANIFEST)
    settings.set_value(cfg, "projects.roots", add=["~/more"])
    assert data(file)["projects"]["roots"] == ["~/Code", "../work", "~/more"]


def test_a_list_is_replaced_or_edited(file: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def owners(*argv: str) -> Any:
        assert run(capsys, "set", "projects.owners", *argv)[0] == 0
        return data(file)["projects"].get("owners")

    assert owners("a", "b", "a") == ["a", "b"]
    assert owners("--add", "c", "a", "--remove", "b", "z") == ["a", "c"]
    before = file.read_text()
    assert owners("--add", "a", "--remove", "z") == ["a", "c"]
    assert file.read_text() == before
    assert owners("--remove", "a", "c") is None  # back at the default


EACH_KIND = pytest.mark.parametrize(("name", "at"), [("mine", 0), ("v.endor", 1), ("tack", 2)])


@EACH_KIND
def test_a_list_of_every_harness_is_not_no_list(
    file: Path, capsys: pytest.CaptureFixture[str], name: str, at: int
) -> None:
    """It requires each of them (DEC-47), so it is written, kept and shown as
    set, and only `unset` removes it (#132)."""
    file.write_text(MANIFEST + SHIPPED)
    key, both = f"source.{name}.harnesses", ["claude-code", "codex"]

    def harnesses(*argv: str) -> Any:
        assert run(capsys, "set", key, *argv)[0] == 0
        return data(file)["source"][at].get("harnesses")

    assert harnesses("--add", "codex") is None  # already there
    assert harnesses(*both) == both
    before = file.read_text()
    assert harnesses(*both) == both
    assert harnesses("--add", "codex") == both
    assert run(capsys, "set", "tui.theme", "light")[0] == 0
    assert run(capsys, "unset", "tui.theme")[0] == 0
    assert data(file)["source"][at]["harnesses"] == both
    _, out, _ = run(capsys, "get", key, "--json")
    assert json.loads(out) == {"key": key, "value": both, "set": True}
    file.write_text(before)

    assert harnesses("--remove", "codex") == ["claude-code"]
    assert harnesses("--add", "codex") == both
    assert run(capsys, "unset", key)[0] == 0
    assert file.read_text() == MANIFEST + SHIPPED


@EACH_KIND
def test_no_list_starts_from_the_installed_harnesses(
    file: Path, capsys: pytest.CaptureFixture[str], standins: Standins, name: str, at: int
) -> None:
    file.write_text(MANIFEST + SHIPPED)
    standins.remove("codex")
    key = f"source.{name}.harnesses"
    assert run(capsys, "get", key) == (0, "claude-code\n", "")
    _, out, _ = run(capsys, "get", key, "--json")
    assert json.loads(out) == {"key": key, "value": ["claude-code"], "set": False}

    assert run(capsys, "set", key, "--remove", "codex")[0] == 0  # not there
    assert file.read_text() == MANIFEST + SHIPPED
    code, _, err = run(capsys, "set", key, "--remove", "claude-code")
    assert (code, file.read_text()) == (2, MANIFEST + SHIPPED)
    assert "at least one" in err

    assert run(capsys, "set", key, "--add", "codex")[0] == 0
    assert data(file)["source"][at]["harnesses"] == ["claude-code", "codex"]


def test_paths(
    file: Path, home: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read from the current directory, written with `~`, and matched by the
    directory they name: `../work` is relative to the manifest's."""
    here = home / "here"
    here.mkdir()
    monkeypatch.chdir(here)
    key = "projects.roots"
    assert run(capsys, "set", key, "--add", str(home / "Code"), str(home / ".config/work"))[0] == 0
    assert file.read_text() == MANIFEST
    assert run(capsys, "set", key, "--add", "sub", "/srv/x/", "--remove", "~/.config/work")[0] == 0
    assert data(file)["projects"]["roots"] == ["~/Code", "~/here/sub", "/srv/x"]


def test_unset(file: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(capsys, "unset", "source.v.endor.ref")[0] == 0
    assert file.read_text() == MANIFEST.replace('ref = "main"\n', "")
    before = file.read_text()
    code, out, _ = run(capsys, "unset", "source.v.endor.ref", "--json")
    assert (code, json.loads(out)["changes"], json.loads(out)["notes"]) == (0, [], [])
    assert file.read_text() == before


@pytest.mark.parametrize(
    ("argv", "why"),
    [
        (["get", "projects"], "isn't a setting"),
        (["get", "source.mine.skills"], "isn't a setting"),
        (["get", "source.gone.ref"], "no source named 'gone'"),
        (["get", "harness.gone.ignore"], "no harness named 'gone'"),
        (["get", "source.mine.ref"], "is a path source"),
        (["set", "source.v.endor.autocommit", "true"], "is a git source"),
        (["set", "source.mine.autopush", "true"], "needs autocommit"),
        (["set", "source.mine.autocommit", "yes"], "true or false"),
        (["set", "tui.theme", "blue"], '"dark" or "light"'),
        (["set", "source.mine.harnesses", "gone"], "no harness named 'gone'"),
        (["set", "source.mine.harnesses", "--remove", "codex", "claude-code"], "at least one"),
        (["set", "source.mine.subdir", "../x"], "inside the source"),
        (["set", "source.mine.subdir", "a", "b"], "takes one value"),
        (["set", "source.mine.subdir", "--add", "a"], "isn't a list"),
        (["set", "projects.owners"], "needs a value"),
        (["set", "projects.owners", "a", "--add", "b"], "not both"),
        (["set", "projects.roots", ""], "can't be empty"),
        (["set", "projects.roots", "~nosuchuser/x"], "~nosuchuser"),
    ],
)
def test_refusals_write_nothing(
    file: Path, capsys: pytest.CaptureFixture[str], argv: list[str], why: str
) -> None:
    code, out, err = run(capsys, *argv)
    assert (code, out) == (2, "")
    assert why in err
    assert file.read_text() == MANIFEST


def test_it_never_syncs(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Taking a harness from a source leaves its links, and the note says what
    removes them; a setting that deploys nothing gets no note."""
    a = skill(home / "mine" / "skills", "a")
    load(home, '[[source]]\nname = "mine"\npath = "~/mine"\nautocommit = true\n')
    for d in (".claude", ".agents"):
        link(home / d / "skills" / "a", a)
    before = {d: tree(home / d) for d in (".claude", ".agents", "mine")}
    _, out, _ = run(capsys, "set", "source.mine.harnesses", "codex", "--json")
    result = json.loads(out)
    assert [c["action"] for c in result["changes"]] == ["write"]
    assert [(n["source"], "tack sync" in n["message"]) for n in result["notes"]] == [("mine", True)]
    _, out, _ = run(capsys, "set", "source.mine.autopush", "true", "--json")
    assert json.loads(out)["notes"] == []
    assert {d: tree(home / d) for d in before} == before
