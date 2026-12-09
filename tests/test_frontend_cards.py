"""The browser-facing cards give advice that works on phones and desktops."""

from __future__ import annotations

import re

import pytest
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


SURFACES = "## Phones, Tablets, And Desktop"
VIEWPORT = "width=device-width, initial-scale=1"


def _section(name: str, heading: str) -> str:
    parts = _text(name).split(f"\n{heading}\n")
    assert len(parts) == 2, f"{name}: expected one {heading!r}"
    return parts[1].split("\n## ")[0]


@pytest.mark.parametrize(
    ("card", "rules"),
    [
        ("html.md", (VIEWPORT, "`user-scalable=no`", "`inputmode`", "hover")),
        (
            "css.md",
            (
                "`dvh`",
                "`env(safe-area-inset-bottom)`",
                "`@media (hover: hover) and (pointer: fine)`",
                "`24px`",
                "`16px`",
            ),
        ),
        (
            "javascript.md",
            (
                "Pointer Events",
                "`pointercancel`",
                "user agent",
                "`visibilitychange`",
                "`window.visualViewport`",
            ),
        ),
        ("shopify-liquid.md", (VIEWPORT, "`widths`", "`sizes`", "column")),
    ],
)
def test_card_has_rules_for_phones_tablets_and_desktop(
    card: str, rules: tuple[str, ...]
) -> None:
    section = _section(card, SURFACES)

    assert [rule for rule in rules if rule not in section] == []


def test_device_check_covers_each_surface() -> None:
    (_, check) = _section("html.md", SURFACES).split("\n### Device Check\n")

    for profile in (
        "iPhone 13",
        "iPad (gen 7)",
        "Pixel 7",
        "Galaxy Tab S4",
        "Desktop Chrome",
        "Desktop Safari",
    ):
        assert f"`{profile}`" in check
    assert "not a real device" in check
    assert "`BLOCKED`" in check


@pytest.mark.parametrize(
    ("card", "link"),
    [
        ("html.md", "(#device-check)"),
        ("css.md", "(html.md#device-check)"),
        ("javascript.md", "(html.md#device-check)"),
        ("shopify-liquid.md", "(html.md#device-check)"),
    ],
)
def test_verification_gate_asks_for_the_device_check(card: str, link: str) -> None:
    assert link in _section(card, "## Verification Gate")
