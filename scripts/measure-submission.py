"""Measure the runtime cost of a graded submission for the uplift benchmark.

Stages a temporary workdir from the task's ``scaffold/``, then only the
submission's regular files named by ``required_files`` or ``source_globs``
(never its symlinks, context bundle, or stray files such as
``sitecustomize.py``), then the grader-owned ``bench/`` inputs and the locked
scaffold files; a ``scaffold/node_modules`` is linked in. It runs the optional
``build`` command, then each ``measure.commands`` entry ``repeats`` times.
Every repeat runs in its own fresh helper process that reads
``RUSAGE_CHILDREN`` after the command exits, so peak memory from one repeat
never leaks into the next. A repeat that crashes, times out, or prints the
same KPI name twice makes the whole command ``FAILED`` with no timing fields,
so a broken or forged run can never look fast. Commands get an allowlisted
environment with a throwaway ``HOME`` and ``TMPDIR``: no API key, token, or
other host secret reaches the code under test.

For a ``uses_gpu`` task the jail also gets the NVIDIA device nodes, and
``nvidia-smi`` is sampled for the command's own processes: ``gpu_mem_mib`` is
their peak memory and ``gpu_time_ms`` the time their kernels were running,
estimated from per-process utilisation and summed over devices. It is never
wall-clock time; runs of a second or less are resolved only roughly.

Usage:
    python3 scripts/measure-submission.py --task ID --submission DIR --arm ARM \\
        --pair-id P --seed N --model-id M --out FILE [--repeats-override N]
    python3 scripts/measure-submission.py --run-dir evals/results/<run-name>

A crash while measuring one submission (or a kept workspace that is missing)
is written as ``FAILED`` records, so a run-directory loop never stops early
and never drops a submission. A ``--run-dir`` rerun skips every trial (model,
pair, arm) that already has a row in the output file, so it never duplicates
rows and only measures trials added since. ``--run-dir --overwrite`` measures
every trial again and replaces the output file with the new rows, written in
one atomic step once all trials are measured. Kept workspaces are read from
``workspaces/<model>/<task>/<pair>/<arm>/`` (``scripts/uplift-paths.py``), or
the older ``workspaces/<task>/<pair>/<arm>/`` when only that exists.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import math
import os
import re
import secrets
import shutil
import signal
import stat
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path, PurePosixPath
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]


def _load_sibling(name: str) -> ModuleType:
    """Import a sibling script whose file name may contain hyphens."""
    path = Path(__file__).resolve().with_name(name)
    stem = "polyglot_" + path.stem.replace("-", "_")
    spec = importlib.util.spec_from_file_location(stem, path)
    if spec is None or spec.loader is None:
        msg = f"cannot load {path}"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_jail = _load_sibling("jail.py")
_grader = _load_sibling("grade-eval.py")
EVALS_DIR = ROOT / "evals" / "tasks"
DEFAULT_BUILD_TIMEOUT = 600
GPU_SAMPLE_SECONDS = 0.2
GPU_DEVICE_DIR = Path("/dev")
KPI_PATTERN = re.compile(r"^KPI (\S+) (\S+) (\S+)\s*$")
# The only host variables a measured command sees: locale, the tool search
# path, and toolchain and GPU locations. Everything else (API keys, tokens,
# cloud credentials, POLYGLOT_* harness values) is dropped.
ENV_ALLOWLIST = (
    "PATH",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TZ",
    "CC",
    "CXX",
    "CARGO_HOME",
    "RUSTUP_HOME",
    "GOROOT",
    "JAVA_HOME",
    "DOTNET_ROOT",
    "LD_LIBRARY_PATH",
    "CUDA_HOME",
    "CUDA_PATH",
    "CUDA_VISIBLE_DEVICES",
    "NVIDIA_VISIBLE_DEVICES",
)
# Toolchain homes that default to the real ``HOME``, which commands do not get.
HOME_TOOLCHAINS = (("RUSTUP_HOME", ".rustup"), ("CARGO_HOME", ".cargo"))
PROC = Path("/proc")
GPU_QUERY = [
    "nvidia-smi",
    "--query-compute-apps=pid,used_gpu_memory",
    "--format=csv,noheader,nounits",
]
GPU_UTIL_QUERY = ["nvidia-smi", "pmon", "-c", "1", "-s", "u"]

# Runs inside a fresh interpreter: start the command, wait, report rusage. It
# hides itself from the command and signs its report with a token read from
# standard input, so the command can neither read nor fake the report.
HELPER_CODE = """
import ctypes, json, os, resource, signal, subprocess, sys, time
cmd, cwd, limit = sys.argv[1], sys.argv[2], int(sys.argv[3])
token = sys.stdin.read()
if sys.platform == "linux":
    libc = ctypes.CDLL(None)
    libc.prctl(4, 0, 0, 0, 0)  # PR_SET_DUMPABLE off
    libc.prctl(36, 1, 0, 0, 0)  # PR_SET_CHILD_SUBREAPER: orphans come back here
