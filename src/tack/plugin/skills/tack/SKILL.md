---
name: tack
description: "Run the `tack` CLI, which makes your coding agents interchangeable: whether you start Claude Code, Codex or Antigravity, you get the same skills and instructions, globally and in your projects. Global: deploy skills and plugins from one manifest (`~/.config/tack/tack.toml`) of sources (your own directories and pinned git repos), add or remove a source, change a setting, see what is deployed where, take upstream changes. Projects: check that every agent sees the same instructions (AGENTS.md / CLAUDE.md / GEMINI.md), and skills (.agents/skills / .claude/skills), and Claude Code and Codex the same hooks and plugins, and fix it. Use this whenever the user wants to install, deploy, add, remove, update or sync skills or plugins, asks why a skill doesn't show up in one agent, what skills are installed or where one comes from, creates a new skill in a skills repo tack deploys, mentions tack.toml or tack.lock, or wants a repo checked or fixed so its agents read the same instructions, skills and hooks."
---

# tack

tack makes your coding agents interchangeable: whether you start Claude Code,
Codex or Antigravity, you get the same skills and instructions, globally and in
your projects, and the same plugins. Claude Code and Codex share hooks as well. It
works at two scopes:

- **Global**, what the user's agents have everywhere. tack *manages* it: it
  installs, updates and removes **skills** and **plugins** as one manifest of
  **sources** says, in each agent (a *harness*: `claude-code`, `codex` and
  `antigravity` are built in). Antigravity's hooks are checked, never copied.
- **Projects**, what a repository gives any agent that opens it. The
  repository's own committed files decide that; tack *checks* them, and changes
  them only through `tack fix`, never committing.

The words it uses:

- A **source** is a `path` (a local directory the user edits, linked in
  place) or a `git` repository (cloned by tack, pinned to a commit). One more
  kind, `shipped = true`, is tack's own plugin (these skills), taken from the
  installed tack: it has no pin, and upgrading tack is what updates it.
- A **skill** is a directory holding `SKILL.md`, inside the source's `subdir`
  (`skills/` by default). Its directory name is its name.
- A **deployment** is a symlink `<harness skills dir>/<name> -> <skill dir>`:
  `~/.claude/skills/<name>` for Claude Code, `~/.agents/skills/<name>` for
  Codex, `~/.gemini/config/skills/<name>` for Antigravity.
- A **plugin** is a bundle listed in a source's catalog at
  `.claude-plugin/marketplace.json`, else `.agents/plugins/marketplace.json`.
  tack copies it into its own `tack` marketplace and installs `<name>@tack`
  through each agent's CLI. Only the built-in harnesses take plugins, and
  Antigravity differs: see [Plugins in Antigravity](#plugins-in-antigravity).

**Use the CLI with `--json`, not the TUI.** A bare `tack` opens a TUI for the
human (outside a terminal it prints the usage and exits `2`). Every command
takes `--json` and `--config DIR`. Exit codes: `0` success or nothing to
report, `1` findings or a partial failure, `2` a usage or configuration
error, such as a manifest or lockfile tack can't write (nothing was changed),
`130` interrupted by Ctrl-C (what was finished stays; run it again).

## Files

| File | Where | Who writes it |
|---|---|---|
| Manifest `tack.toml` | `$TACK_CONFIG/tack.toml`, else `~/.config/tack/tack.toml` | the user, or `tack add`/`remove`/`config` |
| Lockfile `tack.lock` | beside the manifest | tack only: never edit it |
| Git checkouts | `$XDG_DATA_HOME/tack/sources/<source>/` (`~/.local/share/tack/…`) | tack only |
| Plugin marketplace | `$XDG_DATA_HOME/tack/marketplace/` | tack only |
| Plugins' clones | `$XDG_DATA_HOME/tack/plugins/<source>/<plugin>/` | tack only |
| Ownership record | `$XDG_STATE_HOME/tack/state.json` | tack only |

After tack changes the manifest or the lockfile it runs the manifest's
`after_save` command, if there is one (often a dotfiles tool picking up the
change). Mention that when you report a change.

Never edit a skill through a git source's checkout (or a harness link that
points into one): tack owns those, and `sync` refuses to move a checkout with
local changes. The user's own skills live in `path` sources; edit them there.

