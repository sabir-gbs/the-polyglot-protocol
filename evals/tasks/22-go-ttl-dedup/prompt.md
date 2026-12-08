# Task 22 (Held-Out): Go Event De-duplication Filter

## Public Contract
Implement a command-line filter in `main.go` and `dedup.go` (package `main`,
standard library only) with tests in `dedup_test.go`. Do not modify the locked
`go.mod`.

### Invocation
`dedup -ttl <milliseconds>` reads events from standard input and writes the ones
that pass to standard output.

### Input
- Each line is `<timestamp> <key>`: one space between them, ended by LF or CRLF.
  The last line may have no line ending. Empty lines are skipped but still
  counted in line numbers.
- `timestamp` is ASCII digits only and fits in a signed 64-bit integer. It never
  goes down from one line to the next.
- `key` is 1 to 1048576 bytes with no space.

### Filtering
An event passes when no earlier event with the same key has passed within the
last `ttl` milliseconds: it passes if the key is new, or if
`timestamp - last_passed >= ttl`. A dropped event does not extend the window. A
passed event is written exactly as read, followed by LF.

### Arguments and Exit Codes
- `ttl` is required and positive, up to 9223372036854775807. No other arguments.
- Success: `0`.
- Bad arguments: `2`, nothing written to standard output.
- A bad line: `1`, with a message containing `line <n>` (1-based) on standard
  error. Events that passed before that line stay written.

### What the Grader Checks
- `G1`–`G3`: the commands in `GATES.md` (build, `gofmt` and `go vet`, tests with
  the race detector).
- `G4`: your tests, plus grader-owned hidden cases that run the built program as
  a separate process and compare standard output bytes and the exit code
  exactly. They cover every rule above, including its boundaries.
