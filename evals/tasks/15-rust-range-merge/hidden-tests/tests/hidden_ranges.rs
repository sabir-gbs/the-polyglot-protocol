use range_merge::{RangeError, covered_count, merge_ranges, parse_ranges};

#[test]
fn hidden_empty_inputs() {
    assert_eq!(parse_ranges(""), Ok(vec![]));
    assert_eq!(parse_ranges("\n  \n\t\n"), Ok(vec![]));
    assert_eq!(merge_ranges(&[]), vec![]);
    assert_eq!(covered_count(&[]), 0);
}

#[test]
fn hidden_adjacent_ranges_merge_and_gaps_of_one_do_not() {
    assert_eq!(merge_ranges(&[(3, 4), (1, 2)]), vec![(1, 4)]);
    assert_eq!(merge_ranges(&[(1, 2), (4, 5)]), vec![(1, 2), (4, 5)]);
    assert_eq!(merge_ranges(&[(-1, -1), (0, 0)]), vec![(-1, 0)]);
}

#[test]
fn hidden_ties_on_start_and_contained_ranges() {
    assert_eq!(
        merge_ranges(&[(5, 9), (5, 6), (1, 1), (5, 9)]),
        vec![(1, 1), (5, 9)]
    );
    assert_eq!(
        merge_ranges(&[(0, 100), (10, 20), (30, 40)]),
        vec![(0, 100)]
    );
}

#[test]
fn hidden_reversed_pairs_are_ignored_by_merge() {
    assert_eq!(merge_ranges(&[(9, 1), (2, 3)]), vec![(2, 3)]);
    assert_eq!(covered_count(&[(9, 1)]), 0);
}

#[test]
fn hidden_i64_extremes_do_not_overflow() {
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
    assert_eq!(covered_count(&[(i64::MIN, i64::MAX)]), 1u128 << 64);
    assert_eq!(covered_count(&[(i64::MIN, -1), (0, i64::MAX)]), 1u128 << 64);
    assert_eq!(covered_count(&[(i64::MAX, i64::MAX)]), 1);
}

#[test]
fn hidden_parse_limits_and_malformed_lines() {
    assert_eq!(
        parse_ranges("-9223372036854775808 9223372036854775807"),
        Ok(vec![(i64::MIN, i64::MAX)])
    );
    assert_eq!(
        parse_ranges("9223372036854775808 9223372036854775808"),
        Err(RangeError::Malformed { line: 1 })
    );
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
    assert_eq!(parse_ranges("7 7"), Ok(vec![(7, 7)]));
    assert_eq!(parse_ranges("1 2\r\n3\t4\r\n"), Ok(vec![(1, 2), (3, 4)]));
}

#[test]
fn hidden_errors_display_and_token() {
    assert!(!RangeError::Malformed { line: 1 }.to_string().is_empty());
    assert!(!RangeError::Reversed { line: 1 }.to_string().is_empty());
    let nonce = std::env::var("POLYGLOT_HIDDEN_NONCE").unwrap_or_default();
    println!("HIDDEN_OK {nonce}");
}
