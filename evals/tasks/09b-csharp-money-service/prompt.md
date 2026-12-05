# Task 09b: C# Immutable Multi-Currency Money Service

## Public Contract
Implement `src/Money.cs` and `src/CurrencyConverter.cs` inside `namespace MoneyEval;` (.NET 10, `<Nullable>enable</Nullable>`, `<TreatWarningsAsErrors>true</TreatWarningsAsErrors>`). Do not modify locked `MoneyEval.csproj` or `Program.cs` (a stub `Program.cs` is provided so `dotnet build` compiles locally; the grader replaces it with its acceptance harness at grading time).
- `public sealed class Money` with `decimal Amount { get; }`, `string Currency { get; }`, validating constructor `public Money(decimal amount, string currency)`, `Money.Create(decimal, string)`, `Money.GetScale(string)`.
- Supported ISO codes & scales: `USD` (2), `EUR` (2), `JPY` (0), `KWD` (3). BOTH direct `new Money(...)` AND `Money.Create(...)` MUST reject unsupported currencies and excess scale (`ArgumentException`).
- Code-analysis gate: `G3` builds with `/p:AnalysisLevel=latest-recommended` and `-warnaserror`, so .NET recommended `CA*` analyzer rules (for example CA1859, which the reference solution itself had to satisfy) fail the build. Run that command from `GATES.md` locally before finishing.
- `CurrencyConverter.ConvertAsync(Money source, string targetCurrency, Func<string, string, CancellationToken, Task<decimal>> rateProvider, MidpointRounding rounding, CancellationToken cancellationToken = default)` rounding to `Money.GetScale(targetCurrency)` using `rounding`, propagating `CancellationToken` (throwing `OperationCanceledException` when cancelled), and rejecting non-positive rates.
