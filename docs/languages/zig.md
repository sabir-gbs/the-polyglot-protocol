# Zig

Use Zig for systems code, low-level tooling, cross-compilation, and repositories
that already use Zig.

## Runtime And Build

- Use stable Zig, currently `0.16.0`.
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
`@cImport`; it is deprecated in 0.16 and removed in 0.17. Use the build
system's translate-C step for the pinned Zig version.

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

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
