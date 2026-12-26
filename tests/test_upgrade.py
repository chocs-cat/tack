"""What tack tells catkit-py about itself (design.md *Upgrading tack*). Finding
installs and releases, and upgrading, are tested there."""

from __future__ import annotations

import importlib.util
import io
import sys
import urllib.request
from pathlib import Path

import pytest
from catkit_py import selfupgrade
from catkit_py.selfupgrade import Install

from tack import __version__
from tack.upgrade import TOOL

ROOT = Path(__file__).parent.parent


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


@pytest.mark.parametrize(
    ("via", "url", "answer"),
    [
        (
            "homebrew",
            "https://raw.githubusercontent.com/chocs-cat/homebrew-tap/HEAD/Formula/tack.rb",
            _formula("1.2.3"),
        ),
        ("uv", "https://pypi.org/pypi/tack-agents/json", '{"releases": {"1.2.3": [{}]}}'),
    ],
)
def test_where_the_newest_version_comes_from(
    monkeypatch: pytest.MonkeyPatch, via: str, url: str, answer: str
) -> None:
    sent: list[urllib.request.Request] = []

    def urlopen(request: urllib.request.Request, timeout: float) -> io.BytesIO:
        sent.append(request)
        return io.BytesIO(answer.encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert selfupgrade.latest(TOOL, Install(via)) == "1.2.3"
    assert [r.full_url for r in sent] == [url]
    assert sent[0].header_items() == [("User-agent", f"tack/{__version__}")]


def test_this_checkouts_tack_is_editable() -> None:
    install = selfupgrade.detect(TOOL)
    assert install.via is None
    assert "editable" in install.reason


def test_the_suite_fails_a_test_that_fetches() -> None:
    with pytest.raises(pytest.fail.Exception, match="network"):
        selfupgrade.latest(TOOL, Install("uv"))
