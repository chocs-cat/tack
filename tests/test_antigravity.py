"""Antigravity, the third built-in agent: installed or not, what it gets from
`sync`, and what still leaves it out (design.md *Harness fields*, *Installed
agents*). No test gives it a CLI that answers: tack has no reason to run it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from textual.pilot import Pilot
from textual.widgets import DataTable

from tack import autopath, doctor, scaffold, status, sync
from tack.cli import main
from tack.config import Config, UsageError
from tack.doctor.findings import Finding
from tack.installed import installed_harnesses
from tack.tui.app import TackApp
from tests.helpers import folder_only, ids, load, market, repo, skill, tree, write
from tests.standin import Standins
from tests.test_autopath import GITHUB
from tests.test_tui import drive, rows

MINE = '[[source]]\nname = "mine"\npath = "~/mine"\n'
SKILLS = ".gemini/config/skills"
ANTIGRAVITY = "antigravity"
ALL = ["claude-code", "codex", ANTIGRAVITY]
PARTIAL = '[harness.antigravity]\nignore = ["theirs"]\n'
COMPLETE = """
[harness.antigravity]
skills_dir = "~/.gemini/config/skills"
project_skills_dir = ".agents/skills"
instructions = "~/.gemini/GEMINI.md"
project_instructions = "AGENTS.md"
hooks = "~/.gemini/settings.json"
project_hooks = [".gemini/settings.json"]
"""


@pytest.fixture
def mine(home: Path) -> Path:
    for name in ("a", "b"):
        skill(home / "mine" / "skills", name)
    return home / "mine" / "skills"


def there(home: Path, standins: Standins, how: str) -> None:
    """Antigravity, by its CLI or its folder."""
    if how == "cli":
        standins.add_agy()
    elif how == "folder":
        write(home / ".gemini" / "config" / "config.json", "{}")


def links(home: Path) -> set[str]:
    d = home / SKILLS
    return {p.name for p in d.iterdir()} if d.exists() else set()


def audit(cfg: Config) -> list[Finding]:
    return doctor.run(cfg, project_checks=False).findings


def said(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, Any]:
    capsys.readouterr()
    code = main([*args, "--json"])
    return code, json.loads(capsys.readouterr().out)


# --- skills -----------------------------------------------------------------------------


@pytest.mark.parametrize("table", ["", PARTIAL, COMPLETE])
@pytest.mark.parametrize(
    ("how", "named", "gets"),
    [
        ("cli", False, True),
        ("folder", False, True),
        ("absent", False, False),
        ("absent", True, True),
    ],
)
def test_it_gets_skills_where_it_is_installed_or_named(
    home: Path,
    mine: Path,
    standins: Standins,
    capsys: pytest.CaptureFixture[str],
    table: str,
    how: str,
    named: bool,
    gets: bool,
) -> None:
    there(home, standins, how)
    harnesses = f"harnesses = {json.dumps(ALL)}\n" if named else ""
    cfg = load(home, table + MINE + harnesses)
    lacking = [f.harness for f in audit(cfg) if f.id == "not-synced"]
    assert lacking.count(ANTIGRAVITY) == (2 if gets else 0)

    assert said(capsys, "sync")[0] == 0
    assert links(home) == ({"a", "b"} if gets else set())
    code, st = said(capsys, "status")
    want = dict.fromkeys(ALL if gets else ALL[:2], "linked")
    assert (code, [k["harnesses"] for k in st["skills"]]) == (0, [want, want])
    assert said(capsys, "doctor", "--global-only") == (
        0,
        {
            "manifest": str(cfg.manifest),
            "projects": [],
            "clones": [],
            "findings": [],
            "counts": {"error": 0, "warn": 0, "info": 0},
        },
    )
    if how == "absent" and not named:
        assert not (home / ".gemini").exists()
    assert not standins.agy_ran


def test_a_skill_for_it_alone(home: Path, mine: Path, standins: Standins) -> None:
    cfg = load(home, MINE + 'skills = [{ name = "a", harnesses = ["antigravity"] }]\n')
    assert sync.sync(cfg).problems == []
    assert links(home) == {"a"}
    assert not (home / ".agents").exists()
    assert not (home / ".claude" / "skills").exists()
    assert installed_harnesses(cfg) == ("claude-code", "codex")  # tack made that folder itself

    # Something else in the way, then a deselected skill's link: as in the others.
    skill(home / SKILLS, "b")
    cfg = load(home, MINE + 'harnesses = ["antigravity"]\n')
    (problem,) = sync.sync(cfg).problems
    assert (problem.kind, problem.harness) == ("conflict", ANTIGRAVITY)
    (found,) = audit(cfg)
    assert (found.id, found.harness) == ("not-synced", ANTIGRAVITY)
    cfg = load(home, MINE + 'skills = ["b"]\nharnesses = ["codex"]\n')
    left = [f for f in audit(cfg) if f.harness == ANTIGRAVITY]
    assert [f.path for f in left] == [home / SKILLS / "a"]
    sync.sync(cfg)
    assert links(home) == {"b"}


# --- what still leaves it out -----------------------------------------------------------


def test_plugins_go_to_the_other_two(home: Path, standins: Standins) -> None:
    write(market(home / "mine", "p") / "plugins" / "p" / "README.md", "p\n")
    standins.add_agy()
    for harnesses in ("", f"harnesses = {json.dumps(ALL)}\n"):
        cfg = load(home, MINE + 'skills = []\nplugins = ["p"]\n' + harnesses)
        result = sync.sync(cfg)
        assert (result.problems, result.notes) == ([], [])
        (p,) = status.status(cfg).plugins
        assert p.harnesses == {"claude-code": "installed", "codex": "installed"}
        assert audit(cfg) == []
    assert not standins.agy_ran


SHIPPED = '[[source]]\nname = "tack"\nshipped = true\n'


@pytest.mark.parametrize(
    ("here", "source", "clis"),
    [
        ("folder", "shipped", "`codex` isn't"),
        (ANTIGRAVITY, "shipped", "`claude` and `codex` aren't"),
        (ANTIGRAVITY, "path", "`claude` and `codex` aren't"),
        ("claude", "shipped", None),
        ("nothing", "shipped", None),  # there, the note that there is no agent covers it
    ],
)
def test_sync_says_when_plugins_go_nowhere(
    home: Path,
    standins: Standins,
    capsys: pytest.CaptureFixture[str],
    here: str,
    source: str,
    clis: str | None,
) -> None:
    write(market(home / "mine", "p") / "plugins" / "p" / "README.md", "p\n")
    if here != "claude":
        standins.remove("claude")
    if here == "folder":
        folder_only(home, standins, "codex")
    else:
        standins.remove("codex")
    if here == ANTIGRAVITY:
        standins.add_agy()
    load(home, SHIPPED if source == "shipped" else MINE + 'skills = []\nplugins = "*"\n')
    for args in (["sync", "--dry-run"], ["sync"]):
        code, out = said(capsys, *args)
        assert (code, out["problems"]) == (0, [])
        notes = [n["message"] for n in out["notes"]]
        about = [n for n in notes if "goes to no agent here" in n]
        assert len(about) == (clis is not None)
        assert all(clis in n for n in about if clis)
        assert len(notes) == (clis is not None or here == "nothing")
    assert audit(load(home)) == []


@pytest.mark.parametrize(
    ("how", "harnesses", "skills", "switches"),
    [
        ("absent", None, '"*"', True),
        ("cli", None, '"*"', False),
        ("folder", None, '"*"', False),
        ("cli", ["claude-code", "codex"], '"*"', True),
        ("absent", ALL, '"*"', False),
        ("absent", None, '[{ name = "tack", harnesses = ["antigravity"] }]', False),
    ],
)
def test_the_switch_never_takes_its_skills_away(
    home: Path,
    standins: Standins,
    how: str,
    harnesses: list[str] | None,
    skills: str,
    switches: bool,
) -> None:
    there(home, standins, how)
    text = f'[[source]]\nname = "tack"\ngit = "{GITHUB}"\nskills = {skills}\n'
    if harnesses:
        text += f"harnesses = {json.dumps(harnesses)}\n"
    assert (autopath.due(load(home, text)) == "switch") is switches


HOOK = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "scripts/check"}]}]}}


@pytest.mark.parametrize("table", ["", PARTIAL, COMPLETE])
def test_hooks_are_compared_between_the_other_two(
    home: Path, standins: Standins, table: str
) -> None:
    """Both scopes, and the fix, whatever Antigravity's own files hold."""
    standins.add_agy()
    hook = json.dumps(HOOK)
    for file in (".claude/settings.json", ".codex/hooks.json"):
        write(home / file, hook)
    p = repo(home / "p", {".claude/settings.json": hook, ".codex/hooks.json": hook})
    for file in (".gemini/config/hooks.json", ".gemini/settings.json"):
        write(home / file, "not JSON")
    for file in (".agents/hooks.json", ".gemini/settings.json"):
        write(p / file, "not JSON")
    cfg = load(home, table)
    assert audit(cfg) == []
    assert doctor.check_project(cfg, p) == []

    (p / ".codex" / "hooks.json").unlink()
    assert ids(doctor.check_project(cfg, p)) == ["hook-one-harness"]
    before = tree(p / ".agents")
    assert scaffold.fix(cfg, p, []).problems == []
    assert json.loads((p / ".codex" / "hooks.json").read_text()) == HOOK
    assert tree(p / ".agents") == before
    with pytest.raises(UsageError, match="antigravity"):
        scaffold.fix(cfg, p, ["hooks"], source=ANTIGRAVITY)


# --- the TUI ----------------------------------------------------------------------------


@pytest.mark.usefixtures("no_offer")
def test_a_skill_in_three_agents_fits_80_columns(home: Path, standins: Standins) -> None:
    standins.add_agy()
    skill(home / "mine" / "skills", "a-skill-with-a-fairly-long-name")
    sync.sync(load(home, MINE))

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await pilot.resize_terminal(80, 24)
        await pilot.pause()
        assert rows(app, "skills")[1][1:] == ["linked", "linked", "linked"]
        table = app.query_one("#skills-table", DataTable)
        assert table.virtual_size.width <= table.size.width

    drive(scenario)
