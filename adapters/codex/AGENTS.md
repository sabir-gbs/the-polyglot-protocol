# Codex Adapter

Use `<skill-root>/SKILL.md` as the entrypoint for The Polyglot Protocol (when
installed via `install-skill.py`, `<skill-root>` defaults to
`~/.codex/skills/the-polyglot-protocol`).

Follow progressive disclosure (keep context lean for smaller and fast models):

1. Read `<skill-root>/docs/workflow/small-model-execution-loop.md`.
2. Read only the active language/runtime card(s) under
   `<skill-root>/docs/languages/` (e.g., `python.md`, `typescript.md`,
   `nodejs.md`, `react.md`, `rust.md`, `c.md`, `cpp.md`).
3. Check `<skill-root>/docs/languages/do-not-generate-policy.md` for hard stops.
4. Execute every applicable verification gate command and report binary
   `PASS / FAIL / BLOCKED / N/A` evidence (max 3 repair iterations).

Validate the installed skill workspace from `<skill-root>` with:

```sh
python3 scripts/validate-workspace.py
```
