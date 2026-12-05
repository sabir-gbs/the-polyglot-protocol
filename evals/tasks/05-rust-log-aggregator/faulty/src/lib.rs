#![cfg_attr(
    not(test),
    deny(
        clippy::unwrap_used,
        clippy::expect_used,
        clippy::panic,
        clippy::indexing_slicing
    )
)]

use std::collections::BTreeMap;
use std::io::BufRead;

#[derive(Debug, Default, PartialEq, Eq)]
pub struct Summary {
    pub counts: BTreeMap<String, u64>,
    pub total_events: u64,
}

#[derive(Debug)]
pub enum ParseError {
    Io(std::io::Error),
    LineTooLong { line: usize },
    MalformedLine { line: usize },
}

/// Near-miss bug: compiles cleanly with zero unwraps, returns empty summary.
/// ```
/// use log_aggregator::aggregate_logs;
/// use std::io::Cursor;
/// let _ = aggregate_logs(Cursor::new(b""), 64);
/// ```
pub fn aggregate_logs<R: BufRead>(
    _reader: R,
    _max_line_bytes: usize,
) -> Result<Summary, ParseError> {
    Ok(Summary::default())
}
