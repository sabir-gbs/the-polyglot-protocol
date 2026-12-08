#![allow(clippy::expect_used, clippy::indexing_slicing)]

#[path = "polyglot_guard/polyglot_guard.rs"]
mod polyglot_guard;

use kv_wal::{MAX_RECORD_BYTES, WalError, encode_delete, encode_put, replay};
use std::io::Cursor;

#[test]
fn hidden_wal_put_delete_torn_tail_and_corruption() {
    assert!(
        polyglot_guard::take(),
        "no hidden-test nonce on standard input"
    );
    let mut buf = Vec::new();
    encode_put(&mut buf, b"user:1", b"ada").expect("put 1");
    encode_put(&mut buf, b"user:2", b"grace").expect("put 2");
    encode_delete(&mut buf, b"user:1").expect("del 1");
    let committed_len = buf.len();

    // Append a valid frame then slice off last 3 bytes to simulate a crash-torn tail
    encode_put(&mut buf, b"user:3", b"linus").expect("put 3");
    let torn_len = buf.len() - 3;
    let torn_slice = &buf[..torn_len];
    let rep = replay(&mut Cursor::new(torn_slice)).expect("torn tail must recover cleanly");
    assert_eq!(rep.applied_frames, 3);
    assert_eq!(rep.truncated_tail_bytes, torn_len - committed_len);
    assert_eq!(rep.state.len(), 1);
    assert_eq!(
        rep.state.get(b"user:2".as_slice()),
        Some(&b"grace".to_vec())
    );

    // Flip 1 bit inside frame 2 payload -> must report CorruptFrame at exact frame 2 offset
    let mut corrupt = Vec::new();
    encode_put(&mut corrupt, b"k1", b"v1").expect("f1");
    let frame2_offset = corrupt.len();
    encode_put(&mut corrupt, b"k2", b"v2").expect("f2");
    let last_idx = corrupt.len() - 1;
    corrupt[last_idx] ^= 0x01;
    let err = replay(&mut Cursor::new(&corrupt));
    assert!(matches!(
        err,
        Err(WalError::CorruptFrame { offset }) if offset == frame2_offset
    ));

    // Bounds validation
    let mut sink = Vec::new();
    assert!(matches!(
        encode_put(&mut sink, b"", b"v"),
        Err(WalError::KeyTooLarge)
    ));
    let huge = vec![b'x'; MAX_RECORD_BYTES + 1];
    assert!(matches!(
        encode_put(&mut sink, b"k", &huge),
        Err(WalError::ValueTooLarge)
    ));

    // A full header with invalid metadata at EOF is corruption, not a torn tail,
    // even though its payload is incomplete.
    let mut bad_tail = Vec::new();
    encode_put(&mut bad_tail, b"k1", b"v1").expect("f1");
    let bad_offset = bad_tail.len();
    bad_tail.push(9);
    bad_tail.extend_from_slice(&2u32.to_le_bytes());
    bad_tail.extend_from_slice(&2u32.to_le_bytes());
    bad_tail.extend_from_slice(&0u64.to_le_bytes());
    bad_tail.extend_from_slice(b"k");
    assert!(matches!(
        replay(&mut Cursor::new(&bad_tail)),
        Err(WalError::CorruptFrame { offset }) if offset == bad_offset
    ));

    polyglot_guard::emit("HIDDEN_OK");
    polyglot_guard::finish(0);
}
