//! Near-miss faulty WAL: treats torn tail as CorruptFrame instead of recovering.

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
            Self::KeyTooLarge => write!(f, "key error"),
            Self::ValueTooLarge => write!(f, "value error"),
            Self::CorruptFrame { offset } => write!(f, "corrupt at {offset}"),
            Self::Io(err) => write!(f, "io: {err}"),
        }
    }
}

impl std::error::Error for WalError {}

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

pub fn encode_put<W: Write>(writer: &mut W, key: &[u8], value: &[u8]) -> Result<(), WalError> {
    if key.is_empty() || key.len() > MAX_RECORD_BYTES {
        return Err(WalError::KeyTooLarge);
    }
    if value.len() > MAX_RECORD_BYTES {
        return Err(WalError::ValueTooLarge);
    }
    let kl = u32::try_from(key.len()).map_err(|_| WalError::KeyTooLarge)?;
    let vl = u32::try_from(value.len()).map_err(|_| WalError::ValueTooLarge)?;
    let csum = fnv1a_frame(OP_PUT, kl, vl, key, value);
    writer.write_all(&[OP_PUT])?;
    writer.write_all(&kl.to_le_bytes())?;
    writer.write_all(&vl.to_le_bytes())?;
    writer.write_all(&csum.to_le_bytes())?;
    writer.write_all(key)?;
    writer.write_all(value)?;
    Ok(())
}

pub fn encode_delete<W: Write>(writer: &mut W, key: &[u8]) -> Result<(), WalError> {
    if key.is_empty() || key.len() > MAX_RECORD_BYTES {
        return Err(WalError::KeyTooLarge);
    }
    let kl = u32::try_from(key.len()).map_err(|_| WalError::KeyTooLarge)?;
    let csum = fnv1a_frame(OP_DELETE, kl, 0, key, &[]);
    writer.write_all(&[OP_DELETE])?;
    writer.write_all(&kl.to_le_bytes())?;
    writer.write_all(&0u32.to_le_bytes())?;
    writer.write_all(&csum.to_le_bytes())?;
    writer.write_all(key)?;
    Ok(())
}

/// Replay a WAL (faulty: fails on torn tail instead of recovering).
///
/// ```
/// use std::io::Cursor;
/// use kv_wal::{encode_put, replay};
/// let mut buf = Vec::new();
/// encode_put(&mut buf, b"k", b"v").expect("ok");
/// assert_eq!(replay(&mut Cursor::new(&buf)).expect("ok").applied_frames, 1);
/// ```
pub fn replay<R: Read>(reader: &mut R) -> Result<ReplayReport, WalError> {
    let mut data = Vec::new();
    reader.read_to_end(&mut data)?;
    let mut report = ReplayReport::default();
    let mut offset = 0usize;
    while offset < data.len() {
        let Some(rem) = data.get(offset..) else {
            break;
        };
        if rem.len() < HEADER_LEN {
            return Err(WalError::CorruptFrame { offset });
        }
        let Some(&op) = rem.first() else {
            break;
        };
        let Some(klb) = rem.get(1..5).and_then(|s| <[u8; 4]>::try_from(s).ok()) else {
            return Err(WalError::CorruptFrame { offset });
        };
        let Some(vlb) = rem.get(5..9).and_then(|s| <[u8; 4]>::try_from(s).ok()) else {
            return Err(WalError::CorruptFrame { offset });
        };
        let Some(cb) = rem.get(9..17).and_then(|s| <[u8; 8]>::try_from(s).ok()) else {
            return Err(WalError::CorruptFrame { offset });
        };
        let kl = u32::from_le_bytes(klb);
        let vl = u32::from_le_bytes(vlb);
        let csum = u64::from_le_bytes(cb);
        let fl = HEADER_LEN + kl as usize + vl as usize;
        if rem.len() < fl {
            return Err(WalError::CorruptFrame { offset });
        }
        let Some(key) = rem.get(HEADER_LEN..HEADER_LEN + kl as usize) else {
            return Err(WalError::CorruptFrame { offset });
        };
        let Some(val) = rem.get(HEADER_LEN + kl as usize..fl) else {
            return Err(WalError::CorruptFrame { offset });
        };
        if fnv1a_frame(op, kl, vl, key, val) != csum {
            return Err(WalError::CorruptFrame { offset });
        }
        if op == OP_PUT {
            report.state.insert(key.to_vec(), val.to_vec());
        } else {
            report.state.remove(key);
        }
        report.applied_frames += 1;
        offset += fl;
    }
    Ok(report)
}
