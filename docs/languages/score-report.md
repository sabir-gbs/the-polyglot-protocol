# Language Guidance Status Report

## Current Status

- Structural & contract validation: `PASS`
- Executable eval grader self-check (`reference/` PASS, `faulty/` FAIL at `G4_tests`):
  `31/31` verified live locally in the eval image
  (`evals/environment/Dockerfile`, `--verify-self --strict`, zero `BLOCKED`) on
  2026-12-08; a host without every toolchain reports the missing ones as
  `BLOCKED`. The Docker CI job last verified all `18` tasks of `main`
  (`01`–`13`, `19`–`21`) at commit `41c31c5`, harness `2.1.0`; tasks `14`–`18`
  and `22`–`29` and harnesses `2.2.0` and `2.3.0` have not run in CI yet
- Live LLM A/B pilot (`evals/results/haiku-5-5-pilot.jsonl`, exploratory, one
  seed per task, below the `>= 5` paired-trial publishing bar): `18` paired
  trials (`claude-haiku-5-5`, 3 core + 3 held-out × `baseline` /
  `baseline-retry` / `treatment`) — `100%` pass across all 3 arms (`delta = 0.0`,
  agentic ceiling effect; see `docs/evals/small-model-benchmarks.md`)

## Validation Commands

```sh
python3 scripts/validate-workspace.py
python3 scripts/validate-language-guidance.py
python3 scripts/grade-eval.py --verify-self
python3 -m pytest tests/ -v
```

## Coverage

- Individualized language and runtime/framework guides: `24/24` (`14` Tier-1 + `10` Tier-2)
- Tier-1 small-model optimized cards (traps, idiomatic code patterns, executable
  verification gates, `<= 260`-line compact limit): `14/14`
- Human-readable language/runtime README files: `24/24`
- Operational language governance files: `13/13`
- Executable eval task packages (`evals/tasks/*`): `31/31` (`12` core covering all 14 Tier-1 cards + `16` held-out unseen-domain tasks + `3` edge-case tasks; Bash, PHP and Ruby are the Tier-2 cards with a task)
- Small-model execution loop (`docs/workflow/small-model-execution-loop.md`): present
- Small-model benchmark suite (`docs/evals/small-model-benchmarks.md`): present
- Shared universal guardrails (`docs/languages/universal-guardrails.md`): present
- Markdown link and backtick path integrity: checked
- Skill frontmatter and adapter entrypoints: checked
- Automated test suite (`tests/`): present

## Notes

Structural validation certifies contract conformance, not empirical LLM uplift.
Publish empirical uplift scores only from recorded `results.jsonl` runs
conforming to `evals/run-config.schema.json`.
