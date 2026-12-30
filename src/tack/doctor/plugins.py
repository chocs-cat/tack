"""Global plugin checks (design.md *`doctor` checks*, the paragraph beginning
"The plugin checks read each agent's plugins"): what each agent has, read
through its CLI, against the manifest's plugins.

Each built-in harness's inventory is read once per run, whether or not the
manifest selects plugins (DEC-18), and every check here shares it. A selected
plugin's state is `status.plugin_states`, the function `status` uses; the
leftovers are `sync`'s step 4 (design.md *Deploying*) seen from outside, and
every plugin problem a `sync` dry run reports has a finding (DEC-19). Like
`status`, these read each source as it is now (DEC-17).

`duplicate-plugin-skill` (the bullet *Skills a plugin carries*, DEC-27)
compares the manifest's plugins with its skills, from files alone, so it
comes for each harness whatever its inventory is, a missing CLI or a
foreign `tack` included.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Iterator, Mapping, Sequence

from tack import agents, catalog, config, deploy, plugins, status, text
from tack.config import Config, Harness
from tack.doctor.commands import Remedies, explain
from tack.doctor.findings import Finding
from tack.doctor.plugin_skills import carried
from tack.plugins import Plan, Selected
from tack.text import tilde

# What a plugin's state in a harness says (DEC-5).
_STATES = {
    "missing": "isn't installed in {h}",
    "disabled": "is turned off in {h}; turn it on there, or limit its `harnesses` in the manifest",
    "stale": "is out of date in {h}: the copy it loads predates its files",
}


def check(
    cfg: Config, inventories: status.Inventories | None = None, plan: Plan | None = None
) -> Iterator[Finding]:
    """`inventories`, when given, holds every harness's inventory, read by the
    caller (the TUI shares it with `status`); otherwise each is read here.
    `plan`, when given, is `plugins.plan(cfg)`, made by the caller."""
    if plan is None:
        plan = plugins.plan(cfg)
    record = deploy.load_record(cfg.paths)
    if inventories is None:
        inventories = agents.inventories(cfg.paths, config.PLUGIN_HARNESSES)
    kept = plugins.kept(plan, record)
    unreadable = _unreadable(plan, kept)
    kept |= set(unreadable)
    blocked = _blocked(plan)
    remedies = Remedies(cfg)
    yield from _collisions(cfg, plan)
    for state in plan.sources:
        yield from _source(state, unreadable, blocked, remedies)
    cells = {
        (p.name, p.source): p.harnesses
        for p in status.plugin_states(cfg, plan, record, inventories)
    }
    selected = sorted(
        (sel for state in plan.sources for sel in state.selected),
        key=lambda sel: (sel.name, sel.source.name),
    )
    # The plugins whose state gets a finding of its own: one tack can't
    # deploy, whose clone is in the way or has local changes, or whose files
    # can't be read, is its source's, a collided name `name-collision`'s.
    stated = [
        s
        for s in selected
        if s.deployable
        and s.name not in plan.collisions
        and s.name not in unreadable
        and s.name not in blocked
    ]
    skills = deploy.plan(cfg)
    misfits = plugins.misfits(plan)
    skills_of: dict[str, set[str]] = {}  # one reading serves every harness (DEC-27)
    for h, inv in inventories.items():
        its = [sel for sel in stated if h in sel.harnesses]
        if h == config.ANTIGRAVITY:  # one that doesn't fit there is reported for that
            yield from _misfits([sel for sel in its if sel.unfit])
            its = [sel for sel in its if not sel.unfit]
        here = [(sel, cells[sel.name, sel.source.name][h]) for sel in its]
        targeted = any(h in sel.harnesses for sel in selected)
        twice = _carried(cfg, h, plan, skills, unreadable, skills_of)
        if isinstance(inv, agents.Outcome):
            # Where `sync` reports it (DEC-19): a missing CLI where a selected
            # plugin targets the harness, a failing `list` wherever it runs it.
            if targeted if inv.missing else _involved(cfg, h, selected, record):
                yield _unavailable(h, inv, [sel for sel, st in here if st == "unavailable"])
            yield from twice
            continue
        market = inv.marketplace(plugins.NAME)
        foreign = market is not None and not agents.is_tack(h, market, cfg.paths)
        if foreign:
            assert market is not None
            if targeted or record.plugins.get(h):
                where = tilde(market.location) if market.location else "elsewhere"
                stopped = [sel for sel, st in here if st == "conflict"]
                yield Finding(
                    "not-synced",
                    "warn",
                    f"a marketplace named {plugins.NAME!r} from {where} isn't tack's, so tack "
                    f"can't {_deploy(stopped, h)}; remove or rename that marketplace",
                    harness=h,
                    area="plugins",
                    about=_about(stopped),
                )
        else:
            for sel, st in here:
                theirs = agents.in_the_way(h, inv, record, sel.name)
                if theirs is not None:
                    yield Finding(
                        "not-synced",
                        "warn",
                        f"{plugins.in_the_way(sel.name, theirs.name)}, then run `tack sync`; or "
                        f"limit the `harnesses` of plugin {sel.name!r} in the manifest",
                        path=theirs.path,
                        harness=h,
                        area="plugins",
                        about=_about([sel]),
                    )
                elif st in _STATES:
                    message = f"plugin {sel.name!r} from {sel.source.name!r} "
                    message += _STATES[st].format(h=h)
                    command, by_hand = None, ""
                    if st != "disabled":  # tack never turns one on
                        command, by_hand = remedies.source(sel.source.name)
                    yield Finding(
                        "not-synced",
                        "warn",
                        explain(message, by_hand),
                        path=sel.clone.directory if sel.clone else sel.directory,
                        harness=h,
                        area="plugins",
                        command=command,
                        about=_about([sel]),
                    )
            if _involved(cfg, h, selected, record):
                stay = kept | set(misfits) if h == config.ANTIGRAVITY else kept
                yield from _leftovers(h, inv, plan, record, stay, remedies)
        yield from _others(cfg.harnesses[h], inv, plan, record, foreign=foreign)
        yield from twice


def _misfits(selected: Sequence[Selected]) -> Iterator[Finding]:
    for sel in selected:
        yield Finding(
            "not-synced",
            "warn",
            f"plugin {sel.name!r} from {sel.source.name!r} {plugins.misfit(sel)}; limit its "
            "`harnesses` in the manifest to the other agents, or take it out of the source's "
            "plugins",
            path=sel.directory,
            harness=config.ANTIGRAVITY,
            area="plugins",
            about=_about([sel]),
        )


def _carried(
    cfg: Config,
    h: str,
    plan: Plan,
    skills: deploy.Plan,
    unreadable: Mapping[str, str],
    skills_of: dict[str, set[str]],
) -> Iterator[Finding]:
    """`duplicate-plugin-skill` for each plugin the manifest deploys to the
    harness whose files can be read, by name: the skills it carries that the
    manifest also links there (DEC-27), or for Antigravity into Codex's
    directory, which it reads too, at the plugin's directory. No `tack fix`
    fix: the fix is a manifest edit."""
    read = [h]
    if h == config.ANTIGRAVITY and h not in skills.passed_over and deploy.reads_codexs(cfg):
        read = ["codex", h]
    links = {n: s for a in read for n, s in skills.links.get(a, {}).items()}
    for name, sel in sorted(plan.plugins.get(h, {}).items()):
        if sel.directory is None or name in unreadable:
            continue
        if name not in skills_of:
            skills_of[name] = carried(sel.directory, sel.plugin)
        both = sorted(skills_of[name] & set(links))
        if not both:
            continue
        named = [f"{s!r} (from {links[s].source.name!r})" for s in both]
        listed = named[0] if len(named) == 1 else f"{', '.join(named[:-1])} and {named[-1]}"
        one = len(both) == 1
        into, there = h, "there"
        given = [a for a in read if any(s in skills.links[a] for s in both)]
        if given != [h]:
            dirs = text.listed([tilde(cfg.harnesses[a].skills_dir) for a in given])
            into, there = f"{dirs}, where {h} reads skills", f"to {text.listed(given)}"
        yield Finding(
            "duplicate-plugin-skill",
            "warn",
            f"plugin {name!r} from {sel.source.name!r} carries {'skill' if one else 'skills'} "
            f"{listed}, which tack also links into {into}, so {h} loads {'it' if one else 'each'} "
            f"twice; stop deploying {'it' if one else 'them'} {there} as a skill, or the plugin"
            f"{'' if there == 'there' else f' to {h}'}",
            path=sel.directory,
            harness=h,
            area="plugins",
            about=_about([sel]),
        )


def _collisions(cfg: Config, plan: Plan) -> Iterator[Finding]:
    for name, (harnesses, srcs) in sorted(plan.collisions.items()):
        yield Finding(
            "name-collision",
            "error",
            f"{plugins.collided(name, harnesses, srcs)}; tack deploys none of them -- "
            "deselect all but one",
            path=cfg.manifest,
            area="plugins",
            about=tuple((src, name) for src in srcs),
        )


def _source(
    state: plugins.SourceState,
    unreadable: Mapping[str, str],
    blocked: Mapping[str, str],
    remedies: Remedies,
) -> Iterator[Finding]:
    """A source's catalog: the names it lacks, the plugins tack can't deploy,
    or that it is broken, at the catalog file, or the root when there is none;
    the plugins whose clones are in the way or have local changes, at the
    clones; and the plugins whose files can't be read, at their directories."""
    src = state.source.name
    where = catalog.find(state.root) or state.root
    if state.catalog_state == "broken":
        message = (
            f"source {src!r} has a broken plugin catalog, so tack leaves its plugins as they "
            f"are: {state.error}"
        )
        command, by_hand = remedies.lacking(src, "the catalog has to be corrected in the source")
        yield Finding(
            "not-synced",
            "warn",
            explain(message, by_hand),
            path=where,
            area="plugins",
            command=command,
        )
    if state.catalog_state == "no-catalog":
        lacks = "which has no plugin catalog"
    else:
        lacks = "whose catalog has no such plugin"
    for name in state.missing:
        message = f"the manifest selects plugin {name!r} from {src!r}, {lacks}"
        command, by_hand = remedies.lacking(
            src, "take it out of the source's plugins in the manifest"
        )
        message = explain(message, by_hand)
        yield Finding("not-synced", "warn", message, path=where, area="plugins", command=command)
    for sel in state.selected:
        it = f"plugin {sel.name!r} from {src!r}"
        path = where
        if why := plugins.undeployable(sel.plugin):
            message = f"{it} {why}; take it out of the source's plugins in the manifest"
        elif sel.clone is not None and sel.name in blocked:
            message = (
                f"{it} can't be brought to its commit, so tack leaves it as it is: "
                f"{blocked[sel.name]}"
            )
            path = sel.clone.path
        elif sel.name in unreadable:
            message = f"{it} can't be copied, so tack leaves it as it is: {unreadable[sel.name]}; "
            message += _readable(sel)
            path = sel.directory
        else:
            continue
        yield Finding("not-synced", "warn", message, path=path, area="plugins", about=_about([sel]))


