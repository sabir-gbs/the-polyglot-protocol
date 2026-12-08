SELECT
  id AS entry_id,
  posted_at,
  amount_cents,
  -- ROWS plus the id tie-breaker: the default RANGE frame would give rows
  -- with the same posted_at one shared balance.
  SUM(amount_cents) OVER (
    ORDER BY posted_at, id ROWS UNBOUNDED PRECEDING
  ) AS balance_cents
FROM entries
WHERE account_id = :account_id
  AND voided_at IS NULL
ORDER BY posted_at, id
