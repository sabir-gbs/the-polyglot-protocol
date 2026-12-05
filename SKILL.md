---
name: the-polyglot-protocol
description: Use when generating, reviewing, refactoring, or planning code in polyglot repositories—especially with smaller or fast coding models—to deliver senior-engineer code quality, strict verification, and zero hallucinated APIs across top 2026 languages and runtimes.
---

# The Polyglot Protocol

Use this skill before code generation, code review, dependency changes,
architecture changes, or refactoring in any single-language or polyglot
repository. Optimized for **progressive disclosure** so both compact/fast models
(e.g., Gemini 4 Hydrogen, GPT-6 Luna, Claude Haiku, DeepSeek Flash, Qwen, GLM,
and Inkling) and larger models (e.g., GPT Terra, Claude Sonnet) produce
verified, production-grade code.

## Precedence Rule (Zero Contradictions)

When using the fast path or running benchmark evals:

1. `docs/workflow/small-model-execution-loop.md` **overrides**
   `docs/workflow/dev-workflow.md` and deep-guide multi-round audit loops.
2. During evals, `evals/tasks/<id>/task.json` gates and `prompt.md` contracts
   are authoritative and override generic card commands.
3. Repair loop budget is strictly **1 initial attempt + up to 3 feedback-driven
   repairs** (non-interactive during evals).
4. Generated code is graded strictly by the **6 Binary Verification Gates**
   (`PASS / FAIL / BLOCKED / N/A`); `docs/languages/scoring-rubric.md` applies
   to guidance-document audits only.

## Fast-Path Workflow (Progressive Disclosure)

Do **not** bulk-load every guide in this repo. Load **only** what the task needs:

1. Read [docs/workflow/small-model-execution-loop.md](docs/workflow/small-model-execution-loop.md)
   for the 5-step execution loop, repair cap, and 4-state binary gate rules.
2. Read the active language/runtime card(s) under `docs/languages/` (e.g.,
   `docs/languages/python.md`, or `docs/languages/react.md` paired with
   `typescript.md`, `html.md`, `css.md` for React UI tasks).
3. Respect hard stops in [docs/languages/do-not-generate-policy.md](docs/languages/do-not-generate-policy.md).
4. Load **on demand only**:
   - Language selection: [docs/language-guidelines.md](docs/language-guidelines.md)
     and [docs/languages/decision-matrix.md](docs/languages/decision-matrix.md)
   - Full refactoring playbook or senior checklists:
     [docs/languages/universal-guardrails.md](docs/languages/universal-guardrails.md)
   - Deep surface-specific Python/TypeScript rules:
     [docs/languages/python/python.md](docs/languages/python/python.md) or
     [docs/languages/typescript/typescript.md](docs/languages/typescript/typescript.md)
   - Formal multi-artifact workflow / Docker / Lighthouse / browser QA:
     [docs/workflow/dev-workflow.md](docs/workflow/dev-workflow.md)
5. Execute every applicable verification command (order of authority:
   `task.json` in evals → project CI/scripts → detected local tools → active
   card gate) and iterate on exact errors up to 3 repairs until every
   applicable binary gate is `PASS`.
6. Report each gate with its literal command, exit status, and outcome
   (`PASS`, `FAIL`, `BLOCKED`, or predeclared `N/A`). Never report `PASS` when
   an applicable tool is missing—report `BLOCKED`.
7. When editing this protocol repository itself, run:

```sh
python3 scripts/validate-workspace.py
```

## Core Rules

- **Discover before coding**: inspect manifests, lockfiles, tests, and existing
  conventions first. Never invent APIs, flags, package names, or config keys.
- **Preserve repo conventions**: keep existing language, framework, package
  manager, formatter, linter, and test runner.
- **Platform-native product surfaces**: PHP for WordPress, Shopify Liquid for
  Shopify themes, Kotlin for Android, Swift for Apple apps, SQL for database
  work, React/TypeScript/HTML/CSS for web apps, and Python for operational
  scripts unless the repo already standardizes on a native script runner.
- **Shortest reliable path**: avoid speculative abstractions, frameworks, queues,
  or dependencies until requirements justify them.
- **External ground truth over self-confidence**: compiler, linter, strict type
  checker, sanitizer, and hidden/unit test outputs decide completion.
- **Honest status reporting**: use `BLOCKED` for missing applicable toolchains
  and reserve `N/A` strictly for predeclared inapplicable gates.

## Tier-1 Priority Cards (2026)

Compact cards (`<= 260` lines each) with small-model failure traps, idiomatic
vs. anti-pattern code snippets, and runnable verification gates:

- **Languages (12)**: [python.md](docs/languages/python.md),
  [typescript.md](docs/languages/typescript.md),
  [javascript.md](docs/languages/javascript.md),
  [rust.md](docs/languages/rust.md), [c.md](docs/languages/c.md),
  [cpp.md](docs/languages/cpp.md), [go.md](docs/languages/go.md),
  [java.md](docs/languages/java.md), [c-sharp.md](docs/languages/c-sharp.md),
  [sql.md](docs/languages/sql.md), [html.md](docs/languages/html.md),
  [css.md](docs/languages/css.md)
- **Runtimes & Frameworks (2)**: [nodejs.md](docs/languages/nodejs.md),
  [react.md](docs/languages/react.md)
- **Tier-2 Languages (10)**: `bash.md`, `dart.md`, `kotlin.md`, `lua.md`,
  `php.md`, `r.md`, `ruby.md`, `shopify-liquid.md`, `swift.md`, `zig.md`

## Reference Map

- Small-model execution loop: [docs/workflow/small-model-execution-loop.md](docs/workflow/small-model-execution-loop.md)
- Runnable eval suite: [docs/evals/small-model-benchmarks.md](docs/evals/small-model-benchmarks.md)
- Language choice: [docs/languages/decision-matrix.md](docs/languages/decision-matrix.md)
- Hard stops: [docs/languages/do-not-generate-policy.md](docs/languages/do-not-generate-policy.md)
- Universal guardrails: [docs/languages/universal-guardrails.md](docs/languages/universal-guardrails.md)
- Guidance audit rubric: [docs/languages/scoring-rubric.md](docs/languages/scoring-rubric.md)
- Status report: [docs/languages/score-report.md](docs/languages/score-report.md)

## Adapter Files

- Codex: [adapters/codex/AGENTS.md](adapters/codex/AGENTS.md)
- Claude Code: [adapters/claude-code/CLAUDE.md](adapters/claude-code/CLAUDE.md)
- OpenCode: [adapters/opencode/AGENTS.md](adapters/opencode/AGENTS.md)
