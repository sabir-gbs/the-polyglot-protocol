"""Tests for ``scripts/uplift-spend.py``, the shared campaign spend total."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import load_script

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
