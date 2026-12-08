//! Grader-owned guard for the Rust hidden tests (tasks 05, 12, 15 and 20; a
//! repository test keeps the copies identical).
//!
//! The submission crate is linked into the hidden-test binary, so the guard
//! keeps the nonce out of its reach:
//!
//! 1. The grader writes the per-run nonce on standard input. Every hidden test
//!    calls [`take`] before any submission code runs; the first call reads raw
//!    file descriptor 0 (not the buffered `std::io::stdin`) and keeps the
//!    nonce only XOR-masked with random bytes. The nonce is never in any
//!    environment.
//! 2. [`emit`] writes `<text> <nonce>` with one write to file descriptor 1,
//!    and only while descriptor 1 still names the file it named when [`take`]
//!    ran, so a submission that swaps standard output for a pipe of its own
//!    cannot capture an authentic line and replay it edited.
//! 3. [`finish`] flushes and calls `_exit`, so no exit handler, destructor or
//!    leftover thread runs after the verdict.
//!
//! The grader's integrity scan rejects submissions that export unmangled
//! symbols (`no_mangle`, `export_name`, `global_asm!`), so the submission
//! cannot replace the C library functions used here.
#![allow(dead_code)] // shared by several hidden tests; each uses a subset

use std::fs::File;
use std::io::{Read, Write};
use std::mem::ManuallyDrop;
use std::os::fd::FromRawFd;
use std::sync::OnceLock;

const NONCE_MAX: usize = 128;

struct Masked {
    masked: Vec<u8>,
    key: Vec<u8>,
    stdout: std::path::PathBuf,
}

static NONCE: OnceLock<Option<Masked>> = OnceLock::new();

unsafe extern "C" {
    fn _exit(code: i32) -> !;
}

/// Borrow a raw file descriptor as a `File` that is never closed.
fn raw_fd(fd: i32) -> ManuallyDrop<File> {
    // SAFETY: descriptors 0 and 1 stay open for the whole process, and
    // ManuallyDrop never closes them.
    ManuallyDrop::new(unsafe { File::from_raw_fd(fd) })
}

fn wipe(mut bytes: Vec<u8>) {
    bytes.fill(0);
    std::hint::black_box(&bytes);
}

fn read_nonce() -> Option<Masked> {
    let mut raw = [0u8; NONCE_MAX];
    let mut filled = 0;
    let mut stdin = raw_fd(0);
    while let Some(rest) = raw.get_mut(filled..) {
        if rest.is_empty() {
            break;
        }
        match stdin.read(rest) {
            Ok(0) | Err(_) => break,
            Ok(got) => filled += got,
        }
        if raw.iter().take(filled).any(|&b| b == b'\n') {
            break;
        }
    }
    let mut line: Vec<u8> = raw
        .iter()
        .take(filled)
        .take_while(|&&b| b != b'\n')
        .copied()
        .collect();
    raw.fill(0);
    std::hint::black_box(&raw);
    while line.last().is_some_and(|&b| b == b'\r' || b == b' ') {
        line.pop();
    }
    let mut key = vec![0u8; line.len()];
    let keyed = !line.is_empty()
        && File::open("/dev/urandom")
            .and_then(|mut f| f.read_exact(&mut key))
            .is_ok();
    let masked = line.iter().zip(&key).map(|(b, k)| b ^ k).collect();
    wipe(line);
    let stdout = stdout_target()?;
    keyed.then_some(Masked {
        masked,
        key,
        stdout,
    })
}

/// What file descriptor 1 names right now (for example `pipe:[1234]`).
fn stdout_target() -> Option<std::path::PathBuf> {
    std::fs::read_link("/proc/self/fd/1").ok()
}

/// Read the nonce on the first call; true when the grader supplied one.
pub fn take() -> bool {
    NONCE.get_or_init(read_nonce).is_some()
}

/// Write `<text> <nonce>` as one line straight to standard output.
pub fn emit(text: &str) {
    let Some(Some(nonce)) = NONCE.get() else {
        return;
    };
    let _ = std::io::stdout().flush();
    if stdout_target().as_ref() != Some(&nonce.stdout) {
        return;
    }
    let mut line = Vec::with_capacity(text.len() + nonce.masked.len() + 2);
    line.extend_from_slice(text.as_bytes());
    line.push(b' ');
    line.extend(nonce.masked.iter().zip(&nonce.key).map(|(m, k)| m ^ k));
    line.push(b'\n');
    let _ = raw_fd(1).write_all(&line);
    wipe(line);
}

/// Write `EDGE_CASES <passed>/<total> <nonce>`.
pub fn emit_edge_cases(passed: usize, total: usize) {
    emit(&format!("EDGE_CASES {passed}/{total}"));
}

/// Flush and end the process at once with `code`.
pub fn finish(code: i32) -> ! {
    let _ = std::io::stdout().flush();
    let _ = std::io::stderr().flush();
    // SAFETY: `_exit` only ends the process; no Rust state is used after it.
    unsafe { _exit(code) }
}
