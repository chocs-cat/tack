"""The TUI's Projects view (design.md *The TUI*). What it shows and offers is
plain functions, tested here in tables; only what needs the app starts it
(#146)."""

from __future__ import annotations

import asyncio
import json
import threading
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest
from catkit_py.tui import STYLES
from rich.cells import cell_len
from textual.pilot import Pilot
from textual.widgets import DataTable, TextArea

from tack import doctor
from tack.config import Config
from tack.doctor.findings import SEVERITIES, Finding, Severity
from tack.doctor.projects import uncovered
from tack.tui import projects
from tack.tui.app import TackApp
from tack.tui.dialogs import ActionScreen, ChooseScreen
from tests.helpers import git, load, repo, skill, tree, write
from tests.test_doctor_hooks import settings
from tests.test_tui import (
    attention,
    body,
    detail,
    drive,
    footer,
    heading,
    rows,
    said,
    settle,
    summary,
    tab,
)

pytestmark = pytest.mark.usefixtures("no_offer")

MD, HOOKS, CODEX = "CLAUDE.md", ".claude/settings.json", ".codex/config.toml"
NOTIFY = settings(("Stop", "", "./notify"))
PLUGIN = json.dumps({"enabledPlugins": {"foo@mk": True}})
# A project's files, and what its row says: instructions, skills, hooks, plugins.
OK = "in step"
STATES = {
    "in step": ({"AGENTS.md": "x\n", MD: "@AGENTS.md\n"}, [OK, OK, OK, OK]),
    "instructions": ({MD: "x\n"}, ["1 error", OK, OK, OK]),
    "skills": ({".agents/skills/s/SKILL.md": "x"}, [OK, "1 error", OK, OK]),
    "hooks": ({HOOKS: NOTIFY}, [OK, OK, "1 warning", OK]),
    "an info": (
        {f: settings(("Stop", "", "/Users/me/notify")) for f in (HOOKS, ".codex/hooks.json")},
        [OK, OK, "2 info", OK],
    ),
    "plugins": ({HOOKS: PLUGIN}, [OK, OK, OK, "1 warning"]),
    "a hook file that can't be read": ({HOOKS: "{"}, [OK, OK, "1 error", OK]),
    "several": (
        {MD: "x\n", ".claude/skills/a/SKILL.md": "x", ".agents/skills/b/SKILL.md": "x"},
        ["1 error", "2 errors", OK, OK],
    ),
}


def audited(
    home: Path, files: dict[str, str], name: str = "p", manifest: str = ""
) -> doctor.Project:
    p = home / name
    for rel, text in files.items():
        write(p / rel, text)
    return doctor.Project(p, doctor.check_project(load(home, manifest), p))


def cells(p: doctor.Project, width: int = 160) -> list[str]:
    return [said(cell) for cell in projects.table([p], width)[0]]


def test_a_finding_changes_its_areas_state_alone(home: Path) -> None:
    for i, (case, (files, states)) in enumerate(STATES.items()):
        p = audited(home, files, f"p{i}")
        assert cells(p) == [f"~/p{i}", *states], case

    # A plugin settings file no harness lists for its hooks is the plugins'.
    elsewhere = '[harness.codex]\nproject_hooks = [".codex/hooks.json"]\n'
    p = audited(home, {CODEX: "="}, "toml", elsewhere)
    assert cells(p) == ["~/toml", OK, OK, OK, "1 error"]


def test_an_areas_status() -> None:
    p = Path("/p")
    cases: list[tuple[list[Severity], str, str]] = [
        ([], "✓ in step", "ok"),
        (["info"], "○ 1 info", "muted"),
        (["info", "warn"], "! 1 warning, 1 info", "warn"),
        (["warn", "error"], "✗ 1 error, 1 warning", "error"),
    ]
    for severities, shown, style in cases:
        project = doctor.Project(p, [_finding("x", s) for s in severities])
        hooks = projects.table([project], 160)[0][3]
        assert (hooks.plain, hooks.style) == (shown, STYLES[style])
        assert shown.split()[0] in projects.detail(project).plain


