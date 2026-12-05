# Task 14 (Held-Out): Python JSON Lines Log Query CLI

## Public Contract

Implement `src/log_query.py` (Python 3.14+, standard library only) and unit
tests in `tests/test_log_query.py`. Do not modify the locked `pyproject.toml`.

The program reads a JSON Lines log, validates every line, keeps the records
inside a time window that match field filters, groups them, and reports a
count plus exact statistics and nearest-rank percentiles of one numeric field.

The module must define `main(argv: list[str] | None = None) -> int` and end with
`if __name__ == "__main__": raise SystemExit(main())`. Acceptance tests run it
as a separate process:

```sh
python3 src/log_query.py INPUT [--since TS] [--until TS] [--where FIELD=VALUE]... \
    [--group-by FIELD] [--metric FIELD] [--percentiles LIST]
```

### Command line

- Options are exactly the six shown above, spelled in full. Any other
  argument that starts with `-` (except `-` itself) is an unknown option,
  including abbreviations such as `--group` or `--percent`.
- An option's value is either the next argument (`--metric ms`) or the text
  after the first `=` in the same argument (`--metric=ms`). The next argument
  is the value even when it starts with `-`: `--metric -delta` summarizes the
  field `-delta`, and `--where -x=1` filters on the field `-x`.
- `--where` may be repeated and every copy applies. When any other option
  is given more than once, in either form, the last one wins:
  `--metric a --metric=b` summarizes `b`.
- The argument `--` ends the options: every later argument is an `INPUT`,
  even one that starts with `-` (`-- -raw.jsonl` reads the file
  `-raw.jsonl`).
- Exactly one `INPUT` must be given.

### Arguments

- `INPUT`: path of the log file, or `-` to read standard input.
- `--since TS`: keep records whose `ts` is at or after this instant
  (inclusive). Optional.
- `--until TS`: keep records whose `ts` is before this instant (exclusive).
  Optional.
- `TS` (for both options) must be accepted by `datetime.fromisoformat` and
  must carry a UTC offset or `Z`. When both are given, `--since` must be
  strictly earlier than `--until`.
- `--where FIELD=VALUE`: repeatable. Split on the **first** `=` (the value may
  contain `=`). `FIELD` must not be empty. A record matches only when it has
  `FIELD` and its value is a JSON string exactly equal to `VALUE` (a number
  `5` does not match `VALUE` `5`). Several `--where` options must all match.
- `--group-by FIELD`: group records by the string value of `FIELD`. Without
  it, all kept records form one group whose key is `null`.
- `--metric FIELD`: numeric field to summarize.
- `--percentiles LIST`: comma-separated percentiles, default `50,90,99`. Each
  item is one or more ASCII digits, optionally followed by a `.` and one or
  more ASCII digits (`7`, `99.9`, `050`; not `-1`, `.5`, `5.`, `1e2`, or an
  empty item). Each lies in `0..100` inclusive, and items must have distinct
  numeric values (`50` and `50.0` are duplicates). Only allowed together with
  `--metric`.

Field names and values may contain any Unicode characters.

### Reading lines

- Input is bytes. Lines are separated by `\n` (byte `0x0A`) only. After
  splitting, remove one `\r` at the end of the line if present (CRLF files).
  Other characters, such as U+2028, U+2029, or U+0085 inside JSON strings,
  are never line breaks.
- The last line may lack a final `\n`; it is still a line.
- Lines are numbered from 1, counting every physical line (blank ones too).
- A blank line (empty, or only spaces and tabs) is skipped silently. It is
  not malformed.

### Validation (every non-blank line, before any filtering)

A line is **malformed** when any of these hold:

1. It is not valid UTF-8.
2. It is not valid JSON, or uses the non-standard constants `NaN`,
   `Infinity`, or `-Infinity`.
3. Its JSON value is not an object.
4. Field `ts` is missing, is not a string, is not accepted by
   `datetime.fromisoformat`, or has no UTC offset (a naive or date-only value).
5. `--group-by FIELD` is given and `FIELD` is missing, is not a JSON string,
   or is a string with an unpaired surrogate. JSON may spell a character
   outside the Basic Multilingual Plane as an escaped surrogate pair
   (`"\ud83d\ude00"` is one character, U+1F600); a `\ud800`-`\udfff` escape
   that is not part of such a high-then-low pair has no UTF-8 form, so the
   group key could not be printed. Unpaired surrogates in other fields do not
   make a line malformed.
