# Task 15 (Edge-Case): Rust Overflow-Safe Inclusive i64 Range Merger

## Public Contract
Implement `src/lib.rs` (Rust Edition 2024, stdlib only) with unit tests in a `#[cfg(test)] mod tests` block. Do not modify locked `Cargo.toml`.

### Exact Public API
```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RangeError {
    Malformed { line: usize },
    Reversed { line: usize },
}

impl std::fmt::Display for RangeError { /* non-empty message */ }
impl std::error::Error for RangeError {}

pub fn parse_ranges(input: &str) -> Result<Vec<(i64, i64)>, RangeError>;
pub fn merge_ranges(ranges: &[(i64, i64)]) -> Vec<(i64, i64)>;
pub fn covered_count(ranges: &[(i64, i64)]) -> u128;
```

### Semantics
- A range `(start, end)` is inclusive: it covers every integer `x` with `start <= x <= end`.
- `parse_ranges`:
  - Split `input` with `str::lines()` (so `\r\n` works). `line` numbers are 1-based and count every line, including blank ones.
  - Skip a line that is empty or contains only ASCII whitespace.
  - Otherwise the line must hold exactly two tokens separated by ASCII whitespace (`split_ascii_whitespace`), each parsed with `str::parse::<i64>()`. Wrong token count, a token that does not parse, or a value outside `i64` returns `Err(RangeError::Malformed { line })`. Non-ASCII whitespace is not a separator.
  - A line with `start > end` returns `Err(RangeError::Reversed { line })`.
  - Return the first error in line order; on success return the ranges in input order.
- `merge_ranges`:
  - Ignore pairs with `start > end`.
  - Merge ranges that overlap or are adjacent (`(1, 2)` and `(3, 4)` become `(1, 4)`; `(1, 2)` and `(4, 5)` stay apart).
  - Return ranges sorted by `start` ascending, pairwise disjoint and non-adjacent. Empty input returns an empty `Vec`.
  - Every `i64` value is valid input, including `i64::MIN` and `i64::MAX`. The function must not overflow or panic for any input.
- `covered_count` returns how many distinct integers the ranges cover, after the same merging (so `(i64::MIN, i64::MAX)` covers `2^64`).
- `Cargo.toml` denies `unwrap`, `expect`, `panic`, and slice indexing in clippy; `unsafe` is banned.

### What the Grader Checks
- `G1`–`G3`: the commands in `GATES.md` (`cargo check --all-targets`, `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test --lib`).
- `G4`: at least one of your unit tests runs and passes, then grader-owned integration tests run in the default debug profile (integer overflow panics there). They cover every rule above, including its boundary values: empty input, adjacency versus a gap of one, ties on `start`, `i64::MIN` and `i64::MAX` at both ends, values just outside `i64`, blank-line numbering, and malformed lines.