## Look before acting

```sh
tack status --json            # Global: sources, skills and plugins; Projects: each one's findings
tack doctor --json            # what is wrong in both scopes (--global-only, --projects-only)
tack doctor --json ~/Code/app # one project (or every one in a directory)
tack outdated --json          # how far each git source is behind upstream
tack outdated SOURCE --diff   # the diff of the skills and plugins that changed
tack config get --json        # the manifest's settings (value in effect; set: whether the manifest has the key)
```

`status` and `doctor` cover the same projects: the repository you are in, and
those under `projects.roots`, but not one under `projects.exclude`, or a clone of someone
else's when `projects.owners` is set. `clones` lists the clones skipped;
naming one to `doctor` checks it.

### Findings

`doctor --json` gives `findings`, and `status --json` gives `projects`, each
with its `path` and its `findings` (`status` runs only the project checks).
`doctor` exits `1` on any error or warning, `status` always `0`. A finding has a
stable `id`, a `severity` (`error`, `warn`, `info`), a `message`, the `path` and
the `harness` it is about, its `project` (null for a global one), its `area`
(`instructions`, `skills`, `plugins`, `hooks` or `sources`), the `fix` that
`tack fix` applies, where one exists, and its `command`:

- **A list**: the tack command that makes the finding go away, to run as it is
  from any directory. Show the user what it would do (`--dry-run`) and, once
  they agree, run it, adding `--yes` to a `tack fix`.
