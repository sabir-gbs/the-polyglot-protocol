"""Portable installer CLI for The Polyglot Protocol skill.

Copies a clean, self-contained installation of The Polyglot Protocol into a
coding agent's skill directory or a custom target path with path-safety guards,
refusal to wipe unrelated directories under ``--force``, atomic staged swaps,
and ``--dry-run`` preview support.
"""

from __future__ import annotations

import argparse
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALLER_VERSION = "1.4.0"

DEFAULT_TARGETS: dict[str, Path] = {
    "codex": Path.home() / ".agents" / "skills" / "the-polyglot-protocol",
    "claude-code": Path.home() / ".claude" / "skills" / "the-polyglot-protocol",
    "opencode": (
        Path.home() / ".config" / "opencode" / "skills" / "the-polyglot-protocol"
    ),
    "gemini-cli": Path.home() / ".gemini" / "skills" / "the-polyglot-protocol",
    "cursor": Path.home() / ".cursor" / "skills" / "the-polyglot-protocol",
    "copilot": Path.home() / ".copilot" / "skills" / "the-polyglot-protocol",
}

ALWAYS_EXCLUDED_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".superpowers",
        # Local agent settings and machine state never belong in an install.
        ".claude",
        ".codex",
        ".opencode",
        ".idea",
        ".vscode",
        "node_modules",
        ".DS_Store",
        "Thumbs.db",
        # Secrets, as ``.dockerignore`` leaves them out.
        ".aws",
        ".netrc",
        ".npmrc",
        "credentials.json",
        ".credentials.json",
    }
)

# Secrets and local environment files (``.env``, ``.env.local``, ...).
ALWAYS_EXCLUDED_PREFIXES: tuple[str, ...] = (".env",)
ALWAYS_EXCLUDED_SUFFIXES: tuple[str, ...] = (
    ".log", ".tmp", ".bak", ".pyc",
    ".env", ".pem", ".key",
)  # fmt: skip

DEV_ONLY_TOP_LEVEL: frozenset[str] = frozenset(
    {
        ".dockerignore",
        ".github",
        ".gitignore",
        "assets",
        # Release history cites workflow logs that a lean install drops.
        "changelog.md",
        "evals",
        "pyproject.toml",
        "requirements-dev.txt",
        "tests",
    }
)

DEV_ONLY_SCRIPTS: frozenset[str] = frozenset(
    {
        "analyze-results.py",
        "blind-pair.py",
        "build-uplift-report.py",
        "claude-trial-agent.py",
        "grade-eval.py",
        "jail.py",
        "measure-submission.py",
        "review-pairs.py",
        "run-ab-suite.py",
        "run-eval.py",
        "run-trial.py",
        "uplift-paths.py",
        "uplift-spend.py",
    }
)

# Profiles that drive dev-only scripts.
DEV_ONLY_PROFILES: frozenset[str] = frozenset({"uplift-benchmark.md"})

KEEP_WORKFLOW_FILES: frozenset[str] = frozenset(
    {
        "artifact-group-audit-workflow.md",
        "dev-workflow.md",
        "edge-case-protocol.md",
        "role-resolution.md",
        "small-model-execution-loop.md",
    }
)


def parse_skill_frontmatter(skill_md: Path) -> dict[str, str]:
    """Parse top-level ``key: value`` fields from ``SKILL.md`` YAML frontmatter.

    Args:
        skill_md: Path to a ``SKILL.md`` file.

    Returns:
        Dictionary of frontmatter string fields, or empty dict if malformed.

    Raises:
        None.

    Time complexity:
        O(L), where L is the frontmatter line count.

    Space complexity:
        O(L) for the parsed fields dictionary.
    """
    lines = skill_md.read_text(encoding="utf-8", errors="replace").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    try:
        end_idx = lines.index("---", 1)
    except ValueError:
        return {}

    fields: dict[str, str] = {}
    for line in lines[1:end_idx]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, _, value = stripped.partition(":")
        fields[key.strip()] = value.strip().strip("\"'")
    return fields


