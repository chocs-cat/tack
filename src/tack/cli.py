"""tack command line.

    tack sync [--dry-run] [--adopt]                         deploy what the manifest says
    tack status                                             what is deployed where; projects
    tack outdated [SOURCE...] [--diff]                      what upstream has changed
    tack update [SOURCE...] [--dry-run]                     move pins to upstream's tip
    tack add GIT_URL|PATH [--name N] [--skill S...] ...     add a source
    tack remove SOURCE [--dry-run]                          remove a source
    tack config get [KEY]                                   show the manifest's settings
    tack config set KEY VALUE... [--dry-run]                change one (--add, --remove: a list's)
    tack config unset KEY [--dry-run]                       put one back to its default
    tack doctor [PATH...] [--global-only|--projects-only]   audit
    tack fix [PATH [FIX...]] [--from HARNESS] [--dry-run]   apply doctor's fixes to a project
                             [--yes]                        (in a terminal, it asks first)
    tack upgrade [--dry-run]                                upgrade tack itself
    tack                                                    the TUI (in a terminal)

Every command takes --json (the result goes to stdout as JSON) and
--config DIR (the directory holding tack.toml). sync, update, add, remove and
fix also commit pending edits to the skills of path sources with `autocommit`;
--no-commit (or TACK_NO_COMMIT=1) skips that for one run. upgrade reads no manifest,
so it ignores --config. `tack scaffold FIX PATH`, fix's old form, still works.

Exit codes: 0 ok / nothing to report, 1 findings or a partial failure,
2 usage or configuration error, 130 interrupted by Ctrl-C.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, is_dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

from tack import (
    __version__,
    autopath,
    commit,
    config,
    doctor,
    edit,
    git,
    notice,
    outdated,
    scaffold,
    selfupgrade,
    settings,
    status,
    sync,
    text,
    update,
)
from tack.config import Config, ConfigError, UsageError
from tack.doctor.findings import Finding
from tack.text import tilde

EXIT_OK, EXIT_FINDINGS, EXIT_USAGE, EXIT_INTERRUPTED = 0, 1, 2, 130
CHECK = "upgrade.check"

# What tack is, as design.md defines it, and its commands' groups (DEC-37).
WHAT = """\
tack makes your coding agents interchangeable: whether you start Claude Code
or Codex, you get the same skills, plugins, instructions and hooks, globally
and in your projects."""
GLOBAL = "Global: what your agents have everywhere, managed by tack from tack.toml"
PROJECTS = "Projects: what a repository gives any agent, checked by tack, fixed on request"
ITSELF = "tack itself"


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="print the result as JSON")
    common.add_argument(
        "--config",
        metavar="DIR",
        help="the directory holding tack.toml (default: $TACK_CONFIG, else ~/.config/tack)",
    )

    dry = argparse.ArgumentParser(add_help=False)
    dry.add_argument("--dry-run", action="store_true", help="say what would change; change nothing")

    # For the commands that change what is deployed or a project, and so auto-commit.
    changes = argparse.ArgumentParser(add_help=False, parents=[dry])
    changes.add_argument(
        "--no-commit",
        action="store_true",
        help="don't auto-commit edits to your own skills this run (also: TACK_NO_COMMIT=1)",
    )

    parser = argparse.ArgumentParser(
        prog="tack",
        usage="tack [-h] [--version] [COMMAND ...]",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="`tack COMMAND --help` says more about a command.\n"
        "`tack` alone, in a terminal, opens the TUI.",
    )
    parser.add_argument("--version", action="version", version=f"tack {__version__}")
    # argparse can't group commands, so the description lists them.
    sub = parser.add_subparsers(
        dest="command", metavar="COMMAND", prog=parser.prog, help=argparse.SUPPRESS
    )
    groups: dict[str, list[str]] = {GLOBAL: [], PROJECTS: [], ITSELF: []}

    def add(group: str, name: str, *, help: str, **kwargs: Any) -> argparse.ArgumentParser:
        groups[group].append(f"  {name:<9} {help}")
        return sub.add_parser(name, help=help, **kwargs)

    p = add(
        GLOBAL,
        "sync",
        parents=[common, changes],
        help="make every agent match the manifest and the lockfile",
        description="Fetch and check out git sources at their pins (pinning new ones), "
        "link the selected skills into each harness, and remove tack's links to skills "
        "no longer selected. Exits 1 on a conflict or a source it couldn't update.",
    )
    p.add_argument(
        "--adopt",
        action="store_true",
        help="take over conflicting entries (a real directory is moved aside, never deleted)",
    )
    p.set_defaults(func=cmd_sync)

    p = add(
        GLOBAL,
        "status",
        parents=[common],
        help="what is deployed where, and whether each project is in step",
        description="Global: each source's state, and where its skills and plugins are "
        "deployed. Projects: the repository you are in and those under projects.roots, and "
        "what is wrong with each. Read-only; exits 0 whatever it finds.",
    )
    p.set_defaults(func=cmd_status)

    p = add(
        GLOBAL,
        "outdated",
        parents=[common],
        help="how far each git source's pin is behind upstream",
        description="Fetch each git source and compare its pin with the tip of its ref: "
        "the commits between them and the selected skills and plugins that changed. "
        "Moves nothing. "
        "Exits 1 when a source is behind or can't be compared.",
    )
    p.add_argument("sources", nargs="*", metavar="SOURCE", help="these sources (default: all)")
    p.add_argument(
        "--diff", action="store_true", help="show the diff of the changed skills and plugins"
    )
    p.set_defaults(func=cmd_outdated)

    p = add(
        GLOBAL,
        "update",
        parents=[common, changes],
        help="move git sources' pins to upstream's tip, then sync",
        description="Re-pin git sources to the current tip of their refs, write the "
        "lockfile, and sync. `tack outdated --diff` shows what that takes in. "
        "`tack upgrade` upgrades tack itself.",
    )
    p.add_argument("sources", nargs="*", metavar="SOURCE", help="these sources (default: all)")
    p.set_defaults(func=cmd_update)

    p = add(
        GLOBAL,
        "add",
        parents=[common, changes],
        help="add a source to the manifest, then sync",
        description="Add a git repository (a URL) or a local directory as a source. A git "
        "source is pinned to the tip of its ref and fetched first; nothing is written unless "
        "it deploys cleanly. --shipped adds tack's own plugin, which takes no other source "
        "option.",
    )
    p.add_argument(
        "spec", metavar="GIT_URL|PATH", nargs="?", help="a git URL, or a directory of your own"
    )
    p.add_argument(
        "--shipped", action="store_true", help="add tack's own plugin, from this installed tack"
    )
    p.add_argument("--name", metavar="N", help="the source's name (default: from the URL or path)")
    p.add_argument(
        "--skill",
        dest="skills",
        metavar="S",
        nargs="+",
        action="extend",
        default=[],
        help="deploy only these skills (default: all of them; none with --plugin)",
    )
    p.add_argument(
        "--plugin",
        dest="plugins",
        metavar="P",
        nargs="+",
        action="extend",
        default=[],
        help="deploy these plugins from the source's catalog (default: none)",
    )
    p.add_argument("--ref", metavar="R", help="the branch or tag to follow (default: the remote's)")
    p.add_argument("--subdir", metavar="D", help="where the skills are (default: skills)")
    p.set_defaults(func=cmd_add)

    p = add(
        GLOBAL,
        "remove",
        parents=[common, changes],
        help="remove a source, its links and its checkout",
        description="Remove a source from the manifest and the lockfile, sync (removing its "
        "links), and delete tack's checkout of it unless that has local changes.",
    )
    p.add_argument("source", metavar="SOURCE")
    p.set_defaults(func=cmd_remove)

    p = add(
        ITSELF,
        "config",
        help="show or change the manifest's settings",
        description="Read and change the manifest's settings, under the keys `tack config get` "
        "lists. Changes don't sync; the result names the command that applies them.",
    )
    actions = p.add_subparsers(dest="action", metavar="ACTION", required=True)

    p = actions.add_parser(
        "get", parents=[common], help="a setting's value, or every setting's (read-only)"
    )
    p.add_argument("key", nargs="?", metavar="KEY", help="the setting (default: all of them)")
    p.set_defaults(func=cmd_config_get)

    p = actions.add_parser(
        "set",
        parents=[common, dry],
        help="change a setting (doesn't sync)",
        description="Set a setting to a value, or a list to all the values given. --add and "
        "--remove change a list's entries instead.",
    )
    p.add_argument("key", metavar="KEY")
    p.add_argument("values", nargs="*", metavar="VALUE", help="the value, or a list's entries")
    for flag, what in (("add", "add these entries to a list"), ("remove", "take these out of it")):
        p.add_argument(
            f"--{flag}", metavar="VALUE", nargs="+", action="extend", default=[], help=what
        )
    p.set_defaults(func=cmd_config_set)

    p = actions.add_parser(
        "unset", parents=[common, dry], help="put a setting back to its default (doesn't sync)"
    )
    p.add_argument("key", metavar="KEY")
    p.set_defaults(func=cmd_config_unset)

    p = add(
        PROJECTS,
        "doctor",
        parents=[common],
        help="what one agent can't see or will drift, here and globally",
        description="Audit both scopes. Global: the skills, plugins, instructions and hooks "
        "your agents have everywhere. Projects: the repository you are in and those under "
        "projects.roots, for what one agent sees and another doesn't, or what will drift. Each "
        "problem comes with the command that fixes it, or what to do by hand. "
        "Exits 1 when there is an error or a warning.",
    )
    p.add_argument(
        "paths",
        nargs="*",
        metavar="PATH",
        help="audit these projects (or search these directories) instead of the repository you "
        "are in and the configured roots",
    )
    scope = p.add_mutually_exclusive_group()
    scope.add_argument("--global-only", action="store_true", help="skip the project checks")
    scope.add_argument("--projects-only", action="store_true", help="skip the global checks")
    p.set_defaults(func=cmd_doctor)

    whose = argparse.ArgumentParser(add_help=False)
    whose.add_argument(
        "--from",
        dest="source",
        metavar="HARNESS",
        help="for hooks: whose version wins where both harnesses have a hook but differ",
    )

    p = add(
        PROJECTS,
        "fix",
        parents=[common, changes, whose],
        help="apply doctor's fixes to a project (never commits there)",
        description="Write, move and remove files in a project so that doctor's findings "
        "with a fix go away. Tracked files move through git and what tack writes is staged; "
        "nothing is committed in the project. In a terminal it shows the changes and asks "
        "first. Exits 1 when a fix can't be applied safely: "
        "that one changes nothing, and the others go ahead.",
    )
    p.add_argument(
        "path",
        nargs="?",
        metavar="PATH",
        help="the project (default: the repository the current directory is in)",
    )
    # Checked in cmd_fix, not by `choices`, which refuses none at all on Python
    # 3.11, and answers the swapped order before the error that explains it.
    p.add_argument(
        "fixes",
        nargs="*",
        metavar="FIX",
        help=f"only these: {', '.join(scaffold.FIXES)} (default: all the project needs)",
    )
    p.add_argument("--yes", action="store_true", help="don't ask before applying the fixes")
    p.set_defaults(func=cmd_fix)

    # The old form of `fix`, frozen; without a `help`, `--help` leaves it out.
    p = sub.add_parser(
        "scaffold",
        parents=[common, changes, whose],
        description="Write, move and remove files in a project so that doctor's findings "
        "with this fix go away. Tracked files move through git and what tack writes is "
        "staged; nothing is committed. Exits 1 when the fix can't be applied safely, "
        "having changed nothing.",
    )
    p.add_argument(
        "fix", choices=list(scaffold.FIXES), metavar="FIX", help=", ".join(scaffold.FIXES)
    )
    p.add_argument("path", metavar="PATH", help="the project")
    p.set_defaults(func=cmd_scaffold)

    p = add(
        ITSELF,
        "upgrade",
        parents=[common],
        help="upgrade tack itself (sources' pins: update)",
        description="Upgrade tack with the tool that installed it: Homebrew, uv, pipx or pip. "
        "Reads no manifest. `tack update` is the command that moves sources' pins.",
    )
    p.add_argument("--dry-run", action="store_true", help="show the commands; run nothing")
    listed = ["\n".join([title, *commands]) for title, commands in groups.items()]
    parser.description = "\n\n".join([WHAT, *listed])
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    except KeyboardInterrupt:
        print("\ntack: interrupted", file=sys.stderr)
        return EXIT_INTERRUPTED


def _main(argv: list[str] | None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        if _terminal(sys.stdin, sys.stdout):
            from tack import tui

            restart = tui.run()
            return EXIT_OK if restart is None else _restart(restart)
        parser.print_help(sys.stderr)
        return EXIT_USAGE
    if args.command == "upgrade":
        # Before the manifest is read: one this tack is too old for can be the
        # reason to upgrade. No automatic path either: the tack it installs runs it.
        return cmd_upgrade(args)
    cfg = None
    try:
        directory = config.expand(args.config) if args.config else None
        cfg = config.load(directory)
        if _interactive(args):
            _automatic(args, cfg)
            cfg = None
            cfg = config.load(directory)  # as the path left it
        code = args.func(args, cfg)
    except (ConfigError, UsageError) as e:
        if args.json:
            kind = "config" if isinstance(e, ConfigError) else "usage"
            print(json.dumps({"error": kind, "message": str(e)}, indent=2))
        else:
            print(f"tack: {e}", file=sys.stderr)
        code = EXIT_USAGE
    # With a manifest that didn't load, whether to look isn't known.
    if cfg is not None and cfg.upgrade_check and _interactive(args) and not _settles(args, CHECK):
        _releases()
    return code


def _restart(command: list[str]) -> int:
    """Become the tack that has just replaced this one, with the same environment
    and folder, and so the same manifest (design.md *Upgrading tack*). This one's
    files may be gone, so nothing here may import anything."""
    sys.stdout.flush()
    sys.stderr.flush()
    selfupgrade.forget_typing()
    try:
        os.execv(command[0], command)
    except OSError as e:
        again = "tack" if len(command) == 1 else shlex.join(command)
        print(
            f"tack: tack was upgraded, but couldn't restart ({command[0]}: {e.strerror}); "
            f"run `{again}` to start it",
            file=sys.stderr,
        )
    return EXIT_FINDINGS


def _releases() -> None:
    """After a command: say that a release is out, and start the day's look for
    one (design.md *Upgrading tack*). Whatever is wrong here is no concern of
    the command's, or worth a line."""
    try:
        install = selfupgrade.detect()
        if said := notice.line(install):
            print(f"tack: {said}", file=sys.stderr)
        notice.look_if_due(install)
    except Exception:
        pass


