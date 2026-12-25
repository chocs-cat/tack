"""The automatic path before a command (design.md *Offering, switching and
refreshing*), run as a person runs tack: on a terminal."""

from __future__ import annotations

import json
import os
import pty
import select
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tack import agents, autopath, config, deploy, sources, sync
from tests import standin
from tests.helpers import load, market, repo, skill, tree, write
from tests.standin import Standins

SHIPPED = '[[source]]\nname = "tack"\nshipped = true\n'
GITHUB = "https://github.com/chocs-cat/tack.git"
PROMPT = "[d]on't ask again: "
# Runs the CLI with another directory standing in for the packaged plugin.
RUNNER = (
    "import sys; from pathlib import Path; from tack import cli, sources\n"
    "sources.SHIPPED = Path(sys.argv.pop(1)); sys.exit(cli.main())"
)


@dataclass
class Run:
    code: int
    out: str  # everything the terminal showed
    asked: bool


def tack(
    *args: str,
    answer: str | None = None,
    piped: str = "",
    closed: str = "",
    package: Path | None = None,
) -> Run:
    """Run `tack` on a pseudo-terminal, answering the offer with `answer`;
    `piped` names one stream that isn't a terminal, `closed` one that is shut."""
    master, slave = pty.openpty()
    command = [sys.executable, "-c", RUNNER, str(package or sources.SHIPPED), *args]
    std = [subprocess.DEVNULL if piped == n else slave for n in ("stdin", "stdout", "stderr")]
    fd = ("stdin", "stdout", "stderr").index(closed) if closed else None
    process = subprocess.Popen(
        command,
        stdin=std[0],
        stdout=std[1],
        stderr=std[2],
        start_new_session=True,
        preexec_fn=None if fd is None else lambda: os.close(fd),
    )
    os.close(slave)
    out, asked = b"", False
    deadline = time.monotonic() + 60
    try:
        while True:
            assert time.monotonic() < deadline, out.decode(errors="replace")
            if not select.select([master], [], [], 0.05)[0]:
                if process.poll() is not None:
                    break
                continue
            try:
                chunk = os.read(master, 4096)
            except OSError:  # the child closed its end
                break
            if not chunk:
                break
            out += chunk
            if not asked and PROMPT.encode() in out:
                asked = True
                os.write(master, f"{answer or ''}\n".encode())
        code = process.wait(timeout=60)
    finally:
        process.kill()
        os.close(master)
    return Run(code, out.decode(errors="replace").replace("\r\n", "\n"), asked)


def manifest(home: Path) -> Path:
    return home / ".config" / "tack" / "tack.toml"


def installed(standins: Standins) -> dict[str, list[str]]:
    state = standins.state()
    return {cli: sorted(state[cli]["plugins"]) for cli in ("claude", "codex")}


BOTH = {"claude": ["tack@tack"], "codex": ["tack@tack"]}
NEITHER: dict[str, list[str]] = {"claude": [], "codex": []}


# --- the offer -----------------------------------------------------------------


def test_the_offer_installs(home: Path, standins: Standins) -> None:
    run = tack("config", "get", "after_save", answer="i")

    assert (run.code, run.asked) == (0, True), run.out
    assert "installed tack's plugin" in run.out
    assert manifest(home).read_text() == SHIPPED
    assert installed(standins) == BOTH
    assert not tack("config", "get", "after_save").asked


@pytest.mark.parametrize("answer", ["n", "", "what"])
def test_not_now_asks_again_after_a_day(home: Path, standins: Standins, answer: str) -> None:
    run = tack("status", answer=answer)
    assert (run.code, run.asked) == (0, True), run.out
    assert (manifest(home).exists(), installed(standins)) == (False, NEITHER)
    assert not tack("status").asked

    cfg = config.load()
    autopath.record_asked(cfg, datetime.now(UTC) - timedelta(hours=25))
    assert tack("status", answer="n").asked


def test_dont_ask_again(home: Path, standins: Standins) -> None:
    run = tack("status", answer="d")

    assert run.code == 0, run.out
    assert not config.load().plugin_offer
    assert installed(standins) == NEITHER
    (config.load().paths.state_dir / autopath.ASKED).unlink()
    assert not tack("status").asked


@pytest.mark.parametrize(
    "text",
    [
        "[plugin]\noffer = false\n",
        '[[source]]\nname = "tack"\npath = "~/x"\nskills = []\n',
        '[[source]]\nname = "mine"\npath = "~/skills"\n',
        '[[source]]\nname = "mine"\npath = "~/plugins"\nskills = []\nplugins = ["tack"]\n',
    ],
)
def test_reasons_not_to_offer(home: Path, text: str) -> None:
    skill(home / "skills" / "skills", "tack")
    market(home / "plugins", "tack")
    load(home, text)

    assert not tack("config", "get", "after_save").asked


