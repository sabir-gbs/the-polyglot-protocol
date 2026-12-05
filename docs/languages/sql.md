# SQL

Use SQL for database schemas, migrations, queries, views, indexes, and reports.
Always identify the target database dialect before writing a single statement.

## Dialect Selection

Identify the exact engine first: PostgreSQL, SQLite, MySQL/MariaDB, SQL Server,
DuckDB, BigQuery, Snowflake, or Oracle. Never mix dialect-specific syntax
(`GENERATED ALWAYS AS IDENTITY` is PostgreSQL; `INTEGER PRIMARY KEY` is SQLite;
`ILIKE`, `RETURNING`, `TOP` vs `LIMIT` differ across engines).

## Tooling

```sh
sqlite3 --version
psql --version
```

Use the repository's migration runner, SQL linter (`sqlfluff`), and isolated
local test database when available.

## Generation Rules

Always use parameterized bind variables (`$1`, `?`, `:name`) from application
code—never string concatenation. Enforce integrity with `NOT NULL`, `PRIMARY KEY`,
`FOREIGN KEY`, `UNIQUE`, and `CHECK` constraints, wrap multi-step writes in
transactions, and provide idempotent `up.sql` and reversible `down.sql`.

- Bind parameters carry data, not code. They cannot stand in for table names, column names, or sort direction.
- Map the user's choice of identifier or `ASC` or `DESC` to a fixed allow-list in code. Do not paste the raw input into the query.
- Avoid dynamic SQL inside stored procedures. If you cannot, bind values where the dialect allows, and validate or allow-list the other inputs.

## Source Documentation And Comments

Comment migrations with intent, data impact, locking risk on large tables, and
rollback steps. Document non-obvious composite indexes, CTEs, and dialect
assumptions.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| Interpolating variables into SQL strings | Critical SQL injection vulnerability | Always pass bind parameters via driver/ORM |
| `SELECT *` in production queries | Breaks on schema changes & wastes I/O/indexes | Explicitly list required columns |
| `OFFSET` pagination on large tables | Scans & discards `O(offset)` rows slowly | Use keyset/cursor pagination (`WHERE (created_at, id) < (?, ?)`) |
| `WHERE col = NULL` or `!= NULL` | Always evaluates to `UNKNOWN` (false) | Use `IS NULL` / `IS NOT NULL` / `IS DISTINCT FROM` |
| Mixing PostgreSQL & SQLite DDL (`IDENTITY` in SQLite) | Syntax error on target engine | Match exact dialect DDL (`INTEGER PRIMARY KEY` for SQLite; `GENERATED ALWAYS AS IDENTITY` for Postgres) |
| Testing `EXPLAIN` on 3 rows in PostgreSQL | Planner picks `Seq Scan` even with a valid index | Seed realistic row counts + `ANALYZE` (or check index capability under `SET enable_seqscan = off`) |
| `FLOAT`/`DOUBLE` for money | Binary rounding drift in financial totals | Use `BIGINT`/`INTEGER` minor units (`total_cents`) or `NUMERIC(19, 4)` |

## Idiomatic Code Patterns

```sql
-- BAD: SELECT *, = NULL bug, FLOAT money, slow OFFSET pagination
SELECT * FROM orders WHERE deleted_at = NULL ORDER BY created_at DESC LIMIT 20 OFFSET 50000;

-- GOOD (SQLite): idempotent DDL, integer minor units, composite index, keyset query
CREATE TABLE IF NOT EXISTS shipments (
    id INTEGER PRIMARY KEY,
    warehouse_id INTEGER NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending', 'shipped', 'delivered', 'cancelled')),
    weight_grams INTEGER NOT NULL CHECK (weight_grams >= 0),
    dispatched_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_shipments_wh_dispatched
    ON shipments (warehouse_id, dispatched_at DESC, id DESC);

-- Parameterized keyset query (PostgreSQL uses $1..$4; SQLite uses ?1..?4):
SELECT id, state, weight_grams, dispatched_at
FROM shipments
WHERE warehouse_id = ?1
  AND (dispatched_at < ?2 OR (dispatched_at = ?2 AND id < ?3))
ORDER BY dispatched_at DESC, id DESC
LIMIT ?4;
```

## Best Practice Examples

- Bad: query rows one at a time inside an application loop (N+1). Good: use
  set-based `JOIN`, `GROUP BY`, or window functions in a single indexed query.
- Bad: run an irreversible migration with no rollback. Good: verify `up -> up
  (idempotence) -> query + EXPLAIN -> down -> up` on an isolated test DB.
- Bad: store core relational fields in unvalidated JSON blobs. Good: model core
  columns with typed constraints and reserve JSONB for genuinely variable data.

## Project Discovery And Structure

Inspect database dialect, migration directory/ordering, ORM or query builder
(`sqlc`, Prisma, Alembic, Flyway, Knex), existing indexes, and transaction
boundaries before writing SQL.

## Design Patterns And Architecture

Normalize core entities first; add constraints, views, partial indexes, or
materialized views only when backed by actual access patterns and query plans.
Avoid EAV anti-patterns and premature denormalization.

## Algorithmic Complexity And Dynamic Programming

Reason about complexity via query plans (`EXPLAIN QUERY PLAN` in SQLite;
`EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` in PostgreSQL): prefer indexed
`O(log n)` seeks and set-based joins over full table scans and N+1 loops.

## Senior Architecture Decisions

Keep consistency, constraints, and short atomic transactions inside the
database. Use a transactional outbox table when database writes must reliably
publish downstream events to a queue.

## Concurrency Parallelism And Hardware Acceleration

Keep transactions short to avoid lock contention and deadlocks. Use
`CREATE INDEX CONCURRENTLY` (PostgreSQL) on large live tables, batch large
backfills, and choose isolation levels deliberately.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- `NULL` values: `x = NULL` is never true; `NOT IN` with a `NULL` in the list
  returns no rows; `COUNT(col)` skips `NULL`s; `SUM` over zero rows is `NULL`
  (wrap in `COALESCE`).
- Empty table, one row, and duplicate keys: each query returns the stated
  result, not an error or a duplicate.
- Ties in `ORDER BY` with `LIMIT` / `OFFSET`: add a unique tiebreaker column so
  pages are stable.
- `5 / 2` on integer columns: integer division gives `2`; cast when the spec
  wants a fraction. Store money as `NUMERIC`, not a float.
- Date ranges: use `>= start` and `< end`; `BETWEEN` includes both ends.
- Bad rows: unique, foreign key, and check constraints reject them, and a
  failed transaction rolls back fully.
- Text: trailing spaces, case, and collation; empty string versus `NULL`.

## Verification Gate

Execute migrations (including idempotence and `down -> down -> up` rollback)
and assert index usage on an isolated database derived from the project's
actual SQL dialect, migration files, and query (worked SQLite example below;
if `GATES.md` exists, it replaces this section):

```sh
plan=$(sqlite3 :memory: ".bail on" ".read sql/up.sql" ".read sql/up.sql" "EXPLAIN QUERY PLAN SELECT id, state, weight_grams, dispatched_at FROM shipments WHERE warehouse_id = 1 ORDER BY dispatched_at DESC, id DESC LIMIT 10;" ".read sql/down.sql" ".read sql/down.sql" ".read sql/up.sql") && echo "$plan" | grep -q "USING INDEX"
```

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
