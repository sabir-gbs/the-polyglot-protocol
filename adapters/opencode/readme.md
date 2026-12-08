# OpenCode Adapter

Copy or install the whole skill folder, not this file alone, because the
guidance links resolve from the skill root.

- Entry point: `SKILL.md`
- Guidance file: `AGENTS.md` (in this folder)
- Model profile for open-weight models: `profiles/opencode-open-weights.md`

OpenCode reads global skills from `~/.config/opencode/skills` and
`~/.agents/skills`.

Run `python3 scripts/validate-workspace.py` from the skill root only when you
edit this protocol skill. It checks the skill, not your project.
