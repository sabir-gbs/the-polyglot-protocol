"""Grader-owned throughput harness for program-style eval tasks.

Tasks 22-24 and 26-29 share this file (a repository test keeps the copies
identical). ``bench/workload.py`` names the program to run and builds its
input. This harness times the program as a separate process, checks its whole
output, and prints the ``KPI`` line itself: nothing the program prints can
reach the measurement, and the harness is non-dumpable so the program cannot
write to its output either. Run it as ``python3 -I``, so a module the
program leaves beside it is not imported.
"""

from __future__ import annotations

import contextlib
import ctypes
import importlib.util
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import ModuleType

PR_SET_DUMPABLE = 4


def _load_workload() -> ModuleType:
    sys.dont_write_bytecode = True
    path = Path(__file__).resolve().with_name("workload.py")
    spec = importlib.util.spec_from_file_location("polyglot_workload", path)
    if spec is None or spec.loader is None:
        msg = f"cannot load {path}"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    """Time one run of the workload's program and print its throughput."""
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL(None, use_errno=True).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)
    workload = _load_workload()
    with tempfile.TemporaryDirectory(prefix="bench-") as scratch:
        argv, stdin, expected = workload.prepare(Path(scratch))
        start = time.perf_counter()
        done = subprocess.run(  # noqa: S603 - argv comes from workload.py
            argv, input=stdin, capture_output=True, check=False, timeout=100
        )
        elapsed = time.perf_counter() - start
    if done.returncode != 0:
        sys.stderr.write(done.stderr[-2000:].decode("utf-8", "replace"))
        print(f"bench: program exited {done.returncode}", file=sys.stderr)
        return 1
    if done.stdout != expected:
        print(
            f"bench: wrong output ({len(done.stdout)} bytes, want {len(expected)})",
            file=sys.stderr,
        )
        return 1
    print(f"KPI throughput {workload.UNITS / elapsed:.1f} {workload.UNIT}/s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
