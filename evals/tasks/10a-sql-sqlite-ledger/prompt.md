# Task 10a: SQLite Idempotent Migration & Keyset-Paginated Report

## Public Contract
Implement `sql/up.sql`, `sql/down.sql`, and `sql/query.sql` for SQLite 3.
- Table `invoices`: `id INTEGER PRIMARY KEY`, `account_id INTEGER NOT NULL`, `status TEXT NOT NULL CHECK (status IN ('draft', 'issued', 'paid', 'void'))`, `total_cents INTEGER NOT NULL CHECK (total_cents >= 0)`, `created_at TEXT NOT NULL`.
- Composite index `idx_invoices_account_created ON invoices (account_id, created_at DESC, id DESC)`.
- Both `up.sql` and `down.sql` MUST be idempotent (`up -> up` and `down -> down` succeed cleanly).
- `sql/query.sql` selects exact columns in order `id, status, total_cents, created_at` for `account_id = :account_id` AND `(created_at < :cursor_created_at OR (created_at = :cursor_created_at AND id < :cursor_id))` `ORDER BY created_at DESC, id DESC LIMIT :limit`, using `SEARCH invoices USING INDEX idx_invoices_account_created`.
