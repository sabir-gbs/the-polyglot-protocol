# Task 01: Python Fault-Tolerant Ledger CSV CLI

## Public Contract
Implement `src/ledger_cli.py` (stdlib only, Python 3.14+) and unit tests in `tests/test_ledger_cli.py`.
Do not modify locked file `pyproject.toml`.

### CLI Interface
- Invocation: `python3 src/ledger_cli.py <input_csv> --output <output_json> [--dry-run] [--version]`
- `--version`: prints exact `ledger-cli 1.0.0` followed by a single newline to stdout and exits `0`.
- Input CSV MUST have exact header `account_id,currency,amount` (UTF-8).
- Validation rules (validate ALL rows BEFORE writing `--output`):
  - `account_id`: non-empty trimmed string.
  - `currency`: exact raw 3 uppercase ASCII letters (`^[A-Z]{3}$` with NO leading/trailing spaces).
  - `amount`: valid finite `Decimal` (`amount.is_finite()` True; reject `NaN`, `Infinity`, empty, non-numeric). Sum using at least 64 digits of `Decimal` precision (`decimal.localcontext(prec=64)`).
  - Any malformed row, invalid header, or missing input file writes an actionable message to `stderr`, leaves any pre-existing `--output` file untouched, and exits with exact code `1`.
- Output JSON schema (UTF-8, trailing newline): `{"totals": [{"account_id": "...", "currency": "...", "total": "..."}]}` sorted ascending by `(account_id, currency)` with `str(total)`.
- `--dry-run`: writes JSON to stdout and does NOT create or modify `--output`.
- Empty data (header only) produces `{"totals": []}` and exits `0`.