start = time.perf_counter()
proc = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True,
                      errors="replace", stdin=subprocess.DEVNULL)
wall = time.perf_counter() - start


def parent_of(pid):
    try:
        with open(f"/proc/{pid}/stat", "rb") as stat:
            return int(stat.read().rsplit(b")", 1)[1].split()[1])
    except OSError:
        return None


# Wait for every descendant, ending those still running: CPU time and memory
# are only counted for processes that have been waited for.
while sys.platform == "linux":
    try:
        reaped, _ = os.waitpid(-1, os.WNOHANG)
    except ChildProcessError:
        break
    if reaped == 0:
        for entry in os.listdir("/proc"):
            if entry.isdigit() and parent_of(entry) == os.getpid():
                try:
                    os.kill(int(entry), signal.SIGKILL)
                except ProcessLookupError:
                    pass
        time.sleep(0.001)
ru = resource.getrusage(resource.RUSAGE_CHILDREN)
# KiB: macOS reports ru_maxrss in bytes, Linux and the BSDs in KiB.
rss = ru.ru_maxrss / 1024.0 if sys.platform == "darwin" else float(ru.ru_maxrss)
print(json.dumps({"token": token, "exit": proc.returncode, "wall": wall,
                  "cpu": ru.ru_utime + ru.ru_stime, "rss": rss,
                  "stdout": proc.stdout if len(proc.stdout) <= limit else None,
                  "stderr": proc.stderr[-2000:]}))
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

    Without ``/proc`` (macOS) only ``root_pid`` can be named.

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
    if not PROC.is_dir():
        return {root_pid}
    children: dict[int, list[int]] = {}
    for entry in PROC.iterdir():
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


def query_gpu_utilization() -> dict[int, int] | None:
    """Read how busy each process kept the GPUs from ``nvidia-smi pmon``.

    Args:
        None.

    Returns:
        Mapping of pid to percent of the last sampling period its kernels ran,
        summed over devices, or ``None`` when ``pmon`` cannot be read.

    Raises:
        None.

    Time complexity:
        O(G) for G GPU processes.

    Space complexity:
        O(G).
    """
    try:
        out = subprocess.run(  # noqa: S603
            GPU_UTIL_QUERY, capture_output=True, text=True, timeout=10, check=False
        )
    except OSError, subprocess.SubprocessError:
        return None
    columns: list[str] = []
    busy: dict[int, int] = {}
    for line in out.stdout.splitlines():
        if line.startswith("#"):
            # The first comment line names the columns, which vary by driver.
            columns = columns or line.lstrip("#").split()
            continue
        row = dict(zip(columns, line.split(), strict=False))
        pid, percent = row.get("pid", ""), row.get("sm", "")
        if pid.isdigit() and percent.isdigit():
            busy[int(pid)] = busy.get(int(pid), 0) + min(int(percent), 100)
    if out.returncode != 0 or not {"pid", "sm"} <= set(columns):
        return None
    return busy


class _GpuUsage:
    """GPU use seen for one process tree."""

    def __init__(self) -> None:
        self.peak_mib = 0.0
        self.samples = 0
        self.busy_ms = 0.0
        self.busy_complete = True

    def memory(self) -> float | None:
        return self.peak_mib if self.samples else None

    def time_ms(self) -> float | None:
        # A total with a gap in it would read as less GPU work than was done.
        return self.busy_ms if self.samples and self.busy_complete else None


