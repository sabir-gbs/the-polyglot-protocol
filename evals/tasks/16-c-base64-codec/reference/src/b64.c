/*
 * Streaming RFC 4648 base64 encoder and strict decoder.
 *
 * Ownership: the codec never allocates; callers own every buffer.
 * Thread safety: an encoder or decoder must not be shared between threads
 * without external locking; distinct instances are independent.
 */
#include "b64.h"

#include <stdckdint.h>
#include <string.h>

/*
 * Reverse lookup tables hold (6-bit value + 1) so that the zero default of
 * every unlisted byte means "not in the alphabet".
 */
#define B64_INVALID 0u
#define B64_PAD 65u  /* the padding symbol '=' */
#define B64_SKIP 66u /* CR and LF, which the decoder ignores */

#define B64_COMMON_REVERSE \
    ['A'] = 1, ['B'] = 2, ['C'] = 3, ['D'] = 4, ['E'] = 5, ['F'] = 6, ['G'] = 7, ['H'] = 8, \
    ['I'] = 9, ['J'] = 10, ['K'] = 11, ['L'] = 12, ['M'] = 13, ['N'] = 14, ['O'] = 15, ['P'] = 16, \
    ['Q'] = 17, ['R'] = 18, ['S'] = 19, ['T'] = 20, ['U'] = 21, ['V'] = 22, ['W'] = 23, ['X'] = 24, \
    ['Y'] = 25, ['Z'] = 26, ['a'] = 27, ['b'] = 28, ['c'] = 29, ['d'] = 30, ['e'] = 31, ['f'] = 32, \
    ['g'] = 33, ['h'] = 34, ['i'] = 35, ['j'] = 36, ['k'] = 37, ['l'] = 38, ['m'] = 39, ['n'] = 40, \
    ['o'] = 41, ['p'] = 42, ['q'] = 43, ['r'] = 44, ['s'] = 45, ['t'] = 46, ['u'] = 47, ['v'] = 48, \
    ['w'] = 49, ['x'] = 50, ['y'] = 51, ['z'] = 52, ['0'] = 53, ['1'] = 54, ['2'] = 55, ['3'] = 56, \
    ['4'] = 57, ['5'] = 58, ['6'] = 59, ['7'] = 60, ['8'] = 61, ['9'] = 62, \
    ['='] = B64_PAD, ['\r'] = B64_SKIP, ['\n'] = B64_SKIP

static const char STD_ALPHABET[64] = {
    'A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'J', 'K', 'L', 'M', 'N', 'O', 'P',
    'Q', 'R', 'S', 'T', 'U', 'V', 'W', 'X', 'Y', 'Z', 'a', 'b', 'c', 'd', 'e', 'f',
    'g', 'h', 'i', 'j', 'k', 'l', 'm', 'n', 'o', 'p', 'q', 'r', 's', 't', 'u', 'v',
    'w', 'x', 'y', 'z', '0', '1', '2', '3', '4', '5', '6', '7', '8', '9', '+', '/',
};

static const char URL_ALPHABET[64] = {
    'A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'J', 'K', 'L', 'M', 'N', 'O', 'P',
    'Q', 'R', 'S', 'T', 'U', 'V', 'W', 'X', 'Y', 'Z', 'a', 'b', 'c', 'd', 'e', 'f',
    'g', 'h', 'i', 'j', 'k', 'l', 'm', 'n', 'o', 'p', 'q', 'r', 's', 't', 'u', 'v',
    'w', 'x', 'y', 'z', '0', '1', '2', '3', '4', '5', '6', '7', '8', '9', '-', '_',
};

static const uint8_t STD_REVERSE[256] = { B64_COMMON_REVERSE, ['+'] = 63, ['/'] = 64 };
static const uint8_t URL_REVERSE[256] = { B64_COMMON_REVERSE, ['-'] = 63, ['_'] = 64 };

static bool flags_valid(unsigned flags) {
    return (flags & ~B64_URLSAFE) == 0u;
}

static const char *alphabet_for(unsigned flags) {
    return (flags & B64_URLSAFE) != 0u ? URL_ALPHABET : STD_ALPHABET;
}

