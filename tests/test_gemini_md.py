"""A project's `GEMINI.md` (design.md *Per project*, *Fixing a project*; DEC-50):
over every layout of the three instructions files, `doctor`, then `fix`, then
`doctor` again.
"""

from __future__ import annotations

import itertools
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from tack import doctor
from tack import git as git_module
from tack.config import Config
from tack.doctor.instructions import imports, includes
from tack.scaffold import fix, scaffold
from tests.helpers import git, ids, load, repo, tree, write

A, C, G, L = "AGENTS.md", "CLAUDE.md", "GEMINI.md", "CLAUDE.local.md"
NAMES = (A, C, G)
OWN = {A: "For Codex.", C: "For Claude Code.", G: "For Antigravity."}
SAME = "The same for everyone."
GEMINI = {"gemini-md-only", "gemini-md-split"}

Layout = tuple[str, ...]


def forms(name: str) -> list[str]:
    """What a file can be: absent, empty, its own text, the same text as another,
    bringing in another (with and without text of its own), or a link to one. That
    `AGENTS.md` or `CLAUDE.md` only includes another is left to `both`."""
    others = [n for n in NAMES if n != name]
    how = ("import", "include", "both", "link") if name == G else ("import", "both", "link")
    return ["absent", "empty", "own", "same", *(f"{h} {o}" for o in others for h in how)]


