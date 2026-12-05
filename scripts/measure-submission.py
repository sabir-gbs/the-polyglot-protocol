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


def main() -> int:
    """Run the CLI and append measurement records as JSON lines.

    Args:
        None (reads ``sys.argv``).

    Returns:
        Process exit code: ``0`` on success, ``2`` for an unknown task.

    Raises:
        None.

    Time complexity:
        O(C * R * T) as in ``measure_submission``.

    Space complexity:
        O(S + B).
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True)
    parser.add_argument("--submission", required=True, type=Path)
    parser.add_argument("--arm", required=True)
    parser.add_argument("--pair-id", required=True)
    parser.add_argument("--seed", required=True, type=int)
    parser.add_argument("--model-id", required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    task_dir = EVALS_DIR / args.task
    if not (task_dir / "task.json").is_file():
        print(f"unknown task: {args.task}", file=sys.stderr)
        return 2
    records = measure_submission(
        task_dir,
        args.submission,
        arm=args.arm,
        pair_id=args.pair_id,
        seed=args.seed,
        model_id=args.model_id,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("a", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
