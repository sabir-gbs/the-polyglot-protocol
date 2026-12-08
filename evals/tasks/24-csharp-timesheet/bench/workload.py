"""Workload for 24-csharp-timesheet: 200 000 entries for 400 names."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

UNITS = 200_000
UNIT = "entries"


def prepare(_scratch: Path) -> tuple[list[str], bytes, bytes]:
    """Return the program, its input, and the exact output it must print."""
    totals: dict[tuple[str, int, int], int] = {}
    lines: list[str] = []
    start = dt.date(2026, 1, 1)
    for i in range(UNITS):
        name = f"worker{i % 400:03d}"
        day = start + dt.timedelta(days=i // 400)
        quarters = 1 + i % 32
        lines.append(f"{name};{day.isoformat()};{quarters / 4:.2f}\n")
        year, week, _ = day.isocalendar()
        key = (name, year, week)
        totals[key] = totals.get(key, 0) + quarters
    expected = "".join(
        f"{name};{year:04d}-W{week:02d};{totals[(name, year, week)] / 4:.2f}\n"
        for name, year, week in sorted(totals)
    )
    argv = ["dotnet", "app/Timesheet.dll"]
    return argv, "".join(lines).encode(), expected.encode()
