package money;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Duration;
import java.util.Currency;
public final class CurrencyConverter { @FunctionalInterface public interface RateProvider { BigDecimal rate(Currency f, Currency t); } public static Money convert(Money s, Currency t, RateProvider p, Duration d, RoundingMode m) { return new Money(s.amount().multiply(p.rate(s.currency(), t)), t); } }
