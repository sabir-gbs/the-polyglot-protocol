# Task 06: C23 Bounds-Checked Binary TLV Frame Parser

## Public Contract
Implement `src/tlv.c` against the frozen public ABI header `include/tlv.h` (locked; do not modify `include/tlv.h` or `include/test_check.h`) and add unit tests in `tests/test_tlv.c`.
- Wire format: `[type: uint8_t][length: uint16_t big-endian][value: length bytes]`.
- `tlv_frame` fields: `uint8_t type`, `uint16_t length`, `uint8_t *value` (MUST be `NULL` when `length == 0`).
- Precedence: check `frame_len > TLV_MAX_VALUE_LEN` (`4096U`) -> `TLV_ERR_TOO_LARGE` BEFORE `TLV_ERR_TRUNCATED`.
- Always zero non-NULL `*out_frames = NULL` and `*out_count = 0` on entry, even when returning `TLV_ERR_INVALID_ARG`.
- Free all partial allocations on error via a single `cleanup:` label (verified by ASan leak detector).
