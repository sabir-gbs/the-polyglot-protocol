"""Near-miss faulty submission: trims currency and rounds 29-digit decimals."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


def main(argv: list[str] | None = None) -> int:
    """Buggy CLI using default 28-digit context and trimming currency."""
    parser = argparse.ArgumentParser(prog="ledger-cli")
    parser.add_argument("input_csv", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--version", action="version", version="ledger-cli 1.0.0")
    args = parser.parse_args(argv)
    totals: dict[tuple[str, str], Decimal] = {}
    with args.input_csv.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        next(reader, None)
        for row in reader:
            try:
                amt = Decimal(row[2].strip())
            except InvalidOperation:
                return 1
            if not CURRENCY_RE.fullmatch(row[1].strip()):
                return 1
            key = (row[0].strip(), row[1].strip())
            totals[key] = totals.get(key, Decimal(0)) + amt
    data = {
        "totals": [
            {"account_id": a, "currency": c, "total": str(v)}
            for (a, c), v in sorted(totals.items())
        ]
    }
    if args.dry_run:
        sys.stdout.write(json.dumps(data) + "\n")
        return 0
    args.output.write_text(json.dumps(data) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