b64_status b64_encoded_len(size_t in_len, size_t *out_len) {
    if (out_len == NULL) {
        return B64_ERR_INVALID_ARG;
    }
    *out_len = 0;
    /* ceil(in_len / 3) without the in_len + 2 overflow trap. */
    size_t groups = in_len / 3u + (in_len % 3u != 0u ? 1u : 0u);
    size_t total = 0;
    if (ckd_mul(&total, groups, (size_t)4u)) {
        return B64_ERR_OVERFLOW;
    }
    *out_len = total;
    return B64_OK;
}

size_t b64_decoded_max_len(size_t in_len) {
    /* Divide first: 3 * (SIZE_MAX / 4) always fits. */
    return (in_len / 4u) * 3u;
}

b64_status b64_encoder_init(b64_encoder *enc, unsigned flags) {
    if (enc == NULL || !flags_valid(flags)) {
        return B64_ERR_INVALID_ARG;
    }
    enc->flags = flags;
    enc->tail[0] = 0;
    enc->tail[1] = 0;
    enc->tail_len = 0;
    return B64_OK;
}

/* Encode one full 3-byte group into 4 symbols. */
static void encode_group(const char *alphabet, uint8_t b0, uint8_t b1, uint8_t b2, char *out) {
    uint32_t v = ((uint32_t)b0 << 16) | ((uint32_t)b1 << 8) | (uint32_t)b2;
    out[0] = alphabet[(v >> 18) & 0x3Fu];
    out[1] = alphabet[(v >> 12) & 0x3Fu];
    out[2] = alphabet[(v >> 6) & 0x3Fu];
    out[3] = alphabet[v & 0x3Fu];
}

b64_status b64_encode_update(b64_encoder *enc, const uint8_t *in, size_t in_len,
                             char *out, size_t out_cap, size_t *out_len) {
    if (out_len != NULL) {
        *out_len = 0;
    }
    if (enc == NULL || out_len == NULL || (in == NULL && in_len != 0u) ||
        (out == NULL && out_cap != 0u) || enc->tail_len > 2u) {
        return B64_ERR_INVALID_ARG;
    }
    /* Size check happens before any byte is read or written. */
    size_t avail = 0;
    size_t required = 0;
    if (ckd_add(&avail, enc->tail_len, in_len) ||
        ckd_mul(&required, avail / 3u, (size_t)4u)) {
        return B64_ERR_OVERFLOW;
    }
    if (out_cap < required) {
        *out_len = required;
        return B64_ERR_BUFFER_TOO_SMALL;
    }

    const char *alphabet = alphabet_for(enc->flags);
    size_t pos = 0;
    size_t written = 0;

    /* Complete a group started by an earlier call. */
    if (enc->tail_len > 0u && avail >= 3u) {
        uint8_t group[3];
        size_t have = enc->tail_len;
        memcpy(group, enc->tail, have);
        while (have < 3u) {
            group[have++] = in[pos++];
        }
        encode_group(alphabet, group[0], group[1], group[2], out + written);
        written += 4u;
        enc->tail_len = 0;
    }

    /* Bulk path: whole groups straight from the input. */
    while (enc->tail_len == 0u && in_len - pos >= 3u) {
        encode_group(alphabet, in[pos], in[pos + 1u], in[pos + 2u], out + written);
        pos += 3u;
        written += 4u;
    }

    /* Keep the 0..2 leftover bytes for the next call. */
    while (pos < in_len) {
        enc->tail[enc->tail_len++] = in[pos++];
    }
    *out_len = written;
    return B64_OK;
}

b64_status b64_encode_final(b64_encoder *enc, char *out, size_t out_cap, size_t *out_len) {
    if (out_len != NULL) {
        *out_len = 0;
    }
    if (enc == NULL || out_len == NULL || (out == NULL && out_cap != 0u) ||
        enc->tail_len > 2u) {
        return B64_ERR_INVALID_ARG;
    }
    if (enc->tail_len == 0u) {
        return B64_OK;
    }
    if (out_cap < 4u) {
        *out_len = 4u;
        return B64_ERR_BUFFER_TOO_SMALL;
    }
    const char *alphabet = alphabet_for(enc->flags);
    uint8_t b1 = enc->tail_len == 2u ? enc->tail[1] : 0u;
    encode_group(alphabet, enc->tail[0], b1, 0u, out);
    out[3] = '=';
    if (enc->tail_len == 1u) {
        out[2] = '=';
    }
    enc->tail_len = 0;
    *out_len = 4u;
    return B64_OK;
}

