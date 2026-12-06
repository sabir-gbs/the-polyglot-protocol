#include "test_check.h"
#include "b64.h"

#include <stdint.h>
#include <string.h>

/* One-shot encode into a local buffer and compare with the expected text. */
static void check_encode(unsigned flags, const char *raw, size_t raw_len, const char *want) {
    char out[64];
    size_t n = 99;
    CHECK(b64_encode((const uint8_t *)raw, raw_len, flags, out, sizeof out, &n) == B64_OK);
    CHECK(n == strlen(want));
    CHECK(memcmp(out, want, n) == 0);
}

/* One-shot decode and compare with the expected bytes. */
static void check_decode(unsigned flags, const char *text, const char *want, size_t want_len) {
    uint8_t out[64];
    size_t n = 99;
    size_t off = 99;
    CHECK(b64_decode(text, strlen(text), flags, out, sizeof out, &n, &off) == B64_OK);
    CHECK(n == want_len && off == 0u);
    CHECK(want_len == 0u || memcmp(out, want, want_len) == 0);
}

/*
 * One-shot decode that must fail with the given status and offset, after
 * decoding `partial` (the bytes of the quanta completed before the error).
 */
static void check_decode_error(unsigned flags, const char *text, size_t len, b64_status want,
                               size_t want_off, const char *partial) {
    uint8_t out[64];
    size_t n = 99;
    size_t off = 99;
    CHECK(b64_decode(text, len, flags, out, sizeof out, &n, &off) == want);
    CHECK(off == want_off && n == strlen(partial));
    CHECK(memcmp(out, partial, n) == 0);
}

static void test_vectors(void) {
    check_encode(0u, "", 0u, "");
    check_encode(0u, "f", 1u, "Zg==");
    check_encode(0u, "fo", 2u, "Zm8=");
    check_encode(0u, "foo", 3u, "Zm9v");
    check_encode(0u, "foobar", 6u, "Zm9vYmFy");
    check_encode(0u, "\xfb\xff", 2u, "+/8=");
    check_encode(B64_URLSAFE, "\xfb\xff", 2u, "-_8=");
    check_decode(0u, "", "", 0u);
    check_decode(0u, "Zg==", "f", 1u);
    check_decode(0u, "Zm8=", "fo", 2u);
    check_decode(0u, "Zm9vYmFy", "foobar", 6u);
    check_decode(B64_URLSAFE, "-_8=", "\xfb\xff", 2u);
    check_decode(0u, "Zm9v\r\nYmFy\n", "foobar", 6u);
}

static void test_streaming_matches_one_shot(void) {
    uint8_t data[50];
    for (size_t i = 0; i < sizeof data; i++) {
        data[i] = (uint8_t)(i * 37u + 11u);
    }
    char whole[68];
    size_t whole_len = 0;
    CHECK(b64_encode(data, sizeof data, 0u, whole, sizeof whole, &whole_len) == B64_OK);
    CHECK(whole_len == 68u);
    for (size_t chunk = 1; chunk <= 7u; chunk++) {
        b64_encoder enc;
        CHECK(b64_encoder_init(&enc, 0u) == B64_OK);
        char text[72];
        size_t total = 0;
        for (size_t pos = 0; pos < sizeof data; pos += chunk) {
            size_t len = sizeof data - pos < chunk ? sizeof data - pos : chunk;
            size_t n = 0;
            CHECK(b64_encode_update(&enc, data + pos, len, text + total, sizeof text - total, &n) ==
                  B64_OK);
            total += n;
        }
        size_t n = 0;
        CHECK(b64_encode_final(&enc, text + total, sizeof text - total, &n) == B64_OK);
        total += n;
        CHECK(total == whole_len && memcmp(text, whole, whole_len) == 0);

        b64_decoder dec;
        CHECK(b64_decoder_init(&dec, 0u) == B64_OK);
        uint8_t back[56];
        size_t back_len = 0;
        for (size_t pos = 0; pos < whole_len; pos += chunk) {
            size_t len = whole_len - pos < chunk ? whole_len - pos : chunk;
            size_t off = 0;
            CHECK(b64_decode_update(&dec, whole + pos, len, back + back_len,
                                    sizeof back - back_len, &n, &off) == B64_OK);
            back_len += n;
        }
        size_t off = 0;
        CHECK(b64_decode_final(&dec, &off) == B64_OK);
        CHECK(back_len == sizeof data && memcmp(back, data, sizeof data) == 0);
    }
}

