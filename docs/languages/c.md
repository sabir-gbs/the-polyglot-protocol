# C

Use C for low-level systems code, embedded interfaces, ABI boundaries, or
projects that already use C. Prefer Python for operational scripts around C
projects.

## Standard And Toolchain

- Use C23 for new code when supported; otherwise preserve the project standard.
- Prefer CMake or Makefile targets that compile and test the exact same
  sanitizer-instrumented binary (`-std=c23 -Wall -Wextra -Werror -Wpedantic -Wshadow -Wconversion -fsanitize=address,undefined -fno-omit-frame-pointer -g`).

## Tooling

```sh
cc --version
cmake -S . -B build -DCMAKE_C_STANDARD=23 -DCMAKE_C_FLAGS="-Wall -Wextra -Werror -Wpedantic -Wshadow -Wconversion -fsanitize=address,undefined -fno-omit-frame-pointer -g"
cmake --build build
ctest --test-dir build --output-on-failure --no-tests=error
```

## Generation Rules

Check every allocation, integer conversion, bounds check, and syscall return.
Never use unbounded functions (`gets`, `strcpy`, `strcat`, `sprintf`). Use
fixed-width integer types (`uint8_t`, `uint16_t`, `uint32_t`) with explicit
byte-order shifts for wire formats, convert to `size_t` with bounds checks, and
route multi-resource cleanup through a single `goto cleanup;` label.

## Source Documentation And Comments

Use header comments for public functions, structs, ownership rules, lifetime
expectations, thread safety, and `enum` error codes. Comment invariants, buffer
sizes, aliasing assumptions, and overflow guards.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| `*(const uint16_t *)ptr` cast on byte buffer | Unaligned access & strict-aliasing UB (UBSan abort) | Decode via unsigned byte shifts: `(uint16_t)(((uint16_t)b[0] << 8) \| b[1])` |
| `strcpy` / `sprintf` into fixed buffers | Stack/heap buffer overflow | Use `snprintf`/`memcpy` with explicit checked lengths |
| Unchecked `malloc`/`realloc` (`p = realloc(p, n)`) | NULL dereference or leaked original pointer | Assign to temp pointer; check `NULL` before overwriting |
| Overflow check `n > SIZE_MAX / sz` when `sz == 0` or signed overflow | Division by zero or signed UB | Check `sz != 0 && n > SIZE_MAX / sz`; for addition check `b > SIZE_MAX - a`; use `<stdckdint.h>` (`ckd_add`/`ckd_mul`) in C23 |
| Early `return` leaking memory/FDs | Leaks resources on error branches | Initialize handles to `NULL` and free in one `cleanup:` block |
| Using `assert()` in tests under `-DNDEBUG` | Assertions compile out silently in Release builds | Use an explicit `CHECK(cond)` macro calling `abort()` regardless of `NDEBUG` |

## Idiomatic Code Patterns

```c
// BAD: magic -1 error, unaligned cast UB, early leak
int bad_decode(const uint8_t *buf, uint8_t **out) {
    uint16_t len = *(const uint16_t *)(buf + 1); // UB + endian bug + no bounds check
    *out = malloc(len);
    memcpy(*out, buf + 3, len);
    return 0;
}

// GOOD: typed enum status, safe big-endian decode, checked bounds, single cleanup
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef enum {
    FRAME_OK = 0,
    FRAME_ERR_INVALID_ARG = 1,
    FRAME_ERR_TRUNCATED = 2,
    FRAME_ERR_OOM = 3,
} frame_status;

static uint16_t read_be16(const uint8_t *b) {
    return (uint16_t)(((uint16_t)b[0] << 8U) | (uint16_t)b[1]);
}

frame_status decode_payload(const uint8_t *buf, size_t len, uint8_t **out, size_t *out_len) {
    if (buf == NULL || out == NULL || out_len == NULL) {
        return FRAME_ERR_INVALID_ARG;
    }
    *out = NULL;
    *out_len = 0;
    uint8_t *copy = NULL;
    frame_status status = FRAME_OK;

    if (len < 3U) {
        status = FRAME_ERR_TRUNCATED;
        goto cleanup;
    }
    uint16_t payload_len = read_be16(buf + 1);
    if ((size_t)payload_len > len - 3U) {
        status = FRAME_ERR_TRUNCATED;
        goto cleanup;
    }
    if (payload_len > 0U) {
        copy = malloc((size_t)payload_len);
        if (copy == NULL) {
            status = FRAME_ERR_OOM;
            goto cleanup;
        }
        memcpy(copy, buf + 3, (size_t)payload_len);
    }
    *out = copy;
    *out_len = (size_t)payload_len;
    copy = NULL;
cleanup:
    free(copy);
    return status;
}
```

