package stock;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;

/** Command-line entry: the report goes to stdout, problems to stderr. */
public final class Main {
    private Main() {}

    public static void main(String[] args) throws IOException {
        BufferedReader input =
            new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        try {
            System.out.print(StockLedger.report(input, System.err::println));
        } catch (StockLedger.InputError error) {
            System.err.println(error.getMessage());
            System.exit(1);
        }
    }
}
