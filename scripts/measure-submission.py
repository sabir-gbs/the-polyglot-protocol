"""Measure the runtime cost of a graded submission for the uplift benchmark.

Copies the submission, the task's locked scaffold files, and the grader-owned
``bench/`` inputs into a temporary workdir, runs the optional ``build`` command,
then runs each ``measure.commands`` entry ``repeats`` times. Every repeat runs in
its own fresh helper process that reads ``RUSAGE_CHILDREN`` after the command
exits, so peak memory from one repeat never leaks into the next. A repeat that
crashes or times out makes the whole command ``FAILED`` with no timing fields,
so a broken run can never look fast.

Usage:
    python3 scripts/measure-submission.py --task ID --submission DIR --arm ARM \\
        --pair-id P --seed N --model-id M --out FILE
    python3 scripts/measure-submission.py --run-dir evals/results/<run-name>

A crash while measuring one submission (or a kept workspace that is missing)
is written as ``FAILED`` records, so a run-directory loop never stops early
and never drops a submission. A ``--run-dir`` rerun skips every trial (model,
pair, arm) that already has a row in the output file, so it never duplicates
rows and only measures trials added since; delete a trial's rows to measure
it again.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVALS_DIR = ROOT / "evals" / "tasks"
DEFAULT_BUILD_TIMEOUT = 600
GPU_SAMPLE_SECONDS = 0.2
KPI_PATTERN = re.compile(r"^KPI (\S+) (\S+) (\S+)\s*$")
GPU_QUERY = [
    "nvidia-smi",
    "--query-compute-apps=pid,used_gpu_memory",
    "--format=csv,noheader,nounits",
]

# Runs inside a fresh interpreter: start the command, wait, report rusage.
HELPER_CODE = """
import json, resource, subprocess, sys, time
cmd, cwd = sys.argv[1], sys.argv[2]
start = time.perf_counter()
proc = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True,
                      errors="replace")
wall = time.perf_counter() - start
ru = resource.getrusage(resource.RUSAGE_CHILDREN)
print(json.dumps({"exit": proc.returncode, "wall": wall,
                  "cpu": ru.ru_utime + ru.ru_stime, "rss": ru.ru_maxrss,
                  "stdout": proc.stdout, "stderr": proc.stderr[-2000:]}))
"""


def summarize(values: list[float]) -> dict[str, float]:
    """Return median, min, and max of a non-empty list.

    Args:
        values: Samples, at least one.

    Returns:
        Mapping with ``median``, ``min``, and ``max``.

    Raises:
        statistics.StatisticsError: If ``values`` is empty.

    Time complexity:
        O(N log N) for N samples.

    Space complexity:
        O(N) for the sorted copy.
    """
    return {
        "median": float(statistics.median(values)),
        "min": float(min(values)),
        "max": float(max(values)),
    }


def process_tree(root_pid: int) -> set[int]:
    """List a process and all of its descendants using ``/proc``.

    Args:
        root_pid: Process id at the top of the tree.

    Returns:
        Set of pids including ``root_pid``.

    Raises:
        None.

    Time complexity:
        O(P) for P running processes.

    Space complexity:
        O(P) for the parent map.
    """
    children: dict[int, list[int]] = {}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text(encoding="utf-8")
            ppid = int(stat.rsplit(")", 1)[1].split()[1])
        except OSError, ValueError, IndexError:
            continue
        children.setdefault(ppid, []).append(int(entry.name))
    tree = {root_pid}
    stack = [root_pid]
    while stack:
        for child in children.get(stack.pop(), []):
            if child not in tree:
                tree.add(child)
                stack.append(child)
    return tree


def query_gpu_processes() -> dict[int, int] | None:
    """Read per-process GPU memory from ``nvidia-smi``.

    Args:
        None.

    Returns:
        Mapping of pid to MiB, or ``None`` when ``nvidia-smi`` is unavailable.

    Raises:
        None.

    Time complexity:
        O(G) for G GPU processes.

    Space complexity:
        O(G).
    """
    try:
        out = subprocess.run(  # noqa: S603
            GPU_QUERY, capture_output=True, text=True, timeout=10, check=False
        )
    except OSError, subprocess.SubprocessError:
        return None
    if out.returncode != 0:
        return None
    usage: dict[int, int] = {}
    for line in out.stdout.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            usage[int(parts[0])] = int(parts[1])
    return usage


def _sample_gpu(root_pid: int, stop: threading.Event, peak: list[float]) -> None:
    """Sample GPU memory for a process tree until ``stop`` is set.

    Args:
        root_pid: Helper process id whose tree is watched.
        stop: Event that ends sampling.
        peak: Two-item list: max MiB seen, and count of successful samples.

    Returns:
        None.

    Raises:
        None.

    Time complexity:
        O(S * P) for S samples and P processes.

    Space complexity:
        O(P).
    """
    while True:
        usage = query_gpu_processes()
        if usage is None:
            return
        tree = process_tree(root_pid)
        total = sum(mib for pid, mib in usage.items() if pid in tree)
        peak[0] = max(peak[0], float(total))
        peak[1] += 1.0
        if stop.wait(GPU_SAMPLE_SECONDS):
            return


def _kill_group(proc: subprocess.Popen[str]) -> None:
    """Kill the helper's whole process group, ignoring already-dead groups."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)


