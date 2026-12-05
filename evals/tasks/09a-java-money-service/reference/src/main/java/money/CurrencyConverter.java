package money;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Duration;
import java.util.Currency;
import java.util.Objects;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;

public final class CurrencyConverter {
    @FunctionalInterface
    public interface RateProvider {
        BigDecimal rate(Currency from, Currency to);
    }

    private CurrencyConverter() {}

    public static Money convert(
        Money source,
        Currency target,
        RateProvider provider,
        Duration timeout,
        RoundingMode mode
    ) {
        Objects.requireNonNull(source, "source must not be null");
        Objects.requireNonNull(target, "target must not be null");
        Objects.requireNonNull(provider, "provider must not be null");
        Objects.requireNonNull(timeout, "timeout must not be null");
        Objects.requireNonNull(mode, "mode must not be null");
        if (timeout.isZero() || timeout.isNegative()) {
            throw new IllegalArgumentException("timeout must be positive");
        }
        CompletableFuture<BigDecimal> future = CompletableFuture.supplyAsync(
            () -> provider.rate(source.currency(), target));
        BigDecimal rate;
        try {
            rate = future.get(timeout.toNanos(), TimeUnit.NANOSECONDS);
        } catch (Exception err) {
            future.cancel(true);
            throw new IllegalStateException("rate lookup failed or timed out", err);
        }
        if (rate == null || rate.compareTo(BigDecimal.ZERO) <= 0) {
            throw new IllegalArgumentException("rate must be positive");
        }
        int targetScale = Math.max(0, target.getDefaultFractionDigits());
        return new Money(source.amount().multiply(rate).setScale(targetScale, mode), target);
    }
}
