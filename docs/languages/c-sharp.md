# C Sharp

Use C# for .NET applications, services, libraries, tools, Unity projects, or
repositories that already use the .NET ecosystem.

## Runtime And Project Management

- Target current .NET LTS (`.NET 10+`) for new projects; otherwise preserve the
  project's `<TargetFramework>`.
- Enable `<Nullable>enable</Nullable>`, `<TreatWarningsAsErrors>true</TreatWarningsAsErrors>`,
  and `<AnalysisLevel>latest-recommended</AnalysisLevel>` on new projects.
- Preserve solution layout, `.csproj` settings, and NuGet lockfiles.

## Tooling

```sh
dotnet --info
dotnet restore
dotnet format --verify-no-changes
dotnet build --no-restore -warnaserror
dotnet test --no-build
```

## Generation Rules

Use `async`/`await` end-to-end, accept and propagate `CancellationToken` on all
async boundaries, dispose `IDisposable`/`IAsyncDisposable` via `using`/`await using`,
and prefer immutable `record`s and `decimal` for money. Never block async code
with `.Result` or `.Wait()`.

## Source Documentation And Comments

Use XML doc comments (`///`) for public classes, records, interfaces, and
methods (parameters, returns, exceptions, cancellation semantics, nullability).
Keep inline comments focused on invariants and non-obvious platform behavior.

## Small-Model Failure Traps

| Trap | Why It Fails | Exact Fix |
|---|---|---|
| `.Result` or `.Wait()` on a `Task` | Thread-pool starvation & deadlocks | `await` all the way up |
| `async void` methods (outside UI event handlers) | Uncatchable exceptions crash the process | Always return `Task` or `Task<T>` |
| Missing `CancellationToken` on async APIs | Requests keep running after client disconnects | Accept `CancellationToken ct = default` and forward it |
| `new HttpClient()` per request | Exhausts ephemeral sockets (`TIME_WAIT`) | Inject `IHttpClientFactory` or reuse a singleton `HttpClient` |
| Unbounded `ReadAsStringAsync()` on HTTP response | Huge response exhausts memory | Read via stream with an explicit `maxBytes` cap before decoding |
| Multiple enumeration of `IEnumerable<T>` | Re-runs expensive queries or throws | Materialize once (`ToList()`/`ToArray()`) or accept `IReadOnlyList<T>` |
| `double` for currency / ignoring nullability with `!` | Precision loss / `NullReferenceException` | Use `decimal` for money; validate with `ArgumentNullException.ThrowIfNull` |

## Idiomatic Code Patterns

```csharp
// BAD: socket exhaustion, .Result deadlock, double money, unbounded body read
public double BadGetPrice(string url) {
    var client = new HttpClient();
    return double.Parse(client.GetStringAsync(url).Result);
}

// GOOD: injected HttpClient, CancellationToken, bounded response read, decimal money
using System.Globalization;
using System.Text;

public sealed record PriceQuote(string Symbol, decimal Amount);

public sealed class PriceService(HttpClient httpClient, int maxResponseBytes = 4096) {
    private readonly HttpClient _httpClient =
        httpClient ?? throw new ArgumentNullException(nameof(httpClient));
    private readonly int _maxResponseBytes =
        maxResponseBytes > 0 && maxResponseBytes < int.MaxValue
            ? maxResponseBytes
            : throw new ArgumentOutOfRangeException(nameof(maxResponseBytes));

    public async Task<PriceQuote> FetchPriceAsync(
        string symbol,
        Uri endpoint,
        CancellationToken cancellationToken = default) {
        ArgumentException.ThrowIfNullOrWhiteSpace(symbol);
        ArgumentNullException.ThrowIfNull(endpoint);

        using var response = await _httpClient.GetAsync(
            endpoint, HttpCompletionOption.ResponseHeadersRead, cancellationToken);
        response.EnsureSuccessStatusCode();
        await using var stream = await response.Content.ReadAsStreamAsync(cancellationToken);
        var buffer = new byte[_maxResponseBytes + 1];
        var read = await stream.ReadAtLeastAsync(buffer, buffer.Length, throwOnEndOfStream: false, cancellationToken);
        if (read > _maxResponseBytes) {
            throw new InvalidOperationException($"Response exceeded {_maxResponseBytes} bytes.");
        }
        var raw = Encoding.UTF8.GetString(buffer, 0, read).Trim();
        if (!decimal.TryParse(raw, NumberStyles.Number, CultureInfo.InvariantCulture, out var amount)) {
            throw new FormatException($"Invalid decimal price for {symbol}: {raw}");
        }
        return new PriceQuote(symbol, amount);
    }
}
```

