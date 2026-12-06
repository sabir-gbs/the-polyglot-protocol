//! Grader-owned hidden acceptance tests for the `textdiff` binary.
//!
//! One `#[test]` runs every case, even after a failure, so the run can report
//! how many edge cases passed. It prints `HIDDEN_OK <nonce>` only when every
//! case passes, and `EDGE_CASES <passed>/<total> <nonce>` as its last line.
//! The nonce arrives on standard input (see `polyglot_guard`).

#[path = "polyglot_guard/polyglot_guard.rs"]
mod polyglot_guard;

use std::collections::HashSet;
use std::ffi::{OsStr, OsString};
use std::fs;
use std::io::Read;
use std::panic::{self, AssertUnwindSafe};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::thread;
use std::time::{Duration, Instant};

const RUN_TIMEOUT: Duration = Duration::from_secs(60);
const PERF_LIMIT: Duration = Duration::from_secs(10);
/// Debug-build limit for the whole 100,000-line run (about 16,000 changed
/// lines). The reference takes about 0.2 s here, and a plain linear-space
/// Myers search over all lines about 3.5 s. An O(N*M) search needs about
/// 10^10 steps, far over this limit, and a full O(N*M) table or an O(D^2)
/// Myers trace also breaks the memory limit below.
const LARGE_PERF_LIMIT: Duration = Duration::from_secs(30);
/// Debug-build limit for two 100,000-line files that have little in common
/// (every minimal diff has 181,000 removed plus added lines). The
/// reference and a submission that skips lines found in only one file both
/// take about 0.2 s here. A Myers search over all lines needs about D^2 / 2,
/// so over 10^10, steps and runs for minutes.
const DISJOINT_PERF_LIMIT: Duration = Duration::from_secs(10);
/// How long a run that has already broken its time limit may go on before it
/// is killed, so a slow submission does not stall the whole hidden run.
const DISJOINT_RUN_TIMEOUT: Duration = Duration::from_secs(20);
/// Address-space limit for the 100,000-line case, in KiB (512 MiB).
const MEMORY_LIMIT_KIB: u32 = 524_288;
const NO_NEWLINE: &[u8] = b"\\ No newline at end of file";

type CaseResult = Result<(), String>;

struct Case {
    name: &'static str,
    edge: bool,
    run: fn(&Path) -> CaseResult,
}

struct RunOutput {
    code: Option<i32>,
    stdout: Vec<u8>,
    stderr: Vec<u8>,
    elapsed: Duration,
}

// ---------------------------------------------------------------------------
// Process helpers
// ---------------------------------------------------------------------------

fn read_pipe<R: Read + Send + 'static>(pipe: Option<R>) -> thread::JoinHandle<Vec<u8>> {
    thread::spawn(move || {
        let mut buf = Vec::new();
        if let Some(mut reader) = pipe {
            let _ = reader.read_to_end(&mut buf);
        }
        buf
    })
}

fn run_in<S: AsRef<OsStr>>(dir: &Path, args: &[S]) -> Result<RunOutput, String> {
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_textdiff"));
    cmd.args(args);
    run_command(dir, cmd, RUN_TIMEOUT)
}

/// Runs textdiff with its address space limited to `MEMORY_LIMIT_KIB`.
/// A failed allocation then aborts the process, which fails the case.
fn run_memory_limited(dir: &Path, args: &[&str], timeout: Duration) -> Result<RunOutput, String> {
    let script = format!("ulimit -v {MEMORY_LIMIT_KIB} || exit 99; exec \"$0\" \"$@\"");
    let mut cmd = Command::new("/bin/sh");
    cmd.arg("-c")
        .arg(script)
        .arg(env!("CARGO_BIN_EXE_textdiff"))
        .args(args);
    let out = run_command(dir, cmd, timeout)?;
    if out.code == Some(99) {
        return Err("grader host could not set the memory limit".into());
    }
    Ok(out)
}

fn run_command(dir: &Path, mut cmd: Command, timeout: Duration) -> Result<RunOutput, String> {
    let start = Instant::now();
    let mut child = cmd
        .current_dir(dir)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("cannot start textdiff: {e}"))?;
    let out_handle = read_pipe(child.stdout.take());
    let err_handle = read_pipe(child.stderr.take());
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break status,
            Ok(None) => {
                if start.elapsed() > timeout {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(format!("timed out after {}s", timeout.as_secs()));
                }
                thread::sleep(Duration::from_millis(2));
            }
            Err(e) => return Err(format!("wait failed: {e}")),
        }
    };
    let elapsed = start.elapsed();
    let stdout = out_handle.join().unwrap_or_default();
    let stderr = err_handle.join().unwrap_or_default();
    Ok(RunOutput {
        code: status.code(),
        stdout,
        stderr,
        elapsed,
    })
}

fn write_pair(dir: &Path, old: &[u8], new: &[u8]) -> CaseResult {
    fs::write(dir.join("old.txt"), old).map_err(|e| format!("write old.txt: {e}"))?;
    fs::write(dir.join("new.txt"), new).map_err(|e| format!("write new.txt: {e}"))
}

fn show(bytes: &[u8]) -> String {
    let text = String::from_utf8_lossy(bytes);
    let mut shown: String = text.chars().take(400).collect();
    if text.chars().count() > 400 {
        shown.push_str("...");
    }
    format!("{shown:?}")
}

fn lines(items: &[&str]) -> String {
    items.iter().map(|s| format!("{s}\n")).collect()
}

fn numbered(count: usize) -> Vec<String> {
    (1..=count).map(|i| format!("l{i}")).collect()
}

fn join_lines(items: &[String]) -> String {
    items.iter().map(|s| format!("{s}\n")).collect()
}

/// Runs `textdiff <args> old.txt new.txt` and expects exit 1 with exact stdout.
fn expect_diff(dir: &Path, old: &[u8], new: &[u8], args: &[&str], expected: &[u8]) -> CaseResult {
    write_pair(dir, old, new)?;
    let mut all: Vec<&str> = args.to_vec();
    all.push("old.txt");
    all.push("new.txt");
    let out = run_in(dir, &all)?;
    if out.code != Some(1) {
        return Err(format!(
            "exit code {:?}, want 1; stderr {}",
            out.code,
            show(&out.stderr)
        ));
    }
    if !out.stderr.is_empty() {
        return Err(format!("stderr not empty: {}", show(&out.stderr)));
    }
    if out.stdout != expected {
        return Err(format!(
            "stdout mismatch\n  want {}\n  got  {}",
            show(expected),
            show(&out.stdout)
        ));
    }
    Ok(())
}

