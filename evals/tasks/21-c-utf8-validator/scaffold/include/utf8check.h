#ifndef UTF8CHECK_H
#define UTF8CHECK_H

#include <stddef.h>
#include <stdint.h>

typedef enum {
    UTF8_OK = 0,
    UTF8_ERR_INVALID = 1,
    UTF8_ERR_ARG = 2
} utf8_status;

/*
 * Validate that buf[0..len) is well-formed UTF-8 (RFC 3629, Unicode Table 3-7).
 * On UTF8_OK: *out_codepoints = number of code points, *out_error_offset = 0.
 * On UTF8_ERR_INVALID: *out_codepoints = code points decoded before the first
 * ill-formed sequence, *out_error_offset = byte offset where that sequence starts.
 */
utf8_status utf8_validate(const uint8_t *buf, size_t len,
                          size_t *out_codepoints, size_t *out_error_offset);

#endif
