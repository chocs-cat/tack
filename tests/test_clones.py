"""Plugins' clones of other repositories (design.md *Plugins from other
repositories*, DEC-21): kept at their catalog's commit by the code that
keeps a source's checkout at its pin.

Every remote is a `file://` URL: `git clone` of a plain path copies every
object, so a commit no branch or tag reaches would arrive without a fetch by
its id, and the test would prove nothing."""

from __future__ import annotations

import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tack import sources
from tack.catalog import InRepository
from tack.config import LockEntry, Paths
from tack.sources import Clone, CloneState, SourceError
from tack.text import tilde
from tests.helpers import commit, git, load, repo, tree, write

WHEN = datetime(2026, 10, 8, 12, 0, 0, tzinfo=UTC)
MISSING = "0123456789abcdef0123456789abcdef01234567"


def remote(path: Path) -> tuple[Path, str, str]:
    """A repository with two commits on master, the plugin under `plug/`;
    it, and the two commits, oldest first."""
    r = repo(path, {"plug/README.md": "one\n"})
    first = git(r, "rev-parse", "HEAD").strip()
    second = commit(r, {"plug/README.md": "two\n"})
    return r, first, second


def url(r: Path) -> str:
    return r.as_uri()


def clone_of(r: Path, commit: str, path: str | None = None) -> Clone:
    return Clone.of(Paths.from_env(), "src", "p", InRepository(url(r), path, commit))


def gone(r: Path) -> None:
    """Take the remote away, so a test that says nothing is fetched fails if
    anything is (review-checklist §1)."""
    shutil.rmtree(r)


def worked(d: Path) -> dict[str, str]:
    """`tree(d)` outside `.git`: a checkout's files."""
    return {k: v for k, v in tree(d).items() if k.split("/")[0] != ".git"}


def made(state: CloneState, tmp_path: Path) -> Clone:
    """A clone in `state`, of a remote whose second commit it targets."""
    r, first, second = remote(tmp_path / "up")
    c = clone_of(r, second)
    if state == "in the way":
        write(c.path / "stray.txt", "not a checkout\n")
    elif state == "local changes":
        sources.sync_clone(c)
        write(c.path / "plug" / "README.md", "edited\n")
    elif state == "off its commit":
        sources.sync_clone(clone_of(r, first))
    elif state == "ok":
        sources.sync_clone(c)
    assert c.state() == state
    return c


STATES: tuple[CloneState, ...] = (
    "in the way",
    "not cloned",
    "local changes",
    "off its commit",
    "ok",
)


@pytest.mark.parametrize("state", STATES)
def test_each_state(home: Path, tmp_path: Path, state: CloneState) -> None:
    made(state, tmp_path)


def test_where_a_clone_is_and_its_plugin_directory(home: Path, tmp_path: Path) -> None:
    data = home / ".local" / "share" / "tack"
    whole = clone_of(tmp_path / "r", MISSING)
    assert whole.path == data / "plugins" / "src" / "p"
    assert whole.directory == whole.path
    assert clone_of(tmp_path / "r", MISSING, "a/b").directory == whole.path / "a" / "b"


def test_untracked_files_are_no_local_changes(home: Path, tmp_path: Path) -> None:
    c = made("ok", tmp_path)
    write(c.path / ".DS_Store", "untracked\n")
    assert c.state() == "ok"


def test_not_cloned_is_cloned_at_its_commit(home: Path, tmp_path: Path) -> None:
    r, first, _ = remote(tmp_path / "up")
    c = clone_of(r, first, "plug")
    assert sources.sync_clone(c) == [("clone", url(r)), ("checkout", first[:12])]
    assert sources.head(c.path) == first
    assert (c.directory / "README.md").read_text() == "one\n"
    assert c.state() == "ok"


def test_off_its_commit_with_the_commit_only_checks_out(home: Path, tmp_path: Path) -> None:
    r, first, second = remote(tmp_path / "up")
    sources.sync_clone(clone_of(r, second))
    gone(r)
    c = clone_of(r, first)
    assert sources.sync_clone(c) == [("checkout", first[:12])]
    assert sources.head(c.path) == first


def test_off_its_commit_without_it_fetches_it(home: Path, tmp_path: Path) -> None:
    r, first, _ = remote(tmp_path / "up")
    sources.sync_clone(clone_of(r, first))
    third = commit(r, {"plug/README.md": "three\n"})
    c = clone_of(r, third)
    assert sources.sync_clone(c) == [("checkout", third[:12])]
    assert sources.head(c.path) == third