def test_no_offer_without_an_agent(home: Path, standins: Standins) -> None:
    standins.remove("claude")
    standins.remove("codex")
    assert not tack("status").asked


@pytest.mark.parametrize(
    "args",
    [
        ("add", "--shipped"),
        ("config", "get", "plugin.offer"),
        ("config", "set", "plugin.offer", "false"),
    ],
)
def test_a_command_that_settles_the_offer(home: Path, args: tuple[str, ...]) -> None:
    run = tack(*args)
    assert (run.code, run.asked) == (0, False), run.out


@pytest.mark.parametrize(
    ("args", "piped"),
    [
        (("status", "--json"), ""),
        (("sync", "--dry-run"), ""),
        (("status",), "stdin"),
        (("status",), "stdout"),
        (("status",), "stderr"),
    ],
)
def test_a_script_never_triggers_it(
    home: Path, standins: Standins, args: tuple[str, ...], piped: str
) -> None:
    up = tack_on_github(home)
    before = manifest(home).read_text()

    run = tack(*args, piped=piped)

    assert (run.code, run.asked) == (0, False), run.out
    assert manifest(home).read_text() == before
    assert up.is_dir()
    assert not {"install", "add"} & {c.args[1] for c in standins.calls()}
    assert installed(standins) == NEITHER


@pytest.mark.parametrize("stream", ["stdin", "stdout", "stderr"])
def test_a_closed_stream_is_not_a_terminal(home: Path, standins: Standins, stream: str) -> None:
    up = tack_on_github(home)
    before = manifest(home).read_text()
    args = ("config", "get", "tui.group_by_source")
    null = tack(*args, piped=stream)

    run = tack(*args, closed=stream)

    assert (run.code, run.asked) == (null.code, False), run.out
    assert run.code == 0, run.out
    assert manifest(home).read_text() == before
    assert up.is_dir()
    assert installed(standins) == NEITHER


def test_a_failed_install_changes_nothing(home: Path, standins: Standins) -> None:
    standins.fail("codex", ["plugin", "add"], "no room")
    plain = tack("config", "get", "tui.group_by_source", piped="stdin")

    run = tack("config", "get", "tui.group_by_source", answer="i")

    assert (run.code, plain.code) == (0, 0)
    assert "couldn't install tack's plugin: codex: installing tack failed: no room" in run.out
    assert run.out.endswith(plain.out)
    assert not manifest(home).exists()
    assert "keeper" not in (config.load().paths.state_dir / deploy.RECORD).read_text()


# --- the switch ----------------------------------------------------------------


def tack_on_github(home: Path, url: str = GITHUB, extra: str = "") -> Path:
    """A synced manifest whose source is tack's GitHub repository, which git's
    `insteadOf` makes a local one; tack's checkout of it."""
    upstream = home.parent / "github-tack"
    if not upstream.exists():
        repo(
            upstream,
            {
                f"skills/{s}/SKILL.md": f"---\nname: {s}\ndescription: {s}.\n---\n"
                for s in ("tack", "instructions-setup")
            },
        )
        with Path(os.environ["GIT_CONFIG_GLOBAL"]).open("a") as f:
            f.write(f'[url "{upstream.as_uri()}"]\n\tinsteadOf = {GITHUB}\n')
    text = f"""\
# my skills
after_save = "echo {{path}} >> '{home / "saves"}'"
{extra}
# tack, from GitHub
[[source]]
name = "own"
git = "{url}" # the repository
skills = [
  "tack",
]
# stay with both
harnesses = ["claude-code", "codex"]
"""
    sync.sync(load(home, text))
    (home / "saves").unlink(missing_ok=True)
    return config.load().paths.sources_dir / "own"


