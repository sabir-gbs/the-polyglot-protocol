package money;
public final class MoneyTest { public static void main(String[] args) { if (Money.of("1.50", "USD").amount().scale() != 2) throw new AssertionError(); } }
