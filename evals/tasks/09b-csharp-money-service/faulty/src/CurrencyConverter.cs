namespace MoneyEval;
public static class CurrencyConverter { public static async Task<Money> ConvertAsync(Money s, string t, Func<string, string, CancellationToken, Task<decimal>> p, MidpointRounding r, CancellationToken ct = default) { var rate = await p(s.Currency, t, CancellationToken.None).ConfigureAwait(false); return new Money(Math.Round(s.Amount * rate, 2, r), t); } }