def test_the_switch(home: Path, standins: Standins) -> None:
    other = '[[source]]\nname = "mine"\npath = "~/mine"\n'
    skill(home / "mine" / "skills", "now")
    checkout = tack_on_github(home, extra=other)
    skill(home / "mine" / "skills", "later")  # out of sync, and left so
    link = home / ".claude" / "skills" / "tack"
    assert link.is_symlink()

    run = tack("config", "get", "source.own.harnesses")

    assert (run.code, run.asked) == (0, False), run.out
    assert "source 'own' is now tack's own plugin" in run.out
    assert run.out.endswith("claude-code\ncodex\n")
    assert (
        manifest(home).read_text()
        == f"""\
# my skills
after_save = "echo {{path}} >> '{home / "saves"}'"
{other}
# tack, from GitHub
[[source]]
name = "own"
shipped = true
# stay with both
harnesses = ["claude-code", "codex"]
"""
    )
    assert config.load_lock(config.load().paths) == {}
    assert not link.is_symlink()
    assert not (home / ".agents" / "skills" / "tack").is_symlink()
    assert not (home / ".claude" / "skills" / "later").exists()
    assert not checkout.exists()
    assert installed(standins) == BOTH
    paths = config.load().paths
    assert (home / "saves").read_text().split() == [str(paths.manifest), str(paths.lockfile)]


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/chocs-cat/tack",
        "https://github.com/chocs-cat/tack.git",
        "git@github.com:chocs-cat/tack",
        "git@github.com:chocs-cat/tack.git",
        "ssh://git@github.com/chocs-cat/tack",
        "ssh://git@github.com/chocs-cat/tack.git",
    ],
)
def test_the_repositorys_urls(home: Path, url: str) -> None:
    cfg = load(home, f'[[source]]\nname = "tack"\ngit = "{url}"\n')
    assert autopath.due(cfg) == "switch"


@pytest.mark.parametrize(
    "text",
    [
        '[[source]]\nname = "tack"\ngit = "https://github.com/someone/tack.git"\n',
        '[[source]]\nname = "tack"\ngit = "https://github.com/chocs-cat/tack-fork"\n',
        SHIPPED + f'[[source]]\nname = "old"\ngit = "{GITHUB}"\n',
        '[harness.other]\nskills_dir = "~/o"\nproject_skills_dir = ".o"\n'
        'instructions = "~/o.md"\nproject_instructions = "O.md"\nhooks = "~/o.json"\n'
        f'project_hooks = ".o.json"\n[[source]]\nname = "tack"\ngit = "{GITHUB}"\n',
    ],
)
def test_sources_left_alone(home: Path, text: str) -> None:
    assert autopath.due(load(home, text)) != "switch"


@pytest.mark.parametrize("command", ["marketplace add", "install"])
def test_a_failed_switch_leaves_the_old_source(
    home: Path, standins: Standins, command: str
) -> None:
    checkout = tack_on_github(home)
    standins.fail("claude", ["plugin", *command.split()], "no room")
    paths = config.load().paths
    before = (paths.manifest.read_text(), paths.lockfile.read_text(), tree(checkout / "skills"))

    run = tack("config", "get", "source.own.harnesses")

    assert run.code == 0
    assert "couldn't switch to tack's own plugin: claude-code:" in run.out
    assert (paths.manifest.read_text(), paths.lockfile.read_text()) == before[:2]
    assert tree(checkout / "skills") == before[2]
    assert (home / ".claude" / "skills" / "tack" / "SKILL.md").is_file()
    assert (home / ".agents" / "skills" / "tack" / "SKILL.md").is_file()
    assert not (home / "saves").exists()


def test_a_manifest_it_cant_edit_installs_nothing(home: Path, standins: Standins) -> None:
    text = f'source = [{{ name = "tack", git = "{GITHUB}" }}]\n'
    load(home, text)

    run = tack("config", "get", "after_save")

    assert "couldn't switch to tack's own plugin: can't make this change" in run.out
    assert manifest(home).read_text() == text
    assert standins.calls() == []


# --- the refresh ---------------------------------------------------------------


@pytest.fixture
def package(tmp_path: Path) -> Path:
    """The plugin of a newer tack: the packaged one, with a skill changed."""
    copy = tmp_path / "package"
    shutil.copytree(sources.SHIPPED, copy)
    write(copy / "skills" / "tack" / "SKILL.md", "---\nname: tack\ndescription: New.\n---\n")
    return copy


def synced(home: Path, standins: Standins, text: str = SHIPPED) -> None:
    sync.sync(load(home, text))
    (standins.directory / "calls.jsonl").unlink(missing_ok=True)


def record_keeper(keeper: list[str]) -> None:
    paths = config.load().paths
    record = deploy.load_record(paths)
    record.keeper = keeper
    deploy.save_record(paths, record)


def copied(skill_name: str = "tack") -> str:
    paths = config.load().paths
    directory = paths.marketplace_dir / "plugins" / "tack" / "skills" / skill_name
    return (directory / "SKILL.md").read_text()


def test_nothing_to_refresh_runs_no_agent(home: Path, standins: Standins) -> None:
    synced(home, standins)
    run = tack("config", "get", "after_save")
    assert (run.code, run.out, standins.calls()) == (0, "", [])


