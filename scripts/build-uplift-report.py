#!/usr/bin/env python3
"""Build the protocol uplift benchmark report from a run directory.

Reads ``records.jsonl``, ``measurements.jsonl``, ``reviews.jsonl``,
``spend.jsonl``, and ``blind/<model>/<pair>/sealed-mapping.json`` under a run
directory (all but the records are optional) and writes ``report.md`` next to
them. The command line also copies the sealed mappings to ``mappings.jsonl``,
which is committed; without ``blind/`` (a clean checkout) the report reads
that copy instead. The report is a pure function of those files: rebuilding
it from the same raw data gives the same bytes, and its Rerun kit prints the
full command that does so.

Pairs are joined by builder model and ``pair_id``; with several models every
section is shown per model. A pair with a ``BLOCKED`` arm or a missing
arm is excluded from the uplift but always listed under "Method and limits"
with its reason; a pair whose build failed stays in the uplift as a failure
and is listed too. The review sections (scores, guesses, findings, insights)
count only pairs in the uplift: a ``BLOCKED``, missing, or mismatched arm
leaves the pair out, and so does a leak, whether ``review-pairs.py`` wrote a
``LEAK`` record or only the sealed mapping lists it; each leaking pair is
listed once, counted per arm. A pair blinded with ``--strip-mode code-only``
had its tests removed, so its ``tests`` scores are not counted. Only the last
review of each pair and role counts, and only if it saw the files that are
sealed now (``blind_id``); the last record of a repeated arm counts too. When
auditors name the protocol side in more than 70% of guesses and a one-sided
binomial test over the pairs whose auditors agree gives p < 0.05, the report
warns that the blinding failed and the rubric scores are confounded.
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
import math
import shlex
import statistics
import sys
from collections import Counter, defaultdict
from collections.abc import Callable
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import NamedTuple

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
# Guess accuracy above this, when significant, means the blinding failed.
CONFOUNDED_ACCURACY = 0.70
CONFOUNDED_P = 0.05
CODE_ONLY = "code-only"
BLIND_DIR = "blind"
MAPPINGS_NAME = "mappings.jsonl"
NOT_RECORDED = "not recorded"
# Builder isolation modes that leave the repo (reference/, hidden-tests/)
# readable; matches ``UNCONTAINED_ISOLATION`` in ``scripts/run-trial.py``.
UNCONTAINED_ISOLATION: frozenset[str] = frozenset({"home", "cli-native"})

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
    """Return ``value`` as a float when it is a finite number, else ``None``."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    # False for NaN, infinity, and an int too large for a float.
    if not -sys.float_info.max <= value <= sys.float_info.max:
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
            excluded.append(
                (f"{pair_id} ({model}) {arm}", "duplicate record; the last counts")
            )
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
    eligible: dict[PairKey, dict[str, Record]], excluded_count: int, note: str
) -> list[str]:
    """Render the headline section (full pass rate and paired uplift per model)."""
    lines = [
        "## Headline",
        "",
        *([note, ""] if note else []),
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
                only = ", ".join(sorted(arms))
                skipped.append(f"{task} {name} {pair}: only {only} measured OK")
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
    for key in ("cpu_s", "wall_s", "max_rss_kib", "gpu_time_ms", "gpu_mem_mib"):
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
    """Return the median of a measurement stat block, or ``None``.

    Time and memory cannot be negative, so such a value is not a measurement.
    """
    median = _num(_dict(row.get(key)).get("median"))
    return None if median is None or median < 0 else median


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


def _sealed_paths(run_dir: Path) -> list[Path]:
    """List sealed mappings in the per-model layout and the older one."""
    root = run_dir / BLIND_DIR
    return sorted(
        [
            *root.glob("*/sealed-mapping.json"),
            *root.glob("*/*/sealed-mapping.json"),
        ]
    )


def _load_sealed(run_dir: Path) -> list[Record]:
    """Load every pair's sealed mapping, sorted by ``pair_id`` and model.

    The source is ``blind/<model>/<pair>/sealed-mapping.json`` (or the older
    ``blind/<pair_id>/``) when ``blind/`` holds any; otherwise it is
    ``mappings.jsonl``, the committed copy that ``main`` writes once the
    reviews are done (``blind/`` stays local). Both give the same rows, so the
    report is the same either way.

    Args:
        run_dir: Run directory.

    Returns:
        One mapping object per pair (``pair_id``, ``A``, ``B``, ``leaks``...).

    Raises:
        ValueError: If a mapping file or line is not a JSON object.

    Time complexity:
        O(P log P + F) for P pairs and F bytes read.

    Space complexity:
        O(F).
    """
    rows: list[Record] = []
    for path in _sealed_paths(run_dir):
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            msg = f"{path}: expected a JSON object"
            raise ValueError(msg)
        rows.append({**data, "pair_id": _str(data.get("pair_id"), path.parent.name)})
    if not rows:
        rows = _read_jsonl(run_dir / MAPPINGS_NAME)
    return sorted(
        rows,
        key=lambda row: (_str(row.get("pair_id")), _str(row.get("model_id"))),
    )


def export_mappings(run_dir: Path) -> bool:
    """Copy the sealed mappings in ``blind/`` to ``<run_dir>/mappings.jsonl``.

    ``blind/`` is not committed (it holds the blinded code copies), so this
    copy is what lets a clean checkout rebuild the report. Run it only after
    the reviews finish: the mapping is secret until then.

    Args:
        run_dir: Run directory.

    Returns:
        True when the file was written; False when ``blind/`` has no mapping
        (an existing ``mappings.jsonl`` is then left as it is).

    Raises:
        ValueError: If a mapping file is not a JSON object.
        OSError: If the file cannot be written.

    Time complexity:
        O(P log P + F) for P pairs and F bytes.

    Space complexity:
        O(F).
    """
    if not _sealed_paths(run_dir):
        return False
    text = "".join(
        json.dumps(row, sort_keys=True) + "\n" for row in _load_sealed(run_dir)
    )
    (run_dir / MAPPINGS_NAME).write_text(text, encoding="utf-8")
    return True


def _mappings(sealed: list[Record]) -> dict[str, dict[str, str]]:
    """Return ``{pair_id: {"A": arm, "B": arm, "strip_mode": mode}}``.

    A mapping written before strip modes existed counts as ``standard``.
    """
    return {
        _str(row.get("pair_id")): {
            "A": _str(row.get("A")),
            "B": _str(row.get("B")),
            "strip_mode": _str(row.get("strip_mode"), "standard"),
        }
        for row in sealed
    }


def _current_reviews(reviews: list[Record], sealed: list[Record]) -> list[Record]:
    """Keep each pair and role's last review, if it saw what is sealed now."""
    sealed_ids = {_str(row.get("pair_id")): row.get("blind_id") for row in sealed}
    latest = {(_str(r.get("pair_id")), _str(r.get("role"))): r for r in reviews}
    return [
        row
        for (pair_id, _), row in latest.items()
        if pair_id not in sealed_ids or row.get("blind_id") == sealed_ids[pair_id]
    ]


def _superseded_review_lines(reviews: list[Record], *, several: bool) -> list[str]:
    """Say which ``OK`` reviews a later ``OK`` row replaced.

    ``_current_reviews`` keeps the last row only; this counts what it left out.
    """
    counts = Counter(
        f"{_str(r.get('pair_id'))} {_str(r.get('role'))}"
        + (f" [{_str(r.get('builder_model_id'))}]" if several else "")
        for r in reviews
        if _str(r.get("status")) == "OK"
    )
    extra = sum(n - 1 for n in counts.values())
    if not extra:
        return []
    names = ", ".join(sorted(name for name, n in counts.items() if n > 1))
    return [
        f"- {extra} duplicate OK review row(s) ({names}); only the last of each "
        "pair and role counts."
    ]


def _latest_arms(records: list[Record]) -> list[Record]:
    """Return the last record of every model, task, pair, and arm."""
    names = ("model_id", "task_id", "pair_id", "arm")
    return list({tuple(_str(r.get(n)) for n in names): r for r in records}.values())


def _leak_pairs(
    reviews: list[Record], sealed: list[Record] | None = None
) -> dict[str, dict[str, list[str]]]:
    """Return ``{pair_id: {side: [leak, ...]}}`` for every leaking pair.

    A pair leaks when ``reviews.jsonl`` holds a ``LEAK`` record for it or its
    sealed mapping lists a leak; both sources merge into one entry.

    Args:
        reviews: Rows from ``reviews.jsonl``.
        sealed: Sealed mappings; None reads only the ``LEAK`` records.

    Returns:
        One entry per pair id, however many records name it; leak lists are
        merged without duplicates.

    Raises:
        None.

    Time complexity:
        O(R + P + K log K), over reviews, mappings, and leak items.

    Space complexity:
        O(K).
    """
    found: dict[str, dict[str, set[str]]] = {}
    sources = [r for r in reviews if _str(r.get("status")) == "LEAK"]
    sources += [
        row
        for row in sealed or []
        if any(_dict(row.get("leaks")).get(side) for side in ("A", "B"))
    ]
    for row in sources:
        sides = found.setdefault(_str(row.get("pair_id")), {"A": set(), "B": set()})
        leaks = _dict(row.get("leaks"))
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
    """Render each leaking pair once, excluded from review, counted per arm."""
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
        f"{counts}). Their gate results stay in the uplift; their reviews, if "
        "any, are not counted.",
        "",
        *entries,
    ]
    return lines


