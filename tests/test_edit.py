from __future__ import annotations

import json
import re
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tack import cli, config, deploy, edit, sources, sync
from tack.catalog import InRepository
from tack.config import Config, ConfigError, Paths, SkillSpec, Source, UsageError
from tack.sources import Clone
from tack.sync import Result
from tests.helpers import (
    Elsewhere,
    elsewhere,
    git,
    load,
    market,
    repo,
    skill,
    tree,
    upstream,
    write,
)
from tests.standin import Standins

WHEN = datetime(2026, 9, 27, 12, 0, 0, tzinfo=UTC)

MANIFEST = """\
# Run after tack changes this file.
after_save = "true"

[projects]
roots = ["~/Code"]

[[source]]
name = "mine"
path = "~/mine"   # my own
autocommit = true

# Cloudflare's, pinned.
[[source]]
name = "cloudflare"
git = "https://github.com/cloudflare/skills.git"
skills = [
  "a", "b",
]
# A note inside the table.

# ---- vendors ----

# Vercel's.
[[source]]
name = "vercel"
git = "https://github.com/vercel-labs/skills.git"

[harness.codex]
ignore = ["x"]
"""

NEW = '[[source]]\nname = "new"\ngit = "u"\n'


def lines_of(text: str) -> list[str]:
    return text.splitlines()


# --- the text edits ------------------------------------------------------------------


def test_cut_keeps_every_other_line_and_comment() -> None:
    cut = edit.cut_source(MANIFEST, 1)
    assert cut is not None
    assert "cloudflare" not in cut
    assert "# Cloudflare's" not in cut
    assert "A note inside" not in cut
    assert lines_of(cut)[6:] == [
        "[[source]]",
        'name = "mine"',
        'path = "~/mine"   # my own',
        "autocommit = true",
        "",
        "# ---- vendors ----",
        "",
        "# Vercel's.",
        "[[source]]",
        'name = "vercel"',
        'git = "https://github.com/vercel-labs/skills.git"',
        "",
        "[harness.codex]",
        'ignore = ["x"]',
    ]


def test_cut_the_last_source_before_another_table() -> None:
    cut = edit.cut_source(MANIFEST, 2)
    assert cut is not None
    assert lines_of(cut)[-8:] == [
        '  "a", "b",',
        "]",
        "# A note inside the table.",
        "",
        "# ---- vendors ----",
        "",
        "[harness.codex]",
        'ignore = ["x"]',
    ]


def test_cut_the_first_and_only_sources() -> None:
    text = '[[source]]\nname = "a"\npath = "x"\n\n# b\n[[source]]\nname = "b"\npath = "y"\n'
    assert edit.cut_source(text, 0) == '# b\n[[source]]\nname = "b"\npath = "y"\n'
    assert edit.cut_source(text, 1) == '[[source]]\nname = "a"\npath = "x"\n'
    assert edit.cut_source('x = 1\n[[source]]\nname = "a"\n\n[t]\n', 0) == "x = 1\n\n[t]\n"
    assert edit.cut_source(text, 2) is None


def test_append_after_the_last_source() -> None:
    added = edit.append_source(MANIFEST, NEW)
    assert lines_of(added)[-10:] == [
        "[[source]]",
        'name = "vercel"',
        'git = "https://github.com/vercel-labs/skills.git"',
        "",
        "[[source]]",
        'name = "new"',
        'git = "u"',
        "",
        "[harness.codex]",
        'ignore = ["x"]',
    ]
    assert added.replace(NEW + "\n", "", 1) == MANIFEST


def test_append_elsewhere() -> None:
    assert edit.append_source("", NEW) == NEW
    assert edit.append_source('after_save = "x"', NEW) == 'after_save = "x"\n\n' + NEW
    # The comment directly below the last source's keys stays with it.
    text = '[[source]]\nname = "a"\n# about a\n# [t]\n'
    assert edit.append_source(text, NEW) == text + "\n" + NEW


def test_table_rendering() -> None:
    short = edit.table({"name": "x", "git": 'a"b', "skills": ["one", "two"]})
    assert short == '[[source]]\nname = "x"\ngit = "a\\"b"\nskills = ["one", "two"]\n'
    long = edit.table({"name": "x", "skills": [f"skill-number-{i}" for i in range(8)]})
    assert long.splitlines()[2:5] == ["skills = [", '  "skill-number-0",', '  "skill-number-1",']
    assert tomllib.loads(long)["source"][0]["skills"][7] == "skill-number-7"


def test_urls_and_names() -> None:
    for url in ("https://github.com/o/r.git", "file:///x/r", "git@github.com:o/r.git", "h:r"):
        assert edit.is_url(url), url
    for path in ("~/Code/skills", "./a:b", "/abs/path", "rel"):
        assert not edit.is_url(path), path
    assert edit.default_name("https://github.com/cloudflare/skills.git") == "cloudflare"
    assert edit.default_name("git@github.com:vercel-labs/skills") == "vercel-labs"
    assert edit.default_name("https://github.com/johnfoland/corral.git/") == "corral"


# --- add ------------------------------------------------------------------------------


def run_add(cfg: Config, spec: str | Path, **kw) -> Result:
    return edit.add(cfg, str(spec), now=WHEN, **kw)


def url(repo: Path) -> str:
    return f"file://{repo}"


def manifest_file(home: Path) -> Path:
    return home / ".config" / "tack" / "tack.toml"


def manifest_text(home: Path) -> str:
    return manifest_file(home).read_text()


