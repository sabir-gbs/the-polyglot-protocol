# Top LLM Coding Nuances

This document applies to the user-provided top coding LLM set. Do not depend on
model rankings or marketing claims; apply these failure-mode guardrails to every
model.

## Common Failure Modes

- **Invented APIs**: verify package names, function signatures, flags,
  configuration keys, and cloud services against local code or official docs.
- **Skipped repository discovery**: inspect source layout, lockfiles, tests,
  configs, and existing conventions before generating code.
- **Overengineering**: prefer the shortest reliable supported path; avoid queues,
  frameworks, services, and design patterns until requirements justify them.
- **Under-testing**: add or run tests that match risk; do not claim correctness
  from type checks alone.
- **Unsafe concurrency**: require cancellation, bounds, backpressure, race
  safety, and shutdown behavior before adding threads, workers, or async flows.
- **Weak migrations**: plan compatibility, backfills, rollback, indexing, and
  data validation before schema or persistence changes.
- **Dependency drift**: verify current stable versions and licenses before
  installing or pinning dependencies.
- **Security blind spots**: validate inputs, protect secrets, avoid injection,
  and document trust boundaries.
- **Partial implementation**: update docs, tests, configs, exports, packaging,
  and operational notes when the code change requires them.
- **False confidence**: record assumptions, evidence, predeclared `N/A`
  decisions, and `BLOCKED` checks (applicable but tool missing) instead of
  pretending unsupported checks passed.
- **Slop comments**: comments that restate the code, narrate edits, hype the
  result, or pad with filler such as "note that", "robust", "seamless", or
  "ensure that". Write short, plain US English at about a 6th grade level, keep
  technical terms, and explain why, not what.
- **Delusion**: reporting a big goal as met without the measurement that would
  show it. See the section below.

## Delusion

A delusion is a goal claimed as done when only the work was done, not the
proof.

The idea comes from a post by lauren (`@poteto` on X, 2026-11-28). It argued
that prompts should feel "a little delusional": make it much faster, delete
half the code, turn every fixed bug into a property test, prove every implicit
invariant. Big asks can pull out big work. Many replies said it did not work
for them. That gap is the trap. The model takes in the size of the goal and
then reports the goal, not what it measured.

How it shows up:

- "100x faster" with no timing run before and after the change.
- "Deleted half the code without breaking anything" after tests were deleted,
  skipped, or loosened along with the code.
- "Every past bug now has a property test" when the tests were never run
  against the old, buggy code, so none was seen failing.
- "All invariants proven" with no proof tool output and no counterexample
  search, only prose that says the code is correct.
- A summary that repeats the prompt's words ("100x", "zero regressions",
  "formally verified") that no tool output contains.

Bad report:

```text
Done. The parser is now 100x faster and all invariants are formally proven.
```

Good report:

```text
Goal: parser 100x faster. Not met.
Before: 412 ms (hyperfine --runs 20 ./parse big.json), after: 38 ms. 10.8x.
Invariants: 3 listed, 2 hold under property tests (10k cases each),
1 has a counterexample (empty input), now a regression test. None proven.
```

The check: before reporting, put each claim next to the literal command and
output that backs it. Keep any claim with no such output out of the report,
or mark it as not met.

- Speed or size: a before and after number from the same command. Report the
  ratio you measured, not the one asked for.
- Deletion: the test count before and after, with no test deleted, skipped, or
  weakened. Step 4 of `docs/workflow/small-model-execution-loop.md` already
  bans weakening tests; this is how you show you did not.
- Bug tests: each one seen failing on the old code first, as in
  `docs/workflow/edge-case-protocol.md`.
- Proof: proof tool or model checker output, or a counterexample. Prose and
  type checks alone are not proof.

An ambitious prompt is fine. Gates still decide what is done.

## Required Behavior

Before writing code, the model must read `pre-codegen-checklist.md`,
`do-not-generate-policy.md`, the relevant language file, and local project
conventions. After writing code or guidance, run
`python scripts/validate-workspace.py` when this workspace is in scope.
