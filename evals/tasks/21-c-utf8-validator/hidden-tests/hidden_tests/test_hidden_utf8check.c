/*
 * Hidden edge-case tests. Each case records failures instead of aborting, so
 * one failure does not hide the others. The runner prints
 * "HIDDEN_OK <nonce>" only when every case passes, then
 * "EDGE_CASES <passed>/<total> <nonce>" as the last line. The nonce arrives
 * on standard input (read by polyglot_guard.h before main runs).
 */
#include "polyglot_guard.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "utf8check.h"

static int case_failed;

#define EXPECT(cond) do { \
    if (!(cond)) { \
        fprintf(stderr, "EXPECT FAILED at %s:%d: %s\n", __FILE__, __LINE__, #cond); \
        case_failed = 1; \
    } \
} while (0)

static void expect_ok(const uint8_t *buf, size_t len, size_t want_cps) {
    size_t cps = 77U;
    size_t off = 77U;
    EXPECT(utf8_validate(buf, len, &cps, &off) == UTF8_OK);
    EXPECT(cps == want_cps);
    EXPECT(off == 0U);
}

static void expect_bad(const uint8_t *buf, size_t len, size_t want_cps, size_t want_off) {
    size_t cps = 77U;
    size_t off = 77U;
    EXPECT(utf8_validate(buf, len, &cps, &off) == UTF8_ERR_INVALID);
    EXPECT(cps == want_cps);
    EXPECT(off == want_off);
}

static void empty_input(void) {
    const uint8_t empty[1] = { 0x41 };
    expect_ok(empty, 0U, 0U);
    expect_ok(NULL, 0U, 0U);
}

static void embedded_nul(void) {
    const uint8_t nul[] = { 'a', 0x00, 'b' };
    expect_ok(nul, sizeof(nul), 3U);
}

static void row_boundaries_valid(void) {
    const uint8_t b1[] = { 0x7F };
    expect_ok(b1, sizeof(b1), 1U);
    const uint8_t b2_min[] = { 0xC2, 0x80 };
    expect_ok(b2_min, sizeof(b2_min), 1U);
    const uint8_t b3_min[] = { 0xE0, 0xA0, 0x80 };
    expect_ok(b3_min, sizeof(b3_min), 1U);
    const uint8_t before_surrogates[] = { 0xED, 0x9F, 0xBF };
    expect_ok(before_surrogates, sizeof(before_surrogates), 1U);
    const uint8_t after_surrogates[] = { 0xEE, 0x80, 0x80 };
    expect_ok(after_surrogates, sizeof(after_surrogates), 1U);
    const uint8_t b4_min[] = { 0xF0, 0x90, 0x80, 0x80 };
    expect_ok(b4_min, sizeof(b4_min), 1U);
    const uint8_t max_cp[] = { 0xF4, 0x8F, 0xBF, 0xBF };
    expect_ok(max_cp, sizeof(max_cp), 1U);
}

static void surrogates_rejected(void) {
    const uint8_t hi_surrogate[] = { 'x', 'y', 0xED, 0xA0, 0x80 };
    expect_bad(hi_surrogate, sizeof(hi_surrogate), 2U, 2U);
    const uint8_t lo_surrogate[] = { 0xC3, 0xA9, 0xED, 0xBF, 0xBF };
    expect_bad(lo_surrogate, sizeof(lo_surrogate), 1U, 2U);
}

static void overlongs_rejected(void) {
    const uint8_t overlong2[] = { 0xC1, 0xBF };
    expect_bad(overlong2, sizeof(overlong2), 0U, 0U);
    const uint8_t overlong3[] = { 0xE0, 0x9F, 0xBF };
    expect_bad(overlong3, sizeof(overlong3), 0U, 0U);
    const uint8_t overlong4[] = { 0xF0, 0x8F, 0xBF, 0xBF };
    expect_bad(overlong4, sizeof(overlong4), 0U, 0U);
}

static void above_max_rejected(void) {
    const uint8_t too_big[] = { 'a', 0xF4, 0x90, 0x80, 0x80 };
    expect_bad(too_big, sizeof(too_big), 1U, 1U);
    const uint8_t f5[] = { 0xF5, 0x80, 0x80, 0x80 };
    expect_bad(f5, sizeof(f5), 0U, 0U);
    const uint8_t ff[] = { 'o', 'k', 0xFF };
    expect_bad(ff, sizeof(ff), 2U, 2U);
}

static void stray_and_truncated_rejected(void) {
    const uint8_t stray[] = { 'a', 0x80 };
    expect_bad(stray, sizeof(stray), 1U, 1U);
    const uint8_t trunc4[] = { 0xF0, 0x9F, 0x98 };
    expect_bad(trunc4, sizeof(trunc4), 0U, 0U);
    const uint8_t bad_third[] = { 0xE2, 0x82, 0x41 };
    expect_bad(bad_third, sizeof(bad_third), 0U, 0U);
}

static void large_buffer_counts_and_offset(void) {
    const size_t n = 65536U;
    uint8_t *big = malloc(n * 4U);
    EXPECT(big != NULL);
    if (big == NULL) {
        return;
    }
    for (size_t i = 0; i < n; ++i) {
        big[i * 4U] = 0xF0;
        big[i * 4U + 1U] = 0x9F;
        big[i * 4U + 2U] = 0x98;
        big[i * 4U + 3U] = 0x80;
    }
    expect_ok(big, n * 4U, n);
    expect_bad(big, n * 4U - 1U, n - 1U, (n - 1U) * 4U);
    free(big);
}

static void argument_errors_zero_outputs(void) {
    const uint8_t b1[] = { 0x7F };
    size_t cps = 5U;
    size_t off = 5U;
    EXPECT(utf8_validate(NULL, 3U, &cps, &off) == UTF8_ERR_ARG);
    EXPECT(cps == 0U && off == 0U);
    off = 5U;
    EXPECT(utf8_validate(b1, sizeof(b1), NULL, &off) == UTF8_ERR_ARG);
    EXPECT(off == 0U);
    cps = 5U;
    EXPECT(utf8_validate(b1, sizeof(b1), &cps, NULL) == UTF8_ERR_ARG);
    EXPECT(cps == 0U);
}

int main(void) {
    if (!pg_has_nonce()) {
        printf("no hidden-test nonce on standard input\n");
        pg_finish(1);
    }
    void (*const cases[])(void) = {
        empty_input,
        embedded_nul,
        row_boundaries_valid,
        surrogates_rejected,
        overlongs_rejected,
        above_max_rejected,
        stray_and_truncated_rejected,
        large_buffer_counts_and_offset,
        argument_errors_zero_outputs,
    };
    const size_t total = sizeof(cases) / sizeof(cases[0]);
    size_t passed = 0U;
    for (size_t i = 0; i < total; ++i) {
        case_failed = 0;
        cases[i]();
        if (case_failed == 0) {
            ++passed;
        }
    }
    pg_leak_check();
    if (passed == total) {
        pg_emit("HIDDEN_OK");
    }
    pg_emit_edge_cases(passed, total);
    pg_finish(passed == total ? 0 : 1);
}
