-- Partial and ordered like the statement: one search, no sort step.
CREATE INDEX IF NOT EXISTS idx_entries_statement
  ON entries (account_id, posted_at, id, amount_cents)
  WHERE voided_at IS NULL;