def _interactive(args: argparse.Namespace) -> bool:
    """Whether a person is running this command: a script, or an agent driving
    tack, never triggers the automatic path."""
    if args.json or getattr(args, "dry_run", False):
        return False
    return _terminal(sys.stdin, sys.stdout, sys.stderr)


def _terminal(*streams: TextIO | None) -> bool:
    """Whether each is a terminal. Python makes a closed standard stream None."""
    return all(s is not None and s.isatty() for s in streams)


def _automatic(args: argparse.Namespace, cfg: Config) -> None:
    """The automatic path before a command (design.md *Offering, switching and
    refreshing*). It speaks on stderr, so the command's output stays its own,
    and changes no exit code."""
    try:
        due = autopath.due(cfg)
    except Exception as e:  # the command goes on, and says what is wrong itself
        _say(autopath.Report(failure=f"couldn't check tack's plugin: {e}"))
        return
    if due == "switch":
        _say(autopath.switch(cfg))
    elif due == "refresh":
        _say(autopath.refresh(cfg))
    elif due == "offer" and not _settles_the_offer(args):
        now = datetime.now(UTC)
        if not autopath.asked_lately(cfg, now):
            autopath.record_asked(cfg, now)
            answer = _ask()
            if answer == "install":
                _say(autopath.install(cfg))
            elif answer == "never":
                _say(autopath.never(cfg))


