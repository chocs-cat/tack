"""An installed tack laid out as Homebrew, uv, pipx and pip leave it, for the
tests of upgrading tack."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

from tack import selfupgrade

LIB = f"python{sys.version_info[0]}.{sys.version_info[1]}"  # of the Python running the tests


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
