# Java

Use Java for JVM services, enterprise backends, Android-adjacent libraries, and
repositories that already use Java.

## Runtime And Build

- Use the project's configured JDK (prefer current LTS JDK such as 21/25+ for
  new server projects).
- Always run through the project's Maven (`./mvnw`) or Gradle (`./gradlew`)
  wrapper rather than a global build tool.
- Compile with `-Xlint:all -Werror` in `pom.xml` / `build.gradle`.

## Tooling

```sh
java -version
./mvnw -q spotless:check verify
./gradlew check
```

## Generation Rules

Prefer immutable `record` types, `sealed` hierarchies, `List.copyOf` /
`Map.copyOf`, explicit null validation (`Objects.requireNonNull`), and
`try-with-resources` for every `AutoCloseable`. Never swallow exceptions or
return `null` where `Optional<T>` or an explicit exception is expected.

- Avoid deserializing untrusted data with `ObjectInputStream`. If you must, set an allow-list `ObjectInputFilter`; a pattern ending in `!*` rejects every other class.
- Use `PreparedStatement` with `?` placeholders for SQL. Never concatenate input into the query.
- When you do not need DTDs, reject DOCTYPE declarations in XML parsing to block XXE, for example by setting `http://apache.org/xml/features/disallow-doctype-decl` to true on `DocumentBuilderFactory`.
- Do not log passwords, tokens, or keys.

## Source Documentation And Comments

Use Javadoc for public classes, interfaces, records, methods, and constructors
(parameters, returns, thrown exceptions, nullability, thread safety). Keep
inline comments focused on invariants and non-obvious decisions.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| Comparing strings/objects with `==` | Compares references, not value equality | Use `Objects.equals(a, b)` or `.equals()` |
| `BigDecimal.equals` for numeric equality | `2.0` != `2.00` because `.equals()` compares scale | Normalize scale explicitly or compare numerically with `.compareTo() == 0` |
| Hardcoding scale `2` for all currencies | Corrupts zero-decimal (`JPY`) and 3-decimal (`KWD`/`BHD`) currencies | Use `Currency.getInstance(code).getDefaultFractionDigits()` and `RoundingMode.UNNECESSARY` on construction |
| Returning mutable internal `List`/`Map` | Callers mutate internal domain state | Return `List.copyOf(...)` / unmodifiable views |
| Swallowing `InterruptedException` | Breaks thread cancellation & shutdown | Restore interrupt flag `Thread.currentThread().interrupt();` |
| Unclosed streams/connections/JDBC | Leaks file descriptors & DB connections | Always use `try-with-resources` |

## Idiomatic Code Patterns

```java
// BAD: mutable class, double money, == string check, hardcoded scale 2
public class BadInvoice {
    public double total;
    public boolean isCurrency(String code) { return code == "USD"; }
}

// GOOD: ISO Currency validation, per-currency fraction digits, exact construction, explicit rounding on conversion
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.Currency;
import java.util.Objects;

public record Money(BigDecimal amount, Currency currency) {
    public Money {
        Objects.requireNonNull(amount, "amount must not be null");
        Objects.requireNonNull(currency, "currency must not be null");
        int scale = Math.max(0, currency.getDefaultFractionDigits());
        try {
            amount = amount.setScale(scale, RoundingMode.UNNECESSARY);
        } catch (ArithmeticException err) {
            throw new IllegalArgumentException(
                "amount scale exceeds fraction digits for " + currency.getCurrencyCode(), err);
        }
    }

    public static Money of(String rawAmount, String isoCode) {
        Objects.requireNonNull(rawAmount, "rawAmount must not be null");
        Objects.requireNonNull(isoCode, "isoCode must not be null");
        return new Money(new BigDecimal(rawAmount.trim()), Currency.getInstance(isoCode));
    }

    public Money convertTo(Currency target, BigDecimal rate, RoundingMode mode) {
        Objects.requireNonNull(target, "target must not be null");
        Objects.requireNonNull(rate, "rate must not be null");
        Objects.requireNonNull(mode, "mode must not be null");
        if (rate.compareTo(BigDecimal.ZERO) <= 0) {
            throw new IllegalArgumentException("rate must be positive");
        }
        int targetScale = Math.max(0, target.getDefaultFractionDigits());
        return new Money(amount.multiply(rate).setScale(targetScale, mode), target);
    }
}
```

## Best Practice Examples

- Bad: catch `Exception` and return `null`. Good: throw typed domain exceptions
  preserving cause, or return `Optional<T>` for legitimate absence.
- Bad: construct mutable DTOs with setters everywhere. Good: use `record` with
  compact constructor validation.
- Bad: concatenate user strings into JDBC SQL. Good: use `PreparedStatement`
  with bind parameters.

## Project Discovery And Structure

Inspect `pom.xml` or `build.gradle*`, JDK target, framework (Spring Boot,
Quarkus, Micronaut, plain JVM), Spotless/Checkstyle/ErrorProne config, and
JUnit 5 tests before editing.

## Design Patterns And Architecture

Prefer `record`s, `sealed` interfaces, constructor injection, and small focused
services. Use Builder/Strategy/Adapter only when variation is real. Avoid
unnecessary abstract factories and deep inheritance.

## Algorithmic Complexity And Dynamic Programming

Document complexity for non-trivial algorithms and stream pipelines. Prefer
`O(n)` passes, `HashMap`/`HashSet`, and primitive arrays in hot paths over
boxing-heavy streams or nested loops.

## Senior Architecture Decisions

Use bounded DB/HTTP connection pools, explicit timeouts, short transactions,
and structured logging (SLF4J) with correlation IDs (MDC). Add queues only when
asynchronous retries or decoupling are required.

## Concurrency Parallelism And Hardware Acceleration

Use virtual threads or bounded `ExecutorService` for concurrent I/O; never use
unbounded thread pools (`Executors.newCachedThreadPool`) on untrusted load.
Restore thread interrupts and shut down executors cleanly.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- `Integer.MAX_VALUE + 1` and `Math.abs(Integer.MIN_VALUE)`: overflow wraps
  silently; use `Math.addExact` and friends.
- Boxed values outside `-128..127` compared with `==`: false even when equal;
  use `equals`.
- `new BigDecimal("2.0")` versus `"2.00"`: `equals` compares scale; use
  `compareTo`. `1 / 3` with no rounding mode throws `ArithmeticException`.
- `null` unboxed to a primitive: throws `NullPointerException`; `Map.get`
  returns `null` both for a missing key and a `null` value.
- `"a,b,,".split(",")`: trailing empty strings are dropped; `split(".")` is a
  regex that matches every character.
- Removing items inside a for-each loop: `ConcurrentModificationException`;
  use `removeIf` or an `Iterator`.
- Output built from a `HashMap`: order is not stable; sort first.

## Verification Gate

Run the project's full verification lifecycle (Maven or Gradle; if `GATES.md`
exists, it replaces this section):

```sh
./mvnw -q spotless:check verify
# or for Gradle projects:
./gradlew check
```

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