def _settles_the_offer(args: argparse.Namespace) -> bool:
    return args.shipped if args.command == "add" else _settles(args, "plugin.offer")


def _settles(args: argparse.Namespace, key: str) -> bool:
    """Whether this is `tack config` on the setting `key`."""
    return args.command == "config" and getattr(args, "key", None) == key


def _ask() -> str:
    """The offer: "install", "never" or, for anything else, "later"."""
    print(
        "tack has a plugin that teaches your coding agents to use it.\n"
        "Install it? [i]nstall, [n]ot now, [d]on't ask again: ",
        end="",
        file=sys.stderr,
        flush=True,
    )
    answer = sys.stdin.readline().strip().lower()
    if answer in ("i", "install"):
        return "install"
    return "never" if answer in ("d", "don't ask again") else "later"


def _say(report: autopath.Report) -> None:
    for line in (report.notice, report.failure):
        if line:
            print(f"tack: {line}", file=sys.stderr)


def _plain(obj: Any) -> Any:
    """A result as JSON-ready data."""
    if is_dataclass(obj) and not isinstance(obj, type):
        return {k: _plain(v) for k, v in asdict(obj).items()}
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_plain(v) for v in obj]
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, datetime):
        return obj.isoformat().replace("+00:00", "Z")
    return obj


