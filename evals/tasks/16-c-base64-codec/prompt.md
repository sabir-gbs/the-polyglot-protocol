# Task 16: C23 Streaming Base64 Codec (RFC 4648, Strict Decode)

## Public Contract

Implement `src/b64.c` against the frozen public header `include/b64.h`
(locked; do not modify `include/b64.h` or `include/test_check.h`) and add unit
tests in `tests/test_b64.c` (a `main` that uses `CHECK` from `test_check.h`).
The code must build with
`gcc -std=c23 -Wall -Wextra -Werror -Wpedantic -Wshadow -Wconversion` and run
clean under `-fsanitize=address,undefined` (no leaks, no out-of-bounds access).
Do not allocate memory in the codec; callers own every buffer. Do not use
`strcpy`, `strcat`, `sprintf`, `gets`, or pointer casts such as
`*(uint32_t *)p` on byte buffers.

### Alphabets and output format

- Standard alphabet (flags `0`): `A`-`Z`, `a`-`z`, `0`-`9`, `+`, `/`.
- URL-safe alphabet (flag `B64_URLSAFE`): the same, but `-` and `_` replace
  `+` and `/`.
- Encoded output always ends with `=` padding to a multiple of 4 symbols, in
  both alphabets. Encoded output is never NUL-terminated.
- Any flag bit other than `B64_URLSAFE` makes `b64_encoder_init`,
  `b64_decoder_init`, `b64_encode`, and `b64_decode` return
  `B64_ERR_INVALID_ARG`.

### Arguments, error order, and output length

Every function that takes `out_len` sets `*out_len = 0` on entry when
`out_len` is not `NULL`; every function that takes `err_offset` sets
`*err_offset = 0` on entry when it is not `NULL`. This happens even when the
function then returns `B64_ERR_INVALID_ARG`.

Checks run in this order, and the first failing check decides the status:

1. `B64_ERR_INVALID_ARG`: `enc`/`dec` is `NULL`; `out_len` is `NULL`;
   `in == NULL` while `in_len > 0`; `out == NULL` while `out_cap > 0`; unknown
   flag bits (init and one-shot functions). `in` may be `NULL` when
   `in_len == 0`, and `out` may be `NULL` when `out_cap == 0`. `err_offset`
   may always be `NULL` (the offset is then simply not reported).
2. `B64_ERR_OVERFLOW`: a required size does not fit in `size_t`.
3. `B64_ERR_BUFFER_TOO_SMALL`: `out_cap` is below the required capacity
   defined below. `*out_len` is then set to that required capacity.
4. Data errors (decoder only): see "Strict decoding".

`B64_ERR_OVERFLOW` and `B64_ERR_BUFFER_TOO_SMALL` are decided before any input
byte is read or any output byte is written. The encoder or decoder state is
unchanged, so the same call can be retried with a bigger buffer. These checks
must not read `in` at all: a caller may pass a huge `in_len` to ask for the
required size. On every error other than `B64_ERR_BUFFER_TOO_SMALL`,
`*out_len` is `0`.

On success `*out_len` is the number of bytes written to `out` and
`*err_offset` stays `0`. `*err_offset` receives a position only for the data
errors below; for every other status it is `0`.

### Length functions

- `b64_encoded_len(in_len, &n)`: sets `n = 4 * ceil(in_len / 3)` and returns
  `B64_OK`. If that value does not fit in `size_t` it returns
  `B64_ERR_OVERFLOW` with `n = 0`. `NULL` `out_len` gives
  `B64_ERR_INVALID_ARG`. All math is in `size_t`: inputs over 4 GiB must give
  exact results on 64-bit hosts (for example `in_len = 4294967296` gives
  `5726623064`), and `in_len + 2` style rounding must not wrap near
  `SIZE_MAX` (`in_len = SIZE_MAX` is `B64_ERR_OVERFLOW`).
- `b64_decoded_max_len(in_len)`: returns `3 * (in_len / 4)` (divide first, so
  it never overflows, even for `SIZE_MAX`).

### Streaming encoder

- `b64_encoder_init(enc, flags)`: resets `enc` to an empty state.
- `b64_encode_update(enc, in, in_len, out, out_cap, &out_len)`: let `t` be the
  number of input bytes the encoder still holds from earlier calls (0, 1, or
  2). The required capacity is `4 * floor((t + in_len) / 3)`;
  `B64_ERR_OVERFLOW` if `t + in_len` or that product does not fit in `size_t`.
  The call writes exactly that many symbols and keeps the remaining
  `(t + in_len) % 3` bytes for later. Splitting the input into chunks of any
  sizes must produce the same concatenated output as one call.
