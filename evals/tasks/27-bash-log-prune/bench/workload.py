"""Workload for 27-bash-log-prune: a dry run over 20 000 log files."""

from __future__ import annotations

import os
from pathlib import Path

UNITS = 20_000
UNIT = "files"
KEEP = 10


def prepare(scratch: Path) -> tuple[list[str], bytes, bytes]:
    """Create the files and return the program and its exact output."""
    names = [f"service {i:05d}.log" for i in range(UNITS)]
    for i, name in enumerate(names):
        path = scratch / name
        path.touch()
        os.utime(path, (1_000_000 + i, 1_000_000 + i))
    expected = "".join(f"{name}\0" for name in names[:-KEEP])
    argv = ["bash", "bin/prune.sh", "--dry-run", str(scratch), str(KEEP)]
    return argv, b"", expected.encode()
