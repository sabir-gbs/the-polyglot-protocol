"""Tests for ``scripts/uplift-spend.py``, the shared campaign spend total."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT, load_script

spend = load_script("uplift-spend.py")


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    """Write ``rows`` as JSON Lines to ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _usage(cost: float | None) -> dict[str, object]:
    return {
        "cost_usd": cost,
        "input_tokens": 1,
        "output_tokens": 1,
        "duration_ms": 1,
        "calls": 1,
    }


def _ledger(stage: str, cost: float, *, estimated: bool = False) -> dict[str, object]:
    return {
        "stage": stage,
        "role": stage,
        "model_id": "m",
        "cost_usd": cost,
        "estimated": estimated,
    }


def _two_runs(tmp_path: Path) -> tuple[Path, Path]:
    first = tmp_path / "tune-1"
    _write_jsonl(
        first / "records.jsonl",
        [
            {"pair_id": "a", "usage": _usage(0.5)},
            {"pair_id": "b", "usage": None},  # unknown: ceiling
            {"pair_id": "c", "usage": _usage(None)},  # unknown: ceiling
        ],
    )
    _write_jsonl(
        first / "records.crashed.jsonl",
        [{"pair_id": "d", "usage": _usage(0.25)}, {"pair_id": "e", "usage": None}],
    )
    _write_jsonl(
        first / "spend.jsonl",
        [
            _ledger("review", 0.75, estimated=True),
            _ledger("judge", 2.0),
            # Builds are counted from records; a build ledger row is ignored.
            _ledger("build", 99.0),
        ],
    )
    second = tmp_path / "pilot"
    _write_jsonl(second / "records.jsonl", [{"pair_id": "f", "usage": _usage(1.0)}])
    _write_jsonl(second / "spend.jsonl", [_ledger("review", 0.5)])
    return first, second


def test_campaign_total_sums_records_crashed_and_ledger_across_run_dirs(
    tmp_path: Path,
) -> None:
    first, second = _two_runs(tmp_path)
    # first: 0.5 + 2 x 2.0 + 0.25 + 1 x 2.0 + 0.75 + 2.0 = 9.5; second: 1.5.
    assert spend.campaign_total([first, second], 2.0) == pytest.approx(11.0)
    # The same run dir named twice is counted once.
    assert spend.campaign_total([first, second, first], 2.0) == pytest.approx(11.0)


def test_run_spend_breaks_the_total_down(tmp_path: Path) -> None:
    first, _ = _two_runs(tmp_path)
    run = spend.run_spend(first, 2.0)
    assert run["builds_usd"] == pytest.approx(4.5)
    assert run["builds_unknown"] == 2
    assert run["crashed_usd"] == pytest.approx(2.25)
    assert run["crashed_unknown"] == 1
    assert run["ledger_confirmed"] == {"judge": pytest.approx(2.0)}
    assert run["ledger_estimated"] == {"review": pytest.approx(0.75)}
    assert run["ignored_build_rows"] == 1
    assert run["total_usd"] == pytest.approx(9.5)


def test_missing_run_dir_spends_nothing(tmp_path: Path) -> None:
    assert spend.campaign_total([tmp_path / "not-started"], 1.0) == 0.0


def test_malformed_ledger_cost_is_rejected(tmp_path: Path) -> None:
    _write_jsonl(tmp_path / "spend.jsonl", [{"stage": "review", "cost_usd": "x"}])
    with pytest.raises(ValueError, match="cost_usd"):
        spend.campaign_total([tmp_path], 1.0)


def test_listed_run_dirs_must_exist(tmp_path: Path) -> None:
    # A mistyped tuning dir would otherwise add $0 to the campaign total.
    real = tmp_path / "tune-1"
    real.mkdir()
    spend.require_run_dirs([real])
    with pytest.raises(ValueError, match="tune-l"):
        spend.require_run_dirs([real, tmp_path / "tune-l"])
    a_file = tmp_path / "records.jsonl"
    a_file.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="not a directory"):
        spend.require_run_dirs([a_file])


@pytest.mark.parametrize("cost", [float("nan"), float("inf"), -0.5])
def test_trial_cost_that_is_not_finite_or_is_negative_is_charged_the_ceiling(
    tmp_path: Path, cost: float
) -> None:
    run = tmp_path / "run"
    _write_jsonl(
        run / "records.jsonl",
        [{"pair_id": "a", "usage": _usage(cost)}, {"pair_id": "b", "usage": _usage(1)}],
    )
    result = spend.run_spend(run, 2.0)
    assert result["builds_unknown"] == 1
    assert result["total_usd"] == pytest.approx(3.0)


@pytest.mark.parametrize("cost", [float("nan"), float("inf"), -0.5])
def test_ledger_cost_that_is_not_finite_or_is_negative_is_an_error(
    tmp_path: Path, cost: float
) -> None:
    run = tmp_path / "run"
    _write_jsonl(run / "spend.jsonl", [_ledger("review", cost)])
    with pytest.raises(ValueError, match="cost_usd"):
        spend.run_spend(run, 1.0)


def _spend_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "uplift-spend.py"), *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_cli_prints_the_run_and_campaign_totals(tmp_path: Path) -> None:
    first, second = _two_runs(tmp_path)
    proc = _spend_cli(
        *("--run-dir", str(first), "--budget-run-dirs", str(second)),
        *("--unknown-trial-usd", "2"),
    )

    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["run"] == spend.run_spend(first, 2.0)
    assert data["run"]["total_usd"] == pytest.approx(9.5)
    assert data["campaign_total_usd"] == pytest.approx(11.0)


def test_cli_charges_the_default_ceiling_without_earlier_dirs(tmp_path: Path) -> None:
    first, _ = _two_runs(tmp_path)
    data = json.loads(_spend_cli("--run-dir", str(first)).stdout)

    # 0.5 + 2 x 1.0 + 0.25 + 1 x 1.0 + 0.75 + 2.0
    assert data["campaign_total_usd"] == pytest.approx(6.5)
    assert data["run"]["total_usd"] == pytest.approx(6.5)


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (("--run-dir", "{tmp}/typo"), "--run-dir: not a directory: {tmp}/typo"),
        (
            ("--run-dir", "{tmp}", "--budget-run-dirs", "{tmp}/gone"),
            "run dir does not exist: {tmp}/gone",
        ),
        (
            ("--run-dir", "{tmp}", "--unknown-trial-usd", "nan"),
            "--unknown-trial-usd must be a finite number >= 0",
        ),
    ],
)
def test_cli_rejects_bad_input(
    tmp_path: Path, extra: tuple[str, ...], message: str
) -> None:
    proc = _spend_cli(*(arg.format(tmp=tmp_path) for arg in extra))

    assert proc.returncode == 2, proc.stdout
    assert message.format(tmp=tmp_path) in proc.stderr
    assert "Traceback" not in proc.stderr
    assert proc.stdout == ""


@pytest.mark.parametrize("content", [b"{not json\n", b"\xff\n"])
def test_cli_reports_an_unreadable_records_file(tmp_path: Path, content: bytes) -> None:
    (tmp_path / "records.jsonl").write_bytes(content)
    proc = _spend_cli("--run-dir", str(tmp_path))

    assert proc.returncode == 2, proc.stdout
    assert proc.stderr.startswith("error: "), proc.stderr
    assert "Traceback" not in proc.stderr