def _sample_gpu(root_pid: int, stop: threading.Event, usage: _GpuUsage) -> None:
    """Sample GPU memory and busy time for a process tree until ``stop`` is set.

    Args:
        root_pid: Helper process id whose tree is watched.
        stop: Event that ends sampling.
        usage: Totals updated in place.

    Returns:
        None.

    Raises:
        None.

    Time complexity:
        O(S * P) for S samples and P processes.

    Space complexity:
        O(P).
    """
    previous = time.monotonic()
    while True:
        memory = query_gpu_processes()
        if memory is None:
            usage.busy_complete = False
            return
        busy = query_gpu_utilization()
        tree = process_tree(root_pid)
        now = time.monotonic()
        total = sum(mib for pid, mib in memory.items() if pid in tree)
        usage.peak_mib = max(usage.peak_mib, float(total))
        usage.samples += 1
        if busy is None:
            usage.busy_complete = False
        else:
            percent = sum(share for pid, share in busy.items() if pid in tree)
            usage.busy_ms += (now - previous) * 1000 * percent / 100
        previous = now
        if stop.wait(GPU_SAMPLE_SECONDS):
            return


def measure_env(home: Path, tmpdir: Path) -> dict[str, str]:
    """Build the allowlisted environment for measured commands.

    Args:
        home: Throwaway ``HOME`` for the commands.
        tmpdir: Throwaway ``TMPDIR`` for the commands.

    Returns:
        ``ENV_ALLOWLIST`` variables from the host, the repo ``.venv/bin`` first
        on ``PATH`` when present, ``HOME`` and ``TMPDIR``, and the host's
        ``~/.rustup`` / ``~/.cargo`` as ``RUSTUP_HOME`` / ``CARGO_HOME`` when
        unset but present (cargo cannot find its toolchain otherwise).

    Raises:
        None.

    Time complexity:
        O(A) for the allowlist size A.

    Space complexity:
        O(A).
    """
    env = {name: os.environ[name] for name in ENV_ALLOWLIST if name in os.environ}
    venv_bin = ROOT / ".venv" / "bin"
    if venv_bin.is_dir():
        env["PATH"] = f"{venv_bin}{os.pathsep}{env.get('PATH', os.defpath)}"
    for name, folder in HOME_TOOLCHAINS:
        default = Path.home() / folder
        if name not in env and default.is_dir():
            env[name] = str(default)
    env["HOME"] = str(home)
    env["TMPDIR"] = str(tmpdir)
    return env


def _kill_group(proc: subprocess.Popen[str]) -> None:
    """Kill the helper's whole process group, ignoring already-dead groups."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)


def run_once(
    command: str,
    workdir: Path,
    timeout: float,
    *,
    sample_gpu: bool,
    env: dict[str, str] | None = None,
    read_only: tuple[Path, ...] = (),
) -> dict[str, object]:
    """Run one repeat of a command in a fresh, jailed helper process.

    Args:
        command: Shell command to run.
        workdir: Working directory for the command.
        timeout: Wall-clock limit in seconds.
        sample_gpu: Whether the command may use the GPU, and to sample it.
        env: Environment for the helper and the command (see
            ``measure_env``); None inherits this process's environment.
        read_only: Shared folders the command may read.

    Returns:
        Dict with ``error`` (str or None) and, on success, ``wall``, ``cpu``,
        ``rss``, ``stdout``, ``gpu`` (MiB peak or None), and ``gpu_time_ms``
        (busy milliseconds or None).

    Raises:
        None.

    Time complexity:
        O(T) for the command run time T.

    Space complexity:
        O(O) for captured output O.
    """
    command_env = dict(os.environ) if env is None else env
    # The private HOME and TMPDIR sit next to the work folder.
    private = [Path(env[n]) for n in ("HOME", "TMPDIR") if env and n in env]
    helper = [sys.executable, "-I", "-c", HELPER_CODE, command, str(workdir)]
    argv = _jail.wrap(
        [*helper, str(_jail.OUTPUT_LIMIT)],
        root=ROOT,
        env=command_env,
        writable=[workdir, *private],
        read_only=list(read_only),
        devices=sorted(GPU_DEVICE_DIR.glob("nvidia*")) if sample_gpu else [],
    )
    token = secrets.token_hex(16)
    proc = subprocess.Popen(  # noqa: S603
        argv,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    stop = threading.Event()
    usage = _GpuUsage()
    sampler: threading.Thread | None = None
    if sample_gpu:
        sampler = threading.Thread(
            target=_sample_gpu, args=(proc.pid, stop, usage), daemon=True
        )
        sampler.start()
    try:
        stdout, stderr = proc.communicate(input=token, timeout=timeout)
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
        signed = proc.returncode == 0 and info.pop("token") == token
    except ValueError, IndexError, KeyError, AttributeError, TypeError:
        signed = False
    if not signed:
        return {"error": f"measurement helper failed: {stderr.strip()[-300:]}"}
    if info["exit"] != 0:
        tail = str(info["stderr"]).strip()[-300:]
        return {"error": f"exit code {info['exit']}: {tail}"}
    if info["stdout"] is None:
        return {"error": f"output passed {_jail.OUTPUT_LIMIT} characters"}
    info["error"] = None
    info["gpu"] = usage.memory()
    info["gpu_time_ms"] = usage.time_ms()
    return dict(info)


def parse_kpis(stdout: str) -> dict[str, tuple[float, str]]:
    """Parse ``KPI <name> <value> <unit>`` lines; each name may appear once.

    A bench prints each KPI once, so a second line with the same name can
    only come from the code under test (for example an exit hook) trying to
    overwrite the real value: the repeat is rejected.

    Args:
        stdout: Captured command output.

    Returns:
        Mapping of name to ``(value, unit)``.

    Raises:
        ValueError: If a KPI value is ``nan`` or infinite, or a KPI name is
            printed twice (``duplicate KPI emission``).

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
        if match.group(1) in found:
            msg = f"duplicate KPI emission: {match.group(1)}"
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
        "gpu_time_ms": None,
        "kpis": {},
        "error": error,
    }


