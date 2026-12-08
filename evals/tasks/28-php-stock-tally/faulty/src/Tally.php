<?php

declare(strict_types=1);

/** A rejected input line; the message starts with its line number. */
final class TallyInputError extends RuntimeException
{
}

/** Sums quantities per product code from `code,quantity` lines. */
final class Tally
{
    /**
     * @param resource $stream
     * @throws TallyInputError
     */
    public static function report($stream): string
    {
        $totals = [];
        for ($number = 1; ($raw = fgets($stream)) !== false; $number++) {
            $line = rtrim($raw, "\r\n");
            if ($line === '') {
                continue;
            }
            if (preg_match('/\A([A-Za-z0-9]{1,16}),([0-9]+)\z/', $line, $match) !== 1) {
                throw new TallyInputError("line $number: expected code,quantity");
            }
            $totals[$match[1]] = ($totals[$match[1]] ?? 0) + (int) $match[2];
        }
        ksort($totals);
        $report = '';
        foreach ($totals as $code => $total) {
            $report .= "$code,$total\n";
        }
        return $report;
    }
}
