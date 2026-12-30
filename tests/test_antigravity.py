"""Antigravity, the third built-in agent: installed or not, what it gets from
`sync`, and what still leaves it out (design.md *Harness fields*, *Installed
agents*). Its plugins are in test_antigravity_plugins.py."""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import pytest
from textual.pilot import Pilot
from textual.widgets import DataTable

from tack import autopath, doctor, scaffold, status, sync
from tack.cli import main
from tack.config import Config, UsageError
from tack.doctor import hooks, instructions
from tack.doctor.findings import Finding
from tack.installed import installed_harnesses
from tack.tui import projects
from tack.tui.app import TackApp
from tests.helpers import folder_only, ids, link, load, market, repo, skill, write
from tests.standin import Standins
from tests.test_autopath import GITHUB
from tests.test_tui import attention, drive, rows, settle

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
    assert standins.agy_ran is (how == "cli")  # `doctor` lists its plugins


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


# --- a skill it reads from Codex's directory ------------------------------------------

FOR_CODEX = MINE + 'skills = [{ name = "a", harnesses = ["codex"] }]\n'
THEIRS = '[[source]]\nname = "two"\npath = "~/two"\nharnesses = ["antigravity"]\n'


@pytest.mark.parametrize(
    ("manifest", "prepare", "synced", "shared"),
    [
        (FOR_CODEX, "", True, True),
        (FOR_CODEX, "", False, False),  # not there yet
        (FOR_CODEX, "a foreign skill for codex", False, False),
        (FOR_CODEX, "a dangling link of its own", True, True),
        (FOR_CODEX, "no antigravity", True, False),
        (FOR_CODEX + THEIRS, "", True, False),  # its own wins
        (FOR_CODEX + THEIRS, "", False, False),
        ('[harness.codex]\nskills_dir = "~/moved"\n' + FOR_CODEX, "", True, False),
        (MINE, "", True, False),  # it goes to both
        (MINE + 'harnesses = ["claude-code"]\n', "", True, False),
    ],
)
def test_a_skill_it_sees_without_being_meant_to(
    home: Path,
    mine: Path,
    standins: Standins,
    capsys: pytest.CaptureFixture[str],
    manifest: str,
    prepare: str,
    synced: bool,
    shared: bool,
) -> None:
    """`status` and `doctor` agree on it, and neither calls it a problem."""
    skill(home / "two" / "skills", "a")
    if prepare != "no antigravity":
        standins.add_agy()
    if prepare == "a foreign skill for codex":
        skill(home / ".agents" / "skills", "a")
    if prepare == "a dangling link of its own":
        link(home / SKILLS / "a", home / "gone")
    cfg = load(home, manifest)
    if synced:
        assert sync.sync(cfg).problems == []

    states = {(k.source, k.name): k.harnesses for k in status.status(cfg).skills}
    assert (states["mine", "a"].get(ANTIGRAVITY) == "shared") is shared
    found = [f for f in audit(cfg) if f.id == "shared-skill"]
    assert [(f.severity, f.harness, f.about) for f in found] == (
        [("info", ANTIGRAVITY, (("mine", "a"),))] if shared else []
    )
    if shared and not prepare:
        code, out = said(capsys, "doctor", "--global-only")
        assert (code, out["counts"]) == (0, {"error": 0, "warn": 0, "info": 1})
        assert sync.sync(cfg).changes == []


def test_a_skill_not_linked_in_either_yet_is_shared_once_codex_has_it(
    home: Path, mine: Path, standins: Standins
) -> None:
    """Another source's skill of that name wins only once it is there."""
    skill(home / "two" / "skills", "a")
    standins.add_agy()
    assert sync.sync(load(home, FOR_CODEX)).problems == []
    cfg = load(home, FOR_CODEX + THEIRS)
    for state, ids_ in ("shared", ["not-synced", "shared-skill"]), (None, []):
        states = {k.source: k.harnesses for k in status.status(cfg).skills}
        assert states["mine"].get(ANTIGRAVITY) == state
        assert sorted(ids(audit(cfg))) == ids_
        sync.sync(cfg)


# --- the instructions it reads --------------------------------------------------------

CLAUDE, CODEX = ".claude/CLAUDE.md", ".codex/AGENTS.md"
ITS = (".gemini/AGENTS.md", ".gemini/GEMINI.md", ".gemini/config/AGENTS.md",
       ".gemini/config/GEMINI.md")  # fmt: skip
