# Language File Template

Use this template for every future `docs/languages/*.md` file. Keep filenames
kebab-case and do not include dates.

## Required Sections

1. `# Language Name`
2. Runtime, standard, package, or platform section
3. `## Tooling`
4. `## Generation Rules`
5. `## Source Documentation And Comments`
6. `## Small-Model Failure Traps` *(required for Tier-1 guides: `| Trap | Why It Fails | Exact Fix |` table)*
7. `## Idiomatic Code Patterns` *(required for Tier-1 guides: fenced Bad vs. Good code block)*
8. `## Best Practice Examples`
9. `## Project Discovery And Structure`
10. `## Design Patterns And Architecture`
11. `## Algorithmic Complexity And Dynamic Programming`
12. `## Senior Architecture Decisions`
13. `## Concurrency Parallelism And Hardware Acceleration`
14. `## Edge-Case Checklist` *(required for Tier-1 guides: at least 5 bullets
    naming language-specific runtime edge cases to test; feeds the matrix in
    `docs/workflow/edge-case-protocol.md`)*
15. `## Verification Gate` *(required for Tier-1 guides: copy-paste binary PASS/FAIL commands)*
16. `## Universal Guardrails` (linking `universal-guardrails.md`,
    `top-llm-coding-nuances.md`, and `do-not-generate-policy.md`)

## Token Budget & Writing Rules

- Keep Tier-1 cards under **260 lines** so smaller/fast models can ingest the
  entire active card without context dilution.
- Keep sections concise and action-oriented.
- Prefer language-native tooling and patterns.
- State when the language should not be used for a task.
- Include performance, security, testing, and rollback concerns.
- Include concise language-specific bad/good examples and copy-accurate code.
- Reference `universal-guardrails.md` instead of duplicating universal
  red-green-refactor, refactoring playbook, senior checklist, and final
  guardrail sections.
- Avoid generic advice that could apply to any language without adjustment.
- Require comments and docstrings in plain US English at about a 6th grade
  reading level, as `docs/language-guidelines.md` states.
