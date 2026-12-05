# Small-Model Execution Loop

This protocol enables compact/fast coding models (Gemini 4 Hydrogen, GPT-6
Luna, Claude Haiku, DeepSeek Flash, Qwen, GLM, Inkling) and mid-tier models
(GPT Terra, Claude Sonnet) to consistently ship verified, production-grade code
without context dilution or unbounded loops.

## Precedence & Progressive Disclosure

This execution loop **overrides** `docs/workflow/dev-workflow.md` and
deep-guide multi-round audit loops whenever fast-path or benchmark mode is
active. Never bulk-load every guide in the repository. Load **only**:

1. [SKILL.md](../../SKILL.md) (routing and precedence)
2. This file (`docs/workflow/small-model-execution-loop.md`)
3. [docs/languages/do-not-generate-policy.md](../languages/do-not-generate-policy.md)
   (hard stops)
4. [edge-case-protocol.md](edge-case-protocol.md) (edge-case matrix and G4
   runtime proof) for any task that changes behavior
5. Only the active language/runtime card(s) under `docs/languages/` (for
   example `python.md`, or `react.md` + `typescript.md` + `html.md` + `css.md`
   for a React UI task; during evals, the exact `cards[]` list in `task.json`)
6. On demand only: specific sections of `docs/languages/universal-guardrails.md`,
   `docs/languages/python/python.md`, or
   `docs/languages/typescript/typescript.md` when a specialized surface applies

## Deterministic 5-Step Loop

### Step 1: Discover (Do Not Guess)

Before writing code, inspect only the files needed to ground your plan:

- Package manifest and lockfile (`pyproject.toml`, `package.json`, `Cargo.toml`,
  `go.mod`, `CMakeLists.txt`, `Makefile`, `pom.xml`, `*.csproj`)
- Existing target module(s) and neighboring tests
- Existing formatter, linter, and compiler config

**Command precedence**:
1. Pinned `evals/tasks/<id>/task.json` gates (during evals)
2. Existing repository CI / package scripts / Makefile targets
3. Detected local tools matching the active card's `## Verification Gate`
4. If an applicable required tool is missing, stop and record `BLOCKED`

### Step 2: Plan Small (Max 8 Lines Before Editing)

Before editing files, write a compact concrete plan:

- **Files to edit/create**: exact paths
- **Public contract**: exact function/type/component/SQL signatures
- **Boundaries & errors**: invalid inputs, timeouts, resource cleanup, failure modes
- **Test-first edge cases**: empty, invalid, boundary sizes, error paths
- **Verification commands**: exact commands to execute in Step 4

Then write the edge-case matrix from
[edge-case-protocol.md](edge-case-protocol.md) Step A. It does not count
toward the 8 lines. Fill expected outputs from the spec, not from running code.

### Step 3: Implement With Strict Boundaries

- Match existing repository style, imports, and architecture.
- Apply the active card's `## Idiomatic Code Patterns` and check every row in
  `## Small-Model Failure Traps`.
- Write a test for every matrix row alongside the implementation, and run
  them once against a stub or the old code to see them fail (red first).
- Keep edits narrow: no unrelated refactors, no unpinned dependencies, no
  invented APIs.
- **Non-interactive rule (evals & automation)**: do not pause to ask clarifying
  questions; document reasonable assumptions and proceed.

### Step 4: Verify-and-Fix Loop (1 Initial Attempt + Max 3 Repairs)

Run every applicable verification gate command. One **iteration** equals one
full verification gate execution plus one targeted model repair turn:

1. **Initial attempt** (iteration 0): implement and run all applicable gates.
2. **If any gate is `FAIL`**: read the exact tool error output, fix the root
   cause with the smallest change, and re-run all applicable gates.
3. **Never** silence failures with `@ts-ignore`, unapproved `# type: ignore`,
   `.unwrap()`, empty `catch`, `eslint-disable`, or deleting/weakening tests.
4. Once the gates pass, prove runtime behavior before reporting G4 `PASS`:
   run the real entrypoint on every spec example, run the three-mutant probe,
   and check coverage and property tests where they apply
   ([edge-case-protocol.md](edge-case-protocol.md) Steps C to F). A surviving
   mutant or an output mismatch is a G4 `FAIL` and uses a repair iteration.
5. Repeat up to **3 repair iterations** (4 total gate runs). If still `FAIL`
   after repair 3, stop and report the exact failing command, exit code, and
   root cause.

### Step 5: Binary Completion Gate (4-State Taxonomy)

Report every gate using the unified 6-gate names and 4-state taxonomy:

- **`PASS`**: gate executed, exited `0`, and met all assertions.
- **`FAIL`**: gate executed and failed (non-zero exit or failed assertion).
- **`BLOCKED`**: gate is applicable, but the required compiler/runtime/tool is
  unavailable in this environment (overall outcome is `BLOCKED`, never `PASS`).
- **`N/A`**: gate is predeclared inapplicable for this task (excluded from the
  score denominator).

| Gate | Requirement | Status |
|---|---|---|
| **G1 Build & Compile** | Compiles/builds cleanly with zero errors (and zero warnings where configured) | PASS / FAIL / BLOCKED / N/A |
| **G2 Format & Lint** | Formatter and linter exit `0` with zero unapproved suppressions | PASS / FAIL / BLOCKED / N/A |
| **G3 Types & Sanitizers** | Strict type-check (`mypy --strict`, `tsc --noEmit`, `clippy`, ASan/UBSan, `-race`, schema check) exits `0` | PASS / FAIL / BLOCKED / N/A |
| **G4 Tests & Edge Cases** | Hidden/grader + unit/boundary/error tests pass with non-zero discovery; every edge-case matrix row tested; red run seen; entrypoint matches spec examples; no surviving mutant | PASS / FAIL / BLOCKED / N/A |
| **G5 Security & Safety** | Validated inputs, parameterized queries, bounded resources, zero banned unsafe patterns | PASS / FAIL / BLOCKED / N/A |
| **G6 Hygiene & Scope** | Scoped changes only; zero hallucinated APIs, stubs, or edits to locked grader files | PASS / FAIL / BLOCKED / N/A |

A run is **PASS** if and only if **every applicable gate is `PASS`** (zero
`FAIL` and zero `BLOCKED` gates).