def _readable(sel: Selected) -> str:
    """What to do about a plugin whose files can't be copied."""
    try:
        there = sel.directory is not None and stat.S_ISDIR(sel.directory.stat().st_mode)
    except (FileNotFoundError, NotADirectoryError):
        there = False
    except OSError:  # it is there, and can't be read
        there = True
    if there:
        return "make its files readable in the source"
    if sel.source.git is not None:
        return (
            "it has to be corrected upstream; until then, you can take it out of the source's "
            "plugins in the manifest"
        )
    entry = "correct the catalog entry that names it"
    return entry if sel.clone is not None else f"add that directory to the source, or {entry}"


def _unavailable(h: str, inv: agents.Outcome, stopped: Sequence[Selected]) -> Finding:
    """A harness whose CLI isn't on PATH, or whose `list` fails (DEC-16)."""
    if inv.missing:
        message = f"{inv.error}, so tack can't {_deploy(stopped, h)}; install it"
    else:
        message = (
            f"`{inv.command}` failed: {inv.error}; tack can't {_deploy(stopped, h)} "
            "until it succeeds"
        )
    return Finding("not-synced", "warn", message, harness=h, area="plugins", about=_about(stopped))


def _blocked(plan: Plan) -> dict[str, str]:
    """The plugins whose clones `sync` would bring but can't, being in the
    way or having local changes, each with why, as `sync` gives it (DEC-19)."""
    out: dict[str, str] = {}
    for name, sel in plugins.brought(plan).items():
        if (error := plugins.blocked(sel)) is not None:
            out[name] = error
    return out


