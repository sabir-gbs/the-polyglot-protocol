"""Campaign spend for the protocol uplift benchmark, over one or more run dirs.

One definition of spend, shared by ``run-ab-suite.py`` (stop before a build
trial that could pass the cap), ``review-pairs.py`` (stop before a review call
once the cap is reached), and ``build-uplift-report.py`` (the report's total).
For each run directory it adds:

- builder ``usage.cost_usd`` from ``records.jsonl``;
- builder ``usage.cost_usd`` from ``records.crashed.jsonl`` (crashed trials);
- every ``spend.jsonl`` row except ``stage == "build"``.

A trial whose ``usage`` or ``usage.cost_usd`` is missing, null, NaN,
infinite or negative is charged a per-trial ceiling, so an unknown cost never
undercounts; such a ``spend.jsonl`` row is an error. Builds are counted
from the records only; a ``build`` row in ``spend.jsonl`` is ignored (and
counted as ignored) so a build is never charged twice.

A missing run directory spends nothing, because the current run's own
directory may not exist yet. Earlier run dirs named with ``--budget-run-dirs``
must exist, so callers check them with ``require_run_dirs`` first: a typo
there would otherwise drop that run's spend from the cap.

The scripts above import these functions. Run as a command it prints one
JSON object, the same numbers they use::

    python scripts/uplift-spend.py --run-dir RUN [--budget-run-dirs DIR ...]

``run`` is the breakdown of ``--run-dir`` and ``campaign_total_usd`` adds the
earlier run dirs. Exit 2 means bad input; the reason is on standard error.
"""

import argparse
import json
import math
import sys
from pathlib import Path
from typing import TypedDict

DEFAULT_UNKNOWN_TRIAL_USD = 1.00
RECORDS_NAME = "records.jsonl"
CRASHED_NAME = "records.crashed.jsonl"
LEDGER_NAME = "spend.jsonl"
BUILD_STAGE = "build"


class RunSpend(TypedDict):
    """Spend of one run directory, in USD, with unknown-cost trials charged."""

    builds_usd: float
    builds_unknown: int
    crashed_usd: float
    crashed_unknown: int
    ledger_confirmed: dict[str, float]
    ledger_estimated: dict[str, float]
    ignored_build_rows: int
    total_usd: float


def _read_jsonl(path: Path) -> list[dict[str, object]]:
    """Read JSON Lines objects from ``path``; a missing file is an empty list.

    Raises:
        ValueError: If a line is not valid JSON or not an object.
    """
    if not path.is_file():
        return []
    rows: list[dict[str, object]] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict):
            msg = f"{path}:{number}: expected a JSON object"
            raise ValueError(msg)
        rows.append(row)
    return rows


