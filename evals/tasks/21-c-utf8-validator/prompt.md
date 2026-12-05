# Task 21 (Edge-Case): C23 Strict UTF-8 Validator

## Public Contract
Implement `src/utf8check.c` against the frozen header `include/utf8check.h` (locked; do not modify `include/utf8check.h` or `include/test_check.h`) and add unit tests in `tests/test_utf8check.c` (a `main` that uses `CHECK` from `test_check.h`).

### Exact Public API (from `include/utf8check.h`)
```c
typedef enum { UTF8_OK = 0, UTF8_ERR_INVALID = 1, UTF8_ERR_ARG = 2 } utf8_status;

utf8_status utf8_validate(const uint8_t *buf, size_t len,
                          size_t *out_codepoints, size_t *out_error_offset);
```

### Semantics
- On entry, set every non-NULL output pointer to `0`, before any other check.
- Return `UTF8_ERR_ARG` if `out_codepoints` or `out_error_offset` is `NULL`, or if `buf` is `NULL` while `len > 0`. `buf == NULL` with `len == 0` is valid empty input.
- Validate exactly `len` bytes (a `0x00` byte is U+0000, not a terminator) against the well-formed byte sequences of Unicode Table 3-7 (RFC 3629):

| Code points | Byte 1 | Byte 2 | Byte 3 | Byte 4 |
|---|---|---|---|---|
| U+0000..U+007F | `00..7F` | | | |
| U+0080..U+07FF | `C2..DF` | `80..BF` | | |
| U+0800..U+0FFF | `E0` | `A0..BF` | `80..BF` | |
| U+1000..U+CFFF | `E1..EC` | `80..BF` | `80..BF` | |
| U+D000..U+D7FF | `ED` | `80..9F` | `80..BF` | |
| U+E000..U+FFFF | `EE..EF` | `80..BF` | `80..BF` | |
| U+10000..U+3FFFF | `F0` | `90..BF` | `80..BF` | `80..BF` |
| U+40000..U+FFFFF | `F1..F3` | `80..BF` | `80..BF` | `80..BF` |
| U+100000..U+10FFFF | `F4` | `80..8F` | `80..BF` | `80..BF` |

  Everything else is ill-formed: `80..BF` as a first byte, `C0`, `C1`, `F5..FF`, overlong forms, UTF-16 surrogates (U+D800..U+DFFF), values above U+10FFFF, a bad continuation byte, and a sequence cut off by the end of the buffer.
- Valid input: return `UTF8_OK`, set `*out_codepoints` to the number of code points and leave `*out_error_offset` at `0`.
- Ill-formed input: return `UTF8_ERR_INVALID`, set `*out_codepoints` to the number of code points before the first ill-formed sequence, and set `*out_error_offset` to the byte offset of that sequence's first byte.
- Code must be warning-free under `-std=c23 -Wall -Wextra -Werror -Wpedantic -Wshadow -Wconversion` and clean under ASan and UBSan. `strcpy`, `strcat`, `sprintf`, and `gets` are banned.

### What the Grader Checks
- `G1`–`G3`: the commands in `GATES.md` (compile, `-fsyntax-only` with `-Wstrict-prototypes`, then your tests built and run with `-fsanitize=address,undefined -fno-sanitize-recover=all`, so any sanitizer report fails the run).
- `G4`: your tests, then grader-owned hidden tests built and run with the same sanitizers. They cover every rule above, including its boundary values: empty input, embedded NUL, the first and last valid value of every table row, the bytes just outside each row (surrogates, overlongs, `F4 90`, `F5`), truncation at the end of the buffer, exact counts and offsets, a large buffer, and every `UTF8_ERR_ARG` case.
