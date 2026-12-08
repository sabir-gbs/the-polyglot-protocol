"""Workspace validation script for The Polyglot Protocol.

Enforces required entrypoints, ``SKILL.md`` YAML frontmatter, kebab-case
naming (preserving native language conventions inside ``tests/`` and
``evals/tasks/*`` fixtures), Markdown headings, internal Markdown links,
backticked repository paths, language guidance contracts, model profiles,
the artifact-group audit gate references, model-neutral core docs, and
vendored skill package sync per ``docs/languages/python/python.md``.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_UPPERCASE: frozenset[str] = frozenset(
    {"AGENTS.md", "CLAUDE.md", "GEMINI.md", "SKILL.md"}
)
IGNORED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        # Agent state and agent worktrees, which hold other checkouts.
        ".claude",
        ".superpowers",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
    }
)
# Builder workspaces and blinded review copies kept by benchmark runs under
# ``evals/results/<run>/``. They hold model-written code, not repo content.
RUN_ARTIFACT_DIRS: frozenset[str] = frozenset({"workspaces", "blind", "reviews"})
REQUIRED_WORKSPACE_FILES: tuple[Path, ...] = (
    Path("SKILL.md"),
    Path("AGENTS.md"),
    Path("adapters/codex/AGENTS.md"),
    Path("adapters/codex/readme.md"),
    Path("adapters/claude-code/CLAUDE.md"),
    Path("adapters/claude-code/readme.md"),
    Path("adapters/opencode/AGENTS.md"),
    Path("adapters/opencode/readme.md"),
    Path("adapters/gemini-cli/GEMINI.md"),
    Path("adapters/gemini-cli/readme.md"),
    Path("adapters/cursor/AGENTS.md"),
    Path("adapters/cursor/readme.md"),
    Path("adapters/copilot/copilot-instructions.md"),
    Path("adapters/copilot/readme.md"),
)
EVAL_FIXTURE_SUBDIRS: frozenset[str] = frozenset(
    {"scaffold", "hidden-tests", "reference", "faulty", "bench"}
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
    parts = rel_path.parts
    if any(part in IGNORED_DIRS for part in parts):
        return True
    return is_run_artifact_parts(parts)


def is_run_artifact_parts(parts: tuple[str, ...]) -> bool:
    """Return True for paths inside ``evals/results/<run>/<artifact dir>/``.

    Args:
        parts: Path components relative to the repository root.

    Returns:
        True when the path is a benchmark run's workspace, blind or review copy.

    Raises:
        None.

    Time complexity:
        O(1).

    Space complexity:
        O(1).
    """
    return (
        len(parts) >= 4
        and parts[0] == "evals"
        and parts[1] == "results"
        and parts[3] in RUN_ARTIFACT_DIRS
    )


def is_eval_fixture_file(rel_path: Path) -> bool:
    """Return True for target-language files inside ``evals/tasks/<id>/<fixture>/``.

    Args:
        rel_path: Path relative to repository root.

    Returns:
        True when the path lives under an eval scaffold/hidden-tests/reference/faulty/
        bench directory where target-language naming conventions apply.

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
        base = Path(dirpath)
        rel_parts = base.relative_to(root).parts
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in IGNORED_DIRS and not is_run_artifact_parts((*rel_parts, d))
        )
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
    has_archive_dir: bool,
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
        if not has_archive_dir and ARCHIVE_PART in target_path_str:
            continue
        if not (path.parent / target_path_str).resolve().exists():
            errors.append(f"broken markdown link: {rel}:{line_no} -> {raw_target}")
    return errors


# Both lists mirror install-skill.py (DEV_ONLY_SCRIPTS, KEEP_WORKFLOW_FILES);
# tests/test_validate_workspace.py fails when they drift.
LEAN_EXCLUDED_SCRIPTS: frozenset[str] = frozenset(
    {
        "scripts/analyze-results.py",
        "scripts/blind-pair.py",
        "scripts/build-uplift-report.py",
        "scripts/claude-trial-agent.py",
        "scripts/grade-eval.py",
        "scripts/jail.py",
        "scripts/measure-submission.py",
        "scripts/review-pairs.py",
        "scripts/run-ab-suite.py",
        "scripts/run-eval.py",
        "scripts/run-trial.py",
        "scripts/uplift-paths.py",
        "scripts/uplift-spend.py",
    }
)
# History an install leaves out, so references to it are checked only where the
# folder exists.
ARCHIVE_PART = "workflow/archive/"
# Workflow docs an install ships. The rest of docs/workflow/ is historical, so
# its backticked paths are not checked.
INSTALLED_WORKFLOW_DOCS: frozenset[str] = frozenset(
    {
        "artifact-group-audit-workflow.md",
        "dev-workflow.md",
        "edge-case-protocol.md",
        "role-resolution.md",
        "small-model-execution-loop.md",
    }
)


