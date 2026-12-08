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

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| Calling a `Future` function without `await` | Its error skips your `try` and the order is lost | `await` it; enable the `unawaited_futures` lint |
| `value!` on outside data | Throws at runtime when the value is `null` | `if (value case final v?)`, or a real fallback with `??` |
| `json['count'] as int` | A missing key, string, or double throws a `TypeError` | Match the shape and throw `FormatException` |
| Using `BuildContext` after `await` | The widget may be gone | `if (!context.mounted) return;` |
| Never cancelling a `StreamSubscription` | Leaks and fires after dispose | `cancel()` in `dispose()` |

## Idiomatic Code Patterns

```dart
// BAD: a TypeError for every wrong shape, and negative counts pass
int badCount(Map<String, dynamic> json) => json['count'] as int;
```

GOOD:

```dart
import 'dart:convert';

/// Returns the non-negative `count` field of a JSON object.
int parseCount(String source) {
  final Object? data = jsonDecode(source);
  if (data case {'count': final int count} when count >= 0) {
    return count;
  }
  throw FormatException('count must be a non-negative integer', source);
}
```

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

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- `'👍'.length` is `2`: lengths and indexes count UTF-16 code units.
- `1.0` from JSON is a `double` on native targets but passes `is int` on the
  web.
- `first`, `last`, and `single` throw on an empty list; use `firstOrNull`.
- `Future.wait` reports one error and drops the others.
- `add(Duration(days: 1))` adds 24 hours, which is not one calendar day on a
  daylight-saving change.
- A single-subscription stream throws on a second `listen`.

## Verification Gate

Run all applicable gates (if `GATES.md` exists, it replaces this section):

```sh
dart format --output=none --set-exit-if-changed .
dart analyze --fatal-infos
dart test
```

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
