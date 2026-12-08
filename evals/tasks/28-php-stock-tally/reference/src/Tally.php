<?php

declare(strict_types=1);

/** A rejected input line; the message starts with its line number. */
final class TallyInputError extends RuntimeException
{
}

/** Sums quantities per product code from `code,quantity` lines. */
final class Tally
{
    private const CODE = '/\A[A-Za-z0-9]{1,16}\z/';
    private const QUANTITY = '/\A[0-9]+\z/';

    /**
     * Build the whole report, or throw for the first bad line so that no
     * partial report exists. O(n + k log k) time, O(k) space for k codes.
     *
     * @param resource $stream
     * @throws TallyInputError
     */
    public static function report($stream): string
    {
        $totals = [];
        for ($number = 1; ($raw = fgets($stream)) !== false; $number++) {
            $line = self::chomp($raw);
            if ($line === '') {
                continue;
            }
            [$code, $quantity] = self::parse($line, $number);
            $total = $totals[$code] ?? 0;
            // Checked before adding: PHP turns an overflowing int into a float.
            if ($quantity > PHP_INT_MAX - $total) {
                throw new TallyInputError("line $number: total overflows");
            }
            $totals[$code] = $total + $quantity;
        }
        // Numeric-looking codes become int keys; SORT_STRING keeps byte order.
        ksort($totals, SORT_STRING);
        $report = '';
        foreach ($totals as $code => $total) {
            $report .= "$code,$total\n";
        }
        return $report;
    }

    private static function chomp(string $raw): string
    {
        $line = str_ends_with($raw, "\n") ? substr($raw, 0, -1) : $raw;
        return str_ends_with($line, "\r") ? substr($line, 0, -1) : $line;
    }

    /**
     * @return array{string, int}
     * @throws TallyInputError
     */
    private static function parse(string $line, int $number): array
    {
        $parts = explode(',', $line);
        if (
            count($parts) !== 2
            || preg_match(self::CODE, $parts[0]) !== 1
            || preg_match(self::QUANTITY, $parts[1]) !== 1
        ) {
            throw new TallyInputError("line $number: expected code,quantity");
        }
        $digits = ltrim($parts[1], '0');
        $digits = $digits === '' ? '0' : $digits;
        // (int) clamps a too-large string, so compare the text first.
        $max = (string) PHP_INT_MAX;
        $tooLarge = strlen($digits) > strlen($max)
            || (strlen($digits) === strlen($max) && strcmp($digits, $max) > 0);
        if ($tooLarge) {
            throw new TallyInputError("line $number: quantity too large");
        }
        return [$parts[0], (int) $digits];
    }
}
