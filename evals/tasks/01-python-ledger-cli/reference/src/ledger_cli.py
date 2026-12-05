"""Fault-tolerant ledger CSV aggregator CLI."""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import tempfile
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path

CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
EXPECTED_HEADER = ["account_id", "currency", "amount"]


def parse_csv_totals(input_path: Path) -> dict[str, list[dict[str, str]]]:
    """Parse and sum all rows using exact 64-digit finite Decimal arithmetic."""
    totals: dict[tuple[str, str], Decimal] = {}
    with localcontext() as ctx:
        ctx.prec = 64
        with input_path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.reader(fh)
            header = next(reader, None)
            if header != EXPECTED_HEADER:
                msg = (
                    f"invalid CSV header: expected {EXPECTED_HEADER!r}, got {header!r}"
                )
                raise ValueError(msg)
            for line_no, row in enumerate(reader, start=2):
                if len(row) != 3:
                    msg = f"line {line_no}: expected 3 columns, got {len(row)}"
                    raise ValueError(msg)
                account_id = row[0].strip()
                currency = row[1]
                raw_amount = row[2].strip()
                if not account_id:
                    msg = f"line {line_no}: account_id must not be empty"
                    raise ValueError(msg)
                if not CURRENCY_RE.fullmatch(currency):
                    msg = f"line {line_no}: invalid ISO currency {currency!r}"
                    raise ValueError(msg)
                try:
                    amount = Decimal(raw_amount)
                except InvalidOperation as err:
                    msg = f"line {line_no}: invalid decimal amount {raw_amount!r}"
                    raise ValueError(msg) from err
                if not amount.is_finite():
                    msg = f"line {line_no}: non-finite decimal amount {raw_amount!r}"
                    raise ValueError(msg)
                key = (account_id, currency)
                totals[key] = totals.get(key, Decimal(0)) + amount

    entries = [
        {"account_id": acct, "currency": curr, "total": str(total)}
        for (acct, curr), total in sorted(totals.items())
    ]
    return {"totals": entries}


def atomic_write_text(path: Path, content: str) -> None:
    """Atomically write UTF-8 text via a same-directory temporary file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False
    ) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)
    os.replace(tmp_path, path)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(prog="ledger-cli")
    parser.add_argument("input_csv", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--version", action="version", version="ledger-cli 1.0.0")
    args = parser.parse_args(argv)

    try:
        payload = parse_csv_totals(args.input_csv)
    except (OSError, ValueError) as err:
        sys.stderr.write(f"error: {err}\n")
        return 1

    rendered = json.dumps(payload, indent=2) + "\n"
    if args.dry_run:
        sys.stdout.write(rendered)
        return 0
    atomic_write_text(args.output, rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