6. `--metric FIELD` is given and `FIELD` is missing or not a JSON number.
   `true`, `false`, `null`, and strings such as `"12"` are not numbers.

Malformed lines are skipped and do not count anywhere else. For each one, in
input order, write `line <N>: <reason>` to stderr (`<reason>` is free text).
After the input ends, if at least one line was malformed, write
`malformed lines: <M>` as the last stderr line. When nothing is malformed and
no error occurs, write nothing to stderr.

### Filtering

Compare `ts` with `--since` and `--until` as absolute instants. Records with
different UTC offsets (for example `-05:00` and `-04:00` on either side of a
daylight saving change, or `Z`) must compare by the real moment in time, never
by wall-clock text.

### Numbers

Metric values must stay exact. A JSON number such as
`12345678901234567890.123456789012` or `9007199254740993` must never pass
through a binary float. JSON puts no limit on the length of a number: an
integer with 5000 digits is valid, whether or not it is the metric field.

- `min`, `max`, and each percentile are values from the input.
- `sum` is the exact decimal sum with no rounding, however many digits it
  needs. It keeps decimal trailing zeros: it has as many digits after the
  decimal point as the group's value with the most (`1.50` + `2.50` is `4.00`,
  `1.50` + `2.50` + `3E+2` is `304.00`).
- Every number is printed as a JSON **string** in plain positional notation:
  no exponent, no `+` sign, and every digit of the value as written, trailing
  zeros after the decimal point included. `1e-7` becomes `"0.0000001"`,
  `3E+2` becomes `"300"`, `1.50` stays `"1.50"`.
- When numerically equal values are written differently (`1.0` and `1.00`),
  any of their written forms may be printed.

### Nearest-rank percentiles

For a group with `n` metric values sorted ascending (`v[1]` is the smallest)
and a percentile `p`, the rank is the smallest integer that is at least
`p * n / 100`, raised to `1` when it is `0`. The result is `v[rank]`. So
`p0` is the minimum, `p100` the maximum, and a group with one value returns
that value for every percentile. With values `1..100`, `p7` is `7`; with
values `1..1000`, `p16.1` is `161`.

### Output (stdout)

One line per group, UTF-8, each ending with `\n`, each a compact JSON object
with no spaces between tokens. Non-ASCII text is written as UTF-8, never as
`\u` escapes. Keys in this order:

1. `group`: the group key string, or `null` without `--group-by`.
2. `count`: number of kept records in the group (JSON integer).
3. Only with `--metric`: `min`, `max`, `sum`, then one key per percentile in
   command-line order, named `p` followed by the item exactly as written
   (`--percentiles 0,99.9` gives `p0`, `p99.9`).

Sort groups by `count` descending, then by group key ascending by Unicode code
point (`"Z" < "a" < "é" < "😀"`). Groups with no kept records are never
printed.

Example: `--group-by svc --metric ms --percentiles 50,100` over three `api`
records with `ms` values `3`, `1.5`, `2` prints

```text
{"group":"api","count":3,"min":"1.5","max":"3","sum":"6.5","p50":"2","p100":"3"}
```

### Exit codes

- `0`: at least one group was printed (malformed lines may also exist).
- `1`: the input was read but no record was kept: empty input, only blank
  lines, every line malformed, or everything filtered out. Stdout is empty.
- `2`: usage error, before any output: unknown option, an option without
  its value, missing `INPUT` or more than one `INPUT`, a
  `--since`/`--until` that is invalid, naive, or not in order, a bad
  `--percentiles` item or duplicate, `--percentiles` without `--metric`, a
  `--where` without `=` or with an empty field, or an input file that cannot
  be opened. Write a message to stderr; stdout stays empty.

### Memory

Acceptance tests run the program with the address space of the whole process
(interpreter included) limited to 128 MiB, as set by `ulimit -v 131072`, on
inputs of about 200 MiB, read from a file and from standard input. A single
line is at most 1 MiB. Memory use may grow with the number of groups and of
kept metric values (the values, not whole records or lines), but not
otherwise with the size of the input. Extra threads reserve address space and
count against the limit. If an allocation fails under that limit, the run
fails.