- **Null**: tack can't fix it, or the user has a choice to make first. Ask
  them; `message` says what to do by hand, or names the command and the choice
  (`fix … --from` for a hook that differs, `sync --adopt` to replace something
  tack doesn't own).

### What `status` and `outdated` say

`status` lists each skill with `harnesses: {"claude-code": "linked", ...}`; a
state is `linked`, `missing`, `stale` (a link pointing elsewhere), `conflict`
(something tack doesn't own is in the way), `collision` (two sources offer that
name) or, for `antigravity` alone, `shared`: the skill is limited to Codex, but
Antigravity reads Codex's skills directory too, so it sees it. tack can't
prevent that, and it isn't a problem. A source's `state` is `ok`, `missing`,
`not pinned`, `manifest changed`, `not checked out`, `local changes` or `off
its pin`; `uncommitted` and `unpushed` list pending edits to a path source's
skills, and `plugins` the plugins it selects. Its `kind` is `path`, `git` or
`shipped`; `version` is tack's for the shipped one and null for the others.

`status` also lists each selected plugin with `name`, `source`, `harnesses`
(`{"claude-code": "installed", ...}`, for the harnesses it targets),
`version`, `path` (its copy in tack's marketplace, or null) and
`repository`: null for a plugin in its source or one tack can't deploy; for
one from another repository, `{"url", "path", "commit", "clone", "state"}`,
its repository's URL, a `git-subdir`'s path (or null), the catalog's
commit, its clone's path and the clone's state (`in the way`, `not cloned`,
`local changes`, `off its commit` or `ok`). A plugin's state is the first
of these that applies:

- `collision`: two sources select the name; neither is deployed.
- `unavailable`: the agent's CLI isn't on `PATH`, or its `plugin list` or
  `plugin marketplace list` fails or takes more than 15 seconds.
- `conflict`: the agent has a marketplace named `tack` that isn't tack's; in
  Antigravity, a plugin of that name that tack didn't install.
- `missing`: not installed; `sync` installs it if tack can deploy it.
- `disabled`: installed but turned off in the agent; tack never turns it on.
- `stale`: tack's copy, or Codex's or Antigravity's, predates the plugin's
  files; `sync` refreshes it.
- `installed`: installed from tack's marketplace, enabled and current.

Plugins are read from their source as it is now, so for a source whose
`state` isn't `ok`, `sync` first holds it or checks out its pin. `status`
runs only those `list` commands, for each agent a selected plugin
targets, and changes nothing.

`outdated` reports each git source as `current`, `behind` (with `behind`, the
`commits` and the changed `skills` and `plugins`), `not pinned`,
`manifest changed`, `not checked out` or `error`, with the command that
fixes it in `message`. For a source that selects plugins, each changed one
is `{"name", "change", "version": {"from", "to"}}` (`change` is `modified`,
`added` or `removed`; a version is null at the end without one), compared
from its catalog read at the pin and at the tip; `plugins_error` says why
they weren't compared (a catalog broken at either end), else null. Each
commit has `skills` and `plugins`, the selected ones it touches. `--diff`
adds each changed plugin's files and catalog entry after the skills, and,
for a plugin from another repository moved to another commit of the same
repository, the diff between its two commits, fetched into its clone
(`outdated` never clones one, checks one out or moves it: without a clone,
or when the fetch fails, a line `plugin '<name>': no diff between its
commits: …` says why).

`tack add … --plugin` selects plugins for a new source; otherwise plugin
selections are edited in the manifest by hand. The TUI shows them
beside the skills, by source; for an agent, `status --json` has the same
states. To point the user there: its Global view has the tabs Skills & Plugins,
Sources and Checks (`1`–`3`), and `4` is its Projects view. Each view says how
many things need attention in the other, a problem names the key that fixes it,
and the footer shows the most useful keys that apply, as many as fit (`s` syncs in
Global, `u` updates a source in Sources, `f` fixes a project); `?` lists every key.
A state has a glyph as well as a colour: `✓` fine, `!` needs attention, `✗` an
error, `◐` under way, `○` for information. `ctrl+p`, then Theme, switches between a
dark and a light theme and saves the pick at once as `tui.theme` in the manifest, the
one action there without a preview to confirm.

## Global: changing what the agents have

Run every changing command with `--dry-run --json` first, show the user what
it would do, and run it for real once they agree.

```sh
tack sync                           # make each agent match the manifest and lock
tack sync --adopt                   # also take over conflicting entries
tack add https://github.com/org/skills.git --skill a b   # a git source, only skills a and b
tack add ~/Code/my-skills           # a local directory of the user's own skills
tack add https://github.com/org/plugins.git --plugin p q   # only plugins p and q (skills = [])
tack add --shipped                  # tack's own plugin, tack@tack (takes no other source option)
tack update SOURCE                  # move a git source's pin to the tip of its ref, then sync
tack remove SOURCE                  # its manifest table, lock entry, links, checkout and plugin clones
```

- **Which agents.** What has no `harnesses` goes to the agents this machine
  has: the CLI is on `PATH`, or the agent's own folder (`~/.claude`,
  `~/.codex`, `~/.gemini/config`) holds more than its skills directory. Another
  is passed over: nothing is created or reported there, `status` gives it no
  state, and what tack deployed there earlier stays until it is deselected. An
  agent installed later is filled at the next `sync`. Naming an agent in
  `harnesses` requires it, installed or not, so a list of every agent isn't the
  same as no list: write one only when the user wants a missing agent reported.
  With no agent to deploy to, or none that takes a source's plugins, `sync`
  says so in `notes` and exits `0`.
- **`sync`** fetches git sources at their pins (pinning a new one to its
  tip), links selected skills, and removes tack's links to skills no longer
  selected. It never replaces what it doesn't own: that is a `conflict`,
  reported with exit `1`. `--adopt` takes it over, moving a real directory to
  `$XDG_STATE_HOME/tack/adopted/…` (never deleting it); ask before using it.
  After skills it copies selected plugins into tack's marketplace, registers
  it and installs `<name>@tack` through `claude plugin` and `codex plugin`;
  `agy plugin` installs from the copy. Changed files refresh the copy and
  reinstall in Codex and Antigravity; Claude Code loads
  tack's copy in place. One turned off in Codex is reinstalled only once the
  user turns it on, since reinstalling would turn it on. Deselected plugins are
  uninstalled. An agent's CLI is needed on `PATH` only when a selected plugin
  targets that agent, by name or because its folder exists: a missing CLI or
  failed command is an `agent` problem (exit `1`), and the other plugins and
  skills carry on. A dry run runs only the
  agents' `list` commands and lists other commands as `would run`; JSON
  changes include their command lines and harnesses. tack never enables or
  disables a plugin, and holds an unreachable source's plugins as they are.
  A manifest without plugins runs no agent unless tack has an existing
  marketplace or recorded installs to clean up. `--adopt` doesn't apply to plugins.
- **`add`** takes a git URL or a directory. The name defaults to the repo's
  or directory's name (a repo named `skills` takes its owner's name);
  `--name`, `--ref`, `--subdir` and `--skill` override. `--plugin` selects
  plugins from the source's catalog; without `--skill` it writes
  `skills = []`, so the source deploys only those plugins. It refuses (exit
  `2`, nothing written) a name or source already there, a source with no
  skills (unless `--plugin` is given without `--skill`; the refusal lists
  the plugins `--plugin` would accept), a skill another source already
  deploys, a `--plugin` the catalog lacks (or no catalog, or a broken one),
  one `sync` couldn't deploy (with the reason `sync` gives), and a plugin
  another source already selects. A git source's dry run checks neither its
  skills nor its plugins: it isn't cloned.
