# Task 16: C23 Streaming Base64 Codec (RFC 4648, Strict Decode)

## Public Contract

Implement `src/b64.c` against the frozen public header `include/b64.h`
(locked; do not modify `include/b64.h` or `include/test_check.h`) and add unit
tests in `tests/test_b64.c` (a `main` that uses `CHECK` from `test_check.h`).
The code must build with
`gcc -std=c23 -Wall -Wextra -Werror -Wpedantic -Wshadow -Wconversion` and run
clean under `-fsanitize=address,undefined -fno-sanitize-recover=all` (no leaks,
no out-of-bounds access, no undefined behaviour).
Do not allocate memory in the codec; callers own every buffer. Do not use
`strcpy`, `strcat`, `sprintf`, `gets`, or pointer casts such as
`*(uint32_t *)p` on byte buffers.

A function may read only `in[0]` to `in[in_len - 1]` and may write only
`out[0]` to `out[out_cap - 1]`. Input is not NUL-terminated.

### Alphabets and output format

- Standard alphabet (flags `0`): `A`-`Z`, `a`-`z`, `0`-`9`, `+`, `/`.
- URL-safe alphabet (flag `B64_URLSAFE`): the same, but `-` and `_` replace
  `+` and `/`.
- Encoded output always ends with `=` padding to a multiple of 4 symbols, in
  both alphabets. Encoded output is never NUL-terminated.
- Any flag bit other than `B64_URLSAFE` makes `b64_encoder_init`,
  `b64_decoder_init`, `b64_encode`, and `b64_decode` return
  `B64_ERR_INVALID_ARG`.

### Arguments, status precedence, and output length

Every function that takes `out_len` sets `*out_len = 0` on entry when
`out_len` is not `NULL`; every function that takes `err_offset` sets
`*err_offset = 0` on entry when it is not `NULL`. This happens even when the
function then returns `B64_ERR_INVALID_ARG`.

When several statuses apply, the first one in this list is returned:

1. `B64_ERR_INVALID_ARG`: `enc`/`dec` is `NULL`; `out_len` is `NULL`;
   `in == NULL` while `in_len > 0`; `out == NULL` while `out_cap > 0`; unknown
   flag bits. `in` may be `NULL` when `in_len == 0`, `out` may be `NULL` when
   `out_cap == 0`, and `err_offset` may always be `NULL`.
2. `B64_ERR_OVERFLOW`: a size the call depends on does not fit in `size_t`.
   For the update functions this includes the number of held bytes or
   symbols plus `in_len`, and the required capacity computed from that sum.
3. `B64_ERR_BUFFER_TOO_SMALL`: `out_cap` is below the call's required
   capacity (defined per function below). `*out_len` is then set to that
   required capacity.
4. Data errors (decoder only): see "Strict decoding".

`B64_ERR_OVERFLOW` and `B64_ERR_BUFFER_TOO_SMALL` depend only on the lengths
and the encoder or decoder state. They are decided before any byte of `in` is
read or any byte of `out` is written, and they leave the encoder or decoder
unchanged, so the same call can be retried with a bigger buffer. A caller may
pass an `in_len` far larger than its real buffer just to ask for the required
size. After `B64_ERR_INVALID_ARG` and `B64_ERR_OVERFLOW`, `*out_len` is `0`.

Size arithmetic must be exact for every `size_t` value: a result that fits is
exact (also above 4 GiB on 64-bit hosts), and a result that does not fit gives
`B64_ERR_OVERFLOW`. Nothing may wrap around.

On success `*out_len` is the number of bytes written to `out`, and
`*err_offset` is `0`. `*err_offset` receives a position only for data errors;
for every other status it stays `0`.

### Length functions

- `b64_encoded_len(in_len, &n)`: `n` is the padded encoded length of `in_len`
  bytes (4 symbols for every started group of 3 bytes). Returns
  `B64_ERR_OVERFLOW` with `n = 0` when that length does not fit in `size_t`,
  and `B64_ERR_INVALID_ARG` for a `NULL` `out_len`.
- `b64_decoded_max_len(in_len)`: 3 bytes for every complete group of 4 input
  bytes. Defined for every `size_t` value.

### Streaming encoder

- `b64_encoder_init(enc, flags)`: resets `enc` to an empty state.
- `b64_encode_update(enc, in, in_len, out, out_cap, &out_len)`: the encoder
  holds 0 to 2 input bytes between calls. The call encodes every complete
  3-byte group formed by the held bytes followed by `in`, and holds the bytes
  that are left over. The required capacity is the number of symbols the call
  writes. Splitting the input into chunks of any sizes must produce the same
  concatenated output as one call.
- `b64_encode_final(enc, out, out_cap, &out_len)`: writes the padded last
  group for the held bytes (4 symbols), or nothing when no bytes are held. The
  required capacity is the number of symbols it writes. After success the
  encoder is empty and can be reused with the same flags.