def _check_backtick_paths_in_line(
    rel: Path,
    line_no: int,
    line: str,
    *,
    root: Path,
    has_evals_dir: bool,
    has_archive_dir: bool,
) -> list[str]:
    """Validate backticked repository paths on one line."""
    errors: list[str] = []
    for bt_match in BACKTICK_REPO_PATH_PATTERN.finditer(line):
        candidate = bt_match.group(1)
        if not has_evals_dir and (
            candidate.startswith("evals/") or candidate in LEAN_EXCLUDED_SCRIPTS
        ):
            continue
        if not has_archive_dir and ARCHIVE_PART in candidate:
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
    has_archive_dir = (root / "docs" / "workflow" / "archive").is_dir()

    for path in iter_workspace_files(root):
        if path.suffix != ".md" or not path.is_file():
            continue
        rel = path.relative_to(root)
        if is_ignored_rel_path(rel) or is_eval_fixture_file(rel):
            continue
        is_historical_log = (
            rel.parts[:2] == ("docs", "workflow")
            and rel.name not in INSTALLED_WORKFLOW_DOCS
        )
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
                    has_archive_dir=has_archive_dir,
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
                        has_archive_dir=has_archive_dir,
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
        # Hidden folders such as .github or local agent state are not docs.
        if any(part.startswith(".") for part in rel.parts):
            continue
        if path.suffix not in {".md", ".py", ".sh"}:
            continue
        errors.extend(_validate_single_file(path, root))

    return errors


ROLES: tuple[str, ...] = ("orchestrator", "auditor_a", "auditor_b", "worker")
AUDITOR_ROLES: tuple[str, str] = ("auditor_a", "auditor_b")
LICENCE_POLICIES: tuple[str, ...] = ("any", "permissive", "commercial-ok")
PROFILE_KEYS: tuple[str, ...] = (
    "name",
    "harnesses",
    "constraints",
    "pins",
    "fallback",
    "verified_on",
    "sources",
)
CONSTRAINT_KEYS: tuple[str, ...] = (
    "allowed_providers",
    "max_cost_per_mtok",
    "licence_policy",
    "local_only",
)
PROFILE_STALE_DAYS = 30
# "Claude Code", "Gemini CLI" and `claude-code` name a harness, not a model.
MODEL_NAME_RE = re.compile(
    r"Sonnet|Opus|Haiku|Fable|Inkling|MiniMax|Llama|Mistral|Gemini(?![\s-]+CLI)|"
    r"Kimi|GLM|"
    r"DeepSeek|Qwen|MiMo|GPT[- ]|gpt-|Claude(?![\s-]+Code)|"
    r"claude-(?:fable|opus|sonnet|haiku|\d)"
)
MODEL_NEUTRAL_DOCS: tuple[str, ...] = (
    "docs/workflow/artifact-group-audit-workflow.md",
    "docs/workflow/dev-workflow.md",
    "docs/workflow/small-model-execution-loop.md",
    "docs/workflow/edge-case-protocol.md",
    "SKILL.md",
)
AUDIT_WORKFLOW_DOC = Path("docs/workflow/artifact-group-audit-workflow.md")
AUDIT_GATE_THRESHOLD = "`85`"


