"""End-to-end run of the uplift pipeline through its five command lines.

``run-ab-suite.py`` builds a pair, ``measure-submission.py`` measures it,
``review-pairs.py`` blinds and reviews it, ``build-uplift-report.py`` writes
the report and ``uplift-spend.py`` states the spend. Every stage is a real
subprocess of the real script. Only the models are stubs: a builder that
writes the task's own reference (treatment) or faulty (baseline) files, and
``claude`` / ``codex`` executables first on ``PATH``. No network is used.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import REPO_ROOT, load_script

TASK = "14-python-log-query"
SOLUTION_FILES = ("src/log_query.py", "tests/test_log_query.py")
CRITERIA = (
    "correctness",
    "edge_cases",
    "errors",
    "performance",
    "memory",
    "safety",
    "clarity",
    "tests",
    "scope",
    "maintainability",
)
BUILD_USD = 0.13
CLAUDE_CALL_USD = 0.07
# 100000 input and 30000 output tokens at $2 and $8 per million.
CODEX_CALL_USD = 0.44
TOTAL_USD = 2 * BUILD_USD + 2 * CLAUDE_CALL_USD + CODEX_CALL_USD

AUDIT_TEXT = "\n".join(
    [f"SCORE {side} {name}: 7" for side in "AB" for name in CRITERIA]
    + [
        "FINDING LOW A src/log_query.py:1 code :: nit",
        "GUESS A 50",
    ]
)
JUDGE_TEXT = (
    "JUDGED LOW A src/log_query.py:1 agreed :: nit\n"
    "INSIGHT 1 :: One side handles more of the edge cases.\n"
)

BUILDER_BODY = """
import json, os
from pathlib import Path

arm = "treatment" if Path(".polyglot-context").is_dir() else "baseline"
for name, text in FILES[arm].items():
    Path(name).write_text(text, encoding="utf-8")
usage = {"cost_usd": COST, "input_tokens": 900, "output_tokens": 300,
         "duration_ms": 12}
with open(os.environ["POLYGLOT_USAGE_FILE"], "a", encoding="utf-8") as handle:
    handle.write(json.dumps(usage) + "\\n")
"""

CLAUDE_BODY = """
import json, sys

text = JUDGE if "JUDGED NONE" in sys.stdin.read() else AUDIT
print(json.dumps({"result": text, "total_cost_usd": COST, "duration_ms": 5,
                  "usage": {"input_tokens": 1200, "output_tokens": 340}}))
"""

CODEX_BODY = """
import json, sys
from pathlib import Path

sys.stdin.read()
Path(sys.argv[sys.argv.index("-o") + 1]).write_text(AUDIT, encoding="utf-8")
print(json.dumps({"type": "turn.completed",
                  "usage": {"input_tokens": 100000, "output_tokens": 30000}}))
