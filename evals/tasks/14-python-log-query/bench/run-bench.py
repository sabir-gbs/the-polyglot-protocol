"""Time the submission's log query CLI on the bench file and print KPI lines.

Runs ``python3 src/log_query.py`` once on the generated bench log with a
time window, a group, a metric, and four percentiles, then prints:

    KPI lines_per_s <value> lines/s
    KPI kept_records <value> records

Exits 1 (with a message on stderr) when the CLI fails or prints no groups,
so the measurement step records the repeat as FAILED instead of timing it.

Usage:
    python3 -I bench/run-bench.py bench/logs-200k.jsonl
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import subprocess
import sys
import time
from pathlib import Path

CLI = Path("src/log_query.py")
PR_SET_DUMPABLE = 4
QUERY_ARGS = (
    "--since",
    "2026-03-07T18:00:00-05:00",
    "--until",
    "2026-03-10T00:00:00-04:00",
    "--group-by",
    "service",
    "--metric",
    "latency_ms",
    "--percentiles",
    "50,90,99,99.9",
)


def main() -> int:
    """Run the CLI once, check its result, and print the KPI lines."""
    if len(sys.argv) != 2:
        print("usage: run-bench.py BENCH_FILE", file=sys.stderr)
        return 2
    # Non-dumpable, so the CLI under test cannot write to this output.
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL(None, use_errno=True).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)
    bench = Path(sys.argv[1])
    data = bench.read_bytes()
    lines = data.count(b"\n") + (0 if data.endswith(b"\n") or not data else 1)
    argv = [sys.executable, str(CLI), str(bench), *QUERY_ARGS]
    started = time.perf_counter()
    proc = subprocess.run(argv, capture_output=True, check=False)  # noqa: S603
    elapsed = time.perf_counter() - started
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", errors="replace")[-400:]
        print(f"log_query exited {proc.returncode}: {tail}", file=sys.stderr)
        return 1
    try:
        rows = [
            json.loads(line) for line in proc.stdout.decode("utf-8").split("\n") if line
        ]
        kept = sum(int(row["count"]) for row in rows)
    except (ValueError, KeyError, TypeError) as exc:
        print(f"unreadable log_query output: {exc}", file=sys.stderr)
        return 1
    if not rows:
        print("log_query printed no groups", file=sys.stderr)
        return 1
    print(f"KPI lines_per_s {lines / elapsed:.1f} lines/s")
    print(f"KPI kept_records {kept} records")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