def _print_json(data: Any) -> None:
    print(json.dumps(_plain(data), indent=2, ensure_ascii=False))


# --- sync ------------------------------------------------------------------------


def cmd_sync(args: argparse.Namespace, cfg: Config) -> int:
    result = sync.sync(cfg, dry_run=args.dry_run, adopt=args.adopt)
    return _report(args, _autocommit(args, cfg, result))


def cmd_update(args: argparse.Namespace, cfg: Config) -> int:
    result = update.update(cfg, args.sources, dry_run=args.dry_run)
    return _report(args, _autocommit(args, cfg, result), idle="already up to date")


def cmd_add(args: argparse.Namespace, cfg: Config) -> int:
    described = [
        flag
        for flag, value in (
            ("GIT_URL|PATH", args.spec),
            ("--name", args.name),
            ("--skill", args.skills),
            ("--plugin", args.plugins),
            ("--ref", args.ref),
            ("--subdir", args.subdir),
        )
        if value not in (None, [])
    ]
    if args.shipped:
        if described:
            raise UsageError(f"--shipped takes no {', '.join(described)}")
        result = edit.add_shipped(cfg, dry_run=args.dry_run)
        return _report(args, _autocommit(args, cfg, result))
    if args.spec is None:
        raise UsageError("add needs a git URL or a path, or --shipped")
    result = edit.add(
        cfg,
        args.spec,
        name=args.name,
        skills=args.skills,
        plugins=args.plugins,
        ref=args.ref,
        subdir=args.subdir,
        dry_run=args.dry_run,
    )
    return _report(args, _autocommit(args, cfg, result))