"""


def _write_builder(path: Path) -> None:
    task_dir = REPO_ROOT / "evals" / "tasks" / TASK
    files = {
        arm: {
            name: (task_dir / source / name).read_text(encoding="utf-8")
            for name in SOLUTION_FILES
        }
        for arm, source in (("treatment", "reference"), ("baseline", "faulty"))
    }
    path.write_text(
        f"FILES = {files!r}\nCOST = {BUILD_USD}\n{BUILDER_BODY}", encoding="utf-8"
    )


def _write_reviewers(bin_dir: Path) -> None:
    bin_dir.mkdir()
    head = (
        f"#!{sys.executable}\nAUDIT = {AUDIT_TEXT!r}\nJUDGE = {JUDGE_TEXT!r}\n"
        f"COST = {CLAUDE_CALL_USD}\n"
    )
    for name, body in (("claude", CLAUDE_BODY), ("codex", CODEX_BODY)):
        stub = bin_dir / name
        stub.write_text(head + body, encoding="utf-8")
        stub.chmod(0o755)


def _environment(tmp_path: Path) -> dict[str, str]:
    """Stubs first on ``PATH`` and an empty home, so no real model is reachable."""
    home = tmp_path / "home"
    home.mkdir()
    path = f"{tmp_path / 'bin'}:{Path(sys.executable).parent}:/usr/bin:/bin"
    return {"PATH": path, "HOME": str(home), "LANG": os.environ.get("LANG", "C.UTF-8")}


def _cli(script: str, env: dict[str, str], *args: str) -> str:
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / script), *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=REPO_ROOT,
        check=False,
        timeout=300,
    )
    assert proc.returncode == 0, f"{script}: {proc.stdout}\n{proc.stderr}"
    assert "Traceback" not in proc.stderr, proc.stderr
    return proc.stdout


def _rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _check_records(run: Path) -> list[dict[str, Any]]:
    grader = load_script("grade-eval.py")
    records = _rows(run / "records.jsonl")
    assert [grader.validate_record_invariants(r) for r in records] == [[], []]
    assert {r["arm"]: r["overall_status"] for r in records} == {
        "baseline": "FAIL",
        "treatment": "PASS",
    }
    return records


def _check_measurements(run: Path) -> None:
    rows = _rows(run / "measurements.jsonl")
    assert sorted(r["arm"] for r in rows) == ["baseline", "treatment"]
    for row in rows:
        assert row["status"] == "OK", row
        assert row["task_id"] == TASK
        assert row["pair_id"] == f"{TASK}:seed-0"
        assert row["seed"] == 0
        assert row["model_id"] == "stub-builder"
        assert row["repeats"] >= 1
        assert row["elapsed_s"] > 0
        assert row["kpis"], row


def _check_reviews(run: Path) -> None:
    rows = _rows(run / "reviews.jsonl")
    assert sorted((r["role"], r["status"]) for r in rows) == [
        ("auditor_a", "OK"),
        ("auditor_b", "OK"),
        ("judge", "OK"),
    ]
    for row in rows:
        assert row["pair_id"] == f"{TASK}:seed-0"
        assert row["attempts"] == 1, row
    mappings = _rows(run / "mappings.jsonl")
    assert len(mappings) == 1
    assert sorted((mappings[0]["A"], mappings[0]["B"])) == ["baseline", "treatment"]
    assert mappings[0]["leaks"] == {"A": [], "B": []}


def _rebuild(report: str, env: dict[str, str]) -> None:
    """Run the command the report's rerun kit prints, as a reader would."""
    kit = report.split("Rebuild this report from the raw data with:")[1]
    command = kit.split("```sh\n")[1].split("```")[0]
    proc = subprocess.run(
        ["/bin/sh", "-c", command],
        capture_output=True,
        text=True,
        env=env,
        cwd=REPO_ROOT,
        check=False,
        timeout=300,
    )
    assert proc.returncode == 0, proc.stderr


def test_five_command_lines_from_build_to_spend(tmp_path: Path) -> None:
    run = tmp_path / "run"
    builder = tmp_path / "builder.py"
    _write_builder(builder)
    _write_reviewers(tmp_path / "bin")
    env = _environment(tmp_path)

    _cli(
        "run-ab-suite.py",
        env,
        *("--tasks", TASK, "--seeds", "0", "--max-repairs", "0"),
        *("--agent-cmd", f"{sys.executable} {builder}"),
        *("--model-id", "stub-builder", "--provider", "local-test"),
        *("--out", str(run / "records.jsonl")),
        *("--keep-workspaces", str(run / "workspaces"), "--budget-usd", "10"),
    )
    _cli("measure-submission.py", env, "--run-dir", str(run))
    _cli(
        "review-pairs.py",
        env,
        *("--run-dir", str(run), "--budget-usd", "10"),
        *("--codex-usd-per-mtok-in", "2", "--codex-usd-per-mtok-out", "8"),
    )
    _cli("build-uplift-report.py", env, "--run-dir", str(run))
    spend = json.loads(_cli("uplift-spend.py", env, "--run-dir", str(run)))

    records = _check_records(run)
    _check_measurements(run)
    _check_reviews(run)
    ledger = _rows(run / "spend.jsonl")
    assert sorted((r["stage"], r["role"], r["estimated"]) for r in ledger) == [
        ("judge", "judge", False),
        ("review", "auditor_a", True),
        ("review", "auditor_b", False),
    ]

    # The spend command, the report and the raw rows agree.
    raw = sum(r["usage"]["cost_usd"] for r in records)
    raw += sum(r["cost_usd"] for r in ledger)
    assert raw == pytest.approx(TOTAL_USD)
    assert spend["run"]["total_usd"] == pytest.approx(raw)
    assert spend["campaign_total_usd"] == spend["run"]["total_usd"]
    report_path = run / "report.md"
    report = report_path.read_text(encoding="utf-8")
    estimated = f"(includes ${CODEX_CALL_USD:.2f} estimated)"
    assert f"Total spend: ${spend['run']['total_usd']:.2f} {estimated}." in report

    built = report_path.read_bytes()
    report_path.unlink()
    _rebuild(report, env)
    assert report_path.read_bytes() == built
