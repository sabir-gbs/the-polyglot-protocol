# Repository Guidelines

## Shortest Reliable Path First

Before adding infrastructure, configuring extra services, or debugging a
complex path, search for the simplest supported solution. Prefer direct,
built-in capabilities when they meet the goal. Example: prefer Python's
standard library (`pathlib`, `argparse`, `subprocess`, `json`) before adding
third-party CLI or utility dependencies.

## Project Structure & Module Organization

Keep the repository organized at all times: group related files, remove
temporary files, and give new directories a clear name and purpose.

Key directories and guides:

- `SKILL.md`: Portable skill entrypoint.
- `AGENTS.md`: Root contributor and agent entrypoint.
- `docs/language-guidelines.md`: Language selection, default toolchains, and
  cross-language code generation rules.
- `docs/languages/`: Individualized guidance for 22 languages, matching
  human-readable `<language>/readme.md` guides, shared
  `docs/languages/universal-guardrails.md`, operational governance files, and
  deep guides (`docs/languages/python/python.md`,
  `docs/languages/typescript/typescript.md`).
- `docs/workflow/dev-workflow.md`: Operating workflow for add, change, and
  update requests.
- `adapters/`: Lightweight entrypoints and READMEs for Codex, Claude Code, and
  OpenCode.
- `scripts/`: Zero-dependency Python validation and installation CLIs.
- `tests/`: Automated `pytest` test suite for repository scripts.
- `assets/`: Repository documentation visuals.

## Guidance Documents & Rules

Check guidance before changing files. Use `docs/workflow/dev-workflow.md` for
the operating process, `docs/language-guidelines.md` for language choice and
default toolchains, `docs/languages/universal-guardrails.md` for shared
standards, the relevant file under `docs/languages/` before generating
language-specific code, `docs/languages/python/python.md` for Python code and
scripts, and `docs/languages/typescript/typescript.md` when TypeScript or
JavaScript is required. When adding rule documents, reference them here and in
`docs/languages/index.md`.

## Build, Test, and Development Commands

Run local validation and tests before submitting changes:

```sh
python scripts/validate-workspace.py
python -m pytest tests/ -v
```

When `ruff` and `mypy` are installed in the project `.venv`, also run:

```sh
python -m ruff format --check scripts tests
python -m ruff check scripts tests
python -m mypy --strict scripts tests
```

## Coding Style & Naming Conventions

Write Markdown with concise headings, direct instructions, and fenced command
blocks. Use kebab-case for documentation and script filenames, such as
`agent-notes.md` or `validate-workspace.py`; never put dates in filenames. Use
standard Python `snake_case` (`test_<module>.py`, `conftest.py`) under
`tests/`. Prefer ASCII punctuation and avoid machine-specific absolute paths.

Use Python as the default language for repository scripts. Script work must
follow `docs/languages/python/python.md`, `docs/language-guidelines.md`, and
`docs/workflow/dev-workflow.md`. Use platform-native languages for platform
code such as WordPress PHP or Shopify Liquid, while keeping operational
automation in Python unless existing repo tooling clearly provides a better
path.

## Testing Guidelines

Add or update `pytest` tests under `tests/` whenever changing behavior in
`scripts/`. For documentation-only changes, run
`python scripts/validate-workspace.py` to verify structure, headings, naming,
and internal Markdown link integrity.

## Commit & Pull Request Guidelines

Use short, imperative commit subjects (for example, `Harden skill installer
path validation`). Pull requests should include a summary, reason for the
change, files touched, validation output, and any intentional `N/A` decisions.
Include screenshots only for rendered documentation or user interfaces.

## Agent-Specific Instructions

Read `SKILL.md` and `docs/workflow/dev-workflow.md` before making add, change,
script, or update requests in this workspace. Treat unsupported workflow steps
as explicit `N/A` items with evidence rather than inventing build, deployment,
or browser checks.
