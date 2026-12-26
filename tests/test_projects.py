from __future__ import annotations

import json
from pathlib import Path

import pytest

from tack.cli import main
from tack.doctor.projects import covered, discover, is_clone, url_owner
from tests.helpers import git, link, load, repo, write


def test_discover(tmp_path: Path) -> None:
    root = tmp_path / "Code"
    for rel in (
        "app",
        "app/vendored",  # inside a repository: not descended into
        "group/one",
        "group/two",
        "Archive/old",  # excluded
        ".hidden/repo",
        "web/node_modules/pkg",
        "deep/a/b/c",
    ):
        (root / rel / ".git").mkdir(parents=True)
    write(root / "worktree" / ".git", "gitdir: /elsewhere\n")  # a worktree's .git is a file
    (root / "plain").mkdir()
    (root / "link").symlink_to(root / "group")  # not followed
    assert discover([root], [root / "Archive"]) == [
        root / "app",
        root / "deep" / "a" / "b" / "c",
        root / "group" / "one",
        root / "group" / "two",
        root / "worktree",
    ]


def test_a_start_that_is_a_repository_is_one_project(tmp_path: Path) -> None:
    (tmp_path / "r" / ".git").mkdir(parents=True)
    (tmp_path / "r" / "sub" / ".git").mkdir(parents=True)
    assert discover([tmp_path / "r", tmp_path / "r"]) == [tmp_path / "r"]
    assert discover([tmp_path / "missing"]) == []


@pytest.mark.parametrize(
    ("url", "owner"),
    [
        ("https://github.com/johnfoland/corral.git", "johnfoland"),
        ("https://github.com/millsymills-com/gandi-mcp", "millsymills-com"),
        ("git@github.com:cruzainet/specs.git", "cruzainet"),
        ("ssh://git@gitlab.example.com:2222/group/sub/repo.git", "group"),
        ("github.com:someone/repo", "someone"),
        ("https://github.com/lonely", None),
        ("/srv/git/repo.git", None),
        ("../relative/repo", None),
        ("file:///srv/git/owner/repo.git", None),
    ],
)
def test_url_owner(url: str, owner: str | None) -> None:
    assert url_owner(url) == owner


def test_is_clone(tmp_path: Path) -> None:
    theirs = repo(tmp_path / "theirs")
    git(theirs, "remote", "add", "origin", "https://github.com/someone/theirs.git")
    mine = repo(tmp_path / "mine")
    git(mine, "remote", "add", "origin", "git@github.com:Me/mine.git")
    local = repo(tmp_path / "local")
    assert is_clone(theirs, ["me"])
    assert not is_clone(mine, ["me"])  # owners compare case-insensitively
    assert not is_clone(local, ["me"])
    assert not is_clone(theirs, [])  # no owners configured: everything is yours


# The current directory, `[projects]`, the paths named, and what is covered: the
# projects, then the clones. Everything is relative to the home directory, where
# `Code` holds `mine` and `theirs` (someone else's), `alone` and `cloned`
# (someone else's) are under no root, and `ln` links to `Code`.
COVERED = {
    "no roots, in a repository's subdirectory": ("alone/sub", {}, [], ["alone"], []),
    "no roots, outside a repository": (".", {}, [], [], []),
    "beside the roots'": (
        "alone",
        {"roots": ["Code"]},
        [],
        ["Code/mine", "Code/theirs", "alone"],
        [],
    ),
    "under a root too": ("Code/mine", {"roots": ["Code"]}, [], ["Code/mine", "Code/theirs"], []),
    "under a root through a symlink": (
        "Code/mine",
        {"roots": ["ln"]},
        [],
        ["ln/mine", "ln/theirs"],
        [],
    ),
    "itself a root through a symlink": ("alone", {"roots": ["ln2"]}, [], ["ln2"], []),
    "excluded": ("alone/sub", {"exclude": ["alone"]}, [], [], []),
    "in an excluded directory through a symlink": ("Code/mine", {"exclude": ["ln"]}, [], [], []),
    "excluded under a root through a symlink": (
        "Code/mine",
        {"roots": ["ln"], "exclude": ["Code/mine"]},
        [],
        ["ln/theirs"],
        [],
    ),
    "a clone": ("cloned", {"owners": ["me"]}, [], [], ["cloned"]),
    "a clone, named": ("cloned", {"owners": ["me"]}, ["cloned"], ["cloned"], []),
    "a clone, and the directory holding it named": (
        "cloned",
        {"owners": ["me"]},
        ["Code"],
        ["Code/mine"],
        ["Code/theirs"],
    ),
    "a clone named and found through a symlink": (
        ".",
        {"owners": ["me"]},
        ["ln", "Code/theirs"],
        ["ln/mine", "ln/theirs"],
        [],
    ),
    "others named": ("alone", {"roots": ["Code"]}, ["Code/mine"], ["Code/mine"], []),
    "a root and excluded": (".", {"roots": ["alone"], "exclude": ["alone"]}, [], [], []),
    "a root in an excluded directory": (
        ".",
        {"roots": ["Code/mine", "alone"], "exclude": ["Code"]},
        [],
        ["alone"],
        [],
    ),
    "excluded, named": (".", {"exclude": ["alone"]}, ["alone"], ["alone"], []),
}


