# Validator Packaged-Skill Coverage Changelog Entry

## Unreleased

### Added

- **Packaged skill language guidance coverage**: Running
  `python scripts/validate-workspace.py` from a host workspace that vendors a
  `the-polyglot-protocol/` subdirectory also runs the language guidance
  validator against `the-polyglot-protocol/docs/languages/`. Output is prefixed
  with `--- packaged skill language guidance ---`.
- **Skill package sync guard**: `check_skill_package_sync()` detects missing or
  byte-drifted copies between root `scripts/` and vendored
  `the-polyglot-protocol/scripts/`.

### Changed

- **Validator script documentation and tests**: `scripts/validate-workspace.py`,
  `scripts/validate-language-guidance.py`, and `scripts/install-skill.py`
  include Google-style module and function docstrings with complexity notes per
  `docs/languages/python/python.md`, internal Markdown link validation, `.git/`
  exclusion, and `pytest` coverage under `tests/`.

### Verification

```sh
python scripts/validate-workspace.py
python -m pytest tests/ -v
```

## Correction (2026-10-11)

- **Packaged copy.** The `Added` items describe a `the-polyglot-protocol/`
  skill package and sync checks against it. That directory has never existed in
  this repository's git history (`git log --all -- 'the-polyglot-protocol/*'`
  is empty), so those checks only run in a host workspace that vendors the
  skill.