def _incomplete_kpi(kpi_values: dict[str, list[float]], repeats: int) -> str | None:
    """Name the first KPI that some repeats did not print, or None.

    A median over the others would hide the repeats that said nothing.
    """
    for kpi, values in sorted(kpi_values.items()):
        if len(values) != repeats:
            return f"KPI {kpi} appeared in {len(values)} of {repeats} repeats"
    return None


def _num(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) else None


def _gpu_stats(gpu: dict[str, list[float | None]]) -> dict[str, object]:
    """Summarize each GPU metric that every repeat measured, and note the rest."""
    tools = {"gpu_mem_mib": "nvidia-smi", "gpu_time_ms": "nvidia-smi pmon"}
    stats: dict[str, object] = {}
    notes: list[str] = []
    for metric, values in gpu.items():
        known = [value for value in values if value is not None]
        if known and len(known) == len(values):
            stats[metric] = summarize(known)
        else:
            notes.append(f"{tools[metric]} unavailable; {metric} not recorded")
    if notes:
        stats["error"] = "; ".join(notes)
    return stats


def _special_files(folder: str, names: list[str]) -> list[str]:
    """Names ``copytree`` cannot copy: sockets and pipes a build server left."""
    skipped = []
    for name in names:
        mode = (Path(folder) / name).lstat().st_mode
        if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode) or stat.S_ISLNK(mode)):
            skipped.append(name)
    return skipped


class _Stage:
    """The folders a measured command may write, as the build left them.

    The code under test can write to all of them, so each repeat gets fresh
    copies: a repeat cannot rewrite the bench or leave anything for the next.
    """

    def __init__(self, folders: list[Path], store: Path) -> None:
        self.folders = folders
        self.store = store
        store.mkdir()
        for folder in folders:
            self._copy(folder, store / folder.name)

    @staticmethod
    def _copy(source: Path, target: Path) -> None:
        shutil.copytree(source, target, symlinks=True, ignore=_special_files)

    def reset(self) -> None:
        """Replace every folder with its post-build copy."""
        for folder in self.folders:
            used = Path(tempfile.mkdtemp(dir=self.store))
            folder.rename(used / folder.name)
            # What cannot be removed now goes with the temporary directory.
            shutil.rmtree(used, ignore_errors=True)
            self._copy(self.store / folder.name, folder)