- `b64_encode(in, in_len, flags, out, out_cap, &out_len)`: one-shot. The
  required capacity is `b64_encoded_len(in_len)`.

### Strict decoding

- `\r` (0x0D) and `\n` (0x0A) are ignored everywhere, including between or
  after `=` symbols. No other whitespace is allowed.
- Any other byte that is neither in the selected alphabet nor `=` is
  `B64_ERR_BAD_CHAR`. This includes the other alphabet's two symbols and bytes
  0x80 to 0xFF.
- Alphabet symbols and `=` are significant and are grouped into quanta of 4.
  Valid quanta are `xxxx`, `xxx=`, and `xx==`. Anything else is
  `B64_ERR_BAD_PADDING`, and so is any significant symbol after a padded
  quantum (even another `=`).
- `B64_ERR_TRAILING_BITS`: in a padded quantum, the unused low bits of the
  last symbol before the first `=` must be zero. This is checked when that
  first `=` arrives. `QQ==` and `QUI=` are valid; `QR==` and `QUJ=` are not.
- Input that ends inside a quantum is `B64_ERR_TRUNCATED`. Padding is required
  in both alphabets. Empty input, and input made only of `\r` and `\n`, decode
  to zero bytes.

Decoding stops at the first error in input order; a byte that is not allowed
anywhere (`B64_ERR_BAD_CHAR`) is reported as such even after padding.
`*err_offset` is the zero-based position of the offending byte, counted over
every byte passed to `b64_decode_update` since `b64_decoder_init` (ignored
`\r`/`\n` count, and earlier update calls count). For `B64_ERR_BAD_PADDING`
and `B64_ERR_TRAILING_BITS` it is the first byte at which the input stops
being a valid prefix; for `B64_ERR_TRUNCATED` it is the total number of bytes
passed to the update calls. Examples: `Q===` gives `B64_ERR_BAD_PADDING` at 1,
`QQ==QUJD` gives `B64_ERR_BAD_PADDING` at 4, `QUJ=` gives
`B64_ERR_TRAILING_BITS` at 3, `QUJD\nQU J` gives `B64_ERR_BAD_CHAR` at 7, and
`QUJDQQ` gives `B64_ERR_TRUNCATED` at 6.

Output written before a data error is kept and reported: when
`b64_decode_update` returns a data error, the bytes of every quantum that was
completed in this call before the offending byte are in `out`, and `*out_len`
is their number. After a data error the decoder must be re-initialised before
reuse.

- `b64_decoder_init(dec, flags)`: resets `dec` to an empty state.
- `b64_decode_update(dec, in, in_len, out, out_cap, &out_len, &err_offset)`:
  the decoder holds the 0 to 3 significant symbols of an unfinished quantum
  between calls. The required capacity is 3 bytes for every quantum that the
  held symbols plus `in` could complete if every byte of `in` were
  significant. A completed quantum writes 3, 2 (`xxx=`), or 1 (`xx==`) bytes.
  Splitting the input into chunks of any sizes must produce the same output,
  status, and offset as one call.
- `b64_decode_final(dec, &err_offset)`: returns `B64_ERR_TRUNCATED` when the
  decoder holds an unfinished quantum, otherwise `B64_OK`. `NULL` `dec` gives
  `B64_ERR_INVALID_ARG`.
- `b64_decode(in, in_len, flags, out, out_cap, &out_len, &err_offset)`:
  one-shot. The required capacity is `b64_decoded_max_len(in_len)`. On a data
  error (including `B64_ERR_TRUNCATED`), `*out_len` is the number of bytes
  decoded from the quanta completed before the error: `QUJDQQ==!` gives
  `B64_ERR_BAD_CHAR` at 8 with `*out_len == 4` (`ABCA` in `out`).

### In-place one-shot calls

`b64_encode` and `b64_decode` also work on a single buffer:

- `b64_encode(buf, n, flags, (char *)buf, cap, &len)`: the `n` input bytes are
  the start of the output buffer (`in` and `out` are the same address), and
  `cap` is the size of that buffer.
- `b64_decode((const char *)buf, n, flags, buf, cap, &len, &off)`: `in` and
  `out` are the same address.

The status, `*out_len`, `*err_offset`, and output bytes must be the same as
with separate buffers. A refused call leaves the buffer unchanged. No other overlap between `in` and `out` is supported,
and the streaming functions are never called with overlapping buffers.

### Examples

| Bytes | Standard | URL-safe |
|---|---|---|
| (empty) | (empty) | (empty) |
| `f` | `Zg==` | `Zg==` |
| `fo` | `Zm8=` | `Zm8=` |
| `foo` | `Zm9v` | `Zm9v` |
| `foobar` | `Zm9vYmFy` | `Zm9vYmFy` |
| `0xFB 0xFF` | `+/8=` | `-_8=` |
