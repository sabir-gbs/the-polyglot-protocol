#!/usr/bin/env python3
"""Build the protocol uplift benchmark report from a run directory.

Reads ``records.jsonl``, ``measurements.jsonl``, ``reviews.jsonl``,
``spend.jsonl``, and ``blind/<pair_id>/sealed-mapping.json`` under a run
directory (all but the records are optional) and writes ``report.md`` next to
them. The report is a pure function of those files: rebuilding it from the
same raw data gives the same bytes.

Pairs are joined by ``pair_id``. A pair with a ``BLOCKED`` arm or a missing
arm is excluded from the uplift but always listed under "Method and limits"
with its reason; a pair whose build failed stays in the uplift as a failure
and is listed too. A pair with a ``LEAK`` review record (its blinded copies
revealed their arm) is excluded from the review sections and counted per arm.
Runtime and KPI comparisons use only pairs where both arms passed ``G4``, and
each measurement's median over its repeats. Total spend adds builder usage
from ``records.jsonl`` (a trial with unknown cost is charged
``--unknown-trial-usd``), crashed trials from ``records.crashed.jsonl``, and
the review ledger ``spend.jsonl``. With ``--budget-run-dirs`` (earlier run
dirs of the campaign, each of which must exist) the report also states the
campaign total that the ``--budget-usd`` caps count.

Usage:
    python3 scripts/build-uplift-report.py --run-dir evals/results/<run-name>
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import statistics
import sys
from collections import defaultdict
from collections.abc import Callable
from functools import partial
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
ARMS: tuple[str, str] = ("baseline", "treatment")
CRITERIA: tuple[str, ...] = (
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
SEVERITIES: tuple[str, ...] = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
AUDITOR_ROLES: tuple[str, str] = ("auditor_a", "auditor_b")
TOP_FINDINGS = 10
DISAGREEMENT_GAP = 2

Record = dict[str, object]
PairKey = tuple[str, str, str]


def _load_sibling(script_name: str, root: Path = ROOT) -> ModuleType:
    """Dynamically load a sibling stdlib script under ``scripts/``."""
    path = root / "scripts" / script_name
    spec = importlib.util.spec_from_file_location(
        script_name.removesuffix(".py").replace("-", "_"), path
    )
    if spec is None or spec.loader is None:
        msg = f"cannot load sibling script: {path}"
        raise RuntimeError(msg)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_analyze = _load_sibling("analyze-results.py")
_spend = _load_sibling("uplift-spend.py")
DEFAULT_UNKNOWN_TRIAL_USD = float(_spend.DEFAULT_UNKNOWN_TRIAL_USD)


def _read_jsonl(path: Path) -> list[Record]:
    """Read JSON Lines from ``path``; a missing file is an empty list.

    Args:
        path: File to read.

    Returns:
        One dict per non-blank line.

    Raises:
        ValueError: If a line is not a JSON object.

    Time complexity:
        O(F), where F is the file size.

    Space complexity:
        O(F).
    """
    if not path.is_file():
        return []
    rows: list[Record] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict):
            msg = f"{path}:{number}: expected a JSON object"
            raise ValueError(msg)
        rows.append(row)
    return rows


def _str(value: object, default: str = "") -> str:
    """Return ``value`` when it is a string, else ``default``."""
    return value if isinstance(value, str) else default


def _num(value: object) -> float | None:
    """Return ``value`` as a float when it is a real number, else ``None``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _dict(value: object) -> Record:
    """Return ``value`` when it is a dict, else an empty dict."""
    return value if isinstance(value, dict) else {}


def _pct(passed: int, total: int) -> str:
    """Format ``passed / total`` as ``NN.N% (passed/total)``."""
    if total == 0:
        return "n/a (0/0)"
    return f"{100.0 * passed / total:.1f}% ({passed}/{total})"


def _signed(value: float) -> str:
    """Format a delta with an explicit sign and two decimals."""
    return f"{value:+.2f}"


def _money(value: float) -> str:
    """Format dollars with two decimals."""
    return f"${value:.2f}"


def _one_line(text: str, limit: int = 160) -> str:
    """Collapse whitespace and trim ``text`` so it fits in one table cell."""
    flat = " ".join(text.split()).replace("|", "/")
    return flat if len(flat) <= limit else flat[: limit - 3] + "..."


def _gate_reason(record: Record, wanted: tuple[str, ...]) -> str:
    """Return the evidence of the first gate whose status is in ``wanted``."""
    gates = _dict(record.get("gates"))
    for name in sorted(gates):
        gate = _dict(gates[name])
        if _str(gate.get("status")) in wanted:
            evidence = _one_line(_str(gate.get("evidence"), "no evidence recorded"))
            return f"{name}: {evidence}"
    return "no reason recorded"


def _build_failed(record: Record) -> bool:
    """Return whether the record's build gate (G1) did not pass."""
    gates = _dict(record.get("gates"))
    for name in sorted(gates):
        if name.startswith("G1"):
            return _str(_dict(gates[name]).get("status")) in {"FAIL", "BLOCKED"}
    return False