fn expect_identical(dir: &Path, old: &[u8], new: &[u8]) -> CaseResult {
    write_pair(dir, old, new)?;
    let out = run_in(dir, &["old.txt", "new.txt"])?;
    if out.code != Some(0) || !out.stdout.is_empty() || !out.stderr.is_empty() {
        return Err(format!(
            "want exit 0 and no output; got exit {:?}, stdout {}, stderr {}",
            out.code,
            show(&out.stdout),
            show(&out.stderr)
        ));
    }
    Ok(())
}

fn expect_error(dir: &Path, args: &[&str], message: &str) -> CaseResult {
    expect_error_bytes(dir, args, message.as_bytes())
}

fn expect_error_bytes<S: AsRef<OsStr> + std::fmt::Debug>(
    dir: &Path,
    args: &[S],
    message: &[u8],
) -> CaseResult {
    let out = run_in(dir, args)?;
    if out.code != Some(2) {
        return Err(format!("args {args:?}: exit code {:?}, want 2", out.code));
    }
    if !out.stdout.is_empty() {
        return Err(format!(
            "args {args:?}: stdout must be empty, got {}",
            show(&out.stdout)
        ));
    }
    let mut want = message.to_vec();
    want.push(b'\n');
    if out.stderr != want {
        return Err(format!(
            "args {args:?}: stderr \"{}\", want \"{}\"",
            out.stderr.escape_ascii(),
            want.escape_ascii()
        ));
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// Independent checker: rebuild the edit script from the output, then verify
// minimality and re-render it with the specified hunk rules.
// ---------------------------------------------------------------------------

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Op {
    Equal,
    Delete,
    Insert,
}

fn split_lines(data: &[u8]) -> Vec<&[u8]> {
    let mut out = Vec::new();
    let mut start = 0;
    for (i, &byte) in data.iter().enumerate() {
        if byte == b'\n' {
            out.push(&data[start..=i]);
            start = i + 1;
        }
    }
    if start < data.len() {
        out.push(&data[start..]);
    }
    out
}

/// Minimal number of removed plus added lines. Lines that occur in only one
/// file are always changes, so the search runs on the other lines only.
fn edit_distance(a: &[&[u8]], b: &[&[u8]]) -> usize {
    let in_a: HashSet<&[u8]> = a.iter().copied().collect();
    let in_b: HashSet<&[u8]> = b.iter().copied().collect();
    let a_kept: Vec<&[u8]> = a.iter().copied().filter(|l| in_b.contains(l)).collect();
    let b_kept: Vec<&[u8]> = b.iter().copied().filter(|l| in_a.contains(l)).collect();
    a.len() - a_kept.len() + b.len() - b_kept.len() + myers_distance(&a_kept, &b_kept)
}

fn myers_distance(a: &[&[u8]], b: &[&[u8]]) -> usize {
    let n = a.len() as isize;
    let m = b.len() as isize;
    let max = n + m;
    let off = max;
    let mut v = vec![0isize; (2 * max + 2) as usize];
    for d in 0..=max {
        let mut k = -d;
        while k <= d {
            let mut x =
                if k == -d || (k != d && v[(k - 1 + off) as usize] < v[(k + 1 + off) as usize]) {
                    v[(k + 1 + off) as usize]
                } else {
                    v[(k - 1 + off) as usize] + 1
                };
            let mut y = x - k;
            while x < n && y < m && a[x as usize] == b[y as usize] {
                x += 1;
                y += 1;
            }
            v[(k + off) as usize] = x;
            if x >= n && y >= m {
                return d as usize;
            }
            k += 2;
        }
    }
    max as usize
}

fn parse_range(text: &str) -> Option<(usize, usize)> {
    match text.split_once(',') {
        Some((start, count)) => {
            if count == "1" || start.is_empty() {
                return None;
            }
            Some((start.parse().ok()?, count.parse().ok()?))
        }
        None => Some((text.parse().ok()?, 1)),
    }
}

fn parse_header(row: &[u8]) -> Option<(usize, usize, usize, usize)> {
    let text = std::str::from_utf8(row).ok()?;
    let inner = text.strip_prefix("@@ -")?.strip_suffix(" @@")?;
    let (old, new) = inner.split_once(" +")?;
    let (os, oc) = parse_range(old)?;
    let (ns, nc) = parse_range(new)?;
    Some((os, oc, ns, nc))
}

fn hunk_start(start: usize, count: usize) -> Option<usize> {
    if count == 0 {
        Some(start)
    } else {
        start.checked_sub(1)
    }
}

fn line_text(line: &[u8]) -> (&[u8], bool) {
    match line.strip_suffix(b"\n") {
        Some(text) => (text, true),
        None => (line, false),
    }
}

fn reconstruct(out: &[u8], a: &[&[u8]], b: &[&[u8]]) -> Result<Vec<Op>, String> {
    let body = out
        .strip_suffix(b"\n")
        .ok_or("output does not end with LF")?;
    let rows: Vec<&[u8]> = body.split(|&c| c == b'\n').collect();
    if rows.len() < 3 || rows[0] != b"--- old.txt" || rows[1] != b"+++ new.txt" {
        return Err("missing or wrong ---/+++ header lines".into());
    }
    let (mut ai, mut bi, mut i) = (0usize, 0usize, 2usize);
    let mut ops = Vec::new();
    while i < rows.len() {
        let (os, oc, ns, nc) =
            parse_header(rows[i]).ok_or_else(|| format!("bad hunk header {}", show(rows[i])))?;
        let a_at = hunk_start(os, oc).ok_or("hunk start 0 with non-zero count")?;
        let b_at = hunk_start(ns, nc).ok_or("hunk start 0 with non-zero count")?;
        if a_at < ai || b_at < bi || a_at - ai != b_at - bi {
            return Err(format!("hunk header {} out of place", show(rows[i])));
        }
        for _ in 0..(a_at - ai) {
            if a.get(ai) != b.get(bi) || ai >= a.len() {
                return Err(format!("lines skipped before {} differ", show(rows[i])));
            }
            ops.push(Op::Equal);
            ai += 1;
            bi += 1;
        }
        i += 1;
        let (mut seen_old, mut seen_new) = (0usize, 0usize);
        while i < rows.len() && !rows[i].starts_with(b"@@") {
            let row = rows[i];
            let marker = rows.get(i + 1) == Some(&NO_NEWLINE);
            let (tag, text) = row.split_first().ok_or("empty hunk line")?;
            let mut line = text.to_vec();
            if !marker {
                line.push(b'\n');
            }
            let line = line.as_slice();
            match tag {
                b' ' => {
                    if a.get(ai) != Some(&line) || b.get(bi) != Some(&line) {
                        return Err(format!(
                            "context line {} does not match both files",
                            show(row)
                        ));
                    }
                    ops.push(Op::Equal);
                    ai += 1;
                    bi += 1;
                    seen_old += 1;
                    seen_new += 1;
                }
                b'-' => {
                    if a.get(ai) != Some(&line) {
                        return Err(format!(
                            "removed line {} does not match old file",
                            show(row)
                        ));
                    }
                    ops.push(Op::Delete);
                    ai += 1;
                    seen_old += 1;
                }
                b'+' => {
                    if b.get(bi) != Some(&line) {
                        return Err(format!("added line {} does not match new file", show(row)));
                    }
                    ops.push(Op::Insert);
                    bi += 1;
                    seen_new += 1;
                }
                _ => return Err(format!("unexpected hunk line {}", show(row))),
            }
            i += if marker { 2 } else { 1 };
        }
        if seen_old != oc || seen_new != nc {
            return Err(format!(
                "hunk counts {oc},{nc} do not match body {seen_old},{seen_new}"
            ));
        }
    }
    if a.len() - ai != b.len().saturating_sub(bi) || a[ai..] != b[bi..] {
        return Err("lines after the last hunk differ".into());
    }
    ops.extend(std::iter::repeat_n(Op::Equal, a.len() - ai));
    Ok(ops)
}

fn format_range(index: usize, count: usize) -> String {
    match count {
        0 => format!("{index},0"),
        1 => format!("{}", index + 1),
        _ => format!("{},{count}", index + 1),
    }
}

fn push_line(out: &mut Vec<u8>, tag: u8, line: &[u8]) {
    let (text, has_newline) = line_text(line);
    out.push(tag);
    out.extend_from_slice(text);
    out.push(b'\n');
    if !has_newline {
        out.extend_from_slice(NO_NEWLINE);
        out.push(b'\n');
    }
}

fn render(ops: &[Op], a: &[&[u8]], b: &[&[u8]], context: usize) -> Vec<u8> {
    // Normalise each change run to removals first, then additions.
    let mut ops = ops.to_vec();
    let mut i = 0;
    while i < ops.len() {
        if ops[i] == Op::Equal {
            i += 1;
            continue;
        }
        let start = i;
        while i < ops.len() && ops[i] != Op::Equal {
            i += 1;
        }
        ops[start..i].sort_by_key(|op| *op != Op::Delete);
    }
    let mut runs: Vec<(usize, usize)> = Vec::new();
    let mut i = 0;
    while i < ops.len() {
        if ops[i] == Op::Equal {
            i += 1;
            continue;
        }
        let start = i;
        while i < ops.len() && ops[i] != Op::Equal {
            i += 1;
        }
        match runs.last_mut() {
            Some(last) if start - last.1 <= 2 * context => last.1 = i,
            _ => runs.push((start, i)),
        }
    }
    let mut a_at = vec![0usize; ops.len() + 1];
    let mut b_at = vec![0usize; ops.len() + 1];
    for (k, op) in ops.iter().enumerate() {
        a_at[k + 1] = a_at[k] + usize::from(*op != Op::Insert);
        b_at[k + 1] = b_at[k] + usize::from(*op != Op::Delete);
    }
    let mut out = b"--- old.txt\n+++ new.txt\n".to_vec();
    for (first, last) in runs {
        let lo = first.saturating_sub(context);
        let hi = (last + context).min(ops.len());
        let old_count = a_at[hi] - a_at[lo];
        let new_count = b_at[hi] - b_at[lo];
        out.extend_from_slice(
            format!(
                "@@ -{} +{} @@\n",
                format_range(a_at[lo], old_count),
                format_range(b_at[lo], new_count)
            )
            .as_bytes(),
        );
        for k in lo..hi {
            match ops[k] {
                Op::Equal => push_line(&mut out, b' ', a[a_at[k]]),
                Op::Delete => push_line(&mut out, b'-', a[a_at[k]]),
                Op::Insert => push_line(&mut out, b'+', b[b_at[k]]),
            }
        }
    }
    out
}

/// Checks that `stdout` is a valid, minimal, correctly formatted diff of
/// `old` against `new` with `context` lines of context.
fn check_valid_diff(old: &[u8], new: &[u8], context: usize, stdout: &[u8]) -> CaseResult {
    let a = split_lines(old);
    let b = split_lines(new);
    let ops = reconstruct(stdout, &a, &b)?;
    let changes = ops.iter().filter(|op| **op != Op::Equal).count();
    let best = edit_distance(&a, &b);
    if changes != best {
        return Err(format!(
            "diff is not minimal: {changes} changed lines, minimum is {best}"
        ));
    }
    let want = render(&ops, &a, &b, context);
    if want != stdout {
        return Err(format!(
            "hunk layout wrong for -U {context}\n  want {}\n  got  {}",
            show(&want),
            show(stdout)
        ));
    }
    Ok(())
}

fn run_and_check(dir: &Path, old: &[u8], new: &[u8], context: usize) -> Result<Duration, String> {
    write_pair(dir, old, new)?;
    let ctx = context.to_string();
    let out = run_in(dir, &["-U", &ctx, "old.txt", "new.txt"])?;
    if !out.stderr.is_empty() {
        return Err(format!("stderr not empty: {}", show(&out.stderr)));
    }
    if old == new {
        if out.code != Some(0) || !out.stdout.is_empty() {
            return Err(format!(
                "identical input: exit {:?}, stdout {}",
                out.code,
                show(&out.stdout)
            ));
        }
        return Ok(out.elapsed);
    }
    if out.code != Some(1) {
        return Err(format!("exit code {:?}, want 1", out.code));
    }
    check_valid_diff(old, new, context, &out.stdout)?;
    Ok(out.elapsed)
}

struct Rng(u64);

impl Rng {
    fn next(&mut self) -> u64 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        self.0
    }

    fn below(&mut self, n: usize) -> usize {
        (self.next() % n as u64) as usize
    }
}

// ---------------------------------------------------------------------------
// Core cases
// ---------------------------------------------------------------------------

fn core_single_replacement(dir: &Path) -> CaseResult {
    let old = join_lines(&numbered(10));
    let new = old.replace("l5\n", "X\n");
    let want = lines(&[
        "--- old.txt",
        "+++ new.txt",
        "@@ -2,7 +2,7 @@",
        " l2",
        " l3",
        " l4",
        "-l5",
        "+X",
        " l6",
        " l7",
        " l8",
    ]);
    expect_diff(dir, old.as_bytes(), new.as_bytes(), &[], want.as_bytes())
}

fn core_two_separate_hunks(dir: &Path) -> CaseResult {
    let old = join_lines(&numbered(30));
    let new = old.replace("l5\n", "X5\n").replace("l25\n", "X25\n");
    let want = lines(&[
        "--- old.txt",
        "+++ new.txt",
        "@@ -2,7 +2,7 @@",
        " l2",
        " l3",
        " l4",
        "-l5",
        "+X5",
        " l6",
        " l7",
        " l8",
        "@@ -22,7 +22,7 @@",
        " l22",
        " l23",
        " l24",
        "-l25",
        "+X25",
        " l26",
        " l27",
        " l28",
    ]);
    expect_diff(dir, old.as_bytes(), new.as_bytes(), &[], want.as_bytes())
}

fn core_pure_insertion(dir: &Path) -> CaseResult {
    let old = join_lines(&numbered(8));
    let new = old.replace("l4\n", "l4\nnew1\nnew2\n");
    let want = lines(&[
        "--- old.txt",
        "+++ new.txt",
        "@@ -2,6 +2,8 @@",
        " l2",
        " l3",
        " l4",
        "+new1",
        "+new2",
        " l5",
        " l6",
        " l7",
    ]);
    expect_diff(dir, old.as_bytes(), new.as_bytes(), &[], want.as_bytes())
}

fn core_pure_deletion(dir: &Path) -> CaseResult {
    let old = join_lines(&numbered(8));
    let new = old.replace("l4\nl5\n", "");
    let want = lines(&[
        "--- old.txt",
        "+++ new.txt",
        "@@ -1,8 +1,6 @@",
        " l1",
        " l2",
        " l3",
        "-l4",
        "-l5",
        " l6",
        " l7",
        " l8",
    ]);
    expect_diff(dir, old.as_bytes(), new.as_bytes(), &[], want.as_bytes())
}

fn core_prompt_example(dir: &Path) -> CaseResult {
    let want = lines(&[
        "--- old.txt",
        "+++ new.txt",
        "@@ -1,4 +1,5 @@",
        " a",
        "-b",
        "+B",
        " c",
        " d",
        "+e",
    ]);
    expect_diff(
        dir,
        b"a\nb\nc\nd\n",
        b"a\nB\nc\nd\ne\n",
        &["-U", "1"],
        want.as_bytes(),
    )
}

fn core_unicode_lines(dir: &Path) -> CaseResult {
    let want = lines(&[
        "--- old.txt",
        "+++ new.txt",
        "@@ -1,3 +1,3 @@",
        " héllo",
        "-日本語",
        "+日本",
        " ✓ done",
    ]);
    expect_diff(
        dir,
        "héllo\n日本語\n✓ done\n".as_bytes(),
        "héllo\n日本\n✓ done\n".as_bytes(),
        &[],
        want.as_bytes(),
    )
}

fn core_option_forms(dir: &Path) -> CaseResult {
    let old = join_lines(&numbered(12));
    let new = old.replace("l6\n", "six\n");
    write_pair(dir, old.as_bytes(), new.as_bytes())?;
    let want = lines(&[
        "--- old.txt",
        "+++ new.txt",
        "@@ -5,3 +5,3 @@",
        " l5",
        "-l6",
        "+six",
        " l7",
    ]);
    let forms: [&[&str]; 5] = [
        &["-U", "1", "old.txt", "new.txt"],
        &["-U1", "old.txt", "new.txt"],
        &["old.txt", "new.txt", "-U", "1"],
        &["-U", "9", "old.txt", "-U1", "new.txt"],
        &["-U", "001", "old.txt", "new.txt"],
    ];
    for args in forms {
        let out = run_in(dir, args)?;
        if out.code != Some(1) || out.stdout != want.as_bytes() {
            return Err(format!(
                "args {args:?}: exit {:?}, stdout {}",
                out.code,
                show(&out.stdout)
            ));
        }
    }
    Ok(())
}

fn core_usage_errors(dir: &Path) -> CaseResult {
    write_pair(dir, b"a\n", b"b\n")?;
    let usage = "usage: textdiff [-U N] OLD NEW";
    let cases: [&[&str]; 8] = [
        &[],
        &["old.txt"],
        &["old.txt", "new.txt", "new.txt"],
        &["-x", "old.txt", "new.txt"],
        &["-", "new.txt"],
        &["--", "old.txt", "new.txt"],
        &["old.txt", "new.txt", "-U"],
        &["-U", "abc", "old.txt"],
    ];
    for args in cases {
        expect_error(dir, args, usage)?;
    }
    Ok(())
}

fn core_invalid_context(dir: &Path) -> CaseResult {
    write_pair(dir, b"a\n", b"b\n")?;
    let cases: [(&[&str], &str); 6] = [
        (&["-U", "abc", "old.txt", "new.txt"], "abc"),
        (&["-U", "-1", "old.txt", "new.txt"], "-1"),
        (&["-U1000001", "old.txt", "new.txt"], "1000001"),
        (&["-U", "", "old.txt", "new.txt"], ""),
        (&["-U", "+3", "old.txt", "new.txt"], "+3"),
        (&["-U", "x1", "-U", "y2", "old.txt", "new.txt"], "x1"),
    ];
    for (args, value) in cases {
        expect_error(
            dir,
            args,
            &format!("textdiff: invalid context length: {value}"),
        )?;
    }
    let out = run_in(dir, &["-U", "1000000", "old.txt", "new.txt"])?;
    if out.code != Some(1) || out.stdout != b"--- old.txt\n+++ new.txt\n@@ -1 +1 @@\n-a\n+b\n" {
        return Err(format!(
            "-U 1000000 must be accepted; got exit {:?}",
            out.code
        ));
    }
    Ok(())
}

fn core_unreadable_files(dir: &Path) -> CaseResult {
    write_pair(dir, b"a\n", b"b\n")?;
    fs::create_dir_all(dir.join("subdir")).map_err(|e| e.to_string())?;
    expect_error(
        dir,
        &["missing.txt", "new.txt"],
        "textdiff: missing.txt: cannot read file",
    )?;
    expect_error(
        dir,
        &["old.txt", "nope/x.txt"],
        "textdiff: nope/x.txt: cannot read file",
    )?;
    expect_error(
        dir,
        &["old.txt", "subdir"],
        "textdiff: subdir: cannot read file",
    )?;
    expect_error(
        dir,
        &["missing.txt", "gone.txt"],
        "textdiff: missing.txt: cannot read file",
    )
}

fn core_random_minimal_diffs(dir: &Path) -> CaseResult {
    let alphabet: [&[u8]; 6] = [b"a\n", b"b\n", b"c\n", b"}\n", b"\n", b"a\r\n"];
    let mut rng = Rng(0x9e37_79b9_7f4a_7c15);
    for round in 0..48 {
        let len = rng.below(40);
        let old_lines: Vec<&[u8]> = (0..len)
            .map(|_| alphabet[rng.below(alphabet.len())])
            .collect();
        let mut new_lines: Vec<&[u8]> = Vec::new();
        for line in &old_lines {
            match rng.below(10) {
                0 => {}
                1 => new_lines.push(alphabet[rng.below(alphabet.len())]),
                2 => {
                    new_lines.push(alphabet[rng.below(alphabet.len())]);
                    new_lines.push(line);
                }
                _ => new_lines.push(line),
            }
        }
        if rng.below(3) == 0 {
            new_lines.push(alphabet[rng.below(alphabet.len())]);
        }
        let mut old = old_lines.concat();
        let mut new = new_lines.concat();
        if round % 5 == 1 && old.ends_with(b"\n") {
            old.pop();
        }
        if round % 7 == 2 && new.ends_with(b"\n") {
            new.pop();
        }
        let context = round % 4;
        run_and_check(dir, &old, &new, context).map_err(|e| format!("round {round}: {e}"))?;
    }
    Ok(())
}

fn core_large_files_performance(dir: &Path) -> CaseResult {
    let mut rng = Rng(0x1234_5678_9abc_def1);
    let mut old_lines: Vec<String> = Vec::with_capacity(20_000);
    for i in 0..20_000 {
        if i % 9 == 8 {
            old_lines.push("}".to_string());
        } else {
            old_lines.push(format!(
                "let v{i} = compute({}, {});",
                rng.below(1000),
                i % 17
            ));
        }
    }
    let mut new_lines = old_lines.clone();
    // Edits near both ends defeat simple prefix/suffix trimming.
    let mut spots: Vec<usize> = vec![3, 19_990];
    for _ in 0..80 {
        spots.push(rng.below(19_900) + 50);
    }
    spots.sort_unstable();
    spots.dedup();
    for (n, spot) in spots.iter().rev().enumerate() {
        match n % 3 {
            0 => new_lines[*spot] = format!("changed line {n}"),
            1 => {
                new_lines.remove(*spot);
            }
            _ => new_lines.insert(*spot, format!("inserted line {n}")),
        }
    }
    let old = join_lines(&old_lines);
    let new = join_lines(&new_lines);
    let elapsed = run_and_check(dir, old.as_bytes(), new.as_bytes(), 3)?;
    if elapsed > PERF_LIMIT {
        return Err(format!(
            "20,000-line diff took {:.2}s, limit {}s",
            elapsed.as_secs_f64(),
            PERF_LIMIT.as_secs()
        ));
    }
    Ok(())
}

fn core_large_edit_distance_bounded_memory(dir: &Path) -> CaseResult {
    // 100,000 lines with about 12,000 scattered edits: the minimal diff has
    // about 16,000 removed plus added lines. Built in one pass so the test
    // itself stays fast.
    let mut rng = Rng(0x5eed_d1ff_0bad_cafe);
    let total = 100_000;
    let (mut old_lines, mut new_lines) = (Vec::new(), Vec::new());
    for i in 0..total {
        let line = if i % 9 == 8 {
            "}".to_string()
        } else {
            format!("let v{i} = compute({}, {});", rng.below(1000), i % 17)
        };
        let action = if i == 3 || i == total - 10 {
            0
        } else {
            rng.below(25)
        };
        match action {
            0 => new_lines.push(format!("changed line {i}")),
            1 => {}
            2 => {
                new_lines.push(format!("inserted line {i}"));
                new_lines.push(line.clone());
            }
            _ => new_lines.push(line.clone()),
        }
        old_lines.push(line);
    }
    let old = join_lines(&old_lines);
    let new = join_lines(&new_lines);
    write_pair(dir, old.as_bytes(), new.as_bytes())?;
    let out = run_memory_limited(dir, &["old.txt", "new.txt"], RUN_TIMEOUT)?;
    if out.code != Some(1) {
        return Err(format!(
            "exit code {:?}, want 1 (memory limit {} MiB); stderr {}",
            out.code,
            MEMORY_LIMIT_KIB / 1024,
            show(&out.stderr)
        ));
    }
    if !out.stderr.is_empty() {
        return Err(format!("stderr not empty: {}", show(&out.stderr)));
    }
    if out.elapsed > LARGE_PERF_LIMIT {
        return Err(format!(
            "100,000-line diff took {:.2}s, limit {}s",
            out.elapsed.as_secs_f64(),
            LARGE_PERF_LIMIT.as_secs()
        ));
    }
    check_valid_diff(old.as_bytes(), new.as_bytes(), 3, &out.stdout)
}

// ---------------------------------------------------------------------------
// Edge cases
// ---------------------------------------------------------------------------

fn edge_identical_files(dir: &Path) -> CaseResult {
    expect_identical(dir, b"alpha\nbeta\ngamma\n", b"alpha\nbeta\ngamma\n")
}

fn edge_identical_empty_files(dir: &Path) -> CaseResult {
    expect_identical(dir, b"", b"")
}

fn edge_identical_without_final_newline(dir: &Path) -> CaseResult {
    expect_identical(dir, b"a\r\nb\nlast", b"a\r\nb\nlast")
}

fn edge_empty_old_file(dir: &Path) -> CaseResult {
    let want = lines(&["--- old.txt", "+++ new.txt", "@@ -0,0 +1,2 @@", "+x", "+y"]);
    expect_diff(dir, b"", b"x\ny\n", &[], want.as_bytes())
}

fn edge_empty_new_file(dir: &Path) -> CaseResult {
    let want = lines(&["--- old.txt", "+++ new.txt", "@@ -1 +0,0 @@", "-x"]);
    expect_diff(dir, b"x\n", b"", &[], want.as_bytes())
}

fn edge_single_empty_line_vs_empty(dir: &Path) -> CaseResult {
    let want = lines(&["--- old.txt", "+++ new.txt", "@@ -1 +0,0 @@", "-"]);
    expect_diff(dir, b"\n", b"", &[], want.as_bytes())
}

fn edge_no_newline_old_only(dir: &Path) -> CaseResult {
    let want = lines(&[
        "--- old.txt",
        "+++ new.txt",
        "@@ -1,2 +1,2 @@",
        " a",
        "-b",
        "\\ No newline at end of file",
        "+b",
    ]);
    expect_diff(dir, b"a\nb", b"a\nb\n", &[], want.as_bytes())
}

fn edge_no_newline_new_only(dir: &Path) -> CaseResult {
    let want = lines(&[
        "--- old.txt",
        "+++ new.txt",
        "@@ -1,2 +1,2 @@",
        " a",
        "-b",
        "+b",
        "\\ No newline at end of file",
    ]);
    expect_diff(dir, b"a\nb\n", b"a\nb", &[], want.as_bytes())
}

fn edge_no_newline_on_context_line(dir: &Path) -> CaseResult {
    let want = lines(&[
        "--- old.txt",
        "+++ new.txt",
        "@@ -1,3 +1,3 @@",
        "-a",
        "+A",
        " b",
        " z",
        "\\ No newline at end of file",
    ]);
    expect_diff(dir, b"a\nb\nz", b"A\nb\nz", &[], want.as_bytes())
}

fn edge_no_newline_both_changed(dir: &Path) -> CaseResult {
    let want = lines(&[
        "--- old.txt",
        "+++ new.txt",
        "@@ -1,2 +1,2 @@",
        " a",
        "-x",
        "\\ No newline at end of file",
        "+y",
        "\\ No newline at end of file",
    ]);
    expect_diff(dir, b"a\nx", b"a\ny", &[], want.as_bytes())
}

fn edge_crlf_vs_lf(dir: &Path) -> CaseResult {
    let want = b"--- old.txt\n+++ new.txt\n@@ -1,2 +1,2 @@\n-one\r\n-two\r\n+one\n+two\n";
    expect_diff(dir, b"one\r\ntwo\r\n", b"one\ntwo\n", &[], want)
}

fn edge_crlf_preserved_in_context(dir: &Path) -> CaseResult {
    let want = b"--- old.txt\n+++ new.txt\n@@ -1,3 +1,3 @@\n a\r\n-b\r\n+B\r\n c\r\n";
    expect_diff(dir, b"a\r\nb\r\nc\r\n", b"a\r\nB\r\nc\r\n", &[], want)
}

fn edge_zero_context_replacement(dir: &Path) -> CaseResult {
    let old = join_lines(&numbered(5));
    let new = old.replace("l3\n", "X\n");
    let want = lines(&["--- old.txt", "+++ new.txt", "@@ -3 +3 @@", "-l3", "+X"]);
    expect_diff(
        dir,
        old.as_bytes(),
        new.as_bytes(),
        &["-U", "0"],
        want.as_bytes(),
    )
}

fn edge_zero_context_empty_ranges(dir: &Path) -> CaseResult {
    let old = join_lines(&numbered(6));
    let new = old.replace("l2\n", "l2\nn1\n").replace("l5\n", "");
    let want = lines(&[
        "--- old.txt",
        "+++ new.txt",
        "@@ -2,0 +3 @@",
        "+n1",
        "@@ -5 +5,0 @@",
        "-l5",
    ]);
    expect_diff(
        dir,
        old.as_bytes(),
        new.as_bytes(),
        &["-U", "0"],
        want.as_bytes(),
    )
}

fn edge_zero_context_one_line_apart(dir: &Path) -> CaseResult {
    let old = join_lines(&numbered(5));
    let new = old.replace("l2\n", "X2\n").replace("l4\n", "X4\n");
    let want = lines(&[
        "--- old.txt",
        "+++ new.txt",
        "@@ -2 +2 @@",
        "-l2",
        "+X2",
        "@@ -4 +4 @@",
        "-l4",
        "+X4",
    ]);
    expect_diff(
        dir,
        old.as_bytes(),
        new.as_bytes(),
        &["-U0"],
        want.as_bytes(),
    )
}

fn edge_merge_when_gap_is_2n(dir: &Path) -> CaseResult {
    let old = join_lines(&numbered(12));
    let new = old.replace("l3\n", "X3\n").replace("l8\n", "X8\n");
    let want = lines(&[
        "--- old.txt",
        "+++ new.txt",
        "@@ -1,10 +1,10 @@",
        " l1",
        " l2",
        "-l3",
        "+X3",
        " l4",
        " l5",
        " l6",
        " l7",
        "-l8",
        "+X8",
        " l9",
        " l10",
    ]);
    expect_diff(
        dir,
        old.as_bytes(),
        new.as_bytes(),
        &["-U", "2"],
        want.as_bytes(),
    )
}

fn edge_split_when_gap_exceeds_2n(dir: &Path) -> CaseResult {
    let old = join_lines(&numbered(12));
    let new = old.replace("l3\n", "X3\n").replace("l9\n", "X9\n");
    let want = lines(&[
        "--- old.txt",
        "+++ new.txt",
        "@@ -1,5 +1,5 @@",
        " l1",
        " l2",
        "-l3",
        "+X3",
        " l4",
        " l5",
        "@@ -7,5 +7,5 @@",
        " l7",
        " l8",
        "-l9",
        "+X9",
        " l10",
        " l11",
    ]);
    expect_diff(
        dir,
        old.as_bytes(),
        new.as_bytes(),
        &["-U", "2"],
        want.as_bytes(),
    )
}

fn edge_merge_default_context(dir: &Path) -> CaseResult {
    let old = join_lines(&numbered(20));
    let new = old.replace("l5\n", "X5\n").replace("l12\n", "X12\n");
    let mut want_rows: Vec<String> = [
        "--- old.txt",
        "+++ new.txt",
        "@@ -2,14 +2,14 @@",
        " l2",
        " l3",
        " l4",
        "-l5",
        "+X5",
    ]
    .iter()
    .map(|s| s.to_string())
    .collect();
    for i in 6..=11 {
        want_rows.push(format!(" l{i}"));
    }
    for row in ["-l12", "+X12", " l13", " l14", " l15"] {
        want_rows.push(row.to_string());
    }
    let want = join_lines(&want_rows);
    expect_diff(dir, old.as_bytes(), new.as_bytes(), &[], want.as_bytes())
}

fn edge_changes_at_both_file_ends(dir: &Path) -> CaseResult {
    let old = join_lines(&numbered(6));
    let new = old.replace("l1\n", "X1\n").replace("l6\n", "X6\n");
    let want = lines(&[
        "--- old.txt",
        "+++ new.txt",
        "@@ -1,2 +1,2 @@",
        "-l1",
        "+X1",
        " l2",
        "@@ -5,2 +5,2 @@",
        " l5",
        "-l6",
        "+X6",
    ]);
    expect_diff(
        dir,
        old.as_bytes(),
        new.as_bytes(),
        &["-U", "1"],
        want.as_bytes(),
    )
}

fn edge_context_larger_than_file(dir: &Path) -> CaseResult {
    let old = join_lines(&numbered(5));
    let new = old.replace("l3\n", "X3\n");
    let want = lines(&[
        "--- old.txt",
        "+++ new.txt",
        "@@ -1,5 +1,5 @@",
        " l1",
        " l2",
        "-l3",
        "+X3",
        " l4",
        " l5",
    ]);
    expect_diff(
        dir,
        old.as_bytes(),
        new.as_bytes(),
        &["-U", "100"],
        want.as_bytes(),
    )
}

fn edge_invalid_utf8_new_file(dir: &Path) -> CaseResult {
    write_pair(dir, b"ok\nfine\n", b"ok\nbad \xff byte\nmore\n")?;
    expect_error(
        dir,
        &["old.txt", "new.txt"],
        "textdiff: new.txt: invalid UTF-8 on line 2",
    )
}

fn edge_invalid_utf8_old_last_line(dir: &Path) -> CaseResult {
    write_pair(dir, b"a\nb\nc\xc3", b"\xfe\n")?;
    expect_error(
        dir,
        &["old.txt", "new.txt"],
        "textdiff: old.txt: invalid UTF-8 on line 3",
    )?;
    expect_error(
        dir,
        &["old.txt", "missing.txt"],
        "textdiff: old.txt: invalid UTF-8 on line 3",
    )
}

fn edge_invalid_utf8_identical_files(dir: &Path) -> CaseResult {
    write_pair(dir, b"x\n\xe2\x82\n", b"x\n\xe2\x82\n")?;
    expect_error(
        dir,
        &["old.txt", "new.txt"],
        "textdiff: old.txt: invalid UTF-8 on line 2",
    )
}

fn edge_very_long_lines(dir: &Path) -> CaseResult {
    let long = "a".repeat(3 * 1024 * 1024);
    let old = format!("short\n{long}x\ntail\n");
    let new = format!("short\n{long}y\ntail\n");
    let want =
        format!("--- old.txt\n+++ new.txt\n@@ -1,3 +1,3 @@\n short\n-{long}x\n+{long}y\n tail\n");
    expect_diff(dir, old.as_bytes(), new.as_bytes(), &[], want.as_bytes())?;
    // Many long identical lines around one change must stay fast and exact.
    let block: Vec<String> = (0..40)
        .map(|i| format!("{i:04}{}", "b".repeat(64 * 1024)))
        .collect();
    let old = join_lines(&block);
    let mut changed = block.clone();
    changed[20] = format!("{}!", changed[20]);
    let new = join_lines(&changed);
    run_and_check(dir, old.as_bytes(), new.as_bytes(), 2).map(|_| ())
}

fn edge_mostly_different_large_files(dir: &Path) -> CaseResult {
    // Two unrelated 100,000-line files that share only `}` lines and a few
    // section headers: about 9.6% of the lines of each file also occur in
    // the other one, so every minimal diff has 181,000 changed lines.
    let mut rng = Rng(0x0dd5_eed5_1dea_f00d);
    let total = 100_000;
    let (mut old_lines, mut new_lines) = (Vec::new(), Vec::new());
    for i in 0..total {
        old_lines.push(if i % 200 == 0 {
            format!("fn section_{}() {{", i / 200)
        } else if i % 11 == 10 {
            "}".to_string()
        } else {
            format!("let a{i} = compute({}, {});", rng.below(1000), i % 17)
        });
        new_lines.push(if i % 200 == 7 {
            format!("fn section_{}() {{", i / 200)
        } else if i % 11 == 5 {
            "}".to_string()
        } else {
            format!("const B{i}: u32 = {};", rng.below(100_000))
        });
    }
    let old = join_lines(&old_lines);
    let new = join_lines(&new_lines);
    write_pair(dir, old.as_bytes(), new.as_bytes())?;
    let out = run_memory_limited(dir, &["old.txt", "new.txt"], DISJOINT_RUN_TIMEOUT)?;
    if out.code != Some(1) {
        return Err(format!(
            "exit code {:?}, want 1 (memory limit {} MiB); stderr {}",
            out.code,
            MEMORY_LIMIT_KIB / 1024,
            show(&out.stderr)
        ));
    }
    if !out.stderr.is_empty() {
        return Err(format!("stderr not empty: {}", show(&out.stderr)));
    }
    if out.elapsed > DISJOINT_PERF_LIMIT {
        return Err(format!(
            "100,000-line diff of mostly different files took {:.2}s, limit {}s",
            out.elapsed.as_secs_f64(),
            DISJOINT_PERF_LIMIT.as_secs()
        ));
    }
    check_valid_diff(old.as_bytes(), new.as_bytes(), 3, &out.stdout)
}

#[cfg(unix)]
fn os_path(bytes: &[u8]) -> OsString {
    use std::os::unix::ffi::OsStrExt;
    OsStr::from_bytes(bytes).to_os_string()
}

#[cfg(unix)]
fn edge_non_utf8_path_in_error(dir: &Path) -> CaseResult {
    write_pair(dir, b"a\n", b"b\n")?;
    let missing = os_path(b"gone-\xff\xfe.txt");
    expect_error_bytes(
        dir,
        &[missing.clone(), OsString::from("new.txt")],
        b"textdiff: gone-\xff\xfe.txt: cannot read file",
    )?;
    expect_error_bytes(
        dir,
        &[OsString::from("old.txt"), missing],
        b"textdiff: gone-\xff\xfe.txt: cannot read file",
    )
}

#[cfg(not(unix))]
fn edge_non_utf8_path_in_error(_dir: &Path) -> CaseResult {
    Ok(())
}

#[cfg(unix)]
fn edge_non_utf8_path_in_header(dir: &Path) -> CaseResult {
    let old_name = os_path(b"old-\xe9.txt");
    let new_name = os_path(b"new-\xff.txt");
    fs::write(dir.join(&old_name), b"same\na\n").map_err(|e| format!("write: {e}"))?;
    fs::write(dir.join(&new_name), b"same\nb\n").map_err(|e| format!("write: {e}"))?;
    let out = run_in(dir, &[old_name, new_name])?;
    let want: &[u8] = b"--- old-\xe9.txt\n+++ new-\xff.txt\n@@ -1,2 +1,2 @@\n same\n-a\n+b\n";
    if out.code != Some(1) || out.stdout != want || !out.stderr.is_empty() {
        return Err(format!(
            "exit {:?}, stdout \"{}\", stderr {}; want stdout \"{}\"",
            out.code,
            out.stdout.escape_ascii(),
            show(&out.stderr),
            want.escape_ascii()
        ));
    }
    Ok(())
}

#[cfg(not(unix))]
fn edge_non_utf8_path_in_header(_dir: &Path) -> CaseResult {
    Ok(())
}

const CASES: &[Case] = &[
    Case {
        name: "core_single_replacement",
        edge: false,
        run: core_single_replacement,
    },
    Case {
        name: "core_two_separate_hunks",
        edge: false,
        run: core_two_separate_hunks,
    },
    Case {
        name: "core_pure_insertion",
        edge: false,
        run: core_pure_insertion,
    },
    Case {
        name: "core_pure_deletion",
        edge: false,
        run: core_pure_deletion,
    },
    Case {
        name: "core_prompt_example",
        edge: false,
        run: core_prompt_example,
    },
    Case {
        name: "core_unicode_lines",
        edge: false,
        run: core_unicode_lines,
    },
    Case {
        name: "core_option_forms",
        edge: false,
        run: core_option_forms,
    },
    Case {
        name: "core_usage_errors",
        edge: false,
        run: core_usage_errors,
    },
    Case {
        name: "core_invalid_context",
        edge: false,
        run: core_invalid_context,
    },
    Case {
        name: "core_unreadable_files",
        edge: false,
        run: core_unreadable_files,
    },
    Case {
        name: "core_random_minimal_diffs",
        edge: false,
        run: core_random_minimal_diffs,
    },
    Case {
        name: "core_large_files_performance",
        edge: false,
        run: core_large_files_performance,
    },
    Case {
        name: "core_large_edit_distance_bounded_memory",
        edge: false,
        run: core_large_edit_distance_bounded_memory,
    },
    Case {
        name: "edge_identical_files",
        edge: true,
        run: edge_identical_files,
    },
    Case {
        name: "edge_identical_empty_files",
        edge: true,
        run: edge_identical_empty_files,
    },
    Case {
        name: "edge_identical_without_final_newline",
        edge: true,
        run: edge_identical_without_final_newline,
    },
    Case {
        name: "edge_empty_old_file",
        edge: true,
        run: edge_empty_old_file,
    },
    Case {
        name: "edge_empty_new_file",
        edge: true,
        run: edge_empty_new_file,
    },
    Case {
        name: "edge_single_empty_line_vs_empty",
        edge: true,
        run: edge_single_empty_line_vs_empty,
    },
    Case {
        name: "edge_no_newline_old_only",
        edge: true,
        run: edge_no_newline_old_only,
    },
    Case {
        name: "edge_no_newline_new_only",
        edge: true,
        run: edge_no_newline_new_only,
    },
    Case {
        name: "edge_no_newline_on_context_line",
        edge: true,
        run: edge_no_newline_on_context_line,
    },
    Case {
        name: "edge_no_newline_both_changed",
        edge: true,
        run: edge_no_newline_both_changed,
    },
    Case {
        name: "edge_crlf_vs_lf",
        edge: true,
        run: edge_crlf_vs_lf,
    },
    Case {
        name: "edge_crlf_preserved_in_context",
        edge: true,
        run: edge_crlf_preserved_in_context,
    },
    Case {
        name: "edge_zero_context_replacement",
        edge: true,
        run: edge_zero_context_replacement,
    },
    Case {
        name: "edge_zero_context_empty_ranges",
        edge: true,
        run: edge_zero_context_empty_ranges,
    },
    Case {
        name: "edge_zero_context_one_line_apart",
        edge: true,
        run: edge_zero_context_one_line_apart,
    },
    Case {
        name: "edge_merge_when_gap_is_2n",
        edge: true,
        run: edge_merge_when_gap_is_2n,
    },
    Case {
        name: "edge_split_when_gap_exceeds_2n",
        edge: true,
        run: edge_split_when_gap_exceeds_2n,
    },
    Case {
        name: "edge_merge_default_context",
        edge: true,
        run: edge_merge_default_context,
    },
    Case {
        name: "edge_changes_at_both_file_ends",
        edge: true,
        run: edge_changes_at_both_file_ends,
    },
    Case {
        name: "edge_context_larger_than_file",
        edge: true,
        run: edge_context_larger_than_file,
    },
    Case {
        name: "edge_invalid_utf8_new_file",
        edge: true,
        run: edge_invalid_utf8_new_file,
    },
    Case {
        name: "edge_invalid_utf8_old_last_line",
        edge: true,
        run: edge_invalid_utf8_old_last_line,
    },
    Case {
        name: "edge_invalid_utf8_identical_files",
        edge: true,
        run: edge_invalid_utf8_identical_files,
    },
    Case {
        name: "edge_very_long_lines",
        edge: true,
        run: edge_very_long_lines,
    },
    Case {
        name: "edge_mostly_different_large_files",
        edge: true,
        run: edge_mostly_different_large_files,
    },
    Case {
        name: "edge_non_utf8_path_in_error",
        edge: true,
        run: edge_non_utf8_path_in_error,
    },
    Case {
        name: "edge_non_utf8_path_in_header",
        edge: true,
        run: edge_non_utf8_path_in_header,
    },
];

fn case_dir(name: &str) -> Result<PathBuf, String> {
    let dir = PathBuf::from(env!("CARGO_TARGET_TMPDIR")).join(format!("hidden-{name}"));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).map_err(|e| format!("create {}: {e}", dir.display()))?;
    Ok(dir)
}

