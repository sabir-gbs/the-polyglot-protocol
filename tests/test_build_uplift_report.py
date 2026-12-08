"""Tests for ``scripts/build-uplift-report.py`` using a small fixture run directory."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT, load_script

report_mod = load_script("build-uplift-report.py")

SHA = "a" * 40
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
TASKS = ("t1", "t2")
SEEDS = (1, 2)


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    """Write ``rows`` as JSON Lines to ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _record(
    task: str,
    seed: int,
    arm: str,
    *,
    status: str = "PASS",
    edge: tuple[int, int] | None = None,
) -> dict[str, object]:
    """Build one trial record with the fields the report reads."""
    return {
        "task_id": task,
        "seed": seed,
        "arm": arm,
        "pair_id": f"{task}-s{seed}",
        "model_id": "model-x",
        "protocol_git_sha": SHA,
        "task_manifest_sha256": "b" * 64,
        "overall_status": status,
        "applicable_gates": 6,
        "initial_attempt_passed": 6 if status == "PASS" else 5,
        "edge_cases": None if edge is None else {"passed": edge[0], "total": edge[1]},
        "usage": {
            "cost_usd": 0.5,
            "input_tokens": 100,
            "output_tokens": 50,
            "duration_ms": 1000,
            "calls": 2,
        },
        "gates": {"G4_tests": {"status": "PASS", "evidence": "hidden tests ok"}},
    }


def _base_records() -> list[dict[str, object]]:
    """Baseline passes 1 of 4 and treatment 3 of 4."""
    rows: list[dict[str, object]] = []
    for task in TASKS:
        for seed in SEEDS:
            base_pass = (task, seed) == ("t1", 1)
            treat_pass = (task, seed) != ("t2", 2)
            rows.append(
                _record(task, seed, "baseline", status="PASS" if base_pass else "FAIL")
            )
            rows.append(
                _record(
                    task, seed, "treatment", status="PASS" if treat_pass else "FAIL"
                )
            )
    return rows


def _measurement(
    task: str, seed: int, arm: str, cpu: float, rss: float, kpi: float
) -> dict[str, object]:
    """Build one OK measurement row."""
    return {
        "task_id": task,
        "pair_id": f"{task}-s{seed}",
        "arm": arm,
        "seed": seed,
        "model_id": "model-x",
        "name": "bench",
        "status": "OK",
        "repeats": 5,
        "wall_s": {"median": cpu + 1, "min": cpu, "max": cpu + 2},
        "cpu_s": {"median": cpu, "min": cpu, "max": cpu},
        "max_rss_kib": {"median": rss, "min": rss, "max": rss},
        "gpu_mem_mib": None,
        "kpis": {"lines_per_s": {"median": kpi, "unit": "lines/s"}},
        "error": None,
    }


def _review(
    pair: str,
    role: str,
    scores: dict[str, dict[str, int]] | None,
    *,
    status: str = "OK",
    guess: dict[str, object] | None = None,
    findings: list[dict[str, str]] | None = None,
    judged: list[dict[str, str]] | None = None,
) -> dict[str, object]:
    """Build one review record for task ``t1`` seed 1."""
    return {
        "pair_id": pair,
        "task_id": pair.split("-")[0],
        "seed": int(pair.rsplit("s", 1)[1]),
        "model_id": "model-x",
        "role": role,
        "status": status,
        "attempts": 1 if status == "OK" else 2,
        "scores": scores,
        "findings": findings or [],
        "guess": guess,
        "judged": judged or [],
        "insights": [],
        "cost_usd": 0.1,
        "tokens": {"input": 10, "output": 5},
        "raw_path": f"reviews/{pair}-{role}.txt",
    }


def _make_run(tmp_path: Path, records: list[dict[str, object]] | None = None) -> Path:
    """Create a run directory; side A is the treatment in every pair."""
    run = tmp_path / "run"
    _write_jsonl(run / "records.jsonl", records or _base_records())
    for task in TASKS:
        for seed in SEEDS:
            pair = f"{task}-s{seed}"
            mapping = {
                "pair_id": pair,
                "seed": seed,
                "A": "treatment",
                "B": "baseline",
                "leaks": {"A": [], "B": []},
            }
            blind = run / "blind" / pair
            blind.mkdir(parents=True)
            (blind / "sealed-mapping.json").write_text(json.dumps(mapping))
    return run


def _build(run: Path) -> str:
    """Build the report and return its text."""
    text: str = report_mod.build_report(run)
    return text


def test_headline_full_pass_rates_and_uplift(tmp_path: Path) -> None:
    text = _build(_make_run(tmp_path))
    assert "25.0%" in text
    assert "75.0%" in text
    assert "+0.50" in text
    assert "95% CI" in text
    assert "sign test p = 0.5000" in text


def test_edge_case_rate_per_arm(tmp_path: Path) -> None:
    rows = _base_records()
    for row in rows:
        row["edge_cases"] = {
            "passed": 5 if row["arm"] == "baseline" else 9,
            "total": 10,
        }
    text = _build(_make_run(tmp_path, rows))
    assert "50.0% (20/40)" in text
    assert "90.0% (36/40)" in text


def test_runtime_section_uses_medians_and_paired_differences(tmp_path: Path) -> None:
    run = _make_run(tmp_path)
    rows = []
    for seed, (b_cpu, t_cpu) in {1: (10.0, 8.0), 2: (20.0, 12.0)}.items():
        rows.append(_measurement("t1", seed, "baseline", b_cpu, 1000, 100.0))
        rows.append(_measurement("t1", seed, "treatment", t_cpu, 900, 120.0))
    bad = _measurement("t2", 1, "baseline", 1.0, 1.0, 1.0)
    bad["status"] = "FAILED"
    bad["cpu_s"] = None
    bad["error"] = "timeout"
    rows.append(bad)
    _write_jsonl(run / "measurements.jsonl", rows)
    text = _build(run)
    # Medians of per-pair medians: baseline 15.00, treatment 10.00; paired diff -5.00.
    assert "15.00" in text
    assert "10.00" in text
    assert "-5.00" in text
    assert "lines_per_s" in text
    assert "FAILED" in text
    assert "timeout" in text


def test_rubric_means_per_arm_per_auditor_after_unblinding(tmp_path: Path) -> None:
    run = _make_run(tmp_path)  # A is treatment in every pair
    scores = {"A": dict.fromkeys(CRITERIA, 4), "B": dict.fromkeys(CRITERIA, 2)}
    _write_jsonl(
        run / "reviews.jsonl",
        [_review("t1-s1", "auditor_a", scores), _review("t1-s1", "auditor_b", scores)],
    )
    text = _build(run)
    assert "| auditor_a | correctness | 2.00 | 4.00 |" in text
    assert "| auditor_b | maintainability | 2.00 | 4.00 |" in text


def test_guess_accuracy_is_reported(tmp_path: Path) -> None:
    run = _make_run(tmp_path)  # A is treatment
    reviews = [
        _review("t1-s1", "auditor_a", None, guess={"side": "A", "confidence": 80}),
        _review("t1-s2", "auditor_a", None, guess={"side": "B", "confidence": 60}),
        _review("t2-s1", "auditor_b", None, guess={"side": "A", "confidence": 70}),
        _review("t2-s2", "auditor_b", None, guess={"side": "A", "confidence": 90}),
    ]
    _write_jsonl(run / "reviews.jsonl", reviews)
    text = _build(run)
    assert "75.0% (3/4)" in text


