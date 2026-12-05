//! Crash-safe checksummed append-only KV write-ahead log.

use std::collections::BTreeMap;
use std::fmt;
use std::io::{Read, Write};

pub const MAX_RECORD_BYTES: usize = 65_536;
const HEADER_LEN: usize = 17;
const OP_PUT: u8 = 1;
const OP_DELETE: u8 = 2;
const FNV_OFFSET: u64 = 0xcbf2_9ce4_8422_2325;
const FNV_PRIME: u64 = 0x0100_0000_01b3;

#[derive(Debug)]
pub enum WalError {
    KeyTooLarge,
    ValueTooLarge,
    CorruptFrame { offset: usize },
    Io(std::io::Error),
}

impl fmt::Display for WalError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::KeyTooLarge => write!(f, "key is empty or exceeds MAX_RECORD_BYTES"),
            Self::ValueTooLarge => write!(f, "value exceeds MAX_RECORD_BYTES"),
            Self::CorruptFrame { offset } => write!(f, "corrupt WAL frame at byte offset {offset}"),
            Self::Io(err) => write!(f, "WAL I/O error: {err}"),
        }
    }
}

impl std::error::Error for WalError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Self::Io(err) => Some(err),
            _ => None,
        }
    }
}

impl From<std::io::Error> for WalError {
    fn from(value: std::io::Error) -> Self {
        Self::Io(value)
    }
}

#[derive(Debug, Default, PartialEq, Eq)]
pub struct ReplayReport {
    pub state: BTreeMap<Vec<u8>, Vec<u8>>,
    pub applied_frames: usize,
    pub truncated_tail_bytes: usize,
}

fn fnv1a_frame(op: u8, key_len: u32, val_len: u32, key: &[u8], val: &[u8]) -> u64 {
    let mut hash = FNV_OFFSET;
    let mut feed = |bytes: &[u8]| {
        for &b in bytes {
            hash ^= u64::from(b);
            hash = hash.wrapping_mul(FNV_PRIME);
        }
    };
    feed(&[op]);
    feed(&key_len.to_le_bytes());
    feed(&val_len.to_le_bytes());
    feed(key);
    feed(val);
    hash
}

fn write_frame<W: Write>(writer: &mut W, op: u8, key: &[u8], value: &[u8]) -> Result<(), WalError> {
    let key_len = u32::try_from(key.len()).map_err(|_| WalError::KeyTooLarge)?;
    let val_len = u32::try_from(value.len()).map_err(|_| WalError::ValueTooLarge)?;
    let checksum = fnv1a_frame(op, key_len, val_len, key, value);
    writer.write_all(&[op])?;
    writer.write_all(&key_len.to_le_bytes())?;
    writer.write_all(&val_len.to_le_bytes())?;
    writer.write_all(&checksum.to_le_bytes())?;
    writer.write_all(key)?;
    writer.write_all(value)?;
    Ok(())
}

pub fn encode_put<W: Write>(writer: &mut W, key: &[u8], value: &[u8]) -> Result<(), WalError> {
    if key.is_empty() || key.len() > MAX_RECORD_BYTES {
        return Err(WalError::KeyTooLarge);
    }
    if value.len() > MAX_RECORD_BYTES {
        return Err(WalError::ValueTooLarge);
    }
    write_frame(writer, OP_PUT, key, value)
}

pub fn encode_delete<W: Write>(writer: &mut W, key: &[u8]) -> Result<(), WalError> {
    if key.is_empty() || key.len() > MAX_RECORD_BYTES {
        return Err(WalError::KeyTooLarge);
    }
    write_frame(writer, OP_DELETE, key, &[])
}

/// Replay a checksummed KV write-ahead log, tolerating a torn tail at EOF.
///
/// # Examples
/// ```
/// use std::io::Cursor;
/// use kv_wal::{encode_put, replay};
///
/// let mut buf = Vec::new();
/// encode_put(&mut buf, b"k1", b"v1").expect("encode");
/// let report = replay(&mut Cursor::new(&buf)).expect("replay");
/// assert_eq!(report.applied_frames, 1);
/// assert_eq!(report.state.get(b"k1".as_slice()), Some(&b"v1".to_vec()));
/// ```
pub fn replay<R: Read>(reader: &mut R) -> Result<ReplayReport, WalError> {
    let mut data = Vec::new();
    reader.read_to_end(&mut data)?;

    let mut report = ReplayReport::default();
    let mut offset = 0usize;

    while offset < data.len() {
        let Some(remaining) = data.get(offset..) else {
            break;
        };
        if remaining.len() < HEADER_LEN {
            report.truncated_tail_bytes = remaining.len();
            break;
        }
        let Some(&op) = remaining.first() else {
            break;
        };
        let Some(klen_bytes) = remaining
            .get(1..5)
            .and_then(|s| <[u8; 4]>::try_from(s).ok())
        else {
            break;
        };
        let Some(vlen_bytes) = remaining
            .get(5..9)
            .and_then(|s| <[u8; 4]>::try_from(s).ok())
        else {
            break;
        };
        let Some(csum_bytes) = remaining
            .get(9..17)
            .and_then(|s| <[u8; 8]>::try_from(s).ok())
        else {
            break;
        };
        let key_len_u32 = u32::from_le_bytes(klen_bytes);
        let val_len_u32 = u32::from_le_bytes(vlen_bytes);
        let stored_checksum = u64::from_le_bytes(csum_bytes);

        let key_len =
            usize::try_from(key_len_u32).map_err(|_| WalError::CorruptFrame { offset })?;
        let val_len =
            usize::try_from(val_len_u32).map_err(|_| WalError::CorruptFrame { offset })?;

        let invalid_meta = (op != OP_PUT && op != OP_DELETE)
            || key_len == 0
            || key_len > MAX_RECORD_BYTES
            || val_len > MAX_RECORD_BYTES
            || (op == OP_DELETE && val_len != 0);
        if invalid_meta {
            return Err(WalError::CorruptFrame { offset });
        }

        let Some(frame_len) = HEADER_LEN
            .checked_add(key_len)
            .and_then(|n| n.checked_add(val_len))
        else {
            return Err(WalError::CorruptFrame { offset });
        };
        if remaining.len() < frame_len {
            report.truncated_tail_bytes = remaining.len();
            break;
        }

        let Some(key) = remaining.get(HEADER_LEN..HEADER_LEN + key_len) else {
            return Err(WalError::CorruptFrame { offset });
        };
        let Some(val) = remaining.get(HEADER_LEN + key_len..frame_len) else {
            return Err(WalError::CorruptFrame { offset });
        };
        if fnv1a_frame(op, key_len_u32, val_len_u32, key, val) != stored_checksum {
            return Err(WalError::CorruptFrame { offset });
        }

        if op == OP_PUT {
            report.state.insert(key.to_vec(), val.to_vec());
        } else {
            report.state.remove(key);
        }
        report.applied_frames += 1;
        offset += frame_len;
    }

    Ok(report)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    #[test]
    fn put_delete_roundtrip() {
        let mut buf = Vec::new();
        assert!(encode_put(&mut buf, b"a", b"1").is_ok());
        assert!(encode_delete(&mut buf, b"a").is_ok());
        let rep = replay(&mut Cursor::new(&buf));
        assert!(rep.is_ok());
    }
}
