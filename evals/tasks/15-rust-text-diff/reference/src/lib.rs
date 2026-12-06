//! Unified line diff (Myers, linear space) used by the `textdiff` binary.
//!
//! The library has three layers:
//!
//! 1. [`parse_args`] turns command-line arguments into a [`Config`].
//! 2. [`diff_lines`] finds a minimal edit script between two line lists.
//! 3. [`write_unified`] prints that script as unified diff hunks.
//!
//! [`run`] ties them together and maps every failure to a [`CliError`].

use std::collections::HashMap;
use std::ffi::{OsStr, OsString};
use std::fmt;
use std::io::{self, Write};
use std::path::PathBuf;

/// Context lines used when `-U` is not given.
pub const DEFAULT_CONTEXT: usize = 3;
/// Largest accepted `-U` value.
pub const MAX_CONTEXT: usize = 1_000_000;

const NO_NEWLINE_MARKER: &[u8] = b"\\ No newline at end of file\n";

/// Parsed command line.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Config {
    /// Number of unchanged lines shown around each change.
    pub context: usize,
    /// Path of the old file, exactly as given.
    pub old: PathBuf,
    /// Path of the new file, exactly as given.
    pub new: PathBuf,
}

/// Every way the command can fail. All of them exit with code 2.
#[derive(Debug)]
pub enum CliError {
    /// Unknown option, wrong number of paths, or `-U` without a value.
    Usage,
    /// A `-U` value that is not 0..=1_000_000 written in ASCII digits.
    InvalidContext(String),
    /// A file could not be read (the path exactly as given).
    CannotRead(OsString),
    /// A file is not valid UTF-8; `line` is 1-based.
    InvalidUtf8 { path: OsString, line: usize },
    /// Writing the diff to stdout failed.
    Write(io::Error),
}

impl CliError {
    /// The error line (without its LF) as raw bytes, so paths that are not
    /// valid UTF-8 are printed exactly as given.
    ///
    /// # Examples
    ///
    /// ```
    /// use textdiff::CliError;
    ///
    /// let err = CliError::CannotRead("a.txt".into());
    /// assert_eq!(err.message(), b"textdiff: a.txt: cannot read file");
    /// ```
    #[must_use]
    pub fn message(&self) -> Vec<u8> {
        let mut out = Vec::new();
        match self {
            Self::CannotRead(path) => {
                out.extend_from_slice(b"textdiff: ");
                out.extend_from_slice(path.as_encoded_bytes());
                out.extend_from_slice(b": cannot read file");
            }
            Self::InvalidUtf8 { path, line } => {
                out.extend_from_slice(b"textdiff: ");
                out.extend_from_slice(path.as_encoded_bytes());
                out.extend_from_slice(format!(": invalid UTF-8 on line {line}").as_bytes());
            }
            other => out.extend_from_slice(other.to_string().as_bytes()),
        }
        out
    }
}

impl fmt::Display for CliError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Usage => write!(f, "usage: textdiff [-U N] OLD NEW"),
            Self::InvalidContext(value) => {
                write!(f, "textdiff: invalid context length: {value}")
            }
            Self::CannotRead(path) => {
                write!(f, "textdiff: {}: cannot read file", path.to_string_lossy())
            }
            Self::InvalidUtf8 { path, line } => write!(
                f,
                "textdiff: {}: invalid UTF-8 on line {line}",
                path.to_string_lossy()
            ),
            Self::Write(err) => write!(f, "textdiff: write error: {err}"),
        }
    }
}

impl std::error::Error for CliError {}

/// One step of an edit script.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Op {
    /// The line is in both files.
    Equal,
    /// The line is only in the old file.
    Delete,
    /// The line is only in the new file.
    Insert,
}

