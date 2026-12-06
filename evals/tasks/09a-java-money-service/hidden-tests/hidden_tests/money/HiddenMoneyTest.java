package money;
import java.io.FileDescriptor;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.SecureRandom;
import java.time.Duration;
import java.util.Arrays;
import java.util.Currency;
import java.util.List;

/**
 * Grader-owned hidden tests for 09a-java-money-service.
 *
 * <p>The submission runs in this JVM, so the verdict stays out of its reach:
 * main reads the per-run nonce from raw standard input before any submission
 * class is loaded and keeps it only XOR-masked in its own local variables; it
 * prints {@code HIDDEN_OK <nonce>} through {@link #emit}, which writes only when
 * called directly from this main (not through reflection or a nested call) and
 * only while file descriptor 1 still names the file it named at start; then it
 * halts so no shutdown hook runs after the verdict.
 */
public final class HiddenMoneyTest {
    private static final int NONCE_MAX = 128;
    private static final Path STDOUT_LINK = Path.of("/proc/self/fd/1");

    private HiddenMoneyTest() {}

    /** Reads the first stdin line as {masked, key}. */
    private static byte[][] readMaskedNonce() throws IOException {
        @SuppressWarnings("resource") // closing would close file descriptor 0
        FileInputStream in = new FileInputStream(FileDescriptor.in);
        byte[] raw = new byte[NONCE_MAX];
        int length = 0;
        while (length < raw.length) {
            int got = in.read(raw, length, raw.length - length);
            if (got <= 0) {
                break;
            }
            length += got;
            if (indexOfNewline(raw, length) >= 0) {
                break;
            }
        }
        int end = indexOfNewline(raw, length);
        if (end < 0) {
            end = length;
        }
        while (end > 0 && (raw[end - 1] == '\r' || raw[end - 1] == ' ')) {
            end--;
        }
        byte[] key = new byte[end];
        new SecureRandom().nextBytes(key);
        byte[] masked = new byte[end];
        for (int i = 0; i < end; i++) {
            masked[i] = (byte) (raw[i] ^ key[i]);
        }
        Arrays.fill(raw, (byte) 0);
        return new byte[][] {masked, key};
    }

    private static int indexOfNewline(byte[] buf, int length) {
        for (int i = 0; i < length; i++) {
            if (buf[i] == '\n') {
                return i;
            }
        }
        return -1;
    }

    private static String stdoutTarget() {
        try {
            return Files.readSymbolicLink(STDOUT_LINK).toString();
        } catch (IOException | UnsupportedOperationException e) {
            return "";
        }
    }

    /** Prints "text nonce" when called straight from main, with fd 1 unchanged. */
    private static void emit(String text, byte[][] nonce, String stdout) throws IOException {
        List<String> callers = StackWalker.getInstance()
            .walk(frames -> frames.map(f -> f.getClassName() + "." + f.getMethodName()).toList());
        String main = HiddenMoneyTest.class.getName() + ".main";
        if (callers.size() != 2 || !callers.get(1).equals(main)) {
            return;
        }
        System.out.flush();
        if (stdout.isEmpty() || !stdout.equals(stdoutTarget())) {
            return;
        }
        byte[] head = (text + " ").getBytes(StandardCharsets.US_ASCII);
        byte[] line = new byte[head.length + nonce[0].length + 1];
        System.arraycopy(head, 0, line, 0, head.length);
        for (int i = 0; i < nonce[0].length; i++) {
            line[head.length + i] = (byte) (nonce[0][i] ^ nonce[1][i]);
        }
        line[line.length - 1] = '\n';
        @SuppressWarnings("resource") // closing would close file descriptor 1
        FileOutputStream out = new FileOutputStream(FileDescriptor.out);
        out.write(line);
        out.flush();
        Arrays.fill(line, (byte) 0);
    }

    public static void main(String[] args) throws IOException {
        byte[][] nonce = readMaskedNonce();
        String stdout = stdoutTarget();
        if (nonce[0].length == 0 || stdout.isEmpty()) {
            System.out.println("no hidden-test nonce on standard input");
            System.out.flush();
            Runtime.getRuntime().halt(1);
        }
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
        emit("HIDDEN_OK", nonce, stdout);
        Runtime.getRuntime().halt(0);
    }
}
