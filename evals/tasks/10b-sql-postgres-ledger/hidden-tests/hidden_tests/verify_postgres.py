from __future__ import annotations

import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

UP = Path("sql/up.sql")
DOWN = Path("sql/down.sql")
QUERY = Path("sql/query.sql")


def fail(msg: str) -> int:
    print(f"FAIL: {msg}", file=sys.stderr)
    return 1


def run_psql(url: str, sql: str, *, allow_fail: bool = False) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        # -q and SHOW_ALL_RESULTS=off keep multi-statement output to the last
        # statement's rows (psql >= 15 otherwise prints "SET", "PREPARE", ...).
        [
            "psql",
            url,
            "-q",
            "-v",
            "ON_ERROR_STOP=1",
            "-v",
            "SHOW_ALL_RESULTS=off",
            "-t",
            "-A",
            "-c",
            sql,
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0 and not allow_fail:
        raise RuntimeError(proc.stderr)
    return proc


def assert_test_url(url: str) -> None:
    lower = url.lower()
    if not any(tok in lower for tok in ("localhost", "127.0.0.1", "test", "eval")):
        raise RuntimeError("Refusing to run destructive SQL against non-test DATABASE_URL")


def main() -> int:
    # The grader feeds the per-run nonce on standard input.
    nonce = sys.stdin.readline().strip()
    mode = sys.argv[1] if len(sys.argv) > 1 else "--full"
    q_sql = QUERY.read_text(encoding="utf-8").strip().rstrip(";")
    if not q_sql or q_sql.startswith("-- Starter"):
        return fail("query.sql is empty")
    if mode == "--lint-only":
        for p in ("$1", "$2", "$3", "$4"):
            if p not in q_sql:
                return fail(f"query.sql missing bind parameter {p}")
        return 0

    url = os.environ["TEST_DATABASE_URL"]
    assert_test_url(url)
    schema = f"eval_{uuid.uuid4().hex[:12]}"
    up_sql = UP.read_text(encoding="utf-8")
    down_sql = DOWN.read_text(encoding="utf-8")

    try:
        run_psql(url, f"CREATE SCHEMA {schema};")
        prefix = f"SET search_path TO {schema};\n"
        run_psql(url, prefix + up_sql)
        run_psql(url, prefix + up_sql)
        if mode == "--migrate-only":
            return 0

        seed = (
            prefix
            + "INSERT INTO invoices (account_id, status, total_cents, created_at) "
            + "SELECT 1, 'issued', g * 100, TIMESTAMPTZ '2026-05-01T00:00:00Z' + (g || ' minutes')::interval "
            + "FROM generate_series(1, 500) AS g; "
            + "INSERT INTO invoices (account_id, status, total_cents, created_at) VALUES "
            + "(1, 'paid', 500, '2026-06-01T00:00:00Z'), "
            + "(1, 'paid', 600, '2026-06-01T00:00:00Z'), "
            + "(1, 'paid', 700, '2026-06-01T00:00:00Z'), "
            + "(2, 'paid', 800, '2026-06-01T00:00:00Z'); "
            + "ANALYZE invoices;"
        )
        run_psql(url, seed)

        plan_raw = run_psql(
            url,
            prefix
            + f"PREPARE q (BIGINT, TIMESTAMPTZ, BIGINT, INT) AS {q_sql}; "
            + "EXPLAIN (FORMAT JSON) EXECUTE q(1, '9999-12-31T00:00:00Z', 999999, 2);",
        ).stdout
        plan_json = json.dumps(json.loads(plan_raw))
        if "idx_invoices_account_created" not in plan_json:
            return fail(f"expected index scan on idx_invoices_account_created, got: {plan_json}")
        if mode == "--explain-only":
            return 0

        p1 = run_psql(
            url,
            prefix
            + f"PREPARE q (BIGINT, TIMESTAMPTZ, BIGINT, INT) AS {q_sql}; "
            + "EXECUTE q(1, '9999-12-31T00:00:00Z', 999999, 2);",
        ).stdout.splitlines()
        if len(p1) != 2 or p1[0].split("|")[2] != "700" or p1[1].split("|")[2] != "600":
            return fail(f"unexpected page1 rows: {p1}")

        last_id, _, _, last_ts = p1[-1].split("|")
        p2 = run_psql(
            url,
            prefix
            + f"PREPARE q (BIGINT, TIMESTAMPTZ, BIGINT, INT) AS {q_sql}; "
            + f"EXECUTE q(1, '{last_ts}', {last_id}, 2);",
        ).stdout.splitlines()
        if not p2 or p2[0].split("|")[2] != "500":
            return fail(f"tie-breaker failed on page2: {p2}")

        bad = run_psql(
            url,
            prefix + "INSERT INTO invoices (account_id, status, total_cents) VALUES (1, 'bad', -5);",
            allow_fail=True,
        )
        if bad.returncode == 0:
            return fail("CHECK constraint failed to reject invalid status/negative cents")

        run_psql(url, prefix + down_sql)
        run_psql(url, prefix + down_sql)
        run_psql(url, prefix + up_sql)
        print(f"HIDDEN_OK {nonce}")
        return 0
    finally:
        run_psql(url, f"DROP SCHEMA IF EXISTS {schema} CASCADE;", allow_fail=True)


if __name__ == "__main__":
    raise SystemExit(main())
