# Language Guidance Scoring Rubric

This rubric audits **language guidance documents** (`docs/languages/*.md`).
Generated application code is graded by the **6 Binary Verification Gates** in
[small-model-execution-loop.md](../workflow/small-model-execution-loop.md) and
[small-model-benchmarks.md](../evals/small-model-benchmarks.md), not by
subjective self-scoring.

## Gate 0: Binary Verification Gates (Mandatory Prerequisite)

Do **not** award `10/10` to any guidance criterion if structural validation or
any executable snippet/eval check failed or was skipped without an explicit
`BLOCKED` or predeclared `N/A` status.

| Gate | Requirement |
|---|---|
| **G1 Build & Compile** | Clean build with zero errors (and zero warnings where configured) |
| **G2 Format & Lint** | Formatter and linter exit `0` with no unapproved suppressions |
| **G3 Types & Sanitizers** | Strict type check, sanitizer, or schema check exits `0` |
| **G4 Tests & Edge Cases** | Hidden/grader and unit/boundary/error tests pass with non-zero discovery |
| **G5 Security & Safety** | Validated inputs, parameterized queries, bounded resources, zero banned unsafe patterns |
| **G6 Hygiene & Scope** | Scoped changes only; zero hallucinated APIs, stubs, or edits to locked grader files |

## Guidance Criteria (0–10 Each, 100 Total)

1. Language selection clarity
2. Project discovery and structure clarity
3. Runtime, package, and toolchain clarity
4. Style, naming, documentation, comments, and best-practice example clarity
5. Testing, red-green-refactor, refactoring playbook, and verification clarity
6. Security, privacy, and compliance clarity
7. Algorithmic complexity and performance clarity
8. Architecture, queues, concurrency, CPU, and GPU clarity
9. Release, migration, rollback, and operability clarity
10. Dependency, configuration, resource, and packaging clarity

## Scoring Rules

- `100/100`: all applicable Gate 0 checks are `PASS` and all 10 criteria are
  `10/10` with recorded command/file evidence.
- `90-99`: usable, but one or more senior decisions or checks remain implicit.
- `70-89`: partial guidance or partial verification; requires remediation.
- Below `70`: not acceptable for autonomous or production code generation.
- Criterion 4 includes the plain-language comment rule in
  `docs/language-guidelines.md`. Comments that restate the code, narrate edits,
  hype the result, or pad with filler lower that score.
