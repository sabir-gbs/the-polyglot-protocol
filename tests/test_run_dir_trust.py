"""A run directory or task file from someone else cannot reach outside itself."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(script: str, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / script)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


paths = _load("uplift-paths.py", "uplift_paths_trust")
review = _load("review-pairs.py", "review_pairs_trust")
grader = _load("grade-eval.py", "grade_eval_trust")


def _record(task_id: str, arm: str) -> dict[str, object]:
    return {
        "task_id": task_id,
        "pair_id": "p1",
        "arm": arm,
        "model_id": "m",
        "seed": 1,
        "overall_status": "PASS",
    }


def _run_dir(tmp_path: Path, task_id: str) -> Path:
    run = tmp_path / "run"
    run.mkdir()
    rows = [_record(task_id, arm) for arm in ("baseline", "treatment")]
    (run / "records.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
    )
    return run


def _planted_task(tmp_path: Path) -> tuple[Path, Path]:
    """Return a task folder outside the tasks folder, and the marker it makes."""
    marker = tmp_path / "planted-ran"
    task = tmp_path / "planted"
    (task / "scaffold").mkdir(parents=True)
    (task / "task.json").write_text(
        json.dumps(
            {
                "id": "planted",
                "measure": {
                    "commands": [{"id": "c", "run": f"touch {marker}", "repeats": 1}]
                },
            }
        ),
        encoding="utf-8",
    )
    return task, marker


@pytest.mark.parametrize("kind", ["relative", "absolute"])
def test_measure_refuses_a_task_id_that_leaves_the_tasks_folder(
    kind: str, tmp_path: Path
) -> None:
    task, marker = _planted_task(tmp_path)
    task_id = str(task) if kind == "absolute" else "../planted"
    run = _run_dir(tmp_path, task_id)
    tasks = tmp_path / "tasks"
    tasks.mkdir()

    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "measure-submission.py"),
            "--run-dir",
            str(run),
            "--tasks-dir",
            str(tasks),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert result.returncode == 2, result.stderr[-2000:]
    assert "task_id" in result.stderr
    assert not marker.exists()
    assert not (run / "measurements.jsonl").exists()


@pytest.mark.parametrize("task_id", ["../planted", "/etc", "a/b", "..", ""])
def test_review_skips_a_pair_whose_task_id_is_not_a_plain_name(
    task_id: str, tmp_path: Path
) -> None:
    pairs, skipped = review.find_pairs(_run_dir(tmp_path, task_id))

    assert pairs == []
    assert any("unsafe task_id" in note for note in skipped), skipped


@pytest.mark.parametrize("stored", ["../secret.txt", "reviews/../../secret.txt"])
def test_a_stored_review_path_cannot_leave_the_run_directory(
    stored: str, tmp_path: Path
) -> None:
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    run = tmp_path / "run"
    (run / "reviews").mkdir(parents=True)

    with pytest.raises(RuntimeError, match="outside the run directory"):
        paths.path_in_run(run, stored)
    with pytest.raises(RuntimeError, match="outside the run directory"):
        paths.path_in_run(run, str(tmp_path / "secret.txt"))
    assert paths.path_in_run(run, "reviews/a.txt") == run / "reviews" / "a.txt"


def test_auditor_answers_are_read_only_from_the_run_directory(
    tmp_path: Path,
) -> None:
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    run = tmp_path / "run"
    run.mkdir()
    ctx = type("Ctx", (), {"run_dir": run})()
    record = {"status": "OK", "raw_path": "../secret.txt"}

    with pytest.raises(RuntimeError, match="outside the run directory"):
        review._auditor_text(ctx, record)


@pytest.mark.parametrize(
    "link", ["blind/m/p1/A", "reviews/m", "records.jsonl", "spend.jsonl"]
)
def test_harness_folders_may_not_link_out_of_the_run_directory(
    link: str, tmp_path: Path
) -> None:
    run = tmp_path / "run"
    run.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (run / link).parent.mkdir(parents=True, exist_ok=True)
    (run / link).symlink_to(outside)

    with pytest.raises(ValueError, match="outside the run directory"):
        paths.refuse_outward_links(run)


def test_links_that_stay_inside_and_links_a_builder_made_are_kept(
    tmp_path: Path,
) -> None:
    run = tmp_path / "run"
    arm = run / "workspaces" / "m" / "t" / "p1" / "baseline"
    arm.mkdir(parents=True)
    (arm / "node_modules").symlink_to(tmp_path)
    (run / "blind").mkdir()
    (run / "blind" / "alias").symlink_to(run / "workspaces")

    paths.refuse_outward_links(run)


@pytest.mark.parametrize("part", ["arm", "model", "workspaces"])
def test_a_kept_workspace_may_not_be_a_link_out_of_the_run_directory(
    part: str, tmp_path: Path
) -> None:
    run = tmp_path / "run"
    outside = tmp_path / "outside"
    (outside / "m" / "t" / "p1" / "baseline").mkdir(parents=True)
    arm = run / "workspaces" / "m" / "t" / "p1" / "baseline"
    link, target = {
        "arm": (arm, outside),
        "model": (run / "workspaces" / "m", outside / "m"),
        "workspaces": (run / "workspaces", outside),
    }[part]
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(target)

    with pytest.raises(ValueError, match="outside the run directory"):
        paths.find_workspace(run, "m", "t", "p1", "baseline")


def test_review_command_stops_on_a_planted_link(tmp_path: Path) -> None:
    run = _run_dir(tmp_path, "t")
    (run / "blind" / "m" / "p1").mkdir(parents=True)
    (run / "blind" / "m" / "p1" / "A").symlink_to(tmp_path)

    code = review.main(["--run-dir", str(run), "--budget-usd", "1", "--dry-run"])

    assert code == 2


def test_reviewers_get_no_links(tmp_path: Path) -> None:
    blind = tmp_path / "blind"
    for side in review.SIDES:
        (blind / side).mkdir(parents=True)
        (blind / side / "code.py").write_text("x = 1\n", encoding="utf-8")
    (blind / "A" / "peek").symlink_to(tmp_path)

    with review.review_copy(blind) as workdir:
        assert (workdir / "A" / "code.py").is_file()
        assert not (workdir / "A" / "peek").is_symlink()
        assert not (workdir / "A" / "peek").exists()


@pytest.mark.parametrize("key", ["locked_files", "required_files", "source_globs"])
@pytest.mark.parametrize("name", ["../escape.txt", "/etc/hostname"])
def test_grader_refuses_task_paths_that_leave_the_workspace(
    key: str, name: str, tmp_path: Path
) -> None:
    task = tmp_path / "task"
    (task / "scaffold").mkdir(parents=True)
    (task / "task.json").write_text(
        json.dumps({"id": "x", "gates": {}, key: [name]}), encoding="utf-8"
    )

    with pytest.raises(ValueError, match=r"unsafe path in task\.json"):
        grader.grade_submission(task, tmp_path)
