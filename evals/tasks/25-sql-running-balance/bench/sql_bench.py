"""Grader-owned throughput benchmark for 25-sql-running-balance.

Loads 200 000 entries over 200 accounts, then runs the statement query for one
account after another, checks every final balance, and prints one KPI line.
Only SQL from the submission runs, so nothing in it can print.
"""

from __future__ import annotations

import sqlite3
import sys
import time
from pathlib import Path

ENTRIES = 200_000
ACCOUNTS = 200
RUNS = 400


def main() -> int:
    conn = sqlite3.connect(":memory:")
    conn.executescript(Path("sql/schema.sql").read_text(encoding="utf-8"))
    conn.executescript(Path("sql/index.sql").read_text(encoding="utf-8"))
    conn.executemany(
        "INSERT INTO accounts VALUES (?, ?)",
        [(a, f"account {a}") for a in range(ACCOUNTS)],
    )
    rows = [
        (i, i % ACCOUNTS, f"2026-01-01T{i:012d}", i % 997 - 300, None)
        for i in range(ENTRIES)
    ]
    conn.executemany("INSERT INTO entries VALUES (?, ?, ?, ?, ?)", rows)
    totals = [0] * ACCOUNTS
    for _, account, _, cents, _ in rows:
        totals[account] += cents
    query = Path("sql/statement.sql").read_text(encoding="utf-8")

    start = time.perf_counter()
    for run in range(RUNS):
        account = run % ACCOUNTS
        result = conn.execute(query, {"account_id": account}).fetchall()
        if len(result) != ENTRIES // ACCOUNTS or result[-1][3] != totals[account]:
            print(f"bench: wrong statement for account {account}", file=sys.stderr)
            return 1
    elapsed = time.perf_counter() - start
    print(f"KPI statements {RUNS / elapsed:.1f} statements/s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
