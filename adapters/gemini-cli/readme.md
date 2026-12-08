# Gemini CLI Adapter

Copy or install the whole skill folder, not this file alone, because the
guidance links resolve from the skill root.

```sh
python3 scripts/install-skill.py --agent gemini-cli
```

- Entry point: `SKILL.md`
- Guidance file: `GEMINI.md` (in this folder)
- Model profile: `profiles/default.md`

Gemini CLI reads user skills from `~/.gemini/skills` and `~/.agents/skills`.
To load the rules in one project, copy the guidance file to the project root.

Run `python3 scripts/validate-workspace.py` from the skill root only when you
edit this protocol skill. It checks the skill, not your project.
