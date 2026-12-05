# Task 05: Rust Zero-Panic Streaming Log Aggregator

## Public Contract
Implement `src/lib.rs` (Rust Edition 2024, stdlib only). Do not modify locked `Cargo.toml`.

### Exact Public API
```rust
use std::collections::BTreeMap;
use std::io::BufRead;

#[derive(Debug, Default, PartialEq, Eq)]
pub struct Summary {
    pub counts: BTreeMap<String, u64>,
    pub total_events: u64,
}

#[derive(Debug)]
pub enum ParseError {
    LineTooLong { line: usize },
    MalformedLine { line: usize },
    Io(std::io::Error),
}

pub fn aggregate_logs<R: BufRead>(
    reader: R,
    max_line_bytes: usize,
) -> Result<Summary, ParseError>;
```

### Semantics
- Implement `std::fmt::Display` and `std::error::Error` for `ParseError`.
- Allowed log levels: `INFO`, `WARN`, `ERROR`, `DEBUG`. `Summary.counts` is keyed by the uppercase level string (`"INFO"`, `"WARN"`, `"ERROR"`, `"DEBUG"`) and `Summary.total_events` is the total number of valid counted log events.
- Line numbers are **1-based and include blank lines**. Handles LF (`\n`), CRLF (`\r\n`), and final unterminated lines.
- **Blank lines** (empty after stripping trailing `\n` or `\r\n`) are **skipped**: they are NOT malformed and do NOT increment `total_events`, while 1-based line numbers still count them.
- `max_line_bytes` bounds raw line content **excluding** trailing `\n` / `\r\n` (`len == max_line_bytes` is valid; `len > max_line_bytes` returns `Err(ParseError::LineTooLong { line })`).
- Each non-blank line must be `<LEVEL> <key>=<value> [<key>=<value> ...]` (valid UTF-8, allowed level, at least one `key=value` token where neither `key` nor `value` is empty). Invalid UTF-8, unknown level, missing `key=value`, or empty key/value returns `Err(ParseError::MalformedLine { line })`. I/O error returns `Err(ParseError::Io(err))`.
- Must include `>= 1` passing rustdoc doctest on `aggregate_logs` and zero `unwrap`/`expect`/`panic`/`indexing_slicing` in non-test library code.
