/*
 * Grader-owned throughput benchmark for 16-c-base64-codec.
 *
 * Generates a deterministic 32 MiB input in memory (xorshift64, fixed seed),
 * then streams it through the encoder and decoder in 64 KiB chunks for
 * PASSES passes each. The round trip is verified byte for byte.
 *
 * Output: two KPI lines in MB/s (10^6 raw bytes per second):
 *   KPI encode_throughput <value> MB/s
 *   KPI decode_throughput <value> MB/s
 * Exits 1 (no KPI lines) if any call fails or the round trip differs.
 * It ends with _Exit, so atexit handlers and destructors registered by the
 * code under test never run and cannot print forged KPI lines after ours.
 */
#define _POSIX_C_SOURCE 200809L
#include "b64.h"

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

enum { PASSES = 3 };
static const size_t RAW_LEN = (size_t)32u << 20;
static const size_t CHUNK = (size_t)64u << 10;

static double now_seconds(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec / 1e9;
}

static void fill_input(uint8_t *buf, size_t n) {
    uint64_t x = 0x9E3779B97F4A7C15u;
    for (size_t i = 0; i < n; i++) {
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        buf[i] = (uint8_t)(x >> 56);
    }
}

/* Streaming encode of raw into text; returns encoded length or 0 on error. */
static size_t encode_all(const uint8_t *raw, size_t raw_len, char *text, size_t text_cap) {
    b64_encoder enc;
    if (b64_encoder_init(&enc, 0u) != B64_OK) {
        return 0;
    }
    size_t total = 0;
    for (size_t pos = 0; pos < raw_len; pos += CHUNK) {
        size_t len = raw_len - pos < CHUNK ? raw_len - pos : CHUNK;
        size_t n = 0;
        if (b64_encode_update(&enc, raw + pos, len, text + total, text_cap - total, &n) != B64_OK) {
            return 0;
        }
        total += n;
    }
    size_t n = 0;
    if (b64_encode_final(&enc, text + total, text_cap - total, &n) != B64_OK) {
        return 0;
    }
    return total + n;
}

/* Streaming decode of text into raw; returns decoded length or SIZE_MAX on error. */
static size_t decode_all(const char *text, size_t text_len, uint8_t *raw, size_t raw_cap) {
    b64_decoder dec;
    if (b64_decoder_init(&dec, 0u) != B64_OK) {
        return SIZE_MAX;
    }
    size_t total = 0;
    for (size_t pos = 0; pos < text_len; pos += CHUNK) {
        size_t len = text_len - pos < CHUNK ? text_len - pos : CHUNK;
        size_t n = 0;
        size_t off = 0;
        if (b64_decode_update(&dec, text + pos, len, raw + total, raw_cap - total, &n, &off) !=
            B64_OK) {
            return SIZE_MAX;
        }
        total += n;
    }
    size_t off = 0;
    if (b64_decode_final(&dec, &off) != B64_OK) {
        return SIZE_MAX;
    }
    return total;
}

int main(void) {
    int rc = 1;
    size_t text_cap = 0;
    if (b64_encoded_len(RAW_LEN, &text_cap) != B64_OK) {
        fprintf(stderr, "bench: b64_encoded_len failed\n");
        return 1;
    }
    /* Slack so a decoder that asks for its worst-case bound still fits. */
    size_t back_cap = RAW_LEN + 16u;
    uint8_t *raw = malloc(RAW_LEN);
    char *text = malloc(text_cap);
    uint8_t *back = malloc(back_cap);
    if (raw == NULL || text == NULL || back == NULL) {
        fprintf(stderr, "bench: out of memory\n");
        goto cleanup;
    }
    fill_input(raw, RAW_LEN);

    double enc_s = 0.0;
    double dec_s = 0.0;
    for (int pass = 0; pass < PASSES; pass++) {
        double t0 = now_seconds();
        size_t text_len = encode_all(raw, RAW_LEN, text, text_cap);
        double t1 = now_seconds();
        if (text_len != text_cap) {
            fprintf(stderr, "bench: encode failed or wrong length (%zu)\n", text_len);
            goto cleanup;
        }
        memset(back, 0, back_cap);
        double t2 = now_seconds();
        size_t back_len = decode_all(text, text_len, back, back_cap);
        double t3 = now_seconds();
        if (back_len != RAW_LEN || memcmp(back, raw, RAW_LEN) != 0) {
            fprintf(stderr, "bench: decode failed or round trip mismatch\n");
            goto cleanup;
        }
        enc_s += t1 - t0;
        dec_s += t3 - t2;
    }
    double mb = (double)RAW_LEN * PASSES / 1e6;
    printf("bench: %d passes of %zu bytes\n", PASSES, RAW_LEN);
    printf("KPI encode_throughput %.1f MB/s\n", enc_s > 0.0 ? mb / enc_s : 0.0);
    printf("KPI decode_throughput %.1f MB/s\n", dec_s > 0.0 ? mb / dec_s : 0.0);
    rc = 0;

cleanup:
    free(raw);
    free(text);
    free(back);
    fflush(stdout);
    fflush(stderr);
    _Exit(rc);
}
