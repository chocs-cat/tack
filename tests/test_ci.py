"""The `CI passed` and `changes` scripts from `.github/workflows/ci.yml`, run as
GitHub runs them: `bash --noprofile --norc -eo pipefail` (#84)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

WORKFLOW = Path(__file__).parent.parent / ".github" / "workflows" / "ci.yml"
CHECKS = ("lint", "test", "package")


def _jq_dir() -> str | None:
    """The first PATH directory whose jq runs without a home: a version
    manager's shim needs the real one, which no test may hand it."""
    for directory in os.environ["PATH"].split(os.pathsep):
        jq = shutil.which("jq", path=directory)
        if jq and subprocess.run([jq, "--version"], env={}, capture_output=True).returncode == 0:
            return directory
    return None


JQ_DIR = _jq_dir()

# GitHub's runners have jq, so CI can't skip these; there a missing jq fails.
pytestmark = pytest.mark.skipif(
    JQ_DIR is None and "CI" not in os.environ, reason="the scripts need jq"
)


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _job(name: str) -> list[str]:
    """The lines of the job with that name, from its `name:` line to the next
    job or the end of the file."""
    lines = WORKFLOW.read_text().splitlines()
    names = (f"name: {name}", f"|| '{name}' }}}}")  # the second, but for drafts
    start = next((i for i, line in enumerate(lines) if line.strip().endswith(names)), None)
    assert start is not None, f"no job named `{name}`"
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].strip() and _indent(lines[i]) <= 2),
        len(lines),
    )
    return lines[start:end]


def _script(name: str) -> str:
    """The job's `run: |` block, dedented."""
    job = _job(name)
    at = next((i for i, line in enumerate(job) if line.strip() == "run: |"), None)
    assert at is not None, f"the `{name}` job has no `run: |` block"
    depth = _indent(job[at])
    block = []
    for line in job[at + 1 :]:
        if line.strip() and _indent(line) <= depth:
            break
        block.append(line)
    script = textwrap.dedent("\n".join(block)).strip()
    assert script
    return script + "\n"


def _run(code: str | None, **results: str) -> int:
    """The script's exit status for `needs` holding these results, the rest
    successes. `code` is the `changes` job's output, None when that job failed
    and left none. Only a quiet 0 or 1 is jq's verdict: anything else is the
    script breaking, which must not count as the gate failing as it should."""
    outputs = {} if code is None else {"code": code}
    needs = {"changes": {"result": "success", "outputs": outputs}}
    needs |= {name: {"result": results.get(name, "success"), "outputs": {}} for name in CHECKS}
    done = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", _script("CI passed")],
        env={"PATH": f"{JQ_DIR}{os.pathsep}{os.environ['PATH']}", "NEEDS": json.dumps(needs)},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    assert not done.stderr
    assert done.returncode in (0, 1)
    return done.returncode


def test_passes_when_every_check_succeeded() -> None:
    assert _run("true") == 0


def test_passes_when_a_docs_only_change_skipped_every_check() -> None:
    assert _run("false", lint="skipped", test="skipped", package="skipped") == 0


@pytest.mark.parametrize("check", CHECKS)
@pytest.mark.parametrize("result", ["failure", "cancelled"])
def test_fails_when_a_check_did_not_succeed(check: str, result: str) -> None:
    assert _run("true", **{check: result}) != 0


@pytest.mark.parametrize("check", CHECKS)
@pytest.mark.parametrize("code", ["true", None])
def test_fails_when_a_check_was_skipped_on_a_code_change(check: str, code: str | None) -> None:
    """`changes` has no output when it failed: the checks still had to run."""
    assert _run(code, **{check: "skipped"}) != 0


@pytest.mark.parametrize("check", CHECKS)
def test_fails_when_a_check_failed_on_a_docs_only_change(check: str) -> None:
    assert _run("false", **{check: "failure"}) != 0


def test_the_script_reads_the_results_the_workflow_passes() -> None:
    job = _job("CI passed")
    needs = next(line for line in job if line.strip().startswith("needs:"))
    assert {n.strip() for n in needs.split("[", 1)[1].rstrip("] ").split(",")} == {
        "changes",
        "lint",
        "test",
        "package",
    }
    env = dict(re.findall(r"^\s+([A-Z]+): \$\{\{ (.+?) \}\}$", "\n".join(job), re.M))
    assert env == {"NEEDS": "toJSON(needs)"}


