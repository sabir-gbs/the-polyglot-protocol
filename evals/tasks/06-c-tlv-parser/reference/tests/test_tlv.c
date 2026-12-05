#include "test_check.h"
#include "tlv.h"
int main(void) {
    tlv_frame *frames = NULL;
    size_t count = 0;
    const uint8_t one[] = { 0x05, 0x00, 0x01, 0x42 };
    CHECK(tlv_decode_all(one, sizeof(one), &frames, &count) == TLV_OK);
    CHECK(count == 1 && frames[0].type == 5 && frames[0].value[0] == 0x42);
    tlv_free_frames(frames, count);
    return 0;
}
