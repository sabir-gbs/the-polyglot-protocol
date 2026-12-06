//! `textdiff [-U N] OLD NEW`: print a unified line diff.
//!
//! Exit codes: 0 when the files are identical, 1 when they differ, 2 on any
//! error (one message line on stderr, nothing on stdout).

use std::io::{self, BufWriter, Write};
use std::process::ExitCode;

fn main() -> ExitCode {
    let stdout = io::stdout();
    let mut out = BufWriter::new(stdout.lock());
    match textdiff::run(std::env::args_os().skip(1), &mut out) {
        Ok(code) => ExitCode::from(code),
        Err(err) => {
            // Best effort: if stderr itself is closed there is nowhere left
            // to report, and the exit code still signals the failure.
            let mut line = err.message();
            line.push(b'\n');
            let _ = io::stderr().write_all(&line);
            ExitCode::from(2)
        }
    }
}
