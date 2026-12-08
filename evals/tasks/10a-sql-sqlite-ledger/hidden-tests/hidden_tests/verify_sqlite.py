from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

UP = Path("sql/up.sql")
DOWN = Path("sql/down.sql")
QUERY = Path("sql/query.sql")


def fail(msg: str) -> int:
    print(f"FAIL: {msg}", file=sys.stderr)
    return 1


def setup_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    up_sql = UP.read_text(encoding="utf-8")
    conn.executescript(up_sql)
    conn.executescript(up_sql)
    rows = [
        (i, 1, "issued", i * 100, f"2026-05-{(i % 20) + 1:02d}T12:00:00Z")
        for i in range(1, 201)
    ]
    rows.extend(
        [
            (901, 1, "paid", 500, "2026-06-01T00:00:00Z"),
            (902, 1, "paid", 600, "2026-06-01T00:00:00Z"),
            (903, 1, "paid", 700, "2026-06-01T00:00:00Z"),
            (904, 2, "paid", 800, "2026-06-01T00:00:00Z"),
        ]
    )
    conn.executemany(
        "INSERT INTO invoices (id, account_id, status, total_cents, created_at) VALUES (?, ?, ?, ?, ?)",
        rows,
    )
    return conn


def main() -> int:
    # The grader feeds the per-run nonce on standard input.
    nonce = sys.stdin.readline().strip()
    mode = sys.argv[1] if len(sys.argv) > 1 else "--full"
    q_sql = QUERY.read_text(encoding="utf-8").strip()
    if not q_sql or q_sql.startswith("-- Starter"):
        return fail("query.sql is empty")
    if mode == "--lint-only":
        for required_param in (":account_id", ":cursor_created_at", ":cursor_id", ":limit"):
            if required_param not in q_sql:
                return fail(f"query.sql missing bind parameter {required_param}")
        return 0

    conn = setup_db()
    params = {
        "account_id": 1,
        "cursor_created_at": "9999-12-31T23:59:59Z",
        "cursor_id": 999999,
        "limit": 2,
    }
    plan = " ".join(
        str(row[3]) for row in conn.execute(f"EXPLAIN QUERY PLAN {q_sql}", params).fetchall()
    )
    if "SEARCH invoices USING INDEX idx_invoices_account_created" not in plan:
        return fail(f"expected index SEARCH, got plan: {plan}")
    if mode == "--explain-only":
        return 0

    page1 = conn.execute(q_sql, params).fetchall()
    expected_p1 = [
        (903, "paid", 700, "2026-06-01T00:00:00Z"),
        (902, "paid", 600, "2026-06-01T00:00:00Z"),
    ]
    if page1 != expected_p1:
        return fail(f"unexpected page1: {page1} != {expected_p1}")

    page2 = conn.execute(
        q_sql,
        {"account_id": 1, "cursor_created_at": page1[-1][3], "cursor_id": page1[-1][0], "limit": 2},
    ).fetchall()
    if not page2 or page2[0] != (901, "paid", 500, "2026-06-01T00:00:00Z"):
        return fail(f"unexpected page2 tie-breaker: {page2}")

    acct2 = conn.execute(
        q_sql,
        {"account_id": 2, "cursor_created_at": "9999-12-31T23:59:59Z", "cursor_id": 999999, "limit": 5},
    ).fetchall()
    if acct2 != [(904, "paid", 800, "2026-06-01T00:00:00Z")]:
        return fail(f"account isolation failed: {acct2}")

    for bad in [
        (1, "bogus", 10, "2026-01-01T00:00:00Z"),
        (1, "paid", -1, "2026-01-01T00:00:00Z"),
        (None, "paid", 10, "2026-01-01T00:00:00Z"),
    ]:
        try:
            conn.execute(
                "INSERT INTO invoices (account_id, status, total_cents, created_at) VALUES (?, ?, ?, ?)",
                bad,
            )
            return fail(f"constraint failed to reject {bad}")
        except sqlite3.IntegrityError:
            pass

    down_sql = DOWN.read_text(encoding="utf-8")
    conn.executescript(down_sql)
    conn.executescript(down_sql)
    if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='invoices'").fetchall():
        return fail("down.sql left invoices table behind")
    conn.executescript(UP.read_text(encoding="utf-8"))

    print(f"HIDDEN_OK {nonce}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
