"""Submitted code never runs unjailed unless the operator allows it."""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
TASK = "01-python-ledger-cli"
REFERENCE = ROOT / "evals" / "tasks" / TASK / "reference"
ALLOW = "POLYGLOT_ALLOW_UNJAILED"


def _load(script: str, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / script)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def bare_bin(tmp_path: Path) -> Path:
    """A ``PATH`` folder with a few tools and no ``bwrap``."""
    folder = tmp_path / "bin"
    folder.mkdir()
    for tool in ("sh", "git", "touch", "env"):
        found = shutil.which(tool)
        assert found is not None, tool
        (folder / tool).symlink_to(found)
    return folder


def _run(
    script: str, arguments: list[str], bare_bin: Path, **env: str
) -> subprocess.CompletedProcess[str]:
    home = bare_bin.parent / "home"
    home.mkdir(exist_ok=True)
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), *arguments],
        env={"PATH": str(bare_bin), "HOME": str(home), **env},
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def _assert_refused(result: subprocess.CompletedProcess[str]) -> None:
    assert result.returncode == 2, result.stderr[-2000:]
    assert ALLOW in result.stderr


@pytest.mark.parametrize(
    "arguments",
    [
        ["--task", TASK, "--submission", str(REFERENCE)],
        ["--verify-self"],
        ["--verify-bench"],
    ],
    ids=["one-submission", "verify-self", "verify-bench"],
)
def test_grader_refuses_without_a_jail(arguments: list[str], bare_bin: Path) -> None:
    result = _run("grade-eval.py", arguments, bare_bin)

    _assert_refused(result)
    assert result.stdout == ""


def test_grader_runs_unjailed_only_when_allowed(bare_bin: Path, tmp_path: Path) -> None:
    # The task's gate tools, which only a repo ``.venv`` would otherwise supply.
    python = bare_bin / "python3"
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
    python.chmod(0o755)
    for tool in ("ruff", "mypy", "pytest"):
        found = shutil.which(tool, path=str(Path(sys.executable).parent))
        found = found or shutil.which(tool)
        assert found is not None, tool
        (bare_bin / tool).symlink_to(found)
    out = tmp_path / "records.jsonl"
    result = _run(
        "grade-eval.py",
        [
            "--task",
            TASK,
            "--submission",
            str(REFERENCE),
            "--arm",
            "reference",
            "--out",
            str(out),
        ],
        bare_bin,
        **{ALLOW: "1"},
    )

    assert result.returncode == 0, result.stderr[-2000:]
    assert json.loads(out.read_text(encoding="utf-8"))["grading_jail"] is False
    assert "NOT jailed" in result.stderr


def test_measure_refuses_without_a_jail(bare_bin: Path, tmp_path: Path) -> None:
    out = tmp_path / "measurements.jsonl"
    result = _run(
        "measure-submission.py",
        [
            "--task",
            TASK,
            "--submission",
            str(REFERENCE),
            "--arm",
            "baseline",
            "--pair-id",
            "p",
            "--seed",
            "1",
            "--model-id",
            "m",
            "--out",
            str(out),
        ],
        bare_bin,
    )

    _assert_refused(result)
    assert not out.exists()


def _fake_builder(bare_bin: Path, tmp_path: Path) -> Path:
    """Add a ``docker`` that leaves a marker, standing in for a builder run."""
    marker = tmp_path / "builder-ran"
    docker = bare_bin / "docker"
    docker.write_text(f'#!/bin/sh\ntouch "{marker}"\n', encoding="utf-8")
    docker.chmod(0o755)
    return marker


@pytest.mark.parametrize("mode", ["docker", "cli-native"])
def test_trial_refuses_before_the_builder_runs(
    mode: str, bare_bin: Path, tmp_path: Path
) -> None:
    marker = _fake_builder(bare_bin, tmp_path)
    contained = (
        ["--docker-image", "x"] if mode == "docker" else ["--isolation", "cli-native"]
    )
    result = _run(
        "run-trial.py",
        [
            "--task",
            TASK,
            "--arm",
            "baseline",
            "--agent-cmd",
            f"touch {marker}",
            "--model-id",
            "m",
            "--provider",
            "p",
            *contained,
        ],
        bare_bin,
    )

    _assert_refused(result)
    assert not marker.exists()


def test_suite_with_docker_builders_still_needs_the_grading_jail(
    bare_bin: Path, tmp_path: Path
) -> None:
    marker = _fake_builder(bare_bin, tmp_path)
    out = tmp_path / "run" / "records.jsonl"
    result = _run(
        "run-ab-suite.py",
        [
            "--tasks",
            TASK,
            "--agent-cmd",
            "true",
            "--model-id",
            "m",
            "--provider",
            "p",
            "--docker-image",
            "x",
            "--out",
            str(out),
        ],
        bare_bin,
    )

    assert result.returncode != 0
    assert ALLOW in result.stderr
    assert not marker.exists()
    assert not out.exists()


def test_review_refuses_before_checking_stripped_copies(
    bare_bin: Path, tmp_path: Path
) -> None:
    (tmp_path / "records.jsonl").write_text("", encoding="utf-8")
    result = _run(
        "review-pairs.py",
        ["--run-dir", str(tmp_path), "--budget-usd", "1"],
        bare_bin,
    )

    _assert_refused(result)


def test_library_grading_runs_no_gate_without_a_jail(
    bare_bin: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    grader = _load("grade-eval.py", "grade_eval_jail_required")
    marker = tmp_path / "gate-ran"
    task = tmp_path / "task"
    (task / "scaffold").mkdir(parents=True)
    (task / "task.json").write_text(
        json.dumps({"id": "x", "gates": {"G1_build": {"command": f"touch {marker}"}}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("PATH", str(bare_bin))
    monkeypatch.delenv(ALLOW, raising=False)
    grader._jail.bwrap_path.cache_clear()

    with pytest.raises(ValueError, match=ALLOW):
        grader.grade_submission(task, tmp_path)
    with pytest.raises(ValueError, match=ALLOW):
        grader._jail.wrap(
            ["true"], root=ROOT, env={}, writable=[tmp_path], read_only=[]
        )
    assert not marker.exists()


def test_eval_image_declares_itself_the_boundary() -> None:
    dockerfile = (ROOT / "evals" / "environment" / "Dockerfile").read_text(
        encoding="utf-8"
    )

    assert f"{ALLOW}=1" in dockerfile