def check_audit_workflow_references(root: Path = ROOT) -> list[str]:
    """Check the artifact-group audit gate doc, scorer, links, and threshold.

    ``SKILL.md``, ``dev-workflow.md``, ``readme.md`` and ``docs/AGENTS.md``
    must link the doc. The doc, ``dev-workflow.md`` and ``SKILL.md`` must state
    the gate threshold. Files a lean install leaves out are skipped.

    Args:
        root: Repository or installed-skill root.

    Returns:
        Error strings (empty when every check passes).

    Raises:
        None.

    Time complexity:
        O(B), where B is the byte size of the checked files.

    Space complexity:
        O(B).
    """
    doc = root / AUDIT_WORKFLOW_DOC
    if not doc.is_file():
        return [f"missing workflow doc: {AUDIT_WORKFLOW_DOC.as_posix()}"]
    errors: list[str] = []
    if not (root / "scripts" / "score-audit-gate.py").is_file():
        errors.append("missing gate scorer: scripts/score-audit-gate.py")
    skill = root / "SKILL.md"
    dev_workflow = root / "docs" / "workflow" / "dev-workflow.md"
    referrers = (skill, dev_workflow, root / "readme.md", root / "docs" / "AGENTS.md")
    for path in referrers:
        rel = path.relative_to(root).as_posix()
        if not path.is_file():
            errors.append(f"missing guidance file: {rel}")
        elif AUDIT_WORKFLOW_DOC.name not in path.read_text(encoding="utf-8"):
            errors.append(f"{rel} does not reference {AUDIT_WORKFLOW_DOC.name}")
    for path in (doc, dev_workflow, skill):
        if path.is_file() and AUDIT_GATE_THRESHOLD not in path.read_text(
            encoding="utf-8"
        ):
            rel = path.relative_to(root).as_posix()
            errors.append(f"{rel} does not state gate threshold {AUDIT_GATE_THRESHOLD}")
    return errors


def extract_profile_json(text: str) -> object:
    """Return the parsed first fenced ``json`` block of a profile file.

    Raises:
        ValueError: If there is no block or it is not valid JSON.
    """
    match = re.search(r"```json\s*\n(.*?)\n```", text, re.DOTALL)
    if match is None:
        msg = "no ```json block found"
        raise ValueError(msg)
    try:
        parsed: object = json.loads(match.group(1))
    except json.JSONDecodeError as error:
        msg = f"invalid JSON: {error}"
        raise ValueError(msg) from error
    return parsed


def _is_name(value: object) -> bool:
    """Return True for a non-empty, non-blank string."""
    return isinstance(value, str) and bool(value.strip())


# A ``claude -p`` role runs read-only and isolated: an allowlist of read tools,
# no MCP servers, project settings only, no skills or slash commands, no saved
# session. ``--flag=value`` counts the same as ``--flag value``.
CLAUDE_REQUIRED_FLAGS: tuple[str, ...] = (
    "--tools",
    "--strict-mcp-config",
    "--setting-sources project",
    "--disable-slash-commands",
    "--no-session-persistence",
)
CLAUDE_FORBIDDEN_FLAGS: tuple[str, ...] = (
    "--disallowedTools",
    "--disallowed-tools",
    "--dangerously-skip-permissions",
    "--allow-dangerously-skip-permissions",
    "bypassPermissions",
    "--add-dir",
    "--mcp-config",
)
CLAUDE_READ_TOOLS: frozenset[str] = frozenset({"Read", "Glob", "Grep"})


def _claude_tools(words: list[str]) -> set[str]:
    """Return every tool name given to ``--tools``, however it is listed."""
    names: set[str] = set()
    listing = False
    for word in words:
        if word.startswith(("-", "<", ">", "|", ";", "&")):
            listing = word == "--tools"
        elif listing:
            names.update(word.strip("\"'").split(","))
    return names - {""}


def _check_claude_command(name: str, command: str) -> list[str]:
    """Return errors for a ``claude -p`` command that is not fully isolated."""
    words = command.replace("=", " ").split()
    programs = {word.strip("\"'(").rsplit("/", 1)[-1] for word in words}
    if "claude" not in programs or not {"-p", "--print"} & set(words):
        return []
    padded = f" {' '.join(words)} "
    errors = [
        f"harnesses.{name}: claude -p needs {flag}"
        for flag in CLAUDE_REQUIRED_FLAGS
        if f" {flag} " not in padded
    ]
    errors += [
        f"harnesses.{name}: claude -p must not use {flag}"
        for flag in CLAUDE_FORBIDDEN_FLAGS
        if flag in words
    ]
    extra = sorted(_claude_tools(words) - CLAUDE_READ_TOOLS)
    if extra:
        errors.append(
            f"harnesses.{name}: claude -p --tools may only list "
            f"{', '.join(sorted(CLAUDE_READ_TOOLS))}, not {', '.join(extra)}"
        )
    return errors


