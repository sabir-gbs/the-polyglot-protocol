# Task 14 (Edge-Case): Python Unicode Word-Frequency Ranking CLI

## Public Contract
Implement `src/word_rank.py` (Python 3.14+, stdlib only) and unit tests in `tests/test_word_rank.py`. Do not modify locked `pyproject.toml`.

### Invocation
`python3 src/word_rank.py --top N` reads UTF-8 bytes from stdin and writes the `N` most frequent words to stdout.

### Arguments
- The argument list must be exactly `--top` followed by `N`. Anything else (no arguments, a missing value, extra arguments, another flag name) is a usage error.
- `N` must match the regular expression `^[0-9]+$` (ASCII digits only: no sign, no surrounding spaces, no non-ASCII digits such as U+0663 ARABIC-INDIC DIGIT THREE) and satisfy `1 <= N <= 1000`.

### Word Rules
- Decode stdin as strict UTF-8. Do not strip or replace any bytes.
- Normalize the decoded text as `unicodedata.normalize("NFC", text.casefold())`.
- A word is a maximal match of the regular expression `\w+` (Python `re`, Unicode mode) in the normalized text.
- Count each word. Sort by count descending, then by word ascending in code-point order (plain `str` comparison). Output the first `N` rows; if there are fewer than `N` distinct words, output all of them.

### Output and Exit Codes
- Success: each row is `<count>\t<word>\n` (one tab, LF line ending, no other whitespace), encoded as UTF-8, and the exit code is exactly `0`. Input with no words (including empty input) prints nothing and exits `0`.
- Usage error or invalid UTF-8 input: write a non-empty message to stderr, write nothing to stdout, and exit with exactly `2`.

### What the Grader Checks
- `G1`–`G3`: the commands in `GATES.md` (`py_compile`, `ruff check src tests`, `mypy --strict src`).
- `G4`: your tests plus grader-owned hidden tests run with `pytest`. The hidden tests run the script as a subprocess with `sys.executable` and compare stdout bytes and the exit code exactly. They cover every rule above, including its boundary values: tie ordering, the `N` limits and the values just outside them, empty input, Unicode case folding and normalization, malformed arguments, and malformed UTF-8.