def run_once(
    command: str, workdir: Path, timeout: float, *, sample_gpu: bool
) -> dict[str, object]:
    """Run one repeat of a command in a fresh helper process.

    Args:
        command: Shell command to run.
        workdir: Working directory for the command.
        timeout: Wall-clock limit in seconds.
        sample_gpu: Whether to sample GPU memory while the command runs.

    Returns:
        Dict with ``error`` (str or None) and, on success, ``wall``, ``cpu``,
        ``rss``, ``stdout``, and ``gpu`` (MiB peak or None).

    Raises:
        None.

    Time complexity:
        O(T) for the command run time T.

    Space complexity:
        O(O) for captured output O.
    """
    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", HELPER_CODE, command, str(workdir)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    stop = threading.Event()
    peak = [0.0, 0.0]
    sampler: threading.Thread | None = None
    if sample_gpu:
        sampler = threading.Thread(
            target=_sample_gpu, args=(proc.pid, stop, peak), daemon=True
        )
        sampler.start()
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        proc.communicate()
        return {"error": f"timeout after {timeout:g}s"}
    finally:
        stop.set()
        if sampler is not None:
            sampler.join(timeout=15)
    try:
        info = json.loads(stdout.strip().splitlines()[-1])
    except ValueError, IndexError:
        return {"error": f"measurement helper failed: {stderr.strip()[-300:]}"}
    if info["exit"] != 0:
        tail = str(info["stderr"]).strip()[-300:]
        return {"error": f"exit code {info['exit']}: {tail}"}
    info["error"] = None
    info["gpu"] = peak[0] if peak[1] > 0 else None
    return dict(info)


def parse_kpis(stdout: str) -> dict[str, tuple[float, str]]:
    """Parse ``KPI <name> <value> <unit>`` lines, keeping the last per name.

    Args:
        stdout: Captured command output.

    Returns:
        Mapping of name to ``(value, unit)``.

    Raises:
        ValueError: If a KPI value is ``nan`` or infinite.

    Time complexity:
        O(L) for L lines.

    Space complexity:
        O(K) for K distinct KPI names.
    """
    found: dict[str, tuple[float, str]] = {}
    for line in stdout.splitlines():
        match = KPI_PATTERN.match(line)
        if match is None:
            continue
        try:
            value = float(match.group(2))
        except ValueError:
            continue
        if not math.isfinite(value):
            msg = f"KPI {match.group(1)} is not finite: {match.group(2)}"
            raise ValueError(msg)
        found[match.group(1)] = (value, match.group(3))
    return found


def _record(
    base: dict[str, object], name: str, status: str, error: str | None
) -> dict[str, object]:
    """Build an empty measurement record with no metrics."""
    return {
        **base,
        "name": name,
        "status": status,
        "repeats": 0,
        "wall_s": None,
        "cpu_s": None,
        "max_rss_kib": None,
        "gpu_mem_mib": None,
        "kpis": {},
        "error": error,
    }


