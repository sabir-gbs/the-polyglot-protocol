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

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
