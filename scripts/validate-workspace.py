"""Workspace validation script for The Polyglot Protocol.

Enforces required entrypoints, ``SKILL.md`` YAML frontmatter, kebab-case
naming (preserving native language conventions inside ``tests/`` and
``evals/tasks/*`` fixtures), Markdown headings, internal Markdown links,
backticked repository paths, language guidance contracts, and vendored skill
package sync per ``docs/languages/python/python.md``.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_UPPERCASE: frozenset[str] = frozenset({"AGENTS.md", "CLAUDE.md", "SKILL.md"})
IGNORED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
    }
)
REQUIRED_WORKSPACE_FILES: tuple[Path, ...] = (
    Path("SKILL.md"),
    Path("AGENTS.md"),
    Path("adapters/codex/AGENTS.md"),
    Path("adapters/codex/readme.md"),
    Path("adapters/claude-code/CLAUDE.md"),
    Path("adapters/claude-code/readme.md"),
    Path("adapters/opencode/AGENTS.md"),
    Path("adapters/opencode/readme.md"),
)
EVAL_FIXTURE_SUBDIRS: frozenset[str] = frozenset(
    {"scaffold", "hidden-tests", "reference", "faulty"}
)
DATE_STEM_PATTERN = re.compile(
    r"(?:19|20)\d{2}[-_]?(?:0[1-9]|1[0-2])(?:[-_]?(?:0[1-9]|[12]\d|3[01]))?"
)
MARKDOWN_LINK_PATTERN = re.compile(r"(!?)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
BACKTICK_REPO_PATH_PATTERN = re.compile(
    r"`((?:docs|scripts|adapters|evals)/[A-Za-z0-9._/-]+\.(?:md|py|json))`"
)
EXTERNAL_PREFIXES: tuple[str, ...] = ("http://", "https://", "mailto:", "tel:", "#")


def is_ignored_rel_path(rel_path: Path) -> bool:
    """Return True if any path component relative to repo root is ignored.

    Evaluates strictly against ``rel_path.parts`` so checking out the repo
    beneath an ancestor directory named e.g. ``.venv`` never skips validation.

    Args:
        rel_path: File path relative to ``root``.

    Returns:
        True when inside an ignored directory, False otherwise.

    Raises:
        None.

    Time complexity:
        O(D), where D is the depth of ``rel_path``.

    Space complexity:
        O(1).
    """
    return any(part in IGNORED_DIRS for part in rel_path.parts)


def is_eval_fixture_file(rel_path: Path) -> bool:
    """Return True for target-language files inside ``evals/tasks/<id>/<fixture>/``.

    Args:
        rel_path: Path relative to repository root.

    Returns:
        True when the path lives under an eval scaffold/hidden-tests/reference/faulty
        directory where target-language naming conventions apply.

    Raises:
        None.

    Time complexity:
        O(1).

    Space complexity:
        O(1).
    """
    return (
        len(rel_path.parts) >= 4
        and rel_path.parts[0] == "evals"
        and rel_path.parts[1] == "tasks"
        and rel_path.parts[3] in EVAL_FIXTURE_SUBDIRS
    )


def is_kebab_case(path: Path) -> bool:
    """Check whether a file's stem uses lowercase kebab-case.

    Args:
        path: File path to inspect.

    Returns:
        True if the stem is lowercase with no underscores or spaces.

    Raises:
        None.

    Time complexity:
        O(k), where k is the filename length.

    Space complexity:
        O(k) for the stem string.
    """
    stem = path.name.removesuffix(path.suffix)
    return stem == stem.lower() and "_" not in stem and " " not in stem


def is_allowed_python_test_file(rel_path: Path) -> bool:
    """Check whether a relative path is a standard snake_case pytest file.

    Args:
        rel_path: Path relative to repository root.

    Returns:
        True for ``tests/test_*.py``, ``tests/conftest.py``, or
        ``tests/__init__.py`` using lowercase snake_case.

    Raises:
        None.

    Time complexity:
        O(k), where k is the filename length.

    Space complexity:
        O(1).
    """
    if (
        len(rel_path.parts) < 2
        or rel_path.parts[0] != "tests"
        or rel_path.suffix != ".py"
    ):
        return False
    name = rel_path.name
    if name in {"conftest.py", "__init__.py"}:
        return True
    stem = rel_path.stem
    return (
        stem.startswith("test_")
        and stem == stem.lower()
        and " " not in stem
        and "-" not in stem
    )


def has_date_in_stem(stem: str) -> bool:
    """Detect date-like patterns such as ``2026-05-23`` or ``20260523`` in a stem.

    Args:
        stem: Filename without suffix.

    Returns:
        True if a date-like token is present in ``stem``.

    Raises:
        None.

    Time complexity:
        O(k), where k is the length of ``stem``.

    Space complexity:
        O(1).
    """
    return DATE_STEM_PATTERN.search(stem) is not None


def iter_workspace_files(root: Path) -> Iterator[Path]:
    """Yield workspace files while pruning ignored directories during traversal.

    Args:
        root: Repository or installed skill root directory.

    Returns:
        Iterator of file paths sorted deterministically by directory and name.

    Raises:
        None.

    Time complexity:
        O(F), visiting only non-ignored files and directories.

    Space complexity:
        O(D + W), where D is directory depth and W is max entries in one dir.
    """
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS)
        base = Path(dirpath)
        for filename in sorted(filenames):
            yield base / filename


def parse_frontmatter_fields(lines: list[str]) -> tuple[dict[str, str] | None, str]:
    """Parse exact YAML frontmatter key/value pairs from ``SKILL.md`` lines.

    Args:
        lines: Lines of ``SKILL.md``.

    Returns:
        Tuple of ``(fields_dict, error_message)``. ``fields_dict`` is ``None``
        when opening or closing ``---`` delimiters are missing.

    Raises:
        None.

    Time complexity:
        O(L), where L is frontmatter line count.

    Space complexity:
        O(L) for the parsed fields dictionary.
    """
    if not lines or lines[0].strip() != "---":
        return None, "SKILL.md: missing opening YAML frontmatter '---'"
    try:
        end_idx = lines.index("---", 1)
    except ValueError:
        return None, "SKILL.md: missing closing YAML frontmatter '---'"

    fields: dict[str, str] = {}
    for line in lines[1:end_idx]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, _, value = stripped.partition(":")
        fields[key.strip()] = value.strip().strip("\"'")
    return fields, ""


def check_skill_frontmatter(root: Path = ROOT) -> list[str]:
    """Validate required YAML frontmatter keys in ``SKILL.md``.

    Args:
        root: Repository root containing ``SKILL.md``.

    Returns:
        List of frontmatter errors; empty when valid.

    Raises:
        None.

    Time complexity:
        O(L), where L is the line count of ``SKILL.md``.

    Space complexity:
        O(M) for ``SKILL.md`` text.
    """
    skill_path = root / "SKILL.md"
    if not skill_path.is_file():
        return ["missing SKILL.md"]
    lines = skill_path.read_text(encoding="utf-8").splitlines()
    fields, parse_err = parse_frontmatter_fields(lines)
    if fields is None:
        return [parse_err]

    errors: list[str] = []
    if fields.get("name") != "the-polyglot-protocol":
        errors.append(
            "SKILL.md: frontmatter must set exact 'name: the-polyglot-protocol'"
        )
    if not fields.get("description"):
        errors.append("SKILL.md: frontmatter must set a non-empty 'description'")
    return errors


def run_language_validator(root: Path = ROOT) -> list[str]:
    """Execute ``scripts/validate-language-guidance.py`` for the given root.

    Args:
        root: Repository root containing ``scripts/validate-language-guidance.py``.

    Returns:
        Empty list on success, or a list containing the failure reason.

    Raises:
        None.

    Time complexity:
        O(N * M), delegated to ``validate-language-guidance.py``.

    Space complexity:
        O(O_out) to buffer subprocess output.
    """
    script = root / "scripts" / "validate-language-guidance.py"
    if not script.is_file():
        return [f"missing language guidance validator: {script.relative_to(root)}"]
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(script)],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    if result.returncode != 0:
        return ["language guidance validator failed"]
    return []


def run_packaged_language_validator(root: Path = ROOT) -> list[str]:
    """Validate language guidance inside a vendored ``the-polyglot-protocol/`` copy.

    Args:
        root: Workspace root to check for a vendored skill directory.

    Returns:
        Empty list when no packaged copy exists or validation succeeds;
        otherwise a list containing the failure message.

    Raises:
        None.

    Time complexity:
        O(N * M) when a packaged copy is present; O(1) otherwise.

    Space complexity:
        O(O_out) to capture subprocess output.
    """
    packaged_dir = root / "the-polyglot-protocol"
    if not packaged_dir.is_dir():
        return []
    packaged_script = packaged_dir / "scripts" / "validate-language-guidance.py"
    if not packaged_script.is_file():
        return ["packaged skill is missing scripts/validate-language-guidance.py"]

    result = subprocess.run(  # noqa: S603
        [sys.executable, str(packaged_script)],
        cwd=packaged_dir,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.stdout:
        print("--- packaged skill language guidance ---\n" + result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    if result.returncode != 0:
        return ["packaged skill language guidance validator failed"]
    return []


def check_skill_package_sync(root: Path = ROOT) -> list[str]:
    """Guard against missing or drifted scripts in a vendored skill copy.

    Args:
        root: Workspace root containing ``scripts/`` and an optional
            ``the-polyglot-protocol/`` vendored copy.

    Returns:
        List of sync errors; empty when no vendored copy exists or all
        validator scripts are present and byte-identical.

    Raises:
        None.

    Time complexity:
        O(B), where B is the combined byte size of the compared validator scripts.

    Space complexity:
        O(B) while comparing script contents.
    """
    errors: list[str] = []
    packaged_dir = root / "the-polyglot-protocol"
    if not packaged_dir.is_dir():
        return errors

    root_scripts = root / "scripts"
    pkg_scripts = packaged_dir / "scripts"
    if not pkg_scripts.is_dir():
        return ["packaged skill directory is missing scripts/"]

    for name in ("validate-workspace.py", "validate-language-guidance.py"):
        root_file = root_scripts / name
        pkg_file = pkg_scripts / name
        if not pkg_file.is_file():
            errors.append(f"packaged skill script is missing: {name}")
        elif root_file.is_file() and root_file.read_bytes() != pkg_file.read_bytes():
            errors.append(f"packaged skill script is out of sync with root: {name}")
    return errors


def _strip_fenced_code_blocks(lines: list[str]) -> list[tuple[int, str]]:
    """Yield non-code-fence Markdown lines with their 1-based line numbers.

    Args:
        lines: Raw lines from a Markdown document.

    Returns:
        List of ``(line_number, line_text)`` tuples outside fenced blocks.

    Raises:
        None.

    Time complexity:
        O(L), where L is the number of lines.

    Space complexity:
        O(L) for the filtered line list.
    """
    result: list[tuple[int, str]] = []
    in_fence = False
    for line_no, line in enumerate(lines, start=1):
        stripped = line.lstrip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if not in_fence:
            result.append((line_no, line))
    return result


def _check_markdown_links_in_line(
    path: Path,
    rel: Path,
    line_no: int,
    line: str,
    *,
    has_assets_dir: bool,
    has_evals_dir: bool,
) -> list[str]:
    """Validate relative Markdown ``[text](target)`` links on one line."""
    errors: list[str] = []
    for match in MARKDOWN_LINK_PATTERN.finditer(line):
        is_image = match.group(1) == "!"
        raw_target = match.group(2).strip("<>")
        if raw_target.startswith(EXTERNAL_PREFIXES):
            continue
        target_path_str = raw_target.split("#", 1)[0].split("?", 1)[0]
        if not target_path_str:
            continue
        if is_image and not has_assets_dir and target_path_str.startswith("assets/"):
            continue
        if not has_evals_dir and "evals/" in target_path_str:
            continue
        if not (path.parent / target_path_str).resolve().exists():
            errors.append(f"broken markdown link: {rel}:{line_no} -> {raw_target}")
    return errors


LEAN_EXCLUDED_SCRIPTS: frozenset[str] = frozenset(
    {
        "scripts/analyze-results.py",
        "scripts/claude-trial-agent.py",
        "scripts/grade-eval.py",
        "scripts/run-ab-suite.py",
        "scripts/run-eval.py",
        "scripts/run-trial.py",
    }
)


def _check_backtick_paths_in_line(
    rel: Path,
    line_no: int,
    line: str,
    *,
    root: Path,
    has_evals_dir: bool,
) -> list[str]:
    """Validate backticked repository paths on one line."""
    errors: list[str] = []
    for bt_match in BACKTICK_REPO_PATH_PATTERN.finditer(line):
        candidate = bt_match.group(1)
        if not has_evals_dir and (
            candidate.startswith("evals/") or candidate in LEAN_EXCLUDED_SCRIPTS
        ):
            continue
        if not (root / candidate).exists():
            errors.append(f"broken backtick repo path: {rel}:{line_no} -> {candidate}")
    return errors


def check_markdown_links(root: Path = ROOT) -> list[str]:
    """Verify relative Markdown links and backticked repo paths resolve cleanly.

    Args:
        root: Repository or installed skill root directory.

    Returns:
        List of broken-link and broken-path error messages.

    Raises:
        None.

    Time complexity:
        O(F * L), where F is Markdown file count and L is average line count.

    Space complexity:
        O(L + E), where E is error count.
    """
    errors: list[str] = []
    has_assets_dir = (root / "assets").is_dir()
    has_evals_dir = (root / "evals").is_dir()

    for path in iter_workspace_files(root):
        if path.suffix != ".md" or not path.is_file():
            continue
        rel = path.relative_to(root)
        if is_ignored_rel_path(rel) or is_eval_fixture_file(rel):
            continue
        is_historical_log = rel.parts[:2] == ("docs", "workflow") and rel.name not in {
            "dev-workflow.md",
            "small-model-execution-loop.md",
        }
        lines = path.read_text(encoding="utf-8").splitlines()
        for line_no, line in _strip_fenced_code_blocks(lines):
            errors.extend(
                _check_markdown_links_in_line(
                    path,
                    rel,
                    line_no,
                    line,
                    has_assets_dir=has_assets_dir,
                    has_evals_dir=has_evals_dir,
                )
            )
            if not is_historical_log:
                errors.extend(
                    _check_backtick_paths_in_line(
                        rel,
                        line_no,
                        line,
                        root=root,
                        has_evals_dir=has_evals_dir,
                    )
                )
    return errors


def _validate_single_file(path: Path, root: Path) -> list[str]:
    """Validate naming and Markdown heading rules for one workspace file.

    Args:
        path: Absolute file path to validate.
        root: Repository root used for relative error reporting.

    Returns:
        List of errors for this file.

    Raises:
        None.

    Time complexity:
        O(M) for Markdown files and O(k) otherwise.

    Space complexity:
        O(M) for Markdown file text.
    """
    errors: list[str] = []
    rel = path.relative_to(root)
    is_allowed_test = is_allowed_python_test_file(rel)

    if any(char.isupper() for char in path.name) and path.name not in ALLOWED_UPPERCASE:
        errors.append(f"uppercase filename is not allowed: {rel}")

    if has_date_in_stem(path.stem):
        errors.append(f"date-like filename is not allowed: {rel}")

    if (
        not is_kebab_case(path)
        and path.name not in ALLOWED_UPPERCASE
        and not is_allowed_test
    ):
        errors.append(f"filename is not kebab-case: {rel}")

    if path.suffix == ".md":
        text = path.read_text(encoding="utf-8")
        if not any(line.startswith("#") for line in text.splitlines()):
            errors.append(f"markdown file has no heading: {rel}")

    return errors


def check_files(root: Path = ROOT) -> list[str]:
    """Check required workspace files, frontmatter, and filename/heading rules.

    Args:
        root: Repository root directory to scan.

    Returns:
        List of file-level validation errors.

    Raises:
        None.

    Time complexity:
        O(F * M), where F is scanned file count and M is average Markdown size.

    Space complexity:
        O(F + E) for traversal and errors.
    """
    errors: list[str] = []
    for rel_req in REQUIRED_WORKSPACE_FILES:
        if not (root / rel_req).is_file():
            errors.append(f"missing required workspace file: {rel_req}")

    errors.extend(check_skill_frontmatter(root))

    for path in iter_workspace_files(root):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if is_ignored_rel_path(rel) or is_eval_fixture_file(rel):
            continue
        if path.suffix not in {".md", ".py", ".sh"}:
            continue
        errors.extend(_validate_single_file(path, root))

    return errors


def main() -> int:
    """CLI entry point for workspace validation.

    Args:
        None.

    Returns:
        Process exit code: ``0`` on PASS, ``1`` on FAIL.

    Raises:
        None.

    Time complexity:
        O(F * M) across all workspace validation checks.

    Space complexity:
        O(F + E) for file scanning and error collection.
    """
    errors = run_language_validator(ROOT)
    errors.extend(run_packaged_language_validator(ROOT))
    errors.extend(check_files(ROOT))
    errors.extend(check_markdown_links(ROOT))
    errors.extend(check_skill_package_sync(ROOT))

    if errors:
        print("workspace validation: FAIL")
        for error in errors:
            print(f"- {error}")
        return 1

    print("workspace validation: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