def _measure_command(
    spec: dict[str, object],
    workdir: Path,
    repeats: int,
    uses_gpu: bool,
    base: dict[str, object],
) -> dict[str, object]:
    """Run all repeats of one command and build its measurement record."""
    name = str(spec["name"])
    timeout = float(str(spec.get("timeout_seconds", 60)))
    walls: list[float] = []
    cpus: list[float] = []
    rss: list[float] = []
    gpus: list[float] = []
    kpi_values: dict[str, list[float]] = {}
    units: dict[str, str] = {}
    gpu_missing = False
    for index in range(1, repeats + 1):
        result = run_once(str(spec["command"]), workdir, timeout, sample_gpu=uses_gpu)
        if result["error"] is not None:
            return _record(base, name, "FAILED", f"repeat {index}: {result['error']}")
        walls.append(float(str(result["wall"])))
        cpus.append(float(str(result["cpu"])))
        rss.append(float(str(result["rss"])))
        if uses_gpu:
            if result["gpu"] is None:
                gpu_missing = True
            else:
                gpus.append(float(str(result["gpu"])))
        try:
            parsed = parse_kpis(str(result["stdout"]))
        except ValueError as err:
            return _record(base, name, "FAILED", f"repeat {index}: {err}")
        for kpi, (value, unit) in parsed.items():
            kpi_values.setdefault(kpi, []).append(value)
            units[kpi] = unit
    record = _record(base, name, "OK", None)
    record["repeats"] = repeats
    record["wall_s"] = summarize(walls)
    record["cpu_s"] = summarize(cpus)
    record["max_rss_kib"] = summarize(rss)
    if gpus and not gpu_missing:
        record["gpu_mem_mib"] = summarize(gpus)
    elif uses_gpu:
        record["error"] = "nvidia-smi unavailable; gpu_mem_mib not recorded"
    record["kpis"] = {
        kpi: {"median": float(statistics.median(vals)), "unit": units[kpi]}
        for kpi, vals in kpi_values.items()
    }
    return record


def _copy_without_links(src: Path, workdir: Path, rel: Path) -> None:
    """Copy one file to ``workdir/rel`` without ever writing through a symlink.

    Args:
        src: Grader-owned source file.
        workdir: Root of the measurement workdir.
        rel: Destination path relative to ``workdir``.

    Returns:
        None.

    Raises:
        OSError: If a directory or file cannot be created.

    Time complexity:
        O(D) for path depth D, plus the file copy.

    Space complexity:
        O(1).
    """
    current = workdir
    for part in rel.parent.parts:
        current = current / part
        if current.is_symlink():
            current.unlink()
        current.mkdir(exist_ok=True)
    dest = workdir / rel
    if dest.is_symlink():
        dest.unlink()
    shutil.copy2(src, dest)


def _prepare_workdir(task_dir: Path, submission: Path, workdir: Path) -> None:
    """Copy submission, locked scaffold files, and bench inputs into ``workdir``."""
    shutil.copytree(submission, workdir, symlinks=True, dirs_exist_ok=True)
    manifest = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    for rel in manifest.get("locked_files", []):
        src = task_dir / "scaffold" / rel
        if src.is_file():
            _copy_without_links(src, workdir, Path(rel))
    bench = task_dir / "bench"
    if bench.is_dir():
        for item in sorted(bench.rglob("*")):
            if item.is_file():
                _copy_without_links(
                    item, workdir, Path("bench") / item.relative_to(bench)
                )


def measure_submission(
    task_dir: Path,
    submission: Path,
    *,
    arm: str,
    pair_id: str,
    seed: int,
    model_id: str,
) -> list[dict[str, object]]:
    """Measure every ``measure.commands`` entry of a task against a submission.

    Args:
        task_dir: ``evals/tasks/<id>`` directory holding ``task.json``.
        submission: Directory with the submitted files.
        arm: Experiment arm label.
        pair_id: Pair identifier.
        seed: Pair seed.
        model_id: Builder model identifier.

    Returns:
        One measurement record per command; empty when the task has no
        ``measure`` block.

    Raises:
        OSError: If the manifest or workdir cannot be read or written.

    Time complexity:
        O(C * R * T) for C commands, R repeats, and command time T.

    Space complexity:
        O(S + B) for the submission and bench copies.
    """
    manifest = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    measure = manifest.get("measure")
    if not isinstance(measure, dict):
        return []
    base: dict[str, object] = {
        "task_id": manifest["id"],
        "pair_id": pair_id,
        "arm": arm,
        "seed": seed,
        "model_id": model_id,
    }
    commands: list[dict[str, object]] = measure["commands"]
    repeats = int(measure["repeats"])
    uses_gpu = bool(measure.get("uses_gpu", False))
    with tempfile.TemporaryDirectory(prefix="measure-") as tmp:
        workdir = Path(tmp) / "work"
        _prepare_workdir(task_dir, submission, workdir)
        build = measure.get("build")
        if isinstance(build, str) and build.strip():
            result = run_once(build, workdir, DEFAULT_BUILD_TIMEOUT, sample_gpu=False)
            if result["error"] is not None:
                msg = f"build failed: {result['error']}"
                return [
                    _record(base, str(spec["name"]), "SKIPPED", msg)
                    for spec in commands
                ]
        return [
            _measure_command(spec, workdir, repeats, uses_gpu, base)
            for spec in commands
        ]


