package money;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Duration;
import java.util.Currency;

public final class HiddenMoneyTest {
    public static void main(String[] args) {
        Money jpy = Money.of("100", "JPY");
        if (jpy.amount().scale() != 0) throw new AssertionError("JPY scale must be 0");
        Money kwd = Money.of("1.250", "KWD");
        if (kwd.amount().scale() != 3) throw new AssertionError("KWD scale must be 3");

        boolean rejectedInexact = false;
        try { Money.of("1.5", "JPY"); } catch (IllegalArgumentException expected) { rejectedInexact = true; }
        if (!rejectedInexact) throw new AssertionError("JPY must reject fractional input");

        Money conv = CurrencyConverter.convert(
            Money.of("10.00", "USD"),
            Currency.getInstance("JPY"),
            (from, to) -> new BigDecimal("150.25"),
            Duration.ofSeconds(1),
            RoundingMode.HALF_EVEN
        );
        if (conv.amount().compareTo(new BigDecimal("1502")) != 0) {
            throw new AssertionError("Expected 1502 JPY, got " + conv.amount());
        }
        String nonce = System.getenv("POLYGLOT_HIDDEN_NONCE");
        System.out.println("HIDDEN_OK " + (nonce != null ? nonce : ""));
    }
}