def _measure_command(
    spec: dict[str, object],
    workdir: Path,
    repeats: int,
    uses_gpu: bool,
    base: dict[str, object],
    env: dict[str, str] | None = None,
    read_only: tuple[Path, ...] = (),
    stage: _Stage | None = None,
) -> dict[str, object]:
    """Run all repeats of one command and build its measurement record."""
    name = str(spec["name"])
    timeout = float(str(spec.get("timeout_seconds", 60)))
    walls: list[float] = []
    cpus: list[float] = []
    rss: list[float] = []
    gpu: dict[str, list[float | None]] = {"gpu_mem_mib": [], "gpu_time_ms": []}
    kpi_values: dict[str, list[float]] = {}
    units: dict[str, str] = {}
    for index in range(1, repeats + 1):
        if stage is not None:
            stage.reset()
        result = run_once(
            str(spec["command"]),
            workdir,
            timeout,
            sample_gpu=uses_gpu,
            env=env,
            read_only=read_only,
        )
        if result["error"] is not None:
            return _record(base, name, "FAILED", f"repeat {index}: {result['error']}")
        walls.append(float(str(result["wall"])))
        cpus.append(float(str(result["cpu"])))
        rss.append(float(str(result["rss"])))
        if uses_gpu:
            gpu["gpu_mem_mib"].append(_num(result["gpu"]))
            gpu["gpu_time_ms"].append(_num(result["gpu_time_ms"]))
        try:
            parsed = parse_kpis(str(result["stdout"]))
        except ValueError as err:
            return _record(base, name, "FAILED", f"repeat {index}: {err}")
        for kpi, (value, unit) in parsed.items():
            kpi_values.setdefault(kpi, []).append(value)
            units[kpi] = unit
    short = _incomplete_kpi(kpi_values, repeats)
    if short is not None:
        return _record(base, name, "FAILED", short)
    record = _record(base, name, "OK", None)
    record["repeats"] = repeats
    record["wall_s"] = summarize(walls)
    record["cpu_s"] = summarize(cpus)
    record["max_rss_kib"] = summarize(rss)
    if uses_gpu:
        record.update(_gpu_stats(gpu))
    record["kpis"] = {
        kpi: {"median": float(statistics.median(vals)), "unit": units[kpi]}
        for kpi, vals in kpi_values.items()
    }
    return record


def _clear(path: Path, workdir: Path) -> None:
    """Remove a link, file, or directory at ``path``, which must be in ``workdir``.

    Raises:
        ValueError: If ``path`` is not lexically inside ``workdir``.
        OSError: If it cannot be removed.
    """
    path.relative_to(workdir)  # never delete outside the workdir
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def _copy_without_links(src: Path, workdir: Path, rel: Path) -> None:
    """Copy one file to ``workdir/rel``, clearing whatever is in the way.

    A symlink, or a file where a directory must go (or a directory where the
    file must go), is removed first, so a submission can neither redirect the
    write nor make it fail. Nothing outside ``workdir`` is touched.

    Args:
        src: Source file.
        workdir: Root of the measurement workdir.
        rel: Destination path relative to ``workdir`` (no ``..``).

    Returns:
        None.

    Raises:
        OSError: If a directory or file cannot be created.

    Time complexity:
        O(D) for path depth D, plus the file copy (and any removal).

    Space complexity:
        O(1).
    """
    current = workdir
    for part in rel.parent.parts:
        current = current / part
        if current.is_symlink() or (current.exists() and not current.is_dir()):
            _clear(current, workdir)
        current.mkdir(exist_ok=True)
    dest = workdir / rel
    if dest.is_symlink() or (dest.exists() and not dest.is_file()):
        _clear(dest, workdir)
    shutil.copy2(src, dest)


def _safe_rel(value: object) -> Path:
    """Return a manifest path as a relative path, rejecting escapes.

    Raises:
        ValueError: If it is empty, absolute, or contains ``..``.
    """
    rel = PurePosixPath(str(value))
    if not rel.parts or rel.is_absolute() or ".." in rel.parts:
        msg = f"unsafe path in task.json: {value!r}"
        raise ValueError(msg)
    return Path(*rel.parts)


def _submission_files(submission: Path) -> list[Path]:
    """List the submission's regular files (never symlinks) as relative paths."""
    found: list[Path] = []
    for dirpath, _dirnames, filenames in os.walk(submission):
        base = Path(dirpath)
        for name in filenames:
            path = base / name
            if not path.is_symlink() and path.is_file():
                found.append(path.relative_to(submission))
    return sorted(found)