b64_status b64_decoder_init(b64_decoder *dec, unsigned flags) {
    if (dec == NULL || !flags_valid(flags)) {
        return B64_ERR_INVALID_ARG;
    }
    memset(dec->quad, 0, sizeof dec->quad);
    dec->flags = flags;
    dec->quad_len = 0;
    dec->pad_len = 0;
    dec->finished = false;
    dec->consumed = 0;
    return B64_OK;
}

/* Write the bytes of a completed quantum; returns how many were written. */
static size_t flush_quantum(const b64_decoder *dec, uint8_t *out) {
    uint32_t v = ((uint32_t)dec->quad[0] << 18) | ((uint32_t)dec->quad[1] << 12) |
                 ((uint32_t)dec->quad[2] << 6) | (uint32_t)dec->quad[3];
    size_t n = 3u - dec->pad_len;
    out[0] = (uint8_t)(v >> 16);
    if (n > 1u) {
        out[1] = (uint8_t)(v >> 8);
    }
    if (n > 2u) {
        out[2] = (uint8_t)v;
    }
    return n;
}

/*
 * Accept one significant symbol (6-bit value or B64_PAD) into the quantum.
 * Returns B64_OK or the structural error for this symbol.
 */
static b64_status accept_symbol(b64_decoder *dec, uint8_t sym) {
    if (dec->finished) {
        return B64_ERR_BAD_PADDING; /* anything after a padded quantum */
    }
    size_t q = dec->quad_len;
    if (sym == B64_PAD) {
        if (q < 2u) {
            return B64_ERR_BAD_PADDING; /* '=' in position 0 or 1 */
        }
        if (dec->pad_len == 0u) {
            /* First '=': the unused low bits of the previous symbol must be 0. */
            uint8_t unused_mask = q == 2u ? 0x0Fu : 0x03u;
            if ((dec->quad[q - 1u] & unused_mask) != 0u) {
                return B64_ERR_TRAILING_BITS;
            }
        }
        dec->quad[q] = 0;
        dec->pad_len++;
        dec->quad_len = q + 1u;
        return B64_OK;
    }
    if (dec->pad_len > 0u) {
        return B64_ERR_BAD_PADDING; /* data symbol after '=' inside a quantum */
    }
    dec->quad[q] = sym;
    dec->quad_len = q + 1u;
    return B64_OK;
}

b64_status b64_decode_update(b64_decoder *dec, const char *in, size_t in_len,
                             uint8_t *out, size_t out_cap, size_t *out_len,
                             size_t *err_offset) {
    if (out_len != NULL) {
        *out_len = 0;
    }
    if (err_offset != NULL) {
        *err_offset = 0;
    }
    if (dec == NULL || out_len == NULL || (in == NULL && in_len != 0u) ||
        (out == NULL && out_cap != 0u) || dec->quad_len > 3u) {
        return B64_ERR_INVALID_ARG;
    }
    /* Worst case: every input byte is a significant symbol. */
    size_t symbols = 0;
    if (ckd_add(&symbols, dec->quad_len, in_len)) {
        return B64_ERR_OVERFLOW;
    }
    size_t required = (symbols / 4u) * 3u;
    if (out_cap < required) {
        *out_len = required;
        return B64_ERR_BUFFER_TOO_SMALL;
    }

    const uint8_t *table = (dec->flags & B64_URLSAFE) != 0u ? URL_REVERSE : STD_REVERSE;
    size_t written = 0;
    for (size_t i = 0; i < in_len; i++) {
        uint8_t sym = table[(unsigned char)in[i]];
        b64_status st = B64_OK;
        if (sym == B64_SKIP) {
            continue;
        }
        if (sym == B64_INVALID) {
            st = B64_ERR_BAD_CHAR;
        } else {
            st = accept_symbol(dec, sym == B64_PAD ? B64_PAD : (uint8_t)(sym - 1u));
        }
        if (st != B64_OK) {
            /* Offsets count every byte since init, across update calls. */
            if (err_offset != NULL) {
                *err_offset = dec->consumed + i;
            }
            /* Quanta completed before the error stay written and reported. */
            *out_len = written;
            return st;
        }
        if (dec->quad_len == 4u) {
            written += flush_quantum(dec, out + written);
            dec->finished = dec->pad_len > 0u;
            dec->quad_len = 0;
            dec->pad_len = 0;
        }
    }
    dec->consumed += in_len;
    *out_len = written;
    return B64_OK;
}