def test_the_keeper_refreshes(home: Path, standins: Standins, package: Path) -> None:
    synced(home, standins)

    run = tack("config", "get", "after_save", package=package)

    assert (run.code, run.out) == (0, ""), run.out
    assert "New." in copied()
    assert [c.args[:2] for c in standins.calls("claude")] == []
    assert ["plugin", "add"] in [c.args[:2] for c in standins.calls("codex")]
    (standins.directory / "calls.jsonl").unlink()
    tack("config", "get", "after_save", package=package)
    assert standins.calls() == []


def test_another_tack_leaves_it_alone_until_the_keeper_is_gone(
    home: Path, standins: Standins, package: Path
) -> None:
    synced(home, standins)
    other = write(home / "other" / "tack")
    record_keeper([str(other)])

    tack("config", "get", "after_save", package=package)
    assert "New." not in copied()
    assert standins.calls() == []

    other.unlink()
    tack("config", "get", "after_save", package=package)
    assert "New." in copied()
    assert deploy.load_record(config.load().paths).keeper == [sys.executable, "-m", "tack"]


def test_a_plugin_left_off_in_codex_stays_off(
    home: Path, standins: Standins, package: Path
) -> None:
    synced(home, standins)
    standins.plugin("codex", "tack@tack", enabled=False)

    for _ in range(2):
        run = tack("config", "get", "after_save", package=package)
        assert (run.code, run.out) == (0, "")

    assert standins.state()["codex"]["plugins"]["tack@tack"] == {"user": {"enabled": False}}
    # What it costs each command: Codex's two lists.
    assert [c.args[1:-1] for c in standins.calls()] == [["list"], ["marketplace", "list"]] * 2


def test_an_agent_without_a_record_gets_it(home: Path, standins: Standins) -> None:
    load(home, SHIPPED)

    run = tack("config", "get", "after_save")

    assert (run.code, run.out) == (0, ""), run.out
    assert installed(standins) == BOTH


def test_only_tacks_plugin_is_touched(home: Path, standins: Standins, package: Path) -> None:
    skill(home / "mine" / "skills", "a")
    market(home / "theirs", "other")
    write(home / "theirs" / "plugins" / "other" / "README.md", "1\n")
    theirs = '[[source]]\nname = "theirs"\npath = "~/theirs"\nskills = []\nplugins = ["other"]\n'
    synced(home, standins, SHIPPED + theirs)
    # Out of sync from here on: an edited plugin, a new source, a dropped one.
    write(home / "theirs" / "plugins" / "other" / "README.md", "2\n")
    load(home, SHIPPED + '[[source]]\nname = "mine"\npath = "~/mine"\nautocommit = true\n')
    paths = config.load().paths
    catalog = paths.marketplace_dir / ".claude-plugin" / "marketplace.json"
    before = (tree(paths.marketplace_dir / "plugins" / "other"), catalog.read_text())
    other = deploy.load_record(paths).plugins["codex"]["other"]

    run = tack("config", "get", "after_save", package=package)

    assert (run.code, run.out) == (0, ""), run.out
    assert "New." in copied()
    assert tree(paths.marketplace_dir / "plugins" / "other") == before[0]
    assert [p["name"] for p in json.loads(catalog.read_text())["plugins"]] == ["other", "tack"]
    assert deploy.load_record(paths).plugins["codex"]["other"] == other
    assert not (home / ".claude" / "skills").exists()
    assert not any("other" in " ".join(c.args) for c in standins.calls())
    assert installed(standins) == {c: ["other@tack", "tack@tack"] for c in ("claude", "codex")}


def test_a_failed_refresh_leaves_the_command_as_it_was(
    home: Path, standins: Standins, package: Path
) -> None:
    synced(home, standins)
    standins.fail("codex", ["plugin", "add"], "no room")
    plain = tack("config", "get", "tui.group_by_source", piped="stdin", package=package)

    run = tack("config", "get", "tui.group_by_source", package=package)

    line = "tack: couldn't update tack's plugin: codex: reinstalling tack failed: no room\n"
    assert (run.code, run.out) == (plain.code, line + plain.out)


# --- the manifest and lockfile as files ---------------------------------------


def linked(file: Path, directory: Path) -> Path:
    """Move `file` into `directory`, leaving a symlink; its new place."""
    directory.mkdir(exist_ok=True)
    target = directory / file.name
    file.rename(target)
    file.symlink_to(target)
    return target


