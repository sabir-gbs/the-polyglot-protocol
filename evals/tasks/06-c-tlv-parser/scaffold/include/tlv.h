#ifndef TLV_H
#define TLV_H
#include <stddef.h>
#include <stdint.h>
#define TLV_MAX_VALUE_LEN 4096U
typedef enum {
    TLV_OK = 0,
    TLV_ERR_INVALID_ARG = 1,
    TLV_ERR_TRUNCATED = 2,
    TLV_ERR_TOO_LARGE = 3,
    TLV_ERR_OOM = 4
} tlv_status;
typedef struct {
    uint8_t type;
    uint16_t length;
    uint8_t *value;
} tlv_frame;
tlv_status tlv_decode_all(const uint8_t *buf, size_t len, tlv_frame **out_frames, size_t *out_count);
void tlv_free_frames(tlv_frame *frames, size_t count);
#endif
