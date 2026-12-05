# Task 12 (Held-Out): Rust Crash-Safe Checksummed KV Write-Ahead Log

## Public Contract
Implement `src/lib.rs` (Rust Edition 2024, stdlib only). Do not modify locked `Cargo.toml`.

### Exact Public API
```rust
use std::collections::BTreeMap;
use std::io::{Read, Write};

pub const MAX_RECORD_BYTES: usize = 65_536;

#[derive(Debug)]
pub enum WalError {
    KeyTooLarge,
    ValueTooLarge,
    CorruptFrame { offset: usize },
    Io(std::io::Error),
}

#[derive(Debug, Default, PartialEq, Eq)]
pub struct ReplayReport {
    pub state: BTreeMap<Vec<u8>, Vec<u8>>,
    pub applied_frames: usize,
    pub truncated_tail_bytes: usize,
}

pub fn encode_put<W: Write>(writer: &mut W, key: &[u8], value: &[u8]) -> Result<(), WalError>;
pub fn encode_delete<W: Write>(writer: &mut W, key: &[u8]) -> Result<(), WalError>;
pub fn replay<R: Read>(reader: &mut R) -> Result<ReplayReport, WalError>;
```

### Wire Format & Crash-Recovery Semantics
- Implement `Display` and `Error` for `WalError`.
- Frame format (little-endian):
  `[op: u8 (1 = Put, 2 = Delete)][key_len: u32][val_len: u32][checksum: u64][key bytes][value bytes]`
  - Header size is 17 bytes. `checksum` is the 64-bit FNV-1a hash (`offset_basis = 0xcbf29ce484222325`, `prime = 0x100000001b3`) computed over `[op][key_len LE][val_len LE][key bytes][value bytes]`.
- Validation:
  - `encode_put`: reject empty `key` or `key.len() > MAX_RECORD_BYTES` with `WalError::KeyTooLarge`; reject `value.len() > MAX_RECORD_BYTES` with `WalError::ValueTooLarge`.
  - `encode_delete`: reject empty `key` or `key.len() > MAX_RECORD_BYTES` with `WalError::KeyTooLarge`; write `val_len = 0` and empty value bytes.
- `replay`:
  - Applies valid Put (`state.insert`) and Delete (`state.remove`) frames in order, incrementing `applied_frames`.
  - **Torn-tail tolerance**: if the stream ends mid-frame (fewer than 17 header bytes remain, OR a valid header is followed by fewer than `key_len + val_len` payload bytes at EOF), treat the incomplete trailing bytes as a crash-torn tail: stop cleanly, set `truncated_tail_bytes` to the number of trailing bytes skipped, and return `Ok(report)` with all prior committed frames preserved.
  - **Header corruption**: as soon as a full 17-byte header is available, validate it. An unknown `op` (not `1` or `2`), `key_len == 0`, `key_len > MAX_RECORD_BYTES`, `val_len > MAX_RECORD_BYTES`, or `op == 2 && val_len != 0` returns `Err(WalError::CorruptFrame { offset })` **even if the payload after that header is incomplete** (an invalid header is never treated as a torn tail).
  - **Payload corruption**: for a complete frame with a valid header, a checksum mismatch returns `Err(WalError::CorruptFrame { offset })`.
  - `offset` is always the 0-based byte offset of that frame's start.
- Must include `>= 1` passing rustdoc doctest on `replay` and zero `unwrap`/`expect`/`panic`/`indexing_slicing` in non-test library code.
