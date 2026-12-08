"""Time one textdiff run on the 20,000-line bench pair and print KPI lines.

Run from the measurement workdir (the built crate, with bench/ copied in):

    python3 -I bench/run-diff.py

textdiff exits 1 when the files differ, which is the expected result here; any
other exit code fails the measurement. The diff must also be minimal: every
minimal diff of the bench pair removes plus adds exactly ``WANT_CHANGES``
lines, so a wrong or non-minimal diff fails too. This harness is non-dumpable,
so the binary under test cannot write to its output.
"""

from __future__ import annotations

import contextlib
import ctypes
import subprocess
import sys
import time
from pathlib import Path

PR_SET_DUMPABLE = 4
BINARY = "./target/release/textdiff"
OUTPUT = Path("bench/diff.out")
WANT_CHANGES = 400


def main() -> int:
    """Run the binary once, check its diff, and print the KPI lines."""
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL(None, use_errno=True).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)
    with OUTPUT.open("wb") as out:
        start = time.perf_counter_ns()
        done = subprocess.run(  # noqa: S603 - fixed argv
            [BINARY, "bench/a.txt", "bench/b.txt"], stdout=out, check=False
        )
        elapsed = time.perf_counter_ns() - start
    if done.returncode != 1:
        print(
            f"textdiff exited with {done.returncode}, expected 1 (files differ)",
            file=sys.stderr,
        )
        return 1
    data = OUTPUT.read_bytes()
    # Body lines start with a tag; skip the two ---/+++ header lines.
    changes = sum(line.startswith((b"-", b"+")) for line in data.split(b"\n")[2:])
    if changes != WANT_CHANGES:
        print(
            f"diff has {changes} changed lines, minimal is {WANT_CHANGES}",
            file=sys.stderr,
        )
        return 1
    print(f"KPI diff_ms {elapsed / 1e6:.3f} ms")
    print(f"KPI diff_output_lines {data.count(b'\n')} lines")
    print(f"KPI diff_changed_lines {changes} lines")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
