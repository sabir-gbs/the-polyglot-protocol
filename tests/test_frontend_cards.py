"""The browser-facing cards give advice that works on phones and desktops."""

from __future__ import annotations

import re

from conftest import REPO_ROOT

LANGUAGES = REPO_ROOT / "docs" / "languages"


def _text(name: str) -> str:
    return (LANGUAGES / name).read_text(encoding="utf-8")


def _trap(name: str, trap: str) -> list[str]:
    """Return the cells of the one failure-trap row of ``name`` that holds ``trap``."""
    rows = [
        line
        for line in _text(name).splitlines()
        if line.startswith("|") and trap in line
    ]
    assert len(rows) == 1, f"{name}: {len(rows)} trap rows with {trap}"
    return [cell.strip() for cell in rows[0].strip("|").split(" | ")]


def test_css_reduced_motion_fix_turns_motion_off() -> None:
    fix = _trap("css.md", "Ignoring `prefers-reduced-motion`")[2]

    assert fix.startswith("Turn motion off under ")
    assert "`@media (prefers-reduced-motion: reduce)`" in fix


def test_liquid_good_image_serves_high_density_screens() -> None:
    blocks = re.findall(r"```liquid\n(.*?)```", _text("shopify-liquid.md"), re.DOTALL)
    (good,) = [block for block in blocks if "{%- paginate " in block]
    (tag,) = re.findall(r"\{\{[^}]*image_tag[^}]*\}\}", good)

    url_width = re.search(r"image_url: width: (\d+)", tag)
    widths = re.search(r"widths: '([\d, ]+)'", tag)
    assert url_width and widths, tag
    offered = [int(width) for width in widths[1].split(",")]
    # srcset stops at the image_url width, so that width is the largest offer.
    assert max(offered) == int(url_width[1]) >= 1200
    assert "sizes: '" in tag