- `b64_encode_final(enc, out, out_cap, &out_len)`: writes the padded last
  quantum: 4 symbols (`xx==` for one held byte, `xxx=` for two) or nothing
  when no bytes are held. Required capacity is 4 or 0. After success the
  encoder is empty and can be reused with the same flags.
- `b64_encode(in, in_len, flags, out, out_cap, &out_len)`: one-shot. Required
  capacity is `b64_encoded_len(in_len)` (`B64_ERR_OVERFLOW` if it overflows).

### Strict decoding

Each input byte is classified in this order:

1. `\r` (0x0D) and `\n` (0x0A) are ignored everywhere, including between or
   after `=` symbols. No other whitespace is allowed: space, tab, vertical tab,
   form feed, and NUL are invalid characters.
2. A byte that is neither in the selected alphabet nor `=` is
   `B64_ERR_BAD_CHAR`. This includes the other alphabet's two symbols: `-` and
   `_` are invalid in standard mode; `+` and `/` are invalid in URL-safe mode.
   Bytes 0x80 to 0xFF are invalid.
3. The remaining bytes (alphabet symbols and `=`) are significant and are
   grouped into quanta of 4. Valid quanta are `xxxx`, `xxx=`, and `xx==`.
   `B64_ERR_BAD_PADDING` is returned for: `=` as the first or second symbol of
   a quantum (for example `=AAA`, `A=AA`, `Q===`); a non-`=` symbol after an `=` inside
   a quantum (`QQ=A`); and any significant symbol after a padded quantum, even
   another `=` (`QQ==QUJD`, `QQ===`).
4. `B64_ERR_TRAILING_BITS`: when a quantum's first `=` arrives, the unused low
   bits of the symbol before it must be zero (the low 4 bits for `xx==`, the
   low 2 bits for `xxx=`). `QQ==` and `QUI=` are valid; `QR==` and `QUJ=` are
   rejected.
5. Input that ends inside a quantum (1 to 3 significant symbols left over) is
   `B64_ERR_TRUNCATED`. Padding is required in both alphabets. Empty input and
   input made only of `\r`/`\n` decode to zero bytes.

Decoding stops at the first error in input order. `*err_offset` is the
zero-based position of the offending byte, counted over every byte passed to
`b64_decode_update` since `b64_decoder_init` (ignored `\r`/`\n` count, and
earlier update calls count). For `B64_ERR_BAD_PADDING` and
`B64_ERR_TRAILING_BITS` that is the byte at which the input first stops being
a valid prefix: `Q===` reports 1, `QQ=A` reports 3, `QQ==QUJD` reports 4,
`QR==` reports 2, `QUJ=` reports 3. For `B64_ERR_BAD_CHAR` it is the invalid
byte itself: `QUJD\nQU J` reports 7 (the space; the ignored `\n` counts). For
`B64_ERR_TRUNCATED` it is the total number of bytes passed to the update
calls (`QUJDQQ` reports 6). After a data error the decoder must be
re-initialised before reuse.

- `b64_decoder_init(dec, flags)`: resets `dec` to an empty state.
- `b64_decode_update(dec, in, in_len, out, out_cap, &out_len, &err_offset)`:
  let `q` be the number of significant symbols received since the last
  completed quantum (0 to 3). The required capacity is
  `3 * floor((q + in_len) / 4)`; `B64_ERR_OVERFLOW` if `q + in_len` does not
  fit in `size_t`. Each completed quantum writes 3, 2 (`xxx=`), or 1 (`xx==`)
  bytes. Splitting the input into chunks of any sizes must produce the same
  output and the same error status and offset as one call.
- `b64_decode_final(dec, &err_offset)`: returns `B64_ERR_TRUNCATED` when 1 to
  3 significant symbols are left over, otherwise `B64_OK`. `NULL` `dec` gives
  `B64_ERR_INVALID_ARG`.
- `b64_decode(in, in_len, flags, out, out_cap, &out_len, &err_offset)`:
  one-shot. Required capacity is `b64_decoded_max_len(in_len)`.

### Examples

| Bytes | Standard | URL-safe |
|---|---|---|
| (empty) | (empty) | (empty) |
| `f` | `Zg==` | `Zg==` |
| `fo` | `Zm8=` | `Zm8=` |
| `foo` | `Zm9v` | `Zm9v` |
| `foobar` | `Zm9vYmFy` | `Zm9vYmFy` |
| `0xFB 0xFF` | `+/8=` | `-_8=` |
