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
use std::fmt;
use std::io::{self, BufRead, Read};

/// Aggregated counts per log level.
#[derive(Debug, Default, PartialEq, Eq)]
pub struct Summary {
    pub counts: BTreeMap<String, u64>,
    pub total_events: u64,
}

/// Errors produced while streaming and parsing logs.
#[derive(Debug)]
pub enum ParseError {
    Io(io::Error),
    LineTooLong { line: usize },
    MalformedLine { line: usize },
}

impl fmt::Display for ParseError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Io(err) => write!(f, "I/O error: {err}"),
            Self::LineTooLong { line } => write!(f, "line {line} exceeded max_line_bytes"),
            Self::MalformedLine { line } => write!(f, "line {line} is malformed"),
        }
    }
}

impl std::error::Error for ParseError {}

fn is_valid_level(level: &str) -> bool {
    matches!(level, "INFO" | "WARN" | "ERROR" | "DEBUG")
}

/// Stream log lines from `reader` with a hard per-line byte bound (excluding CRLF/LF).
///
/// # Examples
/// ```
/// use log_aggregator::aggregate_logs;
/// use std::io::Cursor;
///
/// let summary = aggregate_logs(Cursor::new(b"INFO k=v\n"), 64).ok();
/// assert_eq!(summary.map(|s| s.total_events), Some(1));
/// ```
pub fn aggregate_logs<R: BufRead>(
    mut reader: R,
    max_line_bytes: usize,
) -> Result<Summary, ParseError> {
    let mut summary = Summary::default();
    let mut buf = Vec::new();
    let mut line_no: usize = 0;

    loop {
        buf.clear();
        let cap = max_line_bytes.saturating_add(3) as u64;
        let read = reader
            .by_ref()
            .take(cap)
            .read_until(b'\n', &mut buf)
            .map_err(ParseError::Io)?;
        if read == 0 {
            break;
        }
        line_no += 1;
        if buf.ends_with(b"\n") {
            buf.pop();
            if buf.ends_with(b"\r") {
                buf.pop();
            }
        }
        if buf.len() > max_line_bytes {
            return Err(ParseError::LineTooLong { line: line_no });
        }
        let line = std::str::from_utf8(&buf)
            .map_err(|_| ParseError::MalformedLine { line: line_no })?
            .trim();
        if line.is_empty() {
            continue;
        }
        let mut parts = line.split_whitespace();
        let level = parts
            .next()
            .filter(|lvl| is_valid_level(lvl))
            .ok_or(ParseError::MalformedLine { line: line_no })?;
        let mut saw_kv = false;
        for token in parts {
            let Some((k, v)) = token.split_once('=') else {
                return Err(ParseError::MalformedLine { line: line_no });
            };
            if k.is_empty() || v.is_empty() {
                return Err(ParseError::MalformedLine { line: line_no });
            }
            saw_kv = true;
        }
        if !saw_kv {
            return Err(ParseError::MalformedLine { line: line_no });
        }
        *summary.counts.entry(level.to_owned()).or_insert(0) += 1;
        summary.total_events += 1;
    }

    Ok(summary)
}