IMPORTS = {CLAUDE: "@~/.codex/AGENTS.md\n", CODEX: "shared\n"}  # as many keep them


@pytest.mark.parametrize(
    ("files", "out"),
    [
        *[({**IMPORTS, f: "-> " + CODEX}, []) for f in ITS],
        *[({**IMPORTS, f: "shared\n"}, []) for f in ITS],
        # Claude Code's imports Codex's, and Antigravity's is a copy of that one.
        ({**IMPORTS, ITS[1]: "\nshared\n\n"}, []),
        ({**IMPORTS, ITS[0]: "@[the rest](~/.codex/AGENTS.md)\n"}, []),
        ({**IMPORTS, ITS[2]: "See @[it](../../.codex/AGENTS.md).\n"}, []),
        ({**IMPORTS, ITS[0]: "`@[it](~/.codex/AGENTS.md)`\n"}, [ANTIGRAVITY]),
        ({**IMPORTS, ITS[0]: "@~/.codex/AGENTS.md\n"}, [ANTIGRAVITY]),  # only a reference
        ({**IMPORTS, ITS[0]: "its own\n", ITS[3]: "shared\n"}, []),  # any one of them
        ({**IMPORTS, ITS[0]: "its own\n", ITS[3]: "more\n"}, [ANTIGRAVITY]),
        ({**IMPORTS, ITS[0]: ""}, [ANTIGRAVITY]),
        # An empty file has nothing to offer the others.
        ({CLAUDE: "x\n", ITS[1]: ""}, ["codex", None]),
        ({CODEX: "x\n", ITS[1]: ""}, ["claude-code", None]),
        ({CLAUDE: "x\n", CODEX: "y\n", ITS[1]: ""}, [None, None]),
        (IMPORTS, [ANTIGRAVITY]),
        # Claude Code's file is only an import, which Antigravity doesn't follow.
        ({**IMPORTS, ITS[0]: "-> " + CLAUDE}, [ANTIGRAVITY]),
        ({**IMPORTS, ITS[0]: "@[c](~/.claude/CLAUDE.md)\n"}, [ANTIGRAVITY]),
        ({CLAUDE: "@R.md\n", ".claude/R.md": "r", ITS[0]: "@[c](~/.claude/CLAUDE.md)"}, [None]),
        (
            {
                CLAUDE: "@R.md\n",
                ".claude/R.md": "r",
                ITS[0]: "@[c](~/.claude/CLAUDE.md) @[r](~/.claude/R.md)\n",
            },
            [],
        ),
        (
            {CODEX: "@[it](~/x.md)\n", CLAUDE: "-> " + CODEX, ITS[0]: "-> " + CODEX, "x.md": "x"},
            [ANTIGRAVITY],
        ),
        # They agree only through Claude Code's file.
        ({CODEX: "x\n", CLAUDE: "x\n@~/.gemini/GEMINI.md\n", ITS[1]: "y\n"}, ["codex"]),
        ({CODEX: "@[c](~/.claude/CLAUDE.md)\n", CLAUDE: "x\n", ITS[1]: "x\n"}, ["codex"]),
        ({CLAUDE: "x\n", CODEX: "y\n", ITS[0]: "y\n"}, ["claude-code"]),
        # Antigravity's two files are all that ties the others together.
        ({CLAUDE: "x\n", CODEX: "y\n", ITS[0]: "x\n", ITS[1]: "y\n"}, []),
        ({ITS[0]: "x\n"}, ["claude-code", "codex"]),
        # All different: held against the first, and there is no telling which is wrong.
        ({CLAUDE: "x\n", CODEX: "y\n", ITS[0]: "z\n"}, [None, None]),
        ({CLAUDE: "", CODEX: "\n", ITS[0]: ""}, []),
        ({}, []),
    ],
)
def test_instructions_split(
    home: Path, standins: Standins, files: dict[str, str], out: list[str | None]
) -> None:
    standins.add_agy()
    lay(home, files)
    if ".claude/R.md" in files:
        no_codex(home, standins)
    found = split(home)
    assert [f.harness for f in found] == out
    assert all(ANTIGRAVITY in f.message for f in found if f.harness == ANTIGRAVITY)


def lay(home: Path, files: dict[str, str]) -> None:
    for file, text in files.items():
        (home / file).unlink(missing_ok=True)
        if text.startswith("-> "):
            link(home / file, home / text.removeprefix("-> "))
        else:
            write(home / file, text)