def _unretried(reviews: list[Record]) -> list[Record]:
    """Drop ``LAUNCH_ERROR`` reviews that a later rerun retried.

    ``review-pairs.py`` retries a review whose CLI never reached a model, so a
    later row for the same pair and role replaces it. A launch error with no
    later row is kept.
    """
    last = {
        (_str(review.get("pair_id")), _str(review.get("role"))): index
        for index, review in enumerate(reviews)
    }
    return [
        review
        for index, review in enumerate(reviews)
        if _str(review.get("status")) != "LAUNCH_ERROR"
        or last[(_str(review.get("pair_id")), _str(review.get("role")))] == index
    ]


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
    # Code-only blinding removed both sides' tests: their scores mean nothing.
    criteria = tuple(
        c for c in CRITERIA if c != "tests" or mapping.get("strip_mode") != CODE_ONLY
    )
    result: dict[str, dict[str, float]] = {}
    for side in ("A", "B"):
        arm = mapping.get(side)
        if arm not in ARMS:
            continue
        block = _dict(scores.get(side))
        result[str(arm)] = {
            c: v for c in criteria if (v := _num(block.get(c))) is not None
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
    warning = _confounded_warning(*_guess_tally(reviews, mappings))
    return [*lines, f"> {warning}", ""] if warning else lines


def binomial_p(right: int, total: int) -> float:
    """Return the one-sided binomial p-value of ``right`` or more of ``total``.

    The null hypothesis is a fair coin: auditors cannot tell the sides apart.

    Args:
        right: Correct guesses.
        total: All guesses.

    Returns:
        P(X >= right) for X ~ Binomial(total, 0.5); 1.0 when ``total`` is 0.

    Raises:
        None.

    Time complexity:
        O(N) big-integer terms for N = ``total``.

    Space complexity:
        O(1) beyond the integers.
    """
    if total <= 0:
        return 1.0
    tail = sum(math.comb(total, k) for k in range(max(right, 0), total + 1))
    return tail / (1 << total)


def _confounded_warning(
    right: int, total: int, pair_right: int, pair_total: int
) -> str:
    """Return the blinding-failure warning, or an empty string.

    The warning is given when auditors named the protocol side in more than
    70% of guesses and that is unlikely by chance. Two auditors of one pair
    see the same files, so they are not two trials: the one-sided binomial
    test (p < 0.05) counts each pair whose auditors agree once.
    """
    if total <= 0:
        return ""
    p_value = binomial_p(pair_right, pair_total)
    if right / total <= CONFOUNDED_ACCURACY or p_value >= CONFOUNDED_P:
        return ""
    return (
        f"WARNING: BLINDING CONFOUNDED. Auditors named the protocol side in "
        f"{_pct(right, total)} of guesses, and in {pair_right} of the "
        f"{pair_total} pair(s) where they agreed (one-sided binomial "
        f"p = {p_value:.4f} < {CONFOUNDED_P}). They could tell the arms apart, "
        "so the rubric scores may reflect the arm rather than the code; treat "
        "them as confounded."
    )


def _guess_tally(
    reviews: list[Record], mappings: dict[str, dict[str, str]]
) -> tuple[int, int, int, int]:
    """Count guesses, and pairs whose auditors all guessed the same arm.

    Returns:
        ``(guesses naming the protocol side, all guesses, agreeing pairs that
        named it, all agreeing pairs)``.
    """
    guesses: dict[str, list[str]] = defaultdict(list)
    for review in _ok_reviews(reviews, AUDITOR_ROLES):
        pair_id = _str(review.get("pair_id"))
        side = _str(_dict(review.get("guess")).get("side"))
        arm = mappings.get(pair_id, {}).get(side)
        if arm in ARMS:
            guesses[pair_id].append(str(arm))
    named = [arm == "treatment" for arms in guesses.values() for arm in arms]
    agreed = [
        arms[0] == "treatment" for arms in guesses.values() if len(set(arms)) == 1
    ]
    return sum(named), len(named), sum(agreed), len(agreed)


def _severity_key(severity: str) -> tuple[int, str]:
    """Sort key placing known severities in order, unknown ones last."""
    upper = severity.upper()
    rank = SEVERITIES.index(upper) if upper in SEVERITIES else len(SEVERITIES)
    return rank, upper


def _severity_counts(
    reviews: list[Record], key: str, mappings: dict[str, dict[str, str]]
) -> list[str]:
    """Render a severity-by-arm table counting the ``key`` items of ``reviews``.

    Args:
        reviews: OK review records to count.
        key: ``"judged"`` for judge findings or ``"findings"`` for auditor ones.
        mappings: ``{pair_id: {"A": arm, "B": arm}}`` from the sealed mappings.

    Returns:
        Markdown table lines; items on an unmapped side are not counted.

    Raises:
        None.

    Time complexity:
        O(F + S log S) for F findings and S severities.

    Space complexity:
        O(S).
    """
    counts: dict[tuple[str, str], int] = defaultdict(int)
    for review in reviews:
        mapping = mappings.get(_str(review.get("pair_id")), {})
        items = review.get(key)
        for item in items if isinstance(items, list) else []:
            arm = mapping.get(_str(_dict(item).get("side")))
            if arm in ARMS:
                counts[(_str(_dict(item).get("severity")).upper(), str(arm))] += 1
    severities = sorted({s for s, _ in counts} | set(SEVERITIES), key=_severity_key)
    lines = ["| Severity | baseline | treatment |", "| --- | --- | --- |"]
    for severity in severities:
        lines.append(
            f"| {severity} | {counts[(severity, 'baseline')]} "
            f"| {counts[(severity, 'treatment')]} |"
        )
    return lines


def _findings(reviews: list[Record], mappings: dict[str, dict[str, str]]) -> list[str]:
    """Render finding counts by severity per arm and the judge's top findings.

    The judge's merged findings come first; the raw auditor counts follow,
    labelled as such, because a defect both auditors found counts twice there.
    """
    lines = ["## Findings", ""]
    judges = _ok_reviews(reviews, ("judge",))
    judged_pairs = len({_str(r.get("pair_id")) for r in judges})
    lines += [
        "Judge findings (merged by the judge across both auditors, so a defect "
        f"both found counts once), over {judged_pairs} pair(s) with an OK judge "
        "review:",
        "",
    ]
    if judges:
        lines += _severity_counts(judges, "judged", mappings)
    else:
        lines.append("No OK judge review recorded.")
    lines += [
        "",
        "Raw auditor findings (each auditor's own list, summed over both "
        "auditors and not deduplicated):",
        "",
        *_severity_counts(_ok_reviews(reviews, AUDITOR_ROLES), "findings", mappings),
    ]
    lines += [
        "",
        f"Top {TOP_FINDINGS} findings (judge; auditor findings if no judge ran):",
        "",
    ]
    top = _top_findings(reviews, mappings)
    if not top:
        lines.append("No findings recorded.")
    lines += [f"- {entry}" for entry in top]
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


def _mean(total: float, count: int) -> str:
    """Format the mean of ``total`` dollars over ``count`` runs or calls."""
    return _money(total / count) if count else "n/a"


def _time_lines(
    records: list[Record], measurements: list[Record], ledger: list[Record]
) -> list[str]:
    """Render wall-clock time per stage from the rows that recorded it."""
    stages: list[tuple[str, list[Record], str]] = [
        ("build", records, "wall_seconds"),
        ("measure", measurements, "elapsed_s"),
    ]
    names = sorted({_str(r.get("stage"), "unknown") for r in ledger} - {"build"})
    stages += [
        (
            name,
            [r for r in ledger if _str(r.get("stage"), "unknown") == name],
            "duration_s",
        )
        for name in names
    ]
    lines = [
        "Wall-clock time per stage, summed over its runs or calls (calls that "
        "ran in parallel overlap, so this is not elapsed time).",
        "",
        "| Stage | Timed | Wall-clock |",
        "| --- | --- | --- |",
    ]
    for stage, rows, key in stages:
        if not rows:
            continue
        times = [t for r in rows if (t := _num(r.get(key))) is not None and t >= 0]
        total = f"{sum(times) / 60:.1f} min" if times else NOT_RECORDED
        lines.append(f"| {stage} | {len(times)} of {len(rows)} | {total} |")
    return [*lines, ""]


def _cost(
    run_dir: Path,
    records: list[Record],
    measurements: list[Record],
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
        measurements: Measurement rows, for their stage's wall-clock time.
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
    ledger = _read_jsonl(run_dir / "spend.jsonl")
    crashed = _read_jsonl(run_dir / "records.crashed.jsonl")
    counts = Counter(_str(r.get("stage"), "unknown") for r in ledger)
    counts[builds[0][0]] = len(records)
    counts[builds[1][0]] = len(crashed)
    lines += ["| Stage | Spend | Runs or calls | Mean |", "| --- | --- | --- | --- |"]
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
        mean = _mean(confirmed[stage] + estimated[stage], counts[stage])
        lines.append(f"| {stage} | {cell} | {counts[stage]} | {mean} |")
    est_total = sum(estimated.values())
    note = f" (includes {_money(est_total)} estimated)" if est_total else ""
    lines += [
        "",
        f"Total spend: {_money(spend['total_usd'])}{note}.",
        "",
    ]
    lines += _campaign_line(run_dir, budget_run_dirs, unknown_trial_usd)
    lines += [
        f"{unknown_total} unknown cost(s) counted at {_money(unknown_trial_usd)} "
        "each (`--unknown-trial-usd`): one per call of unknown cost, or per trial "
        "with no usage.",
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
    lines += _time_lines(records, measurements, ledger)
    lines += [
        "Builder usage per arm (from trial records). Uncached input leaves out "
        "prompt-cache reads and writes, which have their own column; trials "
        "from before harness 2.3.0 did not record them. Cost is counted as in "
        "the stage table: unknown costs are charged the same ceiling, and "
        "duplicate records count in both tables because each was billed.",
        "",
    ]
    return [*lines, *_usage_by_model(records, unknown_trial_usd)]


def _usage_by_model(records: list[Record], unknown_trial_usd: float) -> list[str]:
    """Render the usage table, one per builder model when there are several."""
    models = _models(records)
    if len(models) <= 1:
        return [*_usage_table(records, unknown_trial_usd), ""]
    lines: list[str] = []
    for model in models:
        mine = [r for r in records if _model_of(r) == model]
        table = _usage_table(mine, unknown_trial_usd)
        lines += [f"### {model}", "", *table, ""]
    return lines


def _usage_table(records: list[Record], unknown_trial_usd: float) -> list[str]:
    """Render builder tokens, calls, and cost per arm."""
    lines = [
        "| Arm | Trials | Uncached input tokens | Cached input tokens "
        "(cache reads + writes) | Output tokens | Calls | Cost |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for arm in ARMS:
        recs = [r for r in records if _str(r.get("arm")) == arm]
        usage = [_dict(r.get("usage")) for r in recs]
        tokens_in = sum(int(_num(u.get("input_tokens")) or 0) for u in usage)
        tokens_out = sum(int(_num(u.get("output_tokens")) or 0) for u in usage)
        calls = sum(int(_num(u.get("calls")) or 0) for u in usage)
        known, unknown = _spend.trial_costs(recs)
        cost = _money(known + unknown * unknown_trial_usd)
        if unknown:
            cost += f" ({unknown} unknown at {_money(unknown_trial_usd)})"
        lines.append(
            f"| {arm} | {len(recs)} | {tokens_in} | {_cached_cell(usage)} "
            f"| {tokens_out} | {calls} | {cost} |"
        )
    return lines


def _cached_cell(usage: list[Record]) -> str:
    """Sum ``cached_input_tokens``, saying how many trials recorded it."""
    known = [n for u in usage if (n := _num(u.get("cached_input_tokens"))) is not None]
    if not known:
        return NOT_RECORDED
    total = int(sum(known))
    if len(known) == len(usage):
        return str(total)
    return f"{total} ({len(known)} of {len(usage)} trials)"


def _mixed_instructions(records: list[Record]) -> list[tuple[str, str, int]]:
    """Return ``(task, arm, hash count)`` where ``instructions_sha256`` varies.

    ``instructions_sha256`` hashes the files a trial was given (the protocol
    bundle for ``treatment``), so it is the protocol identity that matters.
    The git SHA is not: a harness-only commit or untracked run data changes
    it while the delivered text stays the same.

    Args:
        records: Trial records.

    Returns:
        Sorted entries for each task and arm with more than one hash.

    Raises:
        None.

    Time complexity:
        O(N + K log K) for N records and K task-arm groups.

    Space complexity:
        O(N).
    """
    hashes: dict[tuple[str, str], set[str]] = defaultdict(set)
    for record in records:
        key = (_str(record.get("task_id")), _str(record.get("arm")))
        hashes[key].add(_str(record.get("instructions_sha256")))
    return [
        (task, arm, len(found))
        for (task, arm), found in sorted(hashes.items())
        if len(found) > 1
    ]


def _uncontained(records: list[Record]) -> list[Record]:
    """Return trials whose builder could read the repository's task files."""
    return [
        r
        for r in records
        if r.get("host_repo_access") is True
        or _str(r.get("isolation")) in UNCONTAINED_ISOLATION
    ]


def _containment_lines(records: list[Record]) -> list[str]:
    """State each builder isolation mode used, and warn on uncontained ones."""
    counts = Counter(_str(r.get("isolation")) or NOT_RECORDED for r in records)
    parts = [
        f"{name} ({count} trial{'' if count == 1 else 's'})"
        for name, count in sorted(counts.items())
    ]
    lines = [f"- Builder containment: {', '.join(parts) or 'none'}."]
    uncontained = _uncontained(records)
    if uncontained:
        lines.append(
            f"- WARNING: {len(uncontained)} trial(s) ran without filesystem "
            "containment (`home` or `cli-native`, `host_repo_access`): their "
            "builders could read every task's `reference/` and `hidden-tests/`, "
            "so their results may be contaminated."
        )
    return lines


def _calibration(record: Record) -> str:
    """Describe a trial's non-default builder caps, or ``""``."""
    parts: list[str] = []
    turns = _num(record.get("max_turns"))
    if turns is not None:
        parts.append(f"max turns {int(turns)}")
    if tools := _str(record.get("allowed_tools")):
        parts.append(f"tools {_one_line(tools)}")
    if _str(record.get("baseline_gates_mode")) == "minimal":
        parts.append("baseline gates minimal")
    return ", ".join(parts)


def _temperature_line(records: list[Record]) -> str:
    """State whether sampling temperature was controlled."""
    values = sorted(
        {t for r in records if (t := _num(r.get("temperature"))) is not None}
    )
    if not values:
        return (
            "- Sampling temperature: not controlled (the builder CLI exposes no "
            "setting; records hold null)."
        )
    return (
        f"- Sampling temperature: recorded as {', '.join(map(str, values))}. The "
        "harness only passes it to the agent as `EVAL_TEMPERATURE`, and the "
        "bundled Claude adapter does not send it to the model, so treat it as "
        "not controlled."
    )


def _calibration_lines(records: list[Record]) -> list[str]:
    """State the builder caps used; nothing when every trial ran the default."""
    counts = Counter(_calibration(r) or "default" for r in records)
    if set(counts) <= {"default"}:
        return []
    parts = [
        f"{name} ({count} trial{'' if count == 1 else 's'})"
        for name, count in sorted(counts.items())
    ]
    lines = [f"- Builder caps: {'; '.join(parts)}."]
    if len(counts) > 1:
        lines.append(
            "- WARNING: trials ran under different builder caps; their results "
            "are not comparable."
        )
    if any(_str(r.get("baseline_gates_mode")) == "minimal" for r in records):
        lines.append(
            "- Baseline arms got a minimal `GATES.md` (no lint, type or banned "
            "pattern rules). The treatment arm still saw the full gates, so the "
            "difference includes that information, not only the protocol."
        )
    return lines


def _calibration_kit(records: list[Record]) -> list[str]:
    """Return the build flags that repeat the run's non-default caps."""
    flags: set[str] = set()
    for record in records:
        agent: list[str] = []
        turns = _num(record.get("max_turns"))
        if turns is not None:
            agent.append(f"--max-turns {int(turns)}")
        if tools := _str(record.get("allowed_tools")):
            agent.append(f"--allowed-tools {shlex.quote(_one_line(tools))}")
        if agent:
            flags.add(f"claude-trial-agent.py {' '.join(agent)}  # in --agent-cmd")
        if _str(record.get("baseline_gates_mode")) == "minimal":
            flags.add("run-ab-suite.py --baseline-gates-mode minimal")
    if not flags:
        return []
    return [
        "The builds used these non-default settings:",
        "",
        "```sh",
        *sorted(flags),
        "```",
        "",
    ]


def _limits(
    sealed: list[Record],
    records: list[Record],
    reviews: list[Record],
    excluded: list[tuple[str, str]],
    unknown_edge: list[str],
    unmapped: list[str],
    builder_effort: str,
    timeout_seconds: str,
    superseded: list[str],
) -> list[str]:
    """Render the method and limits section, including every exclusion."""
    models = sorted({_str(r.get("model_id")) for r in records})
    shas = sorted({_str(r.get("protocol_git_sha")) for r in records})
    seeds = sorted({int(s) for r in records if (s := _num(r.get("seed"))) is not None})
    lines = ["## Method and limits", ""]
    lines += [
        f"- Models: {', '.join(models) or 'none'}.",
        f"- Protocol git SHA (information only; `-dirty` also counts untracked "
        f"run data): {', '.join(shas) or 'none'}.",
        f"- Seeds are repeat indices ({', '.join(map(str, seeds)) or 'none'}), "
        "not sampling seeds: they label repeated runs of the same task.",
        f"- Builder effort: {builder_effort}. Timeout per trial: {timeout_seconds}.",
        *_containment_lines(records),
        *_calibration_lines(records),
        _temperature_line(records),
        "- Blinding: reviewers saw each pair as sides A and B; the sealed "
        "mapping was applied only when building this report.",
        _strip_mode_line(sealed),
        *superseded,
    ]
    mixed = _mixed_instructions(records)
    if mixed:
        lines += [
            f"- WARNING: task {task} arm {arm} has {count} instructions hashes; "
            "its trials got different protocol text and are not comparable."
            for task, arm, count in mixed
        ]
    else:
        lines.append(
            "- Delivered instructions (`instructions_sha256`): one hash per task "
            "and arm, so every trial of a task and arm got the same text."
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
        for r in _unretried(reviews)
        if _str(r.get("status")) not in {"OK", "LEAK"}
    )
    lines += [f"- {entry}" for entry in bad] if bad else ["None."]
    lines += _leak_section(_leak_pairs(reviews, sealed), _mappings(sealed))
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
    lines += ["", "### Why code-only blinding fell back to standard", ""]
    reasons = _strip_errors(sealed)
    lines += [f"- {entry}" for entry in reasons] if reasons else ["None."]
    return [*lines, ""]


def _strip_mode_line(sealed: list[Record]) -> str:
    """State how many pairs were blinded in each strip mode."""
    modes = Counter(_str(row.get("strip_mode"), "standard") for row in sealed)
    if not modes:
        return "- Blinding strip mode: no sealed mapping recorded."
    parts = [
        f"{mode} for {modes[mode]} pair(s)"
        if index == 0
        else f"{mode} for {modes[mode]}"
        for index, mode in enumerate(sorted(modes))
    ]
    note = (
        " (code-only removed both sides' own tests, notes, comments, and "
        "docstrings; its `tests` scores are not counted)"
        if CODE_ONLY in modes
        else ""
    )
    fell_back = sum(
        row.get("requested_strip_mode") == CODE_ONLY
        and row.get("strip_mode") != CODE_ONLY
        for row in sealed
    )
    if fell_back:
        note += (
            f"; code-only was asked for but {fell_back} pair(s) fell back to "
            "standard on both sides (reasons below)"
        )
    return f"- Blinding strip mode: {', '.join(parts)}{note}."


def _strip_errors(sealed: list[Record]) -> list[str]:
    """List why pairs fell back: unstrippable files or changed behaviour."""
    found: list[str] = []
    for row in sealed:
        problems = row.get("strip_fallback")
        for problem in problems if isinstance(problems, list) else []:
            found.append(f"{_str(row.get('pair_id'))}: {problem}")
        errors = _dict(row.get("strip_errors"))
        for side in ("A", "B"):
            items = errors.get(side)
            for item in items if isinstance(items, list) else []:
                found.append(f"{_str(row.get('pair_id'))} side {side}: {item}")
    return found


def _shown_path(path: Path) -> str:
    """Return ``path`` relative to the repo root when inside it, else as given."""
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _rerun_kit(
    run_dir: Path,
    *,
    records: list[Record],
    builder_effort: str,
    timeout_seconds: str,
    unknown_trial_usd: float,
    budget_run_dirs: list[Path],
    headline_note: str,
) -> list[str]:
    """Render the rerun kit: the committed inputs and the full rebuild command.

    Only files a clean checkout has are checked for, so the kit (and the whole
    report) reads the same when rebuilt from the committed files alone.

    Args:
        run_dir: Run directory.
        records: Trial records, for the build settings that need repeating.
        builder_effort: ``--builder-effort`` value used for this report.
        timeout_seconds: ``--timeout-seconds`` value used for this report.
        unknown_trial_usd: ``--unknown-trial-usd`` value used for this report.
        budget_run_dirs: ``--budget-run-dirs`` values used for this report.
        headline_note: ``--headline-note`` text used for this report.

    Returns:
        Report lines for the Rerun kit section.

    Raises:
        None.

    Time complexity:
        O(D) for D budget run dirs.

    Space complexity:
        O(D).
    """
    names = (
        "records.jsonl",
        "records.crashed.jsonl",
        "measurements.jsonl",
        "reviews.jsonl",
        "spend.jsonl",
        MAPPINGS_NAME,
    )
    lines = ["## Rerun kit", ""]
    for name in names:
        state = "present" if (run_dir / name).is_file() else "absent"
        lines.append(f"- `{name}`: {state}")
    args = [f"--run-dir {shlex.quote(_shown_path(run_dir))}"]
    if builder_effort != NOT_RECORDED:
        args.append(f"--builder-effort {shlex.quote(builder_effort)}")
    if timeout_seconds != NOT_RECORDED:
        args.append(f"--timeout-seconds {shlex.quote(timeout_seconds)}")
    args.append(f"--unknown-trial-usd {unknown_trial_usd:.2f}")
    if headline_note:
        args.append(f"--headline-note {shlex.quote(headline_note)}")
    if budget_run_dirs:
        args.append(
            "--budget-run-dirs "
            + " ".join(shlex.quote(_shown_path(d)) for d in budget_run_dirs)
        )
    lines += [
        "",
        f"`{MAPPINGS_NAME}` is the side mapping copied from the sealed mappings "
        "after the reviews. The builder `workspaces/`, the blinded `blind/` "
        "copies, and the raw `reviews/` answers stay local; the report does not "
        "need them.",
        "",
        "Rebuild this report from the raw data with:",
        "",
        "```sh",
        " \\\n  ".join(["python3 scripts/build-uplift-report.py", *args]),
        "```",
        "",
        *_calibration_kit(records),
    ]
    return lines


def _model_of(record: Record) -> str:
    """Return a trial record's builder model."""
    return _str(record.get("model_id"), "unknown")


def _models(records: list[Record]) -> list[str]:
    """Return the builder models of a run, sorted."""
    return sorted({_model_of(r) for r in records})


def _legacy_owners(records: list[Record], sealed: list[Record]) -> dict[str, str]:
    """Name the builder of each pair's rows that were written without one.

    Rows from before pairs were keyed by model belong to the pair's only
    model, or to the only one that has no model-tagged sealed mapping. When no
    model has both arms, the pair is mismatched and counts for nobody, so any
    one of them may hold its rows.
    """
    candidates: dict[str, dict[str, set[str]]] = defaultdict(dict)
    for record in records:
        arms = candidates[_str(record.get("pair_id"))]
        arms.setdefault(_model_of(record), set()).add(_str(record.get("arm")))
    tagged = {
        (_str(row.get("pair_id")), _str(row.get("model_id")))
        for row in sealed
        if row.get("model_id")
    }
    owners: dict[str, str] = {}
    for pair_id, models in candidates.items():
        if not any(arms >= set(ARMS) for arms in models.values()):
            left = {min(models)}
        elif len(models) == 1:
            left = set(models)
        else:
            left = {m for m in models if (pair_id, m) not in tagged}
        if len(left) == 1:
            owners[pair_id] = next(iter(left))
    return owners


def _with_builder(
    rows: list[Record], field: str, owners: dict[str, str]
) -> list[Record]:
    """Fill each row's builder ``field``; ``""`` when no model can claim it."""
    return [
        row
        if row.get(field)
        else {**row, field: owners.get(_str(row.get("pair_id")), "")}
        for row in rows
    ]


def _scoped(rows: list[Record], field: str) -> list[Record]:
    """Make pair ids unique across models: ``pair [model]``."""
    return [
        {**row, "pair_id": f"{_str(row.get('pair_id'))} [{_str(row.get(field))}]"}
        for row in rows
    ]


def _by_model(sections: dict[str, list[str]]) -> list[str]:
    """Join one section rendered per model; one model renders unchanged.

    With several models the section heading comes once, each model gets a
    ``###`` heading, and the section's own ``###`` headings move down a level.
    """
    rendered = list(sections.values())
    if len(rendered) == 1:
        return rendered[0]
    lines = [rendered[0][0], ""]
    for model, section in sections.items():
        body = [f"#{line}" if line.startswith("### ") else line for line in section[1:]]
        while body and not body[0]:
            body.pop(0)
        lines += [f"### {model}", "", *body]
        if lines[-1]:
            lines.append("")
    return lines


class _ModelRun(NamedTuple):
    """The inputs of one builder model (all of them in a single-model run)."""

    records: list[Record]
    eligible: dict[PairKey, dict[str, Record]]
    measurements: list[Record]
    sealed: list[Record]
    reviews: list[Record]  # current rows only


def _review_parts(run: _ModelRun) -> tuple[list[str], list[str], str]:
    """Render review scores and findings, and the blinding warning if any.

    A leaking pair was never reviewed blind, and a pair outside the uplift
    (BLOCKED, missing, or mismatched arm) is not a fair comparison: none of
    their reviews count.
    """
    mappings = _mappings(run.sealed)
    leak_ids = set(_leak_pairs(run.reviews, run.sealed))
    blocked_ids = {
        _str(r.get("pair_id")) for r in _latest_arms(run.records) if _is_blocked(r)
    }
    paired_ids = {key[2] for key in run.eligible} - blocked_ids
    reviewed = [
        r for r in run.reviews if _str(r.get("pair_id")) in paired_ids - leak_ids
    ]
    unpaired = {_str(r.get("pair_id")) for r in run.reviews} - paired_ids - leak_ids
    scores = _review_scores(reviewed, mappings)
    if leak_ids:
        scores += [
            f"{len(leak_ids)} LEAK pair(s) are left out of the review sections "
            "(see Method and limits).",
            "",
        ]
    if unpaired:
        scores += [
            f"{len(unpaired)} pair(s) with a BLOCKED, missing, or "
            "mismatched arm are left out of the review sections (see Method "
            "and limits).",
            "",
        ]
    scores += _guess_section(reviewed, mappings)
    warning = _confounded_warning(*_guess_tally(reviewed, mappings))
    return scores, _findings(reviewed, mappings), warning


def build_report(
    run_dir: Path,
    *,
    builder_effort: str = NOT_RECORDED,
    timeout_seconds: str = NOT_RECORDED,
    unknown_trial_usd: float = DEFAULT_UNKNOWN_TRIAL_USD,
    budget_run_dirs: list[Path] | None = None,
    headline_note: str = "",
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
        headline_note: Text shown under Headline, such as a deviation from
            the run plan; whitespace is collapsed to single spaces.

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
    headline_note = " ".join(headline_note.split())
    _spend.require_run_dirs(earlier_dirs)
    records = _read_jsonl(run_dir / "records.jsonl")
    measurements = _read_jsonl(run_dir / "measurements.jsonl")
    sealed = _load_sealed(run_dir)
    reviews = _read_jsonl(run_dir / "reviews.jsonl")
    eligible, excluded = _split_pairs(records)
    models = _models(records)
    several = len(models) > 1
    runs: dict[str, _ModelRun] = {}
    unclaimed: list[Record] = []
    if several:
        owners = _legacy_owners(records, sealed)
        sealed = _with_builder(sealed, "model_id", owners)
        measurements = _with_builder(measurements, "model_id", owners)
        reviews = _with_builder(reviews, "builder_model_id", owners)
        unclaimed = [
            r for r in reviews if _str(r.get("builder_model_id")) not in models
        ]
        for model in models:
            mine = [row for row in sealed if _str(row.get("model_id")) == model]
            runs[model] = _ModelRun(
                [r for r in records if _model_of(r) == model],
                {k: v for k, v in eligible.items() if k[0] == model},
                [m for m in measurements if _str(m.get("model_id")) == model],
                mine,
                _current_reviews(
                    [r for r in reviews if _str(r.get("builder_model_id")) == model],
                    mine,
                ),
            )
    else:
        runs[models[0] if models else ""] = _ModelRun(
            records,
            eligible,
            measurements,
            sealed,
            _current_reviews(reviews, sealed),
        )
    lines = [f"# Protocol Uplift Report: {run_dir.name}", ""]
    if _mixed_instructions(records):
        lines += [
            "> WARNING: trials of the same task and arm got different protocol "
            "text (`instructions_sha256` differs; see Method and limits). Treat "
            "the uplift as invalid until the run is redone with one protocol.",
            "",
        ]
    uncontained = _uncontained(records)
    if uncontained:
        lines += [
            f"> WARNING: UNCONTAINED builds. {len(uncontained)} trial(s) ran with "
            "`--isolation home` or `cli-native`, where the builder could read "
            "every task's `reference/` and `hidden-tests/`. Treat their pass "
            "rates and reviews as possibly contaminated (see Method and limits).",
            "",
        ]
    totals = _edge_totals(records)
    parts = {model: _review_parts(run) for model, run in runs.items()}
    for model, (_, _, warning) in parts.items():
        if warning:
            note = f" (builder model {model})" if several else ""
            lines += [f"> {warning}{note}", ""]
    lines += _headline(eligible, len(excluded), headline_note)
    lines += _by_model(
        {m: _edge_cases(run.eligible, totals) for m, run in runs.items()}
    )
    lines += _by_model(
        {m: _runtime(run.measurements, run.records) for m, run in runs.items()}
    )
    lines += _by_model({m: scores for m, (scores, _, _) in parts.items()})
    lines += _by_model({m: findings for m, (_, findings, _) in parts.items()})
    lines += _cost(run_dir, records, measurements, unknown_trial_usd, earlier_dirs)

    # The exclusion lists name pairs, so with several models each says which.
    all_sealed: list[Record] = []
    all_reviews: list[Record] = []
    all_records: list[Record] = []
    unknown_edge: list[str] = []
    unmapped = [f"{_str(r.get('pair_id'))} {_str(r.get('role'))}" for r in unclaimed]
    for model, run in runs.items():
        mappings = _mappings(run.sealed)
        tag = f" [{model}]" if several else ""
        unmapped += [
            f"{_str(r.get('pair_id'))}{tag} {_str(r.get('role'))}"
            for r in run.reviews
            if _str(r.get("pair_id")) not in mappings
        ]
        unknown_edge += [f"{e}{tag}" for e in _edge_unknown(run.eligible, totals)]
        if several:
            all_sealed += _scoped(run.sealed, "model_id")
            all_reviews += _scoped(run.reviews, "builder_model_id")
            all_records += _scoped(run.records, "model_id")
        else:
            all_sealed, all_reviews, all_records = run.sealed, run.reviews, records
    lines += _limits(
        all_sealed,
        all_records,
        all_reviews,
        excluded,
        unknown_edge,
        sorted(unmapped),
        builder_effort,
        timeout_seconds,
        _superseded_review_lines(reviews, several=several),
    )
    lines += _rerun_kit(
        run_dir,
        records=records,
        builder_effort=builder_effort,
        timeout_seconds=timeout_seconds,
        unknown_trial_usd=unknown_trial_usd,
        budget_run_dirs=earlier_dirs,
        headline_note=headline_note,
    )
    return "\n".join(lines).rstrip("\n") + "\n"


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0] if __doc__ else ""
    )
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--builder-effort", default=NOT_RECORDED)
    parser.add_argument("--timeout-seconds", default=NOT_RECORDED)
    parser.add_argument(
        "--headline-note",
        default="",
        help="text shown under Headline, such as a deviation from the run plan",
    )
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

    First copies the sealed mappings from ``blind/`` to ``mappings.jsonl``
    (when ``blind/`` has any), so the committed files alone rebuild the report.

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
        export_mappings(run_dir)
        text = build_report(
            run_dir,
            builder_effort=args.builder_effort,
            timeout_seconds=args.timeout_seconds,
            unknown_trial_usd=args.unknown_trial_usd,
            budget_run_dirs=args.budget_run_dirs,
            headline_note=args.headline_note,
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