@pytest.fixture
def places(home: Path) -> Path:
    for name in ("Code/mine", "Code/theirs", "alone", "cloned"):
        r = repo(home / name, commit=False)
        (r / "sub").mkdir()
        if name in ("Code/theirs", "cloned"):
            git(r, "remote", "add", "origin", "https://github.com/someone/x.git")
    link(home / "ln", home / "Code")
    link(home / "ln2", home / "alone")
    return home


def _projects(settings: dict[str, list[str]]) -> str:
    lines = [
        f"{k} = {json.dumps([v if k == 'owners' else f'~/{v}' for v in vs])}"
        for k, vs in settings.items()
    ]
    return "\n".join(["[projects]", *lines, ""])


def test_covered(places: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for case, (here, settings, paths, projects, clones) in COVERED.items():
        monkeypatch.chdir(places / here)
        cfg = load(places, _projects(settings))
        assert covered(cfg, [places / p for p in paths]) == (
            [places / p for p in projects],
            [places / p for p in clones],
        ), case

    if (places / "CODE").exists():  # a file system that doesn't tell cases apart
        monkeypatch.chdir(places / "Code" / "mine")
        cfg = load(places, _projects({"roots": ["CODE"], "exclude": ["code/THEIRS"]}))
        assert covered(cfg) == ([places / "CODE" / "mine"], [])

    gone = places / "gone"
    gone.mkdir()
    monkeypatch.chdir(gone)
    gone.rmdir()
    assert covered(load(places, "")) == ([], [])


NAMED = "`tack config set projects.roots DIR` names a folder"
TAKEN_OFF = "`tack config set projects.exclude --remove DIR`"
# As `COVERED`, for places with nothing covered: why, and what to do about it.
UNCOVERED = {
    "no roots": (".", {}, [], "this directory isn't in a git repository", NAMED),
    "no roots, excluded": (
        "alone",
        {"exclude": ["alone"]},
        [],
        "projects.exclude leaves out the repository you are in",
        TAKEN_OFF,
    ),
    "a root that holds nothing": (
        ".",
        {"roots": ["empty"], "exclude": ["alone"]},
        [],
        "no git repository under ~/empty",
        NAMED,
    ),
    "a root that holds nothing, excluded": (
        "alone",
        {"roots": ["empty"], "exclude": ["alone"]},
        [],
        "no git repository under ~/empty, and projects.exclude leaves out the one you are in",
        TAKEN_OFF,
    ),
    "a root and excluded": (
        ".",
        {"roots": ["alone"], "exclude": ["alone"]},
        [],
        "projects.exclude leaves out every git repository under ~/alone",
        TAKEN_OFF,
    ),
    "a root in an excluded directory": (
        ".",
        {"roots": ["Code/mine"], "exclude": ["Code"]},
        [],
        "projects.exclude leaves out every git repository under ~/Code/mine",
        TAKEN_OFF,
    ),
    "the only repositories under a root": (
        ".",
        {"roots": ["Code"], "exclude": ["Code/mine", "Code/theirs"]},
        [],
        "projects.exclude leaves out every git repository under ~/Code",
        TAKEN_OFF,
    ),
    "a directory named": (".", {}, ["empty"], "no git repository under ~/empty", "name one"),
    "a directory named, excluded": (
        ".",
        {"exclude": ["Code"]},
        ["Code"],
        "projects.exclude leaves out every git repository under ~/Code",
        "name a repository itself",
    ),
}


def test_nothing_covered_says_why_and_what_to_do(
    places: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (places / "empty").mkdir()
    for case, (here, settings, paths, why, remedy) in UNCOVERED.items():
        monkeypatch.chdir(places / here)
        load(places, _projects(settings))
        named = [str(places / p) for p in paths]
        for command in [["doctor", *named]] if paths else [["doctor"], ["status"]]:
            main(command)
            said = capsys.readouterr().out.split("Projects\n")[1]
            assert why in said, (case, command)
            assert remedy in said, (case, command)
            other = "no git repository" if "leaves out every" in why else "leaves out every"
            assert other not in said, (case, command)