def _failed_records(
    task_dir: Path, base: dict[str, object], error: str
) -> list[dict[str, object]]:
    """Build one ``FAILED`` record per measure command (or one if unreadable).

    Args:
        task_dir: Task directory whose manifest names the commands.
        base: Identity fields (task, pair, arm, seed, model).
        error: Error text stored in every record.

    Returns:
        ``FAILED`` records with no timing fields; empty when the manifest is
        readable and has no ``measure`` block.

    Raises:
        None.

    Time complexity:
        O(C) for C commands.

    Space complexity:
        O(C).
    """
    try:
        manifest = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    except OSError, ValueError:
        return [_record(base, "measure", "FAILED", error)]
    if not isinstance(manifest, dict):
        return [_record(base, "measure", "FAILED", error)]
    measure = manifest.get("measure")
    if not isinstance(measure, dict):
        return []  # the task measures nothing, so no row is missing
    if isinstance(manifest.get("id"), str):
        base = {**base, "task_id": manifest["id"]}
    commands = measure.get("commands")
    names = [
        str(spec["name"])
        for spec in (commands if isinstance(commands, list) else [])
        if isinstance(spec, dict) and "name" in spec
    ]
    return [_record(base, name, "FAILED", error) for name in names or ["measure"]]


def measure_or_fail(
    task_dir: Path,
    submission: Path,
    *,
    arm: str,
    pair_id: str,
    seed: int,
    model_id: str,
) -> list[dict[str, object]]:
    """Measure one submission; a crash becomes ``FAILED`` records, not an abort.

    Args:
        task_dir: ``evals/tasks/<id>`` directory holding ``task.json``.
        submission: Directory with the submitted files.
        arm: Experiment arm label.
        pair_id: Pair identifier.
        seed: Pair seed.
        model_id: Builder model identifier.

    Returns:
        The records from ``measure_submission``, or ``FAILED`` records naming
        the error when it raised or the submission directory is missing.

    Raises:
        None.

    Time complexity:
        Same as ``measure_submission``.

    Space complexity:
        Same as ``measure_submission``.
    """
    base: dict[str, object] = {
        "task_id": task_dir.name,
        "pair_id": pair_id,
        "arm": arm,
        "seed": seed,
        "model_id": model_id,
    }
    if not submission.is_dir():
        return _failed_records(task_dir, base, f"workspace missing: {submission}")
    try:
        return measure_submission(
            task_dir,
            submission,
            arm=arm,
            pair_id=pair_id,
            seed=seed,
            model_id=model_id,
        )
    except Exception as err:
        # Any crash must become a record, so the run loop never loses a row.
        msg = f"measurement crashed: {type(err).__name__}: {err}"
        return _failed_records(task_dir, base, msg)


def _trial_key(row: dict[str, object]) -> tuple[str, str, str]:
    """Return the ``(model_id, pair_id, arm)`` key of a record or row."""
    return str(row.get("model_id")), str(row.get("pair_id")), str(row.get("arm"))


def measured_trials(path: Path) -> set[tuple[str, str, str]]:
    """Return the trial keys that already have a row in ``path``.

    Args:
        path: A ``measurements.jsonl`` file; a missing file has none.

    Returns:
        ``(model_id, pair_id, arm)`` for every row.

    Raises:
        OSError: If the file cannot be read.
        ValueError: If a line is not valid JSON.

    Time complexity:
        O(F) for F bytes.

    Space complexity:
        O(R) for R rows.
    """
    if not path.is_file():
        return set()
    lines = path.read_text(encoding="utf-8").splitlines()
    return {_trial_key(json.loads(line)) for line in lines if line.strip()}


