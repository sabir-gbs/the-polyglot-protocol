# Language Guidance README

This directory turns language choice and code generation into an explicit,
auditable process.

## How To Use This Directory

Follow the progressive-disclosure load order in `../../SKILL.md`; do not
bulk-load this directory.

1. Read `../workflow/small-model-execution-loop.md`.
2. Read the individualized language file for the code being generated.
3. Check `do-not-generate-policy.md` before editing, and follow
   `../workflow/edge-case-protocol.md` for any change to runtime behavior.
4. Load on demand only: `../language-guidelines.md` and `decision-matrix.md`
   for language selection, `pre-codegen-checklist.md` and
   `universal-guardrails.md` for refactoring or senior checklists, and
   `../workflow/dev-workflow.md` for formal multi-artifact work.
5. Use `scoring-rubric.md` when adding or changing guidance.

## Organization

- Individual language files define language-specific rules.
- `universal-guardrails.md` defines the shared test-first, refactoring, senior
  decision, final guardrail, and LLM coding guardrail rules applied across all
  languages.
- Operational docs define how to choose, score, validate, and maintain guidance.
- `examples.md` gives concrete good/bad patterns.
- `score-report.md` records the current validation status.

## Validation

Run:

```sh
python scripts/validate-workspace.py
python scripts/validate-language-guidance.py
```

The workspace validator runs the language validator and repository naming and
Markdown heading checks. The language validator checks required sections,
required labels, filenames, and operational documents.