def test_add_a_path_source(home: Path) -> None:
    for name in ("a", "b"):
        skill(home / "mine" / "skills", name)
    cfg = load(home, "# my manifest\n")
    result = run_add(cfg, home / "mine" / ".." / "mine", skills=["a", "a"])
    assert result.problems == []
    assert [(c.action, c.harness or c.source) for c in result.changes] == [
        ("write", None),
        ("link", "claude-code"),
        ("link", "codex"),
    ]
    assert manifest_text(home) == (
        '# my manifest\n\n[[source]]\nname = "mine"\npath = "~/mine"\nskills = ["a"]\n'
    )
    assert (home / ".claude" / "skills" / "a").readlink() == home / "mine" / "skills" / "a"
    assert not (home / ".claude" / "skills" / "b").exists()


def test_add_without_a_manifest_creates_one(home: Path, tmp_path: Path) -> None:
    skill(tmp_path / "elsewhere" / "skills", "a")
    run_add(load(home), tmp_path / "elsewhere", name="other")
    assert manifest_text(home) == f'[[source]]\nname = "other"\npath = "{tmp_path}/elsewhere"\n'


def test_add_a_git_source(home: Path, tmp_path: Path) -> None:
    up = upstream(tmp_path / "o" / "skills", "x", "y")
    tip = git(up, "rev-parse", "HEAD").strip()
    log = home / "saved.log"
    cfg = load(home, f'after_save = "echo {{path}} >> {log}"\n')
    # A stale lock entry under the same name is replaced by a fresh pin.
    stale = config.LockEntry("https://elsewhere", None, "0" * 40, WHEN)
    config.save_lock(cfg.paths, {"o": stale})

    result = run_add(cfg, url(up), ref="master", skills=["x"])
    assert result.problems == []
    assert [c.action for c in result.changes] == [
        "pin", "clone", "checkout", "write", "write", "link", "link",
    ]  # fmt: skip
    assert tomllib.loads(manifest_text(home))["source"] == [
        {"name": "o", "git": url(up), "ref": "master", "skills": ["x"]}
    ]
    assert config.load_lock(cfg.paths)["o"] == config.LockEntry(url(up), "master", tip, WHEN)
    checkout = cfg.paths.sources_dir / "o"
    assert (home / ".agents" / "skills" / "x").readlink() == checkout / "skills" / "x"
    assert log.read_text().splitlines() == [str(cfg.paths.manifest), str(cfg.paths.lockfile)]


def test_add_refusals_write_nothing(home: Path, tmp_path: Path) -> None:
    skill(home / "mine" / "skills", "a")
    skill(home / "two" / "skills", "a")
    (home / "empty" / "skills").mkdir(parents=True)
    (home / "bare").mkdir()
    up = upstream(tmp_path / "up", "x")
    cfg = load(home, '[[source]]\nname = "mine"\npath = "~/mine"\n')
    cfg.paths.sources_dir.mkdir(parents=True)
    before = tree(home)

    cases = [
        (home / "nowhere", {}, "there is no directory at"),
        (home / "two", {"ref": "main"}, "--ref applies to git sources"),
        (home / "two", {"name": "mine"}, "already a source named 'mine'; pass --name"),
        (home / "mine" / "skills" / "..", {"name": "again"}, "is already source 'mine'"),
        (home / "two", {"name": "bad name"}, "'bad name' can't name a source"),
        (home / "bare", {}, "no skills directory at ~/bare/skills; --subdir"),
        (home / "empty", {}, "there are no skills in ~/empty/skills"),
        (home / "two", {"skills": ["a", "b", "c"]}, "has no skills 'b', 'c'"),
        (home / "two", {}, "skill 'a' already deployed by mine; --skill takes only"),
        (url(up), {"skills": ["nope"]}, "has no skill 'nope'"),
    ]
    for spec, kw, message in cases:
        with pytest.raises(UsageError, match=message):
            run_add(cfg, spec, **kw)
        assert tree(home) == before, spec  # a fresh clone is removed again

    with pytest.raises(ConfigError, match="subdir must be inside the source"):
        run_add(cfg, home / "two", subdir="../mine/skills")
    result = run_add(cfg, url(tmp_path / "missing.git"))
    assert [(p.kind, p.source) for p in result.problems] == [("source", "missing")]
    assert tree(home) == before


@pytest.mark.parametrize(
    ("present", "mine"),
    [
        (("claude",), ["codex"]),
        (("claude",), ["antigravity"]),
        ((), None),
        (("claude", "codex"), ["antigravity"]),
        (("claude",), None),
    ],
)
def test_add_refuses_a_skill_that_would_collide_in_an_agent_not_here(
    home: Path, standins: Standins, present: tuple[str, ...], mine: list[str] | None
) -> None:
    for absent in {"claude", "codex"} - set(present):
        standins.remove(absent)
    for name in ("mine", "two"):
        skill(home / name / "skills", "a")
    skill(home / "two" / "skills", "b")
    text = '[[source]]\nname = "mine"\npath = "~/mine"\n'
    cfg = load(home, text + (f"harnesses = {json.dumps(mine)}\n" if mine else ""))
    with pytest.raises(UsageError, match="skill 'a' already deployed by mine; --skill takes"):
        run_add(cfg, home / "two")
    assert run_add(cfg, home / "two", skills=["b"]).problems == []