/// Parses `textdiff [-U N] OLD NEW` (arguments without the program name).
///
/// Usage errors win over bad `-U` values; among bad values the first one
/// (left to right) is reported. The last valid `-U` wins.
///
/// # Errors
///
/// Returns [`CliError::Usage`] or [`CliError::InvalidContext`].
///
/// # Examples
///
/// ```
/// use std::ffi::OsString;
/// use textdiff::parse_args;
///
/// let args: Vec<OsString> = ["-U5", "a.txt", "b.txt"].iter().map(OsString::from).collect();
/// let config = parse_args(args).map_err(|e| e.to_string())?;
/// assert_eq!(config.context, 5);
/// assert_eq!(config.old.to_string_lossy(), "a.txt");
/// # Ok::<(), String>(())
/// ```
pub fn parse_args<I: IntoIterator<Item = OsString>>(args: I) -> Result<Config, CliError> {
    let args: Vec<OsString> = args.into_iter().collect();
    let mut paths: Vec<PathBuf> = Vec::new();
    let mut values: Vec<String> = Vec::new();
    let mut iter = args.iter();
    while let Some(arg) = iter.next() {
        let text = arg.to_string_lossy();
        if text == "-U" {
            let value = iter.next().ok_or(CliError::Usage)?;
            values.push(value.to_string_lossy().into_owned());
        } else if let Some(value) = text.strip_prefix("-U") {
            values.push(value.to_string());
        } else if text.starts_with('-') {
            return Err(CliError::Usage);
        } else {
            paths.push(PathBuf::from(arg));
        }
    }
    let [old, new]: [PathBuf; 2] = paths.try_into().map_err(|_| CliError::Usage)?;
    let mut context = DEFAULT_CONTEXT;
    for value in values {
        context = parse_context(&value).ok_or(CliError::InvalidContext(value))?;
    }
    Ok(Config { context, old, new })
}

/// Parses one `-U` value: ASCII digits only, at most [`MAX_CONTEXT`].
fn parse_context(value: &str) -> Option<usize> {
    if value.is_empty() || !value.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    let mut total: usize = 0;
    for digit in value.bytes() {
        total = total
            .checked_mul(10)?
            .checked_add(usize::from(digit - b'0'))?;
        if total > MAX_CONTEXT {
            return None;
        }
    }
    Some(total)
}

/// Reads a file and checks it is UTF-8, returning its raw bytes.
fn load(path: &OsStr) -> Result<Vec<u8>, CliError> {
    let shown = path.to_os_string();
    let bytes = std::fs::read(path).map_err(|_| CliError::CannotRead(shown.clone()))?;
    if let Err(err) = std::str::from_utf8(&bytes) {
        let bad_at = err.valid_up_to();
        let before = bytes.get(..bad_at).unwrap_or_default();
        let line = before.iter().filter(|&&b| b == b'\n').count() + 1;
        return Err(CliError::InvalidUtf8 { path: shown, line });
    }
    Ok(bytes)
}

/// Splits `data` into lines; each keeps its trailing LF if it has one.
///
/// # Examples
///
/// ```
/// let lines = textdiff::split_lines(b"a\r\nb\nc");
/// assert_eq!(lines, vec![&b"a\r\n"[..], &b"b\n"[..], &b"c"[..]]);
/// assert!(textdiff::split_lines(b"").is_empty());
/// ```
#[must_use]
pub fn split_lines(data: &[u8]) -> Vec<&[u8]> {
    data.split_inclusive(|&b| b == b'\n').collect()
}

/// Runs the whole command and returns the exit code (0 same, 1 different).
///
/// # Errors
///
/// Returns a [`CliError`] for bad arguments, unreadable or non-UTF-8 files,
/// and write failures. Nothing is written to `out` on an input error.
pub fn run<I, W>(args: I, out: &mut W) -> Result<u8, CliError>
where
    I: IntoIterator<Item = OsString>,
    W: Write,
{
    let config = parse_args(args)?;
    let old = load(config.old.as_os_str())?;
    let new = load(config.new.as_os_str())?;
    if old == new {
        return Ok(0);
    }
    let a = split_lines(&old);
    let b = split_lines(&new);
    let ops = diff_lines(&a, &b);
    // Paths are printed byte for byte, even when they are not UTF-8.
    let old_name = config.old.as_os_str().as_encoded_bytes();
    let new_name = config.new.as_os_str().as_encoded_bytes();
    write_unified(out, old_name, new_name, &a, &b, &ops, config.context)
        .and_then(|()| out.flush())
        .map_err(CliError::Write)?;
    Ok(1)
}

