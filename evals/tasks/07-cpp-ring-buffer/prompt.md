# Task 07: C++23 RAII Bounded RingBuffer Template

## Public Contract
Implement header-only `include/ring_buffer.hpp` (C++23, zero raw `new`/`delete`) and unit tests in `tests/test_ring_buffer.cpp`. Do not modify locked `include/test_check.hpp`.
- Declare `BufferError` and `RingBuffer` in the **global namespace** (no enclosing `namespace`); the grader's acceptance tests use them unqualified.
- `enum class BufferError { empty, full, invalid_capacity };`
- `RingBuffer<T>` with `explicit RingBuffer(std::size_t capacity)`, move constructor/assignment resetting moved-from source to `size() == 0, capacity() == 0, empty() == true`, `push(T) -> std::expected<void, BufferError>`, `pop() -> std::expected<T, BufferError>`, `size()`, `capacity()`, `empty()`, `full()`.
- Must support move-constructible, non-move-assignable types (`slots_[tail_].emplace(std::move(value))`).
- `capacity == 0`: `push` returns `BufferError::invalid_capacity`, `pop` returns `BufferError::empty`, `full()` is `true`.