def _check_harnesses(harnesses: dict[str, object]) -> list[str]:
    """Check each harness has a command and a list of known roles."""
    errors: list[str] = []
    for name, entry in harnesses.items():
        if not isinstance(entry, dict):
            errors.append(f"harnesses.{name} must be a JSON object")
            continue
        command = entry.get("command")
        if not _is_name(command):
            errors.append(f"harnesses.{name} needs a non-empty string command")
        elif isinstance(command, str):
            errors.extend(_check_claude_command(name, command))
        roles = entry.get("roles")
        if not isinstance(roles, list) or not all(
            isinstance(role, str) and role in ROLES for role in roles
        ):
            errors.append(
                f"harnesses.{name} roles must be a list of names from {list(ROLES)}"
            )
    return errors


def _check_role_entry(
    where: str, role: str, entry: object, harnesses: object
) -> list[str]:
    """Check one ``pins`` or ``fallback`` entry against the declared harnesses."""
    if not isinstance(entry, dict):
        return [f"{where} needs harness and model"]
    errors = [
        f"{where} {field_name} must be a non-empty string"
        for field_name in ("harness", "model")
        if not _is_name(entry.get(field_name))
    ]
    harness = entry.get("harness")
    if not isinstance(harness, str) or not _is_name(harness):
        return errors
    if not isinstance(harnesses, dict):
        return errors
    if harness not in harnesses:
        errors.append(f"{where} uses undeclared harness {harness!r}")
        return errors
    declared = harnesses[harness]
    roles = declared.get("roles") if isinstance(declared, dict) else None
    if isinstance(roles, list) and role not in roles:
        errors.append(f"{where}: harness {harness!r} does not list role {role}")
    return errors


def _share_a_model(entries: list[object]) -> bool:
    """Return True when both auditor entries name the same model."""
    models = [entry.get("model") for entry in entries if isinstance(entry, dict)]
    return len(models) == 2 and _is_name(models[0]) and models[0] == models[1]


def _check_fallback(fallback: dict[str, object], harnesses: object) -> list[str]:
    """Check every role has a fallback and the two auditors use different models."""
    errors: list[str] = []
    for role in ROLES:
        errors.extend(
            _check_role_entry(f"fallback.{role}", role, fallback.get(role), harnesses)
        )
    if _share_a_model([fallback.get(role) for role in AUDITOR_ROLES]):
        errors.append(
            "fallback uses the same model for auditor_a and auditor_b; "
            "the gate needs two models"
        )
    return errors


def _check_pins(
    pins: dict[str, object], fallback: object, harnesses: object
) -> list[str]:
    """Check pinned roles, and the auditor models once pins override fallback."""
    errors: list[str] = []
    for role, entry in pins.items():
        if role not in ROLES:
            errors.append(f"pins.{role} is not a role; use one of {list(ROLES)}")
            continue
        errors.extend(_check_role_entry(f"pins.{role}", role, entry, harnesses))
    base = fallback if isinstance(fallback, dict) else {}
    resolved = [pins.get(role, base.get(role)) for role in AUDITOR_ROLES]
    if any(role in pins for role in AUDITOR_ROLES) and _share_a_model(resolved):
        errors.append(
            "pins and fallback resolve auditor_a and auditor_b to the same model; "
            "the gate needs two models"
        )
    return errors


def _is_price(value: object) -> bool:
    """Return True for a finite, non-negative number that is not a bool."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    return value >= 0 and value != float("inf")


def _check_constraints(constraints: dict[str, object]) -> list[str]:
    """Check the profile's constraints block keys and values."""
    errors = [
        f"missing constraints key: {key}"
        for key in CONSTRAINT_KEYS
        if key not in constraints
    ]
    if "allowed_providers" in constraints and not isinstance(
        constraints["allowed_providers"], list
    ):
        errors.append("constraints.allowed_providers must be a list")
    if constraints.get("licence_policy") not in LICENCE_POLICIES:
        errors.append(f"licence_policy must be one of {list(LICENCE_POLICIES)}")
    if "local_only" in constraints and not isinstance(constraints["local_only"], bool):
        errors.append("constraints.local_only must be true or false")
    cost = constraints.get("max_cost_per_mtok")
    if cost is not None and not _is_price(cost):
        errors.append(
            "constraints.max_cost_per_mtok must be null or a finite number >= 0"
        )
    return errors


