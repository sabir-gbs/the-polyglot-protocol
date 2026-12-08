package stock;

import java.io.BufferedReader;
import java.io.IOException;
import java.util.Locale;
import java.util.Map;
import java.util.TreeMap;
import java.util.function.Consumer;
import java.util.regex.Pattern;

/** Applies {@code sku,delta,note} movements and reports the stock per SKU. */
public final class StockLedger {
    private static final String HEADER = "sku,delta,note";
    private static final Pattern SKU = Pattern.compile("[A-Za-z0-9-]{1,32}");
    private static final Pattern DELTA = Pattern.compile("-?[0-9]+");

    private StockLedger() {}

    /** A malformed input line; the message starts with its line number. */
    public static final class InputError extends Exception {
        private static final long serialVersionUID = 1L;

        InputError(int line, String problem) {
            super("line " + line + ": " + problem);
        }
    }

    private record Movement(String sku, long delta) {}

    /**
     * Builds the whole report, so malformed input never yields partial output.
     *
     * @param input the CSV text, header first
     * @param rejections receives one message per rejected movement
     * @return the report text
     * @throws IOException if reading fails
     * @throws InputError for the first malformed line
     */
    public static String report(BufferedReader input, Consumer<String> rejections)
            throws IOException, InputError {
        if (!HEADER.equals(input.readLine())) {
            throw new InputError(1, "expected header " + HEADER);
        }
        Map<String, Long> stock = new TreeMap<>();
        long rejected = 0;
        int number = 1;
        for (String line = input.readLine(); line != null; line = input.readLine()) {
            number++;
            if (line.isEmpty()) {
                continue;
            }
            Movement movement = parse(line, number);
            long current = stock.getOrDefault(movement.sku(), 0L);
            long delta = movement.delta();
            // current >= 0, so neither comparison can overflow.
            if (delta > Long.MAX_VALUE - current || current + delta < 0) {
                rejected++;
                rejections.accept("line " + number + ": rejected");
                stock.put(movement.sku(), current);
            } else {
                stock.put(movement.sku(), current + delta);
            }
        }
        StringBuilder report = new StringBuilder();
        stock.forEach((sku, units) -> report.append(sku).append(',').append(units).append('\n'));
        return report.append("rejected,").append(rejected).append('\n').toString();
    }

    private static Movement parse(String line, int number) throws InputError {
        // The -1 limit keeps an empty note as a third field.
        String[] fields = line.split(",", -1);
        if (fields.length != 3
                || !SKU.matcher(fields[0]).matches()
                || !DELTA.matcher(fields[1]).matches()) {
            throw new InputError(number, "expected sku,delta,note");
        }
        try {
            // Locale.ROOT: a Turkish default locale would turn "i" into a dotted capital.
            return new Movement(fields[0].toUpperCase(Locale.ROOT), Long.parseLong(fields[1]));
        } catch (NumberFormatException outOfRange) {
            throw new InputError(number, "delta out of range");
        }
    }
}
