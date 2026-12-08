package stock;

import java.io.BufferedReader;
import java.io.StringReader;

/** Builder tests; any failure ends with a non-zero exit. */
public final class StockLedgerTest {
    private StockLedgerTest() {}

    public static void main(String[] args) throws Exception {
        check("sku,delta,note\nBOLT,5,in\nNUT,2,in\nBOLT,-1,out\n", "BOLT,4\nNUT,2\nrejected,0\n");
        check("sku,delta,note\npin,1,\nPIN,-2,short\n", "PIN,1\nrejected,1\n");
        check(
            "sku,delta,note\na,9223372036854775807,\na,1,\n",
            "A,9223372036854775807\nrejected,1\n");
        rejects("sku,delta,note\na,+1,\n");
        rejects("");
    }

    private static void check(String input, String expected) throws Exception {
        String actual =
            StockLedger.report(new BufferedReader(new StringReader(input)), message -> {});
        if (!expected.equals(actual)) {
            throw new AssertionError(actual);
        }
    }

    private static void rejects(String input) throws Exception {
        try {
            check(input, "");
        } catch (StockLedger.InputError expected) {
            return;
        }
        throw new AssertionError("accepted " + input);
    }
}
