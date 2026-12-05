namespace MoneyEval;
public sealed record Money(decimal Amount, string Currency) { public static int GetScale(string c) => 2; public static Money Create(decimal a, string c) => new(a, c); }