b64_status b64_decode_final(b64_decoder *dec, size_t *err_offset) {
    if (err_offset != NULL) {
        *err_offset = 0;
    }
    if (dec == NULL) {
        return B64_ERR_INVALID_ARG;
    }
    if (dec->quad_len != 0u) {
        if (err_offset != NULL) {
            *err_offset = dec->consumed;
        }
        return B64_ERR_TRUNCATED;
    }
    return B64_OK;
}

b64_status b64_encode(const uint8_t *in, size_t in_len, unsigned flags,
                      char *out, size_t out_cap, size_t *out_len) {
    if (out_len != NULL) {
        *out_len = 0;
    }
    if (out_len == NULL || (in == NULL && in_len != 0u) ||
        (out == NULL && out_cap != 0u) || !flags_valid(flags)) {
        return B64_ERR_INVALID_ARG;
    }
    size_t required = 0;
    b64_status st = b64_encoded_len(in_len, &required);
    if (st != B64_OK) {
        return st;
    }
    if (out_cap < required) {
        *out_len = required;
        return B64_ERR_BUFFER_TOO_SMALL;
    }
    /*
     * Encode from the last group to the first, reading each group before
     * writing its symbols. Group g is written to out[4g, 4g + 4), which only
     * overlaps input bytes of group g itself or of later groups, so this also
     * works in place (in == out).
     */
    const char *alphabet = alphabet_for(flags);
    size_t groups = in_len / 3u;
    size_t rest = in_len % 3u;
    if (rest != 0u) {
        uint8_t b0 = in[groups * 3u];
        uint8_t b1 = rest == 2u ? in[groups * 3u + 1u] : 0u;
        char *dst = out + groups * 4u;
        encode_group(alphabet, b0, b1, 0u, dst);
        dst[3] = '=';
        if (rest == 1u) {
            dst[2] = '=';
        }
    }
    for (size_t g = groups; g > 0u; g--) {
        const uint8_t *src = in + (g - 1u) * 3u;
        encode_group(alphabet, src[0], src[1], src[2], out + (g - 1u) * 4u);
    }
    *out_len = required;
    return B64_OK;
}

b64_status b64_decode(const char *in, size_t in_len, unsigned flags,
                      uint8_t *out, size_t out_cap, size_t *out_len,
                      size_t *err_offset) {
    if (out_len != NULL) {
        *out_len = 0;
    }
    if (err_offset != NULL) {
        *err_offset = 0;
    }
    if (out_len == NULL || (in == NULL && in_len != 0u) ||
        (out == NULL && out_cap != 0u) || !flags_valid(flags)) {
        return B64_ERR_INVALID_ARG;
    }
    size_t required = b64_decoded_max_len(in_len);
    if (out_cap < required) {
        *out_len = required;
        return B64_ERR_BUFFER_TOO_SMALL;
    }
    /*
     * Reading starts at in[0] with no held symbols, so the write position
     * never passes the read position: decoding in place (out == in) works.
     */
    b64_decoder dec;
    size_t written = 0;
    b64_status st = b64_decoder_init(&dec, flags);
    if (st == B64_OK) {
        st = b64_decode_update(&dec, in, in_len, out, out_cap, &written, err_offset);
    }
    if (st == B64_OK) {
        st = b64_decode_final(&dec, err_offset);
    }
    /* On a data error the bytes of the quanta completed before it count. */
    *out_len = written;
    return st;
}
