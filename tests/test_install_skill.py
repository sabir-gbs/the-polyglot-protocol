"""Tests for ``scripts/install-skill.py``."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT, load_script

installer = load_script("install-skill.py")


def test_validate_target_path_rejects_overlapping_paths(tmp_path: Path) -> None:
    source = tmp_path / "repo"
    source.mkdir()

    with pytest.raises(SystemExit, match="cannot be the source directory"):
        installer.validate_target_path(source, source)

    with pytest.raises(SystemExit, match="cannot be inside the source directory"):
        installer.validate_target_path(source, source / "nested")

    with pytest.raises(SystemExit, match="cannot be a parent of the source directory"):
        installer.validate_target_path(source, tmp_path)


def test_dry_run_does_not_create_or_delete_target(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "installed-skill"
    exit_code: int = installer.main(["--target", str(target), "--dry-run"])
    assert exit_code == 0
    assert not target.exists()
    out = capsys.readouterr().out
    assert "[dry-run]" in out


def test_existing_target_requires_force(tmp_path: Path) -> None:
    target = tmp_path / "existing-skill"
    target.mkdir()

    with pytest.raises(SystemExit, match="rerun with --force"):
        installer.copy_project(target, force=False, source=REPO_ROOT)


def test_custom_target_install_output_and_lean_contents(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "custom-skill"
    exit_code: int = installer.main(["--target", str(target), "--force"])
    assert exit_code == 0

    out = capsys.readouterr().out
    assert f"installed The Polyglot Protocol to: {target}" in out
    assert "for codex" not in out

    # Essential skill files are present
    assert (target / "SKILL.md").is_file()
    assert (target / "docs" / "workflow" / "dev-workflow.md").is_file()
    assert (target / "docs" / "workflow" / "small-model-execution-loop.md").is_file()
    assert (target / "docs" / "evals" / "small-model-benchmarks.md").is_file()
    assert (target / "docs" / "languages" / "nodejs.md").is_file()
    assert (target / "docs" / "languages" / "react.md").is_file()
    assert (target / "docs" / "languages" / "universal-guardrails.md").is_file()
    assert (target / "scripts" / "validate-workspace.py").is_file()

    # Dev-only clutter, eval harness scripts, and historical workflow logs are excluded
    assert not (target / ".git").exists()
    assert not (target / ".github").exists()
    assert not (target / "evals").exists()
    assert not (target / "tests").exists()
    assert not (target / "assets").exists()
    assert not (target / "pyproject.toml").exists()
    assert not (target / "requirements-dev.txt").exists()
    assert not (target / "scripts" / "run-eval.py").exists()
    assert not (target / "scripts" / "grade-eval.py").exists()
    assert not (target / "scripts" / "run-trial.py").exists()
    assert not (target / "scripts" / "run-ab-suite.py").exists()
    assert not (target / "scripts" / "analyze-results.py").exists()
    # Uplift benchmark scripts are eval tooling, not part of the lean skill.
    for dev_script in (
        "measure-submission.py",
        "blind-pair.py",
        "review-pairs.py",
        "build-uplift-report.py",
        "uplift-paths.py",
        "uplift-spend.py",
    ):
        assert not (target / "scripts" / dev_script).exists(), dev_script
    workflow_files = sorted(p.name for p in (target / "docs" / "workflow").iterdir())
    assert workflow_files == [
        "artifact-group-audit-workflow.md",
        "dev-workflow.md",
        "edge-case-protocol.md",
        "role-resolution.md",
        "small-model-execution-loop.md",
    ]
    assert not (target / "changelog.md").exists()

    # Installed lean skill still passes workspace validation standalone
    result = subprocess.run(
        [sys.executable, str(target / "scripts" / "validate-workspace.py")],
        cwd=target,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "workspace validation: PASS" in result.stdout
    assert "0 (lean install; evals/ omitted)" in result.stdout


def test_force_refuses_to_delete_unrelated_non_empty_directory(tmp_path: Path) -> None:
    unrelated = tmp_path / "my-documents"
    unrelated.mkdir()
    important = unrelated / "taxes.txt"
    important.write_text("keep me", encoding="utf-8")

    with pytest.raises(SystemExit, match="unrelated non-empty directory"):
        installer.copy_project(unrelated, force=True, source=REPO_ROOT)

    assert important.read_text(encoding="utf-8") == "keep me"


def test_force_rejects_fork_skill_frontmatter_prefix(tmp_path: Path) -> None:
    fork_dir = tmp_path / "fork-skill"
    fork_dir.mkdir()
    (fork_dir / "SKILL.md").write_text(
        "---\nname: the-polyglot-protocol-fork\ndescription: fork\n---\n# Fork\n",
        encoding="utf-8",
    )

    assert installer.is_safe_existing_target(fork_dir) is False
    with pytest.raises(SystemExit, match="unrelated non-empty directory"):
        installer.copy_project(fork_dir, force=True, source=REPO_ROOT)


def test_opencode_default_target_uses_config_dir() -> None:
    opencode_target = installer.DEFAULT_TARGETS["opencode"]
    assert opencode_target.parts[-4:] == (
        ".config",
        "opencode",
        "skills",
        "the-polyglot-protocol",
    )


def test_include_dev_copies_tests_evals_and_assets(tmp_path: Path) -> None:
    target = tmp_path / "full-skill"
    installer.copy_project(target, force=True, include_dev=True, source=REPO_ROOT)
    assert (target / "tests").is_dir()
    assert (target / "evals").is_dir()
    assert (target / "assets").is_dir()
    assert (target / "pyproject.toml").is_file()
    assert (target / "scripts" / "run-eval.py").is_file()
    assert (target / "scripts" / "grade-eval.py").is_file()
    assert (target / "scripts" / "run-trial.py").is_file()


@pytest.mark.parametrize(
    ("agent", "folder", "guidance"),
    [
        ("gemini-cli", ".gemini", "GEMINI.md"),
        ("cursor", ".cursor", "AGENTS.md"),
        ("copilot", ".copilot", "copilot-instructions.md"),
    ],
)
def test_agent_install_lands_in_the_folder_that_agent_reads(
    tmp_path: Path, agent: str, folder: str, guidance: str
) -> None:
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "install-skill.py"),
            "--agent",
            agent,
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "HOME": str(tmp_path)},
        check=False,
        timeout=120,
    )

    assert proc.returncode == 0, proc.stderr
    target = tmp_path / folder / "skills" / "the-polyglot-protocol"
    assert f"installed The Polyglot Protocol for {agent}: {target}" in proc.stdout
    assert (target / "SKILL.md").is_file()
    assert (target / "adapters" / agent / guidance).is_file()
    assert (target / "adapters" / agent / "readme.md").is_file()


@pytest.mark.parametrize("include_dev", [False, True])
def test_install_leaves_out_the_workflow_archive_and_still_validates(
    tmp_path: Path, include_dev: bool
) -> None:
    assert (REPO_ROOT / "docs" / "workflow" / "archive").is_dir()
    target = tmp_path / "the-polyglot-protocol"
    installer.copy_project(
        target, force=False, include_dev=include_dev, source=REPO_ROOT
    )

    assert not (target / "docs" / "workflow" / "archive").exists()
    proc = subprocess.run(
        [sys.executable, "-B", "scripts/validate-workspace.py"],
        cwd=target,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_install_copies_no_secrets_and_follows_no_links(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "id").write_text("host secret")
    docs = tmp_path / "source" / "docs"
    docs.mkdir(parents=True)
    (docs.parent / "SKILL.md").write_text("x")
    (docs / "guide.md").write_text("kept")
    for name in (
        "server.pem",
        "tls.key",
        "prod.env",
        ".env.local",
        ".npmrc",
        ".netrc",
        ".aws",
        "credentials.json",
        ".credentials.json",
    ):
        (docs / name).write_text("secret")
    (docs / "file-link.md").symlink_to(outside / "id")
    (docs / "folder-link").symlink_to(outside)
    (docs / "dead-link").symlink_to(tmp_path / "gone")

    target = tmp_path / "target"
    installer.copy_project(target, force=False, source=docs.parent)

    assert [path.name for path in (target / "docs").iterdir()] == ["guide.md"]
