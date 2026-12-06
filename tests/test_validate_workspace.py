"""Tests for ``scripts/validate-workspace.py``."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import REPO_ROOT, load_script

vw = load_script("validate-workspace.py")


def _seed_minimal_workspace(base: Path) -> None:
    """Create minimal required workspace files and SKILL.md frontmatter."""
    for rel in vw.REQUIRED_WORKSPACE_FILES:
        target = base / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if rel == Path("SKILL.md"):
            target.write_text(
                "---\nname: the-polyglot-protocol\ndescription: test\n---\n# Skill\n",
                encoding="utf-8",
            )
        else:
            target.write_text("# Heading\n", encoding="utf-8")


@pytest.mark.parametrize(
    ("stem", "expected"),
    [
        ("notes-2026-05-23", True),
        ("20260523-audit", True),
        ("release-2025-12", True),
        ("oauth2-guide", False),
        ("http3-notes", False),
        ("python", False),
    ],
)
def test_has_date_in_stem(stem: str, expected: bool) -> None:
    assert vw.has_date_in_stem(stem) is expected


@pytest.mark.parametrize(
    ("rel_path", "expected"),
    [
        (Path("tests/test_install_skill.py"), True),
        (Path("tests/conftest.py"), True),
        (Path("tests/__init__.py"), True),
        (Path("tests/helper_mod.py"), False),
        (Path("tests/TestBad.py"), False),
        (Path("scripts/my_script.py"), False),
    ],
)
def test_is_allowed_python_test_file(rel_path: Path, expected: bool) -> None:
    assert vw.is_allowed_python_test_file(rel_path) is expected


def test_repo_files_and_links_pass() -> None:
    assert vw.check_files(REPO_ROOT) == []
    assert vw.check_markdown_links(REPO_ROOT) == []
    assert vw.check_skill_package_sync(REPO_ROOT) == []


def test_check_files_ignores_git_directory(tmp_path: Path) -> None:
    _seed_minimal_workspace(tmp_path)
    git_hook = tmp_path / ".git" / "hooks" / "pre_commit.sh"
    git_hook.parent.mkdir(parents=True, exist_ok=True)
    git_hook.write_text("#!/bin/sh\n", encoding="utf-8")
    assert vw.check_files(tmp_path) == []


def test_checkout_beneath_venv_ancestor_is_still_validated(tmp_path: Path) -> None:
    nested_root = tmp_path / ".venv" / "checkout"
    _seed_minimal_workspace(nested_root)
    (nested_root / "BadName.md").write_text("# Heading\n", encoding="utf-8")
    errors: list[str] = vw.check_files(nested_root)
    assert any("BadName.md" in err for err in errors)


def test_missing_skill_frontmatter_and_entrypoint_detected(tmp_path: Path) -> None:
    _seed_minimal_workspace(tmp_path)
    (tmp_path / "SKILL.md").write_text("# No frontmatter\n", encoding="utf-8")
    (tmp_path / "adapters/codex/AGENTS.md").unlink()
    errors: list[str] = vw.check_files(tmp_path)
    assert any("frontmatter" in err for err in errors)
    assert any("adapters/codex/AGENTS.md" in err for err in errors)


def test_exact_frontmatter_rejects_fork_name_and_empty_description(
    tmp_path: Path,
) -> None:
    _seed_minimal_workspace(tmp_path)
    (tmp_path / "SKILL.md").write_text(
        "---\nname: the-polyglot-protocol-fork\ndescription:\n---\n# Skill\n",
        encoding="utf-8",
    )
    errors: list[str] = vw.check_skill_frontmatter(tmp_path)
    assert any("exact 'name: the-polyglot-protocol'" in err for err in errors)
    assert any("non-empty 'description'" in err for err in errors)


def test_check_files_flags_bad_names_and_missing_heading(tmp_path: Path) -> None:
    _seed_minimal_workspace(tmp_path)
    (tmp_path / "BadName.md").write_text("# Heading\n", encoding="utf-8")
    (tmp_path / "notes-2026-05-23.md").write_text("# Heading\n", encoding="utf-8")
    (tmp_path / "no-heading.md").write_text("plain text only\n", encoding="utf-8")

    errors: list[str] = vw.check_files(tmp_path)
    assert any("uppercase filename" in err for err in errors)
    assert any("date-like filename" in err for err in errors)
    assert any("markdown file has no heading" in err for err in errors)


def test_check_markdown_links_and_backtick_paths(tmp_path: Path) -> None:
    (tmp_path / "existing.md").write_text("# Existing\n", encoding="utf-8")
    doc = tmp_path / "doc.md"
    doc.write_text(
        "# Doc\n\n"
        "[Good](existing.md)\n"
        "[External](https://example.com/path)\n"
        "[Anchor](#section)\n"
        "```md\n"
        "[IgnoredInFence](does-not-exist.md)\n"
        "```\n"
        "[Broken](missing-target.md)\n"
        "See `docs/nonexistent-guide.md`.\n",
        encoding="utf-8",
    )

    errors: list[str] = vw.check_markdown_links(tmp_path)
    assert any("missing-target.md" in err for err in errors)
    assert any("docs/nonexistent-guide.md" in err for err in errors)


def test_check_skill_package_sync_detects_missing_dir_missing_file_and_drift(
    tmp_path: Path,
) -> None:
    root_scripts = tmp_path / "scripts"
    root_scripts.mkdir(parents=True)
    (root_scripts / "validate-workspace.py").write_text("v1", encoding="utf-8")
    (root_scripts / "validate-language-guidance.py").write_text("v1", encoding="utf-8")

    # Vendored dir exists without scripts/
    (tmp_path / "the-polyglot-protocol").mkdir()
    missing_dir_errors: list[str] = vw.check_skill_package_sync(tmp_path)
    assert any("missing scripts/" in err for err in missing_dir_errors)

    pkg_scripts = tmp_path / "the-polyglot-protocol" / "scripts"
    pkg_scripts.mkdir(parents=True)
    (pkg_scripts / "validate-workspace.py").write_text("v2", encoding="utf-8")

    errors: list[str] = vw.check_skill_package_sync(tmp_path)
    assert any(
        "out of sync" in err and "validate-workspace.py" in err for err in errors
    )
    assert any(
        "missing" in err and "validate-language-guidance.py" in err for err in errors
    )


def test_agent_worktrees_under_dot_claude_are_ignored(tmp_path: Path) -> None:
    _seed_minimal_workspace(tmp_path)
    nested = tmp_path / ".claude" / "worktrees" / "wt" / "docs"
    nested.mkdir(parents=True)
    (nested / "notes.md").write_text("# Notes\n\nSee `scripts/missing.py`.\n")
    assert not any(".claude" in err for err in vw.check_markdown_links(tmp_path))


def test_benchmark_run_artifacts_are_ignored(tmp_path: Path) -> None:
    _seed_minimal_workspace(tmp_path)
    for sub in ("workspaces", "blind", "reviews"):
        bad = tmp_path / "evals" / "results" / "run-1" / sub / "x:seed-0"
        bad.mkdir(parents=True)
        (bad / "GATES.md").write_text("no heading\n")
    kept = tmp_path / "evals" / "results" / "run-1" / "Notes.md"
    kept.write_text("# Notes\n")
    files = [p.relative_to(tmp_path) for p in vw.iter_workspace_files(tmp_path)]
    assert not any(vw.is_run_artifact_parts(p.parts) for p in files)
    assert Path("evals/results/run-1/Notes.md") in files
    assert vw.is_ignored_rel_path(Path("evals/results/run-1/blind/A/x.py"))
    assert not vw.is_ignored_rel_path(Path("evals/tasks/workspaces/x.py"))
