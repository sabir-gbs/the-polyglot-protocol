# Contributing

Contributions should keep the project portable, source-backed, and easy for
agents to apply.

## Before Editing

1. Read `SKILL.md`.
2. Read `docs/languages/pre-codegen-checklist.md`.
3. Check `docs/languages/do-not-generate-policy.md`.
4. Use `docs/languages/language-file-template.md` for language guidance changes.

## Validation

Run:

```sh
python scripts/validate-workspace.py
```

Do not submit changes that make `python scripts/validate-workspace.py` fail.

## Style

- Use kebab-case filenames.
- Do not put dates in filenames.
- Keep guidance concise and action-oriented.
- Prefer official or primary sources for version and tooling claims.
- Record checks that do not apply as predeclared `N/A` items, and applicable
  checks whose tool is missing as `BLOCKED`, instead of pretending they passed.

## Pull Requests

Include:

- Summary of the change
- Reason for the change
- Files touched
- Validation output
- Any intentional `N/A` decisions and any `BLOCKED` checks
