package money;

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
                "inexact scale for " + currency.getCurrencyCode(), err);
        }
    }

    public static Money of(String rawAmount, String isoCode) {
        Objects.requireNonNull(rawAmount, "rawAmount must not be null");
        Objects.requireNonNull(isoCode, "isoCode must not be null");
        return new Money(new BigDecimal(rawAmount.trim()), Currency.getInstance(isoCode));
    }
}
