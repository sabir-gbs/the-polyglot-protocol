/*
 * Grader-owned hidden tests for 16-c-base64-codec.
 *
 * Every test runs in its own forked child, so a crash, sanitizer abort, or
 * hang in one test is recorded as that test failing and the rest still run.
 * Checks never abort: a failing check prints its line and the test goes on.
 * Output contract: per-failure lines, then `HIDDEN_OK <nonce>` only when all
 * tests pass, then `EDGE_CASES <passed>/<total>` as the last stdout line.
 */
#define _POSIX_C_SOURCE 200809L
#include "b64.h"

#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

static const char *current_test = "";
static int check_failures = 0;

/* Count a failed check; returns 1 when its details should still be printed. */
static int note_failure(void) {
    check_failures++;
    if (check_failures == 4) {
        printf("  (further failed checks in %s not shown)\n", current_test);
    }
    return check_failures <= 3;
}

#define EXPECT(cond)                                                                  \
    do {                                                                              \
        if (!(cond) && note_failure()) {                                              \
            printf("  check failed in %s (line %d): %s\n", current_test, __LINE__,    \
                   #cond);                                                            \
        }                                                                             \
    } while (0)

/* Exact-size heap buffer so ASan catches any write past the stated capacity. */
static void *exact_alloc(size_t n) {
    void *p = malloc(n == 0u ? 1u : n);
    if (p == NULL) {
        printf("  out of memory in %s\n", current_test);
        exit(2);
    }
    return p;
}

/* Deterministic byte pattern; includes 0xFB/0xFF so '+' '/' '-' '_' appear. */
static void fill_pattern(uint8_t *buf, size_t n, uint32_t seed) {
    uint32_t x = seed;
    for (size_t i = 0; i < n; i++) {
        x = x * 1664525u + 1013904223u;
        buf[i] = (uint8_t)(x >> 24);
        if (i % 7u == 3u) {
            buf[i] = (uint8_t)(i % 2u == 0u ? 0xFBu : 0xFFu);
        }
    }
}

/* Exact-size heap copy of the input so ASan catches any read past in_len. */
static void *exact_copy(const void *src, size_t n) {
    void *p = exact_alloc(n);
    if (n > 0u) {
        memcpy(p, src, n);
    }
    return p;
}

/* One-shot encode with exact-size buffers; returns 1 when output matches. */
static int encode_matches(unsigned flags, const uint8_t *in, size_t n, const char *expected) {
    size_t need = 0;
    if (b64_encoded_len(n, &need) != B64_OK || need != strlen(expected)) {
        return 0;
    }
    uint8_t *src = exact_copy(in, n);
    char *out = exact_alloc(need);
    size_t got = 99;
    b64_status st = b64_encode(src, n, flags, out, need, &got);
    int ok = st == B64_OK && got == need && memcmp(out, expected, need) == 0;
    free(out);
    free(src);
    return ok;
}

/* One-shot decode with exact-size buffers; returns 1 when output matches. */
static int decode_matches(unsigned flags, const char *in, size_t n, const uint8_t *expected,
                          size_t expected_len) {
    size_t cap = b64_decoded_max_len(n);
    char *src = exact_copy(in, n);
    uint8_t *out = exact_alloc(cap);
    size_t got = 99;
    size_t off = 99;
    b64_status st = b64_decode(src, n, flags, out, cap, &got, &off);
    int ok = st == B64_OK && got == expected_len && off == 0u &&
             (expected_len == 0u || memcmp(out, expected, expected_len) == 0);
    free(out);
    free(src);
    return ok;
}

static int is_crlf(char c) {
    return c == '\r' || c == '\n';
}

/*
 * Streaming decode of `in` split at the ascending cut positions `cuts`
 * (zero-length pieces allowed). Every update call gets an exact-size copy of
 * its piece (NULL when empty) and an exact-capacity output buffer (NULL when
 * the capacity is 0). Output of every call, including the bytes a failing
 * call reports, is appended to `out`. Returns the first non-OK status (or the
 * final status) and its offset.
 */
static b64_status stream_decode_cuts(unsigned flags, const char *in, size_t n,
                                     const size_t *cuts, size_t ncuts, uint8_t *out,
                                     size_t out_size, size_t *out_total, size_t *err_off) {
    b64_decoder dec;
    *out_total = 0;
    *err_off = 0;
    if (b64_decoder_init(&dec, flags) != B64_OK) {
        return B64_ERR_INVALID_ARG;
    }
    size_t pending = 0; /* significant symbols since the last full quantum */
    size_t pos = 0;
    for (size_t c = 0; c <= ncuts; c++) {
        size_t end = c < ncuts ? cuts[c] : n;
        size_t len = end - pos;
        size_t cap = 3u * ((pending + len) / 4u);
        char *piece = len == 0u ? NULL : exact_copy(in + pos, len);
        uint8_t *buf = cap == 0u ? NULL : exact_alloc(cap);
        size_t got = 99;
        size_t off = 99;
        b64_status st = b64_decode_update(&dec, piece, len, buf, cap, &got, &off);
        if (got <= cap && *out_total + got <= out_size) {
            if (got > 0u) {
                memcpy(out + *out_total, buf, got);
            }
            *out_total += got;
        } else {
            *out_total = SIZE_MAX; /* impossible count: the caller's check fails */
        }
        free(buf);
        free(piece);
        if (st != B64_OK) {
            *err_off = off;
            return st;
        }
        for (size_t i = pos; i < end; i++) {
            if (!is_crlf(in[i])) {
                pending = (pending + 1u) % 4u;
            }
        }
        pos = end;
    }
    size_t off = 99;
    b64_status st = b64_decode_final(&dec, &off);
    *err_off = off;
    return st;
}

/* Streaming decode in fixed-size chunks; see stream_decode_cuts. */
static b64_status stream_decode(unsigned flags, const char *in, size_t n, size_t chunk,
                                uint8_t *out, size_t out_size, size_t *out_total,
                                size_t *err_off) {
    size_t cuts[512];
    size_t ncuts = 0;
    for (size_t pos = chunk; pos < n && ncuts < 512u; pos += chunk) {
        cuts[ncuts++] = pos;
    }
    return stream_decode_cuts(flags, in, n, cuts, ncuts, out, out_size, out_total, err_off);
}

/* Expect the same error and offset from one-shot and 1- and 3-byte streaming. */
static void expect_decode_error(int line, unsigned flags, const char *in, size_t n,
                                b64_status want, size_t want_off) {
    size_t cap = b64_decoded_max_len(n);
    char *src = exact_copy(in, n);
    uint8_t *out = exact_alloc(cap);
    size_t got = 99;
    size_t off = 99;
    b64_status st = b64_decode(src, n, flags, out, cap, &got, &off);
    free(out);
    free(src);
    if ((st != want || off != want_off) && note_failure()) {
        printf("  check failed in %s (line %d): one-shot decode gave status %d offset %zu, "
               "want status %d offset %zu\n",
               current_test, line, (int)st, off, (int)want, want_off);
    }
    const size_t chunks[2] = { 1u, 3u };
    for (size_t c = 0; c < 2u; c++) {
        uint8_t sink[64];
        size_t total = 0;
        size_t soff = 99;
        b64_status sst = stream_decode(flags, in, n, chunks[c], sink, sizeof sink, &total, &soff);
        if ((sst != want || soff != want_off) && note_failure()) {
            printf("  check failed in %s (line %d): %zu-byte streaming decode gave status %d "
                   "offset %zu, want status %d offset %zu\n",
                   current_test, line, chunks[c], (int)sst, soff, (int)want, want_off);
        }
    }
}

#define EXPECT_DECODE_ERROR(flags, lit, want, off) \
    expect_decode_error(__LINE__, (flags), (lit), sizeof(lit) - 1u, (want), (off))
#define LIT(s) (const uint8_t *)(s), sizeof(s) - 1u
#define TXT(s) (s), sizeof(s) - 1u

/* ---------------------------------------------------------------- core tests */

static void test_rfc4648_vectors_encode(void) {
    EXPECT(encode_matches(0u, LIT(""), ""));
    EXPECT(encode_matches(0u, LIT("f"), "Zg=="));
    EXPECT(encode_matches(0u, LIT("fo"), "Zm8="));
    EXPECT(encode_matches(0u, LIT("foo"), "Zm9v"));
    EXPECT(encode_matches(0u, LIT("foob"), "Zm9vYg=="));
    EXPECT(encode_matches(0u, LIT("fooba"), "Zm9vYmE="));
    EXPECT(encode_matches(0u, LIT("foobar"), "Zm9vYmFy"));
    EXPECT(encode_matches(B64_URLSAFE, LIT("foobar"), "Zm9vYmFy"));
}

static void test_rfc4648_vectors_decode(void) {
    EXPECT(decode_matches(0u, TXT("Zg=="), LIT("f")));
    EXPECT(decode_matches(0u, TXT("Zm8="), LIT("fo")));
    EXPECT(decode_matches(0u, TXT("Zm9v"), LIT("foo")));
    EXPECT(decode_matches(0u, TXT("Zm9vYg=="), LIT("foob")));
    EXPECT(decode_matches(0u, TXT("Zm9vYmE="), LIT("fooba")));
    EXPECT(decode_matches(0u, TXT("Zm9vYmFy"), LIT("foobar")));
    EXPECT(decode_matches(B64_URLSAFE, TXT("Zm9vYmFy"), LIT("foobar")));
}

static void test_all_byte_values_roundtrip(void) {
    uint8_t data[256];
    for (size_t i = 0; i < 256u; i++) {
        data[i] = (uint8_t)i;
    }
    const unsigned modes[2] = { 0u, B64_URLSAFE };
    for (size_t m = 0; m < 2u; m++) {
        size_t need = 0;
        EXPECT(b64_encoded_len(sizeof data, &need) == B64_OK && need == 344u);
        char *text = exact_alloc(344u);
        size_t got = 0;
        EXPECT(b64_encode(data, sizeof data, modes[m], text, 344u, &got) == B64_OK && got == 344u);
        EXPECT(decode_matches(modes[m], text, got, data, sizeof data));
        free(text);
    }
}

static void test_urlsafe_alphabet_output(void) {
    uint8_t data[300];
    fill_pattern(data, sizeof data, 7u);
    char text[400];
    size_t got = 0;
    EXPECT(b64_encode(data, sizeof data, B64_URLSAFE, text, sizeof text, &got) == B64_OK);
    EXPECT(got == 400u);
    int saw_url_symbol = 0;
    for (size_t i = 0; i < got; i++) {
        EXPECT(text[i] != '+' && text[i] != '/');
        saw_url_symbol |= text[i] == '-' || text[i] == '_';
    }
    EXPECT(saw_url_symbol);
    EXPECT(decode_matches(B64_URLSAFE, text, got, data, sizeof data));
}

static void test_encoded_len_small(void) {
    const size_t want[11] = { 0u, 4u, 4u, 4u, 8u, 8u, 8u, 12u, 12u, 12u, 16u };
    for (size_t n = 0; n <= 10u; n++) {
        size_t got = 99;
        EXPECT(b64_encoded_len(n, &got) == B64_OK && got == want[n]);
    }
    EXPECT(b64_decoded_max_len(0u) == 0u);
    EXPECT(b64_decoded_max_len(3u) == 0u);
    EXPECT(b64_decoded_max_len(4u) == 3u);
    EXPECT(b64_decoded_max_len(11u) == 6u);
}

/* ---------------------------------------------------------------- edge cases */

static void test_empty_input(void) {
    size_t n = 99;
    EXPECT(b64_encode(NULL, 0u, 0u, NULL, 0u, &n) == B64_OK && n == 0u);
    b64_encoder enc;
    EXPECT(b64_encoder_init(&enc, 0u) == B64_OK);
    n = 99;
    EXPECT(b64_encode_update(&enc, NULL, 0u, NULL, 0u, &n) == B64_OK && n == 0u);
    n = 99;
    EXPECT(b64_encode_final(&enc, NULL, 0u, &n) == B64_OK && n == 0u);
    size_t off = 99;
    n = 99;
    EXPECT(b64_decode(NULL, 0u, 0u, NULL, 0u, &n, &off) == B64_OK && n == 0u && off == 0u);
    EXPECT(decode_matches(0u, TXT("\r\n\r\n"), NULL, 0u));
    EXPECT(decode_matches(B64_URLSAFE, TXT("\n"), NULL, 0u));
    b64_decoder dec;
    EXPECT(b64_decoder_init(&dec, 0u) == B64_OK);
    off = 99;
    EXPECT(b64_decode_final(&dec, &off) == B64_OK && off == 0u);
}

/* Streaming encode of `n` bytes as one update, then final; checks the tail. */
static void check_tail(size_t n, size_t final_len, const char *final_suffix) {
    uint8_t data[16];
    fill_pattern(data, n, (uint32_t)n);
    b64_encoder enc;
    EXPECT(b64_encoder_init(&enc, 0u) == B64_OK);
    size_t body_cap = 4u * (n / 3u);
    char *body = exact_alloc(body_cap);
    size_t got = 99;
    EXPECT(b64_encode_update(&enc, data, n, body, body_cap, &got) == B64_OK && got == body_cap);
    char *last = exact_alloc(final_len);
    size_t last_got = 99;
    EXPECT(b64_encode_final(&enc, final_len == 0u ? NULL : last, final_len, &last_got) == B64_OK);
    EXPECT(last_got == final_len);
    size_t suffix = strlen(final_suffix);
    EXPECT(final_len == 0u || memcmp(last + 4u - suffix, final_suffix, suffix) == 0);
    EXPECT(final_len == 0u || last[4u - suffix - 1u] != '=');

    char joined[32];
    memcpy(joined, body, got);
    memcpy(joined + got, last, last_got);
    EXPECT(decode_matches(0u, joined, got + last_got, data, n));
    free(body);
    free(last);
}

static void test_tail_one_byte(void) {
    check_tail(1u, 4u, "==");
    check_tail(4u, 4u, "==");
    check_tail(10u, 4u, "==");
    EXPECT(encode_matches(0u, LIT("\xff"), "/w=="));
}

static void test_tail_two_bytes(void) {
    check_tail(2u, 4u, "=");
    check_tail(5u, 4u, "=");
    check_tail(11u, 4u, "=");
    EXPECT(encode_matches(B64_URLSAFE, LIT("\xfb\xff"), "-_8="));
}

static void test_tail_three_bytes(void) {
    check_tail(3u, 0u, "");
    check_tail(6u, 0u, "");
    check_tail(12u, 0u, "");
    EXPECT(encode_matches(0u, LIT("\xfb\xef\xbe"), "++++"));
}

/* Chunked encode and decode must match one-shot results for both alphabets. */
static void check_chunk_size(size_t chunk) {
    enum { N = 61 };
    const unsigned modes[2] = { 0u, B64_URLSAFE };
    for (size_t m = 0; m < 2u; m++) {
        uint8_t data[N];
        fill_pattern(data, N, (uint32_t)(chunk * 31u + m));
        size_t need = 0;
        EXPECT(b64_encoded_len(N, &need) == B64_OK && need == 84u);
        char *whole = exact_alloc(need);
        size_t whole_len = 0;
        EXPECT(b64_encode(data, N, modes[m], whole, need, &whole_len) == B64_OK);

        b64_encoder enc;
        EXPECT(b64_encoder_init(&enc, modes[m]) == B64_OK);
        char streamed[96];
        size_t total = 0;
        size_t held = 0;
        for (size_t pos = 0; pos < N; pos += chunk) {
            size_t len = N - pos < chunk ? N - pos : chunk;
            size_t cap = 4u * ((held + len) / 3u);
            char *buf = exact_alloc(cap);
            size_t got = 99;
            b64_status st = b64_encode_update(&enc, data + pos, len, buf, cap, &got);
            EXPECT(st == B64_OK && got == cap);
            if (st == B64_OK && got == cap && total + got <= sizeof streamed) {
                memcpy(streamed + total, buf, got);
                total += got;
            }
            held = (held + len) % 3u;
            free(buf);
        }
        char *last = exact_alloc(4u);
        size_t got = 99;
        EXPECT(b64_encode_final(&enc, last, 4u, &got) == B64_OK && got == 4u);
        if (got == 4u && total + 4u <= sizeof streamed) {
            memcpy(streamed + total, last, 4u);
            total += 4u;
        }
        free(last);
        EXPECT(total == whole_len && memcmp(streamed, whole, whole_len) == 0);

        /* Decode the text with CRLF line breaks every 16 symbols, in chunks. */
        char wrapped[128];
        size_t wlen = 0;
        for (size_t i = 0; i < whole_len; i++) {
            if (i > 0u && i % 16u == 0u) {
                wrapped[wlen++] = '\r';
                wrapped[wlen++] = '\n';
            }
            wrapped[wlen++] = whole[i];
        }
        uint8_t back[N + 8];
        size_t back_len = 0;
        size_t off = 99;
        b64_status st = stream_decode(modes[m], wrapped, wlen, chunk, back, sizeof back,
                                      &back_len, &off);
        EXPECT(st == B64_OK && off == 0u);
        EXPECT(back_len == N && memcmp(back, data, N) == 0);
        free(whole);
    }
}

static void test_chunk_boundary_1(void) { check_chunk_size(1u); }
static void test_chunk_boundary_2(void) { check_chunk_size(2u); }
static void test_chunk_boundary_3(void) { check_chunk_size(3u); }
static void test_chunk_boundary_4(void) { check_chunk_size(4u); }
static void test_chunk_boundary_5(void) { check_chunk_size(5u); }
static void test_chunk_boundary_6(void) { check_chunk_size(6u); }
static void test_chunk_boundary_7(void) { check_chunk_size(7u); }

static void test_bad_padding(void) {
    EXPECT_DECODE_ERROR(0u, "Q===", B64_ERR_BAD_PADDING, 1u);
    EXPECT_DECODE_ERROR(0u, "=QQQ", B64_ERR_BAD_PADDING, 0u);
    EXPECT_DECODE_ERROR(0u, "Q=", B64_ERR_BAD_PADDING, 1u);
    EXPECT_DECODE_ERROR(0u, "QQ=A", B64_ERR_BAD_PADDING, 3u);
    EXPECT_DECODE_ERROR(0u, "QQ===", B64_ERR_BAD_PADDING, 4u);
    EXPECT_DECODE_ERROR(0u, "====", B64_ERR_BAD_PADDING, 0u);
    EXPECT_DECODE_ERROR(B64_URLSAFE, "QUJD=", B64_ERR_BAD_PADDING, 4u);
}

static void test_padding_in_middle(void) {
    EXPECT_DECODE_ERROR(0u, "QQ==QUJD", B64_ERR_BAD_PADDING, 4u);
    EXPECT_DECODE_ERROR(0u, "QUI=QUJD", B64_ERR_BAD_PADDING, 4u);
    EXPECT_DECODE_ERROR(0u, "A=AA", B64_ERR_BAD_PADDING, 1u);
    EXPECT_DECODE_ERROR(0u, "QUJD=QUJ", B64_ERR_BAD_PADDING, 4u);
    EXPECT_DECODE_ERROR(0u, "QQ==\r\nQQ==", B64_ERR_BAD_PADDING, 6u);
    EXPECT_DECODE_ERROR(B64_URLSAFE, "QUI=Zg==", B64_ERR_BAD_PADDING, 4u);
}

static void test_trailing_bits(void) {
    EXPECT_DECODE_ERROR(0u, "QR==", B64_ERR_TRAILING_BITS, 2u);
    EXPECT_DECODE_ERROR(0u, "QUJ=", B64_ERR_TRAILING_BITS, 3u);
    EXPECT_DECODE_ERROR(0u, "Zh==", B64_ERR_TRAILING_BITS, 2u);
    EXPECT_DECODE_ERROR(0u, "QUJDQR==", B64_ERR_TRAILING_BITS, 6u);
    EXPECT_DECODE_ERROR(B64_URLSAFE, "-_9=", B64_ERR_TRAILING_BITS, 3u);
    EXPECT(decode_matches(0u, TXT("QQ=="), LIT("A")));
    EXPECT(decode_matches(0u, TXT("QUI="), LIT("AB")));
}

static void test_bad_char_offset(void) {
    EXPECT_DECODE_ERROR(0u, "QUJD!", B64_ERR_BAD_CHAR, 4u);
    EXPECT_DECODE_ERROR(0u, "QU\x80" "D", B64_ERR_BAD_CHAR, 2u);
    EXPECT_DECODE_ERROR(0u, "\xffQUJ", B64_ERR_BAD_CHAR, 0u);
    EXPECT_DECODE_ERROR(0u, "QUJ@", B64_ERR_BAD_CHAR, 3u);
    EXPECT_DECODE_ERROR(0u, "QQ==!", B64_ERR_BAD_CHAR, 4u);
    EXPECT_DECODE_ERROR(0u, "QUJD\0QUJD", B64_ERR_BAD_CHAR, 4u);
    EXPECT_DECODE_ERROR(0u, "QU.D", B64_ERR_BAD_CHAR, 2u);
}

static void test_error_offset_across_updates(void) {
    EXPECT_DECODE_ERROR(0u, "QUJDQUJD\nQU*D", B64_ERR_BAD_CHAR, 11u);
    EXPECT_DECODE_ERROR(0u, "QUJD\r\nQUJD\r\nQR==", B64_ERR_TRAILING_BITS, 14u);
    /* Offsets keep counting across separate update calls. */
    b64_decoder dec;
    EXPECT(b64_decoder_init(&dec, 0u) == B64_OK);
    uint8_t out[8];
    size_t got = 99;
    size_t off = 99;
    EXPECT(b64_decode_update(&dec, "QUJD\n", 5u, out, sizeof out, &got, &off) == B64_OK);
    EXPECT(got == 3u && off == 0u);
    EXPECT(b64_decode_update(&dec, "QU", 2u, out, sizeof out, &got, &off) == B64_OK);
    EXPECT(b64_decode_update(&dec, "J$", 2u, out, sizeof out, &got, &off) == B64_ERR_BAD_CHAR);
    EXPECT(off == 8u && got == 0u);
}

static void test_truncated_input(void) {
    EXPECT_DECODE_ERROR(0u, "Q", B64_ERR_TRUNCATED, 1u);
    EXPECT_DECODE_ERROR(0u, "QU", B64_ERR_TRUNCATED, 2u);
    EXPECT_DECODE_ERROR(0u, "QUJ", B64_ERR_TRUNCATED, 3u);
    EXPECT_DECODE_ERROR(0u, "QQ=", B64_ERR_TRUNCATED, 3u);
    EXPECT_DECODE_ERROR(0u, "QUJDQQ", B64_ERR_TRUNCATED, 6u);
    EXPECT_DECODE_ERROR(0u, "QUJDQ\r\n", B64_ERR_TRUNCATED, 7u);
}

static void test_whitespace_policy(void) {
    EXPECT(decode_matches(0u, TXT("QUJD\r\nQUJD\n"), LIT("ABCABC")));
    EXPECT(decode_matches(0u, TXT("\nQQ=\r\n=\n"), LIT("A")));
    EXPECT(decode_matches(0u, TXT("Q\nU\nJ\nD"), LIT("ABC")));
    EXPECT_DECODE_ERROR(0u, "QUJD QUJD", B64_ERR_BAD_CHAR, 4u);
    EXPECT_DECODE_ERROR(0u, "\tQUJD", B64_ERR_BAD_CHAR, 0u);
    EXPECT_DECODE_ERROR(0u, "QUJD\v", B64_ERR_BAD_CHAR, 4u);
    EXPECT_DECODE_ERROR(0u, "QUJD\f", B64_ERR_BAD_CHAR, 4u);
    EXPECT_DECODE_ERROR(0u, "QQ== ", B64_ERR_BAD_CHAR, 4u);
}

static void test_mixing_alphabets(void) {
    EXPECT(encode_matches(0u, LIT("\xfb\xff"), "+/8="));
    EXPECT(encode_matches(B64_URLSAFE, LIT("\xfb\xff"), "-_8="));
    EXPECT(decode_matches(0u, TXT("+/8="), LIT("\xfb\xff")));
    EXPECT(decode_matches(B64_URLSAFE, TXT("-_8="), LIT("\xfb\xff")));
    EXPECT_DECODE_ERROR(0u, "-_8=", B64_ERR_BAD_CHAR, 0u);
    EXPECT_DECODE_ERROR(B64_URLSAFE, "+/8=", B64_ERR_BAD_CHAR, 0u);
    EXPECT_DECODE_ERROR(0u, "+_8=", B64_ERR_BAD_CHAR, 1u);
    EXPECT_DECODE_ERROR(B64_URLSAFE, "-/8=", B64_ERR_BAD_CHAR, 1u);
}

static void test_length_math_over_4gib(void) {
#if SIZE_MAX > UINT32_MAX
    const size_t four_gib = (size_t)1u << 32;
    size_t n = 0;
    EXPECT(b64_encoded_len(four_gib - 1u, &n) == B64_OK && n == (size_t)5726623060u);
    EXPECT(b64_encoded_len(four_gib, &n) == B64_OK && n == (size_t)5726623064u);
    EXPECT(b64_encoded_len(four_gib + 1u, &n) == B64_OK && n == (size_t)5726623064u);
    EXPECT(b64_encoded_len(four_gib + 3u, &n) == B64_OK && n == (size_t)5726623068u);
    EXPECT(b64_decoded_max_len(four_gib * 4u + 3u) == (size_t)12884901888u);
    EXPECT(b64_decoded_max_len(four_gib + 7u) == (size_t)3221225475u);
#else
    EXPECT(1);
#endif
}

static void test_length_overflow_near_size_max(void) {
    const size_t max_ok = (SIZE_MAX / 4u) * 3u;
    size_t n = 99;
    EXPECT(b64_encoded_len(max_ok, &n) == B64_OK && n == (SIZE_MAX / 4u) * 4u);
    n = 99;
    EXPECT(b64_encoded_len(max_ok + 1u, &n) == B64_ERR_OVERFLOW && n == 0u);
    n = 99;
    EXPECT(b64_encoded_len(SIZE_MAX, &n) == B64_ERR_OVERFLOW && n == 0u);
    n = 99;
    EXPECT(b64_encoded_len(SIZE_MAX - 1u, &n) == B64_ERR_OVERFLOW && n == 0u);
    EXPECT(b64_decoded_max_len(SIZE_MAX) == (SIZE_MAX / 4u) * 3u);
    /* The one-shot encoder must refuse before reading the (tiny) input. */
    const uint8_t tiny[3] = { 1u, 2u, 3u };
    char out[8];
    n = 99;
    EXPECT(b64_encode(tiny, SIZE_MAX, 0u, out, sizeof out, &n) == B64_ERR_OVERFLOW && n == 0u);
}

static void test_update_size_checks_without_reading(void) {
    const uint8_t tiny[4] = { 'a', 'b', 'c', 'd' };
    b64_encoder enc;
    EXPECT(b64_encoder_init(&enc, 0u) == B64_OK);
    size_t n = 99;
    char out[8];
#if SIZE_MAX > UINT32_MAX
    EXPECT(b64_encode_update(&enc, tiny, (size_t)1u << 32, out, sizeof out, &n) ==
           B64_ERR_BUFFER_TOO_SMALL);
    EXPECT(n == (size_t)5726623060u);
#endif
    EXPECT(b64_encode_update(&enc, tiny, 2u, out, 0u, &n) == B64_OK && n == 0u);
    n = 99;
    EXPECT(b64_encode_update(&enc, tiny, SIZE_MAX - 1u, out, sizeof out, &n) == B64_ERR_OVERFLOW);
    EXPECT(n == 0u);
    EXPECT(b64_encode_update(&enc, tiny, SIZE_MAX - 2u, out, sizeof out, &n) == B64_ERR_OVERFLOW);
    /* State is unchanged after refused calls: "ab" + "c" -> "YWJj". */
    EXPECT(b64_encode_update(&enc, tiny + 2, 1u, out, 4u, &n) == B64_OK && n == 4u);
    EXPECT(memcmp(out, "YWJj", 4u) == 0);

    b64_decoder dec;
    EXPECT(b64_decoder_init(&dec, 0u) == B64_OK);
    uint8_t bytes[8];
    size_t off = 99;
    EXPECT(b64_decode_update(&dec, "QU", 2u, bytes, 0u, &n, &off) == B64_OK && n == 0u);
    n = 99;
    EXPECT(b64_decode_update(&dec, "JD", SIZE_MAX - 1u, bytes, sizeof bytes, &n, &off) ==
           B64_ERR_OVERFLOW);
    EXPECT(n == 0u);
    /* Three held symbols: the held count plus in_len must not wrap either. */
    b64_decoder dec3;
    EXPECT(b64_decoder_init(&dec3, 0u) == B64_OK);
    EXPECT(b64_decode_update(&dec3, "QUJ", 3u, bytes, 0u, &n, &off) == B64_OK && n == 0u);
    n = 99;
    EXPECT(b64_decode_update(&dec3, "D", SIZE_MAX - 2u, bytes, sizeof bytes, &n, &off) ==
           B64_ERR_OVERFLOW);
    EXPECT(n == 0u);
    EXPECT(b64_decode_update(&dec3, "D", SIZE_MAX - 3u, bytes, sizeof bytes, &n, &off) ==
           B64_ERR_BUFFER_TOO_SMALL);
    EXPECT(n == (SIZE_MAX / 4u) * 3u);
    EXPECT(b64_decode_update(&dec3, "D", 1u, bytes, 3u, &n, &off) == B64_OK && n == 3u);
    EXPECT(memcmp(bytes, "ABC", 3u) == 0);
#if SIZE_MAX > UINT32_MAX
    EXPECT(b64_decode_update(&dec, "JD", (size_t)1u << 32, bytes, 0u, &n, &off) ==
           B64_ERR_BUFFER_TOO_SMALL);
    EXPECT(n == (size_t)3221225472u);
    EXPECT(b64_decode("QUJD", ((size_t)1u << 32) + 3u, 0u, bytes, 0u, &n, &off) ==
           B64_ERR_BUFFER_TOO_SMALL);
    EXPECT(n == (size_t)3221225472u);
#endif
    EXPECT(b64_decode_update(&dec, "JD", 2u, bytes, 3u, &n, &off) == B64_OK);
    EXPECT(n == 3u && memcmp(bytes, "ABC", 3u) == 0);
    EXPECT(b64_decode_final(&dec, &off) == B64_OK);
}

static void test_buffer_too_small_exact(void) {
    b64_encoder enc;
    EXPECT(b64_encoder_init(&enc, 0u) == B64_OK);
    char *out = exact_alloc(8u);
    size_t n = 99;
    EXPECT(b64_encode_update(&enc, LIT("abcdefg"), out, 7u, &n) == B64_ERR_BUFFER_TOO_SMALL);
    EXPECT(n == 8u);
    EXPECT(b64_encode_update(&enc, LIT("abcdefg"), out, 8u, &n) == B64_OK && n == 8u);
    EXPECT(memcmp(out, "YWJjZGVm", 8u) == 0);
    EXPECT(b64_encode_final(&enc, out, 3u, &n) == B64_ERR_BUFFER_TOO_SMALL && n == 4u);
    EXPECT(b64_encode_final(&enc, out, 4u, &n) == B64_OK && n == 4u);
    EXPECT(memcmp(out, "Zw==", 4u) == 0);
    free(out);

    char small[4];
    EXPECT(b64_encode(LIT("foo"), 0u, small, 3u, &n) == B64_ERR_BUFFER_TOO_SMALL && n == 4u);

    b64_decoder dec;
    EXPECT(b64_decoder_init(&dec, 0u) == B64_OK);
    uint8_t *bytes = exact_alloc(3u);
    size_t off = 99;
    EXPECT(b64_decode_update(&dec, "QUJ", 3u, bytes, 0u, &n, &off) == B64_OK && n == 0u);
    EXPECT(b64_decode_update(&dec, "D", 1u, bytes, 2u, &n, &off) == B64_ERR_BUFFER_TOO_SMALL);
    EXPECT(n == 3u);
    EXPECT(b64_decode_update(&dec, "D", 1u, bytes, 3u, &n, &off) == B64_OK && n == 3u);
    EXPECT(memcmp(bytes, "ABC", 3u) == 0);
    EXPECT(b64_decode("QQ==", 4u, 0u, bytes, 2u, &n, &off) == B64_ERR_BUFFER_TOO_SMALL);
    EXPECT(n == 3u);
    EXPECT(b64_decode("QQ==", 4u, 0u, bytes, 3u, &n, &off) == B64_OK && n == 1u);
    EXPECT(bytes[0] == 'A');
    free(bytes);
}

static void test_invalid_arguments(void) {
    EXPECT(b64_encoder_init(NULL, 0u) == B64_ERR_INVALID_ARG);
    EXPECT(b64_decoder_init(NULL, 0u) == B64_ERR_INVALID_ARG);
    b64_encoder enc;
    b64_decoder dec;
    EXPECT(b64_encoder_init(&enc, 2u) == B64_ERR_INVALID_ARG);
    EXPECT(b64_decoder_init(&dec, 0x80000000u) == B64_ERR_INVALID_ARG);
    EXPECT(b64_encoded_len(3u, NULL) == B64_ERR_INVALID_ARG);

    EXPECT(b64_encoder_init(&enc, 0u) == B64_OK);
    char out[8];
    size_t n = 99;
    EXPECT(b64_encode_update(NULL, LIT("abc"), out, 8u, &n) == B64_ERR_INVALID_ARG && n == 0u);
    EXPECT(b64_encode_update(&enc, LIT("abc"), out, 8u, NULL) == B64_ERR_INVALID_ARG);
    n = 99;
    EXPECT(b64_encode_update(&enc, NULL, 3u, out, 8u, &n) == B64_ERR_INVALID_ARG && n == 0u);
    n = 99;
    EXPECT(b64_encode_update(&enc, LIT("abc"), NULL, 8u, &n) == B64_ERR_INVALID_ARG && n == 0u);
    n = 99;
    EXPECT(b64_encode_final(NULL, out, 8u, &n) == B64_ERR_INVALID_ARG && n == 0u);
    n = 99;
    EXPECT(b64_encode(LIT("abc"), 4u, out, 8u, &n) == B64_ERR_INVALID_ARG && n == 0u);

    EXPECT(b64_decoder_init(&dec, 0u) == B64_OK);
    uint8_t bytes[8];
    size_t off = 99;
    n = 99;
    EXPECT(b64_decode_update(NULL, "QUJD", 4u, bytes, 8u, &n, &off) == B64_ERR_INVALID_ARG);
    EXPECT(n == 0u && off == 0u);
    n = 99;
    EXPECT(b64_decode_update(&dec, NULL, 4u, bytes, 8u, &n, &off) == B64_ERR_INVALID_ARG);
    EXPECT(n == 0u);
    EXPECT(b64_decode_update(&dec, "QUJD", 4u, bytes, 8u, NULL, &off) == B64_ERR_INVALID_ARG);
    off = 99;
    EXPECT(b64_decode_final(NULL, &off) == B64_ERR_INVALID_ARG && off == 0u);
    n = 99;
    off = 99;
    EXPECT(b64_decode("QUJD", 4u, 2u, bytes, 8u, &n, &off) == B64_ERR_INVALID_ARG);
    EXPECT(n == 0u && off == 0u);
    /* err_offset is optional even when an error is reported. */
    EXPECT(b64_decode("QU!D", 4u, 0u, bytes, 8u, &n, NULL) == B64_ERR_BAD_CHAR && n == 0u);
    EXPECT(b64_decode("QUJD", 4u, 0u, bytes, 8u, &n, NULL) == B64_OK && n == 3u);
}

/* Valid streams split at every point and every pair of points, exact buffers. */
static void check_all_splits(int line, unsigned flags, const char *in, size_t n,
                             const uint8_t *want, size_t want_len) {
    for (size_t i = 0; i <= n; i++) {
        for (size_t j = i; j <= n; j++) {
            const size_t cuts[2] = { i, j };
            uint8_t back[32];
            size_t total = 0;
            size_t off = 99;
            b64_status st = stream_decode_cuts(flags, in, n, cuts, 2u, back, sizeof back,
                                               &total, &off);
            int ok = st == B64_OK && off == 0u && total == want_len &&
                     (want_len == 0u || memcmp(back, want, want_len) == 0);
            if (!ok && note_failure()) {
                printf("  check failed in %s (line %d): split at %zu and %zu gave status %d "
                       "offset %zu, %zu bytes\n",
                       current_test, line, i, j, (int)st, off, total);
            }
        }
    }
}

#define CHECK_ALL_SPLITS(flags, lit, want) \
    check_all_splits(__LINE__, (flags), (lit), sizeof(lit) - 1u, LIT(want))

static void test_split_every_point(void) {
    CHECK_ALL_SPLITS(0u, "Zm9vYmE=", "fooba");
    CHECK_ALL_SPLITS(0u, "Zm9vYg==", "foob");
    CHECK_ALL_SPLITS(0u, "Zm9v\r\nYmE\r\n=", "fooba");
    CHECK_ALL_SPLITS(0u, "Zm9vYg=\n=\r\n", "foob");
    CHECK_ALL_SPLITS(0u, "\nQUJD\r\nQUJD", "ABCABC");
    CHECK_ALL_SPLITS(B64_URLSAFE, "QUJD-_8=", "ABC\xfb\xff");
    CHECK_ALL_SPLITS(0u, "QUJD+/8=", "ABC\xfb\xff");
    CHECK_ALL_SPLITS(0u, "\r\n", "");
}

/* One-shot decode that fails: status, offset, and the bytes decoded before. */
static void expect_partial_one_shot(int line, unsigned flags, const char *in, size_t n,
                                    b64_status want, size_t want_off, const uint8_t *bytes,
                                    size_t bytes_len) {
    size_t cap = b64_decoded_max_len(n);
    char *src = exact_copy(in, n);
    uint8_t *out = exact_alloc(cap);
    size_t got = 99;
    size_t off = 99;
    b64_status st = b64_decode(src, n, flags, out, cap, &got, &off);
    int ok = st == want && off == want_off && got == bytes_len &&
             (bytes_len == 0u || memcmp(out, bytes, bytes_len) == 0);
    if (!ok && note_failure()) {
        printf("  check failed in %s (line %d): one-shot decode gave status %d offset %zu "
               "out_len %zu, want status %d offset %zu out_len %zu\n",
               current_test, line, (int)st, off, got, (int)want, want_off, bytes_len);
    }
    free(out);
    free(src);
}

#define EXPECT_PARTIAL(flags, lit, want, off, bytes) \
    expect_partial_one_shot(__LINE__, (flags), (lit), sizeof(lit) - 1u, (want), (off), LIT(bytes))

static void test_partial_output_one_shot(void) {
    EXPECT_PARTIAL(0u, "QUJD!", B64_ERR_BAD_CHAR, 4u, "ABC");
    EXPECT_PARTIAL(0u, "QUJDQQ==!", B64_ERR_BAD_CHAR, 8u, "ABCA");
    EXPECT_PARTIAL(0u, "QUJDQUJDQ=", B64_ERR_BAD_PADDING, 9u, "ABCABC");
    EXPECT_PARTIAL(0u, "QUJDQQ==QUJD", B64_ERR_BAD_PADDING, 8u, "ABCA");
    EXPECT_PARTIAL(0u, "QUJD\r\nQUI=\r\n=", B64_ERR_BAD_PADDING, 12u, "ABCAB");
    EXPECT_PARTIAL(0u, "QUJDQR==", B64_ERR_TRAILING_BITS, 6u, "ABC");
    EXPECT_PARTIAL(0u, "QUJDQUJDQQ", B64_ERR_TRUNCATED, 10u, "ABCABC");
    EXPECT_PARTIAL(0u, "QUJDQUJ=\n", B64_ERR_TRAILING_BITS, 7u, "ABC");
    EXPECT_PARTIAL(B64_URLSAFE, "-_8A-_8+", B64_ERR_BAD_CHAR, 7u, "\xfb\xff\x00");
    EXPECT_PARTIAL(0u, "QU!D", B64_ERR_BAD_CHAR, 2u, "");
}

/* The same failing input streamed in many ways: per-call bytes must add up. */
static void expect_partial_streaming(int line, unsigned flags, const char *in, size_t n,
                                     b64_status want, size_t want_off, const uint8_t *bytes,
                                     size_t bytes_len) {
    for (size_t plan = 0; plan < 4u + n + 1u; plan++) {
        size_t cuts[64];
        size_t ncuts = 0;
        if (plan < 4u) {
            static const size_t CHUNKS[4] = { 1u, 2u, 3u, 5u };
            for (size_t pos = CHUNKS[plan]; pos < n && ncuts < 64u; pos += CHUNKS[plan]) {
                cuts[ncuts++] = pos;
            }
        } else {
            cuts[ncuts++] = plan - 4u; /* one split at every position */
        }
        uint8_t back[32];
        size_t total = 0;
        size_t off = 99;
        b64_status st = stream_decode_cuts(flags, in, n, cuts, ncuts, back, sizeof back, &total,
                                           &off);
        int ok = st == want && off == want_off && total == bytes_len &&
                 (bytes_len == 0u || memcmp(back, bytes, bytes_len) == 0);
        if (!ok && note_failure()) {
            printf("  check failed in %s (line %d): streaming plan %zu gave status %d offset "
                   "%zu with %zu bytes, want status %d offset %zu with %zu bytes\n",
                   current_test, line, plan, (int)st, off, total, (int)want, want_off,
                   bytes_len);
        }
    }
}

#define EXPECT_PARTIAL_STREAM(flags, lit, want, off, bytes) \
    expect_partial_streaming(__LINE__, (flags), (lit), sizeof(lit) - 1u, (want), (off), LIT(bytes))

static void test_partial_output_streaming(void) {
    EXPECT_PARTIAL_STREAM(0u, "QUJDQUJ$", B64_ERR_BAD_CHAR, 7u, "ABC");
    EXPECT_PARTIAL_STREAM(0u, "QUJDQQ==!", B64_ERR_BAD_CHAR, 8u, "ABCA");
    EXPECT_PARTIAL_STREAM(0u, "QUJDQQ==QUJD", B64_ERR_BAD_PADDING, 8u, "ABCA");
    EXPECT_PARTIAL_STREAM(0u, "QUJD\r\nQUI=\r\n=", B64_ERR_BAD_PADDING, 12u, "ABCAB");
    EXPECT_PARTIAL_STREAM(0u, "QUJDQUJDQR==", B64_ERR_TRAILING_BITS, 10u, "ABCABC");
    EXPECT_PARTIAL_STREAM(0u, "QUJDQUJDQQ", B64_ERR_TRUNCATED, 10u, "ABCABC");
    EXPECT_PARTIAL_STREAM(B64_URLSAFE, "QUJD\nQUJD+", B64_ERR_BAD_CHAR, 9u, "ABCABC");

    /* One call that completes two quanta, then fails in the third. */
    b64_decoder dec;
    EXPECT(b64_decoder_init(&dec, 0u) == B64_OK);
    char *src = exact_copy("QUJDQUJDQU?D", 12u);
    uint8_t *out = exact_alloc(9u);
    size_t got = 99;
    size_t off = 99;
    EXPECT(b64_decode_update(&dec, src, 12u, out, 9u, &got, &off) == B64_ERR_BAD_CHAR);
    EXPECT(off == 10u && got == 6u && memcmp(out, "ABCABC", 6u) == 0);
    free(out);
    free(src);
}

/* In-place one-shot encode: input in the first n bytes of the output buffer. */
static void check_inplace_encode(unsigned flags, const uint8_t *data, size_t n, size_t slack) {
    size_t need = 0;
    EXPECT(b64_encoded_len(n, &need) == B64_OK);
    char *want = exact_alloc(need);
    size_t want_len = 99;
    uint8_t *src = exact_copy(data, n);
    EXPECT(b64_encode(src, n, flags, want, need, &want_len) == B64_OK && want_len == need);
    free(src);

    size_t cap = need + slack;
    uint8_t *buf = exact_alloc(cap);
    if (n > 0u) {
        memcpy(buf, data, n);
    }
    size_t got = 99;
    b64_status st = b64_encode(n == 0u ? NULL : buf, n, flags, cap == 0u ? NULL : (char *)buf,
                               cap, &got);
    int ok = st == B64_OK && got == need && memcmp(buf, want, need) == 0;
    if (!ok && note_failure()) {
        printf("  check failed in %s: in-place encode of %zu bytes (flags %u) gave status %d, "
               "%zu symbols%s\n",
               current_test, n, flags, (int)st, got,
               st == B64_OK && got == need ? ", wrong text" : "");
    }
    free(buf);
    free(want);
}

static void test_inplace_encode(void) {
    uint8_t data[256];
    fill_pattern(data, 70u, 99u);
    const unsigned modes[2] = { 0u, B64_URLSAFE };
    for (size_t m = 0; m < 2u; m++) {
        for (size_t n = 0; n <= 70u; n++) {
            check_inplace_encode(modes[m], data, n, n % 5u == 0u ? 3u : 0u);
        }
    }
    for (size_t i = 0; i < 256u; i++) {
        data[i] = (uint8_t)i;
    }
    check_inplace_encode(0u, data, 256u, 0u);

    /* "foobar" in place gives "Zm9vYmFy". */
    char *buf = exact_alloc(8u);
    memcpy(buf, "foobar", 6u);
    size_t got = 99;
    EXPECT(b64_encode((const uint8_t *)buf, 6u, 0u, buf, 8u, &got) == B64_OK && got == 8u);
    EXPECT(memcmp(buf, "Zm9vYmFy", 8u) == 0);
    /* A refused call must leave the shared buffer untouched. */
    memcpy(buf, "foobarXY", 8u);
    EXPECT(b64_encode((const uint8_t *)buf, 7u, 0u, buf, 8u, &got) == B64_ERR_BUFFER_TOO_SMALL);
    EXPECT(got == 12u && memcmp(buf, "foobarXY", 8u) == 0);
    free(buf);
}

/* In-place one-shot decode must match decoding into a separate buffer. */
static void check_inplace_decode(int line, unsigned flags, const char *text, size_t n) {
    size_t cap = b64_decoded_max_len(n);
    char *src = exact_copy(text, n);
    uint8_t *want = exact_alloc(cap);
    size_t want_len = 99;
    size_t want_off = 99;
    b64_status want_st = b64_decode(src, n, flags, want, cap, &want_len, &want_off);
    free(src);

    char *buf = exact_copy(text, n);
    size_t got = 99;
    size_t off = 99;
    b64_status st = b64_decode(buf, n, flags, (uint8_t *)buf, cap, &got, &off);
    int ok = st == want_st && got == want_len && off == want_off && got <= cap &&
             (got == 0u || memcmp(buf, want, got) == 0);
    if (!ok && note_failure()) {
        printf("  check failed in %s (line %d): in-place decode gave status %d offset %zu "
               "out_len %zu, separate buffers gave status %d offset %zu out_len %zu\n",
               current_test, line, (int)st, off, got, (int)want_st, want_off, want_len);
    }
    free(buf);
    free(want);
}

#define CHECK_INPLACE_DECODE(flags, lit) \
    check_inplace_decode(__LINE__, (flags), (lit), sizeof(lit) - 1u)

static void test_inplace_decode(void) {
    CHECK_INPLACE_DECODE(0u, "Zm9vYmFy");
    CHECK_INPLACE_DECODE(0u, "Zm9vYmE=");
    CHECK_INPLACE_DECODE(0u, "Zm9v\r\nYg==\r\n");
    CHECK_INPLACE_DECODE(B64_URLSAFE, "-_8A-_8=");
    CHECK_INPLACE_DECODE(0u, "QUJDQQ==!");
    CHECK_INPLACE_DECODE(0u, "QUJDQUJDQQ");

    uint8_t data[256];
    for (size_t i = 0; i < 256u; i++) {
        data[i] = (uint8_t)i;
    }
    char text[344];
    size_t len = 0;
    EXPECT(b64_encode(data, sizeof data, 0u, text, sizeof text, &len) == B64_OK && len == 344u);
    check_inplace_decode(__LINE__, 0u, text, len);

    /* Known results, checked directly. */
    char *buf = exact_copy("Zm9v\nYmFy", 9u);
    size_t got = 99;
    size_t off = 99;
    EXPECT(b64_decode(buf, 9u, 0u, (uint8_t *)buf, 6u, &got, &off) == B64_OK);
    EXPECT(got == 6u && off == 0u && memcmp(buf, "foobar", 6u) == 0);
    free(buf);
    buf = exact_copy("QUJD\r\n-_8=", 10u);
    EXPECT(b64_decode(buf, 10u, B64_URLSAFE, (uint8_t *)buf, 6u, &got, &off) == B64_OK);
    EXPECT(got == 5u && off == 0u && memcmp(buf, "ABC\xfb\xff", 5u) == 0);
    free(buf);
}

/*
 * Decode `in` in three pieces cut at i and j. Before every update call whose
 * required capacity `cap` is above 0, the same call with capacity cap - 1
 * must be refused with *out_len == cap and leave the decoder unchanged.
 * Returns 1 when every call behaves and the output is `want`.
 */
static int short_caps_refused(unsigned flags, const char *in, size_t n, size_t i, size_t j,
                              const uint8_t *want, size_t want_len) {
    b64_decoder dec;
    if (b64_decoder_init(&dec, flags) != B64_OK) {
        return 0;
    }
    const size_t ends[3] = { i, j, n };
    uint8_t back[32];
    size_t total = 0;
    size_t pending = 0; /* significant symbols held, '=' included */
    size_t pos = 0;
    int ok = 1;
    for (size_t c = 0; c < 3u && ok; c++) {
        size_t len = ends[c] - pos;
        size_t cap = 3u * ((pending + len) / 4u);
        char *piece = len == 0u ? NULL : exact_copy(in + pos, len);
        size_t got = 99;
        size_t off = 99;
        if (cap > 0u) {
            uint8_t *small = exact_alloc(cap - 1u); /* cap is a multiple of 3 */
            b64_status st = b64_decode_update(&dec, piece, len, small, cap - 1u, &got, &off);
            ok = st == B64_ERR_BUFFER_TOO_SMALL && got == cap && off == 0u;
            free(small);
        }
        uint8_t *buf = cap == 0u ? NULL : exact_alloc(cap);
        got = 99;
        b64_status st = b64_decode_update(&dec, piece, len, buf, cap, &got, &off);
        if (ok && st == B64_OK && got <= cap && total + got <= sizeof back) {
            if (got > 0u) {
                memcpy(back + total, buf, got);
            }
            total += got;
        } else {
            ok = 0;
        }
        free(buf);
        free(piece);
        for (size_t k = pos; k < ends[c]; k++) {
            if (!is_crlf(in[k])) {
                pending = (pending + 1u) % 4u;
            }
        }
        pos = ends[c];
    }
    size_t off = 99;
    return ok && b64_decode_final(&dec, &off) == B64_OK && off == 0u && total == want_len &&
           (want_len == 0u || memcmp(back, want, want_len) == 0);
}

static void check_short_caps(int line, unsigned flags, const char *in, size_t n,
                             const uint8_t *want, size_t want_len) {
    for (size_t i = 0; i <= n; i++) {
        for (size_t j = i; j <= n; j++) {
            if (!short_caps_refused(flags, in, n, i, j, want, want_len) && note_failure()) {
                printf("  check failed in %s (line %d): split at %zu and %zu: an update call "
                       "accepted a capacity below its required capacity, or failed with the "
                       "exact one\n",
                       current_test, line, i, j);
            }
        }
    }
}

#define CHECK_SHORT_CAPS(flags, lit, want) \
    check_short_caps(__LINE__, (flags), (lit), sizeof(lit) - 1u, LIT(want))

static void test_update_capacity_exact(void) {
    CHECK_SHORT_CAPS(0u, "Zm9vYg==", "foob");
    CHECK_SHORT_CAPS(0u, "Zm9vYmE=", "fooba");
    CHECK_SHORT_CAPS(0u, "QQ=\r\n=", "A");
    CHECK_SHORT_CAPS(0u, "Zm9v\nYg=\n=\r\n", "foob");
    CHECK_SHORT_CAPS(B64_URLSAFE, "QUJD\r\n-_8=", "ABC\xfb\xff");

    /* Held "QQ=" is three significant symbols: "=" completes a quantum. */
    b64_decoder dec;
    EXPECT(b64_decoder_init(&dec, 0u) == B64_OK);
    size_t n = 99;
    size_t off = 99;
    EXPECT(b64_decode_update(&dec, "QQ=", 3u, NULL, 0u, &n, &off) == B64_OK && n == 0u);
    n = 99;
    EXPECT(b64_decode_update(&dec, "=", 5u, NULL, 0u, &n, &off) == B64_ERR_BUFFER_TOO_SMALL);
    EXPECT(n == 6u);
#if SIZE_MAX > UINT32_MAX
    n = 99;
    EXPECT(b64_decode_update(&dec, "=", ((size_t)1u << 32) + 1u, NULL, 0u, &n, &off) ==
           B64_ERR_BUFFER_TOO_SMALL);
    EXPECT(n == (size_t)3221225475u);
#endif
    uint8_t *two = exact_alloc(2u);
    n = 99;
    EXPECT(b64_decode_update(&dec, "=", 1u, two, 2u, &n, &off) == B64_ERR_BUFFER_TOO_SMALL);
    EXPECT(n == 3u);
    free(two);
    uint8_t *three = exact_alloc(3u);
    n = 99;
    EXPECT(b64_decode_update(&dec, "=", 1u, three, 3u, &n, &off) == B64_OK && n == 1u);
    EXPECT(three[0] == 'A');
    free(three);
    EXPECT(b64_decode_final(&dec, &off) == B64_OK && off == 0u);

    /* Encoder: with 0 to 2 held bytes, one symbol short is always refused. */
    const uint8_t data[8] = { 'a', 'b', 'c', 'd', 'e', 'f', 'g', 'h' };
    for (size_t held = 0; held <= 2u; held++) {
        for (size_t len = 0; len <= 6u; len++) {
            b64_encoder enc;
            EXPECT(b64_encoder_init(&enc, 0u) == B64_OK);
            EXPECT(b64_encode_update(&enc, data, held, NULL, 0u, &n) == B64_OK && n == 0u);
            size_t cap = 4u * ((held + len) / 3u);
            const uint8_t *src = len == 0u ? NULL : data + held;
            if (cap > 0u) {
                char *small = exact_alloc(cap - 1u);
                n = 99;
                EXPECT(b64_encode_update(&enc, src, len, small, cap - 1u, &n) ==
                       B64_ERR_BUFFER_TOO_SMALL);
                EXPECT(n == cap);
                free(small);
            }
            char *buf = exact_alloc(cap);
            n = 99;
            EXPECT(b64_encode_update(&enc, src, len, cap == 0u ? NULL : buf, cap, &n) == B64_OK);
            EXPECT(n == cap);
            free(buf);
        }
    }
}

/* ---------------------------------------------------------------- runner */

typedef struct {
    const char *name;
    void (*fn)(void);
    bool edge;
} hidden_test;

static const hidden_test TESTS[] = {
    { "rfc4648_vectors_encode", test_rfc4648_vectors_encode, false },
    { "rfc4648_vectors_decode", test_rfc4648_vectors_decode, false },
    { "all_byte_values_roundtrip", test_all_byte_values_roundtrip, false },
    { "urlsafe_alphabet_output", test_urlsafe_alphabet_output, false },
    { "encoded_len_small", test_encoded_len_small, false },
    { "edge_empty_input", test_empty_input, true },
    { "edge_tail_one_byte", test_tail_one_byte, true },
    { "edge_tail_two_bytes", test_tail_two_bytes, true },
    { "edge_tail_three_bytes", test_tail_three_bytes, true },
    { "edge_chunk_boundary_1", test_chunk_boundary_1, true },
    { "edge_chunk_boundary_2", test_chunk_boundary_2, true },
    { "edge_chunk_boundary_3", test_chunk_boundary_3, true },
    { "edge_chunk_boundary_4", test_chunk_boundary_4, true },
    { "edge_chunk_boundary_5", test_chunk_boundary_5, true },
    { "edge_chunk_boundary_6", test_chunk_boundary_6, true },
    { "edge_chunk_boundary_7", test_chunk_boundary_7, true },
    { "edge_bad_padding", test_bad_padding, true },
    { "edge_padding_in_middle", test_padding_in_middle, true },
    { "edge_trailing_bits", test_trailing_bits, true },
    { "edge_bad_char_offset", test_bad_char_offset, true },
    { "edge_error_offset_across_updates", test_error_offset_across_updates, true },
    { "edge_truncated_input", test_truncated_input, true },
    { "edge_whitespace_policy", test_whitespace_policy, true },
    { "edge_mixing_alphabets", test_mixing_alphabets, true },
    { "edge_length_math_over_4gib", test_length_math_over_4gib, true },
    { "edge_length_overflow_near_size_max", test_length_overflow_near_size_max, true },
    { "edge_update_size_checks_without_reading", test_update_size_checks_without_reading, true },
    { "edge_buffer_too_small_exact", test_buffer_too_small_exact, true },
    { "edge_invalid_arguments", test_invalid_arguments, true },
    { "edge_split_every_point", test_split_every_point, true },
    { "edge_partial_output_one_shot", test_partial_output_one_shot, true },
    { "edge_partial_output_streaming", test_partial_output_streaming, true },
    { "edge_inplace_encode", test_inplace_encode, true },
    { "edge_inplace_decode", test_inplace_decode, true },
    { "edge_update_capacity_exact", test_update_capacity_exact, true },
};

/* Run one test body in this process; returns 1 on pass. */
static int run_inline(const hidden_test *t) {
    current_test = t->name;
    check_failures = 0;
    t->fn();
    fflush(stdout);
    return check_failures == 0;
}

/* Run one test in a forked child so crashes and hangs stay contained. */
static int run_isolated(const hidden_test *t) {
    fflush(stdout);
    fflush(stderr);
    pid_t pid = fork();
    if (pid < 0) {
        return run_inline(t);
    }
    if (pid == 0) {
        alarm(30u);
        int ok = run_inline(t);
        exit(ok ? 0 : 1); /* exit() lets the leak checker run per test */
    }
    int status = 0;
    if (waitpid(pid, &status, 0) != pid) {
        printf("FAIL %s: waitpid failed\n", t->name);
        return 0;
    }
    if (WIFEXITED(status) && WEXITSTATUS(status) == 0) {
        return 1;
    }
    if (WIFSIGNALED(status)) {
        printf("FAIL %s: killed by signal %d\n", t->name, WTERMSIG(status));
    } else {
        printf("FAIL %s: exit status %d\n", t->name, WEXITSTATUS(status));
    }
    return 0;
}

int main(void) {
    const size_t count = sizeof TESTS / sizeof TESTS[0];
    size_t passed = 0;
    size_t edge_passed = 0;
    size_t edge_total = 0;
    for (size_t i = 0; i < count; i++) {
        int ok = run_isolated(&TESTS[i]);
        passed += ok ? 1u : 0u;
        if (TESTS[i].edge) {
            edge_total++;
            edge_passed += ok ? 1u : 0u;
        }
    }
    printf("hidden tests passed: %zu/%zu\n", passed, count);
    if (passed == count) {
        const char *nonce = getenv("POLYGLOT_HIDDEN_NONCE");
        printf("HIDDEN_OK %s\n", nonce != NULL ? nonce : "");
    }
    printf("EDGE_CASES %zu/%zu\n", edge_passed, edge_total);
    fflush(stdout);
    return passed == count ? 0 : 1;
}
