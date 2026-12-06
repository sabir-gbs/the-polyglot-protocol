//! Public smoke tests for the `textdiff` binary.

use std::fs;
use std::path::PathBuf;
use std::process::Command;

fn case_dir(name: &str) -> PathBuf {
    let dir = PathBuf::from(env!("CARGO_TARGET_TMPDIR")).join(format!("public-{name}"));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).expect("create case dir");
    dir
}

#[test]
fn public_single_replacement_uses_three_context_lines() {
    let dir = case_dir("replace");
    fs::write(dir.join("old.txt"), "1\n2\n3\n4\n5\n6\n7\n8\n9\n").expect("write old");
    fs::write(dir.join("new.txt"), "1\n2\n3\n4\nfive\n6\n7\n8\n9\n").expect("write new");
    let out = Command::new(env!("CARGO_BIN_EXE_textdiff"))
        .args(["old.txt", "new.txt"])
        .current_dir(&dir)
        .output()
        .expect("run textdiff");
    assert_eq!(out.status.code(), Some(1));
    assert_eq!(
        String::from_utf8_lossy(&out.stdout),
        "--- old.txt\n+++ new.txt\n@@ -2,7 +2,7 @@\n 2\n 3\n 4\n-5\n+five\n 6\n 7\n 8\n"
    );
    assert!(out.stderr.is_empty());
}

#[test]
fn public_identical_files_exit_zero_without_output() {
    let dir = case_dir("identical");
    fs::write(dir.join("old.txt"), "same\nlines\n").expect("write old");
    fs::write(dir.join("new.txt"), "same\nlines\n").expect("write new");
    let out = Command::new(env!("CARGO_BIN_EXE_textdiff"))
        .args(["old.txt", "new.txt"])
        .current_dir(&dir)
        .output()
        .expect("run textdiff");
    assert_eq!(out.status.code(), Some(0));
    assert!(out.stdout.is_empty());
    assert!(out.stderr.is_empty());
}