def _selected_files(manifest: dict[str, object], submission: Path) -> list[Path]:
    """Return the submission files that are staged: required or source files."""
    raw_required = manifest.get("required_files", [])
    raw_globs = manifest.get("source_globs", [])
    names = raw_required if isinstance(raw_required, list) else []
    required = {_safe_rel(str(rel)).as_posix() for rel in names}
    globs = [str(g) for g in raw_globs] if isinstance(raw_globs, list) else []
    selected: list[Path] = []
    for rel in _submission_files(submission):
        name = PurePosixPath(rel.as_posix())
        if name.as_posix() in required or any(name.full_match(g) for g in globs):
            selected.append(rel)
    return selected


def integrity_issues(manifest: dict[str, object], submission: Path) -> list[str]:
    """Return the grader's integrity findings for the files to be measured.

    Code with a load-time hook or a patched built-in can print its own KPI
    figures, so such a submission is not measured.
    """
    files = [rel.as_posix() for rel in _selected_files(manifest, submission)]
    found: list[str] = _grader.scan_submission_integrity(submission, files)
    return found


def _prepare_workdir(task_dir: Path, submission: Path, workdir: Path) -> None:
    """Stage the scaffold, the submission's source files, bench, and locks.

    Order: ``scaffold/`` (without ``node_modules``); the submission's regular
    files that are in ``required_files`` or match ``source_globs``; a fresh
    ``bench/`` from the task; every ``locked_files`` entry from the scaffold;
    and a link to ``scaffold/node_modules`` when ``scaffold/package.json``
    exists.

    Args:
        task_dir: Task directory with ``task.json``, ``scaffold/``, ``bench/``.
        submission: Submitted workspace.
        workdir: Workdir to fill (created if missing).

    Returns:
        None.

    Raises:
        ValueError: If a manifest path is absolute or contains ``..``.
        OSError: If a file cannot be read or written.

    Time complexity:
        O(F * G) for F submission files and G source globs, plus the copies.

    Space complexity:
        O(S) on disk for the staged files.
    """
    manifest = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    locked = [_safe_rel(rel) for rel in manifest.get("locked_files", [])]
    scaffold = task_dir / "scaffold"
    workdir.mkdir(parents=True, exist_ok=True)
    if scaffold.is_dir():
        shutil.copytree(
            scaffold,
            workdir,
            symlinks=True,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("node_modules"),
        )
    for rel in _selected_files(manifest, submission):
        _copy_without_links(submission / rel, workdir, rel)
    _stage_bench(task_dir / "bench", workdir)
    for rel in locked:
        if (scaffold / rel).is_file():
            _copy_without_links(scaffold / rel, workdir, rel)
    _link_node_modules(scaffold, workdir)


def _stage_bench(bench: Path, workdir: Path) -> None:
    """Replace whatever is at ``workdir/bench`` with the task's ``bench/``."""
    dest = workdir / "bench"
    if dest.is_symlink() or dest.exists():
        _clear(dest, workdir)
    if bench.is_dir():
        for item in sorted(bench.rglob("*")):
            if item.is_file():
                _copy_without_links(
                    item, workdir, Path("bench") / item.relative_to(bench)
                )


def _link_node_modules(scaffold: Path, workdir: Path) -> None:
    """Link a Node task's preinstalled ``node_modules``, as the grader does."""
    found = _grader._shared_deps(scaffold.parent.name, scaffold)
    if not ((scaffold / "package.json").is_file() and found):
        return
    (modules,) = found
    link = workdir / "node_modules"
    if link.is_symlink() or link.exists():
        _clear(link, workdir)
    link.symlink_to(modules.resolve(), target_is_directory=True)