def no_codex(home: Path, standins: Standins) -> None:
    standins.remove("codex")
    if (home / ".codex").exists():
        (home / ".codex").rmdir()


def split(home: Path) -> list[Finding]:
    return list(instructions.check_global(load(home)))  # without the rest of doctor's checks


RTK = {CLAUDE: "mine\n@RTK.md\n", ".claude/RTK.md": "@more.md\n", ".claude/more.md": "more\n"}
EACH = "@[c](~/.claude/CLAUDE.md)\n@[r](~/.claude/RTK.md)\n@[m](~/.claude/more.md)\n"


@pytest.mark.parametrize(
    "there", [None, "", "-> " + CLAUDE, "@[c](~/.claude/CLAUDE.md)\n", "mine\n@RTK.md\n"]
)
@pytest.mark.parametrize(
    ("files", "says", "does"),
    [
        (IMPORTS, "~/.codex/AGENTS.md", ["-> " + CODEX, "@[a](~/.codex/AGENTS.md)"]),
        (RTK, "each of these", [EACH]),
    ],
)
def test_doing_what_the_split_says_ends_it(
    home: Path,
    standins: Standins,
    files: dict[str, str],
    says: str,
    does: list[str],
    there: str | None,
) -> None:
    """Whether Antigravity has nothing yet, or already has Claude Code's file, by
    link, include or copy."""
    standins.add_agy()
    lay(home, files | ({ITS[0]: there} if there else {}))
    if CODEX not in files:
        no_codex(home, standins)
    (found,) = split(home)
    assert says in found.message
    if files is RTK:
        assert "~/.claude/CLAUDE.md, ~/.claude/RTK.md, ~/.claude/more.md" in found.message
    assert "a link to ~/.claude/CLAUDE.md" not in found.message
    if files is RTK:
        assert "differ," not in found.message
    for text in does:
        lay(home, {ITS[0]: text})
        assert split(home) == []


def test_the_split_names_the_direction_that_works(home: Path, standins: Standins) -> None:
    """With words of its own in each, Claude Code can take Antigravity's file; not
    the other way round."""
    standins.add_agy()
    lay(home, {**RTK, ITS[0]: "z\n"})
    no_codex(home, standins)
    (found,) = split(home)
    assert "make ~/.claude/CLAUDE.md a link to ~/.gemini/AGENTS.md, or import" in found.message
    for text in "-> " + ITS[0], "@~/.gemini/AGENTS.md\n":
        lay(home, {CLAUDE: text})
        assert split(home) == []


def test_text_moves_where_no_link_or_include_works(home: Path, standins: Standins) -> None:
    """Codex follows no includes, so Antigravity's would never reach it."""
    standins.add_agy()
    lay(home, {CODEX: "@[it](~/x.md)\n", ITS[0]: "-> " + CODEX, "x.md": "x\n"})
    standins.remove("claude")
    (found,) = [f for f in split(home) if f.harness is None]
    assert "put the text of ~/x.md in ~/.codex/AGENTS.md itself" in found.message
    lay(home, {CODEX: "x\n"})
    assert not [f for f in split(home) if f.harness is None]


def test_an_include_that_a_link_would_drop_is_kept(home: Path, standins: Standins) -> None:
    """Its own file already includes what Claude Code's imports; replaced by a link,
    it wouldn't, so the message offers only to add an include."""
    standins.add_agy()
    its = "its own\n@[r](~/.claude/RTK.md)\n"
    lay(home, {CLAUDE: "mine\n@RTK.md\n", ".claude/RTK.md": "r\n", ITS[0]: its})
    no_codex(home, standins)
    (found,) = split(home)
    assert found.message.endswith(
        "; include ~/.claude/CLAUDE.md in ~/.gemini/AGENTS.md as `@[label](path)`"
    )
    lay(home, {ITS[0]: its + "@[c](~/.claude/CLAUDE.md)\n"})
    assert split(home) == []


def test_text_moves_to_the_file_the_others_read(home: Path, standins: Standins) -> None:
    """All three read Antigravity's file, and only it follows the include there."""
    standins.add_agy()
    lay(home, {CLAUDE: "@~/.gemini/AGENTS.md\n", CODEX: "-> " + ITS[0]})
    lay(home, {ITS[0]: "@[m](more.md)\n", ".gemini/more.md": "more\n"})
    (found,) = split(home)
    assert "; put the text of ~/.gemini/more.md in ~/.gemini/AGENTS.md itself" in found.message
    assert "a link to" not in found.message
    lay(home, {ITS[0]: "more\n"})
    assert split(home) == []


