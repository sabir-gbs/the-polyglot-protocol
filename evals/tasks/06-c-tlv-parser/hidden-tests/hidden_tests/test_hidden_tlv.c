/*
 * Grader-owned hidden tests for 06-c-tlv-parser. A failed CHECK aborts. When
 * every check passes the harness prints `HIDDEN_OK <nonce>`; the nonce
 * arrives on standard input (read by polyglot_guard.h before main runs).
 */
#include "polyglot_guard.h"

#include "test_check.h"
#include "tlv.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(void) {
    if (!pg_has_nonce()) {
        printf("no hidden-test nonce on standard input\n");
        pg_finish(1);
    }
    const uint8_t valid[] = { 0x01, 0x00, 0x02, 'h', 'i', 0x02, 0x00, 0x00 };
    tlv_frame *frames = NULL;
    size_t count = 99;
    CHECK(tlv_decode_all(valid, sizeof(valid), &frames, &count) == TLV_OK);
    CHECK(count == 2);
    CHECK(frames[0].type == 1 && frames[0].length == 2 && memcmp(frames[0].value, "hi", 2) == 0);
    CHECK(frames[1].type == 2 && frames[1].length == 0 && frames[1].value == NULL);
    tlv_free_frames(frames, count);

    tlv_frame *sentinel = (tlv_frame *)valid;
    count = 7;
    CHECK(tlv_decode_all(NULL, 5, &sentinel, &count) == TLV_ERR_INVALID_ARG);
    CHECK(sentinel == NULL && count == 0);

    const uint8_t trunc_mid[] = { 0x01, 0x00, 0x01, 'A', 0x02, 0x00, 0x05, 'B' };
    CHECK(tlv_decode_all(trunc_mid, sizeof(trunc_mid), &frames, &count) == TLV_ERR_TRUNCATED);
    CHECK(frames == NULL && count == 0);

    uint8_t max_buf[3 + TLV_MAX_VALUE_LEN];
    max_buf[0] = 0x09; max_buf[1] = 0x10; max_buf[2] = 0x00;
    memset(max_buf + 3, 0x5A, TLV_MAX_VALUE_LEN);
    CHECK(tlv_decode_all(max_buf, sizeof(max_buf), &frames, &count) == TLV_OK);
    CHECK(count == 1 && frames[0].length == TLV_MAX_VALUE_LEN);
    tlv_free_frames(frames, count);

    const uint8_t huge[] = { 0x01, 0x10, 0x01 };
    CHECK(tlv_decode_all(huge, sizeof(huge), &frames, &count) == TLV_ERR_TOO_LARGE);
    CHECK(frames == NULL && count == 0);

    pg_leak_check();
    pg_emit("HIDDEN_OK");
    pg_finish(0);
}