/// Computes a minimal edit script turning `a` into `b`.
///
/// Inside every run of changes, deletions come before insertions.
///
/// # Examples
///
/// ```
/// use textdiff::{Op, diff_lines};
///
/// let a: Vec<&[u8]> = vec![b"x\n", b"y\n"];
/// let b: Vec<&[u8]> = vec![b"x\n", b"z\n"];
/// assert_eq!(diff_lines(&a, &b), vec![Op::Equal, Op::Delete, Op::Insert]);
/// ```
#[must_use]
pub fn diff_lines(a: &[&[u8]], b: &[&[u8]]) -> Vec<Op> {
    // Give each distinct line a small id so comparisons cost O(1) even for
    // very long lines.
    let mut ids: HashMap<&[u8], usize> = HashMap::new();
    let mut a_ids: Vec<usize> = Vec::with_capacity(a.len());
    let mut b_ids: Vec<usize> = Vec::with_capacity(b.len());
    for (lines, out) in [(a, &mut a_ids), (b, &mut b_ids)] {
        for line in lines {
            let next = ids.len();
            out.push(*ids.entry(*line).or_insert(next));
        }
    }

    // A line that occurs in only one file can never be matched, so it is
    // always a change. Searching only the lines found in both files keeps
    // the search short when the files have little in common, and the
    // longest common subsequence (so minimality) is unchanged.
    let mut in_a = vec![false; ids.len()];
    let mut in_b = vec![false; ids.len()];
    for &id in &a_ids {
        in_a[id] = true;
    }
    for &id in &b_ids {
        in_b[id] = true;
    }
    let a_keep: Vec<usize> = (0..a_ids.len()).filter(|&i| in_b[a_ids[i]]).collect();
    let b_keep: Vec<usize> = (0..b_ids.len()).filter(|&j| in_a[b_ids[j]]).collect();
    let a_sub: Vec<usize> = a_keep.iter().map(|&i| a_ids[i]).collect();
    let b_sub: Vec<usize> = b_keep.iter().map(|&j| b_ids[j]).collect();

    let mut sub_deleted = vec![false; a_sub.len()];
    let mut sub_inserted = vec![false; b_sub.len()];
    let size = 2 * (a_sub.len() + b_sub.len()) + 4;
    let mut search = Search {
        a: &a_sub,
        b: &b_sub,
        forward: vec![0; size],
        backward: vec![0; size],
        deleted: &mut sub_deleted,
        inserted: &mut sub_inserted,
    };
    search.compare(0, a_sub.len(), 0, b_sub.len());

    // Map the result back: unsearched lines are changes.
    let mut deleted = vec![true; a_ids.len()];
    let mut inserted = vec![true; b_ids.len()];
    for (&i, &gone) in a_keep.iter().zip(&sub_deleted) {
        deleted[i] = gone;
    }
    for (&j, &gone) in b_keep.iter().zip(&sub_inserted) {
        inserted[j] = gone;
    }

    // Walk both change maps. A deleted line is always emitted before an
    // inserted one, which keeps each change run in "removals first" order.
    let mut ops = Vec::with_capacity(a_ids.len() + b_ids.len());
    let (mut i, mut j) = (0, 0);
    while i < a_ids.len() || j < b_ids.len() {
        if deleted.get(i).copied().unwrap_or(false) {
            ops.push(Op::Delete);
            i += 1;
        } else if inserted.get(j).copied().unwrap_or(false) {
            ops.push(Op::Insert);
            j += 1;
        } else if i < a_ids.len() && j < b_ids.len() {
            ops.push(Op::Equal);
            i += 1;
            j += 1;
        } else if i < a_ids.len() {
            ops.push(Op::Delete);
            i += 1;
        } else {
            ops.push(Op::Insert);
            j += 1;
        }
    }
    ops
}

/// State for the linear-space Myers search (divide and conquer on the
/// "middle snake").
struct Search<'a> {
    a: &'a [usize],
    b: &'a [usize],
    forward: Vec<usize>,
    backward: Vec<usize>,
    deleted: &'a mut [bool],
    inserted: &'a mut [bool],
}