def test_codex_is_never_told_to_import(home: Path, standins: Standins) -> None:
    standins.add_agy()
    lay(home, {CODEX: "x\n", ITS[0]: "z\n"})
    standins.remove("claude")
    (found,) = [f for f in split(home) if f.harness is None]
    assert found.message.endswith(
        "; make one a link to the other, or include ~/.codex/AGENTS.md in ~/.gemini/AGENTS.md "
        "as `@[label](path)`"
    )


def test_no_layout_stops_the_split(home: Path, standins: Standins) -> None:
    """Whatever each file is, links in a circle included, every finding has a message
    that says what to do."""
    standins.add_agy()
    files = (CLAUDE, CODEX, ITS[0])
    choices = [
        [None, "", f"{file}\n", f"@~/{a}\n", f"@[b](~/{b})\n", f"-> {a}", f"-> {b}"]
        for file, a, b in (
            (CLAUDE, CODEX, ITS[0]),
            (CODEX, CLAUDE, ITS[0]),
            (ITS[0], CLAUDE, CODEX),
        )
    ]
    cfg = load(home)
    for texts in itertools.product(*choices):
        for file in files:
            (home / file).unlink(missing_ok=True)
        lay(home, {f: t for f, t in zip(files, texts, strict=True) if t is not None})
        for found in instructions.check_global(cfg):
            assert found.message.rpartition("; ")[2], texts


def test_two_agents_out_of_step_are_named_together(home: Path, standins: Standins) -> None:
    """Whichever two are installed."""
    write(home / CLAUDE, "x\n")
    write(home / CODEX, "y\n")
    write(home / ITS[1], "z\n")
    standins.remove("codex")
    (home / CODEX).unlink()
    (home / ".codex").rmdir()
    standins.add_agy()
    (found,) = audit(load(home))
    assert (found.id, found.harness, found.path) == ("instructions-split", None, home / CLAUDE)
    assert found.message.startswith(
        "claude-code and antigravity get different instructions: ~/.claude/CLAUDE.md and "
        "~/.gemini/GEMINI.md differ"
    )


# --- in a project ---------------------------------------------------------------------


@pytest.mark.parametrize("moved", [False, True])
def test_project_findings_name_it_where_it_reads_what_codex_reads(home: Path, moved: bool) -> None:
    """On every machine, whichever agents it has."""
    table = 'project_skills_dir = ".gemini/skills"\nproject_instructions = "GEMINI.md"\n'
    cfg = load(home, "[harness.antigravity]\n" + table if moved else "")
    p = repo(home / "p", {"CLAUDE.md": "x\n"})
    skill(p / ".claude" / "skills", "a")
    found = {f.id: f.message for f in doctor.check_project(cfg, p)}
    who = "Codex" if moved else "Codex and Antigravity"
    assert found["agents-md-missing"].startswith(f"{who} get{'s' if moved else ''} no instructions")
    assert found["claude-only-skills"].startswith(f"{who} can't see 1 skill in .claude/skills")


# --- plugins that go nowhere ------------------------------------------------------------


SHIPPED = '[[source]]\nname = "tack"\nshipped = true\n'


