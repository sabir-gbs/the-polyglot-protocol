using System.Collections.Frozen;

namespace MoneyEval;

public sealed class Money : IEquatable<Money>
{
    private static readonly FrozenDictionary<string, int> CurrencyScales =
        new Dictionary<string, int>(StringComparer.Ordinal)
        {
            ["USD"] = 2,
            ["EUR"] = 2,
            ["JPY"] = 0,
            ["KWD"] = 3,
        }.ToFrozenDictionary(StringComparer.Ordinal);

    public decimal Amount { get; }
    public string Currency { get; }

    public Money(decimal amount, string currency)
    {
        var scale = GetScale(currency);
        var rounded = Math.Round(amount, scale, MidpointRounding.ToEven);
        if (rounded != amount)
        {
            throw new ArgumentException($"Amount {amount} exceeds scale {scale} for {currency}", nameof(amount));
        }

        Amount = amount;
        Currency = currency;
    }

    public static int GetScale(string currency)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(currency);
        if (!CurrencyScales.TryGetValue(currency, out var scale))
        {
            throw new ArgumentException($"Unsupported ISO currency: {currency}", nameof(currency));
        }

        return scale;
    }

    public static Money Create(decimal amount, string currency) => new(amount, currency);

    public bool Equals(Money? other) =>
        other is not null && Amount == other.Amount && string.Equals(Currency, other.Currency, StringComparison.Ordinal);

    public override bool Equals(object? obj) => obj is Money other && Equals(other);

    public override int GetHashCode() => HashCode.Combine(Amount, StringComparer.Ordinal.GetHashCode(Currency));
}
