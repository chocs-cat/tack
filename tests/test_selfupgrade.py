"""How tack was installed, and the newest version that install can get
(design.md *Upgrading tack*)."""

from __future__ import annotations

import importlib.util
import json
import sys
import urllib.request
from pathlib import Path

import pytest

from tack import __version__, selfupgrade
from tests import install_layouts as layouts

ROOT = Path(__file__).parent.parent


def test_homebrew(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    top = tmp_path.resolve()
    monkeypatch.setenv("PATH", "")
    install = layouts.homebrew(top).detect()
    assert install.via == "homebrew"
    assert install.commands == (("brew", "update"), ("brew", "upgrade", "chocs-cat/tap/tack"))
    assert install.ask == (str(top / "opt/tack/bin/tack"), "--version")
    # Another Homebrew on PATH doesn't have this install.
    for prefix in (top, top / "other"):
        (prefix / "bin").mkdir(parents=True, exist_ok=True)
        (prefix / "bin/brew").write_text("")
        (prefix / "bin/brew").chmod(0o755)
    monkeypatch.setenv("PATH", str(top / "other/bin"))
    again = layouts.Layout(top / "Cellar/tack/0.8.0/libexec").detect()
    assert again.commands[0] == (str(top / "bin/brew"), "update")


def test_uv_tool(tmp_path: Path) -> None:
    at = layouts.uv_tool(tmp_path)
    install = at.detect()
    assert (install.via, install.commands) == ("uv", (("uv", "tool", "upgrade", "tack-agents"),))
    assert install.ask == (str(at.prefix / "bin/tack"), "--version")
    where = {"UV_TOOL_DIR": str(at.prefix.parent), "UV_TOOL_BIN_DIR": str(tmp_path / "bin")}
    assert install.env == where
    other = layouts.uv_tool(tmp_path, "textual-dev").detect()
    assert other.via is None
    assert "textual-dev" in other.reason


def test_pipx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    install = layouts.pipx(tmp_path).detect()
    assert (install.via, install.commands) == ("pipx", (("pipx", "upgrade", "tack-agents"),))
    assert install.env == {"PYTHONSAFEPATH": "1", "PIPX_HOME": str(tmp_path / "pipx")}
    monkeypatch.setenv("PIPX_GLOBAL_HOME", str(tmp_path / "pipx"))
    install = layouts.pipx(tmp_path, "tack-agents@all").detect()
    assert install.commands == (("pipx", "upgrade", "--global", "tack-agents@all"),)
    injected = layouts.pipx(tmp_path, "ipython", package="ipython").detect()
    assert injected.via is None
    assert "ipython" in injected.reason
    once = layouts.pipx(tmp_path, "0a1b2c", venvs="cache").detect()
    assert once.via is None
    assert "one-off `pipx run`" in once.reason


def test_pip(tmp_path: Path) -> None:
    at = layouts.environment(tmp_path / "venv", "pip\n")
    python = str(at.python)
    install = at.detect()
    assert install.via == "pip"
    assert install.commands == ((python, "-P", "-m", "pip", "install", "--upgrade", "tack-agents"),)
    assert install.ask == (python, "-P", "-m", "tack", "--version")
    # The user's own folder, and a Python whose folder for packages is outside
    # its prefix, as Homebrew's is.
    site_packages, other = at.package.parent, tmp_path / "other"
    user = selfupgrade.detect_in(other, at.package, at.python, [other], site_packages)
    assert user.commands[0][-3:] == ("--upgrade", "--user", "tack-agents")
    outside = selfupgrade.detect_in(other, at.package, at.python, [site_packages])
    assert (outside.via, outside.commands) == ("pip", install.commands)


@pytest.mark.parametrize("installer", ["pip", "uv"])
@pytest.mark.parametrize("runs", ["pip", "uv", "pipx", "homebrew"])
def test_a_tack_from_outside_the_environment_that_runs_it(
    tmp_path: Path, runs: str, installer: str
) -> None:
    """PYTHONPATH, or a venv that sees the system's packages: upgrading the
    environment would leave the running tack as it is."""
    package = layouts.environment(tmp_path / "a", installer).package
    at = {
        "pip": lambda: layouts.environment(tmp_path / "b", "pip"),
        "uv": lambda: layouts.uv_tool(tmp_path),
        "pipx": lambda: layouts.pipx(tmp_path),
        "homebrew": lambda: layouts.homebrew(tmp_path),
    }[runs]()
    install = at.running(package)
    assert (install.via, install.commands) == (None, ())
    assert str(package.parent.resolve()) in install.reason


@pytest.mark.parametrize(
    ("installer", "direct_url", "reason"),
    [
        ("uv", {"url": "file:///src/tack", "dir_info": {"editable": True}}, "editable"),
        ("pip", {"url": "file:///src/tack", "dir_info": {}}, "/src/tack"),
        ("pip", {"url": "https://example.org/t.whl", "archive_info": {}}, "https://example.org"),
        ("uv", {"url": "https://example.org/t", "vcs_info": {"vcs": "git"}}, "from git"),
        ("pip", "not json", "can't be read"),
        ("uv", None, "`uvx --from tack-agents@latest tack`"),
        ("debian", None, "debian"),
        (None, None, "nothing says"),
    ],
)
def test_cannot_be_upgraded(
    tmp_path: Path, installer: str | None, direct_url: object, reason: str
) -> None:
    install = layouts.environment(tmp_path / "env", installer, direct_url).detect()
    assert (install.via, install.commands) == (None, ())
    assert reason in install.reason


def test_source_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(selfupgrade.metadata, "distributions", lambda **kwargs: iter(()))
    install = selfupgrade.detect_in(tmp_path, tmp_path / "src/tack", tmp_path / "python", [])
    assert install.via is None
    assert "source files" in install.reason


def test_this_checkouts_tack_is_editable() -> None:
    install = selfupgrade.detect()
    assert install.via is None
    assert "editable" in install.reason


def _formula(version: str) -> str:
    """The formula as `scripts/formula.py` writes it for the release."""
    spec = importlib.util.spec_from_file_location("formula_", ROOT / "scripts" / "formula.py")
    assert spec is not None
    assert spec.loader is not None
    formula = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = formula  # dataclasses look their module up
    spec.loader.exec_module(formula)
    sdist = f"https://files.example/tack_agents-{version}.tar.gz"
    return formula.render(
        formula.Sdist("tack-agents", sdist, "a" * 64),
        [formula.Sdist("rich", "https://files.example/rich-15.0.0.tar.gz", "b" * 64)],
    )


def _releases(**files: list[dict[str, object]]) -> str:
    return json.dumps({"releases": {k.lstrip("v").replace("_", "."): v for k, v in files.items()}})


def _latest(monkeypatch: pytest.MonkeyPatch, via: str, answer: str) -> str:
    asked: list[str] = []

    def fetch(url: str) -> str:
        asked.append(url)
        return answer

    monkeypatch.setattr(selfupgrade, "_fetch", fetch)
    found = selfupgrade.latest(selfupgrade.Install(via))
    url = selfupgrade.FORMULA_URL if via == "homebrew" else selfupgrade.PYPI_URL
    assert asked == [url]
    return found


def test_the_newest_from_the_formula(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _latest(monkeypatch, "homebrew", _formula("1.2.3")) == "1.2.3"


def test_the_newest_from_pypi(monkeypatch: pytest.MonkeyPatch) -> None:
    ok: dict[str, object] = {"requires_python": ">=3.11"}
    answer = _releases(
        v0_9_0=[ok],
        v0_10_0=[ok],
        v1_0_0rc1=[ok],
        v1_1_0=[{**ok, "yanked": True}],
        v1_2_0=[{"requires_python": ">=99"}],
        v1_3_0=[],
    )
    assert _latest(monkeypatch, "uv", answer) == "0.10.0"


@pytest.mark.parametrize(
    ("via", "answer"),
    [
        ("homebrew", "<html>rate limited</html>"),
        ("homebrew", _formula("1.0.0rc1")),
        ("pip", "<html>"),
        ("pip", "[]"),
        ("pipx", '{"releases": {"1.0.0": "x"}}'),
        ("uv", '{"releases": {}}'),
    ],
)
def test_a_damaged_answer_is_an_error(
    monkeypatch: pytest.MonkeyPatch, via: str, answer: str
) -> None:
    with pytest.raises(selfupgrade.LookupFailed):
        _latest(monkeypatch, via, answer)


def test_the_request_carries_only_tacks_version(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[urllib.request.Request] = []

    def urlopen(request: urllib.request.Request, timeout: float) -> None:
        sent.append(request)
        raise OSError

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    with pytest.raises(selfupgrade.LookupFailed, match=r"couldn't reach pypi\.org"):
        selfupgrade.latest(selfupgrade.Install("uv"))
    assert sent[0].header_items() == [("User-agent", f"tack/{__version__}")]
    assert sent[0].data is None


def test_the_suite_fails_a_test_that_fetches() -> None:
    with pytest.raises(pytest.fail.Exception, match="network"):
        selfupgrade.latest(selfupgrade.Install("uv"))