def test_findings_counted_by_severity_and_top_findings_listed(tmp_path: Path) -> None:
    run = _make_run(tmp_path)  # A is treatment, B is baseline
    judged = [
        {
            "severity": "HIGH",
            "side": "B",
            "location": "src/high.rs:10",
            "agreement": "both",
            "description": "high thing",
        },
        {
            "severity": "CRITICAL",
            "side": "A",
            "location": "src/crit.rs:3",
            "agreement": "both",
            "description": "critical thing",
        },
    ]
    base = {"evidence": "e", "description": "d"}
    findings = [
        {"severity": "CRITICAL", "side": "A", "location": "x", **base},
        {"severity": "HIGH", "side": "B", "location": "y", **base},
        {"severity": "HIGH", "side": "B", "location": "z", **base},
    ]
    _write_jsonl(
        run / "reviews.jsonl",
        [
            _review("t1-s1", "auditor_a", None, findings=findings),
            _review("t1-s1", "judge", None, judged=judged),
        ],
    )
    text = _build(run)
    section = text.split("## Findings")[1].split("## Cost")[0]
    judge_part, auditor_part = section.split("Raw auditor findings")
    # The judge merged two findings; the auditor listed the HIGH one twice.
    assert "Judge findings (merged by the judge" in judge_part
    assert "1 pair(s) with an OK judge review" in judge_part
    assert "| CRITICAL | 0 | 1 |" in judge_part
    assert "| HIGH | 1 | 0 |" in judge_part
    assert "not deduplicated" in auditor_part
    assert "| CRITICAL | 0 | 1 |" in auditor_part
    assert "| HIGH | 2 | 0 |" in auditor_part
    assert text.index("critical thing") < text.index("high thing")
    assert "src/crit.rs:3" in text
    line = next(ln for ln in text.splitlines() if "critical thing" in ln)
    assert "t1" in line
    assert "treatment" in line
    assert "seed 1" in line


def test_blocked_and_unbuilt_pairs_are_reported(tmp_path: Path) -> None:
    rows = _base_records()
    for row in rows:
        if row["pair_id"] == "t2-s2" and row["arm"] == "treatment":
            row["overall_status"] = "BLOCKED"
            row["gates"] = {
                "G1_build": {
                    "status": "BLOCKED",
                    "command": "cargo build",
                    "exit_code": None,
                    "evidence": "toolchain missing",
                }
            }
        if row["pair_id"] == "t1-s2" and row["arm"] == "baseline":
            row["gates"] = {
                "G1_build": {
                    "status": "FAIL",
                    "command": "cargo build",
                    "exit_code": 101,
                    "evidence": "does not compile",
                }
            }
    rows = [
        r for r in rows if not (r["pair_id"] == "t2-s1" and r["arm"] == "treatment")
    ]
    text = _build(_make_run(tmp_path, rows))
    assert "t2-s2" in text
    assert "toolchain missing" in text
    assert "excluded from the uplift" in text
    assert "t2-s1" in text
    assert "missing treatment" in text
    # A failed build stays in the uplift and is reported, not dropped.
    assert "t1-s2" in text
    assert "does not compile" in text
    assert "2 paired" in text


