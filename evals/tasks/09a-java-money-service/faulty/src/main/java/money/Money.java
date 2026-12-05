package money;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.Currency;
public record Money(BigDecimal amount, Currency currency) { public Money { amount = amount.setScale(2, RoundingMode.HALF_EVEN); } public static Money of(String r, String c) { return new Money(new BigDecimal(r), Currency.getInstance(c)); } }
