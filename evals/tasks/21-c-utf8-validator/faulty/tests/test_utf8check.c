#include <string.h>

#include "test_check.h"
#include "utf8check.h"

static utf8_status run(const char *s, size_t *cps, size_t *off) {
    return utf8_validate((const uint8_t *)s, strlen(s), cps, off);
}

int main(void) {
    size_t cps = 99U;
    size_t off = 99U;

    CHECK(run("hello", &cps, &off) == UTF8_OK);
    CHECK(cps == 5U && off == 0U);

    CHECK(run("caf\xC3\xA9 \xE2\x82\xAC \xF0\x9F\x98\x80", &cps, &off) == UTF8_OK);
    CHECK(cps == 8U);

    CHECK(run("ab\xC3", &cps, &off) == UTF8_ERR_INVALID);
    CHECK(cps == 2U && off == 2U);

    CHECK(run("a\xC3\x28", &cps, &off) == UTF8_ERR_INVALID);
    CHECK(cps == 1U && off == 1U);

    CHECK(run("\xC0\x80", &cps, &off) == UTF8_ERR_INVALID);
    CHECK(cps == 0U && off == 0U);

    CHECK(utf8_validate(NULL, 0U, &cps, &off) == UTF8_OK);
    CHECK(cps == 0U);
    CHECK(utf8_validate((const uint8_t *)"a", 1U, NULL, &off) == UTF8_ERR_ARG);
    return 0;
}
