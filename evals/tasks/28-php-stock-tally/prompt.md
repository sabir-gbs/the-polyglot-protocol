# Task 28 (Held-Out): PHP Stock Tally CLI

## Public Contract
Implement `src/Tally.php` and `bin/tally.php` (PHP 8.3+, no packages) and tests
in `tests/TallyTest.php`. `bin/tally.php` and `src/Tally.php` start with
`declare(strict_types=1);` on its own line.

### Invocation
`php bin/tally.php` reads stock lines from standard input and writes totals to
standard output.

### Input
- Each line is `code,quantity`, ended by LF or CRLF. The last line may have no
  line ending. Empty lines are skipped but still counted in line numbers.
- `code` is 1 to 16 ASCII letters or digits. Codes are strings and are
  case-sensitive: `7`, `007`, `10` and `1e1` are four different codes.
- `quantity` is one or more ASCII digits, read as decimal. No sign, point or
  space is allowed.
- A quantity or a per-code total above 9223372036854775807 is an error. Never
  round it or turn it into a float.

### Output
One line per code, `code,total` with LF, in byte order of the code. No input
lines means no output.

### Exit Codes
- Success: `0`.
- Any invalid line or overflow: exit `1`, write a message that contains
  `line <n>` (1-based) to standard error, and write nothing to standard output,
  even if earlier lines were valid.

### What the Grader Checks
- `G1`–`G2`: the commands in `GATES.md` (`php -l`, the strict-types line).
- `G4`: your tests, plus grader-owned hidden cases that run `bin/tally.php` as a
  separate process and compare standard output bytes and the exit code exactly.
  They cover every rule above, including its boundaries.
