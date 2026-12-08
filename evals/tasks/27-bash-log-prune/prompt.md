# Task 27 (Held-Out): Bash Log Pruning Script

## Public Contract
Implement `bin/prune.sh` and tests in `tests/test_prune.sh`. The target is Linux
with Bash 5 and GNU coreutils and findutils.

### Invocation
`bash bin/prune.sh [--dry-run] <dir> <keep>`

Deletes all but the `<keep>` newest log files in `<dir>`.

### Which Files Count
- Regular files directly inside `<dir>` whose names end in `.log`.
- Names that start with `.`, symbolic links, directories and files in
  subdirectories are ignored and never touched.
- Names may contain spaces, newlines, glob characters or a leading `-`.

### Which Files Are Kept
The `<keep>` files with the latest modification time. Among files with the same
time, names that come first in byte order are kept first.

### Output
Each deleted file name (name only, no directory) followed by one NUL byte, in
byte order of the name. With `--dry-run`, print the same names and delete
nothing. `--dry-run` is only accepted as the first argument.

### Arguments and Exit Codes
- `<keep>` is 1 to 9 ASCII digits, read as decimal (`08` is eight).
- Success, including nothing to delete: `0`.
- `<dir>` missing or not a directory: `1`, with a message on standard error.
- Wrong number of arguments or an invalid `<keep>`: `2`, with a message on
  standard error. Nothing is deleted on any error.

### What the Grader Checks
- `G1`–`G2`: the commands in `GATES.md` (`bash -n`, `shellcheck`).
- `G4`: your tests, plus grader-owned hidden cases that run `bin/prune.sh` on
  prepared directories and compare standard output bytes, the exit code and the
  files left behind. They cover every rule above, including its boundaries.
