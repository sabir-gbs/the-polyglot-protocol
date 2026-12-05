#include "tlv.h"

#include <stdlib.h>
#include <string.h>

static uint16_t read_be16(const uint8_t *ptr) {
    return (uint16_t)(((uint16_t)ptr[0] << 8U) | (uint16_t)ptr[1]);
}

void tlv_free_frames(tlv_frame *frames, size_t count) {
    if (frames == NULL) {
        return;
    }
    for (size_t i = 0; i < count; ++i) {
        free(frames[i].value);
    }
    free(frames);
}

tlv_status tlv_decode_all(
    const uint8_t *buf,
    size_t len,
    tlv_frame **out_frames,
    size_t *out_count
) {
    if (out_frames != NULL) {
        *out_frames = NULL;
    }
    if (out_count != NULL) {
        *out_count = 0U;
    }
    if (out_frames == NULL || out_count == NULL || (buf == NULL && len > 0U)) {
        return TLV_ERR_INVALID_ARG;
    }
    if (len == 0U) {
        return TLV_OK;
    }

    tlv_frame *items = NULL;
    size_t count = 0U;
    size_t cap = 0U;
    size_t offset = 0U;
    tlv_status status = TLV_OK;

    while (offset < len) {
        if (len - offset < 3U) {
            status = TLV_ERR_TRUNCATED;
            goto cleanup;
        }
        uint8_t frame_type = buf[offset];
        uint16_t frame_len = read_be16(buf + offset + 1U);
        offset += 3U;

        if (frame_len > TLV_MAX_VALUE_LEN) {
            status = TLV_ERR_TOO_LARGE;
            goto cleanup;
        }
        if ((size_t)frame_len > len - offset) {
            status = TLV_ERR_TRUNCATED;
            goto cleanup;
        }
        if (count == cap) {
            size_t next_cap = (cap == 0U) ? 4U : cap * 2U;
            if (next_cap < cap || next_cap > SIZE_MAX / sizeof(tlv_frame)) {
                status = TLV_ERR_OOM;
                goto cleanup;
            }
            tlv_frame *grown = realloc(items, next_cap * sizeof(tlv_frame));
            if (grown == NULL) {
                status = TLV_ERR_OOM;
                goto cleanup;
            }
            items = grown;
            cap = next_cap;
        }

        uint8_t *copy = NULL;
        if (frame_len > 0U) {
            copy = malloc((size_t)frame_len);
            if (copy == NULL) {
                status = TLV_ERR_OOM;
                goto cleanup;
            }
            memcpy(copy, buf + offset, (size_t)frame_len);
        }
        items[count].type = frame_type;
        items[count].length = frame_len;
        items[count].value = copy;
        count += 1U;
        offset += (size_t)frame_len;
    }

    *out_frames = items;
    *out_count = count;
    items = NULL;
    count = 0U;

cleanup:
    tlv_free_frames(items, count);
    return status;
}
