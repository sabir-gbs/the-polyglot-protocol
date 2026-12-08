# Swift

Use Swift for iOS, macOS, watchOS, tvOS, Swift packages, and repositories that
already use Swift.

## Runtime And Package Management

- Use the current stable Swift or Xcode toolchain verified from swift.org or
  Xcode release notes.
- Use Swift Package Manager unless the project uses Xcode projects, CocoaPods,
  or another existing setup.
- Preserve deployment target constraints.

## Tooling

```sh
swift --version
swift format lint --recursive Sources Tests
swift format --in-place --recursive Sources Tests
swift test
xcodebuild test
```

## Generation Rules

Prefer value types, explicit access control, structured concurrency, and clear
error handling. Keep UI code accessible and separate business logic from views.

## Source Documentation And Comments

Use Swift documentation comments for public types, protocols, functions,
properties, packages, and framework APIs. Document actor isolation, async
behavior, errors, platform availability, and UI accessibility assumptions. Use
inline comments for intent, lifecycle, and platform workarounds only.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| `!`, `try!`, or `as!` on outside data | Crashes the app | `guard let`, `throws`, `as?` |
| `array[index]` unchecked | Traps when out of range | Check `array.indices.contains(index)` |
| A stored closure that uses `self` | Retain cycle | `[weak self]` |
| A bare `Task { }` | Its error is dropped and nothing cancels it | Keep the handle, or use `async let` or a task group |
| Checking actor state, then `await` | Other calls can change it while suspended | Check again after the `await` |

## Idiomatic Code Patterns

```swift
// BAD: crashes when PORT is missing or not a number
func badPort(_ environment: [String: String]) -> Int {
    Int(environment["PORT"]!)!
}
```

GOOD:

```swift
enum PortError: Error, Equatable {
    case invalid(String)
}

/// Returns the configured port, 8080 when unset, or throws for bad text.
func port(from environment: [String: String]) throws -> Int {
    guard let raw = environment["PORT"] else { return 8080 }
    guard let port = Int(raw), (1...65535).contains(port) else {
        throw PortError.invalid(raw)
    }
    return port
}
```

## Best Practice Examples

- Bad: force unwrap values from user input or network data. Good: validate,
  model absence explicitly, and surface recoverable errors.
- Bad: perform heavy work on the main actor. Good: isolate UI updates, move
  expensive work off the main path, and test cancellation.
- Bad: couple views directly to persistence or networking. Good: use clear
  state models and service boundaries that can be tested.

## Project Discovery And Structure

Before generating Swift, inspect package or Xcode project settings, deployment
targets, platform frameworks, concurrency model, tests, and UI architecture.
Preserve module boundaries, access control, naming, and platform availability.

## Design Patterns And Architecture

Prefer value types, protocols, extensions, actors, and SwiftUI or UIKit-native
patterns. Use MVVM, Coordinator, Adapter, or Repository only when they match the
project and improve boundaries. Avoid reference-heavy or protocol-heavy designs
in performance-sensitive code.

## Algorithmic Complexity And Dynamic Programming

Document complexity for collection transforms, UI state updates, and async
pipelines. Prefer `O(n)` passes, dictionaries/sets, lazy sequences, and
precomputed indexes over nested scans. Use dynamic programming only when state
and recurrence are clear, memory is bounded, and UI responsiveness is protected.
Benchmark hot paths and avoid copy-on-write surprises.

## Senior Architecture Decisions

For Apple clients, keep durable queueing on the server or platform background
task APIs. Use local caches, operation queues, async sequences, and actors with
cancellation, bounded work, and clear UI state. Document sync conflict handling,
retry policy, telemetry, and idempotency for network mutations.

## Concurrency Parallelism And Hardware Acceleration

Use Swift concurrency, actors, tasks, and operation queues with cancellation and main-actor boundaries. Keep UI work on the main actor and CPU-heavy work off it. Use Metal, Accelerate, Core ML, or GPU-backed frameworks only when profiling shows large numeric, image, ML, or rendering workloads benefit. Protect battery, thermal limits, and memory.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- `removeFirst()` and `removeLast()` trap on an empty array.
- `Int.max + 1` and `abs(Int.min)` trap; use `addingReportingOverflow`.
- `String.count` counts user-visible characters, not bytes, and there is no
  integer subscript.
- A cancelled task keeps running unless it calls `Task.checkCancellation()`
  or awaits something that does.
- JSON with a missing key, `null`, or a wrong type: decide per property.
- Fixed date formats need the `en_US_POSIX` locale.

## Verification Gate

Run all applicable gates (if `GATES.md` exists, it replaces this section):

```sh
swift format lint --strict --recursive Sources Tests
swift build -Xswiftc -warnings-as-errors
swift test
```

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