impl Search<'_> {
    /// Marks changed lines for `a[a_lo..a_hi]` versus `b[b_lo..b_hi]`.
    fn compare(&mut self, mut a_lo: usize, mut a_hi: usize, mut b_lo: usize, mut b_hi: usize) {
        // Skip the common prefix and suffix.
        while a_lo < a_hi && b_lo < b_hi && self.a[a_lo] == self.b[b_lo] {
            a_lo += 1;
            b_lo += 1;
        }
        while a_lo < a_hi && b_lo < b_hi && self.a[a_hi - 1] == self.b[b_hi - 1] {
            a_hi -= 1;
            b_hi -= 1;
        }
        if a_lo == a_hi {
            self.inserted[b_lo..b_hi].fill(true);
        } else if b_lo == b_hi {
            self.deleted[a_lo..a_hi].fill(true);
        } else {
            // Both sides are non-empty and differ at both ends, so the edit
            // distance is at least 2 and both halves are strictly smaller.
            let (x, y) = self.middle_snake(a_lo, a_hi, b_lo, b_hi);
            self.compare(a_lo, x, b_lo, y);
            self.compare(x, a_hi, y, b_hi);
        }
    }

    /// Returns a point `(x, y)` on a minimal edit path of the sub-problem,
    /// found where the forward and backward searches meet.
    ///
    /// Uses O(N + M) memory: only the furthest x reached on each diagonal is
    /// kept, for the forward and the backward search.
    fn middle_snake(
        &mut self,
        a_lo: usize,
        a_hi: usize,
        b_lo: usize,
        b_hi: usize,
    ) -> (usize, usize) {
        let a = &self.a[a_lo..a_hi];
        let b = &self.b[b_lo..b_hi];
        let (n, m) = (a.len(), b.len());
        let delta = to_isize(n) - to_isize(m);
        let odd = delta % 2 != 0;
        let max = to_isize(n + m).div_euclid(2) + 1;
        // Diagonal k lives at index k + offset, which is never negative: the
        // search only visits -max-1 <= k <= max+1. Diagonals are visited
        // millions of times, so the hot loops use plain casts.
        let offset = max + 1;
        let fwd = &mut self.forward;
        let bwd = &mut self.backward;
        fwd[to_usize(offset + 1)] = 0;
        bwd[to_usize(offset + 1)] = 0;
        for d in 0..=max {
            let mut k = -d;
            while k <= d {
                let i = (k + offset) as usize;
                let mut x = if k == -d || (k != d && fwd[i - 1] < fwd[i + 1]) {
                    fwd[i + 1]
                } else {
                    fwd[i - 1] + 1
                };
                // y = x - k is never negative on a reachable diagonal.
                let mut y = (x as isize - k) as usize;
                while x < n && y < m && a[x] == b[y] {
                    x += 1;
                    y += 1;
                }
                fwd[i] = x;
                let c = delta - k;
                if odd && c > -d && c < d && x + bwd[(c + offset) as usize] >= n {
                    return (a_lo + x, b_lo + y);
                }
                k += 2;
            }
            let mut k = -d;
            while k <= d {
                let i = (k + offset) as usize;
                let mut x = if k == -d || (k != d && bwd[i - 1] < bwd[i + 1]) {
                    bwd[i + 1]
                } else {
                    bwd[i - 1] + 1
                };
                let mut y = (x as isize - k) as usize;
                while x < n && y < m && a[n - 1 - x] == b[m - 1 - y] {
                    x += 1;
                    y += 1;
                }
                bwd[i] = x;
                let c = delta - k;
                if !odd && c >= -d && c <= d && x + fwd[(c + offset) as usize] >= n {
                    return (a_hi - x, b_hi - y);
                }
                k += 2;
            }
        }
        // Unreachable for valid input: the searches always meet by `max`.
        (a_hi, b_hi)
    }
}

fn to_isize(value: usize) -> isize {
    isize::try_from(value).unwrap_or(isize::MAX)
}

fn to_usize(value: isize) -> usize {
    usize::try_from(value).unwrap_or(0)
}

/// Formats a hunk range: `start`, `start,count`, or `before,0`.
///
/// `index` is the 0-based position of the first line of the range.
///
/// # Examples
///
/// ```
/// use textdiff::format_range;
///
/// assert_eq!(format_range(4, 1), "5");
/// assert_eq!(format_range(4, 3), "5,3");
/// assert_eq!(format_range(0, 0), "0,0");
/// assert_eq!(format_range(4, 0), "4,0");
/// ```
#[must_use]
pub fn format_range(index: usize, count: usize) -> String {
    match count {
        0 => format!("{index},0"),
        1 => format!("{}", index + 1),
        _ => format!("{},{count}", index + 1),
    }
}

