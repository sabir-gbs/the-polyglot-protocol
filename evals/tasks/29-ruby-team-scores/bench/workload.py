"""Workload for 29-ruby-team-scores: 200 000 score lines over 1 000 teams."""

from __future__ import annotations

from pathlib import Path

UNITS = 200_000
UNIT = "lines"


def prepare(_scratch: Path) -> tuple[list[str], bytes, bytes]:
    """Return the program, its input, and the exact output it must print."""
    totals: dict[str, int] = {}
    players: dict[str, set[str]] = {}
    lines: list[str] = []
    for i in range(UNITS):
        team = f"team{i * 7919 % 1000:04d}"
        player = f"p{i % 53:02d}"
        points = i % 101
        lines.append(f"{team},{player},{points}\n")
        totals[team] = totals.get(team, 0) + points
        players.setdefault(team, set()).add(player)
    expected = "".join(
        f"{team} {total} {';'.join(sorted(players[team]))}\n"
        for team, total in sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))
    )
    return ["ruby", "bin/roster.rb"], "".join(lines).encode(), expected.encode()
