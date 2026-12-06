#ifndef B64_H
#define B64_H
/*
 * Streaming RFC 4648 base64 encoder and strict decoder.
 *
 * Frozen public ABI: do not modify this header. See prompt.md for the full
 * behavior contract (output sizes, error precedence, error offsets).
 */
#include <stddef.h>
#include <stdint.h>

/* Flag: use the URL-safe alphabet ('-' and '_' instead of '+' and '/'). */
#define B64_URLSAFE 1u

typedef enum {
    B64_OK = 0,
    B64_ERR_INVALID_ARG = 1,      /* NULL pointer misuse or unknown flag bits */
    B64_ERR_OVERFLOW = 2,         /* a length computation does not fit in size_t */
    B64_ERR_BUFFER_TOO_SMALL = 3, /* out_cap is below the required capacity */
    B64_ERR_BAD_CHAR = 4,         /* byte outside the selected alphabet */
    B64_ERR_BAD_PADDING = 5,      /* '=' in a bad position, or data after padding */
    B64_ERR_TRAILING_BITS = 6,    /* non-zero unused bits before padding */
    B64_ERR_TRUNCATED = 7         /* input ended inside a 4-symbol quantum */
} b64_status;

/* Encoder state. Fields are internal; callers only pass the struct around. */
typedef struct {
    unsigned flags;
    uint8_t tail[2];  /* input bytes not yet encoded (0..2 used) */
    size_t tail_len;
} b64_encoder;

/* Decoder state. Fields are internal; callers only pass the struct around. */
typedef struct {
    unsigned flags;
    uint8_t quad[4];  /* 6-bit values of the current partial quantum */
    size_t quad_len;  /* significant symbols, '=' included, in the current quantum (0..3) */
    size_t pad_len;   /* how many of those symbols are '=' */
    bool finished;    /* a padded quantum has been completed */
    size_t consumed;  /* total input bytes accepted by update calls */
} b64_decoder;

/* Exact padded encoded size 4 * ceil(in_len / 3); B64_ERR_OVERFLOW if it does not fit. */
b64_status b64_encoded_len(size_t in_len, size_t *out_len);

/* Decode capacity bound 3 * (in_len / 4). Never overflows. */
size_t b64_decoded_max_len(size_t in_len);

b64_status b64_encoder_init(b64_encoder *enc, unsigned flags);
b64_status b64_encode_update(b64_encoder *enc, const uint8_t *in, size_t in_len,
                             char *out, size_t out_cap, size_t *out_len);
b64_status b64_encode_final(b64_encoder *enc, char *out, size_t out_cap, size_t *out_len);

b64_status b64_decoder_init(b64_decoder *dec, unsigned flags);
b64_status b64_decode_update(b64_decoder *dec, const char *in, size_t in_len,
                             uint8_t *out, size_t out_cap, size_t *out_len,
                             size_t *err_offset);
b64_status b64_decode_final(b64_decoder *dec, size_t *err_offset);

/* One-shot helpers: init + update + final. */
b64_status b64_encode(const uint8_t *in, size_t in_len, unsigned flags,
                      char *out, size_t out_cap, size_t *out_len);
b64_status b64_decode(const char *in, size_t in_len, unsigned flags,
                      uint8_t *out, size_t out_cap, size_t *out_len,
                      size_t *err_offset);

#endif