def cmd_remove(args: argparse.Namespace, cfg: Config) -> int:
    result = edit.remove(cfg, args.source, dry_run=args.dry_run)
    return _report(args, _autocommit(args, cfg, result))


def cmd_fix(args: argparse.Namespace, cfg: Config) -> int:
    project = _project(args)
    if _interactive(args) and not args.yes:
        # A plan to look at, never to apply: the files can change while it asks.
        result = _fix(args, cfg, project, dry_run=True)
        if result.changes:
            if not _confirmed(_fix_text(result, args.fixes)):
                print("nothing changed")
                return EXIT_OK
            result = _fix(args, cfg, project, dry_run=False)
    else:
        result = _fix(args, cfg, project, dry_run=args.dry_run)
    if args.json:
        _print_json(result)
    else:
        print(_fix_text(result, args.fixes))
    return EXIT_FINDINGS if result.problems else EXIT_OK


def _confirmed(preview: str) -> bool:
    """Show what `fix` would do and ask (DEC-39): anything but a yes is a no.
    On stderr, so that Ctrl-C leaves nothing on stdout."""
    print(f"{preview}\n\nApply these changes? [y/N] ", end="", file=sys.stderr, flush=True)
    try:
        answer = sys.stdin.readline()
    except (OSError, ValueError):  # the terminal is gone, or that wasn't text
        answer = ""
    if not answer.endswith("\n"):
        print(file=sys.stderr)
    return answer.strip().lower() in ("y", "yes")


def _project(args: argparse.Namespace) -> Path:
    """The directory `fix` works on: PATH as given, else the repository around
    the current directory."""
    if args.path is None:
        top = git.toplevel(Path.cwd())
        if top is None:
            raise UsageError(
                "this directory isn't in a git repository; name the project: `tack fix PATH`"
            )
        return top
    project = config.expand(args.path).absolute()
    if args.path in scaffold.FIXES and not project.is_dir():
        names = [args.path, *(a for a in args.fixes if a in scaffold.FIXES)]
        path = next((a for a in args.fixes if a not in scaffold.FIXES), ".")
        raise UsageError(f"the project comes first: `{shlex.join(['tack', 'fix', path, *names])}`")
    return project


def _fix(args: argparse.Namespace, cfg: Config, project: Path, *, dry_run: bool) -> scaffold.Fixed:
    result = scaffold.fix(cfg, project, args.fixes, source=args.source, dry_run=dry_run)
    if not (args.no_commit or commit.disabled()):
        result.extend(commit.autocommit(cfg, dry_run=dry_run, fixing=project))
    return result


def _fix_text(result: scaffold.Fixed, fixes: Sequence[str]) -> str:
    """The project, what changed in it (and what auto-commit did, which names
    its source), then what is left to do by hand."""
    lines = [f"project: {tilde(result.project)}"]
    if not any(x.source is None for x in (*result.changes, *result.problems)):
        if fixes:
            lines.append(f"nothing to fix with {', '.join(fixes)}")
        else:
            lines.append("nothing to fix" if not result.by_hand else "nothing tack can fix")
    if result.changes or result.problems or result.notes:
        lines += ["", text.result_text(result, "no changes")]
    if result.by_hand:
        lines += ["", "left to do by hand:"]
        for f in result.by_hand:
            where = f.path or result.project
            if where != result.project and where.is_relative_to(result.project):
                where = where.relative_to(result.project)
            lines.append(f"  {tilde(where)}: {f.message}")
    return "\n".join(lines)


def cmd_scaffold(args: argparse.Namespace, cfg: Config) -> int:
    project = config.expand(args.path).absolute()
    result = scaffold.scaffold(cfg, args.fix, project, source=args.source, dry_run=args.dry_run)
    return _report(args, _autocommit(args, cfg, result), idle="nothing to fix")