# With and without a `CLAUDE.local.md`, by turns: both for each took twice as long
# and found nothing more.
LAYOUTS: list[Layout] = [
    (*three, ("absent", "own")[n // 12 % 2])
    for n, three in enumerate(itertools.product(*map(forms, NAMES)))
]
SHARDS = 4


def build(p: Path, layout: Layout) -> None:
    p.mkdir(parents=True, exist_ok=True)
    for name, form in zip((*NAMES, L), layout, strict=True):
        own = OWN.get(name, "Mine alone.")
        kind, _, other = form.partition(" ")
        text = {
            "empty": "",
            "own": f"{own}\n",
            "same": f"{SAME}\n",
            "import": f"@{other}\n",
            "include": f"@[it]({other})\n",
            "both": f"{own}\n\n@{other}\n@[it]({other})\n",
        }.get(kind)
        if kind == "link":
            (p / name).symlink_to(other)
        elif text is not None:
            (p / name).write_text(text)


def words(file: Path, follow: Callable[[Path], list[Path]] | None = None) -> set[str]:
    """The sentences an agent gets from `file` and what it brings in."""
    seen: set[str] = set()
    todo = [file]
    found: set[str] = set()
    while todo:
        f = todo.pop()
        real = os.path.realpath(f)
        if real in seen or not f.is_file():
            continue
        seen.add(real)
        text = f.read_text()
        found |= {s for s in (*OWN.values(), SAME, "Mine alone.") if s in text}
        todo += follow(f) if follow else []
    return found


def gets(p: Path) -> dict[str, set[str]]:
    """What each agent reads in a project (design.md *Harness facts*)."""
    claude = [p / C, p / L] if (p / C).is_file() or (p / L).is_file() else [p / A]
    return {
        "claude-code": set().union(*(words(f, imports) for f in claude)),
        "codex": words(p / A),
        "antigravity": words(p / A, includes) | words(p / G, includes),
    }


def circle(p: Path) -> bool:
    """Whether a link leads round to itself, which no fix sorts out."""
    return any((p / n).is_symlink() and Path(os.path.realpath(p / n)).is_symlink() for n in NAMES)


def everything(p: Path) -> set[str]:
    return set().union(*(words(p / n) for n in (*NAMES, L)))


def problem(cfg: Config, p: Path) -> str | None:
    """What is wrong with how tack handles the project at `p`, if anything."""
    before, had, texts = doctor.check_project(cfg, p), gets(p), everything(p)
    odd = circle(p)
    dry = fix(cfg, p, dry_run=True)
    result = fix(cfg, p)
    after, has = doctor.check_project(cfg, p), gets(p)
    if result.problems and not odd:
        return f"problems {result.problems}"
    if not odd and [(c.action, c.detail) for c in dry.changes] != [
        (c.action, c.detail) for c in result.changes
    ]:
        return f"the dry run said {dry.changes}"
    if [n.message for n in dry.notes] != [n.message for n in result.notes]:
        return "the dry run's notes differ"
    if lost := texts - everything(p):
        return f"lost {lost}"
    for agent, sentences in had.items():
        if short := sentences - has[agent]:
            return f"{agent} no longer gets {short}"
    if not odd and (left := [f.id for f in after if f.command]):
        return f"left {left}, from {ids(before)}"
    missed = has["antigravity"] - (has["codex"] | words(p / C)) if not odd else set()
    if missed and "gemini-md-split" not in ids(after):
        return f"nothing says {missed} is only for Antigravity"
    if "gemini-md-split" in ids(after) and not has["antigravity"] - has["codex"]:
        return "gemini-md-split, and nothing is missing"
    if any(f.command for f in after if f.id in GEMINI):
        return "a GEMINI.md finding still has a command"
    return None


def advice(cfg: Config, p: Path) -> str | None:
    """What is wrong with what `gemini-md-split` says to do, once it is done."""
    found = [f for f in doctor.check_project(cfg, p) if f.id == "gemini-md-split"]
    if not found:
        return None
    message = found[0].message
    own = "".join(f"{s}\n" for s in (OWN[G], SAME) if s in (p / G).read_text())
    if "import AGENTS.md instead of it" in message:
        text = (p / C).read_text().replace(f"@{G}", f"@{A}")
        (p / C).unlink()
        (p / C).write_text(text if f"@{A}" in text else f"@{A}\n")
    into = p / (A if f"in {A} itself" in message else C)
    if into.exists() and os.path.realpath(into) == os.path.realpath(p / G):
        return "it says to move the text to where it is"
    (p / G).unlink()
    if ids(doctor.check_project(cfg, p)):  # all of it moved to a rule
        return f"{ids(doctor.check_project(cfg, p))} after {message}"
    into.write_text(f"{into.read_text()}\n{own}")
    return f"left {left}" if (left := ids(doctor.check_project(cfg, p))) else None


@pytest.mark.parametrize("shard", range(SHARDS))
def test_every_layout(home: Path, monkeypatch: pytest.MonkeyPatch, shard: int) -> None:
    # None is a repository, and asking git each time is most of the test's time.
    outside = subprocess.CompletedProcess([], 128, "", "not a git repository")
    monkeypatch.setattr(git_module, "run", lambda *args: outside)
    cfg, wrong = load(home), []
    for layout in LAYOUTS[shard::SHARDS]:
        p = home / "p"
        build(p, layout)
        if why := problem(cfg, p) or advice(cfg, p):
            wrong.append(f"{dict(zip((*NAMES, L), layout, strict=True))}: {why}")
        shutil.rmtree(p)
    assert not wrong, f"{len(wrong)} layouts:\n" + "\n".join(wrong[:20])


# --- what each case says and does ---------------------------------------------------------


def run(cfg: Config, p: Path) -> tuple[list[tuple[str, str]], list[str]]:
    result = scaffold(cfg, "agents-md", p)
    assert result.problems == []
    return [(c.action, c.detail) for c in result.changes], [n.message for n in result.notes]


def staged(p: Path) -> list[str]:
    return git(p, "diff", "--cached", "--name-status", "--no-renames").splitlines()


def test_a_lone_gemini_md_moves(home: Path) -> None:
    text = "Ask Gemini first.\n\n@docs/a.md\n@[style](docs/b.md)\n"
    p = repo(home / "p", {G: text, "docs/a.md": "a\n", "docs/b.md": "b\n"})
    cfg = load(home)
    (f,) = doctor.check_project(cfg, p)
    assert (f.id, f.severity, f.fix, f.path) == ("gemini-md-only", "error", "agents-md", p / G)
    assert f.message == (
        "Claude Code and Codex get no instructions: GEMINI.md has some, but there is no AGENTS.md"
    )
    before = tree(p)
    dry = scaffold(cfg, "agents-md", p, dry_run=True)
    assert tree(p) == before
    changes, notes = run(cfg, p)
    assert changes == [(c.action, c.detail) for c in dry.changes]
    assert changes == [("move", f"{G} -> {A}"), ("write", C)]
    assert notes == [
        "AGENTS.md:1 names one agent: Ask Gemini first.",
        "AGENTS.md:3 imports docs/a.md, which Codex and Antigravity don't follow",
        "AGENTS.md:4 includes docs/b.md, which Claude Code and Codex don't follow",
    ]
    assert ((p / A).read_text(), (p / C).read_text()) == (text, "@AGENTS.md\n")
    assert staged(p) == [f"A\t{A}", f"A\t{C}", f"D\t{G}"]
    assert doctor.check_project(cfg, p) == []


@pytest.mark.parametrize("tracked", ["both", "gemini", "neither", "ignored"])
@pytest.mark.parametrize("claude", ["link", "import", "commented", "link to AGENTS.md"])
def test_a_claude_md_that_only_points_makes_way(home: Path, tracked: str, claude: str) -> None:
    p = repo(home / "p", {".gitignore": f"{C}\n{G}\n" if tracked == "ignored" else ""})
    write(p / G, "rules\n")
    if tracked in ("both", "gemini"):
        git(p, "add", G)
    if claude.startswith("link"):
        (p / C).symlink_to(A if claude.endswith(A) else G)
    else:
        write(p / C, "<!-- see there -->\n@GEMINI.md\n" if claude == "commented" else "@GEMINI.md")
    if tracked == "both":
        git(p, "add", C)
    git(p, "commit", "-q", "--allow-empty", "-m", "instructions")
    cfg = load(home)
    (f,) = (f for f in doctor.check_project(cfg, p) if f.command)
    if claude.endswith(A):
        assert f.id == "gemini-md-only"
    else:
        assert f.id == "agents-md-missing"
        assert f.message.startswith("Codex gets no instructions: GEMINI.md has some")

    changes, _ = run(cfg, p)

    kept = "\n<!-- see there -->\n" if claude == "commented" else ""
    assert (p / A).read_text() == "rules\n"
    assert not (p / A).is_symlink()
    assert (p / C).read_text() == ("rules\n" if claude.endswith(A) else "@AGENTS.md\n" + kept)
    assert not (p / G).exists()
    assert ("write", C) in changes or claude.endswith(A)
    moved = [f"A\t{A}"] if tracked in ("both", "gemini") else []
    there = [] if claude.endswith(A) or tracked != "both" else ["T" if claude == "link" else "M"]
    gone = [f"D\t{G}"] if tracked in ("both", "gemini") else []
    assert staged(p) == [*moved, *(f"{s}\t{C}" for s in there), *gone]
    assert not [f for f in doctor.check_project(cfg, p) if f.command]


def test_a_claude_md_linked_to_gemini_md_isnt_written_through(home: Path) -> None:
    p = repo(home / "p", {A: "shared\n", G: "more\n"})
    (p / C).symlink_to(G)
    cfg = load(home)
    changes, _ = run(cfg, p)
    assert changes == [("write", C)]
    assert (p / G).read_text() == "more\n"
    assert (p / C).read_text() == "@AGENTS.md\n@GEMINI.md\n"
    assert not (p / C).is_symlink()


def test_a_local_file_loses_what_moved(home: Path) -> None:
    p = repo(home / "p", {G: "rules\n"})
    write(p / L, "mine\n@GEMINI.md\n")
    cfg = load(home)
    assert doctor.check_project(cfg, p)[0].message.startswith("Codex gets no instructions")
    run(cfg, p)
    assert (p / L).read_text() == "mine\n"


@pytest.mark.parametrize(
    ("files", "found"),
    [
        ({A: "a\n", G: "g\n"}, "Claude Code and Codex don't get everything GEMINI.md gives"),
        ({A: "a\n", C: "@AGENTS.md\n@GEMINI.md\n", G: "g\n"}, "Codex doesn't get everything"),
        ({A: "a\n", G: "@[more](docs/x.md)\n", "docs/x.md": "x\n"}, "Claude Code and Codex"),
        ({A: "a\n", C: "@AGENTS.md\n@docs/x.md\n", G: "@[it](docs/x.md)\n", "docs/x.md": "x\n"},
         "Codex doesn't"),
        ({A: "a\n\nb\n", G: "b\n\n- @[all](AGENTS.md)\n"}, None),
        ({A: "a\n", C: "@AGENTS.md\n\nmine\n", G: "@AGENTS.md\n"}, None),
        ({A: "a\n", G: "@[gone](docs/x.md)\n"}, None),
        ({A: "a\n", G: "@[outside](../x.md)\n", "../x.md": "x\n"}, None),
        ({A: "a\n", G: "\n"}, None),
    ],
)  # fmt: skip
def test_what_only_gemini_md_says(home: Path, files: dict[str, str], found: str | None) -> None:
    p = home / "p"
    for name, text in files.items():
        write(p / name, text)
    split = [f for f in doctor.check_project(load(home), p) if f.id == "gemini-md-split"]
    if found is None:
        assert split == []
        return
    (f,) = split
    assert (f.severity, f.fix, f.command, f.path) == ("warn", None, None, p / G)
    assert f.message.startswith(found)


@pytest.mark.parametrize("bad", [A, C, G])
def test_a_file_that_isnt_text_is_left_alone(home: Path, bad: str) -> None:
    p = home / "p"
    for name in (A, C, G):
        write(p / name, f"{name}\n")
    (p / bad).write_bytes(b"\xff\xfe")
    cfg = load(home)
    assert not GEMINI & set(ids(doctor.check_project(cfg, p)))
    fix(cfg, p)
    assert (p / bad).read_bytes() == b"\xff\xfe"