def _unreadable(plan: Plan, kept: set[str]) -> dict[str, str]:
    """The plugins `sync` would copy whose files can't be read, so that the
    copy fails, each with the reason `sync` gives (DEC-19). A kept plugin
    isn't copied."""
    out: dict[str, str] = {}
    seen = set(kept)
    for by_name in plan.plugins.values():
        for name, sel in by_name.items():
            if name in seen or sel.directory is None:
                continue
            seen.add(name)
            digest = plugins.files_hash(sel.directory)
            if isinstance(digest, plugins.Unreadable):
                out[name] = digest.reason
    return out


def _involved(cfg: Config, h: str, selected: Sequence[Selected], record: deploy.Record) -> bool:
    """Whether `sync` runs this harness's steps at all: a selected plugin
    targets it, the record lists one there, or tack's marketplace exists."""
    return (
        any(h in sel.harnesses for sel in selected)
        or bool(record.plugins.get(h))
        or (h in config.MARKETPLACE_HARNESSES and os.path.lexists(cfg.paths.marketplace_dir))
    )


def _leftovers(
    h: str,
    inv: agents.Inventory,
    plan: Plan,
    record: deploy.Record,
    kept: set[str],
    remedies: Remedies,
) -> Iterator[Finding]:
    """tack's plugins there that step 4 would uninstall. Claude Code lists
    every install, and so does Antigravity; Codex hides one whose catalog entry
    is gone, so there the record's count too."""
    candidates = set(agents.tack_plugins(h, inv, record))
    if h == "codex":
        candidates.update(record.plugins.get(h, {}))
    for name in sorted(candidates - set(plan.plugins[h]) - kept):
        # `sync` keeps what a source it holds selects, or was installed from.
        came_from = [s.source.name for s in plan.sources if name in {p.name for p in s.selected}]
        if was := record.plugins.get(h, {}).get(name):
            came_from.append(was.source)
        command, by_hand = remedies.leftover(*came_from)
        yield Finding(
            "not-synced",
            "warn",
            explain(
                f"{name if h == config.ANTIGRAVITY else f'{name}@{plugins.NAME}'} is installed "
                f"in {h}, but the manifest doesn't deploy "
                f"{name!r} there",
                by_hand,
            ),
            harness=h,
            area="plugins",
            command=command,
        )


