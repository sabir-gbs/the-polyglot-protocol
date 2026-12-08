SELECT
  id AS entry_id,
  posted_at,
  amount_cents,
  SUM(amount_cents) OVER (ORDER BY posted_at) AS balance_cents
FROM entries
WHERE account_id = :account_id
  AND voided_at IS NULL
ORDER BY posted_at
