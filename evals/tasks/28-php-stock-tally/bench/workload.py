"""Workload for 28-php-stock-tally: 300 000 stock lines over 5 000 codes."""

from __future__ import annotations

from pathlib import Path

UNITS = 300_000
UNIT = "lines"


def prepare(_scratch: Path) -> tuple[list[str], bytes, bytes]:
    """Return the program, its input, and the exact output it must print."""
    totals: dict[str, int] = {}
    lines: list[str] = []
    for i in range(UNITS):
        number = i * 7919 % 5000
        code = str(number) if number % 2 else f"sku{number}"
        quantity = i % 97
        lines.append(f"{code},{quantity}\n")
        totals[code] = totals.get(code, 0) + quantity
    expected = "".join(f"{code},{totals[code]}\n" for code in sorted(totals))
    return ["php", "bin/tally.php"], "".join(lines).encode(), expected.encode()
