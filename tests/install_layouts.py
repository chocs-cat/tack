"""An installed tack laid out as Homebrew, uv, pipx and pip leave it, for the
tests of upgrading tack."""

from __future__ import annotations

import json
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

import textual

import tack
from tack import selfupgrade

LIB = f"python{sys.version_info[0]}.{sys.version_info[1]}"  # of the Python running the tests
DEPENDENCIES = Path(textual.__file__).parent.parent
NEW = "99.1.0"  # the release that is out


@dataclass
class Layout:
    prefix: Path  # the environment

    @property
    def package(self) -> Path:
        return self.prefix / "lib" / LIB / "site-packages" / "tack"

    @property
    def python(self) -> Path:
        return self.prefix / "bin" / "python"

    def detect(self) -> selfupgrade.Install:
        return self.running(self.package)

    def running(self, package: Path) -> selfupgrade.Install:
        """As this environment's Python sees it when it runs the tack in `package`."""
        return selfupgrade.detect_in(self.prefix, package, self.python, [self.package.parent])


def environment(prefix: Path, installer: str | None, direct_url: object = None) -> Layout:
    at = Layout(prefix)
    at.package.mkdir(parents=True)
    (at.package / "__init__.py").write_text("")
    info = at.package.parent / "tack_agents-0.8.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.4\nName: tack-agents\nVersion: 0.8.0\n")
    if installer is not None:
        (info / "INSTALLER").write_text(installer)
    if direct_url is not None:
        text = direct_url if isinstance(direct_url, str) else json.dumps(direct_url)
        (info / "direct_url.json").write_text(text)
    return at


def homebrew(top: Path) -> Layout:
    # Homebrew runs pip on the unpacked sdist, so pip notes a local path.
    built = {"url": "file:///private/tmp/tack-1/tack_agents-0.8.0", "dir_info": {}}
    return environment(top / "Cellar/tack/0.8.0/libexec", "pip", built)


def uv_tool(top: Path, tool: str = "tack-agents") -> Layout:
    at = environment(top / "uv/tools" / tool, "uv")
    (at.prefix / "uv-receipt.toml").write_text(
        f'[tool]\nrequirements = [{{ name = "{tool}" }}]\n'
        f'entrypoints = [{{ name = "tack", install-path = "{top}/bin/tack" }}]\n'
    )
    return at


def pipx(
    top: Path, name: str = "tack-agents", package: str = "tack-agents", venvs: str = "venvs"
) -> Layout:
    at = environment(top / "pipx" / venvs / name, "uv")  # pipx can use uv
    (at.prefix / "pipx_metadata.json").write_text(
        json.dumps({"main_package": {"package": package, "package_or_url": package}})
    )
    return at


@dataclass
class Machine:
    """Stub installers on PATH. Each logs its arguments and directory, prints a
    line and exits as told."""

    top: Path

    def script(self, path: Path, body: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    def installer(self, path: Path, then: str = "", code: int = 0) -> None:
        log = f'echo "$(basename "$0") $*" >> "{self.top}/log"\necho "installer output"'
        log += f'\npwd -P >> "{self.top}/folders"'
        self.script(path, f"{log}\n{then}\nexit {code}")

    def installed(self, path: Path) -> None:
        """The installed tack's command."""
        self.script(path, f'echo "tack $(cat "{self.top}/version")"')

    @property
    def sets_new(self) -> str:
        return f'echo {NEW} > "{self.top}/version"'

    @property
    def runs(self) -> list[str]:
        log = self.top / "log"
        return log.read_text().splitlines() if log.exists() else []

    @property
    def folders(self) -> set[str]:
        return set((self.top / "folders").read_text().splitlines())


def layout(route: str, m: Machine) -> Layout:
    """A layout of `route`, with a stub installer that upgrades it."""
    path = m.top / "path"
    if route == "homebrew":
        at = homebrew(m.top)
        m.installed(m.top / "opt/tack/bin/tack")
        m.installer(path / "brew", f'[ "$1" = update ] || {m.sets_new}')
    elif route == "uv":
        at = uv_tool(m.top)
        m.installed(at.prefix / "bin/tack")
        m.installer(path / "uv", m.sets_new)
    elif route == "pipx":
        at = pipx(m.top)
        m.installed(at.prefix / "bin/tack")
        m.installer(path / "pipx", m.sets_new)
    else:  # the environment's own Python upgrades, and says the version
        at = environment(m.top / "venv", "pip")
        m.installer(at.python, m.sets_new)
        says = f'case "$*" in *--version) echo "tack $(cat "{m.top}/version")"; exit;; esac'
        at.python.write_text(at.python.read_text().replace("\n", f"\n{says}\n", 1))
    return at


def really_installed(at: Layout) -> None:
    """The real tack in `at`, and a real Python for it."""
    shutil.rmtree(at.package)
    shutil.copytree(Path(tack.__file__).parent, at.package)
    python = Path(sys.executable).resolve()
    at.python.parent.mkdir(exist_ok=True)
    at.python.symlink_to(python)
    (at.prefix / "pyvenv.cfg").write_text(f"home = {python.parent}\n")
    (at.package.parent / "dependencies.pth").write_text(f"{DEPENDENCIES}\n")