/// Groups change runs into hunks: returns `(first_op, end_op)` ranges in
/// `ops` that include context.
fn hunk_spans(ops: &[Op], context: usize) -> Vec<(usize, usize)> {
    let mut runs: Vec<(usize, usize)> = Vec::new();
    let mut i = 0;
    while i < ops.len() {
        if ops.get(i) == Some(&Op::Equal) {
            i += 1;
            continue;
        }
        let start = i;
        while i < ops.len() && ops.get(i) != Some(&Op::Equal) {
            i += 1;
        }
        match runs.last_mut() {
            // At most 2*context unchanged lines apart: same hunk.
            Some(last) if start - last.1 <= context.saturating_mul(2) => last.1 = i,
            _ => runs.push((start, i)),
        }
    }
    runs.into_iter()
        .map(|(first, last)| {
            (
                first.saturating_sub(context),
                last.saturating_add(context).min(ops.len()),
            )
        })
        .collect()
}

fn write_line<W: Write>(out: &mut W, tag: u8, line: &[u8]) -> io::Result<()> {
    out.write_all(&[tag])?;
    match line.strip_suffix(b"\n") {
        Some(text) => {
            out.write_all(text)?;
            out.write_all(b"\n")
        }
        None => {
            out.write_all(line)?;
            out.write_all(b"\n")?;
            out.write_all(NO_NEWLINE_MARKER)
        }
    }
}