def measure_submission(
    task_dir: Path,
    submission: Path,
    *,
    arm: str,
    pair_id: str,
    seed: int,
    model_id: str,
    repeats_override: int | None = None,
) -> list[dict[str, object]]:
    """Measure every ``measure.commands`` entry of a task against a submission.

    Args:
        task_dir: ``evals/tasks/<id>`` directory holding ``task.json``.
        submission: Directory with the submitted files.
        arm: Experiment arm label.
        pair_id: Pair identifier.
        seed: Pair seed.
        model_id: Builder model identifier.
        repeats_override: Repeat count that replaces ``measure.repeats`` for a
            smoke run.

    Returns:
        One measurement record per command; empty when the task has no
        ``measure`` block.

    Raises:
        OSError: If the manifest or workdir cannot be read or written.

    Time complexity:
        O(C * R * T) for C commands, R repeats, and command time T.

    Space complexity:
        O(S + B + H) for the staged files, bench and build caches, held twice.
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
    repeats = repeats_override or int(measure["repeats"])
    uses_gpu = bool(measure.get("uses_gpu", False))
    flagged = integrity_issues(manifest, submission)
    if flagged:
        msg = f"submission failed the integrity check: {'; '.join(flagged[:3])}"
        return [_record(base, str(spec["name"]), "FAILED", msg) for spec in commands]
    with tempfile.TemporaryDirectory(prefix="measure-") as tmp:
        workdir = Path(tmp) / "work"
        _prepare_workdir(task_dir, submission, workdir)
        (Path(tmp) / "home").mkdir()
        (Path(tmp) / "tmp").mkdir()
        env = measure_env(Path(tmp) / "home", Path(tmp) / "tmp")
        deps = _grader._shared_deps(task_dir.name, task_dir / "scaffold")
        build = measure.get("build")
        if isinstance(build, str) and build.strip():
            result = run_once(
                build,
                workdir,
                DEFAULT_BUILD_TIMEOUT,
                sample_gpu=False,
                env=env,
                read_only=deps,
            )
            if result["error"] is not None:
                msg = f"build failed: {result['error']}"
                return [
                    _record(base, str(spec["name"]), "SKIPPED", msg)
                    for spec in commands
                ]
        writable = [workdir, Path(tmp) / "home", Path(tmp) / "tmp"]
        stage = _Stage(writable, Path(tmp) / "pristine")
        records = []
        for spec in commands:
            started = time.monotonic()
            record = _measure_command(
                spec, workdir, repeats, uses_gpu, base, env, deps, stage
            )
            record["elapsed_s"] = round(time.monotonic() - started, 3)
            records.append(record)
        return records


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
    repeats_override: int | None = None,
) -> list[dict[str, object]]:
    """Measure one submission; a crash becomes ``FAILED`` records, not an abort.

    Args:
        task_dir: ``evals/tasks/<id>`` directory holding ``task.json``.
        submission: Directory with the submitted files.
        arm: Experiment arm label.
        pair_id: Pair identifier.
        seed: Pair seed.
        model_id: Builder model identifier.
        repeats_override: Passed to ``measure_submission``.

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
            repeats_override=repeats_override,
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