def _autocommit(args: argparse.Namespace, cfg: Config, result: sync.Result) -> sync.Result:
    """`result`, followed by the auto-commit that ends every command changing
    things (with the manifest as it was when the command started)."""
    if args.no_commit or commit.disabled():
        return result
    return result.extend(commit.autocommit(cfg, dry_run=args.dry_run))


def _report(args: argparse.Namespace, result: sync.Result, idle: str = "already in sync") -> int:
    if args.json:
        _print_json(result)
    else:
        print(text.result_text(result, idle))
    return EXIT_FINDINGS if result.problems else EXIT_OK


# --- upgrade ---------------------------------------------------------------------


def cmd_upgrade(args: argparse.Namespace) -> int:
    install = selfupgrade.detect()
    result = selfupgrade.plan(install)
    notice.keep(install, result.latest)
    say = not args.json
    if result.action == "planned" and not args.dry_run:
        if say:
            # Flushed, so that it comes before what the installer prints.
            print(f"upgrading tack: {selfupgrade.by_hand(install)}", flush=True)
        # With --json, stdout is the result's: the installer writes to stderr.
        result = selfupgrade.run(install, result, stdout=2 if args.json else None)
    if args.json:
        _print_json(result)
    elif result.ok:
        print(selfupgrade.told(install, result))
    else:
        print(f"tack: {selfupgrade.told(install, result)}", file=sys.stderr)
    return EXIT_OK if result.ok else EXIT_FINDINGS


# --- config ----------------------------------------------------------------------


def cmd_config_get(args: argparse.Namespace, cfg: Config) -> int:
    if args.key is None:
        every = settings.get_all(cfg)
        if args.json:
            _print_json({"settings": every})
        else:
            print(_settings_text(every))
        return EXIT_OK
    setting = settings.get(cfg, args.key)
    if args.json:
        _print_json(setting)
    else:
        for line in _value_lines(setting.value):
            print(line)
    return EXIT_OK


def _value_lines(value: str | bool | list[str] | None) -> list[str]:
    """A setting's value, a list one entry per line; nothing for no value."""
    if value is None:
        return []
    if isinstance(value, bool):
        return ["true" if value else "false"]
    return [value] if isinstance(value, str) else value


def _settings_text(every: Sequence[settings.Setting]) -> str:
    width = max(len(s.key) for s in every)
    return "\n".join(
        f"{s.key:<{width}}  {', '.join(_value_lines(s.value)) or '-'}"
        + ("" if s.set else "  (default)")
        for s in every
    )


def cmd_config_set(args: argparse.Namespace, cfg: Config) -> int:
    result = settings.set_value(
        cfg, args.key, args.values, add=args.add, remove=args.remove, dry_run=args.dry_run
    )
    return _report(args, result, idle="nothing to change")


def cmd_config_unset(args: argparse.Namespace, cfg: Config) -> int:
    result = settings.unset(cfg, args.key, dry_run=args.dry_run)
    return _report(args, result, idle="nothing to change")


# Each severity for people: one, and several.
_SEVERITY = {"error": ("error", "errors"), "warn": ("warning", "warnings"), "info": ("info",) * 2}


# --- status ----------------------------------------------------------------------


def cmd_status(args: argparse.Namespace, cfg: Config) -> int:
    st, audited = status.status(cfg), doctor.check_projects(cfg)
    if args.json:
        _print_json({**_plain(st), **_plain(audited)})
    else:
        projects = _status_projects(audited, cfg)
        print("\n".join(["Global", "", _status_text(st, cfg), "", "Projects", *projects]))
    return EXIT_OK


def _status_projects(audited: doctor.Projects, cfg: Config) -> list[str]:
    lines = []
    width = max((len(tilde(p.path)) for p in audited.projects), default=0)
    for p in sorted(audited.projects, key=lambda p: str(p.path)):
        lines.append(f"  {tilde(p.path):<{width}}  {_counted(p.findings) or 'in step'}")
        lines += _findings_text(p.findings, p.path)
    if audited.clones:
        lines.append(f"  {_skipped(audited.clones)}")
    return lines or [f"  {_no_projects(cfg)}"]


def _findings_text(findings: Sequence[Finding], project: Path | None = None) -> list[str]:
    """Each finding: the problem, where it is, and the command that fixes it.
    Never its id, which is for scripts (design.md *`doctor` checks*)."""
    indent = "  " if project is None else "    "
    lines = []
    for f in findings:
        lines.append(f"{indent}{_SEVERITY[f.severity][0]:<7}  {f.message}")
        if f.path:
            inside = project is not None and f.path.is_relative_to(project)
            where = f.path.relative_to(project) if inside and project else tilde(f.path)
            lines.append(f"{indent}{'':<7}  in: {where}")
        if f.command:
            lines.append(f"{indent}{'':<7}  fix: {shlex.join(f.command)}")
    return lines


