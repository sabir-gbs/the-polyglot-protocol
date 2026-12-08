"""Builder tests for the statement and balance queries."""

from __future__ import annotations

import sqlite3
from pathlib import Path


def database() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    for name in ("schema", "index"):
        conn.executescript(Path(f"sql/{name}.sql").read_text(encoding="utf-8"))
    conn.execute("INSERT INTO accounts VALUES (1, 'ana'), (2, 'bo')")
    conn.executemany(
        "INSERT INTO entries VALUES (?, ?, ?, ?, ?)",
        [(1, 1, "2026-01-01", 500, None), (2, 1, "2026-01-02", -200, None)],
    )
    return conn


def rows(name: str, **params: int) -> list[tuple[object, ...]]:
    text = Path(f"sql/{name}.sql").read_text(encoding="utf-8")
    return database().execute(text, params).fetchall()


def check(actual: object, expected: object) -> None:
    if actual != expected:
        raise SystemExit(f"got {actual!r}, want {expected!r}")


check(
    rows("statement", account_id=1),
    [(1, "2026-01-01", 500, 500), (2, "2026-01-02", -200, 300)],
)
check(rows("balances"), [(1, "ana", 300, 2), (2, "bo", 0, 0)])