def _load_paths() -> ModuleType:
    """Load the sibling ``uplift-paths.py`` (run-directory path helpers)."""
    spec = importlib.util.spec_from_file_location(
        "uplift_paths", Path(__file__).with_name("uplift-paths.py")
    )
    if spec is None or spec.loader is None:
        msg = "cannot load uplift-paths.py"
        raise ImportError(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_paths = _load_paths()


def _check_trial_record(record: object, where: str) -> None:
    """Require the fields a measurement row is keyed by.

    Raises:
        ValueError: If ``task_id`` or ``pair_id`` is missing or blank,
            ``task_id`` is not a plain folder name, or ``seed`` is not an
            integer or null.
    """
    if not isinstance(record, dict):
        msg = f"{where}: not a JSON object"
        raise ValueError(msg)
    for key in ("task_id", "pair_id"):
        value = record.get(key)
        if not isinstance(value, str) or not value.strip():
            msg = f"{where}: needs a non-empty {key}"
            raise ValueError(msg)
    task_id = str(record["task_id"])
    if _paths.safe_dir_slug(task_id) != task_id:
        msg = f"{where}: unsafe task_id {task_id!r}"
        raise ValueError(msg)
    seed = record.get("seed")
    if isinstance(seed, bool) or not isinstance(seed, int | None):
        msg = f"{where}: seed must be an integer or null, got {seed!r}"
        raise ValueError(msg)


def measure_run_dir(
    run_dir: Path,
    tasks_dir: Path,
    done: set[tuple[str, str, str]] | None = None,
) -> list[dict[str, object]]:
    """Measure every kept workspace listed in ``<run_dir>/records.jsonl``.

    Each record's workspace is ``workspaces/<model>/<task>/<pair>/<arm>/``,
    or the older ``workspaces/<task_id>/<pair_id>/<arm>/`` when only that
    exists. A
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
    records = [json.loads(line) for line in text.splitlines() if line.strip()]
    _paths.refuse_outward_links(run_dir)
    # Check every row first, so a bad one stops the run before any work.
    for number, record in enumerate(records, start=1):
        _check_trial_record(record, f"{run_dir / 'records.jsonl'} record {number}")
    for record in records:
        key = _trial_key(record)
        if key in seen:
            print(
                f"SKIP {key[1]} {key[2]} ({key[0]}): already in the measurements",
                file=sys.stderr,
            )
            continue
        seen.add(key)
        model_id, pair_id, arm = key
        task_id = str(record.get("task_id"))
        seed = record.get("seed")
        models = {
            str(other.get("model_id"))
            for other in records
            if str(other.get("pair_id")) == pair_id
        }
        owner = _paths.legacy_owner(run_dir, task_id, pair_id, models)
        workspace: Path = _paths.find_workspace(
            run_dir,
            model_id,
            task_id,
            pair_id,
            arm,
            legacy_allowed=owner == model_id,
        )
        rows += measure_or_fail(
            tasks_dir / task_id,
            workspace,
            arm=arm,
            pair_id=pair_id,
            seed=seed if isinstance(seed, int) else -1,
            model_id=model_id,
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
    parser.add_argument(
        "--repeats-override",
        type=int,
        default=None,
        help="smoke run: use this repeat count instead of measure.repeats "
        "(single submission only)",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="with --run-dir: measure every trial again and replace the "
        "output file instead of skipping trials it already holds",
    )
    return parser


def _write_rows(out: Path, records: list[dict[str, object]], *, replace: bool) -> None:
    """Append ``records`` to ``out``, or replace its contents atomically."""
    out.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(record, sort_keys=True) + "\n" for record in records)
    if not replace:
        with out.open("a", encoding="utf-8") as handle:
            handle.write(text)
        return
    fd, tmp_name = tempfile.mkstemp(prefix=f".{out.name}.", dir=out.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        Path(tmp_name).replace(out)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and append measurement records as JSON lines.

    With ``--run-dir`` every kept workspace of the run is measured into
    ``<run-dir>/measurements.jsonl`` (or ``--out``), skipping trials that
    already have a row there; with ``--overwrite`` every trial is measured
    again and the file is replaced. Otherwise one submission
    is measured and ``--task``, ``--submission``, ``--arm``, ``--pair-id``,
    ``--seed``, ``--model-id``, and ``--out`` are required. A crash while
    measuring a submission is written as ``FAILED`` records.

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code: ``0`` on success, ``2`` for bad arguments
        (``--overwrite`` without ``--run-dir``, or a bad ``--repeats-override``)
        or an unknown task.

    Raises:
        None.

    Time complexity:
        O(C * R * T) per submission, as in ``measure_submission``.

    Space complexity:
        O(S + B).
    """
    parser = build_parser()
    # Measured code must not read this process's environment through /proc.
    _jail.hide_this_process()
    args = parser.parse_args(argv)
    try:
        _jail.require_jail()
    except _jail.JailUnavailableError as exc:
        print(exc, file=sys.stderr)
        return 2
    tasks_dir: Path = args.tasks_dir
    if args.overwrite and args.run_dir is None:
        print("--overwrite needs --run-dir", file=sys.stderr)
        return 2
    override: int | None = args.repeats_override
    if override is not None and (override < 1 or args.run_dir is not None):
        print(
            "--repeats-override needs a value >= 1 and cannot be used with --run-dir",
            file=sys.stderr,
        )
        return 2
    if args.run_dir is not None:
        if not (args.run_dir / "records.jsonl").is_file():
            print(f"missing records.jsonl in {args.run_dir}", file=sys.stderr)
            return 2
        out: Path = args.out or args.run_dir / "measurements.jsonl"
        try:
            done = set() if args.overwrite else measured_trials(out)
            records = measure_run_dir(args.run_dir, tasks_dir, done)
        except (OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    else:
        needed = ("task", "submission", "arm", "pair_id", "seed", "model_id", "out")
        missing = [name for name in needed if getattr(args, name) is None]
        if missing:
            flags = ", ".join("--" + name.replace("_", "-") for name in missing)
            print(f"missing required arguments: {flags}", file=sys.stderr)
            return 2
        if not args.pair_id.strip():
            print("--pair-id must not be blank", file=sys.stderr)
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
            repeats_override=override,
        )
    _write_rows(out, records, replace=args.overwrite)
    return 0


if __name__ == "__main__":
    sys.exit(main())