/// Writes the unified diff for `ops` (headers and hunks).
///
/// # Errors
///
/// Returns any error from `out`.
pub fn write_unified<W: Write>(
    out: &mut W,
    old_name: &[u8],
    new_name: &[u8],
    a: &[&[u8]],
    b: &[&[u8]],
    ops: &[Op],
    context: usize,
) -> io::Result<()> {
    out.write_all(b"--- ")?;
    out.write_all(old_name)?;
    out.write_all(b"\n+++ ")?;
    out.write_all(new_name)?;
    out.write_all(b"\n")?;

    // Line positions before each op, so a hunk can start anywhere.
    let mut a_pos = Vec::with_capacity(ops.len() + 1);
    let mut b_pos = Vec::with_capacity(ops.len() + 1);
    let (mut i, mut j) = (0usize, 0usize);
    for op in ops {
        a_pos.push(i);
        b_pos.push(j);
        i += usize::from(*op != Op::Insert);
        j += usize::from(*op != Op::Delete);
    }
    a_pos.push(i);
    b_pos.push(j);

    for (lo, hi) in hunk_spans(ops, context) {
        let a_lo = a_pos.get(lo).copied().unwrap_or(0);
        let b_lo = b_pos.get(lo).copied().unwrap_or(0);
        let a_count = a_pos.get(hi).copied().unwrap_or(0) - a_lo;
        let b_count = b_pos.get(hi).copied().unwrap_or(0) - b_lo;
        writeln!(
            out,
            "@@ -{} +{} @@",
            format_range(a_lo, a_count),
            format_range(b_lo, b_count)
        )?;
        let (mut i, mut j) = (a_lo, b_lo);
        for op in ops.get(lo..hi).unwrap_or_default() {
            match op {
                Op::Equal => {
                    write_line(out, b' ', a.get(i).copied().unwrap_or_default())?;
                    i += 1;
                    j += 1;
                }
                Op::Delete => {
                    write_line(out, b'-', a.get(i).copied().unwrap_or_default())?;
                    i += 1;
                }
                Op::Insert => {
                    write_line(out, b'+', b.get(j).copied().unwrap_or_default())?;
                    j += 1;
                }
            }
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn render(old: &str, new: &str, context: usize) -> String {
        let a = split_lines(old.as_bytes());
        let b = split_lines(new.as_bytes());
        let ops = diff_lines(&a, &b);
        let mut out = Vec::new();
        write_unified(&mut out, b"o", b"n", &a, &b, &ops, context).unwrap();
        String::from_utf8(out).unwrap()
    }

    fn args(items: &[&str]) -> Vec<OsString> {
        items.iter().map(OsString::from).collect()
    }

    /// Plain O(N*M) LCS length, used only to check minimality in tests.
    fn lcs(a: &[&[u8]], b: &[&[u8]]) -> usize {
        let mut row = vec![0usize; b.len() + 1];
        for x in a {
            let mut prev = 0;
            for (j, y) in b.iter().enumerate() {
                let keep = row[j + 1];
                row[j + 1] = if x == y {
                    prev + 1
                } else {
                    row[j + 1].max(row[j])
                };
                prev = keep;
            }
        }
        row[b.len()]
    }

    #[test]
    fn empty_old_uses_zero_range() {
        assert_eq!(render("", "x\n", 3), "--- o\n+++ n\n@@ -0,0 +1 @@\n+x\n");
    }

    #[test]
    fn marker_follows_context_line() {
        assert_eq!(
            render("a\nz", "b\nz", 3),
            "--- o\n+++ n\n@@ -1,2 +1,2 @@\n-a\n+b\n z\n\\ No newline at end of file\n"
        );
    }

    #[test]
    fn gap_of_two_n_merges_and_more_splits() {
        let merged = render("1\n2\n3\n4\n", "x\n2\n3\ny\n", 1);
        assert_eq!(merged.matches("@@ -").count(), 1);
        let split = render("1\n2\n3\n4\n5\n", "x\n2\n3\n4\ny\n", 1);
        assert_eq!(split.matches("@@ -").count(), 2);
    }

    #[cfg(unix)]
    #[test]
    fn error_message_keeps_non_utf8_path_bytes() {
        use std::os::unix::ffi::OsStrExt;
        let path = std::ffi::OsStr::from_bytes(b"x\xff.txt").to_os_string();
        assert_eq!(
            CliError::CannotRead(path.clone()).message(),
            b"textdiff: x\xff.txt: cannot read file"
        );
        assert_eq!(
            CliError::InvalidUtf8 { path, line: 4 }.message(),
            b"textdiff: x\xff.txt: invalid UTF-8 on line 4"
        );
    }

    #[test]
    fn args_follow_precedence_rules() {
        assert!(matches!(
            parse_args(args(&["-U", "x", "a"])),
            Err(CliError::Usage)
        ));
        assert!(matches!(
            parse_args(args(&["a", "b", "-U"])),
            Err(CliError::Usage)
        ));
        assert!(matches!(
            parse_args(args(&["-Ux", "-U", "-1", "a", "b"])),
            Err(CliError::InvalidContext(v)) if v == "x"
        ));
        assert_eq!(
            parse_args(args(&["a", "-U9", "b", "-U", "0"]))
                .unwrap()
                .context,
            0
        );
        assert!(matches!(
            parse_args(args(&["-U1000001", "a", "b"])),
            Err(CliError::InvalidContext(_))
        ));
    }

    #[test]
    fn random_inputs_give_minimal_valid_scripts() {
        let pool: [&[u8]; 5] = [b"a\n", b"b\n", b"c\n", b"\n", b"a"];
        let mut seed: u64 = 0x2545_f491_4f6c_dd1d;
        let mut next = |n: usize| {
            seed ^= seed << 13;
            seed ^= seed >> 7;
            seed ^= seed << 17;
            (seed % n as u64) as usize
        };
        for _ in 0..2000 {
            let a: Vec<&[u8]> = (0..next(25)).map(|_| pool[next(4)]).collect();
            let b: Vec<&[u8]> = (0..next(25)).map(|_| pool[next(4)]).collect();
            let ops = diff_lines(&a, &b);
            let mut rebuilt: Vec<&[u8]> = Vec::new();
            let (mut i, mut j) = (0, 0);
            for op in &ops {
                match op {
                    Op::Equal => {
                        assert_eq!(a[i], b[j]);
                        rebuilt.push(b[j]);
                        i += 1;
                        j += 1;
                    }
                    Op::Delete => i += 1,
                    Op::Insert => {
                        rebuilt.push(b[j]);
                        j += 1;
                    }
                }
            }
            assert_eq!((i, j), (a.len(), b.len()));
            assert_eq!(rebuilt, b);
            let changes = ops.iter().filter(|op| **op != Op::Equal).count();
            assert_eq!(changes, a.len() + b.len() - 2 * lcs(&a, &b));
        }
    }
}
