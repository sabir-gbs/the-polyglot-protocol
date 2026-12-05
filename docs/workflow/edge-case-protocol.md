# Edge-Case Protocol

Code that compiles is not code that works. Repeated compile-and-fix rounds make
code build; they do not show that its output is right. Runtime bugs hide at the
edges: empty input, the last index, the largest number, the bad file, the
second call. This protocol makes those edges a required, checked part of gate
**G4 Tests & Edge Cases**.

It applies to every task that adds or changes behavior. For a change with no
behavior (docs, formatting, comments), predeclare G4 as `N/A`. Small tasks get
a small matrix, but no step is skipped. The steps run inside the
1 + 3 repair budget of
[small-model-execution-loop.md](small-model-execution-loop.md).

## Step A: Edge-Case Matrix (Before Code)

Before you edit code, write this table. It is the test plan.

| # | Spec rule or catalog class | Input | Expected output (from the spec) | Test name |
|---|---|---|---|---|
| 1 | "rejects negative amounts" | `-1` | error `invalid amount`, exit `2` | `test_rejects_negative_amount` |
| 2 | Size: empty | `[]` | `0` | `test_empty_list_sums_to_zero` |

Rules:

- Every spec sentence with "must", "should", "only", "reject", "error",
  "exit", "at most", or "at least", and every worked example, becomes at least
  one row.
- Walk every class in the catalog below. Add a row for each class that can
  happen, or write `N/A: <reason>` for it. Never skip a class without a note.
- **Oracle first**: fill the expected output from the spec or by hand math
  before the code exists. Never run your code and copy its output into a test;
  that only proves the code does what it does.
- If the spec is silent on a case, pick the safest behavior, write it down as
  an assumption, and test it.
- Also add the rows from the active card's `## Edge-Case Checklist`.

## Edge-Case Catalog

1. **Size**: empty, one item, two items, exactly at a limit, limit + 1, and a
   large input that checks time and memory bounds.
2. **Numbers**: `0`, `-1`, the type's min and max, overflow and underflow,
   division by zero, rounding mode, float `NaN`, `inf`, and `-0.0`, and money
   held in floats.
3. **Boundaries**: every `<` versus `<=`, inclusive versus exclusive ranges,
   first and last index, start equal to end.
4. **Collections**: duplicates, ties in sort order, already sorted, reverse
   sorted, all items equal, missing key.
5. **Text**: empty string, whitespace only, leading or trailing spaces, case,
   multi-byte and combining Unicode, `\n` versus `\r\n`, no final newline,
   one very long line.
6. **Malformed input**: wrong type, missing field, extra field, null value, bad
   encoding, truncated data.
7. **Errors**: each error path gives the stated error type, message, and exit
   code; errors go to stderr; nothing is half-written.
8. **Time and state**: time zones, daylight saving shifts, leap days, month
   ends, repeated calls, call order, use after close.
9. **Concurrency and resources**: many callers at once, cancellation, timeouts,
   cleanup of files, locks, tasks, and memory on every error path.
10. **I/O and output**: missing file, empty file, no permission, partial reads
    and writes, and byte-exact output (separators, spacing, trailing newline).

## Step B: Red First

- Write the matrix tests before or with the code, in the task's own test files.
- Prove the tests can fail. Run them once against a stub (a body that raises
  or returns a zero value) or against the old code. A test that passes on a
  stub tests nothing; fix it.
- For a bug fix, the new test must fail on the unfixed code.
- Record the red run: command, exit code, number of failing tests.

## Step C: Run the Real Entrypoint

Unit tests can pass while the program is wrong: bad wiring, bad argument
parsing, wrong output format. Run the real entrypoint (CLI, server route,
exported function) on every example in the spec. Compare stdout, stderr, and
exit code exactly. Include at least one invalid-input run.

## Step D: Mutation Probe

After the tests pass, make three small bugs in the changed code, one at a time,
and run the tests after each:

1. Flip one comparison (`<` to `<=`, or `>=` to `>`).
2. Delete one guard or validation check.
3. Move one boundary by one (`+ 1`, `- 1`) or return an early default value.

Each bug must make at least one test fail. If a bug survives, add the missing
test, then put the code back. Undo every bug and check `git diff` to confirm
none remain. A mutation tool the project already uses (for example mutmut,
Stryker, cargo-mutants, or PIT) may replace the hand probe.

## Step E: Branch Coverage

When the project already has a coverage tool, branch coverage of the changed
lines must be `90%` or more. List each uncovered branch with a reason. Do not
add a coverage tool just for this; without one, Step D stands in.

## Step F: Property and Differential Tests

Required for parsers, encoders, math, sorting, searching, and state machines:

- **Round trip**: `decode(encode(x)) == x`.
- **Invariants**: output stays sorted, lengths match, totals balance.
- **Differential**: compare against a slow, plainly correct version on every
  input up to size 4, or on a seeded random loop of at least 200 cases. Print
  the seed so a failure can be replayed.

Use a property-testing library only if the project already has it or the
language ships one (Go's `testing.F` fuzzing). Otherwise use a seeded loop from
the standard library.

## Step G: Independent Tests

When a second model is available (see
[role-resolution.md](role-resolution.md)), give it the spec and this catalog,
not the code, and ask it for adversarial tests. Run them. Each failure is a
real bug unless it contradicts the spec.

## G4 Pass Rule

G4 is `PASS` only when all of these hold:

- every matrix row has a passing test or a written `N/A` reason;
- the red run is recorded;
- entrypoint runs match every spec example exactly;
- no mutant survived;
- changed-line branch coverage is `90%` or more where a coverage tool exists;
- property or differential tests pass where Step F applies.

Otherwise G4 is `FAIL`. Fix it like any failing test, inside the repair budget.
If a required runtime or test tool is missing, G4 is `BLOCKED`, never `PASS`.

## Report

Add to the final report:

- the matrix, with each row's test name;
- the red run command and its result;
- each entrypoint run: command, exit code, and whether it matched;
- the mutant table: what changed and which test caught it;
- the coverage number, or "no coverage tool in project".

## During Evals

Hidden grader tests still decide G4 during evals; this protocol adds to them.
Put your tests in the task's own test files. Never edit locked grader files.
