"""tack's own releases (DEC-36, design.md *Upgrading tack*): what tack tells
catkit-py about itself, and what tack says about what comes of it.

catkit-py finds out how tack was installed, looks for releases and upgrades.
An upgrade may delete the running tack's files, catkit-py's among them, so it is
imported up here, before one starts."""

from __future__ import annotations

from catkit_py import selfupgrade
from catkit_py.notice import Notices
from catkit_py.selfupgrade import Install, Tool, UpgradeResult

from tack import __version__
from tack.config import Paths, UsageError

TOOL = Tool(
    command="tack",
    package="tack-agents",
    formula="chocs-cat/tap/tack",
    module="tack",
    version=__version__,
)


def notices() -> Notices:
    """What is kept about releases, beside the ownership record. Without a state
    directory (there is no home, or it names an unknown user's) nothing is."""
    try:
        state = Paths.from_env().state_dir
    except (OSError, RuntimeError, UsageError):
        state = None
    return Notices(TOOL, state)


def line(kept: Notices, install: Install) -> str | None:
    """What a command says about a release that is out, once a day."""
    found = kept.news(install)
    if found is None or not kept.may_say(install):
        return None
    return f"version {found} is out (this is {__version__}); `tack upgrade` installs it"


def ok(result: UpgradeResult) -> bool:
    return result.action in ("upgraded", "current", "planned")


def told(install: Install, result: UpgradeResult) -> str:
    """What came of an upgrade, for people: the CLI and the TUI say the same."""
    if result.action == "upgraded":
        return f"upgraded tack {result.before} -> {result.after}"
    if result.action == "current":
        text = f"tack {result.before} is up to date (newest: {result.latest})"
        if result.before != __version__:
            text += f"\nthis is an older copy, {__version__}: start the installed tack instead"
        return text
    if result.action == "planned":
        lines = [f"would run  {selfupgrade.by_hand(install, argv)}" for argv in result.commands]
        return "\n".join([*lines, f"tack {result.before} -> {result.latest}"])
    return result.error
