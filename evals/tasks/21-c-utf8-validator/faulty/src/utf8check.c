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
        uint32_t cp = (need == 1U) ? lead : (uint32_t)(lead & (0xFFU >> (need + 1U)));
        for (size_t k = 1U; k < need; ++k) {
            if ((buf[i + k] & 0xC0U) != 0x80U) {
                *out_codepoints = count;
                *out_error_offset = i;
                return UTF8_ERR_INVALID;
            }
            cp = (cp << 6U) | (uint32_t)(buf[i + k] & 0x3FU);
        }
        /* Reject overlong forms and values past U+10FFFF. */
        if ((need == 3U && cp < 0x800U) || (need == 4U && cp < 0x10000U) || cp > 0x10FFFFU) {
            *out_codepoints = count;
            *out_error_offset = i;
            return UTF8_ERR_INVALID;
        }
        i += need;
        ++count;
    }
    *out_codepoints = count;
    return UTF8_OK;
}