def _check_verified_on(
    data: dict[str, object], today: date
) -> tuple[list[str], list[str]]:
    """Return ``(errors, warnings)`` for the profile's ``verified_on`` date."""
    verified = data.get("verified_on")
    if isinstance(verified, str):
        try:
            age = (today - date.fromisoformat(verified)).days
        except ValueError:
            return ["verified_on must be an ISO date (YYYY-MM-DD)"], []
        if age > PROFILE_STALE_DAYS:
            return [], [
                f"verified_on is {age} days old (over {PROFILE_STALE_DAYS} days); "
                "re-verify"
            ]
        return [], []
    if "verified_on" in data:
        return ["verified_on must be an ISO date (YYYY-MM-DD)"], []
    return [], []


def validate_profile(data: object, today: date) -> tuple[list[str], list[str]]:
    """Validate a parsed model profile and return ``(errors, warnings)``.

    Wrong-typed values are reported as errors; malformed input never raises.
    A ``verified_on`` date older than ``PROFILE_STALE_DAYS`` is a warning.

    Args:
        data: Parsed JSON from a profile's fenced ``json`` block.
        today: Date used for the staleness check.

    Returns:
        ``(errors, warnings)``.

    Raises:
        None.

    Time complexity:
        O(H + R), where H is harness count and R is role count.

    Space complexity:
        O(H + R).
    """
    if not isinstance(data, dict):
        return ["profile must be a JSON object"], []
    errors = [f"missing key: {key}" for key in PROFILE_KEYS if key not in data]
    for key in ("harnesses", "constraints", "pins", "fallback"):
        if key in data and not isinstance(data[key], dict):
            errors.append(f"{key} must be a JSON object")
    sources = data.get("sources")
    if "sources" in data and (
        not isinstance(sources, list) or not all(isinstance(s, str) for s in sources)
    ):
        errors.append("sources must be a list of strings")
    constraints = data.get("constraints")
    if isinstance(constraints, dict):
        errors.extend(_check_constraints(constraints))
    harnesses = data.get("harnesses")
    if isinstance(harnesses, dict):
        errors.extend(_check_harnesses(harnesses))
    fallback = data.get("fallback")
    if isinstance(fallback, dict):
        errors.extend(_check_fallback(fallback, harnesses))
    pins = data.get("pins")
    if isinstance(pins, dict):
        errors.extend(_check_pins(pins, fallback, harnesses))
    date_errors, warnings = _check_verified_on(data, today)
    errors.extend(date_errors)
    return errors, warnings


def check_profiles(root: Path = ROOT, today: date | None = None) -> list[str]:
    """Validate every ``profiles/*.md`` file; print staleness warnings.

    Args:
        root: Repository or installed-skill root.
        today: Date for the staleness check (defaults to today).

    Returns:
        Error strings (empty when every profile is valid).

    Raises:
        None.

    Time complexity:
        O(P * B), where P is profile count and B is profile byte size.

    Space complexity:
        O(B).
    """
    profile_dir = root / "profiles"
    if not profile_dir.is_dir():
        return ["missing directory: profiles/"]
    current = today if today is not None else date.today()
    errors: list[str] = []
    for path in sorted(profile_dir.glob("*.md")):
        rel = path.relative_to(root).as_posix()
        try:
            data = extract_profile_json(path.read_text(encoding="utf-8"))
        except ValueError as error:
            errors.append(f"{rel}: {error}")
            continue
        problems, warnings = validate_profile(data, current)
        errors.extend(f"{rel}: {problem}" for problem in problems)
        for warning in warnings:
            print(f"WARNING {rel}: {warning}")
    errors.extend(
        f"missing profile: profiles/{required}"
        for required in ("default.md", "template.md")
        if not (profile_dir / required).is_file()
    )
    return errors


def find_model_names(text: str) -> list[str]:
    """Return model-family tokens found in ``text``, in order of appearance."""
    return MODEL_NAME_RE.findall(text)


def check_core_docs_model_neutral(root: Path = ROOT) -> list[str]:
    """Core workflow docs must not name a model; names live in ``profiles/``."""
    errors: list[str] = []
    for name in MODEL_NEUTRAL_DOCS:
        path = root / name
        if not path.is_file():
            continue
        hits = find_model_names(path.read_text(encoding="utf-8"))
        if hits:
            errors.append(
                f"{name} names models {sorted(set(hits))}; move them to profiles/"
            )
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
    errors.extend(check_audit_workflow_references(ROOT))
    errors.extend(check_profiles(ROOT))
    errors.extend(check_core_docs_model_neutral(ROOT))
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
