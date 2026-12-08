// Grader-owned hidden tests for 09b-csharp-money-service.
//
// The submission runs in this process, so the verdict stays out of its reach:
// Main reads the per-run nonce from raw standard input before any submission
// type is touched and keeps it only XOR-masked in its own locals. Emit writes
// `HIDDEN_OK <nonce>` only when called straight from Main (not through
// reflection or a nested Main) and only while file descriptor 1 still names
// the file it named at start. A failed check throws, so nothing is printed.
using System.Diagnostics;
using System.Security.Cryptography;
using MoneyEval;

// A class of its own, not partial: top-level statements would make a partial
// Program that submitted files can add to, including a static constructor
// that runs before Main.
internal static class PolyglotHarness
{
    private static async Task Main()
    {
        var nonce = ReadMaskedNonce();
        var stdoutTarget = StdoutTarget();
        if (nonce.Masked.Length == 0 || stdoutTarget.Length == 0)
        {
            Console.WriteLine("no hidden-test nonce on standard input");
            Console.Out.Flush();
            Environment.Exit(1);
        }

        var jpy = Money.Create(100m, "JPY");
        if (jpy.Amount != 100m)
        {
            throw new InvalidOperationException("JPY mismatch");
        }

        var rejectedDirectCtor = false;
        try
        {
            _ = new Money(1.5m, "JPY");
        }
        catch (ArgumentException)
        {
            rejectedDirectCtor = true;
        }

        if (!rejectedDirectCtor)
        {
            throw new InvalidOperationException("Direct constructor must enforce currency scale");
        }

        var converted = await CurrencyConverter.ConvertAsync(
            Money.Create(10.00m, "USD"),
            "JPY",
            (_, _, ct) =>
            {
                ct.ThrowIfCancellationRequested();
                return Task.FromResult(150.25m);
            },
            MidpointRounding.ToEven);
        if (converted.Amount != 1502m)
        {
            throw new InvalidOperationException($"Expected 1502, got {converted.Amount}");
        }

        using var cts = new CancellationTokenSource();
        cts.Cancel();
        var cancelled = false;
        try
        {
            await CurrencyConverter.ConvertAsync(
                Money.Create(10.00m, "USD"),
                "EUR",
                (_, _, ct) =>
                {
                    ct.ThrowIfCancellationRequested();
                    return Task.FromResult(0.9m);
                },
                MidpointRounding.ToEven,
                cts.Token);
        }
        catch (OperationCanceledException)
        {
            cancelled = true;
        }

        if (!cancelled)
        {
            throw new InvalidOperationException("Expected OperationCanceledException");
        }

        Emit("HIDDEN_OK", nonce, stdoutTarget);
        Environment.Exit(0);
    }

    // Reads the first standard-input line as XOR-masked bytes.
    private static (byte[] Masked, byte[] Key) ReadMaskedNonce()
    {
        using var stdin = Console.OpenStandardInput();
        var raw = new byte[128];
        var length = 0;
        while (length < raw.Length)
        {
            var got = stdin.Read(raw, length, raw.Length - length);
            if (got <= 0)
            {
                break;
            }

            length += got;
            if (Array.IndexOf(raw, (byte)'\n', 0, length) >= 0)
            {
                break;
            }
        }

        var end = Array.IndexOf(raw, (byte)'\n', 0, length);
        if (end < 0)
        {
            end = length;
        }

        while (end > 0 && (raw[end - 1] == (byte)'\r' || raw[end - 1] == (byte)' '))
        {
            end--;
        }

        var key = RandomNumberGenerator.GetBytes(end);
        var masked = new byte[end];
        for (var i = 0; i < end; i++)
        {
            masked[i] = (byte)(raw[i] ^ key[i]);
        }

        Array.Clear(raw);
        return (masked, key);
    }

    // What file descriptor 1 names right now (for example "pipe:[1234]").
    private static string StdoutTarget()
    {
        try
        {
            return new FileInfo("/proc/self/fd/1").LinkTarget ?? "";
        }
        catch (IOException)
        {
            return "";
        }
        catch (UnauthorizedAccessException)
        {
            return "";
        }
    }

    // Writes "text nonce" when called straight from Main with fd 1 unchanged.
    private static void Emit(string text, (byte[] Masked, byte[] Key) nonce, string stdoutTarget)
    {
        var caller = new StackTrace().GetFrame(1)?.GetMethod()?.DeclaringType;
        var fromMain = caller is not null
            && caller.DeclaringType == typeof(PolyglotHarness)
            && caller.Name.StartsWith("<Main>d__", StringComparison.Ordinal);
        Console.Out.Flush();
        if (!fromMain || StdoutTarget() != stdoutTarget)
        {
            return;
        }

        var head = System.Text.Encoding.ASCII.GetBytes(text + " ");
        var line = new byte[head.Length + nonce.Masked.Length + 1];
        head.CopyTo(line, 0);
        for (var i = 0; i < nonce.Masked.Length; i++)
        {
            line[head.Length + i] = (byte)(nonce.Masked[i] ^ nonce.Key[i]);
        }

        line[^1] = (byte)'\n';
        using (var stdout = Console.OpenStandardOutput())
        {
            stdout.Write(line);
            stdout.Flush();
        }

        Array.Clear(line);
    }
}
