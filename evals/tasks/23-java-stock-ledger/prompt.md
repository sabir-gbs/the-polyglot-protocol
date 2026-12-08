# Task 23 (Held-Out): Java Stock Movement Ledger

## Public Contract
Implement `stock.Main` and `stock.StockLedger` in `src/main/java/stock/` (Java
21+, standard library only) with a test class `stock.StockLedgerTest` (a `main`
that fails with a non-zero exit) in `src/test/java/stock/`.

### Invocation
`java -cp out stock.Main` reads stock movements as CSV from standard input and
writes the resulting stock to standard output.

### Input
- The first line is exactly `sku,delta,note`.
- Each further line has exactly those three comma-separated fields. `note` may be
  empty. There is no quoting. Lines end with LF or CRLF; the last line may have
  no line ending. Empty lines are skipped but still counted in line numbers.
- `sku` is 1 to 32 ASCII letters, digits or `-`. Case does not matter; it is
  reported in upper case, whatever the machine's locale is (tests run with a
  Turkish locale).
- `delta` is an optional `-` followed by ASCII digits, and fits in a signed
  64-bit integer.

### Rules
Movements apply in order, starting from stock `0` for each SKU. A movement that
would take stock below `0` or above 9223372036854775807 is rejected: it is not
applied, it is counted, and `line <n>: rejected` goes to standard error. Later
movements still apply.

### Output
`SKU,stock` for every SKU in the input, in ascending ASCII order, then
`rejected,<count>`. All lines end with LF. Exit `0`, even with rejections.

### Malformed Input
A wrong or missing header, a wrong field count, a bad `sku` or a bad `delta`:
exit `1`, write a message containing `line <n>` (1-based) to standard error, and
write nothing to standard output.

### What the Grader Checks
- `G1`–`G3`: the commands in `GATES.md` (`javac`, then `javac -Xlint:all
  -Werror`).
- `G4`: your tests, plus grader-owned hidden cases that run `stock.Main` as a
  separate process and compare standard output bytes and the exit code exactly.
  They cover every rule above, including its boundaries.
