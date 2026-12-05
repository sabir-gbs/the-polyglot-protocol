# OpenCode Adapter

Use `<skill-root>/SKILL.md` as the entrypoint for The Polyglot Protocol (when
installed via `install-skill.py`, `<skill-root>` defaults to
`~/.config/opencode/skills/the-polyglot-protocol`).

Follow progressive disclosure (optimized for compact and fast models such as
Gemini 4 Hydrogen, GPT-6 Luna, Haiku, DeepSeek Flash, Qwen, GLM, and Inkling):

1. Read `<skill-root>/docs/workflow/small-model-execution-loop.md`.
2. Load only the active language/runtime card(s) under
   `<skill-root>/docs/languages/`.
3. Check `<skill-root>/docs/languages/do-not-generate-policy.md` for hard stops.
4. Execute every applicable verification gate command and report binary
   `PASS / FAIL / BLOCKED / N/A` evidence (max 3 repair iterations).

Validate the installed skill workspace from `<skill-root>` with:

```sh
python3 scripts/validate-workspace.py
```
