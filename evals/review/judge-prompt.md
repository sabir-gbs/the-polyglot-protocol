# Blind Code Review: Judge

You are the judge for a blind review of two independent solutions to the same
programming task. The two versions are in your current working directory as
folders `A/` and `B/`. Read any file you need. Do not change any file.

Two auditors, `sol` and `opus`, reviewed both versions independently. Their
reviews are below. Your job is to merge them into one prioritized list of
findings and a short ranked list of insights.

## Task Given to Both Versions

{{task_prompt}}

## Test and Measurement Results

The grader ran its own hidden tests and measurements on both versions. These
results are the strongest evidence available.

{{evidence}}

{{blinding_note}}

## Review From Auditor sol

{{auditor_a_output}}

## Review From Auditor opus

{{auditor_b_output}}

## What to Do

1. Merge duplicate findings: two findings about the same defect in the same
   version are one finding, even if their wording, line, or severity differs.
2. Tag each merged finding by who raised it: `agreed` when both auditors
   raised it, `sol-only` or `opus-only` when one did.
3. Check every `CRITICAL` and `HIGH` finding. Keep its severity only if it
   names real evidence: a failing test or a measurement in the results above,
   or a file and line that you opened and that shows the defect. Otherwise
   lower it to `MEDIUM`. Drop a finding that you confirm is false.
4. Order the findings from `CRITICAL` to `LOW`.
5. Write between 1 and 10 insights: one sentence each on a meaningful
   difference between `A` and `B`, most important first. Prefer differences
   that tests or measurements show over matters of taste.

## Output Contract

Write your answer as plain text. Free text is allowed on other lines, but every
contract line must match one of these formats exactly. Start each contract
line at the first column. Do not put contract lines in bullets, bold, quotes,
tables, or code fences, and do not add any other decoration.

```text
JUDGED <CRITICAL|HIGH|MEDIUM|LOW> <A|B> <path>:<line> <agreed|sol-only|opus-only> :: <description>
JUDGED NONE
INSIGHT <rank> :: <one sentence>
```

Rules:

- At least one `JUDGED` line. `<path>` is relative to that version's folder
  and has no spaces. The description follows ` :: ` on the same line.
- When no finding survives the merge and your checks, write the single line
  `JUDGED NONE` instead, and no other `JUDGED` line. Do not invent a finding
  to fill the list.
- Between 1 and 10 `INSIGHT` lines, ranked `1`, `2`, `3`, and so on, in that
  order with no gaps.
- Do not start any other line with `JUDGED` or `INSIGHT`.

Example:

```text
JUDGED HIGH B src/parse.py:42 agreed :: empty input raises IndexError instead of printing 0
JUDGED LOW A src/parse.py:7 sol-only :: helper duplicates the standard library split
INSIGHT 1 :: A handles empty input as the task states; B crashes on it.
INSIGHT 2 :: A parses the input file in one pass; B reads it twice.
```
