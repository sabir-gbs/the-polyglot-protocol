namespace MoneyEval;

public static class CurrencyConverter
{
    public static async Task<Money> ConvertAsync(
        Money source,
        string targetCurrency,
        Func<string, string, CancellationToken, Task<decimal>> rateProvider,
        MidpointRounding rounding,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(source);
        ArgumentNullException.ThrowIfNull(rateProvider);
        var targetScale = Money.GetScale(targetCurrency);
        cancellationToken.ThrowIfCancellationRequested();

        var rate = await rateProvider(source.Currency, targetCurrency, cancellationToken).ConfigureAwait(false);
        if (rate <= 0m)
        {
            throw new ArgumentOutOfRangeException(nameof(rateProvider), "Rate must be positive.");
        }

        var converted = Math.Round(source.Amount * rate, targetScale, rounding);
        return new Money(converted, targetCurrency);
    }
}