- The **shipped source** (`tack add --shipped`) installs `tack@tack` into
  Claude Code and Codex, and `tack` into Antigravity, each where its CLI is on
  `PATH`, and links no skills.
  `add` refuses a second one, or a source already named `tack`. `outdated` and
  `update` skip it and refuse it by name. After a tack upgrade, `tack sync`
  refreshes it. An agent whose CLI is missing is passed over unless the entry's
  `harnesses` names it. Removing it also sets `plugin.offer` to `false`.
- **What tack does by itself** happens only when a person runs it: in the TUI,
  or a command on a terminal without `--json` or `--dry-run`. There it offers
  the plugin, replaces a git source of tack's GitHub repository with the
  shipped source, and refreshes the plugin after an upgrade. You never trigger
  any of this: your commands pass `--json`, so deploy and refresh the plugin
  with `tack sync`.
- **`update`** takes in upstream changes; run `outdated SOURCE --diff` first
  and let the user see what they are taking. A source whose `git` or `ref`
  changed in the manifest shows `manifest changed` until `update` re-pins it.
- **`remove`** keeps a checkout, or a plugin's clone of another repository,
  that has local changes, and never touches a `path` source's directory. Its
  sync uninstalls that source's plugins too.

**Auto-commit.** A `path` source with `autocommit = true` has its skill edits
committed (and with `autopush = true`, pushed) by every changing command:
`sync`, `update`, `add`, `remove` and `fix`. Only changes inside its
skill directories are committed, and `fix` commits nothing in the project it is
fixing. If the user is mid-edit and doesn't want
that yet, pass `--no-commit` (or set `TACK_NO_COMMIT=1`). A dry run says what
it would commit and push.

### Plugins in Antigravity

Antigravity registers no marketplace: tack runs `agy plugin install` on its copy
of each plugin, which is then just `<name>`, without `@tack`. So there:

- Only tack's record (`state.json`) says which plugins are tack's. One of a
  selected name that it doesn't list is a `conflict`, which `sync` never
  replaces: ask the user, then run `agy plugin uninstall NAME` and `tack sync`.
  After `state.json` is lost, tack's own plugins there are conflicts too.
- A plugin has to fit: the first manifest there is of
  `.antigravity-plugin/plugin.json`, `.gemini-plugin/plugin.json`, `plugin.json`,
  `gemini-extension.json` and `.claude-plugin/plugin.json` must give it its
  catalog's name. One that doesn't is a `source` problem for `antigravity` alone;
  limit its `harnesses` to the other agents. A version that did fit stays.
- One turned off there is reinstalled when it changes, and stays off. One with
  settings to fill in may start turned off: the user turns it on.

### Changing settings

```sh
tack config get source.mine.harnesses          # one value, bare; a list one entry per line
tack config set source.vendor.ref v2           # then `tack update vendor`
tack config set projects.roots --add ~/Code --remove ~/Old   # change a list's entries
tack config set source.mine.harnesses codex    # replace a list with the values given
tack config unset projects.owners              # back to the default
```

The keys: `after_save` (a string); `tui.group_by_source`, `plugin.offer` and
`upgrade.check` (`true` or `false`); `tui.theme` (`dark` or
`light`); `projects.roots`, `projects.exclude` and `projects.owners` (lists); `harness.<name>.ignore` (a list, without the
built-in entries);
`source.<name>.subdir` (a string) and `source.<name>.harnesses` (a list) for
any source; `source.<name>.ref` (a string) for a git source; and
`source.<name>.autocommit` and `source.<name>.autopush` (`true` or `false`;
`autopush` needs `autocommit`) for a `path` source. The shipped source has
only `harnesses`. Without a `harnesses` list, `get` gives the installed agents
with `set` false, and `--add` and `--remove` start from them. A list that names
every agent is written like any other; only `unset` goes back to no list.

