"""`tack fix` asks first, run as a person runs it: on a terminal (DEC-39)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests import test_autopath
from tests.helpers import git, load, repo, skill, skill_md, tree, write
from tests.terminal import CTRL_C, CTRL_D, Run, tack

QUESTION = "Apply these changes? [y/N] "
MINE = """\
[plugin]
offer = false
[[source]]
name = "mine"
path = "~/mine"
autocommit = true
"""


def fix(*args: str, answer: str = "") -> Run:
    return tack("fix", *args, replies={QUESTION: answer})


def project(home: Path, name: str = "p") -> Path:
    return repo(home / name, {"CLAUDE.md": "Rules.\n", ".claude/skills/a/SKILL.md": skill_md("a")})


@pytest.fixture
def mine(home: Path) -> Path:
    """A source of the user's own, with an edit to auto-commit."""
    load(home, MINE)
    r = repo(home / "mine", {"skills/b/SKILL.md": skill_md("b")})
    skill(r / "skills", "new")
    return r


def state(r: Path) -> tuple[dict[str, str], str, str]:
    """A repository's files, index and commits."""
    files = {k: v for k, v in tree(r).items() if k.split("/")[0] != ".git"}
    return files, git(r, "ls-files", "--stage"), git(r, "log", "--format=%s")


def test_anything_but_a_yes_changes_nothing(home: Path, mine: Path) -> None:
    p = project(home)
    before = state(p), state(mine)
    for answer, code, says in (
        ("n\n", 0, "nothing changed"),
        ("\n", 0, "nothing changed"),
        ("yep\n", 0, "nothing changed"),
        (CTRL_D, 0, "nothing changed"),
        (CTRL_C, 130, "tack: interrupted"),
    ):
        run = fix(str(p), answer=answer)
        assert (run.code, run.asked) == (code, True), (answer, run.out)
        assert run.out.splitlines()[-1] == says
        assert (state(p), state(mine)) == before, answer

    preview = run.out.partition(f"\n\n{QUESTION}")[0]
    assert "+@AGENTS.md" in preview
    assert 'mine  would commit "Add new"' in preview
    dry = fix(str(p), "--dry-run")
    assert (dry.asked, dry.out.strip()) == (False, preview)


def test_a_yes_does_what_yes_does(home: Path, mine: Path) -> None:
    p, q = project(home), project(home, "q")

    asked = fix(str(p), answer="y\n")
    told = fix(str(q), "--yes")

    assert (asked.code, asked.asked) == (0, True), asked.out
    assert (told.code, told.asked) == (0, False), told.out
    assert state(p) == state(q)
    assert (p / "AGENTS.md").read_text() == "Rules.\n"
    assert state(mine)[2].split("\n")[0] == "Add new"

    again = fix(str(p))
    assert (again.code, again.asked) == (0, False)
    assert again.out == "project: ~/p\nnothing to fix\n"


def test_an_edit_made_while_it_asks_is_kept(home: Path) -> None:
    """With the plugin's offer first, on the same terminal."""
    p = project(home)

    def edit(prompt: str) -> None:
        if prompt == QUESTION:
            write(p / "CLAUDE.md", "Rules.\nOne more.\n")

    replies = {test_autopath.PROMPT: "n\n", QUESTION: "YES\n"}
    run = tack("fix", str(p), replies=replies, waiting=edit)

    assert run.code == 0, run.out
    assert run.out.index(test_autopath.PROMPT) < run.out.index(QUESTION)
    assert (p / "AGENTS.md").read_text() == "Rules.\nOne more.\n"
    assert (p / "CLAUDE.md").read_text() == "@AGENTS.md\n"


@pytest.mark.parametrize(
    ("args", "piped"),
    [
        (("fix",), "stdin"),
        (("fix",), "stdout"),
        (("fix",), "stderr"),
        (("fix", "--json"), ""),
        (("scaffold", "agents-md"), ""),
    ],
)
def test_a_script_is_never_asked(home: Path, mine: Path, args: tuple[str, ...], piped: str) -> None:
    p = project(home)
    run = tack(*args, str(p), replies={QUESTION: "n\n"}, piped=piped)
    assert (run.code, run.asked) == (0, False), run.out
    assert (p / "AGENTS.md").exists()
