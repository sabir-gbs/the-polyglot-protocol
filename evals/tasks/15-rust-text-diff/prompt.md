# Task 15 (Held-Out): Rust Unified Line Diff CLI

## Public Contract

Build a command-line program `textdiff` that compares two text files line by
line and prints a unified diff, like `diff -u`. Use Rust Edition 2024 and the
standard library only. The binary entry point is `src/main.rs`; you may add
more modules under `src/` (for example `src/lib.rs`). Do not modify the locked
files `Cargo.toml` and `tests/public_cli.rs` (a small public test). Only files
under `src/` are graded; put your own tests there (for example in
`#[cfg(test)]` modules).

Rules for non-test code: no `unwrap()`, `expect()`, or `panic!`; no `unsafe`;
do not start other processes (no `std::process::Command`).

### Command Line

```text
textdiff [-U N] OLD NEW
```

- `OLD` and `NEW` are file paths. Exactly two paths are required.
- `-U N` sets the number of context lines. `N` may also be attached: `-U5`.
  The default is `3`. If `-U` is given more than once, the last one wins.
  Options and paths may appear in any order.
- `-U` always takes the next argument as its value, even if that argument
  starts with `-`.
- `N` must be one or more ASCII digits (no sign) with a value of at most
  `1000000`.
- Any other argument that starts with `-` (including `-` and `--`) is an
  unknown option.

### Exit Codes and Errors

| Situation | Exit code | stdout | stderr |
|---|---|---|---|
| Files have identical bytes | `0` | empty | empty |
| Files differ | `1` | the diff | empty |
| Any error | `2` | empty | one error line |

Error lines (each ends with `\n`). Check in this order and report only the
first error:

1. Unknown option, wrong number of paths, or `-U` as the last argument with no
   value: `usage: textdiff [-U N] OLD NEW`
2. Bad `-U` value (from left to right, the first bad one):
   `textdiff: invalid context length: <value>` where `<value>` is the text
   after `-U` (for `-Uabc` it is `abc`; for `-U -1` it is `-1`; for `-U ""`
   it is empty).
3. `OLD` cannot be read (missing file, directory, no permission):
   `textdiff: <OLD>: cannot read file`
4. `OLD` is not valid UTF-8:
   `textdiff: <OLD>: invalid UTF-8 on line <n>`, where `<n>` is the 1-based
   number of the first line that holds an invalid byte sequence.
5. The same two checks for `NEW` (read, then UTF-8).

`<OLD>` and `<NEW>` are printed exactly as given on the command line, byte
for byte. A path does not have to be valid UTF-8 (on Linux a file name may hold
any byte except `/` and NUL); print its bytes unchanged, here and in the `---`
and `+++` header lines.

Nothing may be written to stdout when the exit code is `2`. All error checks
happen before the files are compared, so two identical files that are not
valid UTF-8 still give exit code `2`.

### Lines

- A file is split into lines at each LF (`\n`) byte. Each line ends with its
  LF, except that the last line may have no LF (the file has no final
  newline). An empty file has zero lines. A file holding only `\n` has one
  empty line.
- CR (`\r`) is ordinary content. `a\r\n` and `a\n` are different lines, and a
  CR is printed back exactly as read.
- Two lines are equal only if their bytes are equal, including whether they end
  with LF. So a last line `x` without LF differs from `x\n`.
- Lines can be very long (several MiB). Handle them without slowdown.

### The Diff

The diff must be minimal: the number of removed lines plus added lines must be
the smallest possible. When more than one minimal diff exists, any of them is
accepted, as long as all output rules below hold. Inside each run of
consecutive changed lines (no unchanged line in between), print all removed
lines before all added lines.

Output layout:

```text
--- <OLD>
+++ <NEW>
@@ -<old range> +<new range> @@
<hunk lines>
```

- The two header lines use the paths exactly as given (byte for byte), with no
  timestamp.
- Hunk lines: ` ` (space) plus the line for an unchanged context line, `-` plus
  the line for a removed line, `+` plus the line for an added line. Each is
  followed by `\n`.
- If the printed line was the last line of its file and had no LF, print `\n`
  after it anyway, then the line `\ No newline at end of file` (followed by
  `\n`). This applies to removed, added, and context lines.
- Each hunk holds one or more changes plus up to `N` unchanged lines before the
  first change and up to `N` unchanged lines after the last change (fewer at the
  start or end of a file).
- Two changes go into the same hunk when at most `2*N` unchanged lines separate
  them; then every unchanged line between them is printed as context. When more
  than `2*N` unchanged lines separate them, they go into separate hunks. With
  `-U 0` only adjacent changed lines share a hunk.
- Hunks are printed in file order.

Range format (`start` is 1-based, `count` is the number of hunk lines taken
from that file, that is context plus removed for the old side, context plus
added for the new side):

- `count == 1`: print `start` only (example: `-7`).
- `count == 0`: print `<line before>,0`, where `<line before>` is the number of
  the line just before the hunk position (`0` at the start of the file).
  Examples: `-0,0` when the old file is empty; `+4,0` when lines are only
  removed after line 4 of the new file.
- otherwise: `start,count` (example: `+12,5`).

### Example

`old.txt` is `a\nb\nc\nd\n`, `new.txt` is `a\nB\nc\nd\ne\n`, and
`textdiff -U 1 old.txt new.txt` prints (exit code `1`):

```text
--- old.txt
+++ new.txt
@@ -1,4 +1,5 @@
 a
-b
+B
 c
 d
+e
```

The two changes are separated by 2 unchanged lines (`c`, `d`), which is at most
`2*1`, so they share one hunk.

### Performance and Memory

The limits below are for a debug build (`cargo build`, without `--release`).

- Two files of 20,000 lines each with a few hundred changed lines: within 10
  seconds.
- Two files of 100,000 lines each (lines of under 100 bytes) whose minimal diff
  has up to 20,000 removed plus added lines: within 30 seconds, while the
  process runs with its address space limited to 512 MiB (as set by
  `ulimit -v 524288`). If an allocation fails under that limit, the run fails.
- Two files of 100,000 lines each (lines of under 100 bytes) that have little
  in common: at most 10% of the lines of each file (counting every line,
  repeats included) also occur anywhere in the other file, so the minimal
  diff removes and adds almost every line. Within
  10 seconds, under the same 512 MiB address-space limit.

All these limits apply to the whole run of the built debug binary, from start
to exit: reading the files, computing the diff, and writing the output.