def _with_instructions(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    """Give each record the delivered-instructions hash of its task and arm."""
    for row in rows:
        row["instructions_sha256"] = f"{row['task_id']}-{row['arm']}".ljust(64, "0")
    return rows


def test_mixed_git_sha_with_same_instructions_is_not_flagged(tmp_path: Path) -> None:
    rows = _with_instructions(_base_records())
    rows[0]["protocol_git_sha"] = "c" * 40 + "-dirty"
    text = _build(_make_run(tmp_path, rows))
    assert "WARNING" not in text
    # Both SHAs stay visible as information.
    assert SHA in text
    assert "c" * 40 + "-dirty" in text
    assert "one hash per task and arm" in text


def test_different_instructions_within_task_and_arm_are_flagged(
    tmp_path: Path,
) -> None:
    rows = _with_instructions(_base_records())
    # t1 treatment seed 2 got a different protocol bundle than seed 1.
    changed = next(
        r for r in rows if r["pair_id"] == "t1-s2" and r["arm"] == "treatment"
    )
    changed["instructions_sha256"] = "f" * 64
    text = _build(_make_run(tmp_path, rows))
    banner = text.split("## Headline")[0]
    assert "WARNING" in banner
    assert "instructions_sha256" in banner
    limits = text.split("## Method and limits")[1]
    assert "WARNING: task t1 arm treatment has 2 instructions hashes" in limits


def test_single_protocol_sha_is_not_flagged(tmp_path: Path) -> None:
    text = _build(_make_run(tmp_path))
    assert "WARNING" not in text
    assert SHA in text


def test_cost_section_sums_spend_ledger_and_marks_estimates(tmp_path: Path) -> None:
    run = _make_run(tmp_path)
    _write_jsonl(
        run / "spend.jsonl",
        [
            {
                "stage": "build",
                "role": "builder",
                "model_id": "m",
                "cost_usd": 1.25,
                "estimated": False,
            },
            {
                "stage": "review",
                "role": "auditor_a",
                "model_id": "m",
                "cost_usd": 0.75,
                "estimated": True,
            },
            {
                "stage": "judge",
                "role": "judge",
                "model_id": "m",
                "cost_usd": 2.0,
                "estimated": False,
            },
        ],
    )
    text = _build(run)
    assert "$4.00" in text
    assert "$0.75 (estimated)" in text
    # Records $4.00 + review $0.75 + judge $2.00; the $1.25 build ledger row
    # is ignored because builds are counted from the records.
    assert "Total spend: $6.75" in text
    assert "1 `build` row(s) in `spend.jsonl` ignored" in text


def test_invalid_reviews_are_listed_in_limits(tmp_path: Path) -> None:
    run = _make_run(tmp_path)
    _write_jsonl(
        run / "reviews.jsonl", [_review("t1-s1", "auditor_b", None, status="INVALID")]
    )
    text = _build(run)
    assert "INVALID" in text
    assert "t1-s1" in text


def test_report_is_identical_when_rebuilt(tmp_path: Path) -> None:
    run = _make_run(tmp_path)
    first = _build(run)
    assert _build(run) == first


def test_cli_writes_report_and_prints_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = _make_run(tmp_path)
    code = report_mod.main(["--run-dir", str(run)])
    assert code == 0
    assert capsys.readouterr().out.strip() == str(run / "report.md")
    assert (run / "report.md").read_text(encoding="utf-8").startswith("# ")


def test_null_edge_cases_count_as_zero_of_known_total(tmp_path: Path) -> None:
    rows = _base_records()
    for row in rows:
        row["edge_cases"] = {"passed": 9, "total": 10}
    # A treatment trial that never produced counts: 0 of the task's known 10.
    rows[1]["edge_cases"] = None
    text = _build(_make_run(tmp_path, rows))
    assert "67.5% (27/40)" in text
    assert "edge-case count unknown" not in text


def test_null_edge_cases_without_known_total_is_listed(tmp_path: Path) -> None:
    rows = _base_records()
    for row in rows:
        if row["task_id"] == "t1":
            row["edge_cases"] = None
        else:
            row["edge_cases"] = {"passed": 5, "total": 10}
    text = _build(_make_run(tmp_path, rows))
    assert "edge-case count unknown" in text
    assert "t1-s1 baseline" in text


def test_duplicate_records_keep_last_and_are_listed(tmp_path: Path) -> None:
    # The reviewer reads the last record of an arm; the report must too.
    rows = _base_records()
    dup = dict(rows[0])
    dup["overall_status"] = "FAIL" if rows[0]["overall_status"] == "PASS" else "PASS"
    rows.append(dup)
    text = _build(_make_run(tmp_path, rows))
    assert "duplicate record" in text
    assert "| baseline | 0.0% (0/4) |" in text  # 1/4 with the first record


def test_review_without_sealed_mapping_is_listed(tmp_path: Path) -> None:
    run = _make_run(tmp_path)
    _write_jsonl(
        run / "reviews.jsonl",
        [_review("t9-s1", "auditor_a", {"A": dict.fromkeys(CRITERIA, 3)})],
    )
    text = _build(run)
    assert "review without sealed mapping" in text
    assert "t9-s1 auditor_a" in text


def test_headline_states_excluded_pair_count(tmp_path: Path) -> None:
    rows = [
        r
        for r in _base_records()
        if not (r["pair_id"] == "t2-s1" and r["arm"] == "treatment")
    ]
    text = _build(_make_run(tmp_path, rows))
    assert "1 excluded" in text
    assert "Method and limits" in text.split("## Edge cases")[0]


def _leak(pair: str, leaks: dict[str, list[str]]) -> dict[str, object]:
    """Build the pair-level ``LEAK`` record ``review-pairs.py`` writes."""
    record = _review(pair, "judge", None, status="LEAK")
    record["attempts"] = 0
    record["leaks"] = leaks
    return record


def test_leak_pairs_are_excluded_from_review_and_counted_per_arm(
    tmp_path: Path,
) -> None:
    run = _make_run(tmp_path)  # A is treatment in every pair
    good = {"A": dict.fromkeys(CRITERIA, 4), "B": dict.fromkeys(CRITERIA, 2)}
    stale = {"A": dict.fromkeys(CRITERIA, 0), "B": dict.fromkeys(CRITERIA, 0)}
    leak = _leak("t1-s2", {"A": ["polyglot marker in src/x.py"], "B": []})
    _write_jsonl(
        run / "reviews.jsonl",
        [
            _review("t1-s1", "auditor_a", good),
            # A stale OK review of a leaking pair must not reach the scores.
            _review("t1-s2", "auditor_a", stale),
            leak,
            leak,  # the same pair twice still counts once
        ],
    )
    text = _build(run)
    assert "| auditor_a | correctness | 2.00 | 4.00 |" in text
    assert "LEAK pairs excluded from review: 1" in text
    assert "baseline 0, treatment 1" in text
    assert "t1-s2: treatment side: polyglot marker in src/x.py" in text
    assert "t1-s2 judge: LEAK" not in text


def test_runtime_uses_only_pairs_where_both_arms_passed_g4(tmp_path: Path) -> None:
    rows = _base_records()
    for row in rows:
        if row["pair_id"] == "t1-s2" and row["arm"] == "treatment":
            row["gates"] = {"G4_tests": {"status": "FAIL", "evidence": "wrong"}}
    run = _make_run(tmp_path, rows)
    meas = []
    for seed, (b_cpu, t_cpu) in {1: (10.0, 8.0), 2: (20.0, 2.0)}.items():
        for arm, cpu in (("baseline", b_cpu), ("treatment", t_cpu)):
            row = _measurement("t1", seed, arm, cpu, 1000, cpu * 10)
            # Repeat spread around the median: the report must use the median.
            row["cpu_s"] = {"median": cpu, "min": cpu - 1, "max": cpu + 50}
            meas.append(row)
    _write_jsonl(run / "measurements.jsonl", meas)
    text = _build(run)
    assert "| t1 | bench | cpu_s | 1 | 10.00 | 8.00 | -2.00 |" in text
    assert "| t1 | bench | lines_per_s | 1 | 100.00 | 80.00 | -20.00 |" in text
    assert "t1-s2: not both arms passed G4" in text


def test_total_spend_adds_builder_usage_crashed_trials_and_ledger(
    tmp_path: Path,
) -> None:
    rows = _base_records()  # 8 trials at $0.50 each
    rows[0]["usage"] = None
    usage = dict(rows[1]["usage"])  # type: ignore[call-overload]
    usage["cost_usd"] = None
    rows[1]["usage"] = usage
    run = _make_run(tmp_path, rows)
    _write_jsonl(
        run / "records.crashed.jsonl",
        [
            {
                "task_id": "t1",
                "arm": "baseline",
                "seed": 3,
                "pair_id": "t1-s3",
                "model_id": "model-x",
                "error": "boom",
                "usage": {
                    "cost_usd": 0.25,
                    "input_tokens": 1,
                    "output_tokens": 1,
                    "duration_ms": 1,
                    "calls": 1,
                },
            },
            {
                "task_id": "t1",
                "arm": "treatment",
                "seed": 3,
                "pair_id": "t1-s3",
                "model_id": "model-x",
                "error": "boom",
                "usage": None,
            },
        ],
    )
    _write_jsonl(
        run / "spend.jsonl",
        [
            {
                "stage": "review",
                "role": "auditor_a",
                "model_id": "m",
                "cost_usd": 0.75,
                "estimated": True,
            },
            {
                "stage": "judge",
                "role": "judge",
                "model_id": "m",
                "cost_usd": 2.0,
                "estimated": False,
            },
        ],
    )
    text: str = report_mod.build_report(run, unknown_trial_usd=2.0)
    # 6 x $0.50 + 2 unknown x $2.00 + crashed $0.25 + 1 unknown x $2.00
    # + ledger $2.75 = $12.00.
    assert "Total spend: $12.00" in text
    assert "3 unknown cost(s) counted at $2.00 each" in text
    assert "--unknown-trial-usd" in text


def test_cli_accepts_unknown_trial_ceiling(tmp_path: Path) -> None:
    run = _make_run(tmp_path)
    code = report_mod.main(["--run-dir", str(run), "--unknown-trial-usd", "1.5"])
    assert code == 0
    assert "$1.50" in (run / "report.md").read_text(encoding="utf-8")


def test_judge_insights_name_their_pair_and_side_mapping(tmp_path: Path) -> None:
    run = _make_run(tmp_path)  # A is treatment in every pair
    first = _review("t1-s1", "judge", None)
    first["insights"] = [{"rank": 1, "text": "A rejects empty input; B crashes."}]
    second = _review("t2-s2", "judge", None)
    second["insights"] = [{"rank": 1, "text": "B reads the file twice."}]
    _write_jsonl(run / "reviews.jsonl", [first, second])
    text = _build(run)
    line = next(ln for ln in text.splitlines() if "rejects empty input" in ln)
    assert "t1 seed 1" in line
    assert "A = treatment, B = baseline" in line
    assert any(
        "t2 seed 2" in ln and "reads the file twice" in ln for ln in text.splitlines()
    )


def test_build_rows_in_spend_ledger_are_not_counted_twice(tmp_path: Path) -> None:
    run = _make_run(tmp_path)  # 8 trials at $0.50 each in the records
    _write_jsonl(
        run / "spend.jsonl",
        [
            {"stage": "build", "role": "builder", "model_id": "m",
             "cost_usd": 4.0, "estimated": False},
            {"stage": "review", "role": "auditor_a", "model_id": "m",
             "cost_usd": 1.0, "estimated": False},
        ],
    )  # fmt: skip
    text = _build(run)
    assert "Total spend: $5.00" in text
    assert "1 `build` row(s) in `spend.jsonl` ignored" in text
    spend = load_script("uplift-spend.py")
    assert spend.campaign_total([run], 1.0) == pytest.approx(5.0)


def test_judged_none_counts_zero_findings_not_auditor_fallback(
    tmp_path: Path,
) -> None:
    run = _make_run(tmp_path)
    base = {"evidence": "code", "description": "auditor-only nit"}
    auditor = _review(
        "t1-s1",
        "auditor_a",
        None,
        findings=[{"severity": "LOW", "side": "A", "location": "x:1", **base}],
    )
    # The judge ran and wrote JUDGED NONE: an OK record with no judged items.
    none_judge = _review("t1-s1", "judge", None, judged=[])
    _write_jsonl(run / "reviews.jsonl", [auditor, none_judge])
    text = _build(run)
    assert "1 pair(s) where the judge found no merged finding (JUDGED NONE)" in text
    top = text.split("Top 10 findings")[1].split("##")[0]
    assert "auditor-only nit" not in top
    assert "No findings recorded." in top
    judge_part = text.split("## Findings")[1].split("Raw auditor findings")[0]
    assert "| LOW | 0 | 0 |" in judge_part


def test_judge_table_says_so_when_no_judge_ran(tmp_path: Path) -> None:
    run = _make_run(tmp_path)
    base = {"evidence": "code", "description": "auditor nit"}
    auditor = _review(
        "t1-s1",
        "auditor_a",
        None,
        findings=[{"severity": "LOW", "side": "B", "location": "x:1", **base}],
    )
    _write_jsonl(run / "reviews.jsonl", [auditor])
    text = _build(run)
    judge_part = text.split("## Findings")[1].split("Raw auditor findings")[0]
    assert "No OK judge review" in judge_part
    assert "| LOW |" not in judge_part
    auditor_part = text.split("Raw auditor findings")[1].split("## Cost")[0]
    assert "| LOW | 1 | 0 |" in auditor_part


def test_first_attempt_uses_the_gate_count_like_the_analyzer(tmp_path: Path) -> None:
    # Real records hold initial_attempt_passed as gates passed on attempt 0.
    rows = _base_records()
    for row in rows:
        row["applicable_gates"] = 6
        row["initial_attempt_passed"] = 6 if row["overall_status"] == "PASS" else 4
    rows[0]["initial_attempt_passed"] = 5  # t1-s1 baseline: passed after repair
    text = _build(_make_run(tmp_path, rows))
    assert "| baseline | 25.0% (1/4) | 0.0% (0/4) |" in text
    assert "| treatment | 75.0% (3/4) | 75.0% (3/4) |" in text


def test_campaign_spend_line_adds_budget_run_dirs(tmp_path: Path) -> None:
    run = _make_run(tmp_path)  # 8 trials at $0.50 each: this run spent $4.00
    tuning = tmp_path / "tune-1"
    _write_jsonl(
        tuning / "spend.jsonl",
        [{"stage": "review", "role": "auditor_a", "model_id": "m",
          "cost_usd": 3.0, "estimated": False}],
    )  # fmt: skip
    code = report_mod.main(["--run-dir", str(run), "--budget-run-dirs", str(tuning)])
    assert code == 0
    text = (run / "report.md").read_text(encoding="utf-8")
    assert "Total spend: $4.00" in text
    line = next(ln for ln in text.splitlines() if ln.startswith("Campaign spend"))
    assert "$7.00" in line
    assert "tune-1" in line
    # Without the flag there is no campaign line.
    assert "Campaign spend" not in _build(run)


def test_report_rejects_a_budget_run_dir_that_does_not_exist(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = _make_run(tmp_path)
    code = report_mod.main(
        ["--run-dir", str(run), "--budget-run-dirs", str(tmp_path / "tune-l")]
    )
    assert code == 2
    assert "tune-l" in capsys.readouterr().err
    assert not (run / "report.md").exists()


@pytest.mark.parametrize("value", ["nan", "inf", "-1"])
def test_report_rejects_an_unknown_trial_ceiling_that_is_not_finite(
    tmp_path: Path, value: str
) -> None:
    run = _make_run(tmp_path)
    code = report_mod.main(["--run-dir", str(run), "--unknown-trial-usd", value])
    assert code == 2
    assert not (run / "report.md").exists()


def _scored_run(tmp_path: Path) -> Path:
    """Return a run with auditor scores, guesses, and a protocol-text leak."""
    run = _make_run(tmp_path)  # A is treatment in every pair
    scores = {"A": dict.fromkeys(CRITERIA, 4), "B": dict.fromkeys(CRITERIA, 2)}
    _write_jsonl(
        run / "reviews.jsonl",
        [
            _review("t1-s1", "auditor_a", scores, guess={"side": "A"}),
            _review("t1-s1", "auditor_b", scores, guess={"side": "B"}),
        ],
    )
    mapping = json.loads((run / "blind" / "t2-s1" / "sealed-mapping.json").read_text())
    mapping["leaks"] = {"A": ["CLAUDE.md"], "B": []}
    (run / "blind" / "t2-s1" / "sealed-mapping.json").write_text(json.dumps(mapping))
    return run


def test_cli_copies_sealed_mappings_to_a_committed_file(tmp_path: Path) -> None:
    run = _scored_run(tmp_path)
    assert report_mod.main(["--run-dir", str(run)]) == 0
    rows = [
        json.loads(line)
        for line in (run / "mappings.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert [row["pair_id"] for row in rows] == ["t1-s1", "t1-s2", "t2-s1", "t2-s2"]
    assert rows[0]["A"] == "treatment"
    assert rows[0]["B"] == "baseline"
    assert rows[2]["leaks"] == {"A": ["CLAUDE.md"], "B": []}


def test_report_rebuilds_identically_without_the_blind_dir(tmp_path: Path) -> None:
    run = _scored_run(tmp_path)
    assert report_mod.main(["--run-dir", str(run)]) == 0
    first = (run / "report.md").read_text(encoding="utf-8")
    for path in sorted(run.glob("blind/*/sealed-mapping.json")):
        path.unlink()
        path.parent.rmdir()
    (run / "blind").rmdir()
    assert report_mod.main(["--run-dir", str(run)]) == 0
    second = (run / "report.md").read_text(encoding="utf-8")
    assert second == first
    assert "| auditor_a | correctness | 2.00 | 4.00 |" in second
    assert "50.0% (1/2)" in second
    assert "t2-s1: treatment side: CLAUDE.md" in second
    assert "review without sealed mapping" not in second


def test_report_without_any_mapping_lists_unmapped_reviews(tmp_path: Path) -> None:
    run = _scored_run(tmp_path)
    for path in sorted(run.glob("blind/*/sealed-mapping.json")):
        path.unlink()
    assert report_mod.main(["--run-dir", str(run)]) == 0
    assert not (run / "mappings.jsonl").exists()
    text = (run / "report.md").read_text(encoding="utf-8")
    assert "t1-s1 auditor_a: review without sealed mapping" in text


def test_rerun_kit_prints_the_full_rebuild_command(tmp_path: Path) -> None:
    run = _make_run(tmp_path)
    tuning = tmp_path / "tune-1"
    tuning.mkdir()
    argv = [
        "--run-dir",
        str(run),
        "--builder-effort",
        "medium",
        "--timeout-seconds",
        "900",
        "--unknown-trial-usd",
        "1.5",
        "--budget-run-dirs",
        str(tuning),
    ]
    assert report_mod.main(argv) == 0
    text = (run / "report.md").read_text(encoding="utf-8")
    kit = text.split("## Rerun kit")[1]
    command = kit.split("```sh\n")[1].split("```")[0]
    flat = " ".join(command.replace("\\\n", " ").split())
    assert flat == (
        f"python3 scripts/build-uplift-report.py --run-dir {run} "
        f"--builder-effort medium --timeout-seconds 900 --unknown-trial-usd 1.50 "
        f"--budget-run-dirs {tuning}"
    )
    # Local-only folders are named but never checked, so a clean checkout
    # rebuilds the same bytes.
    assert "`mappings.jsonl`" in kit
    assert "blind/` present" not in kit


def test_builder_usage_shows_cached_input_in_its_own_column(tmp_path: Path) -> None:
    rows = _base_records()  # 4 trials per arm, 100 uncached input tokens each
    for row in rows:
        if row["arm"] == "treatment":
            usage = dict(row["usage"])  # type: ignore[call-overload]
            usage["cached_input_tokens"] = 2500
            row["usage"] = usage
    text = _build(_make_run(tmp_path, rows))
    assert (
        "| Arm | Trials | Uncached input tokens | Cached input tokens "
        "(cache reads + writes) | Output tokens | Calls | Cost |"
    ) in text
    assert "| baseline | 4 | 400 | not recorded | 200 | 8 | $2.00 |" in text
    assert "| treatment | 4 | 400 | 10000 | 200 | 8 | $2.00 |" in text


def test_builder_cached_input_recorded_for_some_trials_says_so(tmp_path: Path) -> None:
    rows = _base_records()
    usage = dict(rows[0]["usage"])  # type: ignore[call-overload]
    usage["cached_input_tokens"] = 70
    rows[0]["usage"] = usage  # t1-s1 baseline only
    text = _build(_make_run(tmp_path, rows))
    assert "| baseline | 4 | 400 | 70 (1 of 4 trials) | 200 | 8 | $2.00 |" in text


def test_uncontained_builds_are_flagged_in_banner_and_limits(tmp_path: Path) -> None:
    rows = _base_records()
    for row in rows:
        row["isolation"] = "sandbox"
        row["host_repo_access"] = False
    rows[0]["isolation"] = "cli-native"
    rows[0]["host_repo_access"] = True
    text = _build(_make_run(tmp_path, rows))
    banner = text.split("## Headline", 1)[0]
    assert "UNCONTAINED" in banner
    assert "reference/" in banner
    assert "hidden-tests/" in banner
    limits = text.split("## Method and limits", 1)[1]
    assert "Builder containment: cli-native (1 trial), sandbox (7 trials)." in limits
    assert "WARNING: 1 trial(s) ran without filesystem containment" in limits


def test_contained_builds_are_not_flagged(tmp_path: Path) -> None:
    rows = _base_records()
    for row in rows:
        row["isolation"] = "sandbox"
        row["host_repo_access"] = False
    text = _build(_make_run(tmp_path, rows))
    assert "UNCONTAINED" not in text
    assert "without filesystem containment" not in text
    assert "Builder containment: sandbox (8 trials)." in text


def test_containment_not_recorded_is_stated_without_a_banner(tmp_path: Path) -> None:
    text = _build(_make_run(tmp_path))
    assert "UNCONTAINED" not in text
    assert "Builder containment: not recorded (8 trials)." in text


def _errored_reviews_section(text: str) -> str:
    """Return the body of the report's "Invalid or errored reviews" section."""
    body = text.split("### Invalid or errored reviews", 1)[1]
    return body.split("###", 1)[0]


def test_launch_error_retried_by_a_rerun_is_not_listed(tmp_path: Path) -> None:
    run = _make_run(tmp_path)
    scores = {"A": dict.fromkeys(CRITERIA, 4), "B": dict.fromkeys(CRITERIA, 2)}
    retried = _review("t1-s1", "auditor_b", None, status="LAUNCH_ERROR")
    still_failing = _review("t1-s2", "auditor_b", None, status="LAUNCH_ERROR")
    _write_jsonl(
        run / "reviews.jsonl",
        [retried, still_failing, _review("t1-s1", "auditor_b", scores)],
    )
    section = _errored_reviews_section(_build(run))
    assert "t1-s1" not in section
    assert "t1-s2 auditor_b: LAUNCH_ERROR" in section


# --------------------------------------------------------------------------- #
# HIGH-01: review exclusions, leak consolidation, blinding checks
# --------------------------------------------------------------------------- #

GOOD = {"A": dict.fromkeys(CRITERIA, 4), "B": dict.fromkeys(CRITERIA, 2)}
STALE = {"A": dict.fromkeys(CRITERIA, 9), "B": dict.fromkeys(CRITERIA, 9)}


def _review_rows(run: Path) -> str:
    """Return the rubric table rows of the report."""
    return "\n".join(
        line for line in _build(run).splitlines() if line.startswith("| auditor_")
    )


@pytest.mark.parametrize(
    "change",
    [
        {"overall_status": "BLOCKED"},
        {"task_id": "t9"},
        {"model_id": "model-other"},
    ],
)
def test_blocked_or_mismatched_pairs_are_left_out_of_review_aggregates(
    tmp_path: Path, change: dict[str, object]
) -> None:
    rows = _base_records()
    for row in rows:
        if row["pair_id"] == "t1-s2" and row["arm"] == "baseline":
            row.update(change)
    run = _make_run(tmp_path, rows)
    finding = {
        "severity": "CRITICAL",
        "side": "A",
        "location": "src/stale.py:1",
        "evidence": "code",
        "description": "stale finding from an excluded pair",
    }
    _write_jsonl(
        run / "reviews.jsonl",
        [
            _review("t1-s1", "auditor_a", GOOD, guess={"side": "B"}),
            _review(
                "t1-s2",
                "auditor_a",
                STALE,
                guess={"side": "A"},
                findings=[finding],
                judged=[{**finding, "agreement": "agreed"}],
            ),
        ],
    )
    text = _build(run)
    assert "| auditor_a | correctness | 2.00 | 4.00 |" in text
    assert "9.00" not in _review_rows(run)
    assert "stale finding" not in text
    assert "- all: 0.0% (0/1)" in text
    assert (
        "1 pair(s) with a BLOCKED, missing, or mismatched arm are left out of "
        "the review sections" in text
    )


def test_sealed_leak_without_a_leak_review_row_is_excluded_and_listed_once(
    tmp_path: Path,
) -> None:
    run = _make_run(tmp_path)  # A is treatment in every pair
    sealed = run / "blind" / "t1-s2" / "sealed-mapping.json"
    mapping = json.loads(sealed.read_text())
    mapping["leaks"] = {"A": ["three-mutant"], "B": []}
    sealed.write_text(json.dumps(mapping))
    # Another pair has both a sealed leak and a LEAK review row.
    sealed2 = run / "blind" / "t2-s1" / "sealed-mapping.json"
    mapping2 = json.loads(sealed2.read_text())
    mapping2["leaks"] = {"A": [], "B": ["src/x.py: polyglot"]}
    sealed2.write_text(json.dumps(mapping2))
    leak = _leak("t2-s1", {"A": [], "B": ["src/x.py: polyglot"]})
    _write_jsonl(
        run / "reviews.jsonl",
        [
            _review("t1-s1", "auditor_a", GOOD, guess={"side": "A"}),
            _review("t1-s2", "auditor_a", STALE, guess={"side": "A"}),
            leak,
        ],
    )
    text = _build(run)
    assert "| auditor_a | correctness | 2.00 | 4.00 |" in text
    assert "9.00" not in _review_rows(run)
    assert "- all: 100.0% (1/1)" in text
    assert "LEAK pairs excluded from review: 2" in text
    assert "baseline 1, treatment 1" in text
    assert text.count("t1-s2: treatment side: three-mutant") == 1
    assert text.count("t2-s1: baseline side: src/x.py: polyglot") == 1
    assert text.count("three-mutant") == 1
    assert text.count("src/x.py: polyglot") == 1
    assert "Protocol text leaks found after blinding" not in text


def _guess_run(tmp_path: Path, right: int, total: int) -> str:
    """Build a report where ``right`` of ``total`` guesses named the treatment."""
    rows: list[dict[str, object]] = []
    records: list[dict[str, object]] = []
    for index in range(total):
        task, seed = f"g{index}", 1
        records += [_record(task, seed, arm) for arm in ("baseline", "treatment")]
        pair = f"{task}-s{seed}"
        side = "A" if index < right else "B"
        rows.append(_review(pair, "auditor_a", None, guess={"side": side}))
    run = _make_run(tmp_path, records)
    for index in range(total):
        pair = f"g{index}-s1"
        blind = run / "blind" / pair
        blind.mkdir(parents=True)
        (blind / "sealed-mapping.json").write_text(
            json.dumps({"pair_id": pair, "A": "treatment", "B": "baseline"})
        )
    _write_jsonl(run / "reviews.jsonl", rows)
    return _build(run)


def test_high_guess_accuracy_flags_blinding_as_confounded(tmp_path: Path) -> None:
    text = _guess_run(tmp_path / "high", 9, 10)
    assert "90.0% (9/10)" in text
    assert "WARNING: BLINDING CONFOUNDED" in text
    assert "binomial p = 0.0107" in text
    # The warning is also in the banner at the top of the report.
    head = text.split("## ", 1)[0]
    assert "BLINDING CONFOUNDED" in head
    text = _guess_run(tmp_path / "even", 5, 10)
    assert "50.0% (5/10)" in text
    assert "CONFOUNDED" not in text
    # Above 70% but not significant: 4 of 5 gives p = 0.1875.
    text = _guess_run(tmp_path / "small", 4, 5)
    assert "80.0% (4/5)" in text
    assert "CONFOUNDED" not in text


def test_strip_mode_is_reported_and_code_only_drops_test_scores(
    tmp_path: Path,
) -> None:
    run = _make_run(tmp_path)  # A is treatment in every pair
    for pair in ("t1-s1", "t1-s2"):
        sealed = run / "blind" / pair / "sealed-mapping.json"
        mapping = json.loads(sealed.read_text())
        mapping["strip_mode"] = "code-only"
        sealed.write_text(json.dumps(mapping))
    _write_jsonl(
        run / "reviews.jsonl",
        [
            _review("t1-s1", "auditor_a", GOOD),
            _review("t2-s1", "auditor_a", STALE),
        ],
    )
    text = _build(run)
    assert "- Blinding strip mode: code-only for 2 pair(s), standard for 2" in text
    # Only the standard-mode pair has a tests score (9 for both arms).
    assert "| auditor_a | tests | 9.00 | 9.00 |" in text
    assert "| auditor_a | correctness | 5.50 | 6.50 |" in text


# --- deep scan: which reviews and records count ---------------------------------


def test_pair_id_blocked_under_another_task_keeps_its_reviews_out(
    tmp_path: Path,
) -> None:
    rows = _base_records()
    # Reviews name only the pair id, so a blocked namesake makes it unusable.
    other = _record("t1", 1, "baseline", status="BLOCKED")
    other["task_id"] = "t9"
    run = _make_run(tmp_path, [*rows, other])
    _write_jsonl(
        run / "reviews.jsonl",
        [_review("t1-s1", "auditor_a", GOOD, guess={"side": "A"})],
    )
    text = _build(run)
    assert "1 pair(s) with a BLOCKED, missing, or mismatched arm" in text
    assert "No guesses recorded." in text


def test_two_auditors_of_one_pair_are_one_blinding_trial(tmp_path: Path) -> None:
    # Four pairs where both auditors are right and one where they disagree:
    # 9 of 10 guesses, but only 4 independent trials (p = 0.0625).
    records: list[dict[str, object]] = []
    reviews: list[dict[str, object]] = []
    for index in range(5):
        task = f"g{index}"
        records += [_record(task, 1, arm) for arm in ("baseline", "treatment")]
        second = "B" if index == 4 else "A"
        reviews += [
            _review(f"{task}-s1", "auditor_a", None, guess={"side": "A"}),
            _review(f"{task}-s1", "auditor_b", None, guess={"side": second}),
        ]
    run = _make_run(tmp_path, records)
    for index in range(5):
        blind = run / "blind" / f"g{index}-s1"
        blind.mkdir(parents=True)
        (blind / "sealed-mapping.json").write_text(
            json.dumps({"A": "treatment", "B": "baseline"})
        )
    _write_jsonl(run / "reviews.jsonl", reviews)
    text = _build(run)
    assert "90.0% (9/10)" in text
    assert "CONFOUNDED" not in text


def test_review_of_an_earlier_blinding_is_ignored(tmp_path: Path) -> None:
    run = _make_run(tmp_path)
    sealed = run / "blind" / "t1-s1" / "sealed-mapping.json"
    mapping = json.loads(sealed.read_text())
    sealed.write_text(json.dumps({**mapping, "blind_id": "new"}))
    old = _review("t1-s1", "auditor_a", STALE, guess={"side": "A"})
    old["blind_id"] = "old"
    _write_jsonl(run / "reviews.jsonl", [old])
    text = _build(run)
    assert "No guesses recorded." in text
    assert "| auditor_a | correctness |" not in text


def test_fallback_to_standard_stripping_is_reported(tmp_path: Path) -> None:
    run = _make_run(tmp_path)
    sealed = run / "blind" / "t1-s1" / "sealed-mapping.json"
    mapping = json.loads(sealed.read_text())
    mapping.update(
        strip_mode="standard",
        requested_strip_mode="code-only",
        strip_fallback=["treatment G4_tests: PASS became FAIL"],
    )
    sealed.write_text(json.dumps(mapping))
    text = _build(run)
    assert "code-only was asked for but 1 pair(s) fell back to standard" in text
    assert "- t1-s1: treatment G4_tests: PASS became FAIL" in text


def _section(text: str, title: str) -> str:
    """Return the report section that starts at ``## title``."""
    start = text.index(f"\n## {title}")
    end = text.find("\n## ", start + 1)
    return text[start : end if end > 0 else len(text)]


def _model_block(section: str, model: str) -> str:
    """Return the ``### model`` block of a section."""
    start = section.index(f"\n### {model}\n")
    end = section.find("\n### model-", start + 1)
    return section[start : end if end > 0 else len(section)]


def _two_model_run(tmp_path: Path) -> Path:
    """Two builder models on the same tasks, seeds, and pair ids.

    ``model-x`` puts the treatment on side A, ``model-y`` the baseline, so a
    mapping or review keyed by pair id alone would unblind the wrong arm.
    """
    run = tmp_path / "run"
    records: list[dict[str, object]] = []
    measurements: list[dict[str, object]] = []
    reviews: list[dict[str, object]] = []
    for model, treat_side in (("model-x", "A"), ("model-y", "B")):
        rows = (
            _base_records()
            if model == "model-x"
            else [
                _record(task, seed, arm)
                for task in TASKS
                for seed in SEEDS
                for arm in ("baseline", "treatment")
            ]
        )
        for row in rows:
            row["model_id"] = model
            base = row["arm"] == "baseline"
            row["edge_cases"] = (
                {"passed": 5 if base else 9, "total": 10}
                if model == "model-x"
                else {"passed": 2 if base else 3, "total": 10}
            )
            usage = row["usage"]
            assert isinstance(usage, dict)
            row["usage"] = {
                **usage,
                "cost_usd": 0.5 if model == "model-x" else 2.0,
            }
            row["gates"] = {"G4_tests": {"status": "PASS", "evidence": "ok"}}
        records += rows
        cpus = {"model-x": (10.0, 8.0), "model-y": (100.0, 50.0)}[model]
        for seed in SEEDS:
            for arm, cpu in zip(("baseline", "treatment"), cpus, strict=True):
                row = _measurement("t1", seed, arm, cpu * seed, 1000, 1.0)
                measurements.append({**row, "model_id": model})
        for task in TASKS:
            for seed in SEEDS:
                pair = f"{task}-s{seed}"
                base_side = "B" if treat_side == "A" else "A"
                mapping = {
                    "pair_id": pair,
                    "model_id": model,
                    "seed": seed,
                    treat_side: "treatment",
                    base_side: "baseline",
                    "leaks": {"A": [], "B": []},
                }
                blind = run / "blind" / model / pair
                blind.mkdir(parents=True)
                (blind / "sealed-mapping.json").write_text(json.dumps(mapping))
        # Every review scores and guesses side A, and finds a defect in it.
        severity = "HIGH" if model == "model-x" else "CRITICAL"
        scores = {"A": dict.fromkeys(CRITERIA, 4), "B": dict.fromkeys(CRITERIA, 2)}
        finding = {
            "side": "A",
            "severity": severity,
            "location": "a.py:1",
            "description": f"{model} defect",
        }
        for role in ("auditor_a", "auditor_b"):
            row = _review(
                "t1-s1",
                role,
                scores,
                guess={"side": "A", "confidence": 60},
                findings=[finding],
            )
            reviews.append({**row, "builder_model_id": model})
        judge = _review("t1-s1", "judge", None, judged=[finding])
        reviews.append({**judge, "builder_model_id": model})
    _write_jsonl(run / "records.jsonl", records)
    _write_jsonl(run / "measurements.jsonl", measurements)
    _write_jsonl(run / "reviews.jsonl", reviews)
    return run


def test_two_models_in_one_run_are_reported_apart_in_every_section(
    tmp_path: Path,
) -> None:
    text = _build(_two_model_run(tmp_path))
    head = _section(text, "Headline")
    assert "| baseline | 25.0% (1/4) |" in _model_block(head, "model-x")
    assert "| baseline | 100.0% (4/4) |" in _model_block(head, "model-y")
    edge = _section(text, "Edge cases")
    assert "| baseline | 50.0% (20/40) | 4 |" in _model_block(edge, "model-x")
    assert "| treatment | 90.0% (36/40) | 4 |" in _model_block(edge, "model-x")
    assert "| baseline | 20.0% (8/40) | 4 |" in _model_block(edge, "model-y")
    assert "| treatment | 30.0% (12/40) | 4 |" in _model_block(edge, "model-y")
    runtime = _section(text, "Runtime")
    # model-x: baseline 10, 20 -> 15.00; treatment 8, 16 -> 12.00.
    assert "| t1 | bench | cpu_s | 2 | 15.00 | 12.00 | -3.00 |" in _model_block(
        runtime, "model-x"
    )
    # model-y: baseline 100, 200 -> 150.00; treatment 50, 100 -> 75.00.
    assert "| t1 | bench | cpu_s | 2 | 150.00 | 75.00 | -75.00 |" in _model_block(
        runtime, "model-y"
    )
    scores = _section(text, "Review scores")
    # Side A is the treatment for model-x and the baseline for model-y.
    assert "| auditor_a | correctness | 2.00 | 4.00 |" in _model_block(
        scores, "model-x"
    )
    assert "| auditor_a | correctness | 4.00 | 2.00 |" in _model_block(
        scores, "model-y"
    )
    assert "- all: 100.0% (2/2)" in _model_block(scores, "model-x")
    assert "- all: 0.0% (0/2)" in _model_block(scores, "model-y")
    findings = _section(text, "Findings")
    x_find, y_find = (
        _model_block(findings, "model-x"),
        _model_block(findings, "model-y"),
    )
    assert "| HIGH | 0 | 1 |" in x_find
    assert "| CRITICAL | 0 | 0 |" in x_find
    assert "| CRITICAL | 1 | 0 |" in y_find
    assert "model-x defect" in x_find and "model-y defect" not in x_find
    assert "model-y defect" in y_find and "model-x defect" not in y_find
    cost = _section(text, "Cost")
    assert "| baseline | 4 | 400 |" in _model_block(cost, "model-x")
    assert "| $2.00 |" in _model_block(cost, "model-x")
    assert "| $8.00 |" in _model_block(cost, "model-y")
    assert "review without sealed mapping" not in text


def test_two_model_report_rebuilds_identically(tmp_path: Path) -> None:
    run = _two_model_run(tmp_path)
    assert report_mod.main(["--run-dir", str(run)]) == 0
    first = (run / "report.md").read_text(encoding="utf-8")
    shutil.rmtree(run / "blind")
    assert report_mod.main(["--run-dir", str(run)]) == 0
    assert (run / "report.md").read_text(encoding="utf-8") == first


def _read_rows(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_old_rows_go_to_the_model_without_its_own_mapping(tmp_path: Path) -> None:
    run = _two_model_run(tmp_path)
    # model-x now looks like a run from before pairs were keyed by model.
    for sealed in list((run / "blind" / "model-x").glob("*/sealed-mapping.json")):
        data = json.loads(sealed.read_text())
        del data["model_id"]
        old = run / "blind" / sealed.parent.name
        old.mkdir()
        (old / "sealed-mapping.json").write_text(json.dumps(data))
        sealed.unlink()
    rows = _read_rows(run / "reviews.jsonl")
    for row in rows:
        if row["builder_model_id"] == "model-x":
            del row["builder_model_id"]
    _write_jsonl(run / "reviews.jsonl", rows)
    text = _build(run)
    scores = _section(text, "Review scores")
    assert "- all: 100.0% (2/2)" in _model_block(scores, "model-x")
    assert "- all: 0.0% (0/2)" in _model_block(scores, "model-y")
    assert "review without sealed mapping" not in text


def test_review_no_model_can_claim_is_listed_not_counted(tmp_path: Path) -> None:
    run = _two_model_run(tmp_path)
    rows = _read_rows(run / "reviews.jsonl")
    for row in rows:
        del row["builder_model_id"]
    _write_jsonl(run / "reviews.jsonl", rows)
    text = _build(run)
    assert "t1-s1 auditor_a: review without sealed mapping" in text
    for model in ("model-x", "model-y"):
        block = _model_block(_section(text, "Review scores"), model)
        assert "No guesses recorded." in block


def test_non_default_builder_caps_are_stated_and_repeatable(tmp_path: Path) -> None:
    rows = _base_records()
    for row in rows:
        row["max_turns"] = 5
        row["allowed_tools"] = "Read,Write,Edit,Glob,Grep"
        row["baseline_gates_mode"] = "minimal"

    text = _build(_make_run(tmp_path, rows))

    limits = text.split("## Method and limits", 1)[1].split("## Rerun kit", 1)[0]
    assert (
        "Builder caps: max turns 5, tools Read,Write,Edit,Glob,Grep, "
        "baseline gates minimal (8 trials)."
    ) in limits
    assert "treatment arm still saw the full gates" in limits
    kit = text.split("## Rerun kit", 1)[1]
    assert "--max-turns 5 --allowed-tools Read,Write,Edit,Glob,Grep" in kit
    assert "run-ab-suite.py --baseline-gates-mode minimal" in kit


def test_trials_with_different_caps_are_flagged(tmp_path: Path) -> None:
    rows = _base_records()
    rows[0]["max_turns"] = 5

    text = _build(_make_run(tmp_path, rows))

    assert "Builder caps: default (7 trials); max turns 5 (1 trial)." in text
    assert "WARNING: trials ran under different builder caps" in text


def test_default_runs_say_nothing_about_caps(tmp_path: Path) -> None:
    text = _build(_make_run(tmp_path))

    assert "Builder caps" not in text
    assert "--max-turns" not in text


def test_duplicate_ok_reviews_keep_the_last_and_are_listed(tmp_path: Path) -> None:
    run = _make_run(tmp_path)  # A is treatment in every pair
    first = {"A": dict.fromkeys(CRITERIA, 1), "B": dict.fromkeys(CRITERIA, 1)}
    last = {"A": dict.fromkeys(CRITERIA, 4), "B": dict.fromkeys(CRITERIA, 2)}
    _write_jsonl(
        run / "reviews.jsonl",
        [_review("t1-s1", "auditor_a", first), _review("t1-s1", "auditor_a", last)],
    )
    text = _build(run)
    assert "| auditor_a | correctness | 2.00 | 4.00 |" in text
    assert "1 duplicate OK review row(s)" in text
    assert "t1-s1 auditor_a" in text


def test_non_finite_and_oversized_numbers_are_ignored(tmp_path: Path) -> None:
    rows = _base_records()
    rows[0]["usage"] = {
        "cost_usd": 0.5,
        "input_tokens": float("nan"),
        "output_tokens": 10**400,
        "calls": float("inf"),
    }
    text = _build(_make_run(tmp_path, rows))
    # rows[0] is baseline: the other three trials still add up.
    assert "| baseline | 4 | 300 | not recorded | 150 | 6 | $2.00 |" in text


def test_builder_usage_table_charges_unknown_costs_like_the_stage_table(
    tmp_path: Path,
) -> None:
    rows = _base_records()  # 8 trials at $0.50 each; rows[0] is baseline
    rows[0]["usage"] = None
    rows.append(dict(rows[1]))  # a billed duplicate of a treatment trial
    run = _make_run(tmp_path, rows)
    text: str = report_mod.build_report(run, unknown_trial_usd=2.0)
    # 8 x $0.50 + 1 unknown x $2.00 = $6.00 = $3.50 baseline + $2.50 treatment.
    assert "| build (trial records) | $6.00 ($2.00 estimated) |" in text
    assert "| $3.50 (1 unknown at $2.00) |" in text
    assert "| $2.50 |" in text
    assert "duplicate records count in both tables" in text


def test_uncontrolled_temperature_is_accepted_and_disclosed(tmp_path: Path) -> None:
    grader = load_script("grade-eval.py")
    task_dir = REPO_ROOT / "evals" / "tasks" / "10a-sql-sqlite-ledger"
    record = grader.grade_submission(
        task_dir, task_dir / "reference", arm="reference", root=REPO_ROOT
    )
    assert record["temperature"] is None
    assert grader.validate_record_invariants(record) == []
    assert grader.validate_record_invariants({**record, "temperature": 3.0})
    schema = json.loads((REPO_ROOT / "evals" / "run-config.schema.json").read_text())
    assert "null" in schema["properties"]["temperature"]["type"]

    rows = [{**row, "temperature": None} for row in _base_records()]
    text = _build(_make_run(tmp_path, rows))
    assert "- Sampling temperature: not controlled" in text
    old = [{**row, "temperature": 0.0} for row in _base_records()]
    text = _build(_make_run(tmp_path / "old", old))
    assert "- Sampling temperature: recorded as 0.0" in text


def test_means_stage_times_headline_note_and_a_rerun_that_matches(
    tmp_path: Path,
) -> None:
    rows = [{**row, "wall_seconds": 90.0} for row in _base_records()]
    run = _make_run(tmp_path / "my runs", rows)  # outside the repo, with a space
    ledger = [
        {"stage": "review", "cost_usd": 0.2, "estimated": False, "duration_s": 60},
        {"stage": "review", "cost_usd": 0.4, "estimated": False, "duration_s": 30},
        {"stage": "judge", "cost_usd": 0.5, "estimated": False},
    ]
    _write_jsonl(run / "spend.jsonl", ledger)
    measured = [
        {**_measurement("t1", 1, arm, 1.0, 10.0, 5.0), "elapsed_s": 6.0}
        for arm in ("baseline", "treatment")
    ]
    _write_jsonl(run / "measurements.jsonl", measured)
    script = str(REPO_ROOT / "scripts" / "build-uplift-report.py")
    note = "Deviation: one task\nran at the hardest setting, isn't it."
    subprocess.run(
        [sys.executable, script, "--run-dir", str(run), "--headline-note", note],
        check=True,
        capture_output=True,
    )
    first = (run / "report.md").read_bytes()
    text = first.decode("utf-8")

    headline = text.split("## Headline")[1]
    assert headline.startswith(
        "\n\nDeviation: one task ran at the hardest setting, isn't it.\n"
    )
    assert "| build (trial records) | $4.00 | 8 | $0.50 |" in text
    assert "| review | $0.60 | 2 | $0.30 |" in text
    assert "| judge | $0.50 | 1 | $0.50 |" in text
    assert "| build | 8 of 8 | 12.0 min |" in text
    assert "| measure | 2 of 2 | 0.2 min |" in text
    assert "| review | 2 of 2 | 1.5 min |" in text
    assert "| judge | 0 of 1 | not recorded |" in text

    kit = text.split("Rebuild this report from the raw data with:")[1]
    command = kit.split("```sh\n")[1].split("\n```")[0]
    (run / "report.md").unlink()
    interpreter_dir = str(Path(sys.executable).parent)
    subprocess.run(
        ["/bin/sh", "-c", command],
        check=True,
        capture_output=True,
        cwd=REPO_ROOT,
        env={**os.environ, "PATH": f"{interpreter_dir}:{os.environ['PATH']}"},
    )
    assert (run / "report.md").read_bytes() == first


def test_one_sided_measurement_is_listed_as_skipped(tmp_path: Path) -> None:
    run = _make_run(tmp_path)
    _write_jsonl(
        run / "measurements.jsonl",
        [_measurement("t1", 1, "treatment", 1.0, 10.0, 5.0)],
    )
    text = _build(run)
    assert "- t1 bench t1-s1: only treatment measured OK" in text


def test_runtime_section_shows_gpu_time_beside_gpu_memory(tmp_path: Path) -> None:
    run = _make_run(tmp_path)
    rows = []
    for arm, busy, mib in (("baseline", 40.0, 512.0), ("treatment", 25.0, 256.0)):
        row = _measurement("t1", 1, arm, 1.0, 1000, 100.0)
        row["gpu_time_ms"] = {"median": busy, "min": busy, "max": busy}
        row["gpu_mem_mib"] = {"median": mib, "min": mib, "max": mib}
        rows.append(row)
    _write_jsonl(run / "measurements.jsonl", rows)
    text = _build(run)
    assert "| t1 | bench | gpu_time_ms | 1 | 40.00 | 25.00 | -15.00 |" in text
    assert "| t1 | bench | gpu_mem_mib | 1 | 512.00 | 256.00 | -256.00 |" in text


@pytest.mark.parametrize("bad", [-5.0, float("nan"), float("inf"), "40", None])
def test_invalid_gpu_time_is_left_out_of_the_runtime_table(
    tmp_path: Path, bad: object
) -> None:
    run = _make_run(tmp_path)
    rows = []
    for arm, busy in (("baseline", bad), ("treatment", 25.0)):
        row = _measurement("t1", 1, arm, 1.0, 1000, 100.0)
        row["gpu_time_ms"] = {"median": busy, "min": busy, "max": busy}
        rows.append(row)
    _write_jsonl(run / "measurements.jsonl", rows)
    text = _build(run)
    assert "| t1 | bench | cpu_s |" in text
    assert "| t1 | bench | gpu_time_ms |" not in text
