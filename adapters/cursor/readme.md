# Cursor Adapter

Copy or install the whole skill folder, not this file alone, because the
guidance links resolve from the skill root.

```sh
python3 scripts/install-skill.py --agent cursor
```

- Entry point: `SKILL.md`
- Guidance file: `AGENTS.md` (in this folder)
- Model profile: `profiles/default.md`

Cursor reads user skills from `~/.cursor/skills` and `~/.agents/skills`. To
load the rules in one project, copy the guidance file to the project root.

Run `python3 scripts/validate-workspace.py` from the skill root only when you
edit this protocol skill. It checks the skill, not your project.
