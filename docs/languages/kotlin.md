# Kotlin

Use Kotlin for Android, JVM services, Gradle plugins, Kotlin Multiplatform, and
repositories that already use Kotlin.

## Runtime And Build

- Use stable Kotlin, currently `2.3.21`, unless the project pins another version.
- Use the existing Gradle or Maven wrapper.
- For Android, follow Android Gradle Plugin and SDK constraints exactly.

## Tooling

```sh
./gradlew test
./gradlew ktlintCheck
./gradlew detekt
```

## Generation Rules

Prefer null-safe APIs, immutable data, sealed types for closed states, and
coroutines with structured concurrency. Avoid platform types leaking across
boundaries and keep Android UI code separated from domain logic.

- Do not hard-code secrets or API keys in source. An attacker can decompile the app and find them.
- On Android, set `android:exported="false"` on components other apps do not need, and guard exported components that are not public entry points with a permission.
- Keep cryptographic keys in the Android Keystore.

## Source Documentation And Comments

Use KDoc for public classes, functions, properties, sealed hierarchies, and
library APIs. Document coroutine behavior, nullability, threading, lifecycle,
and Android platform assumptions. Use inline comments for non-obvious state,
interop, and lifecycle decisions; avoid comments that repeat signatures.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| `!!` on nullable data | `NullPointerException` at runtime | `?:` with an explicit failure |
| `runCatching` or `catch (e: Exception)` around suspend calls | Swallows `CancellationException`, so cancel stops working | Catch the specific types, or rethrow cancellation first |
| `GlobalScope.launch` | No owner: leaked work and lost failures | Launch in an owned scope, or use `coroutineScope { }` |
| Trusting a Java return type | A platform type lets `null` through and crashes later | State it at the boundary: `val name: String? = api.name()` |
| Blocking I/O on the main or default dispatcher | Frozen UI or starved threads | `withContext(Dispatchers.IO)` |

## Idiomatic Code Patterns

```kotlin
// BAD: swallows cancellation and turns every failure into a silent null
suspend fun badLoad(fetch: suspend () -> String): String? =
    runCatching { fetch() }.getOrNull()
```

GOOD:

```kotlin
import java.io.IOException

sealed interface Load {
    data class Ok(val body: String) : Load
    data class Failed(val reason: String) : Load
}

/** Maps only the expected failure; cancellation and bugs pass through. */
suspend fun load(fetch: suspend () -> String): Load =
    try {
        Load.Ok(fetch())
    } catch (e: IOException) {
        Load.Failed(e.message ?: "I/O error")
    }
```

## Best Practice Examples

- Bad: use nullable values as hidden control flow. Good: model absence and
  failures with sealed classes, result types, or explicit validation.
- Bad: launch coroutines without lifecycle ownership. Good: use structured
  concurrency, cancellation, and dispatcher boundaries.
- Bad: put platform calls in business logic. Good: isolate Android/JVM services
  behind interfaces and test domain logic without platform state.

## Project Discovery And Structure

Before generating Kotlin, inspect Gradle/Maven config, Kotlin version, JVM or
Android target, package layout, coroutine usage, state management, tests, and
lint rules. Preserve existing architecture, module boundaries, and Java
interop constraints.

## Design Patterns And Architecture

Prefer data classes, sealed types, extension functions, composition, and
coroutine scopes. Use Repository, Use Case, MVVM, or Adapter where the project
already has those boundaries. Avoid over-layering small features or adding
patterns that increase allocations on Android hot paths.

## Algorithmic Complexity And Dynamic Programming

Document complexity for collection chains, coroutines, and UI state transforms.
Prefer `O(n)` passes, maps/sets, sequences where they reduce intermediate
allocations, and indexed lookups over nested scans. Use dynamic programming only
with explicit state and memory bounds. Avoid allocation-heavy chains in Android
rendering or hot coroutine paths.

## Senior Architecture Decisions

For Android, keep queues and durable background work in WorkManager or platform
services, with cancellation, retry, network constraints, and idempotency. For
JVM services, follow Java service guidance for queues, caches, transactions, and
observability. Avoid over-layered clean architecture when a simple ViewModel,
repository, or service boundary is sufficient.

## Concurrency Parallelism And Hardware Acceleration

Use coroutines for asynchronous I/O and structured concurrency. On Android, avoid blocking the main thread and use WorkManager for deferrable durable work. Use dispatchers or worker pools for CPU-bound tasks with bounded parallelism. Use GPU through platform rendering, ML, or graphics APIs only when measured benefits justify complexity and battery cost.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- `first()`, `single()`, and `reduce` throw on an empty list.
- `Int.MAX_VALUE + 1` wraps silently; use `Math.addExact` on the JVM.
- `"12a".toInt()` throws; use `toIntOrNull` and define the failure.
- `"%.2f".format(x)` follows the default locale (`1,50`); pass `Locale.ROOT`
  for machine-read output.
- A loop with no suspension point ignores cancel; call `ensureActive()`.
- `==` on arrays compares references; use `contentEquals`.

## Verification Gate

Run all applicable gates (if `GATES.md` exists, it replaces this section):

```sh
./gradlew ktlintCheck detekt
./gradlew build
```

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
