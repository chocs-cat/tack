<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/chocs-cat/tack/master/docs/logo-dark.svg">
  <img alt="tack" src="https://raw.githubusercontent.com/chocs-cat/tack/master/docs/logo-light.svg" height="64">
</picture>

tack makes your coding agents interchangeable: whether you start Claude Code,
Codex or Antigravity, you get the same skills and instructions, globally and in
your projects, and the same plugins. Claude Code and Codex share hooks as well.

It works at two scopes:

| | **Global** (the user level) | **Projects** |
|---|---|---|
| Covers | What your agents have everywhere | What a repository gives any agent that opens it |
| Decided by | You, in one manifest, `tack.toml` | The repository's own committed files |
| tack | **manages** it: installs, updates and removes | **checks** it, and fixes it when asked, never committing |
| Commands | `sync`, `status`, `outdated`, `update`, `add`, `remove`, `doctor` | `status`, `doctor`, `fix` |

A bare `tack` opens [a TUI](#the-tui) over the same operations, with every
action previewed before it runs.

## Install

tack runs on macOS and Linux and needs git. Install it one of two ways;
either gives you the `tack` command.

### Homebrew

```sh
brew tap chocs-cat/tap
brew trust chocs-cat/tap
brew install chocs-cat/tap/tack
```

The formula lives in the `chocs-cat/tap` tap and brings its own Python.
Homebrew loads formulae from a third-party tap only once you trust it.

### PyPI

```sh
uv tool install tack-agents
```

This installs the `tack-agents` package from PyPI (`tack` is taken there)
into its own environment. It needs Python 3.11 or later;
`pipx install tack-agents` works the same way.

### Upgrading

```sh
tack upgrade --dry-run    # the commands it would run
tack upgrade
```

`tack upgrade` upgrades tack with the tool that installed it: Homebrew (`brew
update`, then `brew upgrade`), `uv tool`, pipx or pip. It first looks for the
newest version that install can get, in the tap's formula for Homebrew and on
PyPI for the others, and runs nothing when there is none newer, or when it can't
find out (it then shows the commands to run by hand). Any other install, such as
an editable one, one from git or a one-off `uvx` run, is told why and what to do
instead. It reads no manifest, so a tack too old for yours can still upgrade.

It exits `1` when it can't upgrade, the installer fails, or the old version is
still there afterwards (a pinned install, for one). `--json` gives `{action,
commands, before, after, latest, via, error}`, and the installer's output goes
to stderr. tack's plugin follows on your next `tack` run in a terminal, or
`tack sync`.

`tack update` is a different command: it moves your sources' pins.

tack also notices new releases. When you use it in a terminal it looks for one
at most once a day, in the background and in the same place as `tack upgrade`,
and says so in one line after a command, also once a day. The TUI shows a notice
when it starts, and the new version stays in its title. tack never upgrades by
itself. Scripts and `--json` runs neither look nor say anything, nor does an
install tack can't upgrade. To turn it off (`tack upgrade` still works):

```sh
tack config set upgrade.check false
```

In the TUI, `U` upgrades tack, whether or not there is a notice. It shows the
commands and runs them once you confirm, in the terminal, so an installer can ask
for your password. It first waits for what the TUI is doing. Then tack restarts as
the new version, with the same manifest and in the same folder; after a failed
upgrade the TUI says why and carries on.

## Use

In a repository, with nothing configured, `tack doctor` says what an agent
can't see there and gives the command that fixes it:

```sh
tack                      # the TUI (see below)
tack status               # Global: what is deployed where. Projects: which are in step
tack doctor               # what is wrong in each scope, and what fixes it
```

**Global**, from the manifest:

```sh
tack add --shipped        # tack's own skills, as a plugin (see Agent skills)
tack add https://github.com/cloudflare/skills.git --skill wrangler
tack add https://github.com/anthropics/claude-plugins-official.git --plugin skill-creator
tack sync --dry-run       # what would change
tack sync                 # fetch pinned sources, link skills into each installed agent
tack outdated --diff      # what upstream changed in the skills and plugins you deploy
tack update cloudflare    # take it: move the pin, then sync
tack remove cloudflare    # its table, pin, links, checkout and plugin clones
```

**Projects**, from their own files:

```sh
tack config set projects.roots --add ~/Code   # check every repository under ~/Code too
tack doctor --projects-only
tack fix                  # fix the project you are in (see Fixing a project)
```

`tack config get` lists the [settings](#settings), and `tack upgrade` upgrades
tack itself.

### The TUI

`tack` opens on two views, one per scope. Each says how many things need
attention in the other: errors and warnings count, a source that is only behind
upstream doesn't.

- **Global** has three tabs. *Skills & Plugins* (`1`) shows each one's state in
  each agent, *Sources* (`2`) what changed upstream or is uncommitted, and
  *Checks* (`3`) what is wrong.
- **Projects** (`4`) shows whether each project's instructions, skills, hooks
  and plugins are in step, those that need attention first.

A problem is worded by what it does to your agents, with the key that fixes it
or what to do by hand. A state has a glyph as well as a colour: `✓` fine, `!` needs
attention, `✗` an error, `◐` under way, `○` for information.

The footer shows the keys most useful where you are, as many as fit, and `?` lists
them all:

| Key | Where | What it does |
|---|---|---|
| `s` | Global | Sync. |
| `u`, `a`, `x` | Sources | Update, add or remove a source. |
| `p` | Sources | Show the upstream diff in your pager. |
| `space`, `g`, `o` | Skills & Plugins | Fold a source, group by source or not, sort by the next column (`O` reverses). |
| `f`, `F` | Projects | Fix all of a project, or one thing. |
| `c` | Projects | Choose the folders that hold your projects, while none are chosen. |
| `,`, `r`, `U`, `?`, `q` | Everywhere | Settings, refresh, upgrade tack, every key, quit. |

Every change but the theme is shown first, titled with what it acts on (Global, the
project or `tack.toml`), and made once you confirm. The keys in the footer and in a
dialog can be clicked too.

There is a dark and a light theme: press `ctrl+p` and choose *Theme*. tack starts in
the dark one until you pick: a pick is saved in `tack.toml` at once, without a preview, so
it follows your manifest to your other machines.

## Global

### Sources

Sources live in `~/.config/tack/tack.toml` (or `$TACK_CONFIG/tack.toml`).
Each `[[source]]` selects skills and, optionally, plugins:

| Source field | Default | Meaning |
|---|---|---|
| `name` | required | A unique source name. |
| `path` / `git` / `shipped` | required | Exactly one: a local directory, a git clone URL, or `true` for [tack's own plugin](#agent-skills). |
| `ref` | remote's default branch | The branch or tag a git source follows. |
| `subdir` | `skills` | The skills directory, relative to the source root. |
| `skills` | `"*"` | All skills, or a list of names and `{ name = "a", harnesses = ["codex"] }` tables. `[]` selects none and needs no skills directory, only the source root. |
| `plugins` | `[]` | Plugins from the source's catalog: `"*"`, or a list shaped like `skills`. Only the built-in agents, `claude-code`, `codex` and `antigravity`, take plugins. |
| `harnesses` | every installed agent | The agents the whole source goes to; a skill or plugin entry may limit itself further. Naming one [requires it](#which-agents). An empty list is an error. |
| `autocommit` / `autopush` | `false` | Commit a path source's skill edits when tack changes things, and optionally push them. |

A `path` source with `autocommit = true` (and `autopush`) has its skill edits
committed, and pushed, whenever a command that changes things runs.

### Which agents

What has no `harnesses` goes to every agent this machine has: one whose CLI
(`claude`, `codex` or `agy`) is on `PATH`, or whose own folder (`~/.claude`,
`~/.codex` or `~/.gemini/config`) exists and holds more than its skills
directory. So one manifest
suits machines with different agents. An agent that isn't installed is passed
over: tack creates nothing for it and reports nothing. One you install later
gets everything at the next `tack sync`, and what tack deployed to one that has
since gone stays until you deselect it.

Naming an agent in `harnesses` requires it: tack deploys there and checks it
whether or not it is installed. So a list of every agent isn't the same as no
list. tack 0.12 and older refuse a manifest that names `antigravity`, so upgrade
every machine that shares one.

| Agent | Name in `harnesses` | Skills are linked into | Instructions file |
|---|---|---|---|
| Claude Code | `claude-code` | `~/.claude/skills` | `~/.claude/CLAUDE.md` |
| Codex | `codex` | `~/.agents/skills` | `~/.codex/AGENTS.md` |
| Antigravity | `antigravity` | `~/.gemini/config/skills` | `AGENTS.md` and `GEMINI.md`, in `~/.gemini` and `~/.gemini/config` |

Antigravity gets skills and [plugins](#plugins-in-antigravity), and has its
instructions checked. Its hooks are checked but never copied: `tack doctor` notes
each one that runs there and in no other agent, or the other way round, and
[making it work](#hooks-in-antigravity) is up to you.

Antigravity also reads Codex's skills directory, so it sees a skill you limited
to Codex. tack can't prevent that: `tack status` shows the skill as `shared`
there, and `tack doctor` notes it as `shared-skill` (info). Neither counts as a
problem.

### Plugins

For a source that supplies only plugins, which `tack add … --plugin
skill-creator` writes:

```toml
[[source]]
name = "claude-plugins-official"
git = "https://github.com/anthropics/claude-plugins-official.git"
skills = []
plugins = ["skill-creator"]
```

The source's catalog is `.claude-plugin/marketplace.json`, or
`.agents/plugins/marketplace.json` if the first is absent. A plugin whose
files are inside the source is copied from it. One whose catalog entry
names another git repository and a commit (`url`, `github` or
`git-subdir`) is cloned into `$XDG_DATA_HOME/tack/plugins/<source>/<plugin>/`
(by default under `~/.local/share`) and checked out at that commit, so the
source's pin pins it too: `sync` reports its `clone` and `checkout`, and an
`update` that moves the commit checks the clone out again. A clone with
local changes, or something else in its place, is a `source` problem (exit
`1`), left alone, and its plugin stays as it was; a clone that has gone
missing is cloned again. A dry run clones nothing, so it lists no copy or
install for a plugin not yet cloned.

`sync` copies selected plugins into a local marketplace named `tack`, then
registers it and installs `<name>@tack` through `claude plugin` and `codex
plugin`; [Antigravity](#plugins-in-antigravity) installs each copy by itself.
An agent's CLI is needed on `PATH` only when a selected plugin
targets that agent; a missing CLI or a failed command is an `agent` problem
(exit `1`), and skills and the other agents' plugins still deploy. When a
source's plugins go to no agent here, `sync` says so in a note, with the CLI
that is missing. Changed files are copied again, with Codex and Antigravity
reinstalled; Claude Code loads tack's copy in place. A plugin turned off in Codex is reinstalled
only once you turn it on, since reinstalling would turn it on. Deselected
plugins are uninstalled, including through `tack remove`.

`tack add SOURCE --plugin P…` selects plugins from the source's catalog,
each name once in the order given; without `--skill` it writes `skills = []`,
so the source deploys only those plugins and needs no skills directory.
`add` refuses (exit `2`, nothing written) a `--plugin` the catalog doesn't
have (or a source with no catalog, or a broken one, with its error), one
`sync` couldn't deploy (a source tack can't pin, or files that can't be
read), giving the reason `sync` would, and one another source already
selects. A plugin from another repository is checked by its catalog entry
alone, even with a clone already there; the `sync` that follows clones it
and reports a clone or copy that fails (exit `1`, the table written).
Without `--plugin`, refusing a source with no skills lists the plugins
`--plugin` would accept. A dry run of a git source doesn't clone it, so it
checks neither its skills nor its plugins. `plugins = "*"` is written by
hand.

`tack sync --dry-run` lists the commands as `would run` and writes nothing;
`--json` includes the command lines and harnesses in its changes. tack never
enables or disables plugins, and a source sync can't reach keeps its
existing plugins. A sync with no plugin selections, marketplace directory,
or recorded installs runs no agent CLI. Beyond `add`, plugin selections are
edited by hand. The TUI's Skills & Plugins tab shows each selected plugin's
state in each agent, and what is wrong with it.

`tack status` shows each selected plugin's state in each agent it targets,
read through `claude plugin list`, `codex plugin list` (and their
`marketplace list`) and `agy plugin list`, which it runs only for an agent a selected plugin
targets; it changes nothing. A plugin is in the first of these that applies:

- `collision`: two sources select the name; tack deploys neither.
- `unavailable`: the agent's CLI isn't on `PATH`, or listing its plugins fails or
  takes more than 15 seconds.
- `conflict`: the agent has a marketplace named `tack` that isn't tack's, or
  Antigravity has a plugin of that name that tack didn't install.
- `missing`: not installed.
- `disabled`: installed, but turned off in the agent; tack leaves it off.
- `stale`: tack's copy, or Codex's or Antigravity's, predates the plugin's files;
  `sync` refreshes it.
- `installed`: installed from tack's marketplace, enabled, and current.

Plugins are read from their source as it is now: for a source whose own
state isn't `ok`, `sync` first holds it or checks out its pin.

`tack status --json` adds `plugins`, one object per selected plugin with
`name`, `source`, `harnesses` (agent → state), `version`, `path` (its
copy in tack's marketplace, or null) and `repository`: for a plugin from
another repository, its `url`, `path` (a `git-subdir`'s, or null),
`commit`, `clone` (where tack keeps its clone) and the clone's `state`
(`in the way`, `not cloned`, `local changes`, `off its commit` or `ok`);
null for any other plugin. It also gives each source `plugins`, the names
it selects.

`tack outdated` compares a git source's selected plugins between its pin and
the tip, from its catalog at each end: each one *modified* (its catalog
entry changed, or a file under its directory), *added* or *removed*, with
its version at each end (`plugins modified: a (1.0 -> 1.1)`); the commits
it lists include those touching selected plugins; and `--diff` adds each
changed plugin's diff after the skills', its files and then its catalog
entry. For a plugin from another repository whose entry moved to another
commit of the same repository, `--diff` follows the entry's diff with the
repository's diff between the two commits (headed `a/<plugin>@<commit>/`),
fetched into the plugin's clone; `outdated` never clones one, checks one
out or moves it, so a plugin without a clone gets a line saying so (`tack
sync` clones it), as does a fetch that fails. A catalog broken at either
end leaves the plugins uncompared and says why. `--json` gives each source `plugins` (`name`, `change`, and `version`
as `{"from", "to"}`) and `plugins_error` (null unless the catalog is
broken), and each commit `plugins`. A source that selects no plugins is
reported as before. `tack update` then takes the change: tack's copy is
refreshed and the plugin reinstalled in Codex and Antigravity.

#### Plugins in Antigravity

Antigravity registers no marketplace, so tack runs `agy plugin install` on its
copy of each plugin. What differs there:

- **No `@tack`.** A plugin is just `<name>`, and only tack's own record
  (`~/.local/state/tack/state.json`) says that tack installed it.
- **A plugin you installed there yourself is never replaced.** If you select one
  of the same name, `sync` reports a `conflict` and leaves yours alone. Uninstall
  it (`agy plugin uninstall NAME`) and sync again to get tack's. If `state.json`
  is lost, tack's own plugins there become conflicts too, cleared the same way.
- **Not every plugin fits.** Antigravity goes by the first manifest it finds of
  `.antigravity-plugin/plugin.json`, `.gemini-plugin/plugin.json`, `plugin.json`,
  `gemini-extension.json` and `.claude-plugin/plugin.json`, which has to give the
  plugin the name its catalog does. `sync` reports one that doesn't fit, and still
  installs it in the other agents; limit its `harnesses` to those to settle it.
  One that used to fit is left there as it was.
- **A plugin you turned off there** is still brought up to date, and stays off.
  One with settings to fill in may start turned off, until you turn it on.

### What `tack doctor` checks globally

It reports skills that are missing, broken, out of date or installed by hand;
instruction files that give your agents different instructions
(`instructions-split`, once for each agent out of step with the others); skills
[Antigravity sees](#which-agents) though they are Codex's; hooks that don't
run in every agent; and sources with pending edits. For plugins, it lists
each agent's (with the same `list` commands, for each whose CLI
is on `PATH`), whether or not the manifest selects any; `--projects-only` runs
none. A finding about an agent's plugins names the agent:

- `not-synced` (warn): a selected plugin that is `missing`, `disabled` or
  `stale` in an agent, or that an agent can't take (`unavailable`,
  `conflict`); a listed plugin the source's catalog lacks, one tack can't
  deploy, or can't deploy [to Antigravity](#plugins-in-antigravity), a broken catalog, a plugin whose files can't be read, so that
  `sync` can't copy it (at its directory, with the reason `sync` gives), or
  one whose clone is in the way or has local changes (at the clone); one
  of tack's plugins that `sync` would uninstall.
- `name-collision` (error): two sources select the same plugin name.
- `duplicate-plugin` (warn): a plugin tack deploys to an agent is also
  installed there from another marketplace, so the agent loads both.
- `duplicate-plugin-skill` (warn): a plugin tack deploys to an agent carries
  a skill tack also links there, so the agent loads it twice (`wrangler` and
  `cf:wrangler`). For Antigravity, a skill linked for Codex counts too. It is located at the plugin's directory and reads only the
  manifest and files, so it needs no agent CLI. The fix is a manifest edit:
  `skills = []` for the source, or deselect the plugin or the skill.
- `unmanaged-plugin` (info): a plugin installed from another marketplace, by
  hand or by another manager; selecting it from its source keeps it the same
  across agents and machines. In Antigravity, any plugin tack didn't install:
  uninstall it there before you select it.

An agent's problem is a finding wherever `sync` reports it: a CLI that isn't
on `PATH` when a selected plugin targets that agent, a failing `list`
whenever `sync` would run that agent at all (a selected plugin targets it,
tack has recorded installs there, or, but for Antigravity, tack's marketplace
exists), and a foreign `tack` marketplace when a selected plugin targets the agent or tack
has recorded installs there. Its finding names the plugins it stops that
have no finding of their own, or says only what is wrong with the agent.

## Projects

### Which projects

`tack status`, `tack doctor` and the TUI cover the repository you are in, and
every git repository under `projects.roots`, each once. A repository under
`projects.exclude` is left out, even when you are in it or list it as a root. With
`projects.owners` set, so is a clone of someone else's project; tack says how
many it skipped. `tack doctor PATH…` checks the projects you name instead, a
clone included, and `--global-only` leaves projects out.

### What tack checks

| Id | What is wrong | Fix |
|---|---|---|
| `agents-md-missing` | Codex gets no instructions, and neither does Antigravity unless a `GEMINI.md` gives it some: `CLAUDE.md` has some, but there is no `AGENTS.md`. | `agents-md` |
| `gemini-md-only` | Claude Code and Codex get no instructions: only `GEMINI.md` has some. | `agents-md` |
| `gemini-md-split` | `GEMINI.md` says something `AGENTS.md` or `CLAUDE.md` doesn't, so another agent misses it. | |
| `claude-md-no-import` | `CLAUDE.md` doesn't import `AGENTS.md`, so the two will drift. | `agents-md` |
| `local-md-suppresses-agents` | Claude Code reads `CLAUDE.local.md` but not `AGENTS.md`, which nothing imports. | `agents-md` |
| `instructions-untracked` | One instruction file is committed and the other isn't. | |
| `codex-skills-dir`, `claude-only-skills`, `codex-only-skills` | An agent can't see a skill. | `skills-dir` |
| `duplicate-skill-copies` | Claude Code and the others load separate copies of a skill. | `skills-dir` |
| `hook-one-harness`, `hook-mismatch` | A hook runs in only one of Claude Code and Codex, or differently in each. With Antigravity installed, `hook-one-harness` also notes a hook that runs there and in neither of the others, or the other way round; that one is information only, with no fix. | `hooks` |
| `hook-hardcoded-home` | A hook names a home directory, so it breaks elsewhere. | |
| `plugin-one-harness` | A plugin is turned on or off for only one of Claude Code and Codex. | |
| `unreadable-file` | A hook or plugin settings file doesn't parse. | |

`agents-md` makes `CLAUDE.md` import `AGENTS.md`, moving the instructions there
from `CLAUDE.md`, or from a `GEMINI.md` that is the only file with any. `skills-dir` makes
`.claude/skills` a link to `.agents/skills`, and `hooks` registers each hook for
both Claude Code and Codex. Antigravity reads a project's `AGENTS.md` and
`.agents/skills`, as Codex does.

Antigravity also reads `GEMINI.md`, which the others don't. tack doesn't merge one
that stands beside another instructions file, since it can't tell which text should
win: put what every agent needs in `AGENTS.md`, move what is for Antigravity only to
a rule in `.agents/rules/`, and delete `GEMINI.md`.

`plugin-one-harness` compares the plugin settings a project commits:
`enabledPlugins` in `.claude/settings.json` against `enabled` in each
`[plugins."<name>@<marketplace>"]` table of `.codex/config.toml`, matching
a plugin by its name whichever marketplace each agent calls it from. A
plugin one file turns on or off and the other sets differently, or not at
all, is reported at the file that turns it on (or off, against nothing),
naming that agent, with what to add to the other file. It reads only those
two files and runs no agent. There is no `tack fix` for it: only you know the other agent's name for the
marketplace. A settings file that can't be parsed is `unreadable-file`, and
the project's plugin settings go unchecked until it is fixed.

#### Hooks in Antigravity

`tack fix` never writes Antigravity's hook file, `.agents/hooks.json`. A hook copied
there would look like protection and give none: its events, tool names (`run_command`
for `Bash`) and payload (`toolCall.name`, `toolCall.args`) are its own. To block a
command there, a hook script has to print `{"decision": "deny"}` and exit `0`; one
that exits with an error, as it may in Claude Code and Codex, blocks nothing. Once
your script does that, register it by hand.

### Fixing a project

```sh
tack fix --dry-run              # the diff of every fix for the repository you are in
tack fix ~/Code/app             # another project; shows the diff, then asks
tack fix ~/Code/app agents-md   # only this fix
tack fix ~/Code/app hooks --from claude-code   # whose version wins where hooks differ
```

`tack fix` applies the fixes `tack doctor` names for a project. It stages what
it changes and never commits there, so you have one change to review and
commit. A fix that can't be applied safely changes nothing and says
why (exit `1`) while the others go ahead, and findings with no fix are listed
as left to do by hand.

In a terminal it asks before changing anything; `--yes` skips the question.
Scripts and `--json` runs are never asked. `--json` adds `project` and
`by_hand`, the findings with no fix, to what the other changing commands give.
The command's old form, `tack scaffold FIX PATH`, still works.

## For scripts

Every command takes `--json`. `tack doctor` exits `1` when there is an error
or a warning; `tack status` exits `0` whatever it finds. A finding has:

| Field | Value |
|---|---|
| `id`, `severity` | What kind it is, and `error`, `warn` or `info`. |
| `message` | The problem and, without a `command`, what to do by hand. |
| `path`, `harness` | The file or directory and the agent it is about, or null. |
| `project` | The project's path; null for a global finding. |
| `fix` | The `tack fix` fix for it, or null. |
| `area` | `instructions`, `skills`, `plugins`, `hooks` or `sources`. |
| `command` | The tack command that makes the finding go away, a list of arguments to run as it is from any directory. Null when there is none, or when you have a choice to make first (`hooks --from`, `sync --adopt`). |

`doctor --json` gives `findings`, with `projects` and `clones`, the paths
checked and skipped. `status --json` gives `projects`, each with its `path` and
its `findings`, and `clones`, beside its `sources`, `skills` and `plugins`.

## Settings

`tack config` reads and changes the settings the TUI's Settings screen
edits, and its theme; skill and plugin selections, `ignore_marketplaces`,
harness paths and new harnesses are edited by hand.

| Key | Value |
|---|---|
| `after_save` | A command run after tack writes the manifest or the lockfile; `{path}` is the file. |
| `tui.group_by_source` | `true` or `false` |
| `tui.theme` | `dark` or `light`: the theme the TUI starts in. |
| `plugin.offer` | `true` or `false`: whether tack offers [its own plugin](#agent-skills). |
| `upgrade.check` | `true` or `false`: whether tack [looks for its own new releases](#upgrading). |
| `projects.roots`, `projects.exclude` | A list of paths. |
| `projects.owners` | A list. |
| `harness.<name>.ignore` | A list, without the built-in entries. |
| `source.<name>.ref` | A string (git sources). |
| `source.<name>.subdir` | A string. |
| `source.<name>.harnesses` | A list of harnesses, [each required](#which-agents); without one, the installed agents. |
| `source.<name>.autocommit`, `source.<name>.autopush` | `true` or `false` (path sources). |

`tack config get KEY` prints the bare value in effect, a list one entry per
line; `--json` gives `{"key", "value", "set"}`, where `set` says whether the
manifest has the key, and without a key `{"settings": […]}`. `tack config
set KEY VALUE…` replaces the value, for a list with all the values given;
`--add` and `--remove` change a list's entries instead. A path is relative to
the current directory and written with `~` when it is under your home
directory. `tack config unset KEY` removes the key, as does setting a value
to its default, except for `harnesses`: a list of every agent is written, and
only `unset` goes back to the installed ones. Both take `--dry-run`, which
shows the manifest's diff, and refuse a value that would make the manifest invalid (exit `2`, nothing
written). Neither syncs or auto-commits: when the change affects what is
deployed, a note names the command that applies it, `tack sync`, or `tack
update <source>` for a `ref`.

Built-in harnesses need no table; `[harness.claude-code]`, `[harness.codex]` or
`[harness.antigravity]` appears only to change a setting. `instructions` is the
user instructions file the agent reads, or a list when it reads several, as
Antigravity does. Claude Code's and Codex's `ignore_marketplaces` lists
marketplaces whose plugins belong to the agent or to another program, which
`doctor` doesn't report as unmanaged; it adds to the built-in list (Claude
Code's `builtin`, `inline`, `skills-dir` and `synced`; Codex's
`openai-bundled`, `openai-curated-remote` and `openai-primary-runtime`). Only
these two harnesses take it:

```toml
[harness.claude-code]
ignore_marketplaces = ["company-tools"]
```

## Agent skills

tack's package carries two skills for coding agents, as one plugin named
`tack`:

- [`tack`](src/tack/plugin/skills/tack/SKILL.md) teaches them to run tack for you through
  its `--json` CLI.
- [`instructions-setup`](src/tack/plugin/skills/instructions-setup/SKILL.md) sets up, or
  reorganizes, a project's agent instructions: `AGENTS.md` as the one
  instructions file, `CLAUDE.md` importing it, project skills in
  `.agents/skills`. It applies that layout with
  `tack fix` and checks it with `tack doctor`.

tack offers it the first time you open the TUI or run a command in a
terminal: install, not now, or don't ask again. Or deploy it yourself:

```sh
tack add --shipped        # adds the source below, then syncs
tack remove tack          # takes it out again
```

```toml
[[source]]
name = "tack"
shipped = true
```

Claude Code and Codex install it as `tack@tack`, and Antigravity as `tack`, straight from the installed
tack, so the skills always describe the commands you have. It has no pin and
`outdated` and `update` don't take it: upgrading tack is what updates it. The
entry takes only `name` and `harnesses` beside `shipped`, and a manifest has at
most one. An agent whose CLI isn't on `PATH` is passed over, unless
`harnesses` names it. `status --json` gives its `kind` as `shipped` and its
`version` (null for other sources). An older tack refuses a manifest with
`shipped`, so upgrade every machine that shares one.

### What tack does by itself

When the TUI starts, and before a command you run in a terminal (without
`--json` or `--dry-run`, and with stdin, stdout and stderr all terminals),
tack looks after this plugin and nothing else: it syncs no other source and
commits nothing.

- **Offers it** while the manifest doesn't have it: the TUI at each start, a
  command at most once a day. "Don't ask again" sets `[plugin] offer = false`,
  as does `tack remove tack`. It doesn't ask when none of `claude`, `codex` and
  `agy` is on `PATH`, or when another source already uses the name `tack`.
- **Switches to it** a manifest that takes the skills from this repository
  (`tack add https://github.com/chocs-cat/tack.git`), without asking, and says
  so in one line. The plugin is installed first; if that fails, the old source
  stays as it was. A source that also targets a harness without plugins, or
  Antigravity where `agy` isn't on `PATH`, is left alone.
- **Refreshes it** after you upgrade tack, in each agent where it is
  installed; one you turned off in an agent stays off. Only the tack that last
  deployed the plugin does this, so trying a second copy of tack doesn't
  replace your skills; its own `tack sync` takes the plugin over.

A failure is one line on stderr (a notification in the TUI), the command runs
as usual, and tack tries again next time. Scripts and agents never trigger any
of this; `tack sync` deploys and refreshes the plugin for them.

## Development

```sh
uv sync
uv run tack …             # the checkout, not an installed copy
uv run pytest && uv run ruff check . && uv run ruff format --check . && uv run ty check
```

[CONTRIBUTING.md](CONTRIBUTING.md) has the commit convention and how releases
are cut.

## License

MIT; see [LICENSE](LICENSE).
