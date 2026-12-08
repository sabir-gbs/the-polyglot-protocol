package stock;

import java.io.BufferedReader;
import java.io.StringReader;

/** Builder tests; any failure ends with a non-zero exit. */
public final class StockLedgerTest {
    private StockLedgerTest() {}

    public static void main(String[] args) throws Exception {
        check("sku,delta,note\nBOLT,5,in\nNUT,2,in\nBOLT,-1,out\n", "BOLT,4\nNUT,2\nrejected,0\n");
    }

    private static void check(String input, String expected) throws Exception {
        String actual =
            StockLedger.report(new BufferedReader(new StringReader(input)), message -> {});
        if (!expected.equals(actual)) {
            throw new AssertionError(actual);
        }
    }
}
