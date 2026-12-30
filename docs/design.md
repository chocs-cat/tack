# tack — design

What other code, stored data and users rely on in tack, and the reasons behind
it. The code and its tests record the rest: wording, layout and internal
structure. Choices that had real alternatives are in
[decisions.md](decisions.md), cited as `(DEC-n)`; what isn't decided yet is in
[Open questions](#open-questions).

## Contents

1. [What tack is](#what-tack-is)
2. [Principles](#principles)
3. [Concepts](#concepts)
4. [Files and locations](#files-and-locations)
5. [The manifest: `tack.toml`](#the-manifest-tacktoml)
6. [The lockfile: `tack.lock`](#the-lockfile-tacklock)
7. [Commands](#commands)
8. [Ownership and conflicts](#ownership-and-conflicts)
9. [Plugins](#plugins)
10. [tack's own plugin](#tacks-own-plugin)
11. [Auto-commit](#auto-commit)
12. [`doctor` checks](#doctor-checks)
13. [Fixing a project](#fixing-a-project)
14. [The TUI](#the-tui)
15. [Upgrading tack](#upgrading-tack)
16. [Releasing](#releasing)
17. [Harness facts tack relies on](#harness-facts-tack-relies-on)
18. [Implementation](#implementation)
19. [Open questions](#open-questions)

## What tack is

tack makes your coding agents interchangeable: whether you start Claude Code,
Codex or Antigravity, you get the same skills, plugins, instructions and
hooks, globally and in your projects.

It works at two scopes, and each has its own rule (DEC-37):

| | **Global** (the user level) | **Projects** |
|---|---|---|
| Covers | What your agents have everywhere | What a repository gives any agent that opens it |
| Decided by | You, in `tack.toml` | The repository's own committed files |
| tack | **manages** it: installs, updates and removes | **checks** it, and fixes it when asked, never committing |
| Commands | `sync`, `status`, `outdated`, `update`, `add`, `remove`, `doctor` | `status`, `doctor`, `fix` |

- **Global.** Each skill comes from a *source* (a local checkout you edit, or a
  git repository pinned to a commit) and is linked into each agent's skills
  directory. [Plugins](#plugins) come from the same sources and are installed
  into every agent that takes them. Pinned sources show what changed upstream,
  with a diff, and move only when you say so. `doctor` checks what tack doesn't
  manage here: skills and plugins installed by hand, instructions and hooks.
- **Projects.** `doctor` reports what one agent sees and another doesn't, or
  what will drift, and `fix` changes the repository's files so they all see
  the same.

The two are equal halves of tack. The CLI's help, `status`, `doctor`, the TUI
and the README present them under these names, "Global" and "Projects", and
keep them apart.

### Non-goals

- **Not an installer for projects.** tack doesn't deploy skills or plugins from
  your sources into a repository, or track what one holds (DEC-37).
- **Not a dotfiles manager.** tack does not sync its own config between
  machines; whatever you use for dotfiles (or nothing) does.
- **Not an installer for other tools' integrations.** Skills, hooks, and
  instruction blocks written by another program's installer (an MCP server's
  `install` command, a terminal multiplexer's hook) stay that program's. tack
  lists them as ignored, never rewrites them.
- **Not a manager of global instructions.** How the user-level instruction
  files are kept (e.g. one agent-neutral `AGENTS.md` that the Claude file
  imports) is the user's; `doctor` only checks that the agents end up reading
  the same thing.
- **No MCP server management** in the first version (see
  [Open questions](#open-questions)), beyond the servers a deployed plugin
  carries.
- **Not a plugin translator.** tack installs the same plugin directory in
  every agent it targets; each agent loads the parts it supports.
- **No Windows support.** Deployment is symlinks.

## Principles

1. **Built for one setup, assumes none.** Developed against the maintainer's
   machine (macOS, Claude Code + Codex, dotfiles in chezmoi), but nothing in
   tack names chezmoi, hardcodes a path, or assumes a dotfiles tool. The
   supported agents are built-in defaults, not special cases.
2. **Every source is the same kind of thing.** Your own public skills repo, a
   private one, a vendor's collection: each is one manifest entry, deployed the
   same way. Adding a private skills repo later is one more entry.
3. **Nothing changes under you.** Git sources are pinned in a lockfile; an
   upstream change arrives only through `tack update`, after you have seen it.
   tack's own plugin is the exception: it follows the tack you run (DEC-34).
4. **tack only touches what it owns.** It never overwrites or deletes a path it
   did not create, and never edits a project repository on its own.
5. **One writer per file.** Where another program owns a file, tack stays out
   of it — the lesson from two-writer bugs where one tool silently reverts
   another's update.
6. **Scriptable first.** Every command takes `--json` and has stable exit
   codes; the TUI is a view over the same operations, never the only way to do
   something.
7. **It is obvious what is happening.** Every view, preview and result says
   which scope, and which project, it acts on. A problem is worded by its
   effect ("Codex can't see 2 skills"), not by an internal name, and comes with
   the command or key that fixes it, or what to do by hand. The TUI offers only
   the actions that apply.

## Concepts

| Term | Meaning |
|---|---|
| **Harness** | A coding agent tack deploys to. Built in: `claude-code`, `codex`, `antigravity`. Each has a user skills directory, a project skills directory, a user instructions file, and hook files. |
| **Source** | Where skills (and plugins) come from: a `path` (a local checkout, linked in place) or a `git` repository (cloned by tack, pinned to a commit). One more kind, the *shipped* source, is [tack's own plugin](#tacks-own-plugin). |
| **Skill** | A directory containing `SKILL.md`, found inside a source's skills directory (`skills/` by default). Its directory name is its name. |
| **Deployment** | A symlink `<harness skills dir>/<name> → <skill directory>`. |
| **Plugin** | A bundle an agent installs as one unit (skills, commands, agents, hooks, MCP servers…), listed in a source's *catalog*: its marketplace file. Its name is its catalog entry's name. |
| **tack's marketplace** | The local marketplace, named `tack`, that holds a copy of every selected plugin and is registered with Claude Code and Codex; a deployed plugin is installed from it as `<name>@tack`. Antigravity registers no marketplaces, and [installs from the copies](#plugins-in-antigravity). |
| **Manifest** | `tack.toml`: the sources and which of their skills (and plugins) go to which harnesses. Hand-edited or changed by `tack add`/`remove`/`config`. |
| **Lockfile** | `tack.lock`: the commit each git source is pinned to. Written only by tack. |
| **Global** | The user level: what each agent has whichever directory it starts in. |
| **Project** | A git repository whose own files tack checks: the one you are in, and those under the configured project roots. |

## Files and locations

tack follows the XDG base directory spec, with the usual fallbacks.

| What | Default | Override |
|---|---|---|
| Manifest | `$XDG_CONFIG_HOME/tack/tack.toml` (`~/.config/tack/tack.toml`) | `TACK_CONFIG` env or `--config` (a directory) |
| Lockfile | beside the manifest: `~/.config/tack/tack.lock` | follows the manifest |
| Git source checkouts | `$XDG_DATA_HOME/tack/sources/<source>/` (`~/.local/share/tack/…`) | `TACK_DATA` |
| tack's marketplace | `$XDG_DATA_HOME/tack/marketplace/` | `TACK_DATA` |
| Plugins from other repositories | `$XDG_DATA_HOME/tack/plugins/<source>/<plugin>/` | `TACK_DATA` |
| Ownership record | `$XDG_STATE_HOME/tack/state.json` (`~/.local/state/tack/…`) | `TACK_STATE` |
| When tack last offered its plugin, and last looked for a release and what it found | beside the ownership record | `TACK_STATE` |

Checkouts live under *data*, not *cache*: deployed links point into them, so
deleting them breaks skills. The same goes for tack's marketplace: Claude Code
loads plugins from it in place.

The manifest and lockfile are the two files meant to travel between machines
(and to be kept in dotfiles). Checkouts and the ownership record are
per-machine and rebuilt by `tack sync`.

## The manifest: `tack.toml`

```toml
# Run after tack changes this file or tack.lock. {path} is the changed file.
# Optional; how the change gets back into your dotfiles is up to you.
after_save = "chezmoi re-add {path}"

[projects]
roots = ["~/Code"]
exclude = ["~/Code/Archive", "~/Code/cruzainet"]
owners = ["johnfoland", "cruzainet", "chocs-cat"]   # repos cloned from anyone else aren't audited

# Built-in harnesses need no table; one appears only to change a setting.
[harness.claude-code]
ignore = ["codebase-memory"]   # owned by its installer; `synced` is ignored by default

[harness.codex]
ignore = ["codebase-memory"]

[[source]]
name = "mine"
path = "~/Code/skills"
autocommit = true              # see Auto-commit
autopush = true

[[source]]
name = "cloudflare"
git = "https://github.com/cloudflare/skills.git"
ref = "main"
skills = [
  "agents-sdk", "cloudflare", "cloudflare-email-service", "cloudflare-one",
  "cloudflare-one-migrations", "durable-objects", "sandbox-stable",
  "turnstile-spin", "web-perf", "workers-best-practices", "wrangler",
]

[[source]]
name = "vercel"
git = "https://github.com/vercel-labs/skills.git"
skills = ["find-skills"]

[[source]]
name = "corral"
git = "https://github.com/chocs-cat/corral.git"
ref = "master"
skills = ["corral"]

[[source]]
name = "claude-plugins-official"
git = "https://github.com/anthropics/claude-plugins-official.git"
skills = []
plugins = ["skill-creator"]
```

### Projects fields

| Field | Default | Meaning |
|---|---|---|
| `roots` | none | Directories searched for projects (see [`doctor` checks](#doctor-checks)). |
| `exclude` | none | Paths left out, with everything under them, even when `roots` lists them (DEC-42). |
| `owners` | none (every repo is yours) | Who your repositories belong to. A repository whose `origin` remote belongs to another owner is a *clone* of someone else's project, and `doctor` skips it. |

Paths expand `~`, and a relative path is relative to the manifest's directory.

### Source fields

| Field | Applies to | Default | Meaning |
|---|---|---|---|
| `name` | all | required | Identifier used in the lockfile, the checkout path, and commands. Unique. |
| `path` | path | — | A local directory, linked in place. Exactly one of `path`/`git`/`shipped`. `~` expands; a relative path is relative to the manifest's directory. |
| `git` | git | — | A clone URL. |
| `shipped` | shipped | — | `true`: the plugin this tack carries. Takes only `name` and `harnesses` beside it, and at most one source has it; see [tack's own plugin](#tacks-own-plugin). |
| `ref` | git | the remote's default branch | The branch or tag `update` follows. |
| `subdir` | all | `skills` | Where the skill directories are, relative to the source root. |
| `skills` | all | `"*"` | Which skills to deploy: `"*"`, or a list. A list entry is a name, or `{ name = "…", harnesses = ["claude-code"] }` to limit that skill. A source with `skills = []` needs no skills directory: it is missing (a `status` state, a `doctor` finding, a source `sync` holds) only when its root isn't there. |
| `plugins` | all | `[]` (none) | Which plugins in the source's catalog to deploy: `"*"`, or a list shaped like `skills`. See [Plugins](#plugins) (DEC-3). |
| `harnesses` | all | every [installed](#installed-agents) harness | Limit the whole source. A harness named here, or on a skill or plugin entry, is required even where it isn't installed (DEC-47). An empty list, here or on a skill or plugin entry, is a configuration error (DEC-31). |
| `autocommit` | path | `false` | Commit pending edits to this source's skills when tack runs. |
| `autopush` | path | `false` | Push auto-commits. Needs `autocommit`. |

### Harness fields

Built-in values shown; any can be overridden, and a new `[harness.<name>]`
table with all of them defines another agent.

| Field | `claude-code` | `codex` | `antigravity` |
|---|---|---|---|
| `skills_dir` | `~/.claude/skills` | `~/.agents/skills` | `~/.gemini/config/skills` |
| `project_skills_dir` | `.claude/skills` | `.agents/skills` | `.agents/skills` |
| `instructions` | `~/.claude/CLAUDE.md` | `~/.codex/AGENTS.md` | `["~/.gemini/AGENTS.md", "~/.gemini/GEMINI.md", "~/.gemini/config/AGENTS.md", "~/.gemini/config/GEMINI.md"]` |
| `project_instructions` | `CLAUDE.md` | `AGENTS.md` | `AGENTS.md` |
| `hooks` | `["~/.claude/settings.json"]` | `["~/.codex/hooks.json", "~/.codex/config.toml"]` | `["~/.gemini/config/hooks.json"]` |
| `project_hooks` | `[".claude/settings.json"]` | `[".codex/hooks.json", ".codex/config.toml"]` | `[".agents/hooks.json"]` |
| `imports` | `true` | `false` | `false` |
| `ignore` | `["synced"]` + any dot-entry | any dot-entry | any dot-entry |
| `ignore_marketplaces` | `["builtin", "inline", "skills-dir", "synced"]` | `["openai-bundled", "openai-curated-remote", "openai-primary-runtime"]` | none |

`instructions` lists every user instructions file the harness reads (a single
string is accepted): what the agent gets is all of them that exist.

`hooks` and `project_hooks` list every file the harness reads hooks from (a
single string is accepted); a `.json` file keeps them under a top-level
`hooks` key, a `.toml` file in `[[hooks.<Event>]]` tables. Antigravity's
`hooks.json` has a shape of its own (see
[Harness facts](#harness-facts-tack-relies-on)), which tack reads for the
built-in harness only. `imports` says whether the harness follows `@path`
imports in its instruction files. Antigravity doesn't, but its own include,
`@[label](path)`, counts as one there.

`ignore` names entries in `skills_dir` that belong to someone else: tack never
touches them and `doctor` does not report them as unmanaged. For a built-in
harness it adds to the built-in list rather than replacing it.

`ignore_marketplaces` names marketplaces whose plugins belong to the
agent itself or to someone else (the built-in ones are the agents' own:
claude.ai's synced plugins, Codex's bundled ones); `doctor` doesn't report
their plugins as unmanaged. It is a list of marketplace names, and adds to
the built-in list the same way. Only the built-in harnesses take plugins:
tack drives their own CLIs, and a harness defined in the manifest has none
it could drive (DEC-8), so `ignore_marketplaces` in its table is a
configuration error. So it is in `antigravity`'s, whose plugin list doesn't
say which marketplace a plugin came from.

### Installed agents

A built-in harness is **installed** when its CLI (`claude`, `codex`, `agy`) is
on `PATH` or the agent's own folder exists: `~/.claude`, `~/.codex`,
`~/.gemini/config`. A folder holding nothing but the harness's skills directory
doesn't count: tack makes that one itself where a harness is named. A harness
defined in the manifest always counts as installed. A source, skill or plugin
with no `harnesses` goes to every installed harness, so one manifest suits
machines with different agents, and an agent installed later gets everything at
the next `sync` (DEC-47).

A harness that isn't installed is **passed over** by everything that doesn't
name it: tack creates nothing there, `status` and the TUI give it no state, and
the global checks report nothing as missing there. What tack deployed there
earlier stays until it is deselected, and isn't reported as left over, so a
shorter `PATH` never uninstalls anything. Naming a harness in `harnesses`
requires it: what names it is deployed there and checked whether or not the
agent is installed. When there is no agent to deploy to, or none that takes the
plugins a source selects, `sync` says so in a note, naming the CLIs that are
missing; that is no problem.

### Skills Antigravity reads from Codex's directory

Antigravity reads `~/.agents/skills`, Codex's `skills_dir`, as well as its own.
tack links skills into its own all the same (DEC-48): they don't depend on
Codex being there, and a skill can go to Antigravity alone. A skill linked in
both loads once. The other way round, tack can't keep a skill that goes to
Codex and not to Antigravity out of Antigravity. `status` gives such a skill the
state `shared` in `antigravity`, where that agent is installed: visible there
though not selected for it. It isn't a problem to `sync` or in the TUI's
counts, and `doctor` reports it as `shared-skill`.

### TUI fields

`[tui]` holds the TUI's defaults; the CLI ignores it.

| Field | Default | Meaning |
|---|---|---|
| `group_by_source` | `true` | Whether the Skills & Plugins tab opens grouped by source (see [The TUI](#the-tui)). |
| `theme` | `"dark"` | The theme the TUI starts in, `"dark"` or `"light"`. The TUI saves the one you pick (DEC-46). |

### Plugin and upgrade fields

| Field | Default | Meaning |
|---|---|---|
| `[plugin] offer` | `true` | Whether tack offers [its own plugin](#tacks-own-plugin) when the manifest doesn't have it. |
| `[upgrade] check` | `true` | Whether tack looks for its own [new releases](#upgrading-tack) by itself. |

### Writing the manifest

tack edits `tack.toml` only through `add`/`remove`, `config set`/`unset`, the
TUI's Settings and its [theme](#the-tui), and the offer of
[its own plugin](#tacks-own-plugin) and the switch to it, and as text, so comments and layout survive: every line it
isn't changing stays as it was, and a removed source takes the comment lines
directly above it along.
A key that is absent and set to its default stays absent. Each edit starts
from the file as it is when it is written, one that didn't exist when tack
started included. The edit is kept only if the new text parses to the old manifest with exactly those changes;
otherwise tack writes nothing and asks for the change to be made by hand (exit
`2`). (A TOML round-trip library was the first plan, but tomlkit keeps a
table's leading comments in the table before it, so cutting a table moves its
neighbours' comments.)

A manifest or lockfile that is a symlink, as some dotfiles tools make them,
stays one: tack writes the file it points to. When a command has to write one
it can't, it says so and exits `2` before it clones, links or writes anything.
A dry run doesn't check.

After writing the manifest or the lockfile, tack runs `after_save` once per
file changed, with `{path}` replaced by the absolute path (shell-quoted; the
command runs under `sh -c`), and reports a failure without undoing the write.
A `--dry-run` writes nothing and runs nothing.

## The lockfile: `tack.lock`

TOML, written only by tack, one table per git source:

```toml
# Generated by tack. Do not edit; use `tack update`.
version = 1

[source.cloudflare]
git = "https://github.com/cloudflare/skills.git"
ref = "main"
commit = "4f1c…"             # full SHA
locked = 2026-09-27T12:00:00Z
```

- A git source with no lock entry is pinned on first `sync` to the current tip
  of its `ref`, and the lock is written. An entry has no `ref` when the source
  follows the remote's default branch.
- If the manifest's `git` or `ref` for a source no longer matches its lock
  entry, `sync` refuses that source until `tack update <source>` re-pins it.
- `sync` never drops an entry, so a source commented out and later restored
  comes back at the same pin; `tack remove` drops it.
- `path` sources are not locked: they are whatever is checked out. Nor is the
  shipped source, which is whatever the running tack carries.
- Plugins add no entries. A plugin inside a source is pinned with
  it, and one from another repository is pinned by the commit its catalog
  names at the source's pin (DEC-4).

A checkout is tack's, but `sync` still refuses to move one with local changes
(it reports them instead of discarding them). A checkout that has gone missing
is cloned again at its pin. One `sync` clones and then can't bring to its pin
is deleted again, Ctrl-C included: a clone with nothing checked out reads as
one with local changes, which every later `sync` would refuse. For the same
reason, a checkout that was already there goes back to the commit it was at
when moving it is cut short, by Ctrl-C or an error; untracked files in it that
tack didn't write stay.

## Commands

All commands take `--json` (machine-readable output, no prompts) and
`--config DIR`. Exit codes: `0` success / nothing to report, `1` findings or a
partial failure, `2` usage or configuration error, `130` interrupted.

**Ctrl-C** stops a command with one line on stderr, nothing on stdout, and exit
`130`. What it had finished stays, and the ownership record lists the links and
plugins it had made, so the next `sync` carries on from there. `tack upgrade`
[leaves it to the installer](#upgrading-tack) once that runs.

| Command | What it does |
|---|---|
| `tack sync [--dry-run] [--adopt] [--no-commit]` | Make every harness match the manifest and lock: fetch/check out git sources at their pinned commits, create missing links, remove links to skills no longer selected. Reports conflicts instead of overwriting (see [Ownership](#ownership-and-conflicts)); `--adopt` takes them over. |
| `tack status` | Global: what is deployed where, each source's pin or checkout state, and pending auto-commits (uncommitted and unpushed skill edits in `path` sources). Projects: whether each one is in step, and what isn't; see [Projects in `status`](#projects-in-status). Read-only; exits `0`. |
| `tack outdated [SOURCE…] [--diff]` | Fetch each git source's `ref` and show how far its pin is behind: commits, and which *selected* skills changed. `--diff` prints the diff limited to those skills. |
| `tack update [SOURCE…] [--dry-run] [--no-commit]` | Move pins to the current tip of `ref`, write the lock, then `sync`. |
| `tack add GIT_URL\|PATH [--name N] [--skill S…] [--plugin P…] [--ref R] [--subdir D] [--dry-run] [--no-commit]` | Add a source to the manifest (then `sync`). |
| `tack add --shipped [--dry-run] [--no-commit]` | Add [tack's own plugin](#tacks-own-plugin) to the manifest (then `sync`). |
| `tack remove SOURCE [--dry-run] [--no-commit]` | Remove a source from the manifest and its links (then `sync`). |
| `tack config get [KEY]` | One setting's value, or every setting's; see [Settings](#settings). Read-only. |
| `tack config set KEY VALUE… [--dry-run]`, `tack config set KEY [--add VALUE…] [--remove VALUE…] [--dry-run]` | Change a setting in the manifest. Doesn't sync. |
| `tack config unset KEY [--dry-run]` | Put a setting back to its default. Doesn't sync. |
| `tack doctor [PATH…] [--global-only\|--projects-only]` | Audit; see [`doctor` checks](#doctor-checks). Read-only. |
| `tack fix [PATH [FIX…]] [--from HARNESS] [--dry-run] [--yes] [--no-commit]` | Fix a project: every fix `doctor` names for it, or only those given; see [Fixing a project](#fixing-a-project). `tack scaffold FIX PATH` is its old form. |
| `tack upgrade [--dry-run]` | Upgrade tack itself; see [Upgrading tack](#upgrading-tack). `update` is the one that moves sources' pins. |
| `tack` (no arguments, in a terminal) | Launch the TUI; see [The TUI](#the-tui). |

`--help` opens with what tack is and groups the commands by scope: Global,
Projects, and tack itself.

`sync`, `update`, `add`, `remove` and `fix` also commit pending edits to
your own skills; see [Auto-commit](#auto-commit).

`sync` (and so `update`, `add` and `remove`) deploys plugins as
well as skills, `status` reports them, and `outdated` tracks them; see
[Plugins](#plugins).

`sync` is idempotent and safe to run from a login hook or a dotfiles
tool's post-apply step; bootstrapping a new machine is: install tack, put the
manifest and lock in place, `tack sync`.

### Projects in `status`

`status` runs `doctor`'s per-project checks on the
[projects tack covers](#per-project). `--json` adds `projects`, one object per
project with its `path` and its `findings`, each shaped as `doctor --json`
gives it, and `clones`, the repositories skipped as someone else's. Findings
don't change its exit code, and it doesn't run `doctor`'s global checks.

### Tracking upstream

Only git sources are tracked; naming a `path` source, the shipped one, or a name the manifest
doesn't have, to `outdated` or `update` is a usage error. With no names, both
take every git source.

**`outdated`** fetches into tack's checkouts, which it never moves, and
compares each pin with the tip of its `ref`: how many commits it is behind,
the commits that touch selected skills, and each selected skill that changed,
as *modified*, *added* or *removed*. For a source taking `"*"`, every skill at
the pin or the tip is selected, so a new upstream skill shows as added. Git's
rename detection plays no part, here or for plugins: a renamed skill is its
old name removed and its new one added, and a file moved from one skill to
another changes both. Every changed file counts, whatever characters its name
holds. A tip whose history no longer contains the pin (upstream rewrote it) is
flagged. A source that can't be compared (not pinned, not checked out, or
changed in the manifest since it was pinned) is reported with the command that
fixes it. `--diff` adds the diff limited to the changed skills. Exits `1` when
any source is behind or couldn't be compared.

**`update`** re-pins each source to the tip of its `ref`, including one whose
`git` or `ref` changed in the manifest, and leaves the entry alone when the
tip is the pin. Then it syncs with the new pins, writing the lock once. The
new pin is the tip when `update` runs, so run `outdated --diff` just before it
to see what you are taking.

### Adding and removing sources

**`add`** reads its argument as a git URL when it has a scheme (`https://…`)
or is in git's `host:path` form (nothing before the colon contains a slash),
and as a local directory otherwise. The name defaults to the repository's or
directory's name without `.git`, except that a repository named `skills` takes
its owner's name (`cloudflare/skills` becomes `cloudflare`). `--skill` limits
the source to those skills (`"*"` otherwise). `--plugin` selects plugins from
the source's catalog; without `--skill` it writes `skills = []`, so the source
deploys only the plugins. Taking every plugin (`plugins = "*"`) is written by
hand.

Before writing anything, `add` pins a git source to the tip of its ref and
clones it, then refuses (exit `2`, nothing written, a fresh clone removed):

- a name already in the manifest, or a source already in it (the same `path`,
  or the same `git` and `ref`);
- a source with no skills in its `subdir` (naming the plugins it offers, if
  any), unless only plugins were asked for;
- a skill or plugin the source doesn't have, a plugin tack can't deploy or
  read, and a skill or plugin that would collide with another source's
  (DEC-11). A plugin from
  [another repository](#plugins-from-other-repositories) is checked by its
  catalog entry alone. One that only [Antigravity can't
  take](#plugins-in-antigravity) is added, and the sync reports it.

Otherwise it appends the table and syncs. A git source it can't reach is
reported (exit `1`) with nothing written. A new source is always pinned
afresh, replacing any lock entry left under its name. A dry run doesn't clone,
so it checks neither a git source's skills nor its plugins.

**`remove`** cuts the source's table, drops its lock entry, syncs (which
removes its links and uninstalls its plugins), and then deletes tack's
checkout of it and its plugin clones; one with local changes is reported and
left where it is. A name only the lockfile has (a source commented out of the
manifest) loses its entry, its checkout and its clones the same way. A `path`
source's directory is never touched.

### Settings

`tack config` reads and changes the manifest's settings: the ones in the TUI's
Settings, and the TUI's theme (DEC-33). `add` and `remove` change which sources
there are; everything else in the manifest is edited by hand.

| Key | Value |
|---|---|
| `after_save` | a string |
| `tui.group_by_source`, `plugin.offer`, `upgrade.check` | `true` or `false` |
| `tui.theme` | `dark` or `light` |
| `projects.roots`, `projects.exclude` | a list of paths |
| `projects.owners` | a list |
| `harness.<name>.ignore` | a list: the manifest's own entries, without the built-in ones |
| `source.<name>.ref` | a string (git sources) |
| `source.<name>.subdir` | a string (not the shipped source) |
| `source.<name>.harnesses` | a list of harnesses |
| `source.<name>.autocommit`, `source.<name>.autopush` | `true` or `false` (path sources) |

The name is everything between the first and the last dot, so one holding dots
needs no quoting. A key not in the table, a harness or source that doesn't
exist, or a key that doesn't apply to that kind of source is a usage error.

**`get`** gives the value in effect, the default when the manifest doesn't set
it. With a key, it prints the bare value, a list one entry per line and
nothing for no value. `--json` gives `{key, value, set}`, where `set` says
whether the manifest has the key and `value` is `null` for none; without a key
it gives `{settings: […]}`, one such object for each setting that applies.

**`set`** replaces the value; for a list, with all the values given. `--add`
and `--remove` change a list's entries instead, starting from the value in
effect. For `harnesses` that is the [installed](#installed-agents) ones when
the source doesn't list any, so removing one leaves the others installed here,
and never requires an agent this machine doesn't have. Adding an entry already
there, or removing one that isn't, changes nothing and is no error. A path is
read as `add` reads one, relative to the current directory, and written with
`~` when it is under the home directory; entries are compared by the directory
they name, however they are written.

**`unset`** removes the key. So does setting a value to its default, except
for `harnesses`: a list of every harness requires each of them, where no list
means the installed ones, so `set` writes it and only `unset` removes it.
Settings tells the two apart as well.

Both write as [Writing the manifest](#writing-the-manifest) says, creating the
file if there is none, and refuse a value that would make the manifest invalid
(exit `2`, nothing written). Their result has the shape `add`'s has, with the
manifest's diff. They never sync or auto-commit: when the change affects what
is deployed, a note names the command that applies it, `tack sync`, or `tack
update <source>` for a `ref`.

## Ownership and conflicts

A path in a harness skills directory is **tack's** if it is a symlink and
either the ownership record lists it, or its target is inside tack's data
directory or inside a configured source. Only tack's paths are ever replaced
or removed.

The ownership record, `state.json`, maps each link tack made (or found
already pointing where the manifest says) to its target. A listed link counts
as tack's only while it still points there, so repointing one by hand takes
it back. The record is what lets `sync` remove the links of a `path` source
that has been dropped from the manifest.

Anything else at a path tack wants — a real directory, a symlink elsewhere, a
link into another manager's library — is a **conflict**: `sync` skips that
skill, reports it, and exits `1`. `sync --adopt` replaces conflicting entries
after moving any real directory to
`$XDG_STATE_HOME/tack/adopted/<timestamp>/<harness>/<skill>` (never deleting
it); a foreign symlink is simply replaced.

Two sources offering the same skill name is a manifest error: tack deploys
neither, leaves whatever is at that name alone, and says which sources
collide. Deselect one.

A source `sync` can't bring up to date (a missing `path`, a failed fetch, a
refused checkout) is reported, and its skills' links are left as they are
rather than removed.

## Plugins

A **plugin** is a bundle an agent installs as one unit: skills,
commands, agents, hooks, MCP servers and more. Claude Code and Codex both
install plugins from *marketplaces*, directories whose catalog lists them, and
each keeps what it installed in files it rewrites itself
(`~/.claude/settings.json`, `~/.codex/config.toml`). Antigravity installs them
from a directory; what differs there is in
[Plugins in Antigravity](#plugins-in-antigravity). tack gives plugins the
treatment skills get: the manifest selects them from pinned sources, `sync`
installs them into every harness that takes plugins, `status` and the TUI
show them, `outdated` and `update` track upstream, and `doctor` audits them.

### Catalogs

A source offers plugins through a catalog at its root:
`.claude-plugin/marketplace.json` (Claude Code's format) or, only when there
is no such file, `.agents/plugins/marketplace.json` (Codex's). tack reads both
the same way. Each entry of the catalog's `plugins` array is a plugin, named
by its `name`; its `source` says where the plugin's files are:

- **In the source**: `"./"` or `"."` for the source root, a path starting with
  `./`, a bare name under `metadata.pluginRoot`, or Codex's `{"source":
  "local", "path": …}` with any of those. A path with a `..` component can't
  be deployed.
- **In another git repository**, pinned: a `url` source (a full git URL, as
  `add` reads one), `github` (`repo` as `owner/repo`) or `git-subdir` (`url`
  as either, and `path` inside it) with `sha`, a full 40-digit commit. A `ref`
  beside it is ignored. See
  [Plugins from other repositories](#plugins-from-other-repositories).
- **Anything else** (a git source pinned only to a `ref`, `npm`, `archive`,
  `command`) can't be pinned by tack, so it can't be deployed (DEC-4).

A catalog that isn't a JSON object with a `plugins` array is *broken*: its
source offers no plugins, and a source that selects plugins reports it. An
entry without a valid name is ignored, and a name listed twice can't be
deployed. A selected plugin that can't be deployed is reported: `sync` deploys
the source's other plugins and exits `1`, and `add` refuses it.

A plugin's **version** is the first string `version` in its
`.claude-plugin/plugin.json`, `plugin.json` or `.codex-plugin/plugin.json`,
else its catalog entry's, else none: Claude Code and Codex prefer `plugin.json` to the
entry. Its **description** is read the same way.

### Selecting plugins

`plugins` in a `[[source]]` table selects plugins as `skills` selects skills:
`"*"`, or a list of names and `{ name = "…", harnesses = [...] }` tables. It
defaults to `[]`, none (DEC-3), and a catalog is read only when its source
selects plugins. A plugin goes to every harness its source targets that takes
plugins, the built-in ones (DEC-8). Naming any other in a plugin's
`harnesses`, or selecting plugins in a source that targets none of them
(DEC-10), is a configuration error.

A listed plugin the catalog doesn't have is reported like a listed skill the
source doesn't have. Two sources selecting the same plugin name is a manifest
error, even for different harnesses, since tack's marketplace holds one plugin
per name (DEC-11): tack deploys neither, says which sources collide, and
leaves that name's copy and installs as they are. A selected plugin counts
toward a collision whether or not it can be deployed. A source whose root
isn't there, or whose catalog is broken, selects nothing and lacks nothing.

Many skill repositories ship a catalog whose one plugin is the whole
repository (`"source": "./"`), holding the same skills the source offers.
Deploying both gives the agent each skill twice, which is why `add --plugin`
writes `skills = []` and `doctor` reports `duplicate-plugin-skill` (DEC-27).

### Deploying

tack keeps one marketplace of its own, named `tack`, in
`$XDG_DATA_HOME/tack/marketplace/` (DEC-1). Only tack writes it:

- `plugins/<name>/` is a copy of each selected plugin, from the source's
  checkout at its pin, a `path` source as it is, or the plugin's clone:
  everything but `.git`, each symlink copied as what it points to (DEC-2). A
  copy is refreshed only when its [hash](#plugin-ownership) differs, and
  swapped in whole, so an agent never reads half a copy. A plugin directory
  that isn't there, or a symlink that points nowhere or loops, fails the
  plugin.
- `.claude-plugin/marketplace.json` is tack's catalog, which Claude Code and
  Codex read: each copied plugin's upstream entry, with `source` replaced by
  `"./plugins/<name>"` and `headers` and `headersHelper` dropped (they apply
  only to sources tack doesn't deploy). So the agents show the upstream
  details, and a plugin whose entry declares its components (it has no
  `plugin.json`) still loads.

`sync` deploys skills, then brings this directory up to date, then makes each
harness that takes plugins match it by running the agent's own CLI, never by
editing the agent's files (principle 5). Each command runs with `--json` (where
it has it) and stdin closed, in tack's data directory (or an empty temporary
one) so that no project's plugin settings apply, and in a session of its own so
that a tool watching the terminal's foreground processes doesn't take tack for
a running agent. A `list` that hasn't answered after 15 seconds is ended and
counts as failed. A command that changes the agent has no limit, since one cut
short could leave the agent half-changed. Codex's `plugin list` runs without
its remote catalog (`--disable remote_plugin`), which it may first have to
download (see [Harness facts](#harness-facts-tack-relies-on)). In each harness
(Antigravity has no steps 1 and 5):

1. **Register** the marketplace, if a selected plugin targets the harness.
2. **Install** each selected plugin the agent doesn't list from tack's
   marketplace. Codex's list hides an unregistered marketplace's plugins, so
   after registering there `sync` reads it again if the record lists any; a
   dry run takes the recorded ones as installed.
3. **Reinstall** in Codex and Antigravity each plugin whose files changed since
   tack installed it there: each keeps a copy of its own and doesn't refresh it.
   One turned
   off in Codex waits until the user turns it on, because reinstalling would
   (DEC-5). Claude Code
   loads tack's copy in place, so there is nothing to run. An agent picks
   up a change at its next session.
4. **Uninstall** each of tack's plugins (listed by the agent or the record)
   that is no longer selected for the harness. A copy no selected plugin needs
   is deleted once no harness has it installed.
5. **Unregister** the marketplace from a harness no selected plugin targets
   any more, after step 4, since Codex leaves a removed marketplace's plugins
   installed. Claude Code uninstalls them, so there it stays registered while
   a *kept* plugin (below) is installed. With no plugins selected anywhere,
   the directory goes too, once every harness whose CLI is on `PATH` has it
   unregistered and the record lists no plugin.

The result lists these as changes: `clone` and `checkout` (of a plugin's
clone), `copy`, `write` (tack's catalog), `delete`, `register`, `install`,
`reinstall`, `uninstall` and `unregister`. The detail of each of the last five
is the command line it runs. `--dry-run` runs only the agents' `list` commands
and writes nothing. `--adopt` doesn't apply to plugins.

`sync` runs a harness's CLI only when a selected plugin targets the harness,
the record lists a plugin there, or tack's marketplace directory exists (not a
reason in Antigravity, which has nothing to unregister), so a manifest without
plugins never needs an agent installed (DEC-3). Problems (exit `1`) leave
everything else to carry on:

- `agent`: a CLI that isn't on `PATH` in a harness a selected plugin targets,
  or a command that fails, with the agent's message. A failing `list` stops
  that harness's steps. Elsewhere a missing CLI is passed over, and the record
  keeps that harness's entries.
- `source`: a broken catalog, a plugin tack can't deploy, one whose copy
  fails, or one whose clone can't be brought to its commit.
- `collision`: a plugin name two sources select.
- `conflict`: a foreign marketplace named `tack` (below), or in Antigravity a
  foreign plugin with a selected one's name.

Some plugins are **kept** exactly as they are, not copied, installed,
reinstalled or uninstalled (DEC-12): those that a source `sync` holds, a source
whose root isn't there or one whose catalog is broken selects or is recorded as
supplying; a collided name; a plugin whose copy fails; one from another
repository whose clone isn't `ok`; one that an agent [passed
over](#installed-agents) has and no other agent gets; and, in Antigravity
alone, one that [no longer fits](#plugins-in-antigravity) there. So an
unreachable remote, an upstream typo or a shorter `PATH` never uninstalls
anything.

tack never enables or disables a plugin (DEC-5). Turning one off in an agent
is the user's choice, which `status` shows as `disabled` and `doctor` reports;
limiting the plugin's `harnesses` says it in the manifest instead. Nor does
tack set a plugin's options or resolve its dependencies: a plugin that needs
another needs that one selected too.

### Plugins in Antigravity

Antigravity has no marketplaces of the user's: `agy plugin install <directory>`
copies one plugin into `~/.gemini/config/plugins/<name>/`, converting a Claude
Code plugin's commands and hooks as it goes. So there:

- **tack installs each plugin from its copy** in tack's marketplace, and
  reinstalls it the same way. Nothing is registered. Reinstalling keeps a plugin
  the user turned off turned off, so one that is off is brought up to date too.
  It replaces the installed files whole, edits made there included.
- **A plugin has no marketplace in its name**, so there is one plugin per name,
  and only the ownership record says that tack installed it. A plugin with a
  selected plugin's name that the record doesn't list is a `conflict`: `sync`
  leaves it alone, since installing would replace it, and the message says to
  uninstall it first. That includes tack's own installs after `state.json` is
  lost, but not one that was cut short, however tack ended: that one is tack's,
  and the next `sync` finishes it.
- **Not every plugin can go there.** Antigravity needs a manifest it reads (not
  Codex's alone or only a catalog entry), and names the plugin by it, so the
  first one it reads (see [Harness facts](#harness-facts-tack-relies-on)) must
  have a name, the catalog's. A selected plugin that doesn't fit is reported for
  Antigravity as one tack can't deploy, and still goes to the other agents;
  limiting its `harnesses` settles it. Its state is `missing`; or, when tack
  installed a version that did fit, `stale`: that one is kept there as it is, so
  an upstream typo doesn't uninstall it (DEC-12).
- **A plugin can start turned off**, when it has settings to fill in. It then
  reads `disabled` until the user turns it on in Antigravity (DEC-5).

### Plugin ownership

In Claude Code and Codex, a plugin is **tack's** when it was installed from a
marketplace named `tack` whose directory is tack's marketplace. tack never
touches any other plugin, or another marketplace's registration. A marketplace
named `tack` registered from anywhere else is a **conflict**: `sync` runs none
of the steps above in that harness (registering would make Claude Code repoint
the name), and reports it where a selected plugin targets the harness or the
record lists one there. Removing or renaming that marketplace clears it.

The ownership record, `state.json`, also lists the plugins tack installed,
under a `plugins` key beside `links`: harness → plugin name → `{"source": …,
"hash": …}`, left out when there are none (DEC-6). `source` is the one that
last supplied it, which says what a held source keeps. `hash` is of the files
it was installed from, which says when Codex's or Antigravity's copy is stale;
Claude Code's isn't compared. The record is also how tack knows which Codex
plugins it installed once Codex no longer lists them, and which of
Antigravity's plugins are its own: those the record lists and
`agy plugin list` still shows.

Its `keeper` key names the tack that last deployed
[tack's own plugin](#offering-switching-and-refreshing): the command that runs
it, as a list of strings. That is the absolute path of its `tack`, with links
not followed since an upgrade moves what they point to, or its Python with `-m
tack`. A keeper whose first path no longer exists is gone. The key is left out
while that plugin isn't deployed; without it, as after a sync by a tack too old
to know it, any tack may refresh the plugin and becomes its keeper.

A plugin's **hash** is a SHA-256 over its files in path order: each file's
path relative to the plugin, whether it is executable, and its contents.
Symlinks count as what they point to and `.git` is left out, so a plugin and
tack's copy of it hash the same.

### Plugin states

`status`, the TUI and `doctor` give each selected plugin a state in each
harness it targets: the first of these that applies.

| State | Meaning |
|---|---|
| `collision` | Two sources select the name, for this harness or another (DEC-11). |
| `unavailable` | The agent's CLI isn't on `PATH`, or its `plugin list` or `plugin marketplace list` fails or takes too long. |
| `conflict` | The harness has a foreign marketplace named `tack`; in Antigravity, a plugin of this name that tack didn't install. |
| `missing` | Not installed from tack's marketplace (in Claude Code, at user scope). |
| `disabled` | Installed but turned off in the agent. |
| `stale` | tack's copy, or Codex's or Antigravity's, predates the plugin's files: `sync` fixes it. A plugin with no files to compare is never `stale`. |
| `installed` | Installed, enabled, and from the current files. |

Each reads the plugin's files as its source has them now (DEC-17), so `stale`
and `missing` are what `sync` would fix for a source whose own state is `ok`;
for any other, the source's state says what `sync` does first. `status` runs
an agent only when a selected plugin targets its harness.

`status --json` adds `plugins`, one object per selected plugin and source,
sorted by name and then source:

- `name`, `source`, and `harnesses` (harness → state, for those it targets);
- `version` (see [Catalogs](#catalogs)), or null;
- `path`, its copy in tack's marketplace, or null;
- `repository`, null unless the plugin is from
  [another repository](#plugins-from-other-repositories): `url`, `path` (a
  `git-subdir`'s, else null), `commit` (all forty digits), `clone` (the
  clone's path) and `state` (the clone's).

Each source's object gains `plugins`, the names it selects, beside `skills`.

### Plugins from other repositories

A plugin whose catalog entry names another git repository and a commit is
cloned, whole, into `$XDG_DATA_HOME/tack/plugins/<source>/<plugin>/` and
checked out at that commit. The commit comes from the catalog at the source's
pin, so the pin covers the plugin too (DEC-4): an `update` that brings a new
commit has the next `sync` fetch it.

A clone's state is the first that applies of `in the way` (something there
isn't a git checkout), `not cloned`, `local changes` (to tracked files), `off
its commit` and `ok`. tack treats it as it treats a source's checkout: `sync`
clones or moves it to its commit, by the commit's id if no branch or tag
reaches it, and follows the entry's URL; it refuses a clone that is in the way
or has local changes, and deletes one it just made and can't bring to the
commit. `sync` never deletes any other clone (no agent reads one, so it costs
only disk); `remove` does. A dry run clones and fetches nothing.

A plugin's files are its clone's only while the clone is `ok`. Until then the
plugin is kept, and never `stale`. A clone in the way or with local changes is
a problem, which `sync`, `doctor` and the TUI report; `not cloned` and `off
its commit` are what `sync` fixes.

### Tracking plugins upstream

`outdated` compares a source's selected plugins between its pin and the tip of
its ref, as it does skills, reading the catalog at each end from git. For
`plugins = "*"`, every plugin in either catalog is selected. A source whose
catalog is broken at either end has no plugin changes and says why: reading it
as empty would show every plugin as removed, though `sync` removes none of
them.

- A plugin is *added* or *removed* by its catalog entry, and *modified* when
  its entry changed or, for one in the source, a file under its directory did.
- The commits listed are those touching selected skills or plugins. A commit
  touches a plugin when it changes a file of it or its catalog entry; a merge
  commit touches nothing.
- `--diff` adds each changed plugin's files and the change to its entry. For
  one from another repository whose commit moved, it adds the diff between the
  two commits, fetching into the plugin's clone but never creating or moving
  one; where it can't, a line says why.

`outdated --json` gives each source `plugins` beside `skills`: one object per
changed plugin, sorted by name, with `name`, `change` and `version` (`{"from":
…, "to": …}`, either null); and `plugins_error`, why its plugins couldn't be
compared, or null. Each commit has `plugins` beside `skills`, the selected
plugins it touches, sorted.

## tack's own plugin

tack's package carries one agent plugin, `tack`, which holds tack's own
skills. They describe the CLI, so they come from the same build as the CLI and
nothing is downloaded (DEC-34):

- **`tack`** teaches coding agents to run tack for the user: the `--json` CLI
  rather than the TUI, and a dry run shown before every change.
- **`instructions-setup`** sets up, or reorganizes, a project's agent
  instructions in the layout `doctor` audits: `AGENTS.md` as the one
  instructions file, `CLAUDE.md` importing it, project skills in
  `.agents/skills` behind a `.claude/skills` link, and a git-ignored
  `CLAUDE.local.md` for one machine's notes. It uses `tack fix` and `tack
  doctor` when `tack` is on `PATH` and makes the same moves by hand otherwise.
  It never drops a rule silently. It creates no decision log (DEC-30), and
  other repository conventions (releases, issues, CI) are out of its scope.

Both are generic like tack (DEC-24). Every skill in the plugin must pass
`bad-skill`, and every `tack` command in its shell blocks must parse with
tack's own argument parser, so a renamed command or flag fails CI until the
skills follow. The repository itself is no longer meant as a source: its
skills can describe commands no release has. Until manifests that use it as one
have been [switched](#offering-switching-and-refreshing), its root keeps
`skills`, a link to the plugin's skills: without it, `tack update` would remove
them from those machines.

### The shipped source

```toml
[[source]]
name = "tack"
shipped = true
```

This entry deploys the plugin through tack's marketplace like any other, as
`tack@tack`, and shows among the sources in `status` and the TUI with tack's
own version instead of a pin. It differs from other sources in three ways:

- It has no lock entry, and `outdated` and `update` don't take it: upgrading
  tack is what updates it.
- An agent whose CLI isn't on `PATH` is passed over, unless the entry's
  `harnesses` names it: the plugin then counts as not selected for that agent,
  so it has no state in `status` and the TUI, and is no problem to `sync` or
  `doctor`. For [other sources](#installed-agents) the agent's folder is enough
  to count it as installed. As for any plugin, `harnesses` must include one that
  takes plugins (DEC-10).
- `status --json` gives its `kind` as `shipped`. Every source's object has
  `version`: tack's own for this one, and null for the others. The plugin's
  version is tack's too.

A tack older than this kind of source refuses the manifest, as it does any key
it doesn't know, so machines sharing one manifest need to be upgraded together.

### Offering, switching and refreshing

The *automatic path* runs when the TUI starts and before a command run
interactively: with stdin, stdout and stderr all terminals, and without
`--json` or `--dry-run`. It touches tack's own plugin and nothing else, never
syncs other sources and never auto-commits. A script or an agent driving tack
never triggers it; there, `tack sync` deploys the plugin as it does any other.

- **Offer.** With no shipped source in the manifest, tack asks: install, not
  now, or don't ask again. Install adds the entry and deploys the plugin. Don't
  ask again sets `[plugin] offer = false`, and so does `tack remove` of the
  shipped source. The plugin is installed first and the entry written only
  then, as for a switch (below), so after a failure the manifest is as it was
  and tack asks again. The TUI asks at each start, a command only when neither
  has asked for a day. tack doesn't ask when no agent that takes plugins is
  installed, when another source is named `tack` or already deploys a skill or
  plugin of that name, such as a contributor's checkout, or before a command
  that settles the question itself: `tack add --shipped`, or `tack config` on
  `plugin.offer`.
- **Switch.** A git source that is tack's own GitHub repository is replaced by
  the shipped source without asking, and one line says so (DEC-35). The new
  entry takes the old one's place, name and source-level `harnesses`. The
  plugin is installed first, in at least one agent and in every installed one
  the source targets; only then are the manifest and lockfile written and the
  old links and checkout removed, as `remove` does. A failure leaves the old
  source as it was. With none of the agents it targets installed there is
  nothing to switch to yet, so tack leaves the source alone and says nothing.
  A source that also targets a harness that takes no plugins
  is left alone, since the switch would take the skills away there. So is one
  that goes to Antigravity, by its folder or by name, where `agy` isn't on `PATH`:
  its app and IDE read the linked skills, and nothing can install the plugin. And so is
  one in a manifest that already has the shipped source: `doctor` reports the
  skills deployed twice, and `tack remove` drops the old source. `offer`
  doesn't matter here.
- **Refresh.** When tack's copy of the plugin, or Codex's or Antigravity's,
  isn't what this tack carries, tack brings it up to date without asking. The
  files are compared, not only the version. A plugin turned off in an agent
  stays off. An installed agent the entry targets that has no install on record
  counts as out of date too, so a manifest brought to another machine, or an
  agent installed later, gets the plugin. One on record that the user
  uninstalled in the agent isn't looked for: finding out would run the agent
  before every command.

One tack keeps the plugin up to date: the one that last deployed it, which the
ownership record names. Another, such as a checkout tried once, leaves it alone
on the automatic path unless the first is gone; its own `tack sync` takes the
plugin over. Otherwise two versions would keep replacing each other's skills.

A failure on the automatic path is one line on stderr, or a notification in the
TUI. The command then runs on with its exit code unchanged, and tack tries
again at the next run. Installing takes a while and nobody is watching for an
edit, so a manifest or lockfile that has changed meanwhile, or that tack can't
write, is a failure too, and is left as it is. Every write of either here runs
`after_save`, as always.

## Auto-commit

For each `path` source with `autocommit = true`, the commands that change
things — `sync`, `update`, `add`, `remove` and `fix` — also commit
pending edits to its skills. `doctor`, `status` and `outdated`
only report, and never commit.

1. Skip, with a note, if the skills directory isn't in a git work tree, or the
   repository is mid-merge, mid-rebase, mid-cherry-pick or mid-revert, on a
   detached HEAD, or has conflicts. `fix`, from the TUI too, also skips the
   repository of the project it is fixing (DEC-40).
2. Stage only changes inside the source's skill directories (the directories
   in its `subdir`) — never anything else in the repository, not even a loose
   file beside them in `subdir`, so unrelated work is not swept into the
   commit. Anything else already staged stays staged, and out of the commit.
3. Commit as the user, with their git configuration (hooks and signing
   included), and a message naming the changed skills with a verb for each
   kind of change: `Add foo; update interview, pr-body-md; remove bar`.
4. If `autopush`, push the current branch to its upstream while commits
   touching skills are unpushed: right after an auto-commit, and again on a
   later run if that push failed (offline, say). Each run tries once. A
   rejected push (the remote moved) is reported, not retried or rebased:
   fixing it is the user's call.

The commit comes after the command's own work, so a command stopped by a
usage or configuration error (exit `2`) commits nothing. A skip is a note and
leaves the exit code alone; a failed commit or push is a problem (exit `1`),
and a failed commit leaves its changes staged. `--dry-run` says what would be
committed and pushed and changes nothing. `--no-commit` (or
`TACK_NO_COMMIT=1`) skips auto-commit for one run. `status` and `doctor`
report uncommitted and unpushed skill edits: exactly the ones auto-commit
takes. A commit touches each skill it changes a file in, whatever characters
the file's name holds, and both skills of a file moved from one to the
other.

Why on-run rather than a background watcher: no daemon to install or keep
alive, and the delay is only until tack next runs.

## `doctor` checks

Each finding has a stable id, a severity, a location, and (where one exists) the
`tack fix` fix. Severity: **error** (something an agent cannot see or will
read wrong), **warn** (will drift or break later), **info**.

The output is split into Global and Projects. In `--json`, a finding's
`project` is null for a global one; `fix` is the name `tack fix` takes; `area`
says what it is about; and `command` is the tack command that fixes it, or null
when there is none and `message` says what to do. Ids are for scripts: the text
output and the TUI word the problem instead.

- **`area`** is `instructions`, `skills`, `plugins`, `hooks` or `sources`. A
  finding about a skill or a plugin, its source's catalog or an agent's CLI is
  `skills` or `plugins`; `sources` is for a source as a whole: one that isn't
  there, or one with pending edits. `unreadable-file` takes the area of what
  the file holds.
- **`command`** is a list of arguments starting with `tack`, to run as it is
  from any directory: a project's is `tack fix PATH FIX`, and it carries
  `--config` when the command that reports it was given one. It is null when
  running it would leave the finding there, or when the user has a choice to
  make first; `message` then names the command, if any, and the choice:
  `--from` for `hook-mismatch`, `--adopt` for something tack would take over
  (DEC-41). `tack fix` can still refuse a fix it finds unsafe.

### Global

| Id | Sev. | Finding |
|---|---|---|
| `unmanaged-skill` | warn | An entry in a harness skills directory that tack doesn't own and isn't in `ignore` — e.g. installed by hand or by another manager. |
| `dangling-link` | error | A skill link whose target is gone. |
| `not-synced` | warn | A selected skill missing from a harness it targets, or a link pointing somewhere other than the manifest says — including a tack link to a skill no longer selected, a listed skill its source doesn't have, and a source that isn't there (a missing `path`, a git source not yet checked out). Also a selected plugin that isn't `installed` in a harness it targets (any other [state](#plugin-states)), a tack plugin no longer selected, a listed or selected plugin its source's catalog doesn't have or tack can't deploy, and whatever else `sync` would report about plugins (DEC-7, DEC-19). |
| `name-collision` | error | Two sources select the same skill name for the same harness, or the same plugin name for any harnesses (DEC-11). |
| `unmanaged-plugin` | info | A plugin installed in a harness at user scope from a marketplace other than tack's and not in `ignore_marketplaces`: installed by hand or by another manager, so nothing keeps it the same across agents and machines. Selecting it from its source does. In Antigravity, any plugin the record doesn't list and that isn't a `conflict`; there it has to be uninstalled before it is selected, or it becomes one. |
| `duplicate-plugin` | warn | A plugin tack deploys to a harness is also installed there, under the same name, from another marketplace: the agent loads both. One from Codex's `openai-curated-remote` isn't seen, as tack lists Codex's plugins without its remote catalog. In Antigravity a name holds one plugin, so there it is a `conflict`, reported as `not-synced`. |
| `duplicate-plugin-skill` | warn | A plugin tack deploys to a harness carries a skill tack also links there: the agent loads it twice, as `<skill>` and as `<plugin>:<skill>` (DEC-27). For Antigravity, a skill it reads from Codex's directory counts too. |
| `shared-skill` | info | A skill selected for Codex and not for Antigravity, which [reads it anyway](#skills-antigravity-reads-from-codexs-directory). |
| `bad-skill` | warn | `SKILL.md` missing, without frontmatter, without a `description`, or with a `name` that differs from its directory. |
| `dirty-source` | info | A `path` source has uncommitted or unpushed skill edits. |
| `instructions-split` | warn | The harnesses' user instruction files don't resolve to the same content: neither is an import of or symlink to the other, and their text differs. Reported once per harness that is out of step; one that reads several files is in step when any of them matches. Being in step is transitive, and the largest group that agrees is what the others are held against; with no two in agreement, `harness` is null, as nothing tells which one is out. Claude Code's imports and Antigravity's includes are written differently, so a link, an include or equal text puts Antigravity in step only when what that file brings in for one of the two reaches the other as well: a `CLAUDE.md` that says only `@~/.codex/AGENTS.md` gives Antigravity nothing, linked or included. The file `message` says to link or include is one that puts the harness in step. |
| `hook-one-harness` | info | A user-level hook registered for one harness only. Installer-owned hooks are common here, so this is informational. |
| `unreadable-file` | error | A hook file (user or project), or a project's plugin settings file, that isn't valid JSON or TOML: the harness can't read it either. Reported once per file. |

The plugin checks read each agent's plugins through its CLI, as `sync` runs
it: once per run, in each built-in harness whose CLI is on `PATH`, whether or
not the manifest selects plugins (DEC-18); `--projects-only` runs no agent.
They count only user-scope installs, and read each source as it is now
(DEC-17).

- **What `sync` would report.** Every plugin problem a `sync` dry run would
  report has a finding (DEC-19), and a plugin is named once: a problem with
  its source or clone is reported there instead of per harness, and
  `unavailable` and `conflict` once per harness. In Antigravity a `conflict`,
  and a plugin that doesn't fit, is one plugin's, and reported once for each.
- **Leftovers.** `not-synced` for each of tack's plugins that `sync` would
  uninstall (step 4 of [Deploying](#deploying)), so never a kept one.
- **Others' plugins.** A plugin that is a `duplicate-plugin` isn't also
  `unmanaged-plugin`, and is reported whatever `ignore_marketplaces` says. In
  a harness with a foreign `tack`, nothing is tack's, so none of its plugins
  is a leftover or a duplicate.
- **Skills a plugin carries.** `duplicate-plugin-skill` comes once per plugin
  and harness and runs no agent. A plugin's skills are the directories with a
  `SKILL.md` under its `skills/`, and those the `skills` field of its
  `plugin.json` files or catalog entry names: each a path inside the plugin to
  a skill, or to a directory of them. One reading serves every harness
  (DEC-27). A skill's name is its frontmatter `name`, else its directory's.

### Per project

| Id | Sev. | Finding | Fix |
|---|---|---|---|
| `agents-md-missing` | error | `CLAUDE.md` has content but there is no `AGENTS.md`: Codex gets no instructions, and neither does Antigravity unless a `GEMINI.md` gives it some. | `agents-md` |
| `claude-md-no-import` | warn | Both files exist but `CLAUDE.md` doesn't import `AGENTS.md`: two copies that will drift. | `agents-md` |
| `instructions-untracked` | warn | One instruction file is committed and the other isn't. | — |
| `local-md-suppresses-agents` | error | A `CLAUDE.local.md` exists beside an `AGENTS.md`, and neither it nor `CLAUDE.md` imports `AGENTS.md`, so Claude Code reads the personal file but not the repo's `AGENTS.md`. | `agents-md` |
| `codex-skills-dir` | error | Skills under `.codex/skills`, which no agent reads. | `skills-dir` |
| `claude-only-skills` | error | Skills in `.claude/skills` that aren't in `.agents/skills` (or there is no `.agents/skills`): Codex and Antigravity can't see them. | `skills-dir` |
| `codex-only-skills` | error | Skills in `.agents/skills` that aren't in `.claude/skills` (or there is no `.claude/skills`): Claude Code can't see them. | `skills-dir` |
| `duplicate-skill-copies` | warn | Both `.claude/skills` and `.agents/skills` are real directories. | `skills-dir` |
| `hook-one-harness` | warn | A hook in one harness's project hook file with no counterpart in the other's. For Antigravity it is info, with no fix (DEC-49). | `hooks` |
| `hook-mismatch` | warn | Counterpart hooks exist but differ (event, matcher, or command). | `hooks` |
| `hook-hardcoded-home` | info | A hook command contains an absolute home path; it breaks on another machine or clone. | — |
| `plugin-one-harness` | warn | The project turns a plugin on or off for one harness, and the other's project settings set it differently or not at all (DEC-26). | — |
| `gemini-md-only` | error | `GEMINI.md` has content but there is no `AGENTS.md` or `CLAUDE.md`: Claude Code and Codex get no instructions (DEC-50). | `agents-md` |
| `gemini-md-split` | warn | `GEMINI.md` says something the `AGENTS.md` or `CLAUDE.md` beside it doesn't, so only Antigravity gets it. A `GEMINI.md` that is a link to `AGENTS.md`, or only includes it, is fine, and so is one that only says `@AGENTS.md`: Antigravity doesn't follow that, but reads `AGENTS.md` anyway (DEC-50). | — |

tack covers two sets of projects, each repository once: the one the current
directory is in, whether or not any roots are set (DEC-38), and every git
repository found under `projects.roots` (not descending into another
repository's working tree, `node_modules`, hidden directories, or excluded
paths). `exclude` wins over both: a repository that is excluded, or inside an
excluded directory, is skipped even when it is the current one or is itself
listed in `roots` (DEC-42).
With no project to cover, only the global checks run, and `status` and `doctor`
say why and what to do: how to set `projects.roots`, or that `exclude` leaves
the repositories out. tack never guesses where projects are. `tack doctor
PATH…` audits the given paths instead: a path that is a repository is one
project, any other directory is searched like a root.

**Clones.** When `projects.owners` is set, a repository whose `origin` URL
names another owner (case-insensitive, any host) is someone else's project
cloned for reference: `doctor` skips it rather than report conventions its
authors never chose. A repository without an `origin`, or with a local one, is
yours; so is your fork of someone else's. The summary says how many clones
were skipped and `--json` lists them. Being in a clone doesn't audit it;
naming it on the command line does.

**Imports and hooks.** "Imports" follows Claude Code's rules: an `@path` token
at the start of a line or after whitespace, outside code, relative to the
importing file, followed transitively; a symlink to the other file counts too.
Two hooks in different harnesses are *counterparts* when their commands are
the same once every path in them is reduced to its file name (so
`~/.claude/hooks/gate` and `~/.codex/hooks/gate` match) and, for the global
check, their event is the same. Matchers compare as sets of `|`-separated
alternatives, merged across entries, and hooks compare as the `hooks`
fix would write them.

Antigravity's hooks are compared only by whether one runs the same script
(DEC-49): in both scopes a counterpart there is one with the same reduced
command, whatever its event. Its events, tool names and payload differ from the
other agents', so it is never a `hook-mismatch`. A hook Antigravity lacks, or
that only Antigravity has, is a `hook-one-harness` of its own, once per script,
at info severity and with `harness` `antigravity`, so it never makes a project
need attention, and `message` says that the script has to be made to work there.
It comes beside what the other two agents' hooks give, which Antigravity's don't
change. Both are reported only where Antigravity is
[installed](#installed-agents). Every other per-project check is the same on
every machine, whichever agents it has.

**Plugins.** A project's committed settings can turn a plugin on or off for
everyone who works in it: Claude Code's `enabledPlugins` in
`.claude/settings.json`, and `enabled` in each `[plugins."<name>@<marketplace>"]`
table of Codex's `.codex/config.toml`. `plugin-one-harness` compares these two
files, whatever `project_hooks` says, and no other (Antigravity has no such
project setting):
`.claude/settings.local.json` is one machine's. A plugin matches by its name
alone, the key up to its first `@`, and its setting is on, off or unset; a
difference is one finding, with no fix (DEC-26). While either file is
unreadable there are none.

**Exit code.** `1` when there is an error or warn finding; info findings alone
exit `0`.

## Fixing a project

`tack fix [PATH [FIX…]]` fixes one project, by default the repository the
current directory is in: it writes, moves and removes files so that `doctor`'s
findings with a fix go away, and **never commits** there. With no `FIX` it applies
every fix the project's findings name; naming some applies only those. Tracked
files are moved and removed through git, and what it writes is staged unless
git ignores it or the file was already untracked, leaving one change to review
and commit. With nothing to fix it says so and exits `0`.

- **Which project.** A `PATH` is the directory to fix, taken as given: it isn't
  widened to the repository around it, and needn't be in one. With no `PATH`,
  outside a repository, it is a usage error that asks for one.
- **It asks first (DEC-39).** Run interactively (stdin, stdout and stderr all
  terminals, without `--json`), it shows the diff of every change, auto-commit
  included, and waits for a yes. `--yes` skips the question; a no changes
  nothing and exits `0`. Anything but a yes is a no. With nothing to change it
  doesn't ask. Anywhere else it never asks and applies the fixes.
  `--dry-run` shows the diff and changes nothing.
- **Each fix stands alone.** One that can't be applied safely changes nothing
  and says why; the others still go ahead, and the exit code is `1`. Findings
  with no fix are listed as left to do by hand, and don't affect it.
- **`--from`** is for the `hooks` fix: naming only other fixes with it is a
  usage error.
- **`--json`** gives what the other changing commands give, plus `project`, the
  directory fixed, and `by_hand`, the findings with no fix, each shaped as
  `doctor --json` gives it. They are the ones found before fixing, whichever
  fixes are named, so a dry run lists the same ones.
- **The old form.** `tack scaffold FIX PATH` applies one fix and never asks,
  with the options, output and exit codes it always had. It is left out of
  `--help` and isn't deprecated with a warning, so scripts keep working. A
  `tack fix` whose `PATH` is a fix's name and no directory is a usage error
  that gives the right order.

**`agents-md`** makes `AGENTS.md` the project's instructions and `CLAUDE.md`
an import of it.

- With no `AGENTS.md`, it moves `CLAUDE.md` there and writes `CLAUDE.md` as
  `@AGENTS.md`.
- With both, it puts `@AGENTS.md` at the top of `CLAUDE.md` and removes each
  paragraph of `CLAUDE.md` that `AGENTS.md` has word for word. What is left is
  for Claude Code only. `AGENTS.md` isn't touched.
- With only a `GEMINI.md`, it moves that to `AGENTS.md` and writes `CLAUDE.md`
  as `@AGENTS.md`. A `CLAUDE.md` that does nothing but import it, or links to
  it, doesn't count as another file: moving that one instead would leave Codex
  an `AGENTS.md` that only names a file it doesn't read. Otherwise a `GEMINI.md`
  beside either of the others is left alone: what it says is for you to merge,
  or, when it is meant for Antigravity only, to move into `.agents/rules/`,
  which only Antigravity reads (DEC-50). A `CLAUDE.md` that links to it there
  becomes a file that imports both, as writing through the link would change it.
- With only a `CLAUDE.local.md` beside `AGENTS.md`, it writes `CLAUDE.md` as
  `@AGENTS.md`. An `@AGENTS.md` line in `CLAUDE.local.md`, now redundant, goes.

**`skills-dir`** makes `.agents/skills` the one real skills directory and
`.claude/skills` a relative symlink to it, moving in each entry of
`.claude/skills` and `.codex/skills` that `.agents/skills` lacks and removing
those it already has. If an entry differs from its namesake, or one of those
directories is a link to somewhere else, it changes nothing and lists what to
reconcile by hand.

**`hooks`** registers each project hook one harness has and another lacks in
the other's hook file, with the same event and matcher. It neither writes nor
copies from Antigravity's, and `--from antigravity` is a usage error (DEC-49).
When both have a hook but the two differ (`hook-mismatch`), `--from HARNESS`
says whose version replaces the other's; without it the fix lists them and
changes nothing.

- tack writes only JSON hook files (`.claude/settings.json`,
  `.codex/hooks.json`). A registration it would have to change in
  `.codex/config.toml` is reported for you to change.
- A copy translates what has an exact equivalent: `args` are folded into
  Codex's single `command` string, `$CLAUDE_PROJECT_DIR` (which Codex doesn't
  set) becomes `$(git rev-parse --show-toplevel)`, and Codex's `apply_patch`
  matcher becomes `Edit|Write`. Only `type`, `command`, `timeout` and
  `statusMessage` are copied; anything else is reported instead.
- It warns when a matcher names a tool the other harness doesn't have, and
  when a hook that sees edits reads the tool payload, because the harnesses'
  edit payloads differ.

The durable pattern for a hook every agent runs: keep the logic in a committed
script that does not depend on the tool payload, and register an identical
one-line command for each harness. For Antigravity the script also has to give
its answer as Antigravity reads it: there, one that only exits with an error
blocks nothing.

## The TUI

`tack` with no arguments, in a terminal, opens a Textual app over the same
operations as the CLI. Piped or scripted, it prints the usage and exits `2`,
so nothing waits on a screen no one sees. It takes its manifest from
`TACK_CONFIG` or the default location.

Two views, one per scope (DEC-37). Each says in a line what it covers and what
tack does there, and shows from the other how many things need attention: in
Projects, the projects that do; in Global, `doctor`'s global errors and
warnings, but not a source that is behind upstream (DEC-44). While a scope is
being checked, or can't be, the app says so rather than show it as fine.

- **Global**, managed by tack from the manifest, in three parts:
  - **Skills & Plugins** — each selected skill and plugin, its source, and its
    state in each harness: a skill's [link](#ownership-and-conflicts), a
    plugin's [state](#plugin-states), or `-` where it doesn't go. The two share
    one list (DEC-32), grouped by source or not: each source has one row, which
    counts its skills and plugins and, per harness, the ones with a problem. It
    sorts by any column, a harness's problems first, whichever kind has them. A
    plugin's detail gives its version and description ([Catalogs](#catalogs)),
    the skills it supplies, and, for one from another repository, its commit and
    its clone's state. What is wrong with a skill or a plugin is in its detail
    as `doctor` words it.
  - **Sources** — each source's state: how far behind upstream, or what is
    uncommitted or unpushed, with the changes and their diff.
  - **Checks** — `doctor`'s global findings.
- **Projects**, checked by tack and changed only when you ask: one row per
  [project tack covers](#per-project), those that need attention first, with its
  state for instructions, skills, hooks and plugins. A project needs attention
  when it has an error or a warning, the findings `doctor` exits `1` for; an
  info finding is shown but doesn't count. A project's detail gives its findings
  and what fixing it would do. The view also says how many clones were skipped.
  With no `projects.roots` set, whether or not it lists the current repository,
  it invites you to choose the folders that hold your projects. You name them,
  as tack never guesses (DEC-38); they are read as `tack config set` reads a
  path, and saved as Settings saves.

The app opens on Global's Skills & Plugins, and never moves you to another view
or tab. The audit and the upstream fetch
(`outdated --diff`) run in the background, so it opens at once and fills each
view as they finish; each run lists each agent's plugins once.

**The look** is [catkit-py](https://github.com/chocs-cat/catkit-py)'s, shared
with corral, a sibling tool (DEC-45): its themes, status colours and glyphs,
stylesheet, header, keys bar and dialogs. tack brings its brand, which of its
states is which status, its keys and its own screens. A state is never told by
its colour alone. The keys bar shows the keys most worth pressing now, as many
as fit, and `?` lists every key.

**The theme** is dark or light, and is picked in the command palette
(`ctrl+p`); Settings doesn't list it. A pick is saved in the manifest at once,
with no dry run (DEC-46). It waits for an action that is writing, but not for a
preview or a fetch, and the last one picked is the one saved. When saving or
`after_save` fails, a notification says so and the theme stays on until the app
closes. With a manifest that can't be read, the app starts dark.

**Actions.** The app changes nothing the CLI can't: it syncs, updates, adds
and removes sources, fixes projects (all of a project's fixes, or one), edits
settings, and [upgrades tack](#upgrading-tack). Every action first shows its dry run, auto-commit included, and does nothing until
you confirm; only picking a theme is saved without one. The preview and the
result name what they act on: Global, the project, or, for settings and project folders, the manifest. Opening the app
commits nothing, and changes nothing but
[tack's own plugin](#offering-switching-and-refreshing). An action waits for a running
fetch, so the two never work in one checkout at once. Quitting stops the fetch,
which moves no checkout, but never cuts an action short; an action still
waiting for the fetch doesn't start (DEC-29). Refreshing stops a running fetch
the same way, so the new one need not wait for it.

**Which actions are offered.** Sync is offered throughout Global, and adding,
updating and removing a source in Sources; fixing a project and choosing
folders in Projects; settings, refreshing and upgrading tack everywhere. An
action is left out when tack already knows it would do nothing or be refused:
updating a source that isn't a git one, or that the fetch found up to date, or
anything that needs the manifest while it can't be read. When tack doesn't
know, as while the fetch runs or after it failed, the action is offered; so
sync is whenever the manifest can be read, since only its dry run tells what it
would do. A problem names the key that fixes it, where the app has one.

**Fixing a project** is offered only where tack has a fix to apply: for a
finding with a [`command`](#doctor-checks), or a `hook-mismatch`. When the
fixes chosen, all or one, include `hooks` and a hook differs between the
agents, the app first asks whose version to keep, as `--from` does; cancelling
that changes nothing (DEC-43).

**Settings** edits the settings `tack config` does, except the theme (see
[Settings](#settings)). Saving shows the manifest's diff and writes nothing
until you confirm. Skill and plugin selections, `ignore_marketplaces`, harness
paths and new harnesses are edited by hand.

## Upgrading tack

tack looks for a newer release of itself, says so, and upgrades only when the
user asks (DEC-36). Finding out how it was installed, the look, what is kept of
it and running the installer are
[catkit-py](https://github.com/chocs-cat/catkit-py)'s, a package tack shares with
its sibling tools, whose design has the details; when tack looks, what it says
and its exit codes are tack's own.

- **The notice.** The TUI shows a notification at start and a lasting mark on
  the main screen; an interactive command (as on the
  [automatic path](#offering-switching-and-refreshing)) prints one line on
  stderr, at most once a day. Neither asks anything, and a command's exit code
  stays its own. A `--json` or non-terminal run neither looks nor says anything.
- **The look** happens at most once a day for the TUI and the command line
  together, in the background, and delays nothing. The TUI looks when it
  starts, and shows what that look finds as soon as it is known. What a look
  found is kept, so a later start shows it without looking again. One that
  fails says nothing, still counts as the day's, and leaves what an earlier one
  found. When tack can't note that it looked, it doesn't look.
- **Each install has its own** day's look, line and kept version: two tacks on
  one machine can get different versions (the tap's and PyPI's, or by their
  Python). An upgrade doesn't make it another install. A kept version is
  mentioned only while it is newer than the tack that is running.
- **`tack upgrade` counts as the day's look** when it finds out the newest
  version, with `--dry-run` or `--json` too, and what it found is kept. When it
  can't, nothing kept changes. The same goes for the TUI's upgrade.
- **`[upgrade] check = false`** turns off the look and everything said about
  what one found; `tack upgrade` and the TUI's upgrade still work and always
  look. With a manifest this tack can't read, the setting is unknown, so tack
  neither looks nor says anything. `tack config` on `upgrade.check` doesn't
  either, as it settles the question itself.
- **How tack was installed** decides both where it looks and how it upgrades:
  Homebrew goes by the formula in tack's tap, refreshed first; uv, pipx and pip
  by PyPI, leaving out releases that were yanked or need a newer Python than
  the install has. So tack never names a version the upgrade can't get yet. An
  editable or source install, or one tack can't tell, gets no notice.
- **`tack upgrade`** upgrades at once; `--dry-run` shows the commands. It looks
  first: with nothing newer it runs nothing, and when it can't find out it
  fails, running nothing and showing the commands to run by hand. It exits `1`
  when the upgrade fails, when this install can't be upgraded (saying why), or
  when the old version is still in place afterwards.
- **It doesn't read the manifest**, and the
  [automatic path](#offering-switching-and-refreshing) doesn't run before it.
  A manifest this tack is too old for can be the reason to upgrade, and a
  plugin refreshed by the outgoing tack would be out of date at once.
- **`--json`** gives `{action, commands, before, after, latest, via, error}`.
  `action` is `upgraded`, `current`, `planned` (a dry run), `failed` or
  `unsupported`. `commands` are the ones run or to be run, each a list of
  arguments, and none when there is nothing to do. `before` and `after` are the
  installed versions, `latest` the newest this install can get, and `via` is
  `homebrew`, `uv`, `pipx` or `pip`; each is null when there is none or tack
  can't tell. `error` is empty on success. The installer's own output goes to
  stderr.
- **Ctrl-C while an installer runs** is the installer's to act on. tack waits
  for it to end rather than killing it, starts no further command, and reports
  as after any other failure: `failed`, with the version now installed in
  `after` and an `error` saying it was interrupted, exit `1`. If the last
  command succeeds all the same, the result is what it would have been.
- **From the TUI**, the upgrade can be started whether or not there is a notice,
  and with a manifest tack can't read. It shows its commands and runs once
  confirmed, like every action, but never auto-commits. The installer has the
  terminal, so it can ask for a password, and nothing else of tack's runs
  meanwhile: the upgrade waits for a running action or fetch, and none starts.
  The TUI then restarts itself as the new version, with the same manifest and by
  the command it was started with, so the plugin's [keeper](#plugin-ownership)
  stays the same. If the upgrade removed that path, or left an older copy there,
  such as a keg Homebrew hasn't cleaned up, it restarts by the installed tack's.
  An older copy that is still there stays the keeper, so the plugin then waits
  for a `tack sync`. If the new tack can't start, one line says that tack was
  upgraded and how to start it, and it exits `1`. A failed upgrade says why, and
  doesn't restart it.
- **tack's plugin follows** on the next interactive run or `sync`.

The installer and the look never run in the user's current directory, whose
files Python could import. The look sends nothing but the request, with tack's
version as its user agent.

## Releasing

tack is published to PyPI as `tack-agents` and to Homebrew as `tack`, from the
`chocs-cat/homebrew-tap` tap (`brew install chocs-cat/tap/tack`).

- **Versions and the changelog** come from Conventional Commits, through
  release-please. `feat` bumps the minor version, and so does a breaking
  change while tack is below 1.0; `fix` and `perf` bump the patch; the other
  types release nothing on their own. Merging its release pull request tags
  `vX.Y.Z` and creates the GitHub release. The version is in `pyproject.toml`,
  `src/tack/__init__.py`, `uv.lock` and the shipped plugin's
  `src/tack/plugin/.claude-plugin/plugin.json`.
- **PyPI.** The release workflow builds the sdist and wheel and uploads them
  by trusted publishing (no token) from a `pypi` environment.
- **Homebrew.** It then pushes a formula to the tap, built from the PyPI sdist
  with each runtime dependency at the version the release tag's `uv.lock`
  pins, so Homebrew installs what CI tested (`scripts/formula.py`). Other
  projects push to the same tap, so a rejected push rebases and retries.
- The formula uses Homebrew's newest Python (`python@3.14`), so CI tests the
  oldest supported Python, 3.11, and the newest, 3.14.

`CONTRIBUTING.md` lists the setup no file can do.

## Harness facts tack relies on

Verified 2026-09-27 against Claude Code 2.1.283 and codex-cli 0.155.1 and
their documentation. `doctor`'s checks encode these; a harness release that
changes one means a check changes.

- **Codex skills** load from `.agents/skills` in every directory from the
  working directory up to the repository root, then `~/.agents/skills`,
  `/etc/codex/skills`, and bundled system skills. `.codex/skills` is not read.
- **Claude Code skills** load from `.claude/skills` and `~/.claude/skills`, and
  follow symlinked directories (verified with a symlinked `.claude/skills`).
- **Claude Code reads `AGENTS.md` natively** only when no `CLAUDE.md` or
  `CLAUDE.local.md` exists in the working directory or above it. A
  `CLAUDE.md` containing `@AGENTS.md` loads it in every case and never twice.
- **Imports in `~/.claude/CLAUDE.md`** (e.g. `@~/.codex/AGENTS.md`) load
  without the external-import approval dialog that project files get.
- **Codex hooks** load from `~/.codex/hooks.json`, `~/.codex/config.toml`,
  `<repo>/.codex/hooks.json`, and `<repo>/.codex/config.toml`; project hooks
  only once the project is trusted. `hooks.json` has the same shape as the
  `hooks` block of Claude Code's `settings.json`.
- **Codex hook matchers** accept `Edit`/`Write` as aliases for `apply_patch`,
  but the payload differs: Codex sends `tool_name: "apply_patch"` with the
  patch in `tool_input.command`, where Claude Code sends
  `tool_input.file_path`.
- **Codex hook trust** is keyed on a hash of the hook definition. A new or
  changed definition needs one approval (`/hooks`); changing a script the hook
  calls does not.
- **Codex command hooks** have `command` (one shell string), `timeout`,
  `statusMessage`, `async` and `additionalContextLimit`, and no `args`. They
  run in the session's working directory, and nothing names the project
  root: Claude Code's `CLAUDE_PROJECT_DIR` has no Codex counterpart. The
  shell tool matches `Bash` in both harnesses, with the command in
  `tool_input.command`.

Plugin facts, verified 2026-10-05 against Claude Code 2.1.289 and
codex-cli 0.157.1, in a scratch `HOME`, and their documentation. Re-verified
2026-10-09 against Claude Code 2.1.289 and codex-cli 0.160.1 by
`tools/agent_facts.py` and by `tack sync`, `update` and `remove` in a
scratch `HOME`, all but the reserved names, Codex turning `commands/` into
skills, and symlinked plugin directories:

- **Claude Code plugins** are managed by `claude plugin` (`marketplace
  add|list|remove`, `install`, `uninstall`, `list`, `enable`, `disable`,
  `update`), each taking `--json`. `marketplace add <dir>` registers a
  `directory` marketplace in `extraKnownMarketplaces` of
  `~/.claude/settings.json` and in `~/.claude/plugins/known_marketplaces.json`;
  adding it again succeeds and changes nothing. Adding a directory whose
  catalog has the name of a marketplace registered from elsewhere also
  succeeds, and points that name at the new directory, so registering tack's
  marketplace over a foreign `tack` would take it over; tack doesn't (see
  [Plugin ownership](#plugin-ownership)). `install <p>@<m> --scope user`
  sets `enabledPlugins` in `settings.json` and records the install in
  `~/.claude/plugins/installed_plugins.json`; installing an installed plugin
  succeeds and changes nothing. `uninstall` of a plugin that isn't installed
  exits `1` (`failureCode` `not_installed`). `marketplace remove` uninstalls
  the marketplace's plugins. Claude Code rewrites `settings.json` itself.
- **Claude Code loads in place** a plugin whose catalog entry is a relative
  path in a marketplace added from a local directory (`plugin list --json`
  shows it as `readFromFolder`), so a change to its files reaches the next
  session with nothing to run. Its recorded version is `unknown` when neither
  the plugin nor the marketplace is a git repository. `install` also copies
  the plugin into `~/.claude/plugins/cache/<m>/<p>/<version>/`, the
  `installPath` that `plugin list` shows, and nothing refreshes that copy;
  Claude Code reads the folder, not the copy (`plugin details` lists a skill
  added to the folder after the install; seen 2026-10-09 in 2.1.289).
  `uninstall` leaves the copy, marked `.orphaned_at`, for Claude Code to
  clear.
- **Claude Code refuses reserved marketplace names** (`claude-plugins-official`
  and the other official ones) unless the marketplace is a GitHub source under
  `anthropics`, so a local copy of an official catalog can't be registered
  under its own name. One marketplace per name may be registered.
- **Codex plugins** are managed by `codex plugin` (`marketplace
  add|list|upgrade|remove`, `add`, `remove`, `list`), each taking `--json`
  and none taking `--scope` (their `--help`, re-checked 2026-10-09 against
  codex-cli 0.160.1); there is no command to enable or
  disable a plugin. `marketplace add <dir>`
  reads a Claude Code catalog (`.claude-plugin/marketplace.json`) as well as
  its own (`.agents/plugins/marketplace.json`), its own first when there are
  both, and records `[marketplaces.<name>]` with `source_type = "local"` in
  `~/.codex/config.toml`; adding it again reports `alreadyAdded`, and adding
  another directory under a registered name fails.
  `add <p>@<m>` copies the plugin into
  `~/.codex/plugins/cache/<m>/<p>/local/`, records `[plugins."<p>@<m>"]
  enabled = true`, and turns a Claude Code plugin's `commands/` into skills;
  it accepts a plugin with only `.claude-plugin/plugin.json`. Running `add`
  again refreshes the copy; changing the plugin's files doesn't. It also turns
  a plugin the user disabled back on (checked 2026-12-24 against codex-cli
  0.180.0, in a scratch `HOME`). `remove`
  succeeds whether or not the plugin is installed, and `marketplace remove`
  leaves the marketplace's plugins installed. Codex rewrites `config.toml`
  itself.
- **Symlinked plugin directories.** Claude Code and Codex installed a plugin whose
  directory in a local marketplace is a symlink to a directory outside it, but
  Claude Code's `plugin validate` says it dereferences only symlinks that stay
  inside the marketplace; tack doesn't rely on it (DEC-2).

Project plugin settings and plugin skills, verified 2026-10-25 against
Claude Code 2.1.310 and codex-cli 0.164.0, in a scratch `HOME`, and their
documentation; what the two CLIs report about project plugin settings is
checked by `tools/agent_facts.py` (2026-10-26, the same versions, with
Codex trust granted as a `[projects."<path>"]` table in the user's
`config.toml`; Claude Code's `plugin list` needed no trust step):

- **Claude Code project plugins.** `claude plugin install <p>@<m> --scope
  project` sets `"<p>@<m>": true` in `enabledPlugins` of the project's
  `.claude/settings.json`, and `marketplace add <dir> --scope project` adds
  the marketplace to its `extraKnownMarketplaces`; the install itself is
  this machine's, recorded in `~/.claude/plugins/installed_plugins.json`
  with the project's path. `plugin list --json` shows it with scope
  `project`, `enabled` and `projectEnabled` true when run in the project,
  false elsewhere. Committed, the setting turns the plugin on for the
  project's collaborators but doesn't download it: each installs it once
  (its documentation). For each plugin id, the most specific settings file
  that mentions it decides (the user's, then the project's, then
  `.claude/settings.local.json`), so a project's `false` turns off a plugin
  a user turned on. Project settings apply only once the folder is trusted.
- **Claude Code holds one install of a plugin per scope** (checked 2026-12-22
  against Claude Code 2.1.354 by `tools/agent_facts.py`). `install --scope
  user` of a plugin installed at project scope adds a user install, and
  `plugin list --json` lists the id once per scope. `uninstall` and `disable`
  at user scope fail when the plugin is installed only at project scope, and
  `uninstall` there leaves the project install in place. `marketplace remove`
  uninstalls the marketplace's plugins at every scope.
- **Codex project plugins.** Codex reads a project's `.codex/config.toml`
  only when the project is trusted. There, a `[marketplaces.<m>]` table
  registers a marketplace for that project (`plugin marketplace list` shows
  it there and nowhere else), and `[plugins."<p>@<m>"] enabled` overrides
  the user's `enabled` for an installed plugin, `true` over the user's
  `false` and `false` over `true`; a table without `enabled` changes
  nothing. It installs nothing: `codex plugin add` records the install in
  `~/.codex/config.toml` whatever directory it runs in, and a plugin the
  project turns on that isn't installed isn't listed. The repository
  marketplace its documentation names (`.agents/plugins/marketplace.json`
  at the repository's root, with `policy.installation`) isn't read by
  codex-cli 0.164.0's `plugin list` or `plugin marketplace list`.
- **Plugin skills.** Claude Code loads a plugin's skills from the
  directories under its `skills/`, and adds each directory its
  `plugin.json` `skills` field names (a string or a list): a directory of
  skills, or one holding `SKILL.md` itself (`"./"` for the plugin's root).
  It names each `<plugin>:<directory>`, a frontmatter `name` replacing the
  directory's (its documentation; seen as `humanizer:humanizer` for a
  plugin whose `skills` is `["./"]`). Codex's documentation has it
  discover skills under `skills/` and shows `"skills": "./skills/"`; it
  doesn't say whether other paths add to that, and tack reads them as
  Claude Code does (DEC-27).

Their output, verified 2026-10-05 against the same versions, in a
scratch `HOME`, and re-verified 2026-10-09 against Claude Code 2.1.289 and
codex-cli 0.160.1 as above, all but the stdin wait:

- **stdin.** Run with stdin an open pipe, `claude` waits three seconds for
  input and warns before it carries on; with stdin closed it doesn't.
- **No controlling terminal.** Every command below behaves the same when it
  runs in a session of its own, with no controlling terminal, as tack runs it
  (checked 2026-10-20 against Claude Code 2.1.302 and codex-cli
  0.163.0 by `tools/agent_facts.py`).
- **`claude plugin list --json`** prints an array, one object per installed
  plugin: `id` (`<name>@<marketplace>`), `scope` (`user`, `project`, `local`,
  or `synced` for claude.ai's), `enabled`, `version`, `installPath`, and for a
  plugin loaded in place `readFromFolder`. A plugin stays listed after its
  marketplace entry and directory are gone, and `uninstall` still removes it.
- **`claude plugin marketplace list --json`** prints an array of `name`,
  `source` (`directory`, `github`, `git`, …), `installLocation`, and for a
  `directory` marketplace `path`.
- **Claude Code's commands** (`marketplace add`, `install`, `uninstall`,
  `marketplace remove`) print one JSON object with `outcome` `ok` or `failed`,
  a `message`, and on failure a `failureCode`; a failure exits `1` and also
  writes `✘ …` to stderr. `marketplace remove` of a marketplace that isn't
  registered fails (`not_configured`), as `install` of a plugin the
  marketplace lacks, or from a marketplace that isn't registered, does
  (`not_found`).
- **`codex plugin list --json`** prints `{"installed": […], "available": […]}`;
  each installed plugin has `pluginId`, `name`, `marketplaceName`, `version`,
  `installed` and `enabled`. It lists only plugins of registered marketplaces
  whose catalog still has them: one left installed after its entry or its
  marketplace was removed is missing from the list (though still in
  `config.toml`), and `remove` still uninstalls it. Registering the
  marketplace again lists it again, still installed (checked
  2026-10-07 against codex-cli 0.160.1 by `tools/agent_facts.py`).
- **Codex's remote catalog.** `codex plugin list` reads every plugin of
  Codex's remote marketplace, `openai-curated-remote`, from a file under
  `~/.codex/cache/remote_plugin_catalog/`. On a signed-in setup the file was
  339 MB, and the list took 0.7 seconds and 787 MB of memory with it in place.
  tack had twice hung there on Codex shortly before the file was replaced, and
  not since: so Codex seems to download it again at times, and `list` to wait
  for that, though it wasn't seen doing so. With `--disable
  remote_plugin` it took 0.2 seconds and 46 MB, and left out only the plugins
  installed from `openai-curated-remote`. `plugin add`, `remove` and
  `marketplace` take the flag too, and nothing of it is saved to
  `config.toml`; an unknown feature name is an error (checked 2026-12-26
  against codex-cli 0.180.0; the name is in its source since at least 0.150.0).
- **`codex plugin marketplace list --json`** prints `{"marketplaces": […]}`,
  each with `name`, `root`, and `marketplaceSource` (`sourceType` `local` or
  `git`, and `source`, a path or URL).
- **Codex's commands** print a JSON object on success (`marketplace add`:
  `marketplaceName`, `installedRoot`, `alreadyAdded`; `add`: `pluginId`,
  `version`, `installedPath`). A failure exits `1`, prints nothing on stdout,
  and writes `Error: <message>` to stderr, as `add` of a plugin the
  marketplace lacks (or from a marketplace that isn't registered) and
  `marketplace remove` of one that isn't registered do.
- **The agents' own marketplaces**, the built-in `ignore_marketplaces`,
  seen 2026-10-09 in `plugin list --json` and `plugin marketplace list
  --json` on a signed-in setup, read only. Claude Code 2.1.289 lists
  claude.ai's synced plugins from `synced`, with scope `synced`; `inline` and
  `skills-dir` weren't seen, that setup having no such plugin (`claude plugin
  init`'s help names a plugin it scaffolds `<name>@skills-dir`). Claude Code
  2.1.354 and later list the plugins it ships as `<name>@builtin`, at scope
  `user` and without an `installPath`, even in a fresh `HOME` (checked
  2026-12-24 against 2.1.357). codex-cli 0.160.1 lists its own plugins from
  `openai-bundled`, `openai-curated-remote` and `openai-primary-runtime`,
  all three seen; `marketplace list` shows `openai-bundled` and
  `openai-primary-runtime` as `local` and leaves `openai-curated-remote`
  out. A marketplace the user added (`claude-plugins-official` among them)
  is listed under its own name in both. A fresh scratch `HOME` has none of
  the agents' own but `builtin`'s, the only ones `tools/agent_facts.py` can
  check.

Antigravity, verified 2026-12-29 against its CLI, `agy` 1.6.4: the plugin
facts in a scratch `HOME` (checked by `tools/agent_facts.py`, 2026-12-30, all
but the conversions and a plugin that starts turned off), the rest from its documentation and changelog, as
loading skills, rules or hooks needs a signed-in session. The Antigravity app
and IDE share `~/.gemini/config`.

- **Skills** load from `.agents/skills` in every directory from the working
  directory up to the repository root, `~/.gemini/config/skills`, and, since
  1.5.16, `~/.agents/skills`. On a name clash the first of these wins, and one
  skill loads. The CLI also reads `~/.gemini/antigravity-cli/skills` and
  `~/.gemini/skills`, which win over all of them. Symlinked skill directories
  are followed. A plugin's skills are named `<plugin>:<skill>`.
- **Instructions** load from `AGENTS.md` and `GEMINI.md` in the working
  directory and each one above it up to the repository root, and in their
  `.agents/`; from `.agents/rules/*.md`, which need frontmatter; and, for every
  project, from `AGENTS.md` and `GEMINI.md` in `~/.gemini` and
  `~/.gemini/config`. All of them load, a file reached twice only once.
  `CLAUDE.md` is never read. `@[label](path)` includes a file, in a project only
  one inside it; `@path` is only a reference. Its path is relative to the file
  it is in, and `~/` is the home directory (its documentation, re-read
  2026-12-30, which doesn't say whether an included file's own includes are
  followed; tack follows them, as it does Claude Code's imports). A file is cut
  at 24,000 bytes, its includes counted.
- **Hooks** load from `~/.gemini/config/hooks.json`, `.agents/hooks.json` and
  each plugin's `hooks.json`. The file is an object of named hooks, each with an
  optional `enabled` and its events: `PreToolUse` and `PostToolUse` hold
  `{matcher, hooks}` groups, and `SessionStart`, `PreInvocation`,
  `PostInvocation` and `Stop` hold the handlers directly. Tools have names of
  their own (`run_command` for `Bash`). A command runs in the directory of its
  `hooks.json` and gets the tool call as `toolCall.name` and `toolCall.args`.
  It blocks a call only by printing `{"decision": "deny"}` and exiting `0`; one
  that exits with an error, as a Claude Code or Codex hook may to block, is
  logged and the call goes ahead.
- **Plugins** are managed by `agy plugin` (`install`, `uninstall`, `list`,
  `enable`, `disable`, `validate`, `import`). It knows only Google's own two
  marketplaces, with no command to add one. `install <directory>` copies a
  plugin into `~/.gemini/config/plugins/<name>/`, by the `name` in its manifest:
  the first there is of `.antigravity-plugin/plugin.json`,
  `.gemini-plugin/plugin.json`, `plugin.json`, `gemini-extension.json` and
  `.claude-plugin/plugin.json`. The key counts in any case (`Name`), and the last
  one wins (tried by hand, 2026-12-30). One without a name, or that isn't valid JSON, is
  refused, even with a good one after it, as is a directory with only
  `.codex-plugin/plugin.json` or no manifest (re-checked 2026-12-30). It turns a
  Claude Code plugin's `commands/` into skills named `<plugin>-cmd-<command>`
  and converts its hooks. Installing again, or over a plugin of that name from
  anywhere else, replaces it whole without asking, an edited `mcp_config.json`
  included, and leaves it turned off if it was; a refused install leaves the old
  one. `uninstall` forgets that it was off. Where the file system ignores case,
  as on macOS, so does it: `install` replaces a plugin whose name differs only in
  case, and `uninstall` takes the name in any. A plugin whose MCP servers have variables to fill in starts
  turned off, by its changelog: `list` gave `enabled` for each one tried, signed
  out. Whether a plugin is on is kept in `~/.gemini/config/config.json`, by its
  name.
- **`agy plugin list --json`** prints an array, one object per plugin with
  `name`, `enabled`, `version` when it has one, `source` (`claude-code` or
  `antigravity`, the kind of manifest, not where it came from), `path`, and the
  names of its components. It leaves out built-in plugins and a project's
  (`.agents/plugins`), whatever directory it runs in. It took 0.4 seconds, and
  creates `~/.gemini/config` when it isn't there.
- **`install` and `uninstall`** take no `--json`. They exit `0` and print
  progress on stdout, or exit `1` with `Error: <message>` on stderr, as
  `uninstall` of a plugin that isn't installed does. `list` behaves the same
  with stdin closed and with no controlling terminal. None of the three, given
  a directory or a name, needs a sign-in.

## Implementation

- Python ≥ 3.11 (`tomllib`), packaged with uv and hatchling. Distribution name
  `tack-agents` (`tack` is taken on PyPI); the command is `tack`.
- Two dependencies, always installed: `textual` (the TUI) and `catkit-py`
  ([upgrading tack](#upgrading-tack), and the TUI's look). tack's Textual range
  stays within the one catkit-py supports. No TOML writer (see
  [Writing the manifest](#writing-the-manifest)), and git through
  `subprocess`.
- The TUI and the CLI call the same functions.
- Nothing in the test suite touches the real home directory, and no test runs a
  real agent: stand-in `claude`, `codex` and `agy` executables, first on
  `PATH`, behave as [Harness facts](#harness-facts-tack-relies-on) describes,
  and any real ones further along it are hidden. Nor does any reach the network
  or run a real installer.

## Open questions

- **MCP servers.** Deferred. Claude Code keeps user-level MCP servers in
  `~/.claude.json`, which running sessions rewrite wholesale, so tack would
  have to go through `claude mcp add/remove` rather than edit files; Codex
  keeps them in `config.toml`. Worth doing only with a way to express one
  server for both. A plugin carrying a `.mcp.json` is one such
  way: deploying it gives each agent the server.
- **Plugins one agent can't fully load.** Each agent loads only the parts of a
  plugin it supports (Codex's documentation lists skills, MCP servers, apps
  and hooks; Claude Code's adds commands, agents, LSP servers and more, and no
  apps; Antigravity loads skills, agents, rules, hooks and MCP servers, and
  turns commands into skills). Should `doctor` warn when a plugin has parts an
  agent it is deployed to ignores, as the skills question below asks for
  tools?
- **Harness-specific skills.** Some skills assume one agent's tools (e.g. a
  structured question tool). Per-skill `harnesses` covers deployment; should
  `bad-skill` also warn when a skill deployed to several agents names a tool
  only one has?
- **Renaming on collision.** Deselecting is the only remedy for now. Renaming
  a link would disagree with the skill's frontmatter `name`.
- **Global hook parity.** Installer-owned hooks make `hook-one-harness`
  noisy at user level; it may need an ignore list like skills do.
