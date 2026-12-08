# Task 24 (Held-Out): C# Weekly Timesheet Report

## Public Contract
Implement `Program.cs` and `src/Timesheet.cs` (.NET 10, no packages) with tests
in `tests/TimesheetTests.cs` (a console program that fails with a non-zero
exit). Do not modify the locked project files.

### Invocation
The program reads time entries from standard input and writes weekly totals to
standard output.

### Input
- Each line is `name;date;hours`, ended by LF or CRLF. The last line may have no
  line ending. Empty lines are skipped but still counted in line numbers.
- `name` is any text without `;` that is not all white space. It is used exactly
  as written, and case matters.
- `date` is a real calendar date written `yyyy-MM-dd`.
- `hours` is ASCII digits with an optional `.` and one or two decimals, greater
  than `0` and at most `24`.
- The entries of one name on one date may not total more than `24`.

### Output
One line per name and ISO 8601 week: `name;YYYY-Www;H.HH`, ending in LF.
`YYYY` is the ISO week-year, which can differ from the calendar year. The total
always has two decimals and a `.`. Order by name (ordinal order), then year,
then week. Neither input nor output may depend on the machine's culture (tests
run with `LANG=de_DE.UTF-8`).

### Exit Codes
- Success: `0`.
- Any invalid line: exit `1`, write a message containing `line <n>` (1-based) to
  standard error, and write nothing to standard output.

### What the Grader Checks
- `G1`–`G3`: the commands in `GATES.md` (build, `dotnet format`, analyzers).
- `G4`: your tests, plus grader-owned hidden cases that run the program as a
  separate process and compare standard output bytes and the exit code exactly.
  They cover every rule above, including its boundaries.