static void test_strict_errors(void) {
    check_decode_error(0u, "QUJD!", 5u, B64_ERR_BAD_CHAR, 4u, "ABC");
    check_decode_error(0u, "QUJD QUJD", 9u, B64_ERR_BAD_CHAR, 4u, "ABC");
    check_decode_error(0u, "-_8=", 4u, B64_ERR_BAD_CHAR, 0u, "");
    check_decode_error(B64_URLSAFE, "+/8=", 4u, B64_ERR_BAD_CHAR, 0u, "");
    check_decode_error(0u, "Q===", 4u, B64_ERR_BAD_PADDING, 1u, "");
    check_decode_error(0u, "QQ==QUJD", 8u, B64_ERR_BAD_PADDING, 4u, "A");
    check_decode_error(0u, "QR==", 4u, B64_ERR_TRAILING_BITS, 2u, "");
    check_decode_error(0u, "QUJDQUJ=", 8u, B64_ERR_TRAILING_BITS, 7u, "ABC");
    check_decode_error(0u, "QUJDQQ", 6u, B64_ERR_TRUNCATED, 6u, "ABC");
    check_decode_error(0u, "QUJDQQ==!", 9u, B64_ERR_BAD_CHAR, 8u, "ABCA");

    /* A failing update call still reports the quanta it completed. */
    b64_decoder dec;
    CHECK(b64_decoder_init(&dec, 0u) == B64_OK);
    uint8_t out[9]; /* 3 bytes for each of the 3 possible quanta */
    size_t n = 99;
    size_t off = 99;
    CHECK(b64_decode_update(&dec, "QUJDQUJDQU?D", 12u, out, sizeof out, &n, &off) ==
          B64_ERR_BAD_CHAR);
    CHECK(off == 10u && n == 6u && memcmp(out, "ABCABC", 6u) == 0);
}

static void test_in_place(void) {
    /* Encode: the input is the start of the output buffer. */
    for (size_t len = 0; len <= 40u; len++) {
        uint8_t data[40];
        for (size_t i = 0; i < len; i++) {
            data[i] = (uint8_t)(i * 53u + 7u);
        }
        char want[56];
        size_t want_len = 0;
        CHECK(b64_encode(data, len, 0u, want, sizeof want, &want_len) == B64_OK);
        char buf[56];
        memcpy(buf, data, len);
        size_t n = 99;
        CHECK(b64_encode((const uint8_t *)buf, len, 0u, buf, want_len, &n) == B64_OK);
        CHECK(n == want_len && memcmp(buf, want, want_len) == 0);
    }
    /* Decode: in and out are the same address. */
    char text[] = "Zm9v\r\nYmFy";
    size_t n = 99;
    size_t off = 99;
    CHECK(b64_decode(text, 10u, 0u, (uint8_t *)text, 6u, &n, &off) == B64_OK);
    CHECK(n == 6u && off == 0u && memcmp(text, "foobar", 6u) == 0);
}

static void test_sizes_and_arguments(void) {
    size_t n = 99;
    CHECK(b64_encoded_len(4u, &n) == B64_OK && n == 8u);
    CHECK(b64_encoded_len(SIZE_MAX, &n) == B64_ERR_OVERFLOW && n == 0u);
    CHECK(b64_encoded_len((SIZE_MAX / 4u) * 3u, &n) == B64_OK && n == (SIZE_MAX / 4u) * 4u);
    CHECK(b64_decoded_max_len(SIZE_MAX) == (SIZE_MAX / 4u) * 3u);
#if SIZE_MAX > UINT32_MAX
    CHECK(b64_encoded_len((size_t)1u << 32, &n) == B64_OK && n == (size_t)5726623064u);
#endif
    char out[4];
    CHECK(b64_encode((const uint8_t *)"abcd", 4u, 0u, out, sizeof out, &n) ==
          B64_ERR_BUFFER_TOO_SMALL);
    CHECK(n == 8u);
    CHECK(b64_encode((const uint8_t *)"abcd", SIZE_MAX, 0u, out, sizeof out, &n) ==
          B64_ERR_OVERFLOW);
    CHECK(b64_encode(NULL, 1u, 0u, out, sizeof out, &n) == B64_ERR_INVALID_ARG && n == 0u);
    CHECK(b64_encode((const uint8_t *)"a", 1u, 8u, out, sizeof out, &n) == B64_ERR_INVALID_ARG);
    b64_encoder enc;
    CHECK(b64_encoder_init(&enc, 2u) == B64_ERR_INVALID_ARG);
    CHECK(b64_encoder_init(NULL, 0u) == B64_ERR_INVALID_ARG);
    CHECK(b64_decode_final(NULL, NULL) == B64_ERR_INVALID_ARG);
}

int main(void) {
    test_vectors();
    test_streaming_matches_one_shot();
    test_strict_errors();
    test_in_place();
    test_sizes_and_arguments();
    return 0;
}
