# Decisions

Settled questions, so they aren't reopened by accident. Each entry says what
was decided and why, and is cited from the docs and the code as `(DEC-n)`.

- An entry is a choice that had real alternatives and that the maintainer
  ruled on. Implementation details (wording, layout, internal structure) are
  not entries: the code and its tests record them.
- Add new entries at the end, numbered one past the greatest existing ID,
  with the month they were settled.
- To change one, discuss it first, then edit the entry in place (don't delete
  it) and add one line: "Changed YYYY-MM: … because …". Update every doc and
  code site that cites it. Never give a changed decision a new ID, and never
  append "clarified" paragraphs: if the wording was unclear, fix the wording.

Each entry has this shape:

```markdown
## DEC-1: <short title> (YYYY-MM)

What was decided and why, in a paragraph or two: the alternatives it rules
out and the reason they lost.

*Where:* the docs that carry the rule, if any.
```

## DEC-1: Plugins deploy through one marketplace tack owns (2026-10)

tack copies each selected plugin into a local marketplace of its own, named
`tack`, registers that one marketplace with each agent, and installs
`<name>@tack`, all through the agents' own `claude plugin` and `codex plugin`
CLIs. Its catalog carries each plugin's upstream entry (description, author,
homepage, version, components) with only the `source` replaced, so the agents
show the upstream details.

Registering each source's own catalog as a marketplace was the alternative,
and the maintainer weighed it: plugin IDs would match upstream
(`skill-creator@claude-plugins-official`). It lost on three facts. Claude Code
refuses the official marketplace names from a local directory, so the most
common catalogs could only be registered as GitHub sources that each agent
clones and moves itself, out of tack's pin. An agent registers one marketplace
per name, so tack would have to take over registrations the user made by hand,
and removing a marketplace uninstalls every plugin from it, including ones
tack didn't install (principle 4). And a marketplace holding both tack's
plugins and hand-installed ones leaves no way to tell from an ID which are
tack's. Linking plugins into `~/.claude/skills` (Claude Code loads those as
`@skills-dir` plugins) works for one agent only. Editing the agents' settings
files directly breaks principle 5: both agents rewrite them. The cost is the
`@tack` suffix, and a second copy when the same plugin is also installed from
upstream, which `doctor` reports (`duplicate-plugin`).

Changed 2026-12-29: Antigravity gets each plugin installed from its copy in
tack's marketplace, by directory, because its CLI can't register a marketplace.
Its plugins have no `@tack` suffix, so there only the ownership record says
which are tack's.

*Where:* design.md, *Plugins* (*Deploying*, *Plugins in Antigravity*, *Plugin
ownership*).

## DEC-2: Plugins are copied into tack's marketplace, not linked (2026-10)

A plugin's directory in tack's marketplace is a copy of its source (without
`.git`, symlinks dereferenced), refreshed by `sync`, rather than a symlink to
the source. Both agents installed a plugin through such a symlink in testing,
but Claude Code's validator says it dereferences only symlinks that stay
inside the marketplace, so links that leave it work by accident. A marketplace
rooted at tack's data directory, so that checkouts sit inside it, would need
copies for `path` sources anyway. The cost: an edit to a plugin in a `path`
source reaches the agents at the next `sync` rather than live; Codex needs a
reinstall for every change regardless.

*Where:* design.md, *Plugins* (*Deploying*), *Harness facts tack relies on*.

## DEC-3: A source deploys no plugins unless it lists them (2026-10)

