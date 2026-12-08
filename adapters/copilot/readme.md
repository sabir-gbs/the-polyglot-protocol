# GitHub Copilot Adapter

Copy or install the whole skill folder, not this file alone, because the
guidance links resolve from the skill root.

```sh
python3 scripts/install-skill.py --agent copilot
```

- Entry point: `SKILL.md`
- Guidance file: `copilot-instructions.md` (in this folder)
- Model profile: `profiles/default.md`

Copilot reads personal skills from `~/.copilot/skills` and `~/.agents/skills`.
To load the rules in one repository, copy the guidance file into its `.github/`
folder.

Run `python3 scripts/validate-workspace.py` from the skill root only when you
edit this protocol skill. It checks the skill, not your project.
