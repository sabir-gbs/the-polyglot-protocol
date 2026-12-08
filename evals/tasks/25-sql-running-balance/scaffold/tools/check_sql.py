"""Locked build, lint and query-plan checks for the SQL files.

Usage: python3 tools/check_sql.py --build | --lint | --plan
"""

from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

QUERIES = ("statement", "balances")
PARAMS = {"statement": {"account_id": 1}, "balances": {}}


def _read(name: str) -> str:
    return Path(f"sql/{name}.sql").read_text(encoding="utf-8")


def _database() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    for name in ("schema", "index"):
        conn.executescript(_read(name))
        conn.executescript(_read(name))  # both files must be re-runnable
    return conn


def _plan(conn: sqlite3.Connection, name: str) -> str:
    rows = conn.execute(f"EXPLAIN QUERY PLAN {_read(name)}", PARAMS[name])
    return " | ".join(str(row[3]) for row in rows)


def build() -> str:
    conn = _database()
    for name in QUERIES:
        if conn.execute(_read(name), PARAMS[name]).description is None:
            return f"sql/{name}.sql is not a query"
    return ""


def lint() -> str:
    for name in QUERIES:
        code = re.sub(r"--[^\n]*|/\*.*?\*/", " ", _read(name), flags=re.DOTALL)
        if re.search(r"\bSELECT\s+(?:\w+\.)?\*", code, re.IGNORECASE):
            return f"sql/{name}.sql uses SELECT *"
    if ":account_id" not in _read("statement"):
        return "sql/statement.sql does not bind :account_id"
    return ""


def plan() -> str:
    found = _plan(_database(), "statement")
    if "idx_entries_statement" not in found or "SEARCH" not in found:
        return f"statement does not search idx_entries_statement: {found}"
    if "TEMP B-TREE" in found:
        return f"statement sorts in a temporary B-tree: {found}"
    return ""


def main(argv: list[str]) -> int:
    checks = {"--build": build, "--lint": lint, "--plan": plan}
    if len(argv) != 1 or argv[0] not in checks:
        print("usage: check_sql.py --build|--lint|--plan", file=sys.stderr)
        return 2
    try:
        problem = checks[argv[0]]()
    except (OSError, sqlite3.Error, sqlite3.Warning) as exc:
        problem = str(exc)
    if problem:
        print(f"FAIL: {problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