`plugins` defaults to `[]`, where `skills` defaults to `"*"`. Catalogs list up
to hundreds of plugins (Anthropic's lists over 300), and many skill
repositories already ship a catalog: a `"*"` default would make an existing
source start installing plugins the day tack learned about them. `"*"` stays
available by asking for it.

*Where:* design.md, *Source fields*, *Plugins* (*Selecting plugins*).

## DEC-4: Plugins from other repositories are pinned by their catalog (2026-10)

A catalog entry whose plugin lives in another git repository is deployable
only when it names a full commit `sha`; tack clones that repository and checks
out that commit. The sha is read from the catalog at the source's pin, so the
source's pin pins the plugin transitively and `tack.lock` gains no entries.
All 262 such entries in Anthropic's catalog name a sha. Entries pinned only to
a `ref`, and `npm`, `archive` and `command` sources, would let a plugin change
without `tack update`, against principle 3, so tack doesn't deploy them.
Pinning those in the lockfile was the alternative; it would give a plugin a
pin of its own outside its source's, and wasn't needed for any catalog
examined.

*Where:* design.md, *The lockfile*, *Plugins* (*Catalogs*, *Plugins from other
repositories*).

## DEC-5: tack never enables or disables a plugin (2026-10)

`sync` installs and uninstalls plugins but leaves whether an installed one is
on to the agent. Codex has no command to enable or disable a plugin, and its
`config.toml` is the agent's to write (principle 5), so tack couldn't do it in
both agents; doing it only in Claude Code would make the agents behave
differently. A plugin turned off in an agent shows as `disabled` and is
reported by `doctor` as `not-synced`; the manifest says the same thing durably
by limiting the plugin's `harnesses`.

*Where:* design.md, *Plugins* (*Deploying*, *Plugin states*), *`doctor`
checks*.

## DEC-6: Plugin installs are recorded in state.json version 1 (2026-10)

`state.json` gains a `plugins` key: per harness, each plugin tack installed
and a hash of the files it was installed from. The record stays `version: 1`
because the key is additive: an older tack ignores it, and when that tack
rewrites the record without it, the next `sync` reinstalls the Codex copies,
which is harmless. Bumping the version would make an older tack refuse the
record, which bites anyone who runs two tack versions, a released one and a
checkout. Comparing Codex's cache with tack's copy instead would depend on how
Codex lays out its cache, which it changes on install (it adds converted
command skills).

*Where:* design.md, *Plugins* (*Plugin ownership*).

## DEC-7: Plugin findings extend `not-synced` and `name-collision` (2026-10)

A plugin that isn't installed as the manifest says, and two sources selecting
one plugin name, are reported under the existing `not-synced` and
`name-collision` ids rather than new plugin ids: they are the same failures as
for skills, fixed the same way (`sync`, or deselecting one), and a script
watching those ids keeps catching them. What has no skill counterpart gets new
ids: `unmanaged-plugin` (info, since agents ship and sync plugins of their
own; `ignore_marketplaces` quiets those) and `duplicate-plugin` (warn).

*Where:* design.md, *`doctor` checks*, *Harness fields*.

## DEC-8: Only the built-in harnesses take plugins (2026-10)

tack deploys plugins only to `claude-code`, `codex` and `antigravity`, running
`claude`, `codex` and `agy` from `PATH`. A harness defined in the manifest is
a set of paths, and plugins are installed by commands whose behavior tack has
to know, so there is no field to give one a plugin CLI. Overriding a built-in
harness's paths doesn't change where its CLI keeps plugins. A plugin's
`harnesses` naming any other harness is a configuration error.

Changed 2026-12-29: `antigravity` added, because it became a built-in harness.

*Where:* design.md, *Harness fields*, *Plugins* (*Selecting plugins*).

## DEC-9: Tests hide the real agents by mirroring their PATH directories (2026-10)

Retired 2026-12: an implementation detail; the code and its tests record it.

## DEC-10: A source that selects plugins must target a harness that takes them (2026-10)

A source that selects plugins (`plugins = "*"` or a non-empty list) whose
`harnesses` name no built-in harness is a configuration error,
as a plugin's own `harnesses` naming another harness already is (DEC-8). The
alternative was to plan such plugins for no harness and say nothing: the
manifest would ask for plugins that `sync` never installs and `status` never
shows, with nothing to say why. `plugins = []` is fine anywhere.

*Where:* design.md, *Plugins* (*Selecting plugins*).

## DEC-11: Plugin names collide across harnesses (2026-10)

Two sources selecting the same plugin name collide whatever harnesses each
targets: tack deploys neither in any harness, and the collision is reported
for every harness either targets. Skills collide per harness because each
harness has a skills directory of its own, so two sources can fill the same
name in two of them. Plugins have one directory for every harness, tack's
marketplace (DEC-1), which holds one `plugins/<name>/` and one catalog entry
per name, and both agents install `<name>@tack` from it, so one source's `x`
for Claude Code and another's for Codex can't both be there. The alternative,
letting one of them win in both harnesses, would install a plugin into a
harness the manifest didn't ask for, with no rule to say which.

*Where:* design.md, *Plugins* (*Selecting plugins*, *Plugin states*), *Adding
and removing sources*, *`doctor` checks*.

## DEC-12: A held source's plugins are left as they are (2026-10)

A source `sync` holds (a missing `path`, a failed fetch, a refused checkout),
a source whose root isn't there (a git source a dry run hasn't cloned), and a
source whose catalog is broken keep their plugins exactly as they are: `sync`
copies, installs, reinstalls and uninstalls none of the plugins such a source
selects or the record says came from it, and keeps their copies and their
entries in tack's catalog. A plugin whose copy fails is kept the same way.
This is what a held source's skills get: their links are left alone, and newly
selected ones wait. The alternative, treating the plugins as deselected, would
uninstall them over an unreachable remote or a typo in an upstream catalog,
and install them again once it is fixed. The record names each plugin's
source, which is how `sync` tells which installed plugins a held source keeps.

