"""Statistical analyzer for The Polyglot Protocol A/B eval JSONL results.

Validates JSONL records emitted by ``scripts/grade-eval.py`` and
``scripts/run-trial.py``, excludes ``BLOCKED`` records from uplift calculations,
and reports per-cohort/per-arm pass@1, final pass rate, mean ± stddev gate
scores, and paired uplift.

Baseline and treatment records are paired by their shared ``pair_id`` (as
written by ``scripts/run-ab-suite.py``), never by position, so a dropped or
``BLOCKED`` trial removes only its own pair. Two records for the same
``(cohort, model_id, arm, pair_id)`` mean the file mixes runs and are rejected.
Seeds within a task are not independent, so the uplift summary also reports a
task-clustered bootstrap 95% confidence interval and a sign test on per-task
mean deltas next to the per-pair sign test.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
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

PAIRED_ARMS: tuple[str, str] = ("baseline", "treatment")
BOOTSTRAP_ITERATIONS = 5000
BOOTSTRAP_SEED = 0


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


def clustered_bootstrap_ci(
    deltas_by_task: dict[str, list[float]],
    *,
    iterations: int = BOOTSTRAP_ITERATIONS,
    seed: int = BOOTSTRAP_SEED,
) -> tuple[float, float] | None:
    """Estimate a 95% CI for the mean paired delta, resampling whole tasks.

    Resampling tasks (clusters) instead of individual pairs keeps correlated
    seeds of one task together, so a single easy or hard task cannot make the
    interval look tighter than the evidence supports.

    Args:
        deltas_by_task: Paired ``treatment - baseline`` deltas keyed by task.
        iterations: Bootstrap resamples (deterministic for a given ``seed``).
        seed: Seed for the resampling PRNG.

    Returns:
        ``(low, high)`` percentile bounds, or ``None`` with fewer than 2 tasks.

    Raises:
        None.

    Time complexity:
        O(I * N), where I is ``iterations`` and N is the paired-delta count.

    Space complexity:
        O(I + N).
    """
    clusters = [deltas for _, deltas in sorted(deltas_by_task.items()) if deltas]
    k = len(clusters)
    if k < 2:
        return None
    rng = random.Random(seed)  # noqa: S311 - statistical resampling, not crypto
    means: list[float] = []
    for _ in range(iterations):
        total = 0.0
        count = 0
        for _ in range(k):
            cluster = clusters[rng.randrange(k)]
            total += sum(cluster)
            count += len(cluster)
        means.append(total / count)
    means.sort()
    low = means[int(0.025 * iterations)]
    high = means[min(iterations - 1, int(0.975 * iterations))]
    return low, high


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


def _paired_uplift(
    by_pair: dict[tuple[str, str, str], dict[str, tuple[str, float]]],
    missing_pair_id: int,
) -> tuple[list[dict[str, object]], int]:
    """Join baseline/treatment by ``pair_id``; return uplift rows and unpaired count.

    Raises:
        ValueError: If one ``pair_id`` joins records from different tasks.
    """
    deltas_by_model: dict[tuple[str, str], dict[str, list[float]]] = defaultdict(
        lambda: defaultdict(list)
    )
    unpaired = missing_pair_id
    for (cohort, model_id, pair_id), arms in by_pair.items():
        if set(arms) != set(PAIRED_ARMS):
            unpaired += len(arms)
            continue
        base_task, base_score = arms["baseline"]
        treat_task, treat_score = arms["treatment"]
        if base_task != treat_task:
            msg = (
                f"pair_id {pair_id!r} joins different tasks "
                f"({base_task!r} vs {treat_task!r})"
            )
            raise ValueError(msg)
        deltas_by_model[(cohort, model_id)][base_task].append(treat_score - base_score)

    paired_uplift: list[dict[str, object]] = []
    for (cohort, model_id), by_task in sorted(deltas_by_model.items()):
        deltas = [d for task in sorted(by_task) for d in by_task[task]]
        wins = sum(1 for d in deltas if d > 0)
        losses = sum(1 for d in deltas if d < 0)
        ties = sum(1 for d in deltas if d == 0)
        task_means = [statistics.fmean(v) for v in by_task.values()]
        task_wins = sum(1 for m in task_means if m > 0)
        task_losses = sum(1 for m in task_means if m < 0)
        ci = clustered_bootstrap_ci(by_task)
        paired_uplift.append(
            {
                "cohort": cohort,
                "model_id": model_id,
                "paired_trials": len(deltas),
                "tasks": len(by_task),
                "mean_delta": round(statistics.fmean(deltas), 4),
                "mean_delta_ci95": (
                    None if ci is None else [round(ci[0], 4), round(ci[1], 4)]
                ),
                "wins": wins,
                "losses": losses,
                "ties": ties,
                "sign_test_p_value": round(exact_two_sided_sign_test(wins, losses), 4),
                "task_sign_test_p_value": round(
                    exact_two_sided_sign_test(task_wins, task_losses), 4
                ),
            }
        )

    return paired_uplift, unpaired


def summarize_records(records: list[dict[str, object]]) -> dict[str, object]:
    """Compute per-(cohort, model_id, arm) metrics and paired uplift summaries.

    Args:
        records: List of validated JSONL evaluation records.

    Returns:
        Structured summary dictionary containing ``groups``, ``paired_uplift``,
        and ``unpaired_records`` (paired-arm records with no partner).

    Raises:
        ValueError: If two records share ``(cohort, model_id, arm, pair_id)``,
            which means the input mixes more than one run.

    Time complexity:
        O(N), where N is total record count.

    Space complexity:
        O(N).
    """
    by_group: dict[tuple[str, str, str], list[dict[str, object]]] = defaultdict(list)
    # (cohort, model_id, pair_id) -> arm -> (task_id, score)
    by_pair: dict[tuple[str, str, str], dict[str, tuple[str, float]]] = defaultdict(
        dict
    )
    blocked_count = 0
    missing_pair_id = 0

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
        if arm not in PAIRED_ARMS:
            continue
        raw_pair_id = rec.get("pair_id")
        if raw_pair_id is None or str(raw_pair_id) == "":
            missing_pair_id += 1
            continue
        pair_id = str(raw_pair_id)
        arms_for_pair = by_pair[(cohort, model_id, pair_id)]
        if arm in arms_for_pair:
            msg = (
                f"duplicate {arm!r} record for pair_id {pair_id!r} "
                f"({cohort}, {model_id}); the input mixes more than one run. "
                "Analyze each run's JSONL file separately."
            )
            raise ValueError(msg)
        applicable = max(1, int(str(rec["applicable_gates"])))
        score = int(str(rec["passed_gates"])) / applicable
        arms_for_pair[arm] = (task_id, score)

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

    paired_uplift, unpaired = _paired_uplift(by_pair, missing_pair_id)

    return {
        "total_records": len(records),
        "excluded_blocked": blocked_count,
        "unpaired_records": unpaired,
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
    try:
        summary = summarize_records(load_records(args.results))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(summary, indent=2))
        return 0

    print(
        f"Analyzed {summary['total_records']} record(s) "
        f"(excluded {summary['excluded_blocked']} BLOCKED, "
        f"{summary['unpaired_records']} unpaired)."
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
    raw_uplift = summary["paired_uplift"]
    if isinstance(raw_uplift, list) and raw_uplift:
        print(
            "\n| Cohort | Model | Pairs | Tasks | Mean Delta | 95% CI (task bootstrap) "
            "| W/L/T | Sign p (pairs) | Sign p (tasks) |"
        )
        print("|---|---|---:|---:|---:|---|---|---:|---:|")
        for u in raw_uplift:
            ci = u["mean_delta_ci95"]
            ci_text = (
                "n/a (< 2 tasks)" if ci is None else f"[{ci[0]:+.3f}, {ci[1]:+.3f}]"
            )
            print(
                f"| {u['cohort']} | {u['model_id']} | {u['paired_trials']} "
                f"| {u['tasks']} | {u['mean_delta']:+.3f} | {ci_text} "
                f"| {u['wins']}/{u['losses']}/{u['ties']} "
                f"| {u['sign_test_p_value']:.4f} | {u['task_sign_test_p_value']:.4f} |"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
