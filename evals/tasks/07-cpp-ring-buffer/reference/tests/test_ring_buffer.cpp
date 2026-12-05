#include "ring_buffer.hpp"
#include "test_check.hpp"
int main() {
    RingBuffer<int> rb(2);
    CHECK(rb.push(1).has_value());
    auto v = rb.pop();
    CHECK(v.has_value() && *v == 1);
    return 0;
}
