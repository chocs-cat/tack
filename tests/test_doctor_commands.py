"""A finding's `command` (design.md *`doctor` checks*, DEC-41): run as it is,
from another directory, it makes the finding go away; one without a command
survives every command tack has. `conftest.py` checks the shape of each
finding any test produces."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import pytest

from tack.cli import main
from tests.helpers import git, link, market, repo, skill, skill_md, upstream, write
from tests.standin import Standins
from tests.test_doctor_hooks import codex_toml, settings

CONF = "my conf"
IMPORTS = {"AGENTS.md": "x\n", "CLAUDE.md": "@AGENTS.md\n"}


def doctor(capsys: pytest.CaptureFixture[str], config: str) -> list[dict[str, Any]]:
    capsys.readouterr()
    main(["doctor", "--json", "--config", config])
    return json.loads(capsys.readouterr().out)["findings"]


def key(f: dict[str, Any]) -> tuple[str, ...]:
    return tuple(str(f[k]) for k in ("id", "path", "harness", "project"))


def plugins(root: Path, *names: str) -> None:
    for n in names:
        write(root / "plugins" / n / "plugin.json", json.dumps({"name": n}))
    market(root, *names)


def test_each_command_fixes_its_findings(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(home)
    mine = repo(home / "mine", {f"skills/{n}/SKILL.md": skill_md(n) for n in ("a", "b", "c")})
    plugins(home / "plugs", "p", "q", "r")
    up, late = upstream(tmp_path / "up", "u"), upstream(tmp_path / "late", "l")
    manifest = (
        '[projects]\nroots = ["~/my code"]\n'
        '[[source]]\nname = "mine"\npath = "~/mine"\nskills = ["a", "b"]\nautocommit = true\n'
        '[[source]]\nname = "plugs"\npath = "~/plugs"\nskills = []\nplugins = ["p", "q"]\n'
        f'[[source]]\nname = "up"\ngit = "{up}"\n'
    )
    write(home / CONF / "tack.toml", manifest)
    assert main(["sync", "--config", CONF]) == 0
    claude, codex = home / ".claude" / "skills", home / ".agents" / "skills"
    (claude / "a").unlink()  # missing
    (codex / "a").unlink()
    link(codex / "a", mine / "skills" / "b")  # stale
    link(claude / "c", mine / "skills" / "c")  # no longer selected
    link(claude / "gone", mine / "skills" / "gone")  # and dangling
    (codex / "u").unlink()  # missing, and its source is to be re-pinned
    write(mine / "skills" / "b" / "notes.md", "pending\n")  # auto-commit's
    write(home / "plugs" / "plugins" / "p" / "new.md", "x\n")  # stale
    manifest = manifest.replace('["p", "q"]', '["p", "r"]')  # q left over, r missing
    manifest += 'ref = "master"\n' + f'[[source]]\nname = "late"\ngit = "{late}"\n'
    write(home / CONF / "tack.toml", manifest)

    code = home / "my code"
    a = repo(code / "an app", {"CLAUDE.md": "Rules.\n", ".claude/settings.json": settings(
        ("Stop", "", "./notify")
    )})  # fmt: skip
    skill(a / ".codex" / "skills", "x")
    b = repo(code / "b", {"CLAUDE.md": "Rules.\n", "AGENTS.md": "Others.\n"})
    skill(b / ".claude" / "skills", "both")
    skill(b / ".agents" / "skills", "both")
    skill(b / ".claude" / "skills", "one")
    skill(b / ".agents" / "skills", "other")
    repo(code / "c", {"AGENTS.md": "x\n", "CLAUDE.local.md": "mine\n"})

    found = doctor(capsys, CONF)
    by_command: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
    for f in found:
        if f["id"] == "instructions-untracked":
            continue  # by hand
        assert f["command"], f
        by_command[tuple(f["command"])].append(f)
    config = ("--config", str(home / CONF))
    assert set(by_command) == {
        ("tack", "sync", *config),
        ("tack", "update", "up", *config),
        ("tack", "fix", str(a), "agents-md", *config),
        ("tack", "fix", str(a), "skills-dir", *config),
        ("tack", "fix", str(a), "hooks", *config),
        ("tack", "fix", str(b), "agents-md", *config),
        ("tack", "fix", str(b), "skills-dir", *config),
        ("tack", "fix", str(code / "c"), "agents-md", *config),
    }
    synced = [f["message"].split(" (")[0] for f in by_command["tack", "sync", *config]]
    assert len(synced) == 12, synced
    monkeypatch.chdir(tmp_path)
    # `sync` before `update`, which syncs too; the fixes don't overlap, so one
    # `doctor` after them all will do.
    for name in ("sync", "update", "fix"):
        commands = [c for c in by_command if c[1] == name]
        for command in commands:
            main(list(command[1:]))
        left = {key(f) for f in doctor(capsys, str(home / CONF))}
        assert not left & {key(f) for c in commands for f in by_command[c]}, name


def test_no_command_where_none_would_help(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    standins: Standins,
) -> None:  # fmt: skip
    monkeypatch.chdir(home)
    for n in ("a", "b", "dup", "ignored"):
        skill(home / "mine" / "skills", n)
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "master", str(remote))
    skill(home / "other" / "skills", "dup")
    repo(home / "other")
    git(home / "other", "remote", "add", "origin", str(remote))
    git(home / "other", "push", "-q", "-u", "origin", "master")
    plugins(home / "plugs", "p")
    up = upstream(tmp_path / "up", "u", "v")
    manifest = (
        '[projects]\nroots = ["~/Code"]\n[harness.codex]\nignore = ["ignored"]\n'
        '[[source]]\nname = "mine"\npath = "~/mine"\n'
        '[[source]]\nname = "plugs"\npath = "~/plugs"\nskills = []\nplugins = ["p"]\n'
        f'[[source]]\nname = "up"\ngit = "{up}"\n'
    )
    write(home / CONF / "tack.toml", manifest)
    main(["sync", "--config", CONF])
    claude, codex = home / ".claude" / "skills", home / ".agents" / "skills"
    (claude / "a").unlink()
    skill(claude, "a")  # in the way
    skill(claude, "by-hand")
    link(codex / "elsewhere", home / "nowhere")
    # `dup`, linked from one source, now collides; its source's edits are
    # committed but not pushed; and a source that isn't there.
    manifest += '[[source]]\nname = "other"\npath = "~/other"\nautocommit = true\n'
    manifest += '[[source]]\nname = "gone"\npath = "~/gone"\nskills = ["g"]\n'
    write(home / CONF / "tack.toml", manifest)
    write(home / "other" / "skills" / "dup" / "notes.md", "pending\n")
    standins.plugin("codex", "p@tack", enabled=False)
    # tack's checkout of `up` has local changes, so `sync` leaves its links.
    write(home / ".local/share/tack/sources/up/skills/u/SKILL.md", skill_md("u") + "mine\n")
    (claude / "u").unlink()
    (codex / "v").unlink()
    link(codex / "w", home / ".local/share/tack/sources/up/skills/w")

    prompt = {"Stop": [{"hooks": [{"type": "prompt", "prompt": "Done?"}]}]}
    code = home / "Code"
    asks = {**IMPORTS, ".claude/settings.json": json.dumps({"hooks": prompt})}
    repo(code / "asks", asks)
    differ = settings(("PostToolUse", "Edit", "./fmt"), ("Stop", "", "./notify"))
    repo(
        code / "differ",
        {
            **IMPORTS,
            ".claude/settings.json": differ,
            ".codex/config.toml": codex_toml(("PostToolUse", "Bash", "./fmt")),
        },
    )
    repo(code / "broken", {**IMPORTS, ".codex/hooks.json": "{", ".claude/settings.json": differ})

    found = doctor(capsys, CONF)
    assert {(f["id"], Path(f["path"] or "-").name, f["harness"]) for f in found} == {
        ("not-synced", "a", "claude-code"),
        ("unmanaged-skill", "by-hand", "claude-code"),
        ("dangling-link", "elsewhere", "codex"),
        ("not-synced", "dup", "claude-code"),
        ("not-synced", "dup", "codex"),
        ("name-collision", "tack.toml", None),
        ("dirty-source", "other", None),
        ("not-synced", "ignored", "codex"),
        ("not-synced", "gone", None),
        ("not-synced", "g", "claude-code"),
        ("not-synced", "g", "codex"),
        ("not-synced", "u", "claude-code"),
        ("not-synced", "v", "codex"),
        ("dangling-link", "w", "codex"),
        ("not-synced", "p", "codex"),
        ("hook-one-harness", "settings.json", None),
        ("hook-mismatch", "settings.json", None),
        ("unreadable-file", "hooks.json", "codex"),
    }
    assert [f for f in found if f["command"] is not None] == []
    says = {(f["id"], Path(f["path"] or "-").name): f["message"] for f in found}
    conf = f"--config '{home / CONF}'"
    assert f"`tack sync --adopt {conf}`" in says["not-synced", "a"]
    fix = f"`tack fix {code / 'differ'} hooks --from HARNESS {conf}`"
    assert fix in says["hook-mismatch", "settings.json"]
    assert "discard or move them" in says["not-synced", "u"]

    main(["sync", "--config", CONF])
    for project in ("asks", "differ", "broken"):
        main(["fix", str(code / project), "--config", CONF])
    assert {key(f) for f in found} <= {key(f) for f in doctor(capsys, CONF)}
