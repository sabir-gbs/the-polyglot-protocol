"""Bad input to the eval CLIs: exit 2, a message on stderr, no traceback.

Every case runs the real script in a subprocess. No model CLI is called: the
stand-in builder is ``true``, and each rejected run must stop before using it.
``review-pairs.py`` cases live in ``test_review_pairs.py``, with its fixtures.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT, load_script

ab_suite = load_script("run-ab-suite.py")
grader = load_script("grade-eval.py")

SQL_TASK = "10a-sql-sqlite-ledger"
SQL_REFERENCE = REPO_ROOT / "evals" / "tasks" / SQL_TASK / "reference"
AGENT = ("--agent-cmd", "true", "--model-id", "m", "--provider", "p")


@pytest.fixture(scope="module")
def reference_record() -> dict[str, object]:
    """Grade the SQL reference once; all six gates pass."""
    return dict(
        grader.grade_submission(
            SQL_REFERENCE.parent, SQL_REFERENCE, arm="reference", root=REPO_ROOT
        )
    )


def _cli(script: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / script), *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def _assert_rejected(done: subprocess.CompletedProcess[str], *expected: str) -> None:
    assert done.returncode == 2, (done.returncode, done.stdout, done.stderr)
    assert done.stdout == "", done.stdout
    assert "Traceback" not in done.stderr, done.stderr
    for text in expected:
        assert text in done.stderr, done.stderr


# --- run-ab-suite.py ---------------------------------------------------------


@pytest.mark.parametrize(
    ("flags", "message"),
    [
        (("--tasks", SQL_TASK, SQL_TASK), "--tasks lists"),
        (("--tasks", SQL_TASK, "--seeds", "1", "1"), "--seeds lists"),
        (("--tasks", SQL_TASK, "--arms", "baseline", "baseline"), "--arms lists"),
        (("--tasks", SQL_TASK, "--agent-timeout-seconds", "0"), "must be at least 1"),
    ],
)
def test_suite_rejects_a_bad_schedule(
    tmp_path: Path, flags: tuple[str, ...], message: str
) -> None:
    out = tmp_path / "records.jsonl"
    done = _cli("run-ab-suite.py", *flags, *AGENT, "--out", str(out))
    _assert_rejected(done, message)
    assert not out.exists()


def test_suite_refuses_an_existing_out_file_on_stderr(tmp_path: Path) -> None:
    out = tmp_path / "records.jsonl"
    out.write_text("{}\n", encoding="utf-8")
    done = _cli("run-ab-suite.py", "--tasks", SQL_TASK, *AGENT, "--out", str(out))
    _assert_rejected(done, "--append")


def test_suite_append_refuses_trials_already_recorded(tmp_path: Path) -> None:
    out = tmp_path / "records.jsonl"
    row = {"task_id": SQL_TASK, "seed": 1, "arm": "treatment", "model_id": "m"}
    out.write_text(json.dumps(row) + "\n", encoding="utf-8")
    done = _cli(
        "run-ab-suite.py",
        *("--tasks", SQL_TASK, "--seeds", "0", "1", "--append"),
        *AGENT,
        *("--out", str(out)),
    )
    _assert_rejected(done, "already has", f"{SQL_TASK} seed 1 treatment")
    assert out.read_text(encoding="utf-8") == json.dumps(row) + "\n"


def test_suite_shuffle_seed_sets_the_arm_order(tmp_path: Path) -> None:
    def order(seed: int) -> list[str]:
        trials = ab_suite.build_schedule(
            [SQL_TASK], ["baseline", "treatment"], [0], shuffle_seed=seed
        )
        return [str(t[1]) for t in trials]

    other = next(s for s in range(100) if order(s) != order(42))
    out = tmp_path / "records.jsonl"
    done = _cli(
        "run-ab-suite.py",
        *("--tasks", SQL_TASK, "--seeds", "0", "--max-repairs", "0"),
        *("--shuffle-seed", str(other)),
        *AGENT,
        *("--out", str(out)),
    )
    assert done.returncode == 0, done.stderr
    arms = [json.loads(line)["arm"] for line in out.read_text().splitlines()]
    assert arms == order(other)


# --- run-trial.py ------------------------------------------------------------

TRIAL = ("--task", SQL_TASK, "--arm", "baseline")


@pytest.mark.parametrize(
    ("flags", "message"),
    [
        (("--agent-timeout-seconds", "0"), "must be at least 1"),
        (("--max-repairs", "-1"), "invalid choice"),
        (("--max-repairs", "4"), "invalid choice"),
    ],
)
def test_trial_rejects_bad_limits(flags: tuple[str, ...], message: str) -> None:
    _assert_rejected(_cli("run-trial.py", *TRIAL, *AGENT, *flags), message)


def test_trial_rejects_an_unknown_task() -> None:
    done = _cli("run-trial.py", "--task", "99-none", "--arm", "baseline", *AGENT)
    _assert_rejected(done, "99-none")


def test_trial_cli_takes_max_repairs_and_keeps_the_workspace(tmp_path: Path) -> None:
    kept = tmp_path / "kept"
    out = tmp_path / "records.jsonl"
    done = _cli(
        "run-trial.py",
        *TRIAL,
        *AGENT,
        *("--max-repairs", "0", "--keep-workspace", str(kept), "--out", str(out)),
    )
    assert done.returncode == 1, done.stderr  # the stub builder changes nothing
    (record,) = [json.loads(line) for line in out.read_text().splitlines()]
    assert record["repair_iterations"] == 0
    assert (kept / "sql" / "query.sql").is_file()


# --- grade-eval.py -----------------------------------------------------------

GRADE = ("--task", SQL_TASK, "--submission", str(SQL_REFERENCE), "--arm", "reference")


def test_grade_rejects_a_missing_context_file(tmp_path: Path) -> None:
    missing = tmp_path / "context.json"
    done = _cli("grade-eval.py", *GRADE, "--context-file", str(missing))
    _assert_rejected(done, "--context-file", str(missing))


def test_grade_rejects_a_context_file_that_is_not_json(tmp_path: Path) -> None:
    context = tmp_path / "context.json"
    context.write_text("{not json", encoding="utf-8")
    done = _cli("grade-eval.py", *GRADE, "--context-file", str(context))
    _assert_rejected(done, "--context-file")


def test_grade_refuses_a_schema_invalid_record(tmp_path: Path) -> None:
    out = tmp_path / "records.jsonl"
    done = _cli("grade-eval.py", *GRADE, "--model-id", "", "--out", str(out))
    _assert_rejected(done, "model_id")
    assert not out.exists()


# --- analyze-results.py ------------------------------------------------------


def test_analyze_rejects_a_missing_results_file(tmp_path: Path) -> None:
    done = _cli("analyze-results.py", str(tmp_path / "none.jsonl"))
    _assert_rejected(done, "none.jsonl")


def test_analyze_rejects_a_malformed_line(tmp_path: Path) -> None:
    results = tmp_path / "records.jsonl"
    results.write_text("{broken\n", encoding="utf-8")
    _assert_rejected(_cli("analyze-results.py", str(results)), "error:")


# --- measure-submission.py ---------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"seed": True}, "seed"),
        ({"pair_id": None}, "pair_id"),
        ({"pair_id": "  "}, "pair_id"),
        ({"task_id": None}, "task_id"),
    ],
)
def test_measure_rejects_a_bad_trial_record(
    tmp_path: Path, changes: dict[str, object], message: str
) -> None:
    record = {
        "task_id": SQL_TASK,
        "pair_id": "p1",
        "arm": "baseline",
        "seed": 0,
        "model_id": "m",
        **changes,
    }
    (tmp_path / "records.jsonl").write_text(json.dumps(record) + "\n")
    done = _cli("measure-submission.py", "--run-dir", str(tmp_path))
    _assert_rejected(done, message, "records.jsonl")
    assert not (tmp_path / "measurements.jsonl").exists()


def test_measure_rejects_a_blank_pair_id_flag(tmp_path: Path) -> None:
    done = _cli(
        "measure-submission.py",
        *("--task", SQL_TASK, "--submission", str(SQL_REFERENCE)),
        *("--arm", "baseline", "--pair-id", " ", "--seed", "0"),
        *("--model-id", "m", "--out", str(tmp_path / "m.jsonl")),
    )
    _assert_rejected(done, "--pair-id")


# --- grade-eval.py record invariants ----------------------------------------


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"seed": True}, "seed must be"),
        ({"seed": "1"}, "seed must be"),
        ({"pair_id": 7}, "pair_id must be"),
        ({"loaded_files": ["a", 2]}, "loaded_files must be"),
        ({"harness_version": ""}, "harness_version must be"),
        ({"task_id": None}, "task_id must be"),
        ({"model_id": ""}, "model_id must be"),
        ({"provider": 3}, "provider must be"),
        ({"passed_gates": 5}, "passed_gates is 5 but the gates give 6"),
        ({"applicable_gates": 5, "passed_gates": 5}, "applicable_gates is 5"),
    ],
)
def test_record_invariants_match_the_schema(
    reference_record: dict[str, object], changes: dict[str, object], message: str
) -> None:
    assert grader.validate_record_invariants(reference_record) == []
    errors = grader.validate_record_invariants({**reference_record, **changes})
    assert any(message in error for error in errors), errors