def test_add_to_a_manifest_it_cant_edit_cleanly(home: Path) -> None:
    skill(home / "two" / "skills", "b")
    cfg = load(home, 'source = [{ name = "mine", path = "~/mine" }]\n')
    with pytest.raises(UsageError, match="without disturbing the rest of it; edit it by hand"):
        run_add(cfg, home / "two")


def test_add_dry_run(home: Path, tmp_path: Path) -> None:
    skill(home / "mine" / "skills", "a")
    up = upstream(tmp_path / "up", "x")
    cfg = load(home, "")
    before = tree(home)
    result = run_add(cfg, home / "mine", dry_run=True)
    assert [c.action for c in result.changes] == ["write", "link", "link"]
    result = run_add(cfg, url(up), skills=["nope"], dry_run=True)  # unchecked: not cloned
    assert [c.action for c in result.changes][:5] == ["pin", "write", "clone", "checkout", "write"]
    assert tree(home) == before


# --- add --plugin (design.md *Adding and removing sources*) --------------------------

NPM = {"name": "u", "source": {"source": "npm", "package": "@acme/u"}}
ELSEWHERE = {"name": "r", "source": {"source": "github", "repo": "acme/r", "sha": "0" * 40}}


def offering(root: Path, *skills: str) -> Path:
    """A source at `root` whose catalog offers plugins `a` and `good`, with
    their files; `u`, from npm, which tack can't deploy; `r`, from another
    repository; and `gone`, whose directory isn't there. Its `skills` are in
    `skills/`, which isn't there without them."""
    for p in ("a", "good"):
        write(root / "plugins" / p / ".claude-plugin" / "plugin.json", json.dumps({"name": p}))
    for s in skills:
        skill(root / "skills", s)
    return market(root, "a", "good", NPM, ELSEWHERE, "gone")


def plugins_of(home: Path) -> Source:
    (src,) = load(home).sources
    return src


@pytest.mark.parametrize(("kw", "table", "selected"), [
    ({}, 'skills = []\nplugins = ["a", "good"]\n', ()),
    ({"skills": ["s"]}, 'skills = ["s"]\nplugins = ["a", "good"]\n', (SkillSpec("s"),)),
    ({"subdir": "lib"}, 'subdir = "lib"\nskills = []\nplugins = ["a", "good"]\n', ()),
])  # fmt: skip
def test_add_plugins_writes_them_after_the_skills(
    home: Path, kw: dict[str, object], table: str, selected: tuple[SkillSpec, ...]
) -> None:
    """`--plugin a --plugin a good`: each name once, in the order given; with
    no `--skill`, `skills = []`."""
    offering(home / "full", "s")
    (home / "full" / "lib").mkdir()
    cfg = load(home, "")
    result = run_add(cfg, home / "full", plugins=["a", "a", "good"], **kw)
    assert result.problems == []
    assert manifest_text(home) == '[[source]]\nname = "full"\npath = "~/full"\n' + table
    assert plugins_of(home) == Source(
        "full",
        path=home / "full",
        subdir=str(kw.get("subdir", "skills")),
        skills=selected,
        plugins=(SkillSpec("a"), SkillSpec("good")),
    )


def test_add_without_plugins_writes_the_table_as_before(home: Path) -> None:
    offering(home / "full", "s")
    run_add(load(home, ""), home / "full")
    assert manifest_text(home) == '[[source]]\nname = "full"\npath = "~/full"\n'


def test_add_plugins_installs_them(home: Path, tmp_path: Path, standins: Standins) -> None:
    """A source with no skills directory, path or git, is accepted with
    `--plugin`: its skills aren't checked. The plugin goes to both agents."""
    offering(home / "full")
    up = repo(offering(tmp_path / "git" / "up"))
    cfg = load(home, "")
    assert run_add(cfg, home / "full", plugins=["good"]).problems == []
    cfg = load(home)
    assert run_add(cfg, url(up), plugins=["a"]).problems == []
    assert [(s.name, s.skills, s.plugins) for s in load(home).sources] == [
        ("full", (), (SkillSpec("good"),)),
        ("up", (), (SkillSpec("a"),)),
    ]
    for cli_name in ("claude", "codex"):
        assert set(standins.state()[cli_name]["plugins"]) == {"good@tack", "a@tack"}
    calls = [" ".join(c.args[:3]) for c in standins.calls() if c.args[1] in ("install", "add")]
    assert calls == [
        "plugin install good@tack",
        "plugin add good@tack",
        "plugin install a@tack",
        "plugin add a@tack",
    ]


def plugin_refusal_cases(home: Path, tmp_path: Path) -> list[tuple[str, list[str], str]]:
    """Each refusal for a path source and for a fresh git clone: the source,
    `--plugin`, and the refusal."""
    out: list[tuple[str, list[str], str]] = []
    for kind in ("path", "git"):
        base = home if kind == "path" else tmp_path / "git"
        full, bare, broken = offering(base / "full"), base / "bare", base / "broken"
        write(bare / "README.md", "no catalog\n")
        write(broken / ".claude-plugin" / "marketplace.json", "{}")
        if kind == "git":
            full, bare, broken = (url(repo(r)) for r in (full, bare, broken))
        root = "~/" if kind == "path" else "~/.local/share/tack/sources/"
        catalog = f"{root}full/.claude-plugin/marketplace.json"
        out += [
            (str(bare), ["x"], f"there is no plugin catalog in {root}bare "
                "(.claude-plugin/marketplace.json or .agents/plugins/marketplace.json)"),
            (str(full), ["good", "nope", "nah"], f"{catalog} has no plugins 'nope', 'nah'"),
            (str(broken), ["x"], "marketplace.json: not a catalog: it needs a `plugins` list"),
            (str(full), ["u"], "plugin 'u' can't be deployed: "),
            (str(full), ["gone"], f"plugin 'gone': no plugin directory at {root}full/plugins/gone"),
            (str(full), ["a"], "plugin 'a' already selected by taken"),
        ]  # fmt: skip
    return out


