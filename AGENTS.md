# Working on tack

Instructions for coding agents. Claude Code reads this through `CLAUDE.md`'s
`@AGENTS.md` import.

[docs/design.md](docs/design.md) holds tack's contracts and the reasons behind
them, and is the source of truth: read it before any change, and change it
first when a contract changes. Features are planned as projects through the
[relay workflow](#relay-workflow). Don't write implementation code for a
project until the maintainer has approved its design and it is active.

Checks, all of which must pass: `uv run pytest`, `uv run ruff check .`,
`uv run ruff format --check .`, `uv run ty check`. Tests build everything in a
temporary directory with a scratch `HOME` (see `tests/conftest.py`); never
let one touch the real home directory. They run in up to four processes;
`-n0` runs in one, for a test or two. CI runs the checks on pull requests that
aren't drafts, on Linux with Python 3.11
and 3.14 (macOS is checked by local runs); change the matrix in
`[repokit.ci]` in `.agents/repokit.toml`, and keep it small: a job needs a
reason there.

Keep `README.md` and `src/tack/plugin/skills/tack/SKILL.md` in step with any behavior change,
in the same pull request. To write, check or update `README.md`, use repokit's
readme skill (`repokit:readme`).

tack is meant to be publishable: nothing in it may assume the maintainer's
setup (a dotfiles tool, a home-directory path, a particular agent beyond the
built-in harness defaults).

## Roadmap: GitHub Issues

Ideas, bugs, and follow-ups are issues on `chocs-cat/tack`. Check the issue
list (`gh issue list`) before starting work, and keep it current:

- **File ideas as issues, don't just mention them.** When you or the user
  come up with a feature, a follow-up, a bug, or a loose end you won't handle
  now, create an issue without asking first. Unplanned thoughts get the
  `idea` label; add an area label (`cli`, `tui`, `doctor`, `sources`,
  `config`, `release`, `documentation`) and a type label (`bug`,
  `enhancement`, `question`) where one fits.
- **The repo is public, and so are its issues.** Write them for any reader:
  no private paths, hostnames, or personal details.
- Before starting work, look for an existing issue and reference it. Close
  issues from the pull request that resolves them (`Fixes #12` in its body).
- Comment on an issue when you learn something that matters to whoever picks
  it up next.

## Releases

Releases are automated with release-please, from Conventional Commits;
[CONTRIBUTING.md](CONTRIBUTING.md) has the process and the one-time setup. To
cut one, use repokit's release skill (`repokit:release`): it reviews the
release pull request against its commits, merges it on the maintainer's
go-ahead, and verifies what that publishes.

- **Conventional Commits** for commit messages and pull request titles (CI
  checks titles): `feat:`, `fix:`, `perf:`, `docs:`, `refactor:`, `test:`,
  `ci:`, `build:`, `chore:`, with a scope where useful (`fix(tui): …`). The type decides the version bump and the changelog entry,
  so choose it for the user-visible effect: `feat` → minor, `fix` and `perf`
  → patch, `feat!` or a `BREAKING CHANGE:` footer → major (minor while below
  1.0). The other types release nothing on their own.
- Don't edit versions or `CHANGELOG.md`; release-please owns them. It keeps a
  release pull request open, and merging it tags `vX.Y.Z`, creates the GitHub
  release, publishes to PyPI and updates the Homebrew tap. That merge is the
  maintainer's call.
- To force a version, add a `Release-As: X.Y.Z` footer to a commit. Never move
  or delete a pushed release tag. A bad release is fixed forward.

## Relay workflow

Work in this repository is built by fresh agent sessions that hand it to one
another through local process files and pull requests, using the relay
plugin's skills (`/relay:<skill>` in Claude Code, `$relay:<skill>` in Codex):

- `relay:go` runs whichever step comes next, as the status file's *Next*
  block records it. Start every fresh session with it.
- `relay:project` shapes an idea into settled design and an ordered delivery
  plan, makes design changes, and closes the project when its work is
  accepted.
- `relay:quick` makes a small change in one session: builds it, opens the pull
  request, and merges it once CI is green, or hands it to `relay:review` when
  it is risky (see *Risky changes*).
- `relay:plan` cuts the next chunk brief from the active project, or from an
  already-designed fix too big for one session.
- `relay:execute` builds the chunk in flight unit by unit on its own branch
  and draft pull request, then hands it back for review.
- `relay:review` reviews the chunk in flight, records the review, and either
  sends it back for rework or merges it.

Releases are not cut by the relay: the tool the *Releases* section names
cuts them. relay tells the release system from the repository: a
`release-please-config.json` at the root means release-please; otherwise a
*Releases* section means hand-cut releases from the changelog; otherwise
none. When something is releasable and no chunk is in flight, `relay:go`
offers a release and, on a yes, follows the *Releases* section.

When AGENTS.md has a *Roadmap: GitHub Issues* section, relay follows it, and
issues are on: ideas, bugs, and follow-ups are issues. Follow-ups are
collected at each hand-off and filed once the maintainer picks which, related
ones grouped into one. The design and delivery plan for anything bigger than
one chunk live in a project file, and each chunk in its brief, both linking
the issues they come from; a project, fix, or maintenance chunk may start from
an issue, and the pull request that finishes it closes it. Without that
section, follow-ups live in the status file. Project files and briefs are not
in the repository, so an issue comment summarizes a plan rather than linking
it.

When AGENTS.md has a *Workflow* section, its branch and pull request rules
apply to relay's work as written. Either way, a chunk, a `relay:quick` change,
and a planning change (doc fixes, decision-log entries) are each one change,
on its own branch (`chunk/<id>`, `quick/<slug>`, `plan/<slug>`) and pull
request into the integration branch.
Pull requests squash-merge, so the pull request title becomes the one commit
that reaches the integration branch, and it follows the repository's
commit-message rules (Conventional Commits, where the *Releases* section asks
for them). Unit commits on a chunk branch are exempt from those rules: they
keep relay titles (`P0002-C03-a: …`) and never reach the integration branch
on their own.

Code reaches the integration branch only through a chunk or quick pull
request, so every change gets tests and a CI run. The status file is the handoff between
sessions: run each step in a fresh session. Every step ends with a few plain
lines for the maintainer (what changed, what is worth trying, what is next),
and questions to the maintainer are about outcomes, not internals.

The process files (status, chunk briefs, projects, and the two checklists)
live in `.relay/`, which git ignores: they are never committed, and there is
one copy whatever branch is checked out. A session in a linked worktree uses
the main working tree's `.relay/`. Never run `git clean -x` or `-X`: it
deletes them, and nothing else holds a copy. A chunk's remote record is its
pull request, whose body carries the executor's report and whose comments
carry the review. Tracked files (code, docs, the decision log, the changelog,
pull request titles) cite authority sections, decision IDs, issues, and pull
requests, never a chunk ID, a review finding, or a checklist entry.

Design docs hold contracts (what other code, stored data, and users rely on)
and the choices that had real trade-offs, not specs: wording, layout, and
internal structure are the executor's to decide and report in the pull
request, and the code and its tests are their record. Tests sit at the
boundaries (operations, output contracts, a few end-to-end flows), never
sleep for a fixed time, and keep the gate within its budget.

When code and an authority doc disagree, one of them is wrong: fix it and say
which. A decided entry in the decision log is not re-litigated. An entry is
only a choice with real alternatives that the maintainer ruled on; cite it at
the code site and in the doc that carries the rule.

### Settings

- **Integration branch:** `master`. Chunk and planning pull requests
  squash-merge here.
- **Release branch:** same as the integration branch.
- **Gate:** the command AGENTS.md's *Commands* section gives for running
  every check, until it has one: `uv run pytest && uv run ruff check . && uv
  run ruff format --check . && uv run ty check`, which runs the tests, the
  linter, the format check and the type checker. It passes once on the
  finished change, before its pull request is marked ready, or before the push
  when it opens ready (`relay:quick`, a rework). It isn't run for a change to
  docs or instructions only.
- **Unit checks:** what passes before every other unit commit, in place of the
  gate: the tests of the modules the unit touches and of what calls them, and
  the three other commands. The commit's last line says so (`unit checks:
  green`), and the last unit's gives the gate's line. After the gate has
  passed, a fix to the tests alone needs only those tests and the linters.
- **Gate budget:** 11 minutes. A change that pushes the gate past it makes its
  tests cheaper first.
- **Risky changes:** stored data, job handling, anything that could interrupt
  or lose work in progress, security, and release machinery, plus deleting,
  moving or overwriting a user's files (`sync`, `--adopt`, `remove`,
  `fix`), auto-commit and push, and the agent commands that install,
  uninstall or register plugins. A `relay:quick` that touches one goes to
  `relay:review` instead of merging itself.
- **Authority:** `docs/design.md`; its contents list gives the reading order.
  `README.md` and `src/tack/plugin/skills/tack/SKILL.md` describe what it specifies and follow
  it.
- **Status:** `.relay/status.md` (local)
- **Chunks:** `.relay/chunks/<ID>.md` (local)
- **Decision log:** `docs/decisions.md`, entries cited as `(DEC-n)`
- **Review checklist:** `.relay/review-checklist.md` (local)
- **Brief checklist:** `.relay/brief-checklist.md` (local)
- **Projects:** `.relay/projects/` (local; `index.md`, `template.md`, one
  `P####-slug.md` per project)
- **Tools:** `tools/`, review aids run by hand, outside the gate and the build:
  `agent_facts.py` checks design.md's plugin *Harness facts* against the real
  `claude` and `codex` in a scratch `HOME`.
- **Review extras:**
  - No test reaches the real home directory: everything builds under the
    temporary directory and scratch `HOME` of `tests/conftest.py`.
  - Nothing assumes the maintainer's setup: no dotfiles tool, home-directory
    path, or agent beyond the built-in harness defaults.
  - A change to a command, flag, `--json` shape, or manifest field updates
    `README.md` and `src/tack/plugin/skills/tack/SKILL.md` in the same chunk.
  - A new or changed assumption about how a built-in agent behaves is
    recorded in design.md's *Harness facts tack relies on*, with the versions
    it was verified against.
- **Environment:** none; `uv run` syncs the environment from `uv.lock`.
- **Repository settings:** relay needs squash merges and force-push blocked
  on `chunk/**` (a ruleset enforces it). Keep them when changing the
  repository's settings. Never force-push a chunk branch, whether or not
  GitHub enforces it.