def _finding(fid: str, severity: Severity = "warn", fix: str | None = None, **kw: bool) -> Finding:
    p = Path("/p")
    command = ("tack", "fix", "/p", fix) if fix and kw.get("command", True) else None
    return Finding(
        fid, severity, f"about {fid}", p / "f", None, p, fix, area="hooks", command=command
    )


def test_projects_that_need_attention_come_first() -> None:
    info, warn, error = ([_finding("x", s)] for s in reversed(SEVERITIES))
    found = {"/a": [], "/b": info, "/c": warn, "/d": error, "/e": []}
    listed = [doctor.Project(Path(p), fs) for p, fs in reversed(found.items())]
    assert [str(p.path) for p in projects.ordered(listed)] == ["/c", "/d", "/a", "/b", "/e"]
    clones = [Path("/x"), Path("/y")]
    assert projects.summary(doctor.Projects(listed, clones)) == (
        "5 projects, 2 need attention; 2 clones of others' projects skipped"
    )
    for paths, state in (("/a /e", "all in step"), ("/a /b", "none needs attention")):
        some = [p for p in listed if str(p.path) in paths.split()]
        assert projects.summary(doctor.Projects(some)) == f"2 projects, {state}"
    assert projects.summary(doctor.Projects([], clones[:1])) == (
        "1 clone of others' projects skipped"
    )


def test_a_row_fits_with_every_state(home: Path) -> None:
    mixed = [_finding("x", s) for s in ("error", "error", "warn", "info")]
    long, short = home / "Code" / ("a" * 200) / "app", home / "漢字" / "p"
    every = [replace(f, area=area) for area in projects.AREAS for f in mixed]
    listed = [doctor.Project(long, every), doctor.Project(short, [])]
    many = [_finding("x", "error")] * 100 + [_finding("x", "warn")] * 100
    crowd = [doctor.Project(long, [replace(f, area=a) for a in projects.AREAS for f in many])]
    for width, state, rows_ in (
        (200, "✗ 2 errors, 1 warning, 1 info", listed),
        (80, "✗ 2 errors +2", listed),
        (80, "✗ 100 +100", [*crowd, listed[1]]),
    ):
        first, second = projects.table(rows_, width)
        assert [str(c) for c in first[1:]] == [state] * 4, width
        assert str(first[0]).startswith("…"), width
        assert str(first[0]).endswith("/app"), width
        assert [said(c) for c in second] == ["~/漢字/p", OK, OK, OK, OK], width
        widths = [
            max(cell_len(str(c)) for c in column)
            for column in zip(["project", *projects.AREAS], first, second, strict=True)
        ]
        assert sum(widths) + projects.FRAME <= width