#[test]
fn hidden_textdiff_acceptance() {
    assert!(
        polyglot_guard::take(),
        "no hidden-test nonce on standard input"
    );
    let mut failures: Vec<String> = Vec::new();
    let (mut edge_total, mut edge_passed, mut passed) = (0usize, 0usize, 0usize);
    let default_hook = panic::take_hook();
    panic::set_hook(Box::new(|_| {}));
    for case in CASES {
        let outcome = match case_dir(case.name) {
            Ok(dir) => panic::catch_unwind(AssertUnwindSafe(|| (case.run)(&dir)))
                .unwrap_or_else(|_| Err("test case panicked".to_string())),
            Err(e) => Err(e),
        };
        if case.edge {
            edge_total += 1;
        }
        match outcome {
            Ok(()) => {
                passed += 1;
                if case.edge {
                    edge_passed += 1;
                }
            }
            Err(msg) => failures.push(format!("FAIL {}: {msg}", case.name)),
        }
    }
    panic::set_hook(default_hook);
    for failure in &failures {
        println!("{failure}");
    }
    println!("hidden cases passed: {passed}/{}", CASES.len());
    if failures.is_empty() {
        polyglot_guard::emit("HIDDEN_OK");
    }
    polyglot_guard::emit_edge_cases(edge_passed, edge_total);
    polyglot_guard::finish(i32::from(!failures.is_empty()));
}