def _others(
    harness: Harness,
    inv: agents.Inventory,
    plan: Plan,
    record: deploy.Record,
    *,
    foreign: bool,
) -> Iterator[Finding]:
    """The plugins a harness has from marketplaces that aren't tack's (a
    foreign `tack` among them), at user scope in Claude Code, as in `sync`:
    `duplicate-plugin` for one the manifest deploys there (none with a foreign
    `tack`, where nothing is tack's), whatever `ignore_marketplaces` says, by
    name; then `unmanaged-plugin` for each other one whose marketplace isn't
    ignored, by id."""
    h = harness.name
    if h == config.ANTIGRAVITY:
        yield from _unmanaged(inv, plan, record)
        return
    theirs = sorted(
        (
            p
            for p in inv.plugins
            if (foreign or p.marketplace != plugins.NAME)
            and (h != "claude-code" or p.scope == "user")
        ),
        key=lambda p: p.id,
    )
    twins: dict[str, list[agents.Installed]] = {}
    if not foreign:
        for p in theirs:
            if p.name in plan.plugins[h]:
                twins.setdefault(p.name, []).append(p)
    for name, others in sorted(twins.items()):
        ids = " and ".join(p.id for p in others)
        yield Finding(
            "duplicate-plugin",
            "warn",
            f"the manifest deploys {name}@{plugins.NAME} to {h}, which also has {ids}: it loads "
            f"both; uninstall {'it' if len(others) == 1 else 'them'}, or stop deploying "
            f"{name!r} there",
            harness=h,
            area="plugins",
            about=_about([plan.plugins[h][name]]),
        )
    for p in theirs:
        if p.name in twins or p.marketplace in harness.ignore_marketplaces:
            continue
        yield Finding(
            "unmanaged-plugin",
            "info",
            f"{p.id} is installed in {h} outside tack; select it from its source in the "
            f"manifest, or add {p.marketplace!r} to [harness.{h}] ignore_marketplaces",
            harness=h,
            area="plugins",
        )


def _unmanaged(inv: agents.Inventory, plan: Plan, record: deploy.Record) -> Iterator[Finding]:
    """`unmanaged-plugin` in Antigravity: what the record doesn't list and
    isn't in a selected plugin's way, which is a `conflict`. Selecting one that
    is still installed would make it one, so it goes first."""
    h = config.ANTIGRAVITY
    targeted = [
        sel.name
        for state in plan.sources
        for sel in state.selected
        if h in sel.harnesses and sel.name not in plan.collisions
    ]
    found = (agents.in_the_way(h, inv, record, name) for name in targeted)
    skip = {*agents.tack_plugins(h, inv, record), *(p.name for p in found if p is not None)}
    for p in sorted(inv.plugins, key=lambda p: p.name):
        if p.name in skip:
            continue
        yield Finding(
            "unmanaged-plugin",
            "info",
            f"{p.id} is installed in {h} outside tack; to have tack manage it, uninstall it "
            f"there (`{agents.uninstall(h, p.name)}`), then select it from its source in the "
            "manifest",
            harness=h,
            area="plugins",
        )


def _about(selected: Sequence[Selected]) -> tuple[tuple[str, str], ...]:
    return tuple((sel.source.name, sel.name) for sel in selected)


def _deploy(stopped: Sequence[Selected], h: str) -> str:
    """What a harness's problem stops: the plugins it names, or, when each
    plugin has a finding of its own (or there is none), the harness."""
    names = [repr(sel.name) for sel in stopped]
    if not names:
        return f"manage {h}'s plugins"
    if len(names) == 1:
        return f"deploy plugin {names[0]} to {h}"
    return f"deploy plugins {', '.join(names[:-1])} and {names[-1]} to {h}"