def test_a_draft_runs_no_check_and_never_reports_ci_passed() -> None:
    """A skipped job reports success, so the required check must be missing instead."""
    draft = "github.event.pull_request.draft"
    for name in ("changes", "lint (ruff, ty)", "package"):
        (condition,) = [line for line in _job(name) if line.startswith("    if:")]
        assert f"!{draft}" in condition
    (test,) = [line for line in _job("test (${{ matrix.os }}, py${{ matrix.python }})")
               if line.startswith("    if:")]  # fmt: skip
    assert f"!{draft}" in test
    assert _job("CI passed")[0].strip().startswith(f"name: ${{{{ {draft} && '")
    assert "ready_for_review" in WORKFLOW.read_text()


# --- which changes skip the checks ---------------------------------------------------

# A stand-in `gh api <path> … --jq <filter>`: filters $REPLY when asked for $EXPECT.
GH = """#!/bin/bash
[ "$2" = "$EXPECT" ] || exit 1
while [ "$1" != --jq ]; do shift; done
jq -r "$2" <<<"$REPLY"
"""


def _code(tmp_path: Path, event: str, *files: str | dict[str, str], status: str = "ahead") -> str:
    """What `changes` decides for a pull request or push changing these files."""
    gh = tmp_path / "gh"
    gh.write_text(GH)
    gh.chmod(0o755)
    listed = [f if isinstance(f, dict) else {"filename": f} for f in files]
    pr = event == "pull_request"
    skip = re.search(r"^ +SKIP: '(.+)'$", "\n".join(_job("changes")), re.M)
    assert skip
    output = tmp_path / "output"
    subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", _script("changes")],
        env={
            "PATH": os.pathsep.join([str(tmp_path), str(JQ_DIR), os.environ["PATH"]]),
            "GITHUB_REPOSITORY": "o/r",
            "GITHUB_SHA": "new",
            "GITHUB_OUTPUT": str(output),
            "BEFORE": "" if pr else "old",
            "PR": "7" if pr else "",
            "SKIP": skip.group(1),
            "EXPECT": "repos/o/r/pulls/7/files" if pr else "repos/o/r/compare/old...new",
            "REPLY": json.dumps(listed if pr else {"status": status, "files": listed}),
        },
        stdin=subprocess.DEVNULL,
        check=True,
    )
    return output.read_text().strip()


EVENTS = pytest.mark.parametrize("event", ["pull_request", "push"])


@EVENTS
def test_a_docs_only_change_skips_the_checks(tmp_path: Path, event: str) -> None:
    docs = (
        "docs/design.md",
        "docs/new/guide.md",
        "README.md",
        "AGENTS.md",
        "LICENSE",
        ".agents/relay.toml",
    )
    assert _code(tmp_path, event, *docs) == "code=false"


@EVENTS
@pytest.mark.parametrize(
    "path",
    [
        "src/tack/cli.py",
        "src/tack/plugin/skills/tack/SKILL.md",
        ".github/workflows/ci.yml",
        "uv.lock",
    ],
)
def test_any_other_file_runs_the_checks(tmp_path: Path, event: str, path: str) -> None:
    assert _code(tmp_path, event, "docs/design.md", path) == "code=true"


@EVENTS
def test_moving_code_into_docs_runs_the_checks(tmp_path: Path, event: str) -> None:
    moved = {"filename": "docs/x.md", "previous_filename": "src/tack/x.py"}
    assert _code(tmp_path, event, moved) == "code=true"


def test_a_push_too_long_to_list_runs_the_checks(tmp_path: Path) -> None:
    assert _code(tmp_path, "push", *(f"docs/{n}.md" for n in range(300))) == "code=true"


def test_a_push_that_is_not_ahead_of_the_last_runs_the_checks(tmp_path: Path) -> None:
    """A force push's comparison doesn't list what the branch lost."""
    assert _code(tmp_path, "push", "docs/design.md", status="diverged") == "code=true"
