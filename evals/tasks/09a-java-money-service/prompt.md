# Task 09a: Java Immutable Multi-Currency Money Service

## Public Contract
Implement `src/main/java/money/Money.java`, `src/main/java/money/CurrencyConverter.java`, and `src/test/java/money/MoneyTest.java` (JDK 21+, stdlib only).
- `package money;`
- `public record Money(BigDecimal amount, Currency currency)` + `public static Money of(String rawAmount, String isoCode)`:
  - Validates ISO currency via `Currency.getInstance(isoCode)` and enforces exact scale `Math.max(0, currency.getDefaultFractionDigits())` with `RoundingMode.UNNECESSARY` (0-decimal `JPY`, 2-decimal `USD`, 3-decimal `KWD`), throwing `IllegalArgumentException` on invalid currency or excess fractional scale.
- `public final class CurrencyConverter` with `@FunctionalInterface public interface RateProvider { BigDecimal rate(Currency from, Currency to); }` and `public static Money convert(Money source, Currency target, RateProvider provider, Duration timeout, RoundingMode mode)` rounding to `Math.max(0, target.getDefaultFractionDigits())` using `mode`, enforcing positive nanosecond timeout, and cancelling timed-out provider calls.
