"""The eval task count in the status docs matches ``evals/tasks``."""

from __future__ import annotations

from conftest import REPO_ROOT

TASKS = REPO_ROOT / "evals" / "tasks"


def _task_count() -> int:
    return sum(1 for path in TASKS.iterdir() if (path / "task.json").is_file())


def test_status_docs_state_the_current_task_count() -> None:
    count = _task_count()
    score = (REPO_ROOT / "docs/languages/score-report.md").read_text(encoding="utf-8")
    bench = (REPO_ROOT / "docs/evals/small-model-benchmarks.md").read_text(
        encoding="utf-8"
    )
    readme = (REPO_ROOT / "readme.md").read_text(encoding="utf-8")
    assert (
        f"Executable eval task packages (`evals/tasks/*`): `{count}/{count}`" in score
    )
    assert f"/{count}` verified live locally" in score
    assert f"({count} Concrete Tasks:" in bench
    assert f"eval tasks: {count}" in readme