def test_add_plugin_refusals_write_nothing(home: Path, tmp_path: Path) -> None:
    offering(home / "taken")
    cfg = load(home, '[[source]]\nname = "taken"\npath = "~/taken"\nskills = []\nplugins = ["a"]\n')
    cases = plugin_refusal_cases(home, tmp_path)
    cfg.paths.sources_dir.mkdir(parents=True)
    before = tree(home)
    for spec, names, message in cases:
        with pytest.raises(UsageError, match=re.escape(message)):
            run_add(cfg, spec, plugins=names)
        assert tree(home) == before, (spec, names)  # a fresh clone is removed again


def test_add_plugin_refusals_come_in_order(home: Path) -> None:
    """The skills', then a broken catalog or the names it lacks, then each
    plugin `sync` couldn't deploy, then each another source selects."""
    offering(home / "taken")
    cfg = load(home, '[[source]]\nname = "taken"\npath = "~/taken"\nskills = []\nplugins = ["a"]\n')
    offering(home / "full")
    with pytest.raises(UsageError) as refused:
        run_add(cfg, home / "full", skills=["s"], plugins=["a", "nope", "gone", "r", "u"])
    assert str(refused.value).removeprefix("can't add full: ").split("; ") == [
        "there is no skills directory at ~/full/skills",
        "--subdir says where they are",  # the skills refusal's own "; "
        "~/full/.claude-plugin/marketplace.json has no plugin 'nope'",
        "plugin 'gone': no plugin directory at ~/full/plugins/gone",
        "plugin 'u' can't be deployed: `npm` sources can't be pinned",
        "plugin 'a' already selected by taken",
    ]


def test_a_source_with_no_skills_lists_its_plugins(
    home: Path, tmp_path: Path, standins: Standins
) -> None:
    """Without `--plugin`, the refusal of a source with no skills lists the
    plugins `--plugin` would accept: sorted, deployable (`r` is in another
    repository), and selected by no other source. Each of them is then
    accepted, and its sync clones `r`."""
    offering(home / "full")
    write(home / "full" / "plugins" / "b" / "README.md", "b\n")
    r = elsewhere(tmp_path / "r", "r")
    market(home / "full", "good", "a", NPM, r.entry(), "gone", "b")
    (home / "empty" / "skills").mkdir(parents=True)
    write(home / "empty" / "plugins" / "e" / "README.md", "e\n")
    market(home / "empty", "e")
    cfg = load(home, '[[source]]\nname = "taken"\npath = "~/taken"\nskills = []\nplugins = ["a"]\n')
    offering(home / "taken")

    with pytest.raises(UsageError) as refused:
        run_add(cfg, home / "full")
    assert str(refused.value) == (
        "can't add full: there is no skills directory at ~/full/skills; --subdir says where "
        "they are; --plugin selects its plugins 'b', 'good', 'r'"
    )
    with pytest.raises(UsageError) as refused:
        run_add(cfg, home / "empty")
    assert str(refused.value) == (
        "can't add empty: there are no skills in ~/empty/skills; --plugin selects its plugin 'e'"
    )
    # With --plugin, the refusal is as before.
    with pytest.raises(UsageError, match=r"--subdir says where they are; plugin 'u' can't"):
        run_add(cfg, home / "full", skills=["s"], plugins=["u"])

    assert run_add(cfg, home / "full", plugins=["b", "good", "r"]).problems == []
    assert [(s.name, s.plugins) for s in load(home).sources][-1] == (
        "full",
        (SkillSpec("b"), SkillSpec("good"), SkillSpec("r")),
    )
    assert sources.head(cfg.paths.clones_dir / "full" / "r") == r.older
    for cli_name in ("claude", "codex"):
        assert "r@tack" in standins.state()[cli_name]["plugins"]


def test_a_source_with_no_skills_and_no_plugins_to_offer(home: Path) -> None:
    """No catalog, a broken one, or none `--plugin` would accept: the refusal
    is as before."""
    (home / "bare").mkdir()
    write(home / "broken" / ".claude-plugin" / "marketplace.json", "{")
    market(home / "only-npm", NPM)
    cfg = load(home, "")
    for name in ("bare", "broken", "only-npm"):
        with pytest.raises(UsageError) as refused:
            run_add(cfg, home / name)
        assert str(refused.value) == (
            f"can't add {name}: there is no skills directory at ~/{name}/skills; "
            "--subdir says where they are"
        )


@pytest.mark.parametrize("plugin", ["u", "gone"])
def test_a_plugin_refusal_gives_the_reason_sync_gives(home: Path, plugin: str) -> None:
    """The same words as the `source` problem a `sync` dry run reports for
    the source already in the manifest selecting the plugin."""
    offering(home / "full")
    with pytest.raises(UsageError) as refused:
        run_add(load(home, ""), home / "full", plugins=[plugin])
    selecting = load(
        home, f'[[source]]\nname = "full"\npath = "~/full"\nskills = []\nplugins = ["{plugin}"]\n'
    )
    result = sync.sync(selecting, dry_run=True, now=WHEN)
    (problem,) = result.problems
    assert (problem.kind, problem.source) == ("source", "full")
    assert str(refused.value) == f"can't add full: {problem.message}"


