"""Grader-owned case driver: load one fixture from stdin and run one query.

Usage: python3 hidden_tests/sql_case.py statement|balances < fixture.json
Prints the column names, then one JSON array per row.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

READ_ONLY = frozenset(
    {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
        sqlite3.SQLITE_RECURSIVE,
    }
)


def _read(name: str) -> str:
    return Path(f"sql/{name}.sql").read_text(encoding="utf-8")


def _only_reads(action: int, *_details: str | None) -> int:
    return sqlite3.SQLITE_OK if action in READ_ONLY else sqlite3.SQLITE_DENY


def main(argv: list[str]) -> int:
    fixture = json.load(sys.stdin)
    conn = sqlite3.connect(":memory:")
    conn.executescript(_read("schema"))
    conn.executescript(_read("index"))
    conn.executemany("INSERT INTO accounts VALUES (?, ?)", fixture["accounts"])
    conn.executemany("INSERT INTO entries VALUES (?, ?, ?, ?, ?)", fixture["entries"])
    conn.set_authorizer(_only_reads)
    cursor = conn.execute(_read(argv[0]), fixture["params"])
    print(json.dumps([column[0] for column in cursor.description]))
    for row in cursor:
        print(json.dumps(list(row), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