`get --json` gives `{"key", "value", "set"}`, or `{"settings": [...]}` without
a key. `set` and `unset` give a result shaped like `add`'s, with the
manifest's `diff` in its change, and refuse (exit `2`, nothing written) an
unknown key, one that doesn't apply to that kind of source, and a value that
would make the manifest invalid. Adding an entry already there or removing one
that isn't changes nothing. A path is relative to the current directory. **They
never sync**: when the change affects what is deployed, `notes` names the
command that applies it (`tack sync`, or `tack update SOURCE` for a `ref`).

### Editing the manifest by hand

`add`, `remove` and `config` cover sources and settings; for anything else
(skill and plugin selections, `ignore_marketplaces`, harness paths, new
harnesses), edit `tack.toml` and
then run `tack sync --dry-run`. The source fields, for a git source and a
`path` source:

```toml
[[source]]
name = "vendor"
git = "https://github.com/org/skills.git"
ref = "main"                  # the branch or tag to follow (default: the remote's)
subdir = "skills"             # where the skill directories are
skills = ["a", { name = "b", harnesses = ["codex"] }]         # default "*": all of them
plugins = ["p", { name = "q", harnesses = ["codex"] }]       # default []: none
harnesses = ["codex"]         # limit the whole source (default: the installed agents; [] is an error)

[[source]]
name = "mine"
path = "~/Code/my-skills"     # a local directory, used as it is
autocommit = true             # commit skill edits when tack runs (path sources only)
autopush = true               # and push them
```

`plugins` is `"*"` or a list shaped like `skills`; plugin harnesses may name
only `claude-code`, `codex` and `antigravity`, and a source selecting plugins
must target at least one of them. `skills = []` deploys no skills and needs no skills
directory, only the source root. Use it for a plugin-only source:

```toml
[[source]]
name = "plugins"
path = "~/Code/my-plugins"
skills = []
plugins = ["p"]
```

A plugin inside its source is copied from it. One whose catalog entry names
another git repository and a commit is cloned into
`$XDG_DATA_HOME/tack/plugins/<source>/<plugin>/` at that commit (the
source's pin pins it), and `sync` lists the `clone` and `checkout`. A clone
with local changes or something else in its place is a `source` problem
(exit `1`): tack leaves it and the plugin as they are until the changes are
discarded or moved. `add` checks such a plugin by its entry alone; its sync
clones it. An unsupported entry or a broken catalog is a `source` problem.
Many catalogs bundle a whole skills repository as one plugin; selecting its
skills as well gives an agent two copies of each skill.

`[harness.<name>] ignore = [...]` names entries in a harness's skills directory
that belong to another program; tack leaves them alone and `doctor` doesn't
report them. A harness's `instructions` is the user instructions file it reads,
or a list of them (Antigravity reads four). `[harness.claude-code]` and
`[harness.codex]` also take `ignore_marketplaces = [...]`: marketplaces whose
plugins belong to the agent or to another program, so `doctor` doesn't report
them as unmanaged. Like `ignore`, it adds to the built-in list (Claude Code's
`builtin`, `inline`, `skills-dir` and `synced`; Codex's `openai-bundled`,
`openai-curated-remote` and `openai-primary-runtime`); no other harness can
take it, since only these two say which marketplace a plugin came from. `[projects] roots`, `exclude` and
`owners` say which projects tack checks beside the one you are in (a repo whose
`origin` belongs to someone not in `owners` is skipped as a clone).

### Adding a new skill

In a `path` source, create `<source dir>/<subdir>/<name>/SKILL.md` with
frontmatter giving `name` (the same as the directory) and `description`.
With `skills = "*"` (the default) the next `tack sync` links it into every
harness; with a list, add the name to it first.

### What `doctor` finds globally

`doctor` checks skills, instructions, hooks and plugins. Two findings compare
what the agents read:

- `instructions-split` (warn): an agent's user instructions differ from the
  others', once for each agent out of step; `harness` is null when nothing tells
  which one that is. A link, an import (`@path` in Claude Code,
  `@[label](path)` in Antigravity) or the same text keeps two in step, and
  Antigravity is in step when any of its files is. Neither follows the other's
  way of writing one, so a `CLAUDE.md` that only imports `~/.codex/AGENTS.md`
  gives Antigravity nothing, linked or included: link the file the message
  names.
- `shared-skill` (info): a skill limited to Codex that Antigravity sees too (the
  `shared` state). Nothing to fix; add `antigravity` to its `harnesses` if it is
  meant to have it.

`hook-one-harness` (info) is a hook that doesn't run in every agent. Antigravity's
hooks compare by the script they run, whatever the event, and have
`harness` `antigravity`. `doctor` reads every
built-in agent's plugins (`plugin list` and `plugin marketplace list`, once each
for each whose CLI is on `PATH`; `agy` has only the first) whether or not the manifest selects any;
`--projects-only` runs no agent. A finding about an agent's plugins names it in
`harness` and in its `message`, which says what fixes it:

