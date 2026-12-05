#include "tlv.h"
#include <stdlib.h>
void tlv_free_frames(tlv_frame *frames, size_t count) { (void)frames; (void)count; }
tlv_status tlv_decode_all(const uint8_t *buf, size_t len, tlv_frame **out_frames, size_t *out_count) {
    (void)buf; (void)len;
    if (out_frames != NULL) { *out_frames = NULL; }
    if (out_count != NULL) { *out_count = 0U; }
    return TLV_OK;
}