def _split_pairs(
    records: list[Record],
) -> tuple[dict[PairKey, dict[str, Record]], list[tuple[str, str]]]:
    """Group records into eligible pairs and a list of excluded pair notes.

    Args:
        records: Trial records.

    Returns:
        ``(eligible, excluded)``. ``eligible`` maps ``(model, task, pair_id)``
        to ``{arm: record}`` for pairs with both arms present and neither
        ``BLOCKED``. ``excluded`` holds ``(pair label, reason)`` sorted.

    Raises:
        None.

    Time complexity:
        O(N log N), where N is the record count.

    Space complexity:
        O(N).
    """
    grouped: dict[PairKey, dict[str, Record]] = defaultdict(dict)
    excluded: list[tuple[str, str]] = []
    for record in records:
        model = _str(record.get("model_id"), "unknown")
        task = _str(record.get("task_id"), "unknown")
        arm = _str(record.get("arm"))
        pair_id = record.get("pair_id")
        if not isinstance(pair_id, str) or not pair_id:
            excluded.append(
                (f"{task} seed {record.get('seed')} ({arm})", "no pair_id; cannot pair")
            )
            continue
        if arm in grouped[(model, task, pair_id)]:
            excluded.append((f"{pair_id} ({model}) {arm}", "duplicate record"))
            continue
        grouped[(model, task, pair_id)][arm] = record
    eligible: dict[PairKey, dict[str, Record]] = {}
    for key in sorted(grouped):
        arms = grouped[key]
        label = f"{key[2]} ({key[0]})"
        missing = [arm for arm in ARMS if arm not in arms]
        blocked = [arm for arm in ARMS if arm in arms and _is_blocked(arms[arm])]
        if missing:
            excluded.append((label, "unpaired: missing " + ", ".join(missing)))
        elif blocked:
            reasons = "; ".join(
                f"{arm} BLOCKED ({_gate_reason(arms[arm], ('BLOCKED',))})"
                for arm in blocked
            )
            excluded.append((label, reasons))
        else:
            eligible[key] = arms
    return eligible, sorted(excluded)


def _is_blocked(record: Record) -> bool:
    """Return whether the record's overall status is ``BLOCKED``."""
    return _str(record.get("overall_status")) == "BLOCKED"


def _first_attempt_passed(record: Record) -> bool:
    """Return whether every applicable gate passed on the first attempt.

    ``initial_attempt_passed`` is the gate count passed on attempt 0, as in
    ``scripts/analyze-results.py``; it is compared with ``applicable_gates``.
    """
    passed = _num(record.get("initial_attempt_passed"))
    applicable = _num(record.get("applicable_gates"))
    if passed is None or applicable is None:
        return False
    return passed >= max(1.0, applicable)


def _headline(
    eligible: dict[PairKey, dict[str, Record]], excluded_count: int
) -> list[str]:
    """Render the headline section (full pass rate and paired uplift per model)."""
    lines = [
        "## Headline",
        "",
        f"{len(eligible)} paired trials counted; {excluded_count} excluded from "
        "the uplift (see Method and limits).",
        "",
    ]
    models = sorted({key[0] for key in eligible})
    if not models:
        return [*lines, "No eligible pairs.", ""]
    for model in models:
        pairs = {k: v for k, v in eligible.items() if k[0] == model}
        lines += [f"### {model}", ""]
        lines += ["| Arm | Full pass | First attempt |", "| --- | --- | --- |"]
        for arm in ARMS:
            recs = [arms[arm] for arms in pairs.values()]
            full = sum(1 for r in recs if _str(r.get("overall_status")) == "PASS")
            first = sum(1 for r in recs if _first_attempt_passed(r))
            lines.append(
                f"| {arm} | {_pct(full, len(recs))} | {_pct(first, len(recs))} |"
            )
        deltas_by_task: dict[str, list[float]] = defaultdict(list)
        for (_, task, _), arms in sorted(pairs.items()):
            score = {
                arm: 1.0 if _str(arms[arm].get("overall_status")) == "PASS" else 0.0
                for arm in ARMS
            }
            deltas_by_task[task].append(score["treatment"] - score["baseline"])
        deltas = [d for task in sorted(deltas_by_task) for d in deltas_by_task[task]]
        wins = sum(1 for d in deltas if d > 0)
        losses = sum(1 for d in deltas if d < 0)
        ci = _analyze.clustered_bootstrap_ci(deltas_by_task)
        ci_text = (
            "n/a (needs at least 2 tasks)"
            if ci is None
            else f"[{_signed(ci[0])}, {_signed(ci[1])}]"
        )
        p_value = float(_analyze.exact_two_sided_sign_test(wins, losses))
        lines += [
            "",
            "Paired uplift (treatment minus baseline): "
            f"{_signed(statistics.fmean(deltas))} "
            f"over {len(deltas)} paired trials across {len(deltas_by_task)} tasks; "
            f"task-clustered bootstrap 95% CI {ci_text}; "
            f"wins {wins}, losses {losses}, ties {len(deltas) - wins - losses}; "
            f"sign test p = {p_value:.4f}.",
            "",
        ]
    return lines


def _edge_totals(records: list[Record]) -> dict[str, int]:
    """Return the known edge-case total per task, taken from any trial of it."""
    totals: dict[str, int] = {}
    for record in records:
        total = _num(_dict(record.get("edge_cases")).get("total"))
        if total is not None:
            task = _str(record.get("task_id"))
            totals[task] = max(totals.get(task, 0), int(total))
    return totals


def _edge_count(record: Record, totals: dict[str, int]) -> tuple[int, int] | None:
    """Return ``(passed, total)`` for a trial, or ``None`` when no total is known.

    A trial with no ``edge_cases`` counts as 0 passed of the task's known total,
    so an arm that builds less often is not favoured by a smaller denominator.
    """
    counts = _dict(record.get("edge_cases"))
    got, out_of = _num(counts.get("passed")), _num(counts.get("total"))
    if got is not None and out_of is not None:
        return int(got), int(out_of)
    known = totals.get(_str(record.get("task_id")))
    return None if known is None else (0, known)


def _edge_unknown(
    eligible: dict[PairKey, dict[str, Record]], totals: dict[str, int]
) -> list[str]:
    """List trials whose edge-case count is unknown and cannot be inferred."""
    return sorted(
        f"{key[2]} {arm}"
        for key, arms in eligible.items()
        for arm in ARMS
        if _edge_count(arms[arm], totals) is None
    )


