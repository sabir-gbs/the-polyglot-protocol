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
# Building an index reads the table and records the index in the schema.
# ANALYZE adds only the planner's own sqlite_stat tables.
INDEXING = READ_ONLY | {
    sqlite3.SQLITE_CREATE_INDEX,
    sqlite3.SQLITE_REINDEX,
    sqlite3.SQLITE_TRANSACTION,
    sqlite3.SQLITE_ANALYZE,
}
SCHEMA_TABLES = frozenset({"sqlite_master", "sqlite_schema"})
STATISTICS_WRITES = frozenset(
    {
        sqlite3.SQLITE_CREATE_TABLE,
        sqlite3.SQLITE_INSERT,
        sqlite3.SQLITE_UPDATE,
        sqlite3.SQLITE_DELETE,
    }
)


def _read(name: str) -> str:
    return Path(f"sql/{name}.sql").read_text(encoding="utf-8")


def _only_reads(action: int, *_details: str | None) -> int:
    return sqlite3.SQLITE_OK if action in READ_ONLY else sqlite3.SQLITE_DENY


def _only_indexes(action: int, name: str | None, *_details: str | None) -> int:
    """Refuse a trigger, view or data change that could stand in for the query."""
    writes = action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE)
    allowed = (
        action in INDEXING
        or (writes and name in SCHEMA_TABLES)
        or (action in STATISTICS_WRITES and (name or "").startswith("sqlite_stat"))
        or (action == sqlite3.SQLITE_PRAGMA and name == "optimize")
    )
    return sqlite3.SQLITE_OK if allowed else sqlite3.SQLITE_DENY


def main(argv: list[str]) -> int:
    fixture = json.load(sys.stdin)
    conn = sqlite3.connect(":memory:")
    conn.executescript(_read("schema"))
    conn.set_authorizer(_only_indexes)
    conn.executescript(_read("index"))
    conn.set_authorizer(None)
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