@pytest.mark.parametrize(
    "args", [("config", "get", "after_save"), ("config", "set", "tui.group_by_source", "false")]
)
def test_a_symlinked_manifest_stays_one(home: Path, args: tuple[str, ...]) -> None:
    tack_on_github(home)
    paths = config.load().paths
    target = linked(paths.manifest, home / "dotfiles")
    lock = linked(paths.lockfile, home / "dotfiles")

    run = tack(*args)

    assert run.code == 0, run.out
    assert paths.manifest.is_symlink()
    assert paths.lockfile.is_symlink()
    assert "shipped = true" in target.read_text()
    assert "[source." not in lock.read_text()
    if args[1] == "set":
        assert "group_by_source = false" in target.read_text()


@pytest.mark.parametrize("name", ["tack.toml", "tack.lock"])
def test_a_link_into_a_read_only_place_installs_nothing(
    home: Path, standins: Standins, name: str
) -> None:
    checkout = tack_on_github(home)
    file = config.load().paths.config_dir / name
    target = linked(file, home / "dotfiles")
    before = target.read_text()
    (standins.directory / "calls.jsonl").unlink(missing_ok=True)
    target.parent.chmod(0o500)
    try:
        run = tack("config", "get", "after_save")
    finally:
        target.parent.chmod(0o700)

    assert "couldn't switch to tack's own plugin: can't write" in run.out
    assert standins.calls() == []
    assert target.read_text() == before
    assert checkout.is_dir()


def test_an_interrupted_install_is_recorded(
    home: Path, standins: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ctrl-C between the two agents: the first one's install is tack's."""
    inventory = agents.inventory

    def interrupted(harness: str, paths: config.Paths) -> object:
        if harness == "codex" and installed(standins)["claude"]:
            raise KeyboardInterrupt
        return inventory(harness, paths)

    monkeypatch.setattr(agents, "inventory", interrupted)
    with pytest.raises(KeyboardInterrupt):
        autopath.install(config.load())
    assert installed(standins) == {**NEITHER, "claude": BOTH["claude"]}
    record = deploy.load_record(config.load().paths)
    assert {h: list(by_name) for h, by_name in record.plugins.items() if by_name} == {
        "claude-code": ["tack"]
    }


def edit_during_install(monkeypatch: pytest.MonkeyPatch, file: Path) -> None:
    """Have `file` change while the plugin is being installed."""
    install = sync.own_plugin

    def slow(cfg: config.Config, name: str, harnesses: list[str]) -> sync.Result:
        result = install(cfg, name, harnesses)
        with file.open("a") as f:
            f.write("# saved meanwhile\n")
        return result

    monkeypatch.setattr(sync, "own_plugin", slow)


@pytest.mark.parametrize("name", ["tack.toml", "tack.lock"])
def test_an_edit_during_the_switch_is_kept(
    home: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    checkout = tack_on_github(home)
    paths = config.load().paths
    file = paths.config_dir / name
    other = paths.lockfile if file == paths.manifest else paths.manifest
    before, untouched = file.read_text(), other.read_text()
    edit_during_install(monkeypatch, file)

    report = autopath.switch(config.load())

    assert "changed while" in (report.failure or "")
    assert report.notice is None
    assert file.read_text() == before + "# saved meanwhile\n"
    assert other.read_text() == untouched
    assert checkout.is_dir()
    assert (home / ".claude" / "skills" / "tack").is_symlink()
    assert (home / ".agents" / "skills" / "tack").is_symlink()


@pytest.mark.parametrize("text", [None, "# mine\n"])
def test_an_edit_during_the_offers_install_is_kept(
    home: Path, monkeypatch: pytest.MonkeyPatch, text: str | None
) -> None:
    if text is not None:
        write(manifest(home), text)
    manifest(home).parent.mkdir(parents=True, exist_ok=True)
    edit_during_install(monkeypatch, manifest(home))

    report = autopath.install(config.load())

    assert "changed while" in (report.failure or "")
    assert manifest(home).read_text() == (text or "") + "# saved meanwhile\n"


def test_no_switch_without_an_agent(home: Path, standins: Standins) -> None:
    checkout = tack_on_github(home)
    paths = config.load().paths
    before = (paths.manifest.read_text(), paths.lockfile.read_text())
    standins.remove("claude")
    standins.remove("codex")

    run = tack("config", "get", "after_save", answer="i")

    assert (run.code, run.asked) == (0, False), run.out
    assert "tack:" not in run.out
    assert (paths.manifest.read_text(), paths.lockfile.read_text()) == before
    assert checkout.is_dir()
    assert (home / ".claude" / "skills" / "tack").is_symlink()

    standin.write_bin(standins.bin_dir)
    assert "is now tack's own plugin" in tack("config", "get", "after_save").out
