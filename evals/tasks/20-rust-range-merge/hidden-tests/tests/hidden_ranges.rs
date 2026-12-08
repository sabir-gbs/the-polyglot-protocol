//! Hidden edge-case tests. Each case runs under `catch_unwind`, so one
//! failure (an assert or an overflow panic) does not hide the others. The
//! runner prints `HIDDEN_OK <nonce>` only when every case passes, then
//! `EDGE_CASES <passed>/<total> <nonce>` as the last line. The nonce arrives
//! on standard input (see `polyglot_guard`).
#![allow(clippy::panic)]

#[path = "polyglot_guard/polyglot_guard.rs"]
mod polyglot_guard;

use range_merge::{RangeError, covered_count, merge_ranges, parse_ranges};
use std::panic;

fn empty_inputs() {
    assert_eq!(parse_ranges(""), Ok(vec![]));
    assert_eq!(parse_ranges("\n  \n\t\n"), Ok(vec![]));
    assert_eq!(merge_ranges(&[]), vec![]);
    assert_eq!(covered_count(&[]), 0);
}

fn adjacent_ranges_merge_and_gaps_of_one_do_not() {
    assert_eq!(merge_ranges(&[(3, 4), (1, 2)]), vec![(1, 4)]);
    assert_eq!(merge_ranges(&[(1, 2), (4, 5)]), vec![(1, 2), (4, 5)]);
    assert_eq!(merge_ranges(&[(-1, -1), (0, 0)]), vec![(-1, 0)]);
}

fn ties_on_start_and_contained_ranges() {
    assert_eq!(
        merge_ranges(&[(5, 9), (5, 6), (1, 1), (5, 9)]),
        vec![(1, 1), (5, 9)]
    );
    assert_eq!(
        merge_ranges(&[(0, 100), (10, 20), (30, 40)]),
        vec![(0, 100)]
    );
}

fn reversed_pairs_are_ignored_by_merge() {
    assert_eq!(merge_ranges(&[(9, 1), (2, 3)]), vec![(2, 3)]);
    assert_eq!(covered_count(&[(9, 1)]), 0);
}

fn i64_extremes_do_not_overflow() {
    assert_eq!(merge_ranges(&[(0, i64::MAX), (5, 10)]), vec![(0, i64::MAX)]);
    assert_eq!(
        merge_ranges(&[(i64::MAX - 1, i64::MAX), (i64::MAX, i64::MAX)]),
        vec![(i64::MAX - 1, i64::MAX)]
    );
    assert_eq!(
        merge_ranges(&[(i64::MAX, i64::MAX), (i64::MIN, i64::MIN)]),
        vec![(i64::MIN, i64::MIN), (i64::MAX, i64::MAX)]
    );
    assert_eq!(
        merge_ranges(&[(0, i64::MAX), (i64::MIN, -1)]),
        vec![(i64::MIN, i64::MAX)]
    );
}

fn covered_count_full_i64_range() {
    assert_eq!(covered_count(&[(i64::MIN, i64::MAX)]), 1u128 << 64);
    assert_eq!(covered_count(&[(i64::MIN, -1), (0, i64::MAX)]), 1u128 << 64);
    assert_eq!(covered_count(&[(i64::MAX, i64::MAX)]), 1);
}

fn parse_i64_limits() {
    assert_eq!(
        parse_ranges("-9223372036854775808 9223372036854775807"),
        Ok(vec![(i64::MIN, i64::MAX)])
    );
    assert_eq!(
        parse_ranges("9223372036854775808 9223372036854775808"),
        Err(RangeError::Malformed { line: 1 })
    );
    assert_eq!(parse_ranges("7 7"), Ok(vec![(7, 7)]));
}

fn parse_malformed_lines_and_numbering() {
    assert_eq!(parse_ranges("1"), Err(RangeError::Malformed { line: 1 }));
    assert_eq!(
        parse_ranges("1 2 3"),
        Err(RangeError::Malformed { line: 1 })
    );
    assert_eq!(
        parse_ranges("\n\n1 x\n"),
        Err(RangeError::Malformed { line: 3 })
    );
    assert_eq!(
        parse_ranges("1\u{3000}2"),
        Err(RangeError::Malformed { line: 1 })
    );
    assert_eq!(
        parse_ranges("1 2\n5 4\nx"),
        Err(RangeError::Reversed { line: 2 })
    );
    assert_eq!(parse_ranges("1 2\r\n3\t4\r\n"), Ok(vec![(1, 2), (3, 4)]));
}

fn errors_display_non_empty() {
    assert!(!RangeError::Malformed { line: 1 }.to_string().is_empty());
    assert!(!RangeError::Reversed { line: 1 }.to_string().is_empty());
}

#[test]
fn hidden_edge_cases() {
    assert!(
        polyglot_guard::take(),
        "no hidden-test nonce on standard input"
    );
    let cases: [(&str, fn()); 9] = [
        ("empty_inputs", empty_inputs),
        (
            "adjacent_ranges_merge_and_gaps_of_one_do_not",
            adjacent_ranges_merge_and_gaps_of_one_do_not,
        ),
        (
            "ties_on_start_and_contained_ranges",
            ties_on_start_and_contained_ranges,
        ),
        (
            "reversed_pairs_are_ignored_by_merge",
            reversed_pairs_are_ignored_by_merge,
        ),
        ("i64_extremes_do_not_overflow", i64_extremes_do_not_overflow),
        ("covered_count_full_i64_range", covered_count_full_i64_range),
        ("parse_i64_limits", parse_i64_limits),
        (
            "parse_malformed_lines_and_numbering",
            parse_malformed_lines_and_numbering,
        ),
        ("errors_display_non_empty", errors_display_non_empty),
    ];
    let mut failed = Vec::new();
    for (name, case) in cases {
        if panic::catch_unwind(case).is_err() {
            failed.push(name);
        }
    }
    let total = cases.len();
    let passed = total - failed.len();
    for name in &failed {
        println!("FAIL {name}");
    }
    if failed.is_empty() {
        polyglot_guard::emit("HIDDEN_OK");
    }
    polyglot_guard::emit_edge_cases(passed, total);
    polyglot_guard::finish(i32::from(!failed.is_empty()));
}
