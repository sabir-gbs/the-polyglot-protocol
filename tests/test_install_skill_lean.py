from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "install_skill", ROOT / "scripts" / "install-skill.py"
)
assert SPEC is not None and SPEC.loader is not None
INSTALL = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = INSTALL
SPEC.loader.exec_module(INSTALL)

NAME = "the-polyglot-protocol"
KEPT_WORKFLOW = [
    "artifact-group-audit-workflow.md",
    "dev-workflow.md",
    "edge-case-protocol.md",
    "role-resolution.md",
    "small-model-execution-loop.md",
]


@pytest.fixture
def tmp(tmp_path: Path) -> Path:
    return tmp_path.resolve()


def use_source(monkeypatch: pytest.MonkeyPatch, source: Path) -> None:
    # Point the installer at a small fake repo so a bug cannot touch the real one.
    monkeypatch.setattr(INSTALL, "ROOT", source)


def fake_source(base: Path) -> Path:
    source = base / NAME
    source.mkdir(parents=True)
    (source / "SKILL.md").write_text(f"name: {NAME}\n", encoding="utf-8")
    return source


def test_default_targets_use_the_paths_agents_load() -> None:
    targets = {
        agent: path.as_posix() for agent, path in INSTALL.DEFAULT_TARGETS.items()
    }
    assert targets["opencode"].endswith(f".config/opencode/skills/{NAME}")
    assert targets["codex"].endswith(f".agents/skills/{NAME}")


def test_copy_skips_tests_run_logs_and_env_files(
    tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp / "skills" / NAME
    INSTALL.copy_project(target, force=False)
    assert not (target / "tests").exists()
    assert not (target / ".superpowers").exists()
    workflow = sorted(path.name for path in (target / "docs" / "workflow").iterdir())
    assert workflow == KEPT_WORKFLOW

    source = fake_source(tmp / "fake")
    (source / ".env.test").write_text("secret", encoding="utf-8")
    (source / "docs").mkdir()
    (source / "docs" / ".env").write_text("secret", encoding="utf-8")
    use_source(monkeypatch, source)
    fake_target = tmp / "out" / NAME
    INSTALL.copy_project(fake_target, force=False)
    names = {path.name for path in fake_target.rglob("*")}
    assert not {name for name in names if name.startswith(".env")}
    assert "SKILL.md" in names


def test_force_refuses_a_directory_with_no_skill_file(
    tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_source(monkeypatch, fake_source(tmp / "src"))
    target = tmp / "skills" / NAME
    target.mkdir(parents=True)
    (target / "precious.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(SystemExit):
        INSTALL.copy_project(target, force=True)
    assert (target / "precious.txt").exists()


def test_force_refuses_wrong_name_the_source_and_its_parent(
    tmp: Path, monkeypatch: pytest.MonkeyPatch, subtests: pytest.Subtests
) -> None:
    outer = fake_source(tmp / "outer")
    source = fake_source(outer)
    use_source(monkeypatch, source)
    wrong_name = tmp / "skills" / "other"
    wrong_name.mkdir(parents=True)
    (wrong_name / "SKILL.md").write_text("x", encoding="utf-8")
    (wrong_name / "keep.txt").write_text("keep", encoding="utf-8")
    for target in (wrong_name, source, outer):
        with subtests.test(target=str(target)), pytest.raises(SystemExit):
            INSTALL.copy_project(target, force=True)
    assert (wrong_name / "keep.txt").exists()
    assert (source / "SKILL.md").exists()
    assert (outer / "SKILL.md").exists()


def test_installed_copy_validates_itself(tmp: Path) -> None:
    target = tmp / "skills" / NAME
    INSTALL.copy_project(target, force=False)
    # A copy that holds this test file would run it again and loop forever.
    assert not (target / "tests").exists()
    result = subprocess.run(
        [sys.executable, "-B", "scripts/validate-workspace.py"],
        cwd=target,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "workspace validation: PASS" in result.stdout


def test_dev_only_profiles_ship_only_in_a_full_install(tmp: Path) -> None:
    lean = tmp / "lean" / NAME
    full = tmp / "full" / NAME
    INSTALL.copy_project(lean, force=False)
    INSTALL.copy_project(full, force=False, include_dev=True)
    assert not (lean / "profiles" / "uplift-benchmark.md").exists()
    assert (lean / "profiles" / "default.md").is_file()
    assert (full / "profiles" / "uplift-benchmark.md").is_file()
