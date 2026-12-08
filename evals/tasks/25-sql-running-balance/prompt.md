# Task 25 (Held-Out): SQLite Account Statement and Balance Queries

## Public Contract
Write three SQL files for the locked schema in `sql/schema.sql` (SQLite 3.40+)
and tests in `tests/test_queries.py`. Do not modify `sql/schema.sql` or
`tools/check_sql.py`.

A *live* entry is one whose `voided_at` is `NULL`. Voided entries never appear
and never count.

### `sql/statement.sql`
One `SELECT` with the named parameter `:account_id`. Returns the live entries of
that account with the columns `entry_id, posted_at, amount_cents,
balance_cents`, ordered by `posted_at` and then `id`. `balance_cents` is the sum
of `amount_cents` from the first row through this row in that order. Entries
with the same `posted_at` still get one balance each. An account without live
entries, or an unknown account, returns no rows.

### `sql/balances.sql`
One `SELECT` returning one row for **every** account, with the columns
`account_id, name, balance_cents, entry_count`. An account without live entries
has `0` for both numbers. Order by `balance_cents`, highest first, then
`account_id`.

### `sql/index.sql`
`CREATE INDEX IF NOT EXISTS idx_entries_statement ...` so that SQLite answers
the statement query by searching that index, without building a temporary
B-tree.

### What the Grader Checks
- `G1`–`G3`: the commands in `GATES.md` (`tools/check_sql.py --build`, `--lint`,
  `--plan`).
- `G4`: your tests, plus grader-owned hidden cases that load their own rows, run
  one query, and compare the column names and every row exactly.