def fresh_elsewhere(home: Path, tmp_path: Path) -> tuple[Elsewhere, Path]:
    """A path source `~/full` whose catalog offers `r` from another
    repository (a `file://` one); `r`, and where its clone goes."""
    r = elsewhere(tmp_path / "r", "r")
    market(home / "full", r.entry())
    return r, Paths.from_env().clones_dir / "full" / "r"


def test_add_a_plugin_from_another_repository(
    home: Path, tmp_path: Path, standins: Standins
) -> None:
    r, clone = fresh_elsewhere(home, tmp_path)
    result = run_add(load(home, ""), home / "full", plugins=["r"])
    assert result.problems == []
    assert manifest_text(home).endswith('skills = []\nplugins = ["r"]\n')
    assert [c.action for c in result.changes if c.path == clone] == ["clone", "checkout"]
    assert sources.head(clone) == r.older
    for cli_name in ("claude", "codex"):
        assert set(standins.state()[cli_name]["plugins"]) == {"r@tack"}


def test_add_checks_a_plugin_from_another_repository_by_its_entry(
    home: Path, tmp_path: Path, standins: Standins
) -> None:
    """A clone `remove` left there, with local changes: `add` accepts the
    plugin and writes the table, and its `sync` reports the clone (exit 1)."""
    r, clone = fresh_elsewhere(home, tmp_path)
    sources.sync_clone(Clone(clone, InRepository(r.repo.as_uri(), None, r.older)))
    write(clone / "README.md", "edited\n")
    load(home, "")
    assert cli.main(["add", str(home / "full"), "--plugin", "r", "--no-commit"]) == 1
    assert [s.name for s in load(home).sources] == ["full"]
    problems = sync.sync(load(home), dry_run=True, now=WHEN).problems
    assert [(p.kind, p.path) for p in problems] == [("source", clone)]
    assert "has local changes" in problems[0].message


def test_add_reads_no_files_of_a_clone_already_there(
    home: Path, tmp_path: Path, standins: Standins
) -> None:
    """A clone at its commit whose files can't be read (an untracked link to
    nowhere, which isn't a local change): `add` checks the entry alone, and
    the `sync` that follows reports the copy that fails."""
    r, clone = fresh_elsewhere(home, tmp_path)
    sources.sync_clone(Clone(clone, InRepository(r.repo.as_uri(), None, r.older)))
    (clone / "dangling").symlink_to(tmp_path / "nowhere")
    result = run_add(load(home, ""), home / "full", plugins=["r"])
    assert [(p.kind, p.path) for p in result.problems] == [("source", clone)]
    assert result.problems[0].message.startswith("plugin 'r': dangling is a link to nowhere")
    assert [s.name for s in load(home).sources] == ["full"]


def test_add_plugins_dry_run(home: Path, tmp_path: Path) -> None:
    """A git source's dry run can't check its plugins, not having cloned it;
    a path source's checks them."""
    offering(home / "full")
    up = repo(offering(tmp_path / "up"))
    cfg = load(home, "")
    before = tree(home)
    result = run_add(cfg, url(up), plugins=["nope"], dry_run=True)
    assert [c.action for c in result.changes][:2] == ["pin", "write"]
    with pytest.raises(UsageError, match="has no plugin 'nope'"):
        run_add(cfg, home / "full", plugins=["nope"], dry_run=True)
    assert tree(home) == before


@pytest.mark.parametrize("kw", [{"skills": ["nope"]}, {"plugins": ["nope"]}])
@pytest.mark.parametrize("skills", [(), ("x",)])
def test_a_git_dry_run_ignores_a_leftover_checkout(
    home: Path, tmp_path: Path, kw: dict[str, list[str]], skills: tuple[str, ...]
) -> None:
    """A dry run doesn't clone, so it checks neither a git source's skills
    nor its plugins, even with tack's checkout of an earlier source by that
    name still there (#49): here one with no catalog, and no skills
    directory or one without `nope`."""
    up = repo(offering(tmp_path / "up"))
    cfg = load(home, "")
    upstream(cfg.paths.sources_dir / "up", *skills)
    before = tree(home)
    run_add(cfg, url(up), dry_run=True, **kw)
    assert tree(home) == before


# --- remove ---------------------------------------------------------------------------


def test_remove_a_path_source(home: Path) -> None:
    skill(home / "mine" / "skills", "a")
    skill(home / "two" / "skills", "b")
    cfg = load(home, "")
    run_add(cfg, home / "mine")
    cfg = load(home)
    run_add(cfg, home / "two")
    result = edit.remove(load(home), "mine", now=WHEN)
    assert result.problems == []
    assert [c.action for c in result.changes] == ["write", "unlink", "unlink"]
    assert manifest_text(home) == '[[source]]\nname = "two"\npath = "~/two"\n'
    assert not (home / ".claude" / "skills" / "a").is_symlink()
    assert (home / "mine" / "skills" / "a" / "SKILL.md").is_file()  # never touched