*Where:* design.md, *Plugins* (*Deploying*, *Plugin ownership*).

## DEC-13: Claude Code keeps tack's marketplace while a kept plugin is installed (2026-10)

Retired 2026-12: an implementation detail; the code and its tests record it.

## DEC-14: Recheck recorded Codex installs after registering (2026-10)

Retired 2026-12: an implementation detail; the code and its tests record it.

## DEC-15: A plugin is in the first state that applies (2026-10)

Retired 2026-12: an implementation detail; the code and its tests record it.

## DEC-16: A harness whose plugin list fails is `unavailable` (2026-10)

Retired 2026-12: an implementation detail; the code and its tests record it.

## DEC-17: `status` reads a source's plugins as they are on disk (2026-10)

A plugin's `stale` and `missing` compare tack's copy, the record and the
agents with the plugin's files as its source has them now, so they are what
`sync` would copy, reinstall and install for a source whose own state is `ok`.
For any other, `sync` first holds the source (DEC-12) or checks out its pin,
and the plugin can read `stale` or `missing` where `sync` then changes
nothing: the source's state, on its own line, says what `sync` does first, as
it does for a held source's skills, which read `missing` too. Reading a git
source's plugins at its pin, or giving a held source's plugins a state of
their own, was the alternative: neither helps a held `path` source, and the
second is one more state for the TUI and `doctor` to place for a case the
source already reports.

*Where:* design.md, *Plugins* (*Plugin states*).

## DEC-18: `doctor` lists the plugins of each agent that is installed (2026-10)

`doctor`'s plugin checks run each built-in harness's two `list` commands
whenever its CLI is on `PATH` and the global checks run, whether or not the
manifest selects plugins. `unmanaged-plugin` exists to find plugins installed
by hand, and a user who hasn't selected any plugin yet is the one most likely
to have them, as `unmanaged-skill` is reported without any skill selected. So
"a manifest without plugins runs no agent" (DEC-3) holds for `sync` and
`status`, which change or show only what tack deploys; `doctor`, an audit,
runs the agents that are there. A missing CLI is still no finding unless a
selected plugin targets that harness, and `--projects-only` runs no agent.
Running them only when `sync` would (a selection, a record entry or tack's
marketplace) was the alternative: it would leave hand-installed plugins
unreported until the user adopted plugins in tack, at the cost of two `list`
commands per agent on every `doctor` run.

*Where:* design.md, *`doctor` checks*.

## DEC-19: `doctor` reports every plugin problem a `sync` would (2026-10)