def _edge_cases(
    eligible: dict[PairKey, dict[str, Record]], totals: dict[str, int]
) -> list[str]:
    """Render the edge-case pass rate per arm from ``edge_cases`` counts."""
    lines = [
        "## Edge cases",
        "",
        "Trials with no edge-case output count as 0 passed of the task's known total.",
        "",
        "| Arm | Edge-case tests passed | Trials counted |",
        "| --- | --- | --- |",
    ]
    for arm in ARMS:
        passed = total = trials = 0
        for arms in eligible.values():
            count = _edge_count(arms[arm], totals)
            if count is None:
                continue
            passed += count[0]
            total += count[1]
            trials += 1
        lines.append(f"| {arm} | {_pct(passed, total)} | {trials} |")
    return [*lines, ""]


def _median(values: list[float]) -> float:
    """Return the median of a non-empty list."""
    return float(statistics.median(values))


def _g4_passed(records: list[Record]) -> set[tuple[str, str, str, str]]:
    """Return ``(model, task, pair_id, arm)`` for every trial whose G4 passed."""
    passed: set[tuple[str, str, str, str]] = set()
    for record in records:
        gates = _dict(record.get("gates"))
        g4 = [_dict(gates[n]) for n in sorted(gates) if n.startswith("G4")]
        if g4 and _str(g4[0].get("status")) == "PASS":
            passed.add(
                (
                    _str(record.get("model_id"), "unknown"),
                    _str(record.get("task_id"), "unknown"),
                    _str(record.get("pair_id")),
                    _str(record.get("arm")),
                )
            )
    return passed