## Best Practice Examples

- Bad: return raw magic integers without context. Good: define an explicit
  `enum` status and document ownership of out-parameters.
- Bad: allocate memory and return early on failure paths. Good: initialize
  pointers to `NULL`, use one `cleanup:` label, and test failure paths.
- Bad: assume `size_t` is fixed-width across platforms on the wire. Good: use
  `uint8_t`/`uint16_t`/`uint32_t` on the wire and validate before converting to
  `size_t`.

## Project Discovery And Structure

Inspect build files (`CMakeLists.txt`, `Makefile`, `meson.build`), compiler
flags, target ABI/platforms, headers, error conventions, and sanitizer/test
targets before editing.

## Design Patterns And Architecture

Use lightweight patterns: opaque structs in headers for encapsulation,
function-pointer tables for pluggable behavior, and explicit `init`/`destroy`
pairs. Avoid hidden globals and allocation-heavy abstractions.

## Algorithmic Complexity And Dynamic Programming

State time and space complexity for non-trivial algorithms. Prefer cache-local
`O(n)` scans, flat arrays, indexed lookup tables, and sorted arrays + binary
search. Enforce explicit overflow and memory-cap checks.

## Senior Architecture Decisions

Keep systems resource-bounded: fixed-capacity ring buffers or bounded queues
with explicit ownership, backpressure, and shutdown hooks. Never spawn
unbounded threads or buffers.

## Concurrency Parallelism And Hardware Acceleration

Use `pthreads` / C11 `<stdatomic.h>` only with documented lock hierarchy,
memory ordering, and clean shutdown. Validate with ThreadSanitizer
(`-fsanitize=thread`) and stress tests before shipping.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- `INT_MIN / -1`, `abs(INT_MIN)`, `INT_MAX + 1`: signed overflow is undefined
  behavior; check before the operation.
- `n == 0` with `n - 1` on a `size_t`: it wraps to a huge value.
- A string exactly the buffer size: room for the `NUL` byte (`len + 1`);
  `strncpy` may leave no terminator; check the `snprintf` return value for
  truncation.
- A short read: `fread` and `read` may return fewer bytes than asked; tell EOF
  from error with `feof` and `ferror`.
- Byte `0xFF` read with `getc`: store the result in an `int` so it is not
  confused with `EOF`.
- Bytes above `0x7F` passed to `isdigit` or `isspace`: cast to
  `unsigned char` first.
- Every error path: memory and files are freed; run tests under ASan, UBSan,
  and LeakSanitizer. For parsers, fuzz with libFuzzer (`-fsanitize=fuzzer`)
  when clang is available.

## Verification Gate

Configure, build, and execute the exact same sanitizer-instrumented test target
(if `GATES.md` exists, it replaces this section):

```sh
cmake -S . -B build -DCMAKE_C_STANDARD=23 -DCMAKE_C_FLAGS="-Wall -Wextra -Werror -Wpedantic -Wshadow -Wconversion -fsanitize=address,undefined -fno-omit-frame-pointer -g"
cmake --build build
ctest --test-dir build --output-on-failure --no-tests=error
```

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
