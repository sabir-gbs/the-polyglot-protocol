"""Workload for 22-go-ttl-dedup: 1 000 000 events over 10 000 keys."""

from __future__ import annotations

from pathlib import Path

UNITS = 1_000_000
UNIT = "events"
TTL = 5_000


def prepare(_scratch: Path) -> tuple[list[str], bytes, bytes]:
    """Return the program, its input, and the exact output it must print."""
    last: dict[int, int] = {}
    lines: list[str] = []
    passed: list[str] = []
    for i in range(UNITS):
        key = i * 7919 % 10_000 if i % 3 else i % 50
        line = f"{i} key-{key}\n"
        lines.append(line)
        if key not in last or i - last[key] >= TTL:
            last[key] = i
            passed.append(line)
    argv = ["./app", "-ttl", str(TTL)]
    return argv, "".join(lines).encode(), "".join(passed).encode()
