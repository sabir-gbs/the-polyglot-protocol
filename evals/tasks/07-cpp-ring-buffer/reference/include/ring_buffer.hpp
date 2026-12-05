#pragma once

#include <cstddef>
#include <expected>
#include <optional>
#include <utility>
#include <vector>

enum class BufferError {
    empty,
    full,
    invalid_capacity,
};

template <typename T>
class RingBuffer {
public:
    explicit RingBuffer(std::size_t capacity) : slots_(capacity), capacity_(capacity) {}

    RingBuffer(RingBuffer&& other) noexcept
        : slots_(std::move(other.slots_)),
          capacity_(std::exchange(other.capacity_, 0U)),
          head_(std::exchange(other.head_, 0U)),
          tail_(std::exchange(other.tail_, 0U)),
          size_(std::exchange(other.size_, 0U)) {}

    RingBuffer& operator=(RingBuffer&& other) noexcept {
        if (this != &other) {
            slots_ = std::move(other.slots_);
            capacity_ = std::exchange(other.capacity_, 0U);
            head_ = std::exchange(other.head_, 0U);
            tail_ = std::exchange(other.tail_, 0U);
            size_ = std::exchange(other.size_, 0U);
        }
        return *this;
    }

    RingBuffer(const RingBuffer&) = delete;
    RingBuffer& operator=(const RingBuffer&) = delete;

    [[nodiscard]] std::expected<void, BufferError> push(T value) {
        if (capacity_ == 0U) {
            return std::unexpected(BufferError::invalid_capacity);
        }
        if (size_ == capacity_) {
            return std::unexpected(BufferError::full);
        }
        slots_[tail_].emplace(std::move(value));
        tail_ = (tail_ + 1U) % capacity_;
        ++size_;
        return {};
    }

    [[nodiscard]] std::expected<T, BufferError> pop() {
        if (size_ == 0U) {
            return std::unexpected(BufferError::empty);
        }
        T item = std::move(*slots_[head_]);
        slots_[head_].reset();
        head_ = (head_ + 1U) % capacity_;
        --size_;
        return item;
    }

    [[nodiscard]] std::size_t size() const noexcept { return size_; }
    [[nodiscard]] std::size_t capacity() const noexcept { return capacity_; }
    [[nodiscard]] bool empty() const noexcept { return size_ == 0U; }
    [[nodiscard]] bool full() const noexcept { return size_ == capacity_; }

private:
    std::vector<std::optional<T>> slots_;
    std::size_t capacity_{0};
    std::size_t head_{0};
    std::size_t tail_{0};
    std::size_t size_{0};
};
