#pragma once
#include <cstddef>
#include <expected>
#include <optional>
#include <vector>
enum class BufferError { empty, full, invalid_capacity };
template <typename T>
class RingBuffer {
public:
    explicit RingBuffer(std::size_t cap) : slots_(cap), cap_(cap) {}
    [[nodiscard]] std::expected<void, BufferError> push(T) { return {}; }
    [[nodiscard]] std::expected<T, BufferError> pop() { return std::unexpected(BufferError::empty); }
    [[nodiscard]] std::size_t size() const noexcept { return 0; }
    [[nodiscard]] std::size_t capacity() const noexcept { return cap_; }
    [[nodiscard]] bool empty() const noexcept { return true; }
    [[nodiscard]] bool full() const noexcept { return false; }
private:
    std::vector<std::optional<T>> slots_;
    std::size_t cap_{0};
};