## Best Practice Examples

- Bad: block async work with `.Result` or `.Wait()`. Good: use `async`/`await`
  with `CancellationToken` and explicit timeouts.
- Bad: pass raw strings for domain states. Good: use enums, records, or
  validated value objects that prevent invalid states.
- Bad: hide DB calls inside unrelated services. Good: isolate persistence behind
  explicit boundaries with parameterized queries or EF Core.

## Project Discovery And Structure

Inspect `.sln`/`.slnx`, `.csproj` files, `<TargetFramework>`, nullable settings,
analyzers, DI registration, and xUnit/NUnit/MSTest suite before coding.

## Design Patterns And Architecture

Prefer immutable `record`s, small interfaces, primary constructors, Options
validation (`ValidateOnStart()`), and clean service boundaries. Avoid
reflection-heavy or speculative CQRS/Mediator layers in simple projects.

## Algorithmic Complexity And Dynamic Programming

Document complexity for non-trivial LINQ and collection pipelines. Prefer `O(n)`
single passes, `Dictionary<K, V>`, `HashSet<T>`, and `ReadOnlySpan<T>` over
repeated LINQ enumeration or hidden allocations in hot paths.

## Senior Architecture Decisions

Use `IHostedService`, `Channel<T>` (bounded), and `IHttpClientFactory` with
resilience/timeout policies. Require idempotent consumers, dead-letter paths,
and structured logging (`ILogger<T>`) for background queues.

## Concurrency Parallelism And Hardware Acceleration

Use `async`/`await` for I/O and bounded `System.Threading.Channels` or
`Parallel.ForEachAsync(..., new ParallelOptions { MaxDegreeOfParallelism = ... })`
for measured CPU work, always propagating `CancellationToken`.

## Edge-Case Checklist

Add these rows to the edge-case matrix in
`docs/workflow/edge-case-protocol.md`. Each names an input to test and the
runtime bug it catches.

- `int.MaxValue + 1`: wraps unless in a `checked` context; use `checked` for
  counts and `decimal` for money.
- `Math.Round(2.5)`: returns `2` (banker's rounding by default); pass a
  `MidpointRounding` value when the spec says otherwise.
- `double.Parse("1.5")` under a German culture: parses wrong or throws; pass
  `CultureInfo.InvariantCulture`. Use `ToUpperInvariant` for keys.
- `null` passed to a non-nullable parameter: nullable reference types are
  compile-time only; guard with `ArgumentNullException.ThrowIfNull`.
- `"a,,b".Split(',')`: keeps empty entries by default; pass
  `StringSplitOptions` when the spec says to drop them.
- A LINQ query enumerated twice: it runs twice, and its exceptions appear at
  enumeration time; call `ToList()` when needed.
- `DateTime` with `Kind` `Unspecified`: time zone errors; prefer
  `DateTimeOffset`.

## Verification Gate

Run all applicable gates against the solution/project (if `GATES.md` exists,
it replaces this section):

```sh
dotnet format --verify-no-changes
dotnet build -warnaserror
dotnet test --no-build --verbosity normal
```

## Universal Guardrails

On demand only (per [small-model-execution-loop.md](../workflow/small-model-execution-loop.md)):
consult [universal-guardrails.md](universal-guardrails.md) and
[top-llm-coding-nuances.md](top-llm-coding-nuances.md); always respect hard
stops in [do-not-generate-policy.md](do-not-generate-policy.md).