def test_ok_takes_no_step(home: Path, tmp_path: Path) -> None:
    c = made("ok", tmp_path)
    gone(tmp_path / "up")
    assert sources.sync_clone(c) == []


def pinned_off_the_branches(r: Path) -> str:
    """A commit on `r` that only `refs/pins/x` reaches."""
    git(r, "checkout", "-q", "-b", "side")
    off = commit(r, {"plug/README.md": "off\n"})
    git(r, "update-ref", "refs/pins/x", off)
    git(r, "checkout", "-q", "master")
    git(r, "branch", "-q", "-D", "side")
    return off


@pytest.mark.parametrize("cloned", [False, True])
def test_a_commit_no_branch_or_tag_reaches_is_fetched_by_id(
    home: Path, tmp_path: Path, cloned: bool
) -> None:
    r, first, _ = remote(tmp_path / "up")
    off = pinned_off_the_branches(r)
    if cloned:
        sources.sync_clone(clone_of(r, first))
    c = clone_of(r, off)
    steps = sources.sync_clone(c)
    assert [s for s, _ in steps] == ([] if cloned else ["clone"]) + ["checkout"]
    assert sources.head(c.path) == off
    assert (c.path / "plug" / "README.md").read_text() == "off\n"


def test_a_commit_the_remote_lacks_fails_as_a_pin_does(home: Path, tmp_path: Path) -> None:
    """The message a source's checkout gives for a pin its remote doesn't
    have, from the same code."""
    r, _, _ = remote(tmp_path / "up")
    cfg = load(home, f'[[source]]\nname = "up"\ngit = "{url(r)}"\n')
    with pytest.raises(SourceError) as checkout:
        sources.sync_git(cfg.sources[0], cfg.paths, LockEntry(url(r), None, MISSING, WHEN))
    with pytest.raises(SourceError) as clone:
        sources.sync_clone(clone_of(r, MISSING))
    assert (
        str(clone.value) == str(checkout.value) == f"pinned commit {MISSING[:12]} isn't in {url(r)}"
    )


def test_a_clone_it_cant_bring_to_its_commit_is_deleted(home: Path, tmp_path: Path) -> None:
    """DEC-22, #54: the clone `sync_clone` just made goes again, and the
    next one with a good commit clones afresh."""
    r, first, _ = remote(tmp_path / "up")
    c = clone_of(r, MISSING)
    with pytest.raises(SourceError) as e:
        sources.sync_clone(c)
    assert str(e.value) == f"pinned commit {MISSING[:12]} isn't in {url(r)}"
    assert not c.path.exists()
    assert c.state() == "not cloned"

    good = clone_of(r, first)
    assert sources.sync_clone(good) == [("clone", url(r)), ("checkout", first[:12])]
    assert good.state() == "ok"


def test_a_clone_that_was_there_is_never_deleted(home: Path, tmp_path: Path) -> None:
    """Only a directory this run created goes (DEC-22). The fetch it tried
    writes inside `.git`; the files and `HEAD` stay as they were."""
    c = made("off its commit", tmp_path)
    before = (worked(c.path), sources.head(c.path))
    missing = Clone(c.path, InRepository(c.where.url, None, MISSING))
    with pytest.raises(SourceError, match=f"pinned commit {MISSING[:12]} isn't in"):
        sources.sync_clone(missing)
    assert (worked(c.path), sources.head(c.path)) == before
    assert c.state() == "off its commit"


@pytest.mark.parametrize(
    ("state", "message"),
    [
        ("local changes", "tack's checkout at {} has local changes; discard or move them"),
        ("in the way", "{} is in the way and isn't a git checkout; move it away"),
    ],
)
@pytest.mark.parametrize("dry_run", [False, True])
def test_a_clone_it_cant_move_fails_untouched(
    home: Path, tmp_path: Path, state: CloneState, message: str, dry_run: bool
) -> None:
    c = made(state, tmp_path)
    before = tree(c.path)
    with pytest.raises(SourceError) as e:
        sources.sync_clone(c, dry_run=dry_run)
    assert str(e.value) == message.format(tilde(c.path))
    assert tree(c.path) == before


def test_origin_follows_the_url(home: Path, tmp_path: Path) -> None:
    r, first, _ = remote(tmp_path / "up")
    sources.sync_clone(clone_of(r, first))
    moved = tmp_path / "moved"
    git(tmp_path, "clone", "-q", url(r), str(moved))
    new = commit(moved, {"plug/README.md": "moved\n"})
    gone(r)
    c = clone_of(moved, new)
    assert sources.sync_clone(c) == [("checkout", new[:12])]
    assert sources.head(c.path) == new
    assert git(c.path, "remote", "get-url", "origin").strip() == url(moved)


