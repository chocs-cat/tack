"""The TUI's theme, remembered in the manifest (design.md *The TUI*, *The theme*, DEC-46)."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.pilot import Pilot

from tack.tui.app import TackApp
from tests.helpers import load, write
from tests.test_tui import detail, drive

pytestmark = pytest.mark.usefixtures("no_offer")


@pytest.mark.parametrize(
    ("text", "theme"),
    [
        ('[tui]\ntheme = "light"\n', "tack-light"),
        (None, "tack-dark"),
        ('[tui]\ntheme = "light"\nnope = 1\n', "tack-dark"),  # and it is reported, as ever
    ],
)
def test_starts_in_the_manifests_theme(home: Path, text: str | None, theme: str) -> None:
    if text is not None:
        write(load(home).paths.manifest, text)

    async def scenario(app: TackApp, pilot: Pilot[None]) -> None:
        assert app.theme == theme
        assert ("unknown key 'nope'" in detail(app, "skills")) == ("nope" in (text or ""))

    drive(scenario)