def _skipped(clones: Sequence[Path]) -> str:
    return f"{text.plural(len(clones), 'clone')} of others' projects skipped"


def _no_projects(cfg: Config) -> str:
    """What to say when there is no project to check (DEC-38)."""
    if cfg.roots:
        return f"no git repository under {', '.join(map(tilde, cfg.roots))}"
    return (
        "none: this directory isn't in a repository tack covers, and projects.roots isn't set; "
        "`tack config set projects.roots DIR` names a folder that holds your projects"
    )


def _counted(findings: Sequence[Finding]) -> str:
    """How many of each severity, or "" for none."""
    counts = {s: sum(f.severity == s for f in findings) for s in _SEVERITY}
    return ", ".join(f"{n} {_SEVERITY[s][n != 1]}" for s, n in counts.items() if n)


def _status_text(st: status.Status, cfg: Config) -> str:
    if not st.sources:
        where = tilde(cfg.manifest or cfg.paths.manifest)
        return f"no sources in {where}"
    width = max(len(s.name) for s in st.sources)
    selecting = {src.name for src in cfg.sources if src.plugins != ()}
    lines = ["sources"]
    for s in st.sources:
        if s.kind == "shipped":
            lines.append(f"  {s.name:<{width}}  tack's own plugin (version {s.version})")
        elif s.kind == "path":
            lines.append(f"  {s.name:<{width}}  {tilde(s.location)}")
        else:
            lines.append(f"  {s.name:<{width}}  {s.location} ({s.ref or 'default branch'})")
        notes = []
        if s.commit and s.locked:
            notes.append(f"pinned {s.commit[:12]} on {s.locked.date().isoformat()}")
        if s.state != "ok":
            notes.append(text.source_note(s.state, s.name, s.root))
        notes.append(text.plural(len(s.skills), "skill"))
        if s.name in selecting:
            notes.append(text.plural(len(s.plugins), "plugin"))
        if s.uncommitted:
            notes.append(f"uncommitted edits to {', '.join(s.uncommitted)}")
        if s.unpushed:
            notes.append(f"unpushed commits touching {', '.join(s.unpushed)}")
        lines.append(f"  {'':<{width}}  {'; '.join(notes)}")

    if st.skills:
        rows = [(k.name, k.source, k.harnesses) for k in st.skills]
        lines += ["", *_state_table("skill", rows, list(cfg.harnesses), "collision")]
    if st.plugins:
        rows = [(p.name, p.source, p.harnesses) for p in st.plugins]
        lines += ["", *_state_table("plugin", rows, config.PLUGIN_HARNESSES, "unavailable")]
    return "\n".join(lines)


def _state_table(
    what: str,
    rows: Sequence[tuple[str, str, Mapping[str, str]]],
    harnesses: Sequence[str],
    widest: str,
) -> list[str]:
    """A table of `what`, its source, and its state in each harness (`-`
    where it doesn't target one), each harness column at least as wide as
    `widest`."""
    name_w = max(len(what), *(len(name) for name, _, _ in rows))
    src_w = max(len("source"), *(len(src) for _, src, _ in rows))
    cols = [max(len(h), len(widest)) for h in harnesses]
    head = "  ".join(f"{h:<{w}}" for h, w in zip(harnesses, cols, strict=True))
    lines = [f"{what:<{name_w}}  {'source':<{src_w}}  {head}".rstrip()]
    for name, src, states in rows:
        cells = "  ".join(
            f"{states.get(h, '-'):<{w}}" for h, w in zip(harnesses, cols, strict=True)
        )
        lines.append(f"{name:<{name_w}}  {src:<{src_w}}  {cells}".rstrip())
    return lines


# --- outdated --------------------------------------------------------------------

_SHOWN_COMMITS = 10


def cmd_outdated(args: argparse.Namespace, cfg: Config) -> int:
    report = outdated.outdated(cfg, args.sources, diff=args.diff)
    if args.json:
        _print_json(report)
    else:
        print(_outdated_text(report, {s.name for s in cfg.sources if s.plugins != ()}))
    return EXIT_FINDINGS if report.failed else EXIT_OK