def test_remove_from_a_commented_manifest(home: Path, tmp_path: Path) -> None:
    cloudflare = upstream(tmp_path / "cf", "a", "b")
    vercel = upstream(tmp_path / "vc", "v")
    skill(home / "mine" / "skills", "m")
    text = MANIFEST.replace("https://github.com/cloudflare/skills.git", url(cloudflare))
    text = text.replace("https://github.com/vercel-labs/skills.git", url(vercel))
    sync.sync(load(home, text), now=WHEN)
    before = tree(home)

    result = edit.remove(load(home), "cloudflare", dry_run=True)
    assert tree(home) == before
    assert [c.action for c in result.changes] == ["write", "write", *["unlink"] * 4, "delete"]

    edit.remove(load(home), "cloudflare")
    assert manifest_text(home) == edit.cut_source(text, 1)


def test_remove_a_git_source(home: Path, tmp_path: Path) -> None:
    up = upstream(tmp_path / "up", "x")
    other = upstream(tmp_path / "other", "y")
    run_add(load(home, ""), url(up))
    run_add(load(home), url(other))
    cfg = load(home)
    checkout = cfg.paths.sources_dir / "up"
    assert checkout.is_dir()

    result = edit.remove(cfg, "up", now=WHEN)
    assert result.problems == []
    assert [c.action for c in result.changes] == ["write", "write", "unlink", "unlink", "delete"]
    assert [s["name"] for s in tomllib.loads(manifest_text(home))["source"]] == ["other"]
    assert list(config.load_lock(cfg.paths)) == ["other"]
    assert not checkout.exists()
    assert not (home / ".claude" / "skills" / "x").is_symlink()
    assert (home / ".claude" / "skills" / "y").is_symlink()
    assert deploy.load_record(cfg.paths).links.keys() == {
        str(home / ".claude" / "skills" / "y"),
        str(home / ".agents" / "skills" / "y"),
    }


def test_remove_keeps_a_checkout_with_local_changes(home: Path, tmp_path: Path) -> None:
    up = upstream(tmp_path / "up", "x")
    run_add(load(home, ""), url(up))
    cfg = load(home)
    checkout = cfg.paths.sources_dir / "up"
    write(checkout / "skills" / "x" / "SKILL.md", "edited")
    result = edit.remove(cfg, "up", now=WHEN)
    assert [(p.kind, p.source) for p in result.problems] == [("source", "up")]
    assert "has local changes, so it is left where it is" in result.problems[0].message
    assert checkout.is_dir()
    assert "source" not in tomllib.loads(manifest_text(home))


def test_remove_a_name_only_the_lockfile_has(home: Path, tmp_path: Path) -> None:
    up = upstream(tmp_path / "up", "x")
    run_add(load(home, ""), url(up))
    cfg = load(home, "# commented out:\n# [[source]]\n")
    result = edit.remove(cfg, "up", now=WHEN)
    assert [c.action for c in result.changes] == ["write", "unlink", "unlink", "delete"]
    assert manifest_text(home) == "# commented out:\n# [[source]]\n"
    assert config.load_lock(cfg.paths) == {}
    assert not (cfg.paths.sources_dir / "up").exists()

    with pytest.raises(UsageError, match=r"no source named 'up' in ~/\.config/tack/tack\.toml"):
        edit.remove(cfg, "up")


def clones(cfg: Config, tmp_path: Path, source: str, *names: str) -> dict[str, Path]:
    """A clone of one remote for each of `source`'s plugins `names`."""
    r = repo(tmp_path / f"{source}-plugins", {"README.md": "r\n"})
    where = InRepository(url(r), None, git(r, "rev-parse", "HEAD").strip())
    out = {}
    for name in names:
        clone = sources.Clone.of(cfg.paths, source, name, where)
        sources.sync_clone(clone)
        out[name] = clone.path
    return out


def deleted(result: Result) -> list[Path | None]:
    return [c.path for c in result.changes if c.action == "delete"]


def test_remove_keeps_a_clone_with_local_changes(home: Path, tmp_path: Path) -> None:
    up = upstream(tmp_path / "up", "x")
    run_add(load(home, ""), url(up))
    cfg = load(home)
    made = clones(cfg, tmp_path, "up", "a", "b")
    write(made["b"] / "README.md", "edited\n")
    result = edit.remove(cfg, "up", now=WHEN)
    assert deleted(result) == [cfg.paths.sources_dir / "up", made["a"]]
    assert [(p.kind, p.source, p.path) for p in result.problems] == [("source", "up", made["b"])]
    assert "has local changes, so it is left where it is" in result.problems[0].message
    assert not made["a"].exists()
    assert made["b"].is_dir()  # and so its source's directory of clones


def test_remove_deletes_clean_clones_and_their_directory(home: Path, tmp_path: Path) -> None:
    """A `path` source's clones too: its own directory is never touched."""
    skill(home / "mine" / "skills", "s")
    run_add(load(home, ""), home / "mine")
    cfg = load(home)
    made = clones(cfg, tmp_path, "mine", "a", "b")
    before = tree(home)
    result = edit.remove(cfg, "mine", dry_run=True)
    assert tree(home) == before
    assert deleted(result) == [made["a"], made["b"]]

    result = edit.remove(load(home), "mine", now=WHEN)
    assert result.problems == []
    assert deleted(result) == [made["a"], made["b"]]
    assert not (cfg.paths.clones_dir / "mine").exists()
    assert (home / "mine" / "skills" / "s" / "SKILL.md").is_file()


