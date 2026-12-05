#include "ring_buffer.hpp"
#include "test_check.hpp"
#include <cstdio>
#include <cstdlib>
#include <memory>

struct MoveConstructOnly {
    int val;
    explicit MoveConstructOnly(int v) : val(v) {}
    MoveConstructOnly(MoveConstructOnly&&) noexcept = default;
    MoveConstructOnly& operator=(MoveConstructOnly&&) = delete;
    MoveConstructOnly(const MoveConstructOnly&) = delete;
    MoveConstructOnly& operator=(const MoveConstructOnly&) = delete;
};

int main() {
    RingBuffer<MoveConstructOnly> mco(2);
    CHECK(mco.push(MoveConstructOnly{1}).has_value());
    CHECK(mco.push(MoveConstructOnly{2}).has_value());
    CHECK(mco.push(MoveConstructOnly{3}).error() == BufferError::full);
    CHECK(mco.pop()->val == 1);
    CHECK(mco.push(MoveConstructOnly{3}).has_value());
    CHECK(mco.pop()->val == 2);
    CHECK(mco.pop()->val == 3);
    CHECK(mco.empty());

    RingBuffer<std::unique_ptr<int>> rb(2);
    CHECK(rb.push(std::make_unique<int>(42)).has_value());
    RingBuffer<std::unique_ptr<int>> moved(std::move(rb));
    CHECK(rb.empty() && rb.size() == 0 && rb.capacity() == 0);
    CHECK(moved.size() == 1 && **moved.pop() == 42);

    RingBuffer<int> zero(0);
    CHECK(zero.full());
    CHECK(zero.push(1).error() == BufferError::invalid_capacity);
    CHECK(zero.pop().error() == BufferError::empty);

    const char* nonce = std::getenv("POLYGLOT_HIDDEN_NONCE");
    std::printf("HIDDEN_OK %s\n", nonce != nullptr ? nonce : "");
    return 0;
}