def _runtime(measurements: list[Record], records: list[Record]) -> list[str]:
    """Render runtime medians per arm and paired differences per command.

    Only pairs where both arms passed ``G4`` are compared, so a fast but wrong
    submission never improves a runtime or KPI number. Each measurement row
    already holds the median over its repeats.

    Args:
        measurements: Rows from ``measurements.jsonl``.
        records: Trial records (for each trial's ``G4`` status).

    Returns:
        Report lines for the Runtime section.

    Raises:
        None.

    Time complexity:
        O(M log M + N), over measurements and records.

    Space complexity:
        O(M + N).
    """
    lines = ["## Runtime", ""]
    if not measurements:
        return [*lines, "No measurements recorded.", ""]
    g4_ok = _g4_passed(records)
    by_cmd: dict[tuple[str, str], dict[str, dict[str, Record]]] = defaultdict(
        lambda: defaultdict(dict)
    )
    failures: list[str] = []
    for row in measurements:
        task, name = _str(row.get("task_id")), _str(row.get("name"))
        pair, arm = _str(row.get("pair_id")), _str(row.get("arm"))
        status = _str(row.get("status"))
        if status != "OK":
            error = _one_line(_str(row.get("error"), "no error recorded"))
            failures.append(f"{task} {name} {pair} {arm}: {status} ({error})")
            continue
        by_cmd[(task, name)][pair][arm] = row
    lines += [
        "Medians are over pairs where both arms passed G4 and measured OK; each "
        "value is the median over that measurement's repeats, and the "
        "difference is the median of per-pair treatment minus baseline.",
        "",
        "| Task | Command | Metric | Pairs | Baseline | Treatment | Paired diff |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    skipped: list[str] = []
    for (task, name), pairs in sorted(by_cmd.items()):
        both: dict[str, dict[str, Record]] = {}
        for pair, arms in sorted(pairs.items()):
            if not all(x in arms for x in ARMS):
                continue
            if all(
                (_str(arms[x].get("model_id"), "unknown"), task, pair, x) in g4_ok
                for x in ARMS
            ):
                both[pair] = arms
            else:
                skipped.append(f"{task} {name} {pair}: not both arms passed G4")
        lines += _runtime_rows(task, name, both)
    if skipped:
        lines += ["", "Pairs left out of the runtime comparison:", ""]
        lines += [f"- {entry}" for entry in sorted(skipped)]
    if failures:
        lines += [
            "",
            "Measurements that did not finish OK (never counted as fast runs):",
            "",
        ]
        lines += [f"- {entry}" for entry in sorted(failures)]
    return [*lines, ""]


def _runtime_rows(
    task: str, name: str, both: dict[str, dict[str, Record]]
) -> list[str]:
    """Render table rows for one task command over pairs measured in both arms."""
    if not both:
        return []
    metrics: list[tuple[str, dict[str, float]]] = []
    for key in ("cpu_s", "wall_s", "max_rss_kib", "gpu_mem_mib"):
        series = _metric_series(both, partial(_stat, key=key))
        if series:
            metrics.append((key, series))
    kpi_names = sorted(
        {
            n
            for arms in both.values()
            for arm in ARMS
            for n in _dict(arms[arm].get("kpis"))
        }
    )
    for kpi in kpi_names:
        series = _metric_series(both, partial(_kpi, name=kpi))
        if series:
            metrics.append((kpi, series))
    return [
        f"| {task} | {name} | {metric} | {int(s['pairs'])} "
        f"| {s['baseline']:.2f} | {s['treatment']:.2f} | {_signed(s['diff'])} |"
        for metric, s in metrics
    ]


def _stat(row: Record, key: str) -> float | None:
    """Return the median of a measurement stat block, or ``None``."""
    return _num(_dict(row.get(key)).get("median"))


def _kpi(row: Record, name: str) -> float | None:
    """Return the median value of one KPI in a measurement row."""
    return _num(_dict(_dict(row.get("kpis")).get(name)).get("median"))


def _metric_series(
    both: dict[str, dict[str, Record]],
    getter: Callable[[Record], float | None],
) -> dict[str, float]:
    """Compute baseline median, treatment median, and paired-difference median.

    Args:
        both: ``{pair_id: {arm: row}}`` where both arms are present.
        getter: Callable ``row -> float | None`` for the metric.

    Returns:
        Dict with ``baseline``, ``treatment``, ``diff``, ``pairs`` or ``{}``.

    Raises:
        None.

    Time complexity:
        O(P log P), where P is the pair count.

    Space complexity:
        O(P).
    """
    base: list[float] = []
    treat: list[float] = []
    diffs: list[float] = []
    for arms in both.values():
        b, t = getter(arms["baseline"]), getter(arms["treatment"])
        if b is None or t is None:
            continue
        base.append(b)
        treat.append(t)
        diffs.append(t - b)
    if not diffs:
        return {}
    return {
        "baseline": _median(base),
        "treatment": _median(treat),
        "diff": _median(diffs),
        "pairs": float(len(diffs)),
    }


def _load_mappings(run_dir: Path) -> dict[str, dict[str, str]]:
    """Load ``{pair_id: {"A": arm, "B": arm}}`` from the sealed mappings."""
    mappings: dict[str, dict[str, str]] = {}
    blind = run_dir / "blind"
    if not blind.is_dir():
        return mappings
    for path in sorted(blind.glob("*/sealed-mapping.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            continue
        pair = _str(data.get("pair_id"), path.parent.name)
        mappings[pair] = {"A": _str(data.get("A")), "B": _str(data.get("B"))}
    return mappings


def _leaks(run_dir: Path) -> list[str]:
    """List protocol-text leaks the blinding step found, per pair and side."""
    found: list[str] = []
    blind = run_dir / "blind"
    if not blind.is_dir():
        return found
    for path in sorted(blind.glob("*/sealed-mapping.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        leaks = _dict(_dict(data).get("leaks"))
        for side in ("A", "B"):
            items = leaks.get(side)
            if isinstance(items, list) and items:
                names = ", ".join(sorted(str(i) for i in items))
                found.append(f"{path.parent.name} side {side}: {names}")
    return found


def _leak_pairs(reviews: list[Record]) -> dict[str, dict[str, list[str]]]:
    """Return ``{pair_id: {side: [leak, ...]}}`` for pairs with a ``LEAK`` record.

    Args:
        reviews: Rows from ``reviews.jsonl``.

    Returns:
        One entry per pair id, however many ``LEAK`` records it has; leak
        lists from repeated records are merged without duplicates.

    Raises:
        None.

    Time complexity:
        O(R + K log K), over reviews and leak items.

    Space complexity:
        O(K).
    """
    found: dict[str, dict[str, set[str]]] = {}
    for review in reviews:
        if _str(review.get("status")) != "LEAK":
            continue
        sides = found.setdefault(_str(review.get("pair_id")), {"A": set(), "B": set()})
        leaks = _dict(review.get("leaks"))
        for side in ("A", "B"):
            items = leaks.get(side)
            if isinstance(items, list):
                sides[side].update(str(item) for item in items)
    return {
        pair: {side: sorted(items) for side, items in sides.items()}
        for pair, sides in found.items()
    }


def _leak_section(
    leaks: dict[str, dict[str, list[str]]], mappings: dict[str, dict[str, str]]
) -> list[str]:
    """Render LEAK pairs excluded from review, with the count per arm."""
    lines = ["", "### Pairs excluded from review (LEAK)", ""]
    if not leaks:
        return [*lines, "None."]
    per_arm: dict[str, int] = defaultdict(int)
    entries: list[str] = []
    for pair in sorted(leaks):
        mapping = mappings.get(pair, {})
        for side in ("A", "B"):
            items = leaks[pair][side]
            if not items:
                continue
            arm = mapping.get(side) if mapping.get(side) in ARMS else None
            per_arm[arm or "unmapped"] += 1
            label = f"{arm} side" if arm else f"side {side} (no sealed mapping)"
            entries.append(f"- {pair}: {label}: {', '.join(items)}")
        if not any(leaks[pair].values()):
            entries.append(f"- {pair}: LEAK record without leak lists")
    counts = ", ".join(f"{arm} {per_arm[arm]}" for arm in ARMS)
    if per_arm["unmapped"]:
        counts += f", unmapped {per_arm['unmapped']}"
    lines += [
        f"LEAK pairs excluded from review: {len(leaks)} (leaking sides by arm: "
        f"{counts}). Their gate results stay in the uplift; no reviewer saw them.",
        "",
        *entries,
    ]
    return lines


def _ok_reviews(reviews: list[Record], roles: tuple[str, ...]) -> list[Record]:
    """Return ``OK`` reviews whose role is in ``roles``."""
    return [
        r
        for r in reviews
        if _str(r.get("status")) == "OK" and _str(r.get("role")) in roles
    ]


def _scores_by_arm(
    review: Record, mappings: dict[str, dict[str, str]]
) -> dict[str, dict[str, float]]:
    """Unblind one review's scores into ``{arm: {criterion: score}}``."""
    mapping = mappings.get(_str(review.get("pair_id")), {})
    scores = _dict(review.get("scores"))
    result: dict[str, dict[str, float]] = {}
    for side in ("A", "B"):
        arm = mapping.get(side)
        if arm not in ARMS:
            continue
        block = _dict(scores.get(side))
        result[str(arm)] = {
            c: v for c in CRITERIA if (v := _num(block.get(c))) is not None
        }
    return result


def _review_scores(
    reviews: list[Record], mappings: dict[str, dict[str, str]]
) -> list[str]:
    """Render rubric means per arm and auditor, then auditor disagreement."""
    lines = ["## Review scores", ""]
    graded = [r for r in _ok_reviews(reviews, AUDITOR_ROLES) if r.get("scores")]
    if not graded:
        return [*lines, "No valid auditor scores recorded.", ""]
    lines += [
        "Scores are unblinded through `sealed-mapping.json`.",
        "",
        "| Auditor | Criterion | baseline | treatment |",
        "| --- | --- | --- | --- |",
    ]
    for role in AUDITOR_ROLES:
        sums: dict[tuple[str, str], list[float]] = defaultdict(list)
        for review in graded:
            if _str(review.get("role")) != role:
                continue
            for arm, block in _scores_by_arm(review, mappings).items():
                for criterion, value in block.items():
                    sums[(arm, criterion)].append(value)
        for criterion in CRITERIA:
            cells = [
                f"{statistics.fmean(sums[(arm, criterion)]):.2f}"
                if sums[(arm, criterion)]
                else "n/a"
                for arm in ARMS
            ]
            if any(sums[(arm, criterion)] for arm in ARMS):
                lines.append(f"| {role} | {criterion} | {cells[0]} | {cells[1]} |")
    lines += _disagreement(graded, mappings)
    return lines


def _disagreement(
    graded: list[Record], mappings: dict[str, dict[str, str]]
) -> list[str]:
    """Render where auditor A and auditor B disagree, per criterion."""
    by_pair: dict[str, dict[str, dict[str, dict[str, float]]]] = defaultdict(dict)
    for review in graded:
        by_pair[_str(review.get("pair_id"))][_str(review.get("role"))] = _scores_by_arm(
            review, mappings
        )
    gaps: dict[str, list[float]] = defaultdict(list)
    for roles in by_pair.values():
        if not all(role in roles for role in AUDITOR_ROLES):
            continue
        for arm in ARMS:
            first = roles["auditor_a"].get(arm, {})
            second = roles["auditor_b"].get(arm, {})
            for criterion in CRITERIA:
                if criterion in first and criterion in second:
                    gaps[criterion].append(abs(first[criterion] - second[criterion]))
    lines = [
        "",
        "Auditor disagreement (same pair and arm scored by both auditors):",
        "",
    ]
    if not gaps:
        return [*lines, "No pair was scored by both auditors.", ""]
    lines += [
        "| Criterion | Mean absolute gap | Cases with gap >= 2 |",
        "| --- | --- | --- |",
    ]
    for criterion in CRITERIA:
        if criterion in gaps:
            wide = sum(1 for g in gaps[criterion] if g >= DISAGREEMENT_GAP)
            lines.append(
                f"| {criterion} | {statistics.fmean(gaps[criterion]):.2f} | {wide} |"
            )
    return [*lines, ""]


def _guess_section(
    reviews: list[Record], mappings: dict[str, dict[str, str]]
) -> list[str]:
    """Render how often auditors correctly guessed which side used the protocol."""
    lines = ["### Blinding check: guess accuracy", ""]
    tally: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for review in _ok_reviews(reviews, AUDITOR_ROLES):
        guess = _dict(review.get("guess"))
        side = _str(guess.get("side"))
        arm = mappings.get(_str(review.get("pair_id")), {}).get(side)
        if arm not in ARMS:
            continue
        role = _str(review.get("role"))
        for key in (role, "all"):
            tally[key][1] += 1
            tally[key][0] += 1 if arm == "treatment" else 0
    if not tally:
        return [*lines, "No guesses recorded.", ""]
    for key in (*AUDITOR_ROLES, "all"):
        if key in tally:
            lines.append(f"- {key}: {_pct(tally[key][0], tally[key][1])}")
    lines += ["", "Near 50% means the blinding held.", ""]
    return lines


def _severity_key(severity: str) -> tuple[int, str]:
    """Sort key placing known severities in order, unknown ones last."""
    upper = severity.upper()
    rank = SEVERITIES.index(upper) if upper in SEVERITIES else len(SEVERITIES)
    return rank, upper


def _findings(reviews: list[Record], mappings: dict[str, dict[str, str]]) -> list[str]:
    """Render finding counts by severity per arm and the judge's top findings."""
    lines = ["## Findings", ""]
    counts: dict[tuple[str, str], int] = defaultdict(int)
    for review in _ok_reviews(reviews, AUDITOR_ROLES):
        mapping = mappings.get(_str(review.get("pair_id")), {})
        items = review.get("findings")
        for item in items if isinstance(items, list) else []:
            arm = mapping.get(_str(_dict(item).get("side")))
            if arm in ARMS:
                counts[(_str(_dict(item).get("severity")).upper(), str(arm))] += 1
    severities = sorted({s for s, _ in counts} | set(SEVERITIES), key=_severity_key)
    lines += ["| Severity | baseline | treatment |", "| --- | --- | --- |"]
    for severity in severities:
        lines.append(
            f"| {severity} | {counts[(severity, 'baseline')]} "
            f"| {counts[(severity, 'treatment')]} |"
        )
    lines += [
        "",
        f"Top {TOP_FINDINGS} findings (judge; auditor findings if no judge ran):",
        "",
    ]
    top = _top_findings(reviews, mappings)
    if not top:
        lines.append("No findings recorded.")
    lines += [f"- {entry}" for entry in top]
    judges = _ok_reviews(reviews, ("judge",))
    none_pairs = sorted({_str(r.get("pair_id")) for r in judges if not r.get("judged")})
    if none_pairs:
        lines += [
            "",
            f"{len(none_pairs)} pair(s) where the judge found no merged finding "
            f"(JUDGED NONE): {', '.join(none_pairs)}.",
        ]
    lines += _insights(reviews, mappings)
    return [*lines, ""]


def _top_findings(
    reviews: list[Record], mappings: dict[str, dict[str, str]]
) -> list[str]:
    """Return the top findings, most severe first, as report lines.

    The judge's merged findings are used whenever a judge review is OK, even
    when every judge wrote ``JUDGED NONE`` (zero findings); auditor findings
    are used only when no judge review is OK.
    """
    judge = _ok_reviews(reviews, ("judge",))
    source_key, source = (
        ("judged", judge)
        if judge
        else (
            "findings",
            _ok_reviews(reviews, AUDITOR_ROLES),
        )
    )
    rows: list[tuple[tuple[int, str], str, str]] = []
    for review in source:
        pair = _str(review.get("pair_id"))
        mapping = mappings.get(pair, {})
        items = review.get(source_key)
        for item in items if isinstance(items, list) else []:
            data = _dict(item)
            severity = _str(data.get("severity")).upper()
            arm = mapping.get(_str(data.get("side")), "unknown arm")
            text = (
                f"{severity} ({arm}, {_str(review.get('task_id'))}, "
                f"seed {review.get('seed')}) "
                f"{_str(data.get('location'), 'no location')}: "
                f"{_one_line(_str(data.get('description')))}"
            )
            rows.append((_severity_key(severity), pair, text))
    rows.sort()
    return [text for _, _, text in rows[:TOP_FINDINGS]]


def _insights(reviews: list[Record], mappings: dict[str, dict[str, str]]) -> list[str]:
    """Render the judge's ranked insights per pair, with the side mapping.

    Insights name sides ``A`` and ``B``, so each line states its task, seed,
    and which arm each side was.

    Args:
        reviews: Review records.
        mappings: ``{pair_id: {"A": arm, "B": arm}}`` from sealed mappings.

    Returns:
        Report lines, or an empty list when no judge wrote an insight.

    Raises:
        None.

    Time complexity:
        O(I log I) for I insights.

    Space complexity:
        O(I).
    """
    entries: list[tuple[str, int, str]] = []
    for review in _ok_reviews(reviews, ("judge",)):
        pair = _str(review.get("pair_id"))
        mapping = mappings.get(pair, {})
        sides = ", ".join(
            f"{side} = {mapping.get(side) or 'unmapped'}" for side in ("A", "B")
        )
        label = f"{_str(review.get('task_id'))} seed {review.get('seed')} ({sides})"
        items = review.get("insights")
        for item in items if isinstance(items, list) else []:
            rank = _num(_dict(item).get("rank"))
            text = _str(_dict(item).get("text"))
            if rank is not None and text:
                entries.append(
                    (pair, int(rank), f"{label} #{int(rank)}: " + _one_line(text, 300))
                )
    if not entries:
        return []
    return [
        "",
        "Patterns (judge insights, per pair):",
        "",
        *[f"- {line}" for _, _, line in sorted(entries)],
    ]


def _campaign_line(
    run_dir: Path, budget_run_dirs: list[Path], unknown_trial_usd: float
) -> list[str]:
    """Return the campaign-total line over this run and ``budget_run_dirs``.

    Args:
        run_dir: This run's directory.
        budget_run_dirs: Earlier run dirs of the campaign; empty gives no line.
        unknown_trial_usd: Ceiling charged for a trial with unknown cost.

    Returns:
        Report lines (empty when no earlier run dir is given).

    Raises:
        ValueError: If a spend file is malformed.

    Time complexity:
        O(D * (N + C + L)) for D directories.

    Space complexity:
        O(D + N + C + L).
    """
    if not budget_run_dirs:
        return []
    campaign = _spend.campaign_total([run_dir, *budget_run_dirs], unknown_trial_usd)
    names = ", ".join(f"`{d.name}`" for d in budget_run_dirs)
    return [
        f"Campaign spend: {_money(campaign)} over this run and "
        f"{len(budget_run_dirs)} earlier run dir(s) ({names}), the total the "
        "`--budget-usd` cap counts.",
        "",
    ]


def _cost(
    run_dir: Path,
    records: list[Record],
    unknown_trial_usd: float,
    budget_run_dirs: list[Path],
) -> list[str]:
    """Render total spend (builds, crashed builds, reviews) and usage per arm.

    The numbers come from ``run_spend`` in ``scripts/uplift-spend.py``, the
    same definition the run-ab-suite and review-pairs budget caps use, so the
    total here equals that run's share of the campaign total. With
    ``budget_run_dirs`` a second line states the campaign total over this run
    and those dirs, the figure the ``--budget-usd`` cap counts.

    Args:
        run_dir: Run directory holding the optional ``spend.jsonl`` and
            ``records.crashed.jsonl``.
        records: Trial records (for builder usage per arm).
        unknown_trial_usd: Ceiling charged for a trial with unknown cost.
        budget_run_dirs: Earlier run dirs of the campaign (may be empty).

    Returns:
        Report lines for the Cost section.

    Raises:
        ValueError: If a spend file is malformed.

    Time complexity:
        O(N + C + L), over records, crashed trials, and ledger rows.

    Space complexity:
        O(C + L).
    """
    lines = ["## Cost", ""]
    spend = _spend.run_spend(run_dir, unknown_trial_usd)
    confirmed: dict[str, float] = defaultdict(float)
    estimated: dict[str, float] = defaultdict(float)
    builds = (
        ("build (trial records)", spend["builds_usd"], spend["builds_unknown"]),
        ("build (crashed trials)", spend["crashed_usd"], spend["crashed_unknown"]),
    )
    unknown_total = 0
    for stage, amount, unknown in builds:
        estimated[stage] += unknown * unknown_trial_usd
        confirmed[stage] += amount - unknown * unknown_trial_usd
        unknown_total += unknown
    for stage, amount in spend["ledger_confirmed"].items():
        confirmed[stage] += amount
    for stage, amount in spend["ledger_estimated"].items():
        estimated[stage] += amount
    lines += ["| Stage | Spend |", "| --- | --- |"]
    order = [stage for stage, _, _ in builds] + sorted(
        (set(confirmed) | set(estimated)) - {stage for stage, _, _ in builds}
    )
    for stage in order:
        if estimated[stage] and confirmed[stage]:
            both_total = _money(confirmed[stage] + estimated[stage])
            cell = f"{both_total} ({_money(estimated[stage])} estimated)"
        elif estimated[stage]:
            cell = f"{_money(estimated[stage])} (estimated)"
        else:
            cell = _money(confirmed[stage])
        lines.append(f"| {stage} | {cell} |")
    est_total = sum(estimated.values())
    note = f" (includes {_money(est_total)} estimated)" if est_total else ""
    lines += [
        "",
        f"Total spend: {_money(spend['total_usd'])}{note}.",
        "",
    ]
    lines += _campaign_line(run_dir, budget_run_dirs, unknown_trial_usd)
    lines += [
        f"{unknown_total} trial(s) with unknown cost counted at "
        f"{_money(unknown_trial_usd)} each (`--unknown-trial-usd`).",
        "",
    ]
    if spend["ignored_build_rows"]:
        lines += [
            f"{spend['ignored_build_rows']} `build` row(s) in `spend.jsonl` "
            "ignored: builds are counted from the trial records only.",
            "",
        ]
    if not (run_dir / "spend.jsonl").is_file():
        lines += ["No review spend ledger (`spend.jsonl`) found.", ""]
    lines += ["Builder usage per arm (from trial records):", ""]
    lines += ["| Arm | Trials | Input tokens | Output tokens | Calls | Cost |"]
    lines += ["| --- | --- | --- | --- | --- | --- |"]
    for arm in ARMS:
        recs = [r for r in records if _str(r.get("arm")) == arm]
        usage = [_dict(r.get("usage")) for r in recs]
        tokens_in = sum(int(_num(u.get("input_tokens")) or 0) for u in usage)
        tokens_out = sum(int(_num(u.get("output_tokens")) or 0) for u in usage)
        calls = sum(int(_num(u.get("calls")) or 0) for u in usage)
        cost = sum(_num(u.get("cost_usd")) or 0.0 for u in usage)
        lines.append(
            f"| {arm} | {len(recs)} | {tokens_in} | {tokens_out} | {calls} "
            f"| {_money(cost)} |"
        )
    return [*lines, ""]


def _limits(
    run_dir: Path,
    records: list[Record],
    reviews: list[Record],
    excluded: list[tuple[str, str]],
    unknown_edge: list[str],
    unmapped: list[str],
    builder_effort: str,
    timeout_seconds: str,
) -> list[str]:
    """Render the method and limits section, including every exclusion."""
    models = sorted({_str(r.get("model_id")) for r in records})
    shas = sorted({_str(r.get("protocol_git_sha")) for r in records})
    seeds = sorted({int(s) for r in records if (s := _num(r.get("seed"))) is not None})
    lines = ["## Method and limits", ""]
    lines += [
        f"- Models: {', '.join(models) or 'none'}.",
        f"- Protocol git SHA: {', '.join(shas) or 'none'}.",
        f"- Seeds are repeat indices ({', '.join(map(str, seeds)) or 'none'}), "
        "not sampling seeds: they label repeated runs of the same task.",
        f"- Builder effort: {builder_effort}. Timeout per trial: {timeout_seconds}.",
        "- Blinding: reviewers saw code and tests as sides A and B; the sealed "
        "mapping was applied only when building this report.",
    ]
    if len(shas) > 1:
        lines.append(
            "- WARNING: mixed protocol SHAs in one run; treatment results mix "
            "protocol versions and are not comparable."
        )
    manifests: dict[str, set[str]] = defaultdict(set)
    for record in records:
        manifests[_str(record.get("task_id"))].add(
            _str(record.get("task_manifest_sha256"))
        )
    for task in sorted(manifests):
        if len(manifests[task]) > 1:
            lines.append(f"- WARNING: task {task} has more than one manifest hash.")
    lines += ["", "### Pairs excluded from the uplift", ""]
    if excluded:
        lines += [f"- {label}: {reason}" for label, reason in excluded]
        lines.append("")
        lines.append(
            "These pairs are excluded from the uplift but kept here, never dropped."
        )
    else:
        lines.append("None.")
    lines += ["", "### Builds that failed or were blocked (kept in the uplift)", ""]
    failed = sorted(
        f"{_str(r.get('pair_id'))} {_str(r.get('arm'))}: "
        f"{_gate_reason(r, ('FAIL', 'BLOCKED'))}"
        for r in records
        if _build_failed(r) and not _is_blocked(r)
    )
    lines += [f"- {entry}" for entry in failed] if failed else ["None."]
    lines += ["", "### Invalid or errored reviews", ""]
    bad = sorted(
        f"{_str(r.get('pair_id'))} {_str(r.get('role'))}: {_str(r.get('status'))} "
        f"after {r.get('attempts')} attempt(s)"
        for r in reviews
        if _str(r.get("status")) not in {"OK", "LEAK"}
    )
    lines += [f"- {entry}" for entry in bad] if bad else ["None."]
    lines += _leak_section(_leak_pairs(reviews), _load_mappings(run_dir))
    lines += ["", "### Edge-case count unknown", ""]
    lines += (
        [f"- {entry}: edge-case count unknown" for entry in unknown_edge]
        if unknown_edge
        else ["None."]
    )
    lines += ["", "### Reviews without a sealed mapping", ""]
    lines += (
        [f"- {entry}: review without sealed mapping" for entry in unmapped]
        if unmapped
        else ["None."]
    )
    lines += ["", "### Protocol text leaks found after blinding", ""]
    leaks = _leaks(run_dir)
    lines += [f"- {entry}" for entry in leaks] if leaks else ["None."]
    return [*lines, ""]


def _rerun_kit(run_dir: Path) -> list[str]:
    """Render the rerun kit: which raw files exist and the rebuild command."""
    names = (
        "records.jsonl",
        "measurements.jsonl",
        "reviews.jsonl",
        "spend.jsonl",
        "blind/",
        "reviews/",
    )
    lines = ["## Rerun kit", ""]
    for name in names:
        state = "present" if (run_dir / name).exists() else "absent"
        lines.append(f"- `{name}`: {state}")
    lines += [
        "",
        "Rebuild this report from the raw data with:",
        "",
        "```sh",
        "python3 scripts/build-uplift-report.py "
        f"--run-dir evals/results/{run_dir.name}",
        "```",
        "",
    ]
    return lines


def build_report(
    run_dir: Path,
    *,
    builder_effort: str = "not recorded",
    timeout_seconds: str = "not recorded",
    unknown_trial_usd: float = DEFAULT_UNKNOWN_TRIAL_USD,
    budget_run_dirs: list[Path] | None = None,
) -> str:
    """Build the full report text for ``run_dir``.

    Args:
        run_dir: Run directory holding ``records.jsonl`` and optional files.
        builder_effort: Builder effort setting to state under limits.
        timeout_seconds: Per-trial timeout to state under limits.
        unknown_trial_usd: Spend charged for a build trial whose cost is
            unknown (null ``usage`` or ``usage.cost_usd``).
        budget_run_dirs: Earlier run dirs of the campaign; when given, the
            Cost section also states the campaign total. Each must exist.

    Returns:
        Markdown report text; identical for identical inputs.

    Raises:
        FileNotFoundError: If ``records.jsonl`` is missing.
        ValueError: If a JSONL line is not an object, ``unknown_trial_usd`` is
            not a finite number >= 0, or a listed run dir is missing or not a
            directory.

    Time complexity:
        O(N log N + R + M), over records, reviews, and measurements.

    Space complexity:
        O(N + R + M).
    """
    if not (run_dir / "records.jsonl").is_file():
        msg = f"missing records.jsonl in {run_dir}"
        raise FileNotFoundError(msg)
    _spend.require_finite_non_negative("--unknown-trial-usd", unknown_trial_usd)
    earlier_dirs = list(budget_run_dirs or [])
    _spend.require_run_dirs(earlier_dirs)
    records = _read_jsonl(run_dir / "records.jsonl")
    measurements = _read_jsonl(run_dir / "measurements.jsonl")
    reviews = _read_jsonl(run_dir / "reviews.jsonl")
    mappings = _load_mappings(run_dir)
    eligible, excluded = _split_pairs(records)
    shas = sorted({_str(r.get("protocol_git_sha")) for r in records})
    lines = [f"# Protocol Uplift Report: {run_dir.name}", ""]
    if len(shas) > 1:
        lines += [
            "> WARNING: mixed protocol SHAs in this run. Treat the uplift as "
            "invalid until the run is redone at one frozen commit.",
            "",
        ]
    totals = _edge_totals(records)
    unmapped = sorted(
        f"{_str(r.get('pair_id'))} {_str(r.get('role'))}"
        for r in reviews
        if _str(r.get("pair_id")) not in mappings
    )
    # A leaking pair was never reviewed blind, so none of its reviews count.
    leak_ids = set(_leak_pairs(reviews))
    reviewed = [r for r in reviews if _str(r.get("pair_id")) not in leak_ids]
    lines += _headline(eligible, len(excluded))
    lines += _edge_cases(eligible, totals)
    lines += _runtime(measurements, records)
    lines += _review_scores(reviewed, mappings)
    if leak_ids:
        lines += [
            f"{len(leak_ids)} LEAK pair(s) are left out of the review sections "
            "(see Method and limits).",
            "",
        ]
    lines += _guess_section(reviewed, mappings)
    lines += _findings(reviewed, mappings)
    lines += _cost(run_dir, records, unknown_trial_usd, earlier_dirs)
    lines += _limits(
        run_dir,
        records,
        reviews,
        excluded,
        _edge_unknown(eligible, totals),
        unmapped,
        builder_effort,
        timeout_seconds,
    )
    lines += _rerun_kit(run_dir)
    return "\n".join(lines).rstrip("\n") + "\n"


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0] if __doc__ else ""
    )
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--builder-effort", default="not recorded")
    parser.add_argument("--timeout-seconds", default="not recorded")
    parser.add_argument(
        "--unknown-trial-usd",
        type=float,
        default=DEFAULT_UNKNOWN_TRIAL_USD,
        help="spend charged for a build trial whose cost is unknown",
    )
    parser.add_argument(
        "--budget-run-dirs",
        nargs="+",
        type=Path,
        default=[],
        metavar="DIR",
        help="earlier run dirs of the campaign (each must exist); the Cost "
        "section then also states the campaign total",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Write ``report.md`` into the run directory and print its path.

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]``).

    Returns:
        ``0`` on success, ``2`` when the run directory has no records or an
        input is invalid (a bad flag value, a missing ``--budget-run-dirs``
        entry, or a malformed JSONL file).

    Raises:
        None.

    Time complexity:
        Same as ``build_report``.

    Space complexity:
        Same as ``build_report``.
    """
    args = build_parser().parse_args(argv)
    run_dir: Path = args.run_dir
    try:
        text = build_report(
            run_dir,
            builder_effort=args.builder_effort,
            timeout_seconds=args.timeout_seconds,
            unknown_trial_usd=args.unknown_trial_usd,
            budget_run_dirs=args.budget_run_dirs,
        )
    except (FileNotFoundError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    out = run_dir / "report.md"
    out.write_text(text, encoding="utf-8")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