def test_a_dry_run_leaves_an_empty_directory_of_clones(home: Path) -> None:
    skill(home / "mine" / "skills", "s")
    run_add(load(home, ""), home / "mine")
    cfg = load(home)
    (cfg.paths.clones_dir / "mine").mkdir(parents=True)
    edit.remove(cfg, "mine", dry_run=True)
    assert (cfg.paths.clones_dir / "mine").is_dir()
    edit.remove(cfg, "mine", now=WHEN)
    assert not (cfg.paths.clones_dir / "mine").exists()


def test_remove_a_name_only_the_lockfile_has_deletes_its_clones(home: Path, tmp_path: Path) -> None:
    up = upstream(tmp_path / "up", "x")
    run_add(load(home, ""), url(up))
    cfg = load(home, "# commented out\n")
    made = clones(cfg, tmp_path, "up", "a")
    result = edit.remove(cfg, "up", now=WHEN)
    assert result.problems == []
    assert deleted(result) == [cfg.paths.sources_dir / "up", made["a"]]
    assert not (cfg.paths.clones_dir / "up").exists()


# --- settings ---------------------------------------------------------------------

SETTINGS = """\
# My skills.
after_save = "chezmoi re-add {path}"

[projects]
roots = ["~/Code"]
owners = [
  "me",
  "you",
]

# Built-in harnesses need no table.
[harness.claude-code]
ignore = ["codebase-memory"]   # owned by its installer

# Mine.
[[source]]
name = "mine"
path = "~/mine"

[[source]]
name = "up"
git = "https://example.com/up.git"
"""


def _set(changes: dict[edit.Key, object], text: str = SETTINGS) -> str:
    new = edit.set_values(text, changes)
    assert new is not None
    expected = tomllib.loads(text)
    for key, value in changes.items():
        edit._put(expected, key, value)
    assert tomllib.loads(new) == expected
    return new


def test_set_replaces_a_value_in_place() -> None:
    new = _set({("projects", "owners"): ["me"], ("after_save",): "true"})
    assert new == SETTINGS.replace('"chezmoi re-add {path}"', '"true"').replace(
        'owners = [\n  "me",\n  "you",\n]', 'owners = ["me"]'
    )


def test_set_keeps_a_comment_on_the_same_line() -> None:
    new = _set({("harness", "claude-code", "ignore"): ["a", "b"]})
    assert 'ignore = ["a", "b"]   # owned by its installer\n' in new


def test_set_adds_a_key_after_the_last_in_its_table() -> None:
    new = _set({("projects", "exclude"): ["~/Code/old"], ("source", 1, "ref"): "main"})
    assert 'owners = [\n  "me",\n  "you",\n]\nexclude = ["~/Code/old"]\n\n# Built-in' in new
    assert new.endswith('git = "https://example.com/up.git"\nref = "main"\n')


def test_set_removes_a_key() -> None:
    new = _set({("after_save",): None, ("projects", "owners"): None})
    assert new == SETTINGS.replace('after_save = "chezmoi re-add {path}"\n', "").replace(
        'owners = [\n  "me",\n  "you",\n]\n', ""
    )


def test_set_adds_a_table_before_the_sources() -> None:
    new = _set({("tui", "group_by_source"): False, ("harness", "codex", "ignore"): ["x"]})
    tables = '\n[tui]\ngroup_by_source = false\n\n[harness.codex]\nignore = ["x"]\n\n# Mine.\n'
    assert tables in new


def test_set_top_level_keys_go_above_the_first_table() -> None:
    text = "# Header.\n\n# Projects.\n[projects]\nroots = []\n"
    assert _set({("after_save",): "x"}, text) == (
        '# Header.\n\nafter_save = "x"\n\n# Projects.\n[projects]\nroots = []\n'
    )
    assert _set({("after_save",): "x"}, "") == 'after_save = "x"\n'
    assert _set({("tui", "group_by_source"): False}, "") == "[tui]\ngroup_by_source = false\n"


def test_set_refuses_what_it_cant_edit_as_text(home: Path) -> None:
    assert edit.set_values("", {("source", 0, "ref"): "main"}) is None
    cfg = load(home, "projects.roots = ['~/a']\n")  # a dotted key, not a [projects] table
    with pytest.raises(UsageError, match="edit it by hand"):
        edit.settings(cfg, {("projects", "roots"): ["~/b"]})


def test_settings_writes_with_a_diff_and_runs_after_save(home: Path) -> None:
    cfg = load(home, SETTINGS.replace("chezmoi re-add {path}", "touch {path}.saved"))
    file = home / ".config" / "tack" / "tack.toml"
    before = file.read_text()
    dry = edit.settings(cfg, {("tui", "group_by_source"): False}, dry_run=True)
    assert file.read_text() == before
    (change,) = dry.changes
    assert change.diff is not None
    assert "+[tui]\n+group_by_source = false\n" in change.diff
    result = edit.settings(cfg, {("tui", "group_by_source"): False})
    assert not result.problems
    assert not config.load().tui.group_by_source
    assert (file.parent / "tack.toml.saved").exists()
    assert edit.settings(config.load(), {("tui", "group_by_source"): False}).changes == []


def test_settings_refuses_an_invalid_manifest(home: Path) -> None:
    cfg = load(home, SETTINGS)
    with pytest.raises(ConfigError, match="autopush"):
        edit.settings(cfg, {("source", 0, "autopush"): True})


# --- edits that start from the file as it is (design.md *Writing the manifest*) -------

THEME = '[tui]\ntheme = "light"  # picked meanwhile\n'