Each plugin problem a `sync` dry run reports has a `doctor` finding, for a
source whose state is `ok` (DEC-17): a `collision` is `name-collision`; a
`source` problem (a broken catalog, a plugin tack can't deploy or from another
repository, a plugin whose files can't be read so that its copy would fail) is
the source's `not-synced`; an `agent` problem (a missing CLI a selected
plugin's harness needs, a `list` that fails in a harness `sync` runs) and a
`conflict` (a foreign `tack` where a selected plugin targets the harness or
the record lists one there) are the harness's `not-synced`, even when it names
no plugin of its own. Building the findings from the plugins' states alone was
the alternative: a plugin whose directory is gone would read `installed` and
have no finding while every `sync` reported it and exited `1`, and catching
that is what an audit is for. A plugin is still named once: one with a source
finding gets no per-plugin state finding, and a harness's finding names only
the plugins that have no finding of their own.

*Where:* design.md, *`doctor` checks*.

## DEC-20: `outdated` doesn't compare plugins across a broken catalog (2026-10)

Retired 2026-12: an implementation detail; the code and its tests record it.

## DEC-21: A plugin's clone is kept as a source's checkout is (2026-10)

Retired 2026-12: an implementation detail; the code and its tests record it.

## DEC-22: A checkout or clone tack can't bring to its commit is deleted (2026-10)

Retired 2026-12: an implementation detail; the code and its tests record it.

## DEC-23: `outdated --diff` diffs a plugin's commits in its clone, never making one (2026-10)

Retired 2026-12: an implementation detail; the code and its tests record it.

## DEC-24: tack ships `instructions-setup` beside its own skill (2026-10)

tack's second shipped skill, `instructions-setup`, writes a project's agent
instructions in the layout `doctor` audits and `tack fix` applies: `AGENTS.md`
as the one instructions file, `CLAUDE.md` importing it, `.agents/skills`
behind a `.claude/skills` link. The audit and the writing belong together: a
project set up by the skill passes `doctor`, and the skill uses `tack
fix` for the layout instead of describing the moves a second time. It
keeps its name from the generic skills collection it came from. It covers
instructions only: release systems, a GitHub Issues roadmap, and CI are
repository conventions with their own setup, and stay out of tack. Keeping it
in a separate skills repository was ruled out because it would drift from the
conventions `doctor` checks.

Changed 2026-10: the skill creates no decision log, because one belongs to a
workflow that uses it (DEC-30).

Changed 2026-12: both skills are deployed as one plugin that tack's package
carries (DEC-34), because skills pinned to a commit of the repository didn't
follow the installed tack.

*Where:* design.md, *tack's own plugin*.

## DEC-25: tack runs the agents' CLIs in a session of their own (2026-10)

Retired 2026-12: an implementation detail; the code and its tests record it.

## DEC-26: A project's plugin settings are compared by name and value, with no fix (2026-10)

Both agents let a committed project file turn a plugin on or off for everyone
who works in the project: Claude Code's `enabledPlugins` in
`.claude/settings.json`, and Codex's `[plugins."<name>@<marketplace>"]
enabled` in `.codex/config.toml`. Each overrides the user's own setting,
applies only in a trusted project, and installs nothing (verified 2026-10-25;
see design.md's *Harness facts*). An earlier reading had Codex reading whole
plugin installs from the project file; it reads only the `enabled` switch, so
the two files are the same kind of thing and a difference between them is
drift, as for hooks. `plugin-one-harness` (warn) reports a plugin whose
setting (on, off or unset) differs between the two files, matched by the
plugin's name alone: the agents' names for one marketplace can differ (Claude
Code's `claude-plugins-official` against Codex's own), so a full-id match
would report every such plugin twice over. Reporting only a plugin turned on
for one agent was the narrower alternative; it misses one turned off for one
agent only, which still differs for every user who has it installed. It is a
warning, not an error like `claude-only-skills`: the file is configuration
over a per-machine install, as a hook file is. There is no `tack fix` fix:
tack doesn't write `.codex/config.toml`, and the name the other agent knows
the plugin's marketplace by isn't in either file, so a fix could write a key
that names nothing. A fix writing only the JSON side was rejected as half a
fix.

*Where:* design.md, *`doctor` checks* (*Per project*) and *Harness facts tack
relies on*.

## DEC-27: `duplicate-plugin-skill` compares what tack deploys, from files (2026-10)

A skill tack links into a harness that a plugin tack deploys there also
carries is loaded twice (`wrangler` and `cloudflare:wrangler`); `doctor`
reports it as `duplicate-plugin-skill` (warn), once per plugin and harness,
naming the skills. Both sides are what the manifest deploys, so the fix is
always a manifest edit (`skills = []`, or deselecting the plugin).
Hand-installed skills are `unmanaged-skill` already, and comparing plugins
from other marketplaces would need their install paths from the agents' lists;
both were left out. The check reads the plugin's files as its source has them
now (DEC-17) and runs no agent, so it works without either CLI. A plugin's
skills are its `skills/` directory's plus the paths the `skills` field of any
of its manifests names, for every harness it goes to: the agents read the
field alike where their documentation says, and one reading for both keeps a
plugin's finding the same in each.

*Where:* design.md, *`doctor` checks* (*Global*) and *Selecting plugins*.

## DEC-28: The hooks check reads each listed file once (2026-10)

Retired 2026-12: an implementation detail; the code and its tests record it.

## DEC-29: Quitting the TUI stops its upstream fetch (2026-10)

The TUI's fetch (`outdated --diff`) runs in a thread, and the app waited for
it on the way out, so quitting right after opening could hang for the length
of a slow fetch. Quitting now stops it: the fetch makes no further git call,
and a git command it has running is ended with `SIGTERM`, on which git removes
its own lock files. The fetch's git calls only fetch, read and compare: none
moves a checkout or a clone, so a stopped one leaves at worst some fetched
objects or a temporary pack, which git's own garbage collection removes, and
the next fetch starts again. Nothing else stops this way: the CLI's `outdated`
and every action run their git commands as before, since an action's
`checkout` or `clone` cut short would leave a checkout half-moved. Quitting
while an action runs waits for it; an action still waiting for the fetch to
finish doesn't start, as no command of it has run yet.

The alternatives: a daemon thread can't be had for a Textual thread worker (it
runs on asyncio's default executor, which is joined at exit), and only
checking a stop flag between sources still waits out the git command running,
which is where the time goes on a slow network. Ending git's children (a
remote helper, `ssh`) as a process group would have meant running git in a
session or group of its own, which changes how it reaches the terminal; git
ending is enough, as they lose their pipes to it and exit.

*Where:* design.md, *The TUI*.

## DEC-30: instructions-setup creates no decision log (2026-10)

`instructions-setup` sets up `AGENTS.md`, `CLAUDE.md` importing it,
`.agents/skills`, and `CLAUDE.local.md`, the layout `doctor` audits, and no
longer creates `docs/decisions.md`. A decision log belongs to a workflow that
uses one: the relay workflow's setup creates its own when a repository adopts
it. When a project keeps a log, `AGENTS.md` still points to it, and settled
questions from other instruction files move into it; otherwise they stay in
`AGENTS.md` as rules with their reasons.

The alternatives: keeping the log here, where it was the one part of the skill
`doctor` does not check, and moving it to a repository-setup skill as an
optional piece, which would have repeated what the relay's setup already does.

*Where:* design.md, *tack's own plugin*; the `instructions-setup` skill.

## DEC-31: An empty `harnesses` list is a configuration error (2026-12)

`harnesses = []` on a source, or on a skill or plugin entry, was read as if
the field were absent, so what looks like "nowhere" deployed to every harness
the default allows. It is now a configuration error that names the entry, as
the TUI's Settings already refuses a source with no harness. A manifest that
has an empty list stops loading until the list is filled in or removed.

The alternatives: reading it as "no harness", which would make the next `sync`
remove links that such an entry has deployed until now, and which `skills = []`
or leaving the entry out already says; and documenting the old reading, which
would leave a likely mistake silent.

*Where:* design.md, *Source fields*.

## DEC-32: Skills and plugins share one TUI tab (2026-12)

The TUI lists skills and plugins in one tab, grouped by source, where each had
a tab of its own. A source is what the manifest adds, pins and updates,
whichever it supplies, and with two tabs a source that selects only plugins
had an empty row, `(0)`, among the skills. A plugin is marked as one, and its
detail names the skills it supplies.

The alternative: keeping both tabs and leaving a source that selects no skills
out of the first, a smaller change and shorter lists, but one source's state
would still be split between two tabs that work the same way.

*Where:* design.md, *The TUI*.

## DEC-33: `tack config` covers the TUI's settings and never syncs (2026-12)

`tack config get`, `set` and `unset` read and change the settings the TUI's
Settings screen edits, and no others. `set` replaces a list, or changes single
entries with `--add` and `--remove`. It writes the manifest and names the
command that applies the change, without running it, as Settings does, so a
script can change several values and sync once.

The alternatives: covering skill and plugin selections too, which needs checks
against what each source holds and a way to write entries limited to one
harness; covering every manifest field, mostly values set once, if ever;
replacing lists only, where adding one entry means repeating the rest and
risks dropping some; and syncing after each change as `add` and `remove` do,
which would still leave a new `ref` waiting for `tack update`.

Changed 2026-12-27: `tack config` also covers `tui.theme`, which Settings
doesn't list, because the theme is picked in the command palette (DEC-46).

*Where:* design.md, *Settings*, *The TUI*.

## DEC-34: tack ships its agent plugin, and the manifest turns it on (2026-12)

tack's package carries its own skills as one plugin, `tack`, and a source of
its own kind, `shipped = true`, deploys it. It has no pin: it is whatever the
running tack carries, and tack refreshes it after an upgrade without asking,
because skills that describe another version's commands mislead the agents. The
TUI and interactive commands offer it once; a yes writes the entry. So the
manifest still says everything tack deploys (principle 4), the yes travels to
the user's other machines, and the plugin is removed like any source.

The alternatives: asking on each machine and keeping the answer out of the
manifest, which would deploy something no source accounts for; and installing
it without asking unless a setting says no, which would also do that to people
who never chose it. Keeping the repository as a pinned source was what this
replaces: the skills followed the pin, not the installed tack. The cost is that
a tack too old to know `shipped` refuses the manifest.

*Where:* design.md, *tack's own plugin*.

## DEC-35: A manifest that takes tack's skills from GitHub is switched without asking (2026-12)

A source that is tack's GitHub repository becomes the shipped source the first
time the TUI or an interactive command runs, with one line saying so. This is
the one time tack edits the manifest and lockfile without a confirmation: the
user already chose these skills, and until the switch they would stay at an old
pin and describe an older tack. A source narrowed to one of the two skills gets
the whole plugin.

The alternatives: showing the change and waiting for a yes, which leaves the
skills stale until the answer; and leaving the entry with a `doctor` finding,
which most users would never see.

*Where:* design.md, *Offering, switching and refreshing*.

## DEC-36: tack notices its own releases and upgrades itself with `tack upgrade` (2026-12)

tack looks for its own new releases at most once a day, shows a notice rather
than a question, and upgrades only when asked, with the tool that installed it.
Looking is on by default, and `[upgrade] check = false` turns it off. This
follows corral, a sibling tool, so the two behave alike.

The command is `tack upgrade`, one word from `tack update`, which moves the
pins of sources. Homebrew users know the same pair, and each command's help
points to the other. `tack self-upgrade` couldn't be mistaken for `update`, but
is longer and differs from corral.

*Where:* design.md, *Upgrading tack*.

## DEC-37: tack manages Global and checks Projects, as equal halves (2026-12)

tack has one purpose, making coding agents interchangeable, and two scopes. It
manages the user level from the manifest; it checks projects, whose committed
files decide their content, and fixes them on request. The docs, the CLI and
the TUI name the scopes "Global" and "Projects" and are organized by them.
Before, features were the top level: `scaffold` worked in a project while the
TUI's main screen showed the user level, and nothing said why.

The alternatives: dropping the project side, which leaves a skill installer
that is easier to explain but doesn't make agents interchangeable; and also
installing skills from sources into projects, a much larger tool with two
owners for a repository's files. "Your machine" was the other name for the
first scope; "Global" is the word users of these agents know.

*Where:* design.md, *What tack is*, *The TUI*.

## DEC-38: The current repository is always a covered project (2026-12)

`status`, `doctor` and the TUI cover the repository the current directory is
in, even with no `projects.roots`, and the TUI invites the user to choose
folders when there are none. Otherwise the project half of tack is empty for
every new user. `doctor` can therefore exit `1` for a repository no root
lists; `--global-only` leaves projects out.

The alternatives: only explaining how to set the roots, which shows nothing
until the user configures it; and guessing common folders, which could audit
repositories the user never meant tack to read.

*Where:* design.md, *`doctor` checks* (*Per project*).

## DEC-39: `tack fix` replaces `scaffold`, and asks in a terminal (2026-12)

"Scaffold" suggests creating a project; the command repairs one. `tack fix`
applies every fix a project needs, or the ones named, and in a terminal shows
the changes and asks first, because it edits files in a repository tack
doesn't own. Scripts and `--json` runs are never asked, and `tack scaffold FIX
PATH` keeps working unchanged.

The alternative was applying at once, as `sync` does, with `--dry-run` to
preview: consistent with the other commands, but the user would see what
changed in their repository only afterwards.

*Where:* design.md, *Fixing a project*.

## DEC-40: `tack fix` doesn't auto-commit in the project it fixes (2026-12)

A project can also be a source with `autocommit`: your own skills repository.
There, `tack fix` leaves that source out of its auto-commit, with a note, and
the next `sync` commits its pending edits. Otherwise the promise that a fix
never commits in the project breaks where it matters most: what the fix moved
into the source's skills directory would be committed, and with `autopush`
pushed, before the user had reviewed it.

The alternative was auto-committing there as every other changing command
does, which needs no exception but can publish the fix. `tack scaffold` still
does that, because its behavior is frozen (DEC-39).

Added 2026-12-26 in #159; decided by the agent under the maintainer's
delegation.

*Where:* design.md, *Auto-commit*.

## DEC-41: A finding's `command` is one to run as it is (2026-12)

`doctor --json` gives a finding the tack command that fixes it only when
running that command needs no choice from the user. Two findings have a command
that does: `hook-mismatch`, where `--from` says whose hook wins, and an entry
tack doesn't own where a skill should go, which `sync --adopt` moves aside,
with every other such entry. Their `command` is null and their message names
the command and the choice. A script or an agent can then run any `command` it
is given without replacing something the user meant to keep.

The alternative was giving the command anyway, incomplete or with a
placeholder: every fixable finding would have one, but each caller would have
to know which ones it must not run.

Added 2026-12-26; decided by the agent under the maintainer's delegation.

*Where:* design.md, *`doctor` checks*.

## DEC-42: An exclusion wins over a root (2026-12)

A repository that `projects.exclude` names, or that is inside a directory it
names, isn't covered, even when `projects.roots` lists that repository itself.
Only naming it to `tack doctor` checks it. So "excluded" means one thing
wherever a repository is found: under a root, as a root, or as the current one
(DEC-38). Up to 0.9.1, a root that was itself a repository was checked whatever
`exclude` said, while an excluded root that only held repositories was not.

The alternative was letting a listed repository win, as the more specific
setting: `exclude = ["~/Code/Archive"]` with `~/Code/Archive/app` in `roots`
would still check `app`. It keeps what 0.9.1 did, but adding a repository to
`exclude` would then not always leave it out. A manifest that relied on it has
to exclude the other directories one by one instead.

Added 2026-12-26 in #164; decided by the agent under the maintainer's
delegation.

*Where:* design.md, *Projects fields* and *`doctor` checks* (*Per project*).

## DEC-43: The TUI asks whose hooks to keep before fixing a project (2026-12)

When a project's hooks differ between the agents, fixing all of it from the
TUI asks whose version to keep, then previews every fix, `hooks` included. One
answer covers every hook that differs in that project, as `--from` does.

The alternative was doing what `tack fix` does without `--from`: preview the
other fixes, report `hooks` as refused, and leave it to a second action. That
needs no question, but `tack fix` refuses because a command can't count on
someone to answer; in the TUI someone is there, and "fix all" would leave the
project out of step. To leave the hooks alone, apply the other fixes one at a
time.

Added 2026-12-26; decided by the agent under the maintainer's delegation.

*Where:* design.md, *The TUI*.

## DEC-44: A source behind upstream doesn't need attention (2026-12)

The count the TUI shows for Global is `doctor`'s global errors and warnings,
the rule a project already follows, so "needs attention" means one thing in
both views: an agent doesn't have what it should, or soon won't. An upstream
change isn't that. A pin stays until you move it, by design, and Sources shows
how far behind each source is.

The alternative was counting those sources too, so that the app points at
updates from anywhere. With active upstreams the count would then rarely be
zero, and would stop meaning that something is wrong.

Added 2026-12-26; decided by the agent under the maintainer's delegation.

*Where:* design.md, *The TUI*.

## DEC-45: The TUI's look is catkit-py's, shared with corral (2026-12)

tack's TUI takes its themes, status colours and glyphs, stylesheet, header,
keys bar and dialogs from `catkit_py.tui`, with an accent of its own. An
improvement made there reaches both tools, and someone who knows one finds the
same keys and dialogs in the other. The cost is that a change to the look is
made and released in catkit-py first, and that the app has two themes, dark and
light, and none of Textual's others.

The alternative was keeping tack's own versions, which leaves tack free to
differ but means fixing and improving everything twice.

Added 2026-12-27 (#178).

*Where:* design.md, *The TUI*.

## DEC-46: A picked theme is saved in the manifest at once (2026-12)

Picking a theme in the TUI writes `theme` in the manifest's `[tui]` table,
without the dry run and confirmation every other change gets. The pick is
already on the screen, so a preview would show nothing new, and a dialog at
every switch would be in the way. In the manifest, the theme follows the user
to other machines and `tack config` can set it. Settings doesn't list it: there
the same setting would wait for a confirmation.

The costs: each pick runs `after_save`, so with a dotfiles tool that commits,
each is a commit; and a tack too old to know `theme` refuses a manifest that
has it. `dark`, the default, removes the key.

The alternative was a file in tack's state directory: simpler, and a pick would
never touch the manifest, but each machine would keep a theme of its own.

Added 2026-12-27 (#178).

*Where:* design.md, *TUI fields*, *The TUI*.

## DEC-47: Everything goes to the agents that are installed (2026-12)

A source, skill or plugin with no `harnesses` goes to every built-in agent that
is installed: its CLI is on `PATH`, or its own folder exists. A folder with
nothing in it but the skills directory doesn't count, because tack makes that
one itself for an agent the manifest names: counting it would send everything
there from the next `sync` on. An agent that isn't installed is passed over,
with nothing created and nothing reported. Naming an agent in `harnesses`
requires it, so a list of every agent and no list are two settings. Until now no
list meant every agent tack knows, which a third one would have turned into a
problem at every `sync` for each user without it.

The alternatives: a manifest line that turns Antigravity on, so an upgrade
changes nothing by itself, but interchangeable agents would then have to be
asked for, and the line would report Antigravity missing on every machine
without it; and deploying to it always, as to the other two.

The costs: after an upgrade the next `sync` fills Antigravity where it is
installed, and an agent's folder left behind after removing it still counts.

Added 2026-12-29. Changed the same day: the folder that holds only skills.

*Where:* design.md, *Installed agents*, *Source fields*, *Settings*.

## DEC-48: Antigravity's skills are linked into its own directory (2026-12)

Antigravity reads `~/.agents/skills`, Codex's directory, besides its own
`~/.gemini/config/skills`. tack links into its own, so its skills don't depend
on Codex and one can go to Antigravity alone.

The alternative was sharing Codex's directory: no second set of links, but the
two agents could never have different skills. What it costs is that a skill
limited to Codex is still visible to Antigravity, which tack can't prevent; so
`status` and `doctor` say so.

Added 2026-12-29.

*Where:* design.md, *Skills Antigravity reads from Codex's directory*,
*`doctor` checks* (*Global*).

## DEC-49: Antigravity's hooks are reported, not copied (2026-12)

`doctor` notes, as information, each hook that Antigravity lacks or that only it
has, and `tack fix` never writes Antigravity's hook file. Its tool names,
payload and way of answering are its own: a Claude Code or Codex script that
blocks a command by exiting with an error doesn't block it in Antigravity, where
the command runs. A copied registration would look like protection and give
none. The note doesn't count as needing attention, since most projects' scripts
would have to change first.

The alternatives: copying the hooks with their tool names translated and a
warning, which leaves the scripts broken; and saying nothing, which hides that a
hook doesn't run.

Added 2026-12-29.

*Where:* design.md, *`doctor` checks* (*Per project*), *Fixing a project*.

## DEC-50: A project's `GEMINI.md` is reported, and moved when it is alone (2026-12)

Antigravity reads a project's `GEMINI.md` beside `AGENTS.md`; the other agents
don't. With no other instructions file, it is an error and `tack fix` moves it
to `AGENTS.md`, as it does a lone `CLAUDE.md`. Beside another, `doctor` warns
that the other agents miss what it says and the user merges it, because tack
can't tell which text should win. Instructions meant for Antigravity alone have
a place that raises nothing: `.agents/rules/`.

The alternatives: only reporting it, and leaving `GEMINI.md` out of tack.

Added 2026-12-29.

*Where:* design.md, *`doctor` checks* (*Per project*), *Fixing a project*.
