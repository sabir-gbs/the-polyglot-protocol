# Task 29 (Held-Out): Ruby Team Score Report CLI

## Public Contract
Implement `src/roster.rb` and `bin/roster.rb` (Ruby 3.2+, standard library only)
and tests in `tests/roster_test.rb`.

### Invocation
`ruby bin/roster.rb` reads score lines from standard input and writes a report
to standard output.

### Input
- Each line is `team,player,points`, ended by LF or CRLF. The last line may have
  no line ending. Empty lines are skipped but still counted in line numbers.
- Input is UTF-8, whatever the process locale is (tests run with `LANG=C`).
- A line has exactly three comma-separated fields. Spaces and tabs around each
  field are removed. `team` and `player` must not be empty after that.
- `points` is one or more ASCII digits and is always read as a decimal number:
  `010` is ten. No sign, point, underscore or other character is allowed. Totals
  can exceed 64 bits and must stay exact.

### Output
One line per team: `<team> <total> <player>;<player>...` with LF.
- `total` is the sum of that team's points over all its lines.
- Players are listed once each, in byte order.
- Teams are ordered by total, highest first; teams with equal totals are ordered
  by name in byte order.
- No input lines means no output.

### Exit Codes
- Success: `0`.
- Any invalid line (including invalid UTF-8): exit `1`, write a message that
  contains `line <n>` (1-based) to standard error, and write nothing to standard
  output, even if earlier lines were valid.

### What the Grader Checks
- `G1`–`G2`: the commands in `GATES.md` (`ruby -c`, no `ruby -wc` warnings).
- `G4`: your tests, plus grader-owned hidden cases that run `bin/roster.rb` as a
  separate process and compare standard output bytes and the exit code exactly.
  They cover every rule above, including its boundaries.