@pytest.fixture(params=["created", "changed"])
def stale(request: pytest.FixtureRequest, home: Path) -> Config:
    """A Config loaded before the manifest was created, or changed."""
    if request.param == "created":
        cfg = load(home)
        load(home, THEME)
    else:
        cfg = load(home, "# mine\n")
        load(home, "# mine\n" + THEME)
    return cfg


def kept(home: Path) -> Config:
    assert THEME in manifest_text(home)
    return config.load()


def test_settings_keep_a_change_since_the_config_was_loaded(home: Path, stale: Config) -> None:
    edit.settings(stale, {("tui", "group_by_source"): False})
    assert not kept(home).tui.group_by_source


def test_add_keeps_a_change_since_the_config_was_loaded(home: Path, stale: Config) -> None:
    skill(home / "mine" / "skills", "a")
    run_add(stale, home / "mine")
    assert [s.name for s in kept(home).sources] == ["mine"]


def test_add_shipped_keeps_a_change_since_the_config_was_loaded(home: Path, stale: Config) -> None:
    edit.add_shipped(stale, now=WHEN)
    assert [s.name for s in kept(home).sources] == ["tack"]


def slow_clone(home: Path, monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    """Have the manifest become `text` while `add` clones."""
    clone = sources.sync_git

    def slow(*args: Any, **kwargs: Any) -> Any:
        monkeypatch.setattr(sources, "sync_git", clone)  # the sync that follows calls it too
        out = clone(*args, **kwargs)
        write(manifest_file(home), text)
        return out

    monkeypatch.setattr(sources, "sync_git", slow)


@pytest.mark.parametrize("before", [None, "# mine\n"])
def test_add_keeps_a_change_made_while_it_clones(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, before: str | None
) -> None:
    cfg = load(home, before)
    slow_clone(home, monkeypatch, (before or "") + THEME)
    run_add(cfg, url(upstream(tmp_path / "up", "x")))
    assert [s.name for s in kept(home).sources] == ["up"]
    assert (home / ".claude" / "skills" / "x").is_symlink()


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ('[[source]]\nname = "up"\npath = "~/other"\n', "already a source named 'up'"),
        ("[tui\n", "tack.toml"),
    ],
)
def test_add_refused_after_cloning_leaves_no_clone(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str, why: str
) -> None:
    """The manifest got a source of that name, or was broken, while `add` cloned."""
    cfg = load(home)
    slow_clone(home, monkeypatch, text)
    with pytest.raises((UsageError, ConfigError), match=why):
        run_add(cfg, url(upstream(tmp_path / "up", "x")))
    assert manifest_text(home) == text
    assert not (cfg.paths.sources_dir / "up").exists()


@pytest.mark.parametrize("shipped", [False, True])
def test_adding_keeps_a_change_made_while_it_checks_the_source(
    home: Path, monkeypatch: pytest.MonkeyPatch, shipped: bool
) -> None:
    skill(home / "mine" / "skills", "a")
    cfg = load(home)
    check = edit._refusals

    def slow(*args: Any, **kwargs: Any) -> list[str]:
        write(manifest_file(home), THEME)
        return check(*args, **kwargs)

    monkeypatch.setattr(edit, "_refusals", slow)
    edit.add_shipped(cfg, now=WHEN) if shipped else run_add(cfg, home / "mine")
    assert len(kept(home).sources) == 1


ONE, TWO = (f'[[source]]\nname = "{n}"\npath = "~/{n}"\n' for n in ("one", "two"))


@pytest.mark.parametrize("before", [None, TWO, TWO + "\n" + ONE])
def test_remove_keeps_a_change_since_the_config_was_loaded(home: Path, before: str | None) -> None:
    """The source is found by its name, wherever it is by now."""
    for name in ("one", "two"):
        skill(home / name / "skills", name)
    cfg = load(home, before)
    load(home, THEME + "\n" + ONE + "\n" + TWO)
    result = edit.remove(cfg, "two", now=WHEN)
    assert result.problems == []
    assert [s.name for s in kept(home).sources] == ["one"]
    assert (home / ".claude" / "skills" / "one").is_symlink()


def test_settings_follow_a_source_that_moved(home: Path) -> None:
    cfg = load(home, ONE + "\n" + TWO)
    load(home, THEME + "\n" + TWO)
    edit.settings(cfg, {("source", 1, "subdir"): "s"})
    (two,) = kept(home).sources
    assert (two.name, two.subdir) == ("two", "s")
    with pytest.raises(UsageError, match="no source named 'one' any more"):
        edit.settings(cfg, {("source", 0, "subdir"): "s"})


@pytest.mark.parametrize("text", ["[tui\n", "tui = 1\n"])
def test_an_edit_reports_a_manifest_broken_since(home: Path, text: str) -> None:
    skill(home / "mine" / "skills", "a")
    cfg = load(home, ONE)
    write(manifest_file(home), text)
    for run in (
        lambda: edit.settings(cfg, {("tui", "theme"): "light"}),
        lambda: run_add(cfg, home / "mine"),
        lambda: edit.add_shipped(cfg),
        lambda: edit.remove(cfg, "one"),
    ):
        with pytest.raises(ConfigError, match=r"tack\.toml"):
            run()
    assert manifest_text(home) == text


def test_removing_a_key_whose_table_is_not_there_changes_nothing(home: Path) -> None:
    cfg = load(home, 'after_save = "touch {path}.saved"\n')
    assert edit.settings(cfg, {("tui", "theme"): None}).changes == []
    assert not manifest_file(home).with_name("tack.toml.saved").exists()