def is_safe_existing_target(target: Path) -> bool:
    """Return True if an existing ``target`` is safe to replace under ``--force``.

    A directory is considered safe only when it is empty or already contains a
    ``SKILL.md`` whose YAML frontmatter declares exact
    ``name: the-polyglot-protocol`` and has no ``.git`` entry. Installs never
    contain ``.git``, so a directory with one is a working clone (possibly
    with uncommitted work) and is never replaced.

    Args:
        target: Existing directory path candidate.

    Returns:
        True when safe to replace, False otherwise.

    Raises:
        None.

    Time complexity:
        O(1) directory check plus O(M) reading ``SKILL.md`` if present.

    Space complexity:
        O(M) for ``SKILL.md`` text.
    """
    if not target.is_dir() or target.is_symlink():
        return False
    if not any(target.iterdir()):
        return True
    if (target / ".git").exists() or (target / ".git").is_symlink():
        return False
    skill_md = target / "SKILL.md"
    if not skill_md.is_file():
        return False
    fields = parse_skill_frontmatter(skill_md)
    return fields.get("name") == "the-polyglot-protocol"


def validate_target_path(source: Path, target: Path) -> None:
    """Ensure the installation target does not overlap with the source directory.

    Args:
        source: Resolved source repository directory.
        target: Candidate installation directory.

    Returns:
        None.

    Raises:
        SystemExit: If ``target`` equals ``source``, lies inside ``source``, or
            is a parent directory of ``source``.

    Time complexity:
        O(D), where D is the path depth of ``source`` and ``target``.

    Space complexity:
        O(D) for resolved path objects.
    """
    resolved_source = source.resolve()
    resolved_target = target.expanduser().resolve()

    if resolved_target == resolved_source:
        msg = f"error: target cannot be the source directory: {resolved_target}"
        raise SystemExit(msg)
    if resolved_source in resolved_target.parents:
        msg = f"error: target cannot be inside the source directory: {resolved_target}"
        raise SystemExit(msg)
    if resolved_target in resolved_source.parents:
        msg = (
            "error: target cannot be a parent of the source directory: "
            f"{resolved_target}"
        )
        raise SystemExit(msg)


def build_ignore_filter(
    source: Path,
    *,
    include_dev: bool = False,
) -> Callable[[str, list[str]], set[str]]:
    """Create a ``shutil.copytree`` ignore callback for skill packaging.

    Args:
        source: Source repository root being copied.
        include_dev: When True, include dev-only files and historical logs.

    Returns:
        A callable matching ``shutil.copytree``'s ``ignore(directory, names)``
        protocol.

    Raises:
        None.

    Time complexity:
        O(N) per visited directory, where N is directory entry count.

    Space complexity:
        O(N) for the ignored entry set.
    """
    resolved_source = source.resolve()
    workflow_dir = (resolved_source / "docs" / "workflow").resolve()
    scripts_dir = (resolved_source / "scripts").resolve()
    profiles_dir = (resolved_source / "profiles").resolve()

    def _ignore(directory: str, names: list[str]) -> set[str]:
        current = Path(directory).resolve()
        ignored = {
            name
            for name in names
            if name in ALWAYS_EXCLUDED_NAMES
            or name.startswith(ALWAYS_EXCLUDED_PREFIXES)
            or name.endswith(ALWAYS_EXCLUDED_SUFFIXES)
            # A link would copy in whatever it points at on this machine.
            or (current / name).is_symlink()
        }
        # Finished plans and audit logs are history, not guidance.
        if current == workflow_dir:
            ignored.update(name for name in names if name == "archive")
        if include_dev:
            return ignored
        if current == resolved_source:
            ignored.update(name for name in names if name in DEV_ONLY_TOP_LEVEL)
        elif current == workflow_dir:
            ignored.update(name for name in names if name not in KEEP_WORKFLOW_FILES)
        elif current == scripts_dir:
            ignored.update(name for name in names if name in DEV_ONLY_SCRIPTS)
        elif current == profiles_dir:
            ignored.update(name for name in names if name in DEV_ONLY_PROFILES)
        return ignored

    return _ignore