def _outdated_text(report: outdated.Report, with_plugins: set[str]) -> str:
    """`with_plugins` names the sources that select plugins."""
    if not report.sources:
        return "no git sources"
    width = max(len(s.name) for s in report.sources)
    pad = " " * (width + 2)
    lines: list[str] = []
    for s in report.sources:
        on = f"on {s.ref}" if s.ref else "on the default branch"
        if s.state == "current":
            lines.append(f"{s.name:<{width}}  up to date {on} ({(s.pin or '')[:12]})")
            continue
        if s.state != "behind":
            lines.append(f"{s.name:<{width}}  {s.message}")
            continue
        span = f"{(s.pin or '')[:12]} -> {(s.tip or '')[:12]}"
        lines.append(f"{s.name:<{width}}  {text.plural(s.behind, 'commit')} behind {on} ({span})")
        if s.rewritten:
            lines.append(f"{pad}upstream rewrote its history: the tip no longer contains the pin")
        lines += [pad + line for line in text.upstream_changes(s, s.name in with_plugins)]
        lines += [f"{pad}{c.commit[:12]} {c.subject}" for c in s.commits[:_SHOWN_COMMITS]]
        if len(s.commits) > _SHOWN_COMMITS:
            lines.append(f"{pad}... and {len(s.commits) - _SHOWN_COMMITS} more")
        if s.diff:
            lines += ["", s.diff.rstrip("\n"), ""]
    while lines and not lines[-1]:
        lines.pop()

    total = len(report.sources)
    behind = sum(s.state == "behind" for s in report.sources)
    unknown = sum(s.state not in ("current", "behind") for s in report.sources)
    if not behind and not unknown:
        summary = f"{text.plural(total, 'git source')}, all up to date"
    else:
        parts = [f"{behind} of {text.plural(total, 'git source')} behind"]
        if unknown:
            parts.append(f"{unknown} not compared")
        summary = ", ".join(parts)
        if behind:
            summary += "; `tack update` moves the pins"
    return "\n".join([*lines, "", summary])


# --- doctor ----------------------------------------------------------------------


def cmd_doctor(args: argparse.Namespace, cfg: Config) -> int:
    report = doctor.run(
        cfg,
        [config.expand(p).absolute() for p in args.paths],
        global_checks=not args.projects_only,
        project_checks=not args.global_only,
    )
    if args.json:
        print(json.dumps(_doctor_json(report), indent=2, ensure_ascii=False))
    else:
        print(_doctor_text(report, cfg, args))
    return EXIT_FINDINGS if report.failed else EXIT_OK


def _doctor_json(report: doctor.Report) -> dict[str, Any]:
    def plain(f: Finding) -> dict[str, Any]:
        return {k: str(v) if isinstance(v, Path) else v for k, v in asdict(f).items()}

    return {
        "manifest": str(report.manifest) if report.manifest else None,
        "projects": [str(p) for p in report.projects],
        "clones": [str(p) for p in report.clones],
        "findings": [plain(f) for f in report.findings],
        "counts": report.counts,
    }


def _doctor_text(report: doctor.Report, cfg: Config, args: argparse.Namespace) -> str:
    lines: list[str] = []
    if report.manifest:
        lines.append(f"manifest: {tilde(report.manifest)}")
    else:
        lines.append(
            f"no manifest at {tilde(cfg.paths.manifest)}: built-in harnesses, no sources, "
            "no project roots"
        )
    checked = []
    if not args.projects_only:
        found = _findings_text([f for f in report.findings if f.project is None])
        lines += ["", "Global", *(found or ["  nothing to report"])]
        checked.append(f"{len(cfg.harnesses)} harnesses")
    if not args.global_only:
        lines += ["", "Projects", *_doctor_projects(report, cfg, args.paths)]
        checked.append(text.plural(len(report.projects), "project"))
        if report.clones:
            checked[-1] += f" ({_skipped(report.clones)})"
    summary = _counted(report.findings) or "no findings"
    return "\n".join([*lines, "", f"{summary} -- checked {', '.join(checked)}"])


def _doctor_projects(report: doctor.Report, cfg: Config, paths: Sequence[str]) -> list[str]:
    """The projects with findings, then how many have none."""
    if not report.projects:
        if report.clones:
            return [f"  {_skipped(report.clones)}"]
        return [f"  no git repository in {', '.join(paths)}" if paths else f"  {_no_projects(cfg)}"]
    lines = []
    in_step = 0
    for project in sorted(report.projects, key=str):
        if findings := [f for f in report.findings if f.project == project]:
            lines += [f"  {tilde(project)}", *_findings_text(findings, project)]
        else:
            in_step += 1
    if in_step:
        lines.append(f"  {text.plural(in_step, 'project')} in step")
    return lines
