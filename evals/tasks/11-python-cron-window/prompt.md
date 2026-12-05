# Task 11 (Held-Out): Python Timezone-Aware Cron Next-Runs Scheduler

## Public Contract
Implement `src/cron_window.py` (Python 3.14+ stdlib only, using `datetime` + `zoneinfo.ZoneInfo`) and unit tests in `tests/test_cron_window.py`. Do not modify locked `pyproject.toml`.

### Exact Public API
```python
def parse_cron(expr: str) -> tuple[frozenset[int], frozenset[int], frozenset[int], frozenset[int], frozenset[int]]:
    ...

def next_runs(expr: str, start_iso: str, tz_name: str, count: int) -> list[str]:
    ...
```

### Semantics
- `expr`: standard 5-field whitespace-separated cron expression: `<minute> <hour> <day_of_month> <month> <day_of_week>`.
  - Ranges: `minute` (`0-59`), `hour` (`0-23`), `day_of_month` (`1-31`), `month` (`1-12`), `day_of_week` (`0-6`, where `0 = Sunday`, `1 = Monday`, ..., `6 = Saturday`; accept `7` as an alias for `0` / Sunday).
  - Supported field syntax: `*`, single integers, comma lists (`1,15`), ranges (`1-5`), and steps (`*/15`, `10-30/5`). Step must be `>= 1`.
  - Reject wrong field counts, out-of-range numbers, reversed ranges (`start > end`), non-positive steps, or invalid tokens with `ValueError`.
- `start_iso`: timezone-aware ISO-8601 timestamp string (reject naive timestamps without tzinfo with `ValueError`).
- `tz_name`: IANA timezone name loaded via `zoneinfo.ZoneInfo(tz_name)` (raise `ValueError` on invalid timezone).
- `count`: integer `>= 0` and `<= 500` (raise `ValueError` if `< 0` or `> 500`; return `[]` for `count == 0`).
- Return the next `count` matching instants **strictly after** `start_iso` (at minute granularity, `second=0, microsecond=0`), converted to `tz_name` and formatted via `.isoformat()`.
- **DST & Calendar Rules**:
  - Iterate in **UTC** (minute-by-minute or via UTC epoch conversion) so **nonexistent local wall times** (e.g., `02:30` during US spring-forward) are naturally skipped (never fired), and **ambiguous fall-back times** (e.g., `01:30` occurring twice during US fall-back) fire ONLY once on the first occurrence (`fold == 0`), matching standard cron semantics.
  - Leap day (`29 2`): must match `Feb 29` only on actual leap years (e.g., `2028-02-29`).
  - Raise `ValueError` if no match exists within 8 years (e.g., `0 0 31 2 *` — Feb 31 never exists).
