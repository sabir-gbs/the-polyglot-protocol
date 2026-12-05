# Eval Grader Hardening Plan

## Request Summary

Close the grader integrity holes found in the repository open-items audit so
A/B eval results can be trusted:

1. `G4_tests` could pass without running the hidden tests (submission-supplied
   `conftest.py` / `pytest.ini`, C/C++ load-time hooks, nonce visible to every
   gate).
2. An agent under test could read or modify grader-owned files (task manifest,
   hidden tests, references, shared `node_modules`) without detection, and
   records did not say how the agent was isolated.
3. Credentials such as `ANTHROPIC_API_KEY` reached untrusted submission code
   through gate subprocess environments.
4. `G5_safety` could be bypassed by comment markers inside strings, a commented
   `#[cfg(test)]` in Rust, or test-style file names under `source_globs`.

## Success Criteria

- Each hole has a failing regression test first, then passes.
- `python scripts/grade-eval.py --verify-self` still reports reference `PASS`
  and faulty `FAIL` (at `G4`) for every locally runnable task.
- ruff format/check, `mypy --strict`, pytest, and
  `python scripts/validate-workspace.py` all pass.

## Affected Files

- `scripts/grade-eval.py`: submission allowlist, integrity scan, G4-only
  nonce, credential scrubbing, string-aware G5 lexer, `isolation` record field,
  harness version `2.1.0`.
- `scripts/run-trial.py`: pre/post-attempt integrity digest of grader-owned
  paths; records `isolation`.
- `evals/run-config.schema.json`: optional `isolation` field.
- `tests/test_grader_integrity.py`: regression tests.
- `docs/evals/small-model-benchmarks.md`: grader integrity rules and residual
  risk.

## Risks And Rollback

- A legitimate solution that needs a file outside `required_files` /
  `source_globs` is now dropped at grading. All 15 prompts name exact files, so
  this matches the published contracts; extend a task's globs if that changes.
- The G5 lexer could change verdicts on existing fixtures; `--verify-self`
  guards this for the 11 locally runnable tasks. Tasks 08, 09a, 09b and 10b
  stay `BLOCKED` on this host (no Go, JDK, .NET, PostgreSQL) and are covered
  only by the Docker CI job.
- Rollback: revert the hardening commit; harness `2.0.0` records remain valid.

## Out Of Scope

Docker sandbox fixes, paired-statistics fixes, repair-feedback leakage from
compiler errors, and documentation drift. These are tracked in the open-items
audit.
