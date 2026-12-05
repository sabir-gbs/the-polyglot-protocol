"""Statistical analyzer for The Polyglot Protocol A/B eval JSONL results.

Validates JSONL records emitted by ``scripts/grade-eval.py`` and
``scripts/run-trial.py``, excludes ``BLOCKED`` records from uplift calculations,
and reports per-cohort/per-arm pass@1, final pass rate, mean ± stddev gate
scores, paired uplift deltas, and exact two-sided sign-test p-values.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path

REQUIRED_RECORD_KEYS: frozenset[str] = frozenset(
    {
        "task_id",
        "arm",
        "model_id",
        "provider",
        "cohort",
        "overall_status",
        "passed_gates",
        "applicable_gates",
        "initial_attempt_passed",
        "repair_iterations",
        "gates",
    }
)


def exact_two_sided_sign_test(wins: int, losses: int) -> float:
    """Compute exact two-sided binomial sign-test p-value for paired wins/losses.

    Args:
        wins: Number of pairs where treatment strictly outperformed baseline.
        losses: Number of pairs where baseline strictly outperformed treatment.

    Returns:
        Two-sided p-value in ``[0.0, 1.0]`` (``1.0`` when ``wins + losses == 0``).

    Raises:
        None.

    Time complexity:
        O(N), where N = ``wins + losses``.

    Space complexity:
        O(1).
    """
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    tail = float(sum(math.comb(n, i) for i in range(k + 1))) / float(2**n)
    return min(1.0, 2.0 * tail)


def load_records(path: Path) -> list[dict[str, object]]:
    """Read and validate JSONL evaluation records from ``path``.

    Args:
        path: Path to a JSONL file written by ``grade-eval.py`` or ``run-trial.py``.

    Returns:
        List of parsed JSON dictionaries.

    Raises:
        ValueError: If a line is invalid JSON or misses required keys.

    Time complexity:
        O(N * K), where N is record count and K is key count.

    Space complexity:
        O(N).
    """
    records: list[dict[str, object]] = []
    for line_no, raw in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        stripped = raw.strip()
        if not stripped:
            continue
        parsed = json.loads(stripped)
        if not isinstance(parsed, dict):
            msg = f"{path}:{line_no}: expected JSON object"
            raise ValueError(msg)
        missing = sorted(REQUIRED_RECORD_KEYS - set(parsed.keys()))
        if missing:
            msg = f"{path}:{line_no}: missing required keys {missing}"
            raise ValueError(msg)
        records.append(parsed)
    return records


def summarize_records(records: list[dict[str, object]]) -> dict[str, object]:
    """Compute per-(cohort, model_id, arm) metrics and paired uplift summaries.

    Args:
        records: List of validated JSONL evaluation records.

    Returns:
        Structured summary dictionary containing ``groups`` and ``paired_uplift``.

    Raises:
        None.

    Time complexity:
        O(N), where N is total record count.

    Space complexity:
        O(N).
    """
    by_group: dict[tuple[str, str, str], list[dict[str, object]]] = defaultdict(list)
    by_pair_key: dict[tuple[str, str, str], dict[str, list[float]]] = defaultdict(
        lambda: {"baseline": [], "treatment": []}
    )
    blocked_count = 0

    for rec in records:
        status = str(rec["overall_status"])
        if status == "BLOCKED":
            blocked_count += 1
            continue
        cohort = str(rec["cohort"])
        model_id = str(rec["model_id"])
        arm = str(rec["arm"])
        task_id = str(rec["task_id"])
        by_group[(cohort, model_id, arm)].append(rec)
        if arm in {"baseline", "treatment"}:
            applicable = max(1, int(str(rec["applicable_gates"])))
            score = int(str(rec["passed_gates"])) / applicable
            by_pair_key[(cohort, model_id, task_id)][arm].append(score)

    groups: list[dict[str, object]] = []
    for (cohort, model_id, arm), items in sorted(by_group.items()):
        scores = [
            int(str(r["passed_gates"])) / max(1, int(str(r["applicable_gates"])))
            for r in items
        ]
        pass1 = sum(
            1
            for r in items
            if int(str(r["initial_attempt_passed"]))
            >= max(1, int(str(r["applicable_gates"])))
        )
        final_pass = sum(1 for r in items if str(r["overall_status"]) == "PASS")
        mean_score = statistics.fmean(scores)
        std_score = statistics.stdev(scores) if len(scores) >= 2 else 0.0
        groups.append(
            {
                "cohort": cohort,
                "model_id": model_id,
                "arm": arm,
                "n": len(items),
                "pass_at_1": round(pass1 / len(items), 4),
                "final_pass_rate": round(final_pass / len(items), 4),
                "mean_gate_score": round(mean_score, 4),
                "stddev_gate_score": round(std_score, 4),
            }
        )

    paired_deltas: dict[tuple[str, str], list[float]] = defaultdict(list)
    for (cohort, model_id, _task_id), arms in by_pair_key.items():
        pair_n = min(len(arms["baseline"]), len(arms["treatment"]))
        for idx in range(pair_n):
            paired_deltas[(cohort, model_id)].append(
                arms["treatment"][idx] - arms["baseline"][idx]
            )

    paired_uplift: list[dict[str, object]] = []
    for (cohort, model_id), deltas in sorted(paired_deltas.items()):
        wins = sum(1 for d in deltas if d > 0)
        losses = sum(1 for d in deltas if d < 0)
        ties = sum(1 for d in deltas if d == 0)
        paired_uplift.append(
            {
                "cohort": cohort,
                "model_id": model_id,
                "paired_trials": len(deltas),
                "mean_delta": round(statistics.fmean(deltas), 4),
                "wins": wins,
                "losses": losses,
                "ties": ties,
                "sign_test_p_value": round(exact_two_sided_sign_test(wins, losses), 4),
            }
        )

    return {
        "total_records": len(records),
        "excluded_blocked": blocked_count,
        "groups": groups,
        "paired_uplift": paired_uplift,
    }


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for ``analyze-results.py``."""
    parser = argparse.ArgumentParser(
        description="Analyze paired A/B benchmark JSONL results."
    )
    parser.add_argument(
        "results",
        type=Path,
        help="Path to JSONL file emitted by grade-eval.py or run-trial.py",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON instead of Markdown summary",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for analyzing benchmark JSONL files."""
    args = build_parser().parse_args(argv)
    summary = summarize_records(load_records(args.results))
    if args.json:
        print(json.dumps(summary, indent=2))
        return 0

    print(
        f"Analyzed {summary['total_records']} record(s) "
        f"(excluded {summary['excluded_blocked']} BLOCKED)."
    )
    print("\n| Cohort | Model | Arm | N | pass@1 | Final Pass | Mean ± Stddev |")
    print("|---|---|---|---:|---:|---:|---:|")
    raw_groups = summary["groups"]
    if isinstance(raw_groups, list):
        for g in raw_groups:
            print(
                f"| {g['cohort']} | {g['model_id']} | {g['arm']} | {g['n']} "
                f"| {g['pass_at_1']:.2%} | {g['final_pass_rate']:.2%} "
                f"| {g['mean_gate_score']:.3f} ± {g['stddev_gate_score']:.3f} |"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
