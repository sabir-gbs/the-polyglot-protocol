-- Locked schema. posted_at and voided_at are UTC ISO 8601 text.
CREATE TABLE IF NOT EXISTS accounts (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entries (
  id INTEGER PRIMARY KEY,
  account_id INTEGER NOT NULL REFERENCES accounts (id),
  posted_at TEXT NOT NULL,
  amount_cents INTEGER NOT NULL,
  voided_at TEXT
);
