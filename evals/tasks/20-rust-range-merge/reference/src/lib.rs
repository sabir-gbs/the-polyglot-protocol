//! Parse, merge, and measure inclusive `i64` ranges.

use std::fmt;

/// Error returned by [`parse_ranges`]; `line` is 1-based.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RangeError {
    /// The line is not exactly two ASCII-whitespace-separated `i64` values.
    Malformed { line: usize },
    /// The line's start is greater than its end.
    Reversed { line: usize },
}

impl fmt::Display for RangeError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Malformed { line } => write!(f, "line {line}: expected `<start> <end>`"),
            Self::Reversed { line } => write!(f, "line {line}: start is greater than end"),
        }
    }
}

impl std::error::Error for RangeError {}

/// Parse one inclusive range per non-blank line.
///
/// # Errors
/// Returns the first [`RangeError`] in line order.
pub fn parse_ranges(input: &str) -> Result<Vec<(i64, i64)>, RangeError> {
    let mut out = Vec::new();
    for (idx, raw) in input.lines().enumerate() {
        let line = idx + 1;
        let mut tokens = raw.split_ascii_whitespace();
        let (first, second, extra) = (tokens.next(), tokens.next(), tokens.next());
        let (start_tok, end_tok) = match (first, second, extra) {
            (None, _, _) => continue,
            (Some(a), Some(b), None) => (a, b),
            _ => return Err(RangeError::Malformed { line }),
        };
        let start = start_tok
            .parse::<i64>()
            .map_err(|_| RangeError::Malformed { line })?;
        let end = end_tok
            .parse::<i64>()
            .map_err(|_| RangeError::Malformed { line })?;
        if start > end {
            return Err(RangeError::Reversed { line });
        }
        out.push((start, end));
    }
    Ok(out)
}

/// Merge overlapping or adjacent inclusive ranges.
///
/// Pairs with `start > end` are ignored. The result is sorted, disjoint, and
/// has no two adjacent ranges. Runs in O(n log n) time and O(n) space.
#[must_use]
pub fn merge_ranges(ranges: &[(i64, i64)]) -> Vec<(i64, i64)> {
    let mut sorted: Vec<(i64, i64)> = ranges.iter().copied().filter(|r| r.0 <= r.1).collect();
    sorted.sort_unstable();
    let mut merged: Vec<(i64, i64)> = Vec::with_capacity(sorted.len());
    for (start, end) in sorted {
        match merged.last_mut() {
            Some(last) if start <= last.1.saturating_add(1) => {
                last.1 = last.1.max(end);
            }
            _ => merged.push((start, end)),
        }
    }
    merged
}

/// Count the distinct integers covered by `ranges` (after merging).
#[must_use]
pub fn covered_count(ranges: &[(i64, i64)]) -> u128 {
    merge_ranges(ranges)
        .iter()
        .map(|&(start, end)| (i128::from(end) - i128::from(start) + 1).unsigned_abs())
        .sum()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_two_lines() {
        assert_eq!(parse_ranges("1 3\n5 8\n"), Ok(vec![(1, 3), (5, 8)]));
    }

    #[test]
    fn rejects_reversed_line() {
        assert_eq!(
            parse_ranges("1 3\n9 2\n"),
            Err(RangeError::Reversed { line: 2 })
        );
    }

    #[test]
    fn rejects_non_number() {
        assert_eq!(
            parse_ranges("1 x\n"),
            Err(RangeError::Malformed { line: 1 })
        );
    }

    #[test]
    fn merges_overlaps() {
        assert_eq!(merge_ranges(&[(5, 8), (1, 3), (2, 6)]), vec![(1, 8)]);
    }

    #[test]
    fn keeps_gaps() {
        assert_eq!(merge_ranges(&[(1, 2), (10, 12)]), vec![(1, 2), (10, 12)]);
    }

    #[test]
    fn counts_covered_values() {
        assert_eq!(covered_count(&[(1, 3), (2, 5), (10, 10)]), 6);
    }
}
