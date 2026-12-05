# Pre-Codegen Checklist

Run this checklist before generating or editing code.

## Required Steps (Progressive Disclosure)

1. Read [SKILL.md](../../SKILL.md) and
   [docs/workflow/small-model-execution-loop.md](../workflow/small-model-execution-loop.md).
2. Read only the active language/runtime card(s) under `docs/languages/`
   (during evals, use the exact `cards[]` list in `evals/tasks/<id>/task.json`).
3. Check [do-not-generate-policy.md](do-not-generate-policy.md) for hard stops.
4. Load on demand only: [docs/language-guidelines.md](../language-guidelines.md),
   [decision-matrix.md](decision-matrix.md),
   [universal-guardrails.md](universal-guardrails.md),
   [python/python.md](python/python.md),
   [typescript/typescript.md](typescript/typescript.md), or
   [docs/workflow/dev-workflow.md](../workflow/dev-workflow.md).
5. Inspect repository structure, package files, lockfiles, tests, and existing
   conventions.
6. State the desired effect and the smallest change that produces it before
   writing code.
7. Draft a compact plan (exact files, public signatures, edge cases, and exact
   verification commands).
8. Write the edge-case matrix from
   [edge-case-protocol.md](../workflow/edge-case-protocol.md), including the
   active card's `## Edge-Case Checklist`, with expected outputs taken from the
   spec.
9. Plan code comments and docstrings to follow the plain-language comment rule
   in `docs/language-guidelines.md`.
10. State assumptions, rollback notes, and predeclared `N/A` items explicitly.

## Completion Gate

A task is **`PASS`** only when every applicable gate (`G1`–`G6`) executes and
passes with fresh output (zero `FAIL`, zero `BLOCKED`). If an applicable tool
is missing in the environment, report overall status **`BLOCKED`**—never
`PASS` or `N/A`.
