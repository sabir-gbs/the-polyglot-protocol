SELECT id, status, total_cents, created_at
FROM invoices
WHERE account_id = $1 AND created_at < $2 AND $3 IS NOT NULL
ORDER BY created_at DESC, id DESC
LIMIT $4;
