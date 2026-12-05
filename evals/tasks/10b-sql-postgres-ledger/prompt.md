# Task 10b: PostgreSQL Idempotent Migration & Keyset-Paginated Report

## Public Contract
Implement `sql/up.sql`, `sql/down.sql`, and `sql/query.sql` for PostgreSQL 16+.
- Table `invoices` (unqualified so the verifier isolates each run in a throwaway schema via `search_path`): `id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY`, `account_id BIGINT NOT NULL`, `status TEXT NOT NULL CHECK (status IN ('draft', 'issued', 'paid', 'void'))`, `total_cents BIGINT NOT NULL CHECK (total_cents >= 0)`, `created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`.
- Composite index `idx_invoices_account_created ON invoices (account_id, created_at DESC, id DESC)`.
- Both `up.sql` and `down.sql` MUST be idempotent (`IF NOT EXISTS` / `IF EXISTS`).
- `sql/query.sql`: selects `id, status, total_cents, created_at` using `$1` (`BIGINT` account_id), `$2` (`TIMESTAMPTZ` cursor_created_at), `$3` (`BIGINT` cursor_id), `$4` (`INT` limit) with `(created_at, id) < ($2, $3) ORDER BY created_at DESC, id DESC LIMIT $4`.
