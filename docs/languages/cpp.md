# C++

Use C++ for performance-sensitive systems, native libraries, engines, and
projects that already use C++. Prefer Python for operational scripts around C++
projects.

## Standard And Toolchain

- Use C++23 for new code when supported (`std::expected`, `std::span`,
  `std::string_view`, `std::jthread`); otherwise preserve the project standard.
- Configure and execute tests against the exact same sanitizer-instrumented
  build (`-std=c++23 -Wall -Wextra -Werror -Wpedantic -Wshadow -Wconversion -fsanitize=address,undefined -fno-omit-frame-pointer -g`).

## Tooling

```sh
c++ --version
cmake -S . -B build -DCMAKE_CXX_STANDARD=23 -DCMAKE_CXX_FLAGS="-Wall -Wextra -Werror -Wpedantic -Wshadow -Wconversion -fsanitize=address,undefined -fno-omit-frame-pointer -g"
cmake --build build
ctest --test-dir build --output-on-failure --no-tests=error
```

## Generation Rules

Enforce RAII and Rule of Zero everywhere: never use owning raw `new`/`delete`.
Prefer value types, `std::unique_ptr`, `std::vector`, `std::optional`,
`std::expected`, `std::span`, and `std::string_view` (with explicit lifetime
care). Avoid C-style casts and hidden global state.

## Source Documentation And Comments

Document public APIs, template constraints (`requires`), ownership, lifetime
guarantees, exception safety, and thread safety. Comment synchronization
invariants and intentional casts; never restate types or obvious RAII.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| Raw `new` / `delete` ownership | Leaks on exceptions & early returns | Use value types, `std::make_unique`, or RAII containers |
| Returning `std::string_view` / `span` to local temporary | Dangling reference (UB) | Return owning `std::string` / `std::vector` or borrow caller storage |
| Rule-of-5 violation (custom destructor without copy/move) | Double-free on copy | Follow Rule of Zero (use smart pointers/containers) or define all 5 |
| `assert()` in tests under `-DNDEBUG` | Test assertions vanish in Release builds | Use a `CHECK(cond)` macro or test framework that aborts regardless of `NDEBUG` |
| Unchecked `vec[i]` on untrusted index | Out-of-bounds UB | Validate bounds or use `.at(i)` at boundaries |
| Missing `virtual ~Base() = default;` on polymorphic base | UB on delete via base pointer | Always declare virtual destructor on polymorphic bases |
| Capturing locals by `[&]` in async/escaped lambdas | Dangling references when scope exits | Capture by value `[=]` / explicit moves for escaping callbacks |

## Idiomatic Code Patterns

```cpp
// BAD: raw new/delete, dangling view, unchecked indexing
std::string_view bad_label(int id) {
    auto* buf = new std::string("item-" + std::to_string(id));
    return *buf; // leaks buf or dangles if deleted
}

// GOOD: Rule of Zero, std::expected<void, E> + std::expected<T, E>, emplace for move-only types
#include <cstddef>
#include <expected>
#include <utility>
#include <vector>

enum class StackError { full, empty, invalid_capacity };

template <typename T>
class BoundedStack {
public:
    explicit BoundedStack(std::size_t limit) : limit_(limit) { items_.reserve(limit); }

    [[nodiscard]] std::expected<void, StackError> push(T value) {
        if (limit_ == 0U) return std::unexpected(StackError::invalid_capacity);
        if (items_.size() == limit_) return std::unexpected(StackError::full);
        items_.emplace_back(std::move(value));
        return {};
    }

    [[nodiscard]] std::expected<T, StackError> pop() {
        if (items_.empty()) return std::unexpected(StackError::empty);
        T top = std::move(items_.back());
        items_.pop_back();
        return top;
    }

private:
    std::vector<T> items_;
    std::size_t limit_{0};
};
```

## Best Practice Examples

- Bad: manage ownership with raw `new` and `delete`. Good: use Rule of Zero,
  RAII, `std::unique_ptr`, and standard containers.
- Bad: catch `(...)` and continue silently. Good: use `std::expected` or typed
  exceptions at boundaries and preserve invariants.
- Bad: optimize with manual pointer arithmetic first. Good: measure, pick
  contiguous containers (`std::vector`), and verify with sanitizers.

## Project Discovery And Structure

Inspect build files, C++ standard flag, compiler flags, exception/RTTI policy,
namespaces, headers, tests (GTest/Catch2/custom `CHECK`), and sanitizer targets
before coding.

## Design Patterns And Architecture

Prefer Rule of Zero, value semantics, concepts/templates, and composition over
deep inheritance hierarchies. Avoid virtual dispatch and heap churn in hot
loops unless measured.

## Algorithmic Complexity And Dynamic Programming

State time/space complexity for non-trivial algorithms. Prefer cache-friendly
contiguous `std::vector`, `reserve()`, `std::span`, and standard `<algorithm>`
utilities over node-based containers (`std::list`, `std::map`) in hot paths.

## Senior Architecture Decisions

Bound all queues, caches, and thread pools with backpressure and clean
cancellation (`std::stop_token`). Prefer proven libraries over custom brokers.

## Concurrency Parallelism And Hardware Acceleration

Prefer `std::jthread`, `std::stop_token`, `std::scoped_lock`, and bounded
queues over detached threads or manual lock/unlock pairs. Verify concurrent
code under `-fsanitize=thread` and benchmark before adding SIMD/GPU paths.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- `v.size() - 1` on an empty vector: unsigned wrap; check `empty()` first.
- `front()`, `back()`, or `*begin()` on an empty container: undefined behavior.
- `push_back` or `erase` while iterating: iterator invalidation; use the
  erase-remove idiom or index carefully.
- A `std::string_view` or reference to a temporary: dangling after the full
  expression ends.
- `std::numeric_limits<int>::min()` and `max()` inputs: signed overflow is
  undefined behavior, as in C.
- Self-assignment, self-move, and use of a moved-from object: state stays valid.
- A throwing path: the object state is unchanged after the exception (strong
  guarantee) and no resource leaks; run tests under ASan and UBSan.

## Verification Gate

Configure, build, and execute the exact same sanitizer-instrumented test target
(if `GATES.md` exists, it replaces this section):

```sh
cmake -S . -B build -DCMAKE_CXX_STANDARD=23 -DCMAKE_CXX_FLAGS="-Wall -Wextra -Werror -Wpedantic -Wshadow -Wconversion -fsanitize=address,undefined -fno-omit-frame-pointer -g"
cmake --build build
ctest --test-dir build --output-on-failure --no-tests=error
```

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
