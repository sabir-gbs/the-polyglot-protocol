# Dart

Use Dart for Dart packages, command-line tools, and Flutter applications. Use
Flutter only when the project is already Flutter or the user asks for it.

## Runtime And Package Management

- Use stable Dart, currently `3.12.0`.
- Preserve `pubspec.yaml`, lockfiles, and existing package layout.
- Keep Flutter SDK requirements separate from plain Dart requirements.

## Tooling

```sh
dart --version
dart pub get  # Flutter packages: run "flutter pub get" instead
dart format .
dart analyze
dart test
```

## Generation Rules

Prefer strong types, immutable data where practical, null-safety, and explicit
async error handling. Keep widgets small in Flutter and separate UI from domain
logic.

## Source Documentation And Comments

Use Dart documentation comments (`///`) for public libraries, classes, methods,
widgets, and package APIs. Document async behavior, thrown exceptions, state
ownership, and widget responsibilities. Use inline comments for non-obvious
layout, platform, and lifecycle decisions; avoid comments that restate code.

## Best Practice Examples

- Bad: put network calls, parsing, and widget state in one build method. Good:
  isolate services, typed models, and UI state with testable boundaries.
- Bad: ignore `Future` errors. Good: await explicitly, handle typed failures,
  and show stable loading, success, empty, and error states.
- Bad: rebuild expensive widgets on every state change. Good: split widgets,
  use const constructors, and profile before optimizing.

## Project Discovery And Structure

Before generating Dart, inspect `pubspec.yaml`, SDK constraints, package layout,
Flutter usage, state management, routing, tests, and analyzer settings. Preserve
library boundaries, widget structure, and generated-code conventions.

## Design Patterns And Architecture

Prefer immutable models, small widgets, services, repositories at I/O
boundaries, and framework-native state patterns. Use Provider, Bloc, Riverpod,
or MVVM only when the project already uses them or the complexity warrants it.
Avoid rebuilding large widget trees unnecessarily.

## Algorithmic Complexity And Dynamic Programming

Document complexity for collection transforms, isolates, and UI-facing data
flows. Prefer `O(n)` passes, maps/sets, lazy iterables, and indexed lookups over
nested scans. Use dynamic programming only with clear state, transitions, base
cases, and memory bounds. Keep expensive work out of Flutter build methods and
measure before adding complex caching.

## Senior Architecture Decisions

In Flutter or Dart clients, prefer local state, repositories, offline cache, and
bounded background work before adding distributed patterns. Use queues on the
server side or through platform services for durable background processing.
Document cache invalidation, retry policy, cancellation, telemetry, and
idempotency for sync flows and external API calls.

## Concurrency Parallelism And Hardware Acceleration

Use async/await for I/O and isolates for CPU-bound work that would block the UI or event loop. Keep isolate messages small enough that transfer overhead is worth it. In Flutter, keep build methods cheap and move heavy work off the UI isolate. Use GPU through Flutter rendering or specialized plugins only when profiling shows CPU rendering or compute is the bottleneck.

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
