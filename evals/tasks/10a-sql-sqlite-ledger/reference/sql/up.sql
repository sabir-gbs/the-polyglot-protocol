CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('draft', 'issued', 'paid', 'void')),
    total_cents INTEGER NOT NULL CHECK (total_cents >= 0),
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_invoices_account_created
    ON invoices (account_id, created_at DESC, id DESC);