- `not-synced` (warn): a selected plugin `missing`, `disabled` or `stale` in
  an agent (`path` is its directory), or `unavailable` or in `conflict` there
  (one finding per agent, naming the plugins, with the agent's error or the
  foreign marketplace; in Antigravity a `conflict` is one plugin's); one that
  doesn't fit [in Antigravity](#plugins-in-antigravity); a plugin a source lists that its catalog lacks, one
  tack can't deploy, or a broken catalog (`path` is the catalog file); a
  plugin whose files can't be read, so that `sync` can't copy it (`path` is
  its directory, and the message has `sync`'s reason); a plugin whose clone
  of another repository is in the way or has local changes (`path` is the
  clone); and one of tack's
  plugins that `sync` would uninstall from an agent.
- `name-collision` (error): two sources select one plugin name.
- `duplicate-plugin` (warn): a plugin tack deploys to an agent is also
  installed there from another marketplace, so the agent loads both.
- `duplicate-plugin-skill` (warn): a plugin tack deploys to an agent carries
  a skill tack also links there, so the agent loads it twice (`path` is the
  plugin's directory, and the message names each skill and its source). For
  Antigravity, a skill linked for Codex counts too. It reads only the manifest and files, so it comes even when the agent's CLI
  isn't on `PATH`. `tack fix` has none for it: edit the manifest, with
  `skills = []` for the source or by deselecting the plugin or the skill.
- `unmanaged-plugin` (info): a plugin installed from another marketplace;
  select it from its source, or add its marketplace to the harness's
  `ignore_marketplaces`. In Antigravity, any plugin tack didn't install: it has
  to be uninstalled there before it is selected, or it becomes a `conflict`.

An agent's problem is a finding wherever `sync` reports it: a CLI that
isn't on `PATH` when a selected plugin targets the agent, a failing `list`
whenever `sync` would run the agent at all (a selected plugin targets it,
tack has recorded installs there, or, but for Antigravity, tack's marketplace
exists), and a foreign `tack` marketplace when a selected plugin targets the agent or tack
has recorded installs there. It names the plugins it stops that have no
finding of their own; with none, it says only what is wrong and the fix.

## Upgrading tack

Upgrade tack only when the user asks; a new release being out isn't asking. Show them the dry run first, and run the
upgrade once they agree.

```sh
tack upgrade --dry-run --json   # whether there is a newer release, and the commands
tack upgrade --json             # upgrade with the tool that installed tack
```

`upgrade` upgrades tack itself, with Homebrew, uv, pipx or pip, whichever
installed it (`tack update` moves sources' pins, not tack). It reads no
manifest. It gives `{action, commands, before, after, latest, via, error}`:

- `action` is `planned` (a dry run with something newer), `upgraded`, `current`
  (nothing newer: nothing ran), `failed` or `unsupported`. The last two exit `1`.
- `commands` are the ones run or to run, each a list of arguments. `before` and
  `after` are the installed versions, `latest` the newest this install can get,
  `via` is `homebrew`, `uv`, `pipx` or `pip`; each is null when unknown.
- `error` says what to tell the user: why this install can't be upgraded and
  what to do instead, or, when the newest version couldn't be found out, the
  commands to run by hand. `failed` also covers an installer that fails, one
  that isn't on `PATH`, and a version that is still the old one afterwards.

By itself tack only looks for a release, at most once a day, and tells the
person using it, in a terminal or the TUI, where `U` upgrades it; you see none of
that with `--json`. If they want
it to stop, `tack config set upgrade.check false`; `upgrade` still works.

The installer's output goes to stderr and it may ask for a password on the
terminal. Afterwards `tack sync` refreshes tack's plugin.

## Projects

The conventions `doctor` checks: `AGENTS.md` is the project's instructions and
`CLAUDE.md` imports it (`@AGENTS.md`); `.agents/skills` is the one real
skills directory and `.claude/skills` a symlink to it (Codex and Antigravity read
`AGENTS.md` and `.agents/skills`); no `GEMINI.md` says something the others miss
(only Antigravity reads it); every project hook is
registered for both Claude Code and Codex (`.claude/settings.json` and
`.codex/hooks.json`); and a plugin the project turns on or off is turned on
or off for both (`enabledPlugins` in `.claude/settings.json`,
`[plugins."<name>@<marketplace>"] enabled` in `.codex/config.toml`, matched
by the plugin's name whatever the marketplace).

`plugin-one-harness` (warn) is the per-project plugin finding: a plugin one
of those files turns on or off and the other sets differently or not at
all. `path` is the file whose setting is on (or off, against an unset one),
`harness` its agent, and `project` is set; the message names the entry it
read and says what to add to the other file. It runs no agent, so it comes
under `--projects-only` too. `tack fix` has none for it: the user adds the
entry, naming the marketplace the other agent knows the plugin from. A
plugin settings file that can't be parsed is `unreadable-file`, and the
project gets no `plugin-one-harness` finding until it is fixed.

Two findings are about `GEMINI.md`. `gemini-md-only` (error): it is the only file
with instructions, and `agents-md` moves it to `AGENTS.md`. `gemini-md-split`
(warn): it says something the `AGENTS.md` or `CLAUDE.md` beside it doesn't. No fix:
with the user, put what every agent needs in `AGENTS.md`, move what is for
Antigravity only to a rule in `.agents/rules/` (a Markdown file with frontmatter),
and delete `GEMINI.md`.

Where Antigravity is installed, a hook that runs there and in neither of the others,
or the other way round, is a `hook-one-harness` with `harness` `antigravity`, `info`
and no fix; `tack fix` never touches `.agents/hooks.json`. Don't just copy the
registration: the events, tool names (`run_command` for `Bash`) and payload
(`toolCall.name`, `toolCall.args`) differ, and a script that blocks a command by
exiting with an error blocks nothing there. It has to print
`{"decision": "deny"}` and exit `0`.

```sh
tack fix ~/Code/app --dry-run --json      # the diff of every fix the project needs
tack fix ~/Code/app --yes --json          # apply them, once the user has seen it
tack fix ~/Code/app skills-dir --yes      # only this one (agents-md, skills-dir, hooks)
tack fix ~/Code/app hooks --from claude-code --yes   # whose hook wins a mismatch
```

`fix` writes, moves and removes files so the findings with a fix go away.
**Show the user the dry run first, then pass `--yes`**: without it (or
`--json`), `fix` asks at a terminal, and would wait for an answer you may not
be able to give. With no path it fixes the repository you are in. It moves
tracked files through git and stages what it writes, but **never commits**:
review the change with the user and commit it the way the project commits. Two
things can be left over:

- `problems`, with kind `refused`: a fix exists, but applying it isn't safe
  yet. That fix changed nothing, the others went ahead, and the exit code is
  `1`. Settle what the message names with the user (which copy to keep, or
  `--from` for hooks), then run `fix` again.
- `by_hand`: findings no fix covers, each as `doctor` gives it. They don't
  affect the exit code, and running `fix` again won't clear them: make the
  change each `message` describes, or tell the user.

After a Codex hook file changes, Codex asks the user to trust
the new hooks (`/hooks`).

`tack scaffold FIX PATH` is the old form of `fix`; it still works in scripts.

`fix` fixes the layout; to write a project's instructions themselves
(what goes in `AGENTS.md`, folding in other agents' files),
use the `instructions-setup` skill.
