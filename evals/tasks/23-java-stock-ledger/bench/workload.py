"""Workload for 23-java-stock-ledger: 500 000 movements over 2 000 SKUs."""

from __future__ import annotations

from pathlib import Path

UNITS = 500_000
UNIT = "movements"


def prepare(_scratch: Path) -> tuple[list[str], bytes, bytes]:
    """Return the program, its input, and the exact output it must print."""
    stock: dict[str, int] = {}
    rejected = 0
    lines = ["sku,delta,note\n"]
    for i in range(UNITS):
        sku = f"part-{i * 7919 % 2000}"
        delta = i % 11 - 4
        lines.append(f"{sku},{delta},batch {i % 7}\n")
        units = stock.setdefault(sku.upper(), 0)
        if units + delta < 0:
            rejected += 1
        else:
            stock[sku.upper()] = units + delta
    expected = "".join(f"{sku},{stock[sku]}\n" for sku in sorted(stock))
    expected += f"rejected,{rejected}\n"
    argv = ["java", "-cp", "out", "stock.Main"]
    return argv, "".join(lines).encode(), expected.encode()
