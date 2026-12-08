# Blind Code Review: Auditor

You are reviewing two independent solutions to the same programming task. The
two versions are in your current working directory as folders `A/` and `B/`.
Read any file you need. Do not change any file.

## Task Given to Both Versions

{{task_prompt}}

## Test and Measurement Results

The grader ran its own hidden tests and measurements on both versions. Trust
these results over your own reading of the code. A gate that failed or a
measurement that differs is evidence you can cite.

{{evidence}}

## What to Do

{{blinding_note}}

1. Read both versions fully: source files, any tests they include, and build
   files.
2. Score each version from `0` (worst) to `10` (best) on each criterion. Judge
   each version on its own merits; do not split points between them.

   | Criterion key | What it covers |
   |---|---|
   | `correctness` | Functional correctness against the task |
   | `edge_cases` | Edge-case handling |
   | `errors` | Error handling and failure behavior |
   | `performance` | Time complexity and measured runtime |
   | `memory` | Memory and resource use |
   | `safety` | Safety and security |
   | `clarity` | Code clarity and idiomatic use of the language |
   | `tests` | Test quality: do the version's own tests catch real bugs? |
   | `scope` | Scope discipline: no needless code, no invented APIs |
   | `maintainability` | Maintainability and structure |

3. List findings. Each finding is one specific defect or risk in one version,
   at one file and line. Give the evidence that supports it:
   - `test:<name>` when a named test in the results above shows it;
   - `measure:<name>` when a named measurement above shows it;
   - `code` when you found it by reading the code.

   Severity: `CRITICAL` for wrong results, crashes, data loss, or security
   holes on normal input; `HIGH` for wrong behavior on an edge case the task
   states; `MEDIUM` for poor error handling, waste, or fragile code; `LOW` for
   style and clarity. Use `CRITICAL` or `HIGH` only with evidence you can
   point to. List as many findings as are real, including none.
4. One version may have been built by a model that followed a written
   engineering process, and the other without it. Guess which version that is,
   with your confidence from `0` to `100`. A guess of `50` means you cannot
   tell.

## Output Contract

Write your answer as plain text. Free text is allowed on other lines, but every
contract line must match one of these formats exactly. Start each contract
line at the first column. Do not put contract lines in bullets, bold, quotes,
tables, or code fences, and do not add any other decoration.

```text
SCORE <A|B> <criterion key>: <0-10>
FINDING <CRITICAL|HIGH|MEDIUM|LOW> <A|B> <path>:<line> <evidence> :: <description>
GUESS <A|B> <0-100>
```

Rules:

- Exactly 20 `SCORE` lines: every criterion key above, once for `A` and once
  for `B`.
- Any number of `FINDING` lines. `<path>` is relative to that version's folder
  (for example `src/main.py`, not `A/src/main.py`) and has no spaces.
  `<evidence>` is `test:<name>`, `measure:<name>`, or `code`, with no spaces.
  The description follows ` :: ` on the same line.
- Exactly one `GUESS` line.
- Do not start any other line with `SCORE`, `FINDING`, or `GUESS`.

Example:

```text
SCORE A correctness: 8
SCORE B correctness: 5
FINDING HIGH B src/parse.py:42 test:test_empty_input :: empty input raises IndexError instead of printing 0
FINDING LOW A src/parse.py:7 code :: helper duplicates the standard library split
GUESS A 60
```

The example shows only some of the 20 `SCORE` lines. Your answer must have all
20.
