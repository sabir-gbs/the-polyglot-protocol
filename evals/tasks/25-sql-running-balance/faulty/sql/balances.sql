SELECT
  a.id AS account_id,
  a.name,
  COALESCE(SUM(e.amount_cents), 0) AS balance_cents,
  COUNT(e.id) AS entry_count
FROM accounts AS a
LEFT JOIN entries AS e ON e.account_id = a.id
WHERE e.voided_at IS NULL
GROUP BY a.id, a.name
ORDER BY balance_cents DESC, a.id