def _staged_swap_copy(
    source: Path,
    target: Path,
    ignore_fn: Callable[[str, list[str]], set[str]],
) -> None:
    """Copy into a sibling staging directory and atomically swap into ``target``."""
    target.parent.mkdir(parents=True, exist_ok=True)
    staging_parent = Path(
        tempfile.mkdtemp(prefix=".polyglot-stage-", dir=target.parent)
    )
    staged_copy = staging_parent / "payload"
    backup_path = staging_parent / "backup"
    moved_existing = False
    preserve_backup = False
    try:
        shutil.copytree(source, staged_copy, ignore=ignore_fn)
        if not (staged_copy / "SKILL.md").is_file():
            msg = "error: staged installation missing SKILL.md; aborting"
            raise SystemExit(msg)
        if target.exists():
            target.rename(backup_path)
            moved_existing = True
        staged_copy.rename(target)
        if not (target / "SKILL.md").is_file():
            msg = "error: installed target failed verification; rolling back"
            raise RuntimeError(msg)
    except BaseException:
        if moved_existing and backup_path.exists() and not target.exists():
            try:
                backup_path.rename(target)
            except OSError:
                preserve_backup = True
        elif moved_existing and backup_path.exists():
            preserve_backup = True
        raise
    finally:
        if staging_parent.exists() and not preserve_backup:
            shutil.rmtree(staging_parent, ignore_errors=True)


def copy_project(
    target: Path,
    *,
    force: bool,
    dry_run: bool = False,
    include_dev: bool = False,
    source: Path = ROOT,
) -> None:
    """Install The Polyglot Protocol into ``target`` via staged atomic replacement.

    Args:
        target: Destination directory for the installed skill.
        force: Replace an existing empty or previously installed skill target.
        dry_run: Preview planned actions without modifying the filesystem.
        include_dev: Include dev-only files (tests, CI, evals, assets, logs).
        source: Source repository root directory.

    Returns:
        None.

    Raises:
        SystemExit: If ``target`` overlaps ``source``, exists without
            ``force=True``, or is a non-empty unrelated directory.

    Time complexity:
        O(F + B), where F is copied file count and B is total byte size.

    Space complexity:
        O(B) in a sibling staging directory during swap.
    """
    validate_target_path(source, target)

    if target.exists():
        if not force:
            msg = f"target already exists: {target}\nrerun with --force to replace it"
            raise SystemExit(msg)
        if not is_safe_existing_target(target):
            msg = (
                f"error: refusing to delete unrelated non-empty directory: {target}\n"
                "target must be empty or contain an existing "
                "the-polyglot-protocol SKILL.md install (a git clone is never "
                "replaced)"
            )
            raise SystemExit(msg)
        if dry_run:
            print(f"[dry-run] would replace existing target: {target}")

    if dry_run:
        mode = "full" if include_dev else "lean skill"
        print(f"[dry-run] would copy ({mode}) {source} -> {target}")
        return

    ignore_fn = build_ignore_filter(source, include_dev=include_dev)
    _staged_swap_copy(source, target, ignore_fn)


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for ``install-skill.py``.

    Args:
        None.

    Returns:
        Configured ``argparse.ArgumentParser`` instance.

    Raises:
        None.

    Time complexity:
        O(1).

    Space complexity:
        O(1).
    """
    parser = argparse.ArgumentParser(description="Install The Polyglot Protocol skill.")
    parser.add_argument(
        "--agent",
        choices=sorted(DEFAULT_TARGETS),
        default="codex",
        help="coding agent skill location to install into",
    )
    parser.add_argument(
        "--target",
        type=Path,
        help="custom target directory; overrides --agent default",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace an existing empty or polyglot-protocol skill directory",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="preview installation actions without modifying files",
    )
    parser.add_argument(
        "--include-dev",
        action="store_true",
        help="also copy repo-only dev files (tests, CI, evals, assets, logs)",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"install-skill {INSTALLER_VERSION}",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for installing The Polyglot Protocol skill.

    Args:
        argv: Optional argument list; defaults to ``sys.argv[1:]`` when None.

    Returns:
        Process exit code ``0`` on success.

    Raises:
        SystemExit: On invalid arguments, unsafe paths, or existing target
            without ``--force``.

    Time complexity:
        O(F + B) during copy, or O(1) for ``--dry-run`` / ``--version``.

    Space complexity:
        O(B) during staged copy.
    """
    parser = build_parser()
    args = parser.parse_args(argv)

    target = (
        args.target.expanduser()
        if args.target is not None
        else DEFAULT_TARGETS[args.agent]
    )
    copy_project(
        target,
        force=args.force,
        dry_run=args.dry_run,
        include_dev=args.include_dev,
    )

    if args.dry_run:
        return 0

    if args.target is not None:
        print(f"installed The Polyglot Protocol to: {target}")
    else:
        print(f"installed The Polyglot Protocol for {args.agent}: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