def test_says_why_there_is_no_project(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An excluded current repository's advice includes how to take it off the
    exclusions, though the invitation shows too (#169)."""
    here = repo(home / "here", {"x": ""})
    monkeypatch.chdir(here)
    cfg = load(home, '[projects]\nexclude = ["~/here"]\n')
    said = projects.nothing(*uncovered(cfg)).plain
    assert "projects.exclude leaves out the repository you are in" in said
    assert "`tack config set projects.exclude --remove DIR`" in said
    assert projects.nothing("", "").plain == ""  # clones alone, which the summary counts


MD_FIX = _finding("agents-md-missing", fix="agents-md")
SKILLS_FIX = _finding("claude-only-skills", fix="skills-dir")
HOOK_FIX = _finding("hook-one-harness", fix="hooks")
DIFFERS = _finding("hook-mismatch", fix="hooks", command=False)
STUCK = _finding("hook-one-harness", fix="hooks", command=False)
BY_HAND = _finding("instructions-untracked")
# Findings, the fixes offered for them, and whether fixing all asks whose hooks to keep.
OFFERED = {
    "nothing": ([], [], False),
    "by hand": ([BY_HAND], [], False),
    "a hook tack can't copy": ([STUCK], [], False),
    "and one it can": ([STUCK, HOOK_FIX], ["hooks"], False),
    "a hook only one agent has, while another differs": ([STUCK, DIFFERS], ["hooks"], True),
    "all": ([HOOK_FIX, BY_HAND, SKILLS_FIX, MD_FIX], ["agents-md", "skills-dir", "hooks"], False),
    "not the stuck one": ([STUCK, MD_FIX, MD_FIX], ["agents-md"], False),
}


def test_only_fixes_that_apply_are_offered() -> None:
    for case, (findings, fixes, asks) in OFFERED.items():
        assert projects.offered(findings) == fixes, case
        assert projects.asks_whose(findings, fixes) is asks, case
        shown = projects.detail(doctor.Project(Path("/p"), findings)).plain
        assert ("f fixes this project" in shown) is bool(fixes), case
        for f in findings:
            assert f.message in shown, case  # which says what to do by hand
            assert f"{f.id}\n" not in shown.replace(f.message, ""), case
        for name, does in projects.DOES.items():
            assert (does in shown) is (name in fixes), case
        assert ("by hand" in shown) is bool(findings and not fixes), case
    assert not projects.asks_whose([DIFFERS, MD_FIX], ["agents-md"])


def test_usable_while_the_projects_are_checked(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    skill(home / "mine" / "skills", "a")
    repo(home / "Code" / "p", {MD: "x\n"}, commit=False)
    theirs = repo(home / "Code" / "theirs", {MD: "x\n"}, commit=False)
    git(theirs, "remote", "add", "origin", "https://github.com/someone/x.git")
    load(
        home,
        '[projects]\nroots = ["~/Code"]\nowners = ["me"]\n'
        '[[source]]\nname = "mine"\npath = "~/mine"\n',
    )
    go, check = threading.Event(), doctor.check_projects

    def held(cfg: Config) -> doctor.Projects:
        assert go.wait(60)
        return check(cfg)

    monkeypatch.setattr(doctor, "check_projects", held)

    async def main() -> None:
        app = TackApp()
        async with app.run_test(size=(160, 48)) as pilot:
            try:
                while not (rows(app, "skills") and rows(app, "checks")):
                    await pilot.pause(0.02)
                found = {r[1].split(" 'a'")[0] for r in rows(app, "checks")}  # global ones only
                assert found == {"claude-code can't see skill", "codex can't see skill"}
                assert attention(app, "global") == "Global: 2 need attention; press 3 to see them"
                assert attention(app, "projects") == "Projects: checking..."
                await pilot.press("2")
                assert rows(app, "sources")[0][0] == "mine"
                await pilot.press("4")
                assert tab(app) == "projects"
                assert summary(app) == detail(app, "projects") == projects.CHECKING
            finally:
                go.set()
            while not rows(app, "projects"):
                await pilot.pause(0.02)
            assert rows(app, "projects") == [["~/Code/p", "1 error", OK, OK, OK]]
            assert summary(app) == (
                "1 project, 1 needs attention; 1 clone of others' projects skipped"
            )
            assert app.query_one("#projects-table", DataTable).has_focus
            assert attention(app, "projects") == "Projects: 1 needs attention; press 4 to see it"

    asyncio.run(asyncio.wait_for(main(), 60))


def test_fixes_all_of_a_project_asking_whose_hooks_to_keep(home: Path) -> None:
    """One fix is refused, and stops no other. The project is itself a source
    with `autocommit`, and nothing is committed there (DEC-40)."""
    name = f"[p]{'x' * 70}"  # not markup, and longer than a narrow terminal has room for
    where = f"~/Code/{name}"
    p = repo(
        home / "Code" / name,
        {
            HOOKS: settings(("PostToolUse", "Edit", "./fmt")),
            ".codex/hooks.json": settings(("PostToolUse", "Write", "./fmt")),
            MD: "Rules.\n",
            ".claude/skills/s/SKILL.md": "one\n",
            ".agents/skills/s/SKILL.md": "another\n",
        },
    )
    skill(p / "skills", "new")
    before = tree(p)
    load(
        home,
        '[projects]\nroots = ["~/Code"]\n'
        '[[source]]\nname = "p"\npath = "'
        f'{where}"\nautocommit = true\n',
    )

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        await pilot.press("4")
        table = app.query_one("#projects-table", DataTable)
        assert rows(app, "projects")[0][0] == where
        await pilot.resize_terminal(80, 24)
        await settle(pilot)
        assert table.region.width == 80
        assert table.max_scroll_x == 0
        assert rows(app, "projects")[0][1:] == ["1 error", "1 warning", "1 warning", OK]
        await pilot.resize_terminal(160, 34)
        await settle(pilot)

        await pilot.press("f")
        assert isinstance(app.screen, ChooseScreen)
        assert where in app.screen.question
        await pilot.press("escape")
        await settle(pilot)
        assert not isinstance(app.screen, ActionScreen)

        await pilot.press("f")
        await pilot.press("down", "enter")  # codex's
        await settle(pilot)
        shown = body(app)
        assert "would move CLAUDE.md -> AGENTS.md" in shown
        assert "would write .claude/settings.json" in shown
        assert "refused: skills-dir: " in shown
        assert f"p: not auto-committed: {where} is the project being fixed" in shown
        await pilot.press("n")
        await settle(pilot)
        assert tree(p) == before

        await pilot.press("F")  # one of them, which asks only for the hooks
        assert isinstance(app.screen, ChooseScreen)
        assert app.screen.choices == list(projects.DOES.values())
        await pilot.press("enter")
        await settle(pilot)
        assert "AGENTS.md" in body(app)
        assert "settings.json" not in body(app)
        await pilot.press("n")

        await pilot.press("f")
        await pilot.press("down", "enter")
        await settle(pilot)
        await pilot.press("y")
        await settle(pilot)
        assert isinstance(app.screen, ActionScreen)
        assert app.screen.heading == f"Fix {where}"  # above the result too
        assert "refused: skills-dir: " in body(app)
        await pilot.press("n")
        await settle(pilot)
        assert rows(app, "projects") == [[where, OK, "1 warning", OK, OK]]

    drive(scenario)
    assert (p / "AGENTS.md").read_text() == "Rules.\n"
    assert '"Write"' in (p / HOOKS).read_text()
    assert git(p, "log", "--format=%s").split() == ["init"]


def test_invites_to_choose_folders(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    here = repo(home / "here", {"sub/x": ""})
    repo(home / "Code" / "p", {MD: "x\n"})
    monkeypatch.chdir(here / "sub")
    manifest = home / ".config" / "tack" / "tack.toml"

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        assert app.sub_title == "~/.config/tack/tack.toml (no file yet)"
        await pilot.press("4")
        assert app.query_one("#invitation").display
        assert "Choose folders" in footer(app)
        assert rows(app, "projects") == [["~/here", OK, OK, OK, OK]]
        for answer in ("n", "y"):
            await pilot.press("c")
            app.screen.query_one("#folders", TextArea).load_text("../../Code\n")
            await pilot.press("ctrl+s")
            await settle(pilot)
            assert '+roots = ["~/Code"]' in body(app)
            assert heading(app) == "Save project folders to tack.toml"
            assert not manifest.exists()
            await pilot.press(answer)
            await settle(pilot)
        await pilot.press("n")
        await settle(pilot)
        assert tomllib.loads(manifest.read_text()) == {"projects": {"roots": ["~/Code"]}}
        assert not app.query_one("#invitation").display
        assert app.check_action("folders", ()) is False
        assert "Choose folders" not in footer(app)
        assert [r[0] for r in rows(app, "projects")] == ["~/Code/p", "~/here"]

        manifest.write_text("nonsense = 1\n")
        await pilot.press("r")
        await settle(pilot)
        assert "unknown key 'nonsense'" in detail(app, "projects")
        assert not app.query_one("#invitation").display
        assert app.check_action("folders", ()) is False
        for view in ("global", "projects"):
            assert "tack can't check this now" in attention(app, view)

    drive(scenario)
