# Task 10b: PostgreSQL Idempotent Migration & Keyset-Paginated Report

## Public Contract
Implement `sql/up.sql`, `sql/down.sql`, and `sql/query.sql` for PostgreSQL 16+.
- Table `invoices` (unqualified so the verifier isolates each run in a throwaway schema via `search_path`): `id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY`, `account_id BIGINT NOT NULL`, `status TEXT NOT NULL CHECK (status IN ('draft', 'issued', 'paid', 'void'))`, `total_cents BIGINT NOT NULL CHECK (total_cents >= 0)`, `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`.
- Composite index `idx_invoices_account_created ON invoices (account_id, created_at DESC, id DESC)`.
- Both `up.sql` and `down.sql` MUST be idempotent (`IF NOT EXISTS` / `IF EXISTS`).
- Local verification: the gates connect with `psql "$TEST_DATABASE_URL"` (for example `postgresql://user:pass@127.0.0.1:5432/scratch_db`). Point it at a disposable database; the verifier creates and drops its own temporary schema.
- `sql/query.sql` must be exactly **one** `SELECT` statement (an optional trailing `;` is allowed; no other statements and no `--` comment after it), because the grader wraps it as `PREPARE q (BIGINT, TIMESTAMPTZ, BIGINT, INT) AS <query>`.
- `sql/query.sql`: selects exactly `id, status, total_cents, created_at`, in that order, using `$1` (`BIGINT` account_id), `$2` (`TIMESTAMPTZ` cursor_created_at), `$3` (`BIGINT` cursor_id), `$4` (`INT` limit) with `(created_at, id) < ($2, $3) ORDER BY created_at DESC, id DESC LIMIT $4`.