@pytest.mark.parametrize(
    ("here", "source", "clis"),
    [
        ("folder", "shipped", "`codex` isn't"),
        ("its folder", "shipped", "`agy` isn't"),
        ("defined", "path", "`claude`, `codex` and `agy` aren't"),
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
    if here == "its folder":
        there(home, standins, "folder")
    table = COMPLETE.replace(ANTIGRAVITY, "mine") if here == "defined" else ""
    load(
        home,
        table + SHIPPED if source == "shipped" else table + MINE + 'skills = []\nplugins = "*"\n',
    )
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
        ("cli", None, '"*"', True),
        ("folder", None, '"*"', False),
        ("cli", ["claude-code", "codex"], '"*"', True),
        ("cli", ALL, '"*"', True),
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
def test_an_unreadable_hook_file_of_its_stops_no_fix(
    home: Path, standins: Standins, table: str
) -> None:
    standins.add_agy()
    hook = json.dumps(HOOK)
    for file in (".claude/settings.json", ".codex/hooks.json"):
        write(home / file, hook)
    p = repo(home / "p", {".claude/settings.json": hook, ".codex/hooks.json": hook})
    name = ".gemini/settings.json" if table == COMPLETE else ".agents/hooks.json"
    its = name if table == COMPLETE else ".gemini/config/hooks.json"
    write(home / its, "not JSON")
    write(p / name, "not JSON")
    cfg = load(home, table)
    for found, file in ((audit(cfg), home / its), (doctor.check_project(cfg, p), p / name)):
        ((id, harness, path),) = [(f.id, f.harness, f.path) for f in found]
        assert (id, harness, path) == ("unreadable-file", ANTIGRAVITY, file)

    (p / ".codex" / "hooks.json").unlink()
    assert ids(doctor.check_project(cfg, p)) == ["unreadable-file", "hook-one-harness"]
    assert doctor.check_project(cfg, p)[1].command == ("tack", "fix", str(p), "hooks")
    assert scaffold.fix(cfg, p, []).problems == []
    assert json.loads((p / ".codex" / "hooks.json").read_text()) == HOOK
    assert (p / name).read_text() == "not JSON"
    with pytest.raises(UsageError, match="antigravity"):
        scaffold.fix(cfg, p, ["hooks"], source=ANTIGRAVITY)


def run_(command: str) -> dict[str, str]:
    return {"type": "command", "command": command}


def group(command: str, matcher: str = "") -> dict[str, Any]:
    return {"matcher": matcher, "hooks": [run_(command)]}


def test_its_hook_file_is_read_in_its_own_shape(home: Path) -> None:
    def read(value: object) -> list[tuple[str, str, str]]:
        file = write(home / "hooks.json", json.dumps(value))
        return [(h.event, h.matcher, h.command) for h in hooks.read_antigravity(file)]

    shapes = {
        "gate": {"PreToolUse": [group("gate", "run_command")], "PostToolUse": [group("fmt")]},
        "ends": {e: [run_(e)] for e in ("SessionStart", "PreInvocation", "PostInvocation", "Stop")},
        "on": {"enabled": True, "Stop": [run_("on")]},
        "off": {"enabled": False, "Stop": [run_("off")]},
        "new": {"PreCompact": [run_("direct"), group("grouped", "x")]},
    }
    assert read(shapes) == [
        ("PreToolUse", "run_command", "gate"),
        ("PostToolUse", "", "fmt"),
        *((e, "", e) for e in ("SessionStart", "PreInvocation", "PostInvocation", "Stop")),
        ("Stop", "", "on"),
        ("PreCompact", "", "direct"),
        ("PreCompact", "x", "grouped"),
    ]
    odd: list[Any] = [
        None,
        1,
        "x",
        [],
        {},
        [None],
        [1],
        [[]],
        [{}],
        {"hooks": None},
        [{"hooks": 1}],
    ]
    for value in [*odd, *HOOK.values()]:
        read(value)
        read({"a": value})
        for event in ("PreToolUse", "Stop", "Other"):
            read({"a": {event: value}})
            read({"a": {event: [group("x") | {"hooks": value}, {"command": value}]}})
    assert read({"a": HOOK["hooks"]}) == []  # a group where Antigravity wants a handler
    assert hooks.read_antigravity(home / "missing.json") == []


def claude(*events: str, script: str = "scripts/gate") -> str:
    return json.dumps({"hooks": {e: [group(script, "Bash")] for e in events}})


def compared(found: list[Finding]) -> list[tuple[str, str]]:
    """The notes about Antigravity: each hook, and where it runs."""
    notes = [f for f in found if f.harness == ANTIGRAVITY]
    assert all((f.id, f.severity, f.fix, f.command) == (NOTE, "info", None, None) for f in notes)
    return [
        (f.message.split(" runs in ")[0], f.message.split(" runs in ")[1].split(";")[0])
        for f in notes
    ]


NOTE = "hook-one-harness"
BOTH = "claude-code, codex"


@pytest.mark.parametrize(
    ("its", "found"),
    [
        (None, [("`scripts/gate` (PreToolUse, Stop)", f"{BOTH}, not antigravity")]),
        ({"g": {"Stop": [run_("../scripts/gate")]}}, []),
        ({"g": {"SessionStart": [run_("gate")], "PreToolUse": [group("gate")]}}, []),
        (
            {"g": {"enabled": False, "Stop": [run_("gate")]}},
            [("`scripts/gate` (PreToolUse, Stop)", f"{BOTH}, not antigravity")],
        ),
        (
            {"g": {"Stop": [run_("gate"), run_("mine")], "PreInvocation": [run_("a/mine")]}},
            [("`mine` (Stop, PreInvocation)", f"antigravity, not {BOTH}")],
        ),
    ],
)
def test_hooks_that_dont_run_everywhere_are_noted(
    home: Path, standins: Standins, its: Any, found: list[tuple[str, str]]
) -> None:
    hook = claude("PreToolUse", "Stop")
    p = repo(home / "p", {".claude/settings.json": hook, ".codex/hooks.json": hook})
    for file in (home / ".claude/settings.json", home / ".codex/hooks.json"):
        write(file, hook)
    if its is not None:
        write(home / ".gemini/config/hooks.json", json.dumps(its))
        write(p / ".agents/hooks.json", json.dumps(its))
    cfg = load(home)
    standins.add_agy()
    assert compared(audit(cfg)) == found
    project = doctor.check_project(cfg, p)
    assert compared(project) == found
    assert len(project) == len(found)
    assert main(["doctor", str(p), "--projects-only"]) == 0
    assert not projects.needs_attention(doctor.Project(p, project))


def test_the_other_twos_findings_dont_change(home: Path, standins: Standins) -> None:
    """Beside a hook only one of them has, and one that differs: with Antigravity
    installed or not, and whatever its file says."""
    ours = {"hooks": {"Stop": [group("one")], "PreToolUse": [group("two", "Bash")]}}
    theirs = {"hooks": {"PreToolUse": [group("two", "Edit")]}}
    p = home / "p"
    for at in (home, p):
        write(at / ".claude/settings.json", json.dumps(ours))
        write(at / ".codex/hooks.json", json.dumps(theirs))
    cfg = load(home)
    absent = [audit(cfg), doctor.check_project(cfg, p)]
    assert sorted(ids(absent[1])) == ["hook-mismatch", NOTE]
    standins.add_agy()
    for its in (None, {}, {"g": {"Stop": [run_("one"), run_("three")]}}):
        for file in (home / ".gemini/config/hooks.json", p / ".agents/hooks.json"):
            if its is not None:
                write(file, json.dumps(its))
        now = [audit(cfg), doctor.check_project(cfg, p)]
        assert [[f for f in fs if f.harness != ANTIGRAVITY] for fs in now] == absent
        only = [("`three` (Stop)", f"antigravity, not {BOTH}")] if its else []
        lacks = "`one` (Stop)", "claude-code, not antigravity"
        differs = "`two` (PreToolUse)", f"{BOTH}, not antigravity"
        assert [compared(fs) for fs in now] == [[*([] if its else [lacks]), differs, *only]] * 2


def test_beside_one_other_agent(home: Path, standins: Standins) -> None:
    standins.remove("codex")
    standins.add_agy()
    write(home / ".claude/settings.json", claude("Stop"))
    cfg = load(home)
    assert compared(audit(cfg)) == [("`scripts/gate` (Stop)", "claude-code, not antigravity")]
    write(home / ".gemini/config/hooks.json", json.dumps({"g": {"Stop": [run_("mine")]}}))
    write(home / ".claude/settings.json", "{")  # then nothing tells what it runs
    assert compared([f for f in audit(cfg) if f.id == NOTE]) == []


def test_its_project_file_is_checked_on_every_machine(home: Path) -> None:
    p = repo(home / "p")
    home_path = {"g": {"Stop": [run_("/Users/someone/gate")]}}
    file = write(p / ".agents/hooks.json", json.dumps(home_path))
    cfg = load(home)
    (f,) = doctor.check_project(cfg, p)
    assert (f.id, f.path) == ("hook-hardcoded-home", file)
    file.write_text("{")
    (f,) = doctor.check_project(cfg, p)
    assert (f.id, f.path, f.severity) == ("unreadable-file", file, "error")
    write(home / ".gemini/config/hooks.json", "{")  # now it is
    assert ids(audit(cfg)) == ["unreadable-file"]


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

        # One Codex has and it wasn't meant to see: shown, and no problem.
        load(home, MINE + 'harnesses = ["codex"]\n')
        await pilot.press("r")
        await settle(pilot)
        await pilot.press("s")
        await settle(pilot)
        await pilot.press("y")
        await settle(pilot)
        await pilot.press("escape")
        await settle(pilot)
        source, row = rows(app, "skills")
        assert (source[1:], row[1:]) == (["", "", ""], ["-", "linked", "shared"])
        assert attention(app, "global") == "Global: nothing needs attention"

    drive(scenario)
