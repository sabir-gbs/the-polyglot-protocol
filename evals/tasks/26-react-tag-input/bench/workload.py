"""Workload for 26-react-tag-input: server-render 100 000 tags."""

from __future__ import annotations

from pathlib import Path

UNITS = 100_000
UNIT = "tags"


def prepare(_scratch: Path) -> tuple[list[str], bytes, bytes]:
    """Return the built bench program and its exact output."""
    return ["node", "bench/out/render.mjs"], b"", b"2000\n"
