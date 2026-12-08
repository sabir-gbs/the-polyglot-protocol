# Zig

Use Zig for systems code, low-level tooling, cross-compilation, and repositories
that already use Zig.

## Runtime And Build

- Use stable Zig, currently `0.17.1`.
- Avoid master or nightly unless the user explicitly accepts instability.
- Preserve `build.zig`, package structure, and target matrix.

## Tooling

```sh
zig version
zig fmt .
zig build
zig test path/to/file.zig
```

## Generation Rules

Handle errors explicitly, keep allocation ownership clear, avoid hidden global
state, and test comptime-heavy code. Document target assumptions and allocator
lifetimes.

## Source Documentation And Comments

Use doc comments for public declarations, modules, build options, allocator
contracts, and target assumptions. Comment comptime behavior, ownership,
sentinel and alignment assumptions, error-set intent, and FFI boundaries. Avoid
comments that restate simple declarations.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| `catch unreachable` on input errors | Panics in safe builds, undefined behavior in `ReleaseFast` | `try`, or handle the error |
| An allocation with no `errdefer` | Leaks when a later step fails | `errdefer allocator.free(buffer)` |
| `std.ArrayList(T).init(allocator)` | Removed from the standard library | `var list: std.ArrayList(T) = .empty;` and pass the allocator |
| Returning a slice of a local array | Dangling pointer | Allocate, or fill a caller's buffer |
| `@intCast` on an outside value | Panics or undefined behavior when it does not fit | `std.math.cast`, which returns `null` |

## Idiomatic Code Patterns

```zig
// BAD: leaks on the error path and crashes on bad input
fn badParse(allocator: std.mem.Allocator, text: []const u8) ![]u32 {
    const out = try allocator.alloc(u32, 1);
    out[0] = std.fmt.parseInt(u32, text, 10) catch unreachable;
    return out;
}
```

GOOD:

```zig
const std = @import("std");

/// Parses comma-separated numbers; the caller frees the result. Empty text
/// is an error.
fn parseList(allocator: std.mem.Allocator, text: []const u8) ![]u32 {
    var out: std.ArrayList(u32) = .empty;
    errdefer out.deinit(allocator);
    var parts = std.mem.splitScalar(u8, text, ',');
    while (parts.next()) |part| {
        try out.append(allocator, try std.fmt.parseInt(u32, part, 10));
    }
    return out.toOwnedSlice(allocator);
}

test "bad input frees everything" {
    const result = parseList(std.testing.allocator, "1,x");
    try std.testing.expectError(error.InvalidCharacter, result);
}
```

## Best Practice Examples

- Bad: allocate without documenting ownership. Good: pass allocators explicitly,
  define who frees memory, and test error paths.
- Bad: ignore error unions for convenience. Good: propagate or handle errors
  deliberately with context at the boundary.
- Bad: optimize with unsafe pointer assumptions first. Good: use clear slices,
  bounds-aware code, and benchmark before lower-level changes.

## Project Discovery And Structure

Before generating Zig, inspect `build.zig`, target matrix, module layout,
allocator conventions, error sets, tests, and C interop. Preserve allocation
ownership, target-specific branches, and build options. Do not generate
`@cImport`; it was removed in 0.17. Translate C headers with the official
`translate-c` package (`std.Build.Step.TranslateC` is deprecated).

## Design Patterns And Architecture

Prefer explicit structs, functions, comptime parameters, and error unions. Use
interface-like vtables or tagged unions only when variation is required. Avoid
hidden allocation, generic indirection, and comptime complexity that slows builds
without measurable benefit.

## Algorithmic Complexity And Dynamic Programming

State complexity and allocation behavior for non-trivial algorithms. Prefer
`O(n)` loops, slices, bounded arrays, hash maps, and explicit preallocation over
nested scans. Use dynamic programming only with explicit state layout, allocator
choice, base cases, and memory bounds. Avoid hidden allocation and excessive
comptime work in hot or frequently built paths.

## Senior Architecture Decisions

Keep systems architecture explicit: bounded queues, clear allocator ownership,
known thread lifetimes, cancellation, and shutdown paths. Prefer simple event
loops or proven brokers over custom distributed infrastructure. Queue consumers
need idempotency, backpressure, retry bounds, and observability hooks without
hidden allocation.

## Concurrency Parallelism And Hardware Acceleration

Use threads, event loops, atomics, and async patterns only with explicit ownership, allocator strategy, cancellation, and shutdown behavior. Bound worker queues and avoid hidden allocation. Use SIMD, GPU APIs, or accelerators only after profiling and when transfer and setup costs are justified. Test races, memory safety, and platform-specific paths.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- An empty slice, one item, and an index equal to `len`.
- `len - 1` on an empty slice overflows `usize`.
- Out of memory at each allocation: use
  `std.testing.checkAllAllocationFailures`.
- `ReleaseFast` removes safety checks: also test `-O ReleaseSafe` and keep
  checks explicit.
- A C boundary needs `[:0]const u8`, not a plain slice.
- Other targets change byte order, `usize` width, and path separators.

## Verification Gate

Run all applicable gates (if `GATES.md` exists, it replaces this section):

```sh
zig fmt --check .
zig build
zig build test
```

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