def test_a_dry_run_from_not_cloned_writes_nothing(home: Path, tmp_path: Path) -> None:
    r, first, _ = remote(tmp_path / "up")
    before = tree(home)
    c = clone_of(r, first)
    assert sources.sync_clone(c, dry_run=True) == [("clone", url(r)), ("checkout", first[:12])]
    assert tree(home) == before


def test_a_dry_run_fetches_nothing(home: Path, tmp_path: Path) -> None:
    r, first, _ = remote(tmp_path / "up")
    sources.sync_clone(clone_of(r, first))
    third = commit(r, {"plug/README.md": "three\n"})
    c = clone_of(r, third)
    before = tree(c.path)
    assert sources.sync_clone(c, dry_run=True) == [("checkout", third[:12])]
    assert tree(c.path) == before
    assert not sources.has_commit(c.path, third)


@pytest.mark.parametrize("state", STATES)
def test_the_state_and_a_dry_run_agree(home: Path, tmp_path: Path, state: CloneState) -> None:
    """What a dry run lists is what the state says `sync` does first
    (brief-checklist §5)."""
    c = made(state, tmp_path)
    expected = {"ok": [], "not cloned": ["clone", "checkout"], "off its commit": ["checkout"]}
    if state in expected:
        assert [s for s, _ in sources.sync_clone(c, dry_run=True)] == expected[state]
    else:
        with pytest.raises(SourceError):
            sources.sync_clone(c, dry_run=True)


@pytest.mark.parametrize("cut", ["interrupted", "failed"])
def test_a_move_cut_short_puts_the_clone_back(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cut: str
) -> None:
    """A part-done move can have put a directory where a file was, and a file
    where a directory was; what the user has there untracked stays, even in
    the way of a file of the new commit's."""
    r = repo(tmp_path / "up", {"file": "f\n", "dir/x": "x\n", "same": "s\n"})
    first = git(r, "rev-parse", "HEAD").strip()
    git(r, "rm", "-q", "-r", "file", "dir")
    second = commit(r, {"file/new": "n\n", "dir": "d\n", "taken": "t\n", "deep/er/new": "n\n"})
    sources.sync_clone(clone_of(r, first))
    c = clone_of(r, second)
    write(c.path / "taken", "the user's")
    before = worked(c.path)
    real = sources.git.run

    def part(cwd: Path | None, *args: str) -> subprocess.CompletedProcess[str]:
        if args[0] != "checkout":
            return real(cwd, *args)
        shutil.rmtree(c.path / "dir")
        (c.path / "file").unlink()
        write(c.path / "dir", "d\n")
        write(c.path / "file" / "new", "n")
        (c.path / "deep").mkdir()
        if cut == "interrupted":
            raise KeyboardInterrupt
        return subprocess.CompletedProcess(args, 128, "", "fatal: disk full")

    with monkeypatch.context() as m:
        m.setattr(sources.git, "run", part)
        with pytest.raises(KeyboardInterrupt if cut == "interrupted" else SourceError):
            sources.sync_clone(c)
    assert worked(c.path) == before
    assert c.state() == "off its commit"

    with pytest.raises(SourceError, match="can't check out"):  # git won't write over it
        sources.sync_clone(c)
    assert worked(c.path) == before
    (c.path / "taken").unlink()
    assert sources.sync_clone(c) == [("checkout", second[:12])]
    assert c.state() == "ok"


def test_an_edit_made_during_the_fetch_is_kept(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The new commit changes the edited file too, so git would refuse the
    move, and putting the clone back after that would discard the edit."""
    r = repo(tmp_path / "up", {"file": "one\n"})
    sources.sync_clone(clone_of(r, git(r, "rev-parse", "HEAD").strip()))
    c = clone_of(r, commit(r, {"file": "two\n"}))
    real = sources.git.run

    def edited(cwd: Path | None, *args: str) -> subprocess.CompletedProcess[str]:
        done = real(cwd, *args)
        if args[0] == "fetch":
            write(c.path / "file", "the user's")
        return done

    monkeypatch.setattr(sources.git, "run", edited)
    with pytest.raises(SourceError, match="has local changes"):
        sources.sync_clone(c)
    assert (c.path / "file").read_text() == "the user's"
    assert c.state() == "local changes"