def measure_run_dir(
    run_dir: Path,
    tasks_dir: Path,
    done: set[tuple[str, str, str]] | None = None,
) -> list[dict[str, object]]:
    """Measure every kept workspace listed in ``<run_dir>/records.jsonl``.

    Each record's workspace is ``workspaces/<task_id>/<pair_id>/<arm>/``. A
    missing workspace or a crash for one submission is recorded as ``FAILED``
    and the loop goes on. A trial in ``done`` (or listed twice) is skipped
    with a ``SKIP`` line on stderr, so a rerun never duplicates rows.

    Args:
        run_dir: Run directory holding ``records.jsonl`` and ``workspaces/``.
        tasks_dir: Directory holding one folder per task id.
        done: ``(model_id, pair_id, arm)`` keys already measured.

    Returns:
        Measurement records for the trials not skipped, in record order.

    Raises:
        OSError: If ``records.jsonl`` cannot be read.
        ValueError: If a line of ``records.jsonl`` is not valid JSON.

    Time complexity:
        O(N * C * R * T) for N records.

    Space complexity:
        O(N * C) records plus one submission copy at a time.
    """
    rows: list[dict[str, object]] = []
    seen = set(done or ())
    text = (run_dir / "records.jsonl").read_text(encoding="utf-8")
    for line in text.splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        key = _trial_key(record)
        if key in seen:
            print(
                f"SKIP {key[1]} {key[2]} ({key[0]}): already in the measurements",
                file=sys.stderr,
            )
            continue
        seen.add(key)
        task_id = str(record.get("task_id"))
        pair_id = str(record.get("pair_id"))
        arm = str(record.get("arm"))
        seed = record.get("seed")
        rows += measure_or_fail(
            tasks_dir / task_id,
            run_dir / "workspaces" / task_id / pair_id / arm,
            arm=arm,
            pair_id=pair_id,
            seed=seed if isinstance(seed, int) else -1,
            model_id=str(record.get("model_id")),
        )
    return rows


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser (single submission or a whole run directory)."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, default=None)
    parser.add_argument("--tasks-dir", type=Path, default=EVALS_DIR)
    parser.add_argument("--task")
    parser.add_argument("--submission", type=Path)
    parser.add_argument("--arm")
    parser.add_argument("--pair-id")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--model-id")
    parser.add_argument("--out", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and append measurement records as JSON lines.

    With ``--run-dir`` every kept workspace of the run is measured into
    ``<run-dir>/measurements.jsonl`` (or ``--out``), skipping trials that
    already have a row there. Otherwise one submission
    is measured and ``--task``, ``--submission``, ``--arm``, ``--pair-id``,
    ``--seed``, ``--model-id``, and ``--out`` are required. A crash while
    measuring a submission is written as ``FAILED`` records.

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code: ``0`` on success, ``2`` for bad arguments or an
        unknown task.

    Raises:
        None.

    Time complexity:
        O(C * R * T) per submission, as in ``measure_submission``.

    Space complexity:
        O(S + B).
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    tasks_dir: Path = args.tasks_dir
    if args.run_dir is not None:
        if not (args.run_dir / "records.jsonl").is_file():
            print(f"missing records.jsonl in {args.run_dir}", file=sys.stderr)
            return 2
        out: Path = args.out or args.run_dir / "measurements.jsonl"
        records = measure_run_dir(args.run_dir, tasks_dir, measured_trials(out))
    else:
        needed = ("task", "submission", "arm", "pair_id", "seed", "model_id", "out")
        missing = [name for name in needed if getattr(args, name) is None]
        if missing:
            flags = ", ".join("--" + name.replace("_", "-") for name in missing)
            print(f"missing required arguments: {flags}", file=sys.stderr)
            return 2
        task_dir = tasks_dir / args.task
        if not (task_dir / "task.json").is_file():
            print(f"unknown task: {args.task}", file=sys.stderr)
            return 2
        out = args.out
        records = measure_or_fail(
            task_dir,
            args.submission,
            arm=args.arm,
            pair_id=args.pair_id,
            seed=args.seed,
            model_id=args.model_id,
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
