# Repository Guidelines

## Shortest Reliable Path First

Before adding infrastructure, configuring extra services, or debugging a
complex path, search for the simplest supported solution. Prefer direct,
built-in capabilities when they meet the goal. Example: prefer Python's
standard library (`pathlib`, `argparse`, `subprocess`, `json`) before adding
third-party CLI or utility dependencies.

## Project Structure & Module Organization

Keep the repository organized at all times: group related files, remove
temporary files, and give new directories a clear name and purpose.

Key directories and guides:

- `SKILL.md`: Portable skill entrypoint.
- `AGENTS.md`: Root contributor and agent entrypoint.
- `docs/language-guidelines.md`: Language selection, default toolchains, and
  cross-language code generation rules.
- `docs/languages/`: Individualized guidance for 24 languages, runtimes, and
  frameworks, matching
  human-readable `<language>/readme.md` guides, shared
  `docs/languages/universal-guardrails.md`, operational governance files, and
  deep guides (`docs/languages/python/python.md`,
  `docs/languages/typescript/typescript.md`).
- `docs/workflow/small-model-execution-loop.md`: Fast-path execution loop,
  repair budget, and binary gate states (overrides `dev-workflow.md`).
- `docs/workflow/edge-case-protocol.md`: Edge-case matrix, red-first tests,
  entrypoint runs, and mutation probe that gate G4 runtime correctness.
- `docs/workflow/dev-workflow.md`: Optional formal workflow for multi-artifact
  requests (Docker, Lighthouse, browser QA).
- `docs/workflow/artifact-group-audit-workflow.md`: Per-artifact-group
  dual-auditor audit gate for multi-artifact work.
- `docs/workflow/role-resolution.md`: Harness classes, capability contract, and
  observed harnesses.
- `profiles/`: Model profiles used by the audit gate (`default`,
  `opencode-open-weights`, `template`) and by the protocol uplift benchmark
  (`uplift-benchmark`). Model names live only here.
- `adapters/`: Lightweight entrypoints and READMEs for Codex, Claude Code,
  OpenCode, Gemini CLI, Cursor, and GitHub Copilot.
- `scripts/`: Zero-dependency Python CLIs.
  - Repository checks and install: `validate-workspace.py`,
    `validate-language-guidance.py`, `install-skill.py`,
    `score-audit-gate.py`.
  - Eval grading and trials: `grade-eval.py`, `run-eval.py`, `run-trial.py`,
    `run-ab-suite.py`, `analyze-results.py`, `claude-trial-agent.py`,
    `jail.py`.
  - Protocol uplift benchmark: `measure-submission.py`, `blind-pair.py`,
    `review-pairs.py`, `build-uplift-report.py`, `uplift-spend.py`,
    `uplift-paths.py`.
- `evals/`: Benchmark tasks, the eval container, and published results. See
  `docs/evals/small-model-benchmarks.md`.
- `tests/`: Automated `pytest` test suite for repository scripts.
- `assets/`: Repository documentation visuals.

## Guidance Documents & Rules

Check guidance before changing files, loading only what the task needs as
`SKILL.md` describes. Use `docs/workflow/small-model-execution-loop.md` for the
operating process, `docs/workflow/dev-workflow.md` for formal multi-artifact
work, `docs/language-guidelines.md` for language choice and
default toolchains, `docs/languages/universal-guardrails.md` for shared
standards, the relevant file under `docs/languages/` before generating
language-specific code, `docs/languages/python/python.md` for Python code and
scripts, and `docs/languages/typescript/typescript.md` when TypeScript or
JavaScript is required. When adding rule documents, reference them here and in
`docs/languages/index.md`.

## Build, Test, and Development Commands

Run local validation and tests before submitting changes:

```sh
python scripts/validate-workspace.py
python -m pytest tests/ -v
```

When `ruff` and `mypy` are installed in the project `.venv`, also run:

```sh
python -m ruff format --check scripts tests
python -m ruff check scripts tests
python -m mypy --strict scripts tests
```

## Coding Style & Naming Conventions

Write Markdown with concise headings, direct instructions, and fenced command
blocks. Use kebab-case for documentation and script filenames, such as
`agent-notes.md` or `validate-workspace.py`; never put dates in filenames. Use
standard Python `snake_case` (`test_<module>.py`, `conftest.py`) under
`tests/`. Prefer ASCII punctuation and avoid machine-specific absolute paths.

Use Python as the default language for repository scripts. Script work must
follow `docs/languages/python/python.md`, `docs/language-guidelines.md`, and
`docs/workflow/dev-workflow.md`. Use platform-native languages for platform
code such as WordPress PHP or Shopify Liquid, while keeping operational
automation in Python unless existing repo tooling clearly provides a better
path.

## Testing Guidelines

Add or update `pytest` tests under `tests/` whenever changing behavior in
`scripts/`. For documentation-only changes, run
`python scripts/validate-workspace.py` to verify structure, headings, naming,
and internal Markdown link integrity.

## Commit & Pull Request Guidelines

Use short, imperative commit subjects (for example, `Harden skill installer
path validation`). Pull requests should include a summary, reason for the
change, files touched, validation output, any intentional `N/A` decisions
(predeclared inapplicable checks), and any `BLOCKED` checks (applicable but the
tool was unavailable).
Include screenshots only for rendered documentation or user interfaces.

## Agent-Specific Instructions

Read `SKILL.md` first and follow its precedence rule before making add, change,
script, or update requests in this workspace. Mark checks that do not apply to
the change as predeclared `N/A` with a reason, and mark applicable checks whose
tool is missing as `BLOCKED`, rather than inventing build, deployment, or
browser checks.
