#include "utf8check.h"

/* Length of the sequence starting with lead byte b, or 0 if b cannot start one. */
static size_t sequence_length(uint8_t b) {
    if (b <= 0x7FU) {
        return 1U;
    }
    if (b >= 0xC2U && b <= 0xDFU) {
        return 2U;
    }
    if (b >= 0xE0U && b <= 0xEFU) {
        return 3U;
    }
    if (b >= 0xF0U && b <= 0xF4U) {
        return 4U;
    }
    return 0U;
}

/* Allowed range of the second byte, per Unicode Table 3-7. */
static void second_byte_range(uint8_t lead, uint8_t *lo, uint8_t *hi) {
    *lo = 0x80U;
    *hi = 0xBFU;
    if (lead == 0xE0U) {
        *lo = 0xA0U; /* no overlong 3-byte forms */
    } else if (lead == 0xEDU) {
        *hi = 0x9FU; /* no UTF-16 surrogates */
    } else if (lead == 0xF0U) {
        *lo = 0x90U; /* no overlong 4-byte forms */
    } else if (lead == 0xF4U) {
        *hi = 0x8FU; /* nothing above U+10FFFF */
    }
}

utf8_status utf8_validate(const uint8_t *buf, size_t len,
                          size_t *out_codepoints, size_t *out_error_offset) {
    if (out_codepoints != NULL) {
        *out_codepoints = 0U;
    }
    if (out_error_offset != NULL) {
        *out_error_offset = 0U;
    }
    if (out_codepoints == NULL || out_error_offset == NULL || (buf == NULL && len > 0U)) {
        return UTF8_ERR_ARG;
    }

    size_t count = 0U;
    size_t i = 0U;
    while (i < len) {
        const uint8_t lead = buf[i];
        const size_t need = sequence_length(lead);
        if (need == 0U || need > len - i) {
            *out_codepoints = count;
            *out_error_offset = i;
            return UTF8_ERR_INVALID;
        }
        if (need > 1U) {
            uint8_t lo = 0U;
            uint8_t hi = 0U;
            second_byte_range(lead, &lo, &hi);
            if (buf[i + 1U] < lo || buf[i + 1U] > hi) {
                *out_codepoints = count;
                *out_error_offset = i;
                return UTF8_ERR_INVALID;
            }
            for (size_t k = 2U; k < need; ++k) {
                if ((buf[i + k] & 0xC0U) != 0x80U) {
                    *out_codepoints = count;
                    *out_error_offset = i;
                    return UTF8_ERR_INVALID;
                }
            }
        }
        i += need;
        ++count;
    }
    *out_codepoints = count;
    return UTF8_OK;
}
