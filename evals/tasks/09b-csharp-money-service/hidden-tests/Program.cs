using MoneyEval;

var jpy = Money.Create(100m, "JPY");
if (jpy.Amount != 100m)
{
    throw new InvalidOperationException("JPY mismatch");
}

var rejectedDirectCtor = false;
try
{
    _ = new Money(1.5m, "JPY");
}
catch (ArgumentException)
{
    rejectedDirectCtor = true;
}

if (!rejectedDirectCtor)
{
    throw new InvalidOperationException("Direct constructor must enforce currency scale");
}

var converted = await CurrencyConverter.ConvertAsync(
    Money.Create(10.00m, "USD"),
    "JPY",
    (_, _, ct) =>
    {
        ct.ThrowIfCancellationRequested();
        return Task.FromResult(150.25m);
    },
    MidpointRounding.ToEven);
if (converted.Amount != 1502m)
{
    throw new InvalidOperationException($"Expected 1502, got {converted.Amount}");
}

using var cts = new CancellationTokenSource();
cts.Cancel();
var cancelled = false;
try
{
    await CurrencyConverter.ConvertAsync(
        Money.Create(10.00m, "USD"),
        "EUR",
        (_, _, ct) =>
        {
            ct.ThrowIfCancellationRequested();
            return Task.FromResult(0.9m);
        },
        MidpointRounding.ToEven,
        cts.Token);
}
catch (OperationCanceledException)
{
    cancelled = true;
}

if (!cancelled)
{
    throw new InvalidOperationException("Expected OperationCanceledException");
}

Console.WriteLine($"HIDDEN_OK {Environment.GetEnvironmentVariable("POLYGLOT_HIDDEN_NONCE") ?? ""}");