def _number(value: object) -> float | None:
    """Return ``value`` as a float when it is a finite number >= 0, else ``None``.

    NaN, infinite, and negative costs are not real spend: a NaN total would
    compare false against the cap and never stop a run.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    # A comparison, not ``isfinite``: a huge int overflows it.
    if not 0 <= value <= sys.float_info.max:
        return None
    return float(value)


def trial_costs(rows: list[dict[str, object]]) -> tuple[float, int]:
    """Return ``(known cost, unknown count)`` over trial rows' ``usage``.

    A trial with an unknown total still adds its ``known_cost_usd``, and
    counts one unknown per call in ``unknown_cost_calls``. A row without
    those keys counts as one unknown.

    Args:
        rows: Trial records or crashed-trial entries.

    Returns:
        The summed known costs and how many unknown ones to charge.

    Raises:
        None.

    Time complexity:
        O(N) for N rows.

    Space complexity:
        O(1).
    """
    known = 0.0
    unknown = 0
    for row in rows:
        raw = row.get("usage")
        usage: dict[str, object] = raw if isinstance(raw, dict) else {}
        cost = _number(usage.get("cost_usd"))
        if cost is not None:
            known += cost
            continue
        known += _number(usage.get("known_cost_usd")) or 0.0
        calls = usage.get("unknown_cost_calls")
        unknown += calls if isinstance(calls, int) and calls > 0 else 1
    return known, unknown


def run_spend(run_dir: Path, unknown_trial_usd: float) -> RunSpend:
    """Compute the spend of one run directory.

    Args:
        run_dir: Run directory; missing files count as no spend.
        unknown_trial_usd: Ceiling charged for each trial with unknown cost.

    Returns:
        The per-source breakdown and ``total_usd``.

    Raises:
        ValueError: If a file holds a malformed line, or a ledger row's
            ``cost_usd`` is not a finite number >= 0.

    Time complexity:
        O(N + C + L) over records, crashed trials, and ledger rows.

    Space complexity:
        O(N + C + L) while the files are read.
    """
    builds_known, builds_unknown = trial_costs(_read_jsonl(run_dir / RECORDS_NAME))
    crashed_known, crashed_unknown = trial_costs(_read_jsonl(run_dir / CRASHED_NAME))
    confirmed: dict[str, float] = {}
    estimated: dict[str, float] = {}
    ignored = 0
    ledger = run_dir / LEDGER_NAME
    for row in _read_jsonl(ledger):
        cost = _number(row.get("cost_usd"))
        if cost is None:
            msg = f"{ledger}: cost_usd must be a finite number >= 0: {row}"
            raise ValueError(msg)
        stage = row.get("stage")
        stage_name = stage if isinstance(stage, str) else "unknown"
        if stage_name == BUILD_STAGE:
            ignored += 1
            continue
        bucket = estimated if row.get("estimated") is True else confirmed
        bucket[stage_name] = bucket.get(stage_name, 0.0) + cost
    builds_usd = builds_known + builds_unknown * unknown_trial_usd
    crashed_usd = crashed_known + crashed_unknown * unknown_trial_usd
    total = builds_usd + crashed_usd + sum(confirmed.values()) + sum(estimated.values())
    return RunSpend(
        builds_usd=builds_usd,
        builds_unknown=builds_unknown,
        crashed_usd=crashed_usd,
        crashed_unknown=crashed_unknown,
        ledger_confirmed=confirmed,
        ledger_estimated=estimated,
        ignored_build_rows=ignored,
        total_usd=total,
    )


def require_run_dirs(run_dirs: list[Path]) -> None:
    """Require every listed earlier run dir to exist as a directory.

    ``run_spend`` counts a missing directory as no spend, which is right for
    the current run's own (possibly new) directory but wrong for a listed
    earlier run: a mistyped ``--budget-run-dirs`` path would add $0 and drop
    that run's spend from the cap. Callers pass only the listed dirs here.

    Args:
        run_dirs: Earlier run dirs named with ``--budget-run-dirs``.

    Returns:
        None.

    Raises:
        ValueError: Naming the first entry that is missing or not a directory.

    Time complexity:
        O(D) for D directories.

    Space complexity:
        O(1).
    """
    for run_dir in run_dirs:
        if not run_dir.exists():
            msg = f"--budget-run-dirs: run dir does not exist: {run_dir}"
            raise ValueError(msg)
        if not run_dir.is_dir():
            msg = f"--budget-run-dirs: not a directory: {run_dir}"
            raise ValueError(msg)


def require_finite_non_negative(flag: str, value: float) -> None:
    """Require a USD amount flag to be a finite number >= 0.

    Args:
        flag: The flag name, for the message (e.g. ``--budget-usd``).
        value: The parsed value.

    Returns:
        None.

    Raises:
        ValueError: If ``value`` is NaN, infinite, or negative.

    Time complexity:
        O(1).

    Space complexity:
        O(1).
    """
    if not math.isfinite(value) or value < 0:
        msg = f"{flag} must be a finite number >= 0, got {value}"
        raise ValueError(msg)


def campaign_total(run_dirs: list[Path], unknown_trial_usd: float) -> float:
    """Return the total spend over ``run_dirs``, each directory counted once.

    Args:
        run_dirs: Run directories of the campaign (tuning rounds and pilot).
        unknown_trial_usd: Ceiling charged for each trial with unknown cost.

    Returns:
        Total spend in USD.

    Raises:
        ValueError: As ``run_spend``.

    Time complexity:
        O(D * (N + C + L)) for D directories.

    Space complexity:
        O(D + N + C + L).
    """
    seen: set[Path] = set()
    total = 0.0
    for run_dir in run_dirs:
        key = run_dir.resolve()
        if key in seen:
            continue
        seen.add(key)
        total += run_spend(run_dir, unknown_trial_usd)["total_usd"]
    return total


def main(argv: list[str] | None = None) -> int:
    """Print the spend of a run dir and of its campaign as JSON.

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]``).

    Returns:
        ``0`` on success, ``2`` for a missing directory, a bad amount or an
        unreadable spend file.

    Raises:
        None.

    Time complexity:
        O(D * (N + C + L)) for D directories.

    Space complexity:
        O(D + N + C + L).
    """
    parser = argparse.ArgumentParser(
        description="Print the spend of a run dir and of its campaign."
    )
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument(
        "--budget-run-dirs",
        nargs="+",
        type=Path,
        default=[],
        metavar="DIR",
        help="earlier run dirs of the campaign (each must exist)",
    )
    parser.add_argument(
        "--unknown-trial-usd",
        type=float,
        default=DEFAULT_UNKNOWN_TRIAL_USD,
        help="spend charged for a trial whose cost is unknown",
    )
    args = parser.parse_args(argv)
    run_dir: Path = args.run_dir
    unknown_trial_usd: float = args.unknown_trial_usd
    try:
        # A mistyped path would otherwise print a total of zero.
        if not run_dir.is_dir():
            msg = f"--run-dir: not a directory: {run_dir}"
            raise ValueError(msg)
        require_run_dirs(args.budget_run_dirs)
        require_finite_non_negative("--unknown-trial-usd", unknown_trial_usd)
        total = campaign_total([run_dir, *args.budget_run_dirs], unknown_trial_usd)
        result = {
            "run": run_spend(run_dir, unknown_trial_usd),
            "campaign_total_usd": total,
        }
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
