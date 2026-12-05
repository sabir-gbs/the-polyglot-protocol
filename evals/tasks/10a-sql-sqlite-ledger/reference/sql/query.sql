SELECT id, status, total_cents, created_at
FROM invoices
WHERE account_id = :account_id
  AND (
      created_at < :cursor_created_at
      OR (created_at = :cursor_created_at AND id < :cursor_id)
  )
ORDER BY created_at DESC, id DESC
LIMIT :limit;
