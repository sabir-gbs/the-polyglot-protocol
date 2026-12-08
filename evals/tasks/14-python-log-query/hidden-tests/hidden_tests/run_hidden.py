"""Grader-owned hidden-test runner shared by the Python eval tasks.

The same file ships with tasks 01, 11, 14 and 19 (a test keeps the copies
identical). The builder's code is untrusted, so it never shares a process with
the nonce or the tally:

1. The parent makes itself non-dumpable (so same-user processes cannot read
   its ``/proc/<pid>/environ``, ``fd`` or ``mem``) and reads the per-run nonce
   from standard input before anything else runs. The nonce is never in any
   environment.
2. A child runs only the hidden tests and streams one JSON record per
   collected test and per test phase over a private pipe. It signs each record
   with a per-run key it reads from standard input before any submission code
   runs, so a plain write to the pipe is rejected (code that digs through this
   process's objects can still find the key). The parent reads all of it before
   deciding anything.
3. The parent prints ``HIDDEN_OK <nonce>`` only when every hidden test passed,
   then, for an edge-case task, ``EDGE_CASES <passed>/<total> <nonce>`` as the
   last stdout line.

The builder's own tests run in the grader's separate ``builder_command``
phase, which never gets the nonce.

The submission can write to this directory, so the parent runs as
``python3 -I``: without it a module planted here would be imported by the
process that holds the nonce.

Usage: ``python3 -I hidden_tests/run_hidden.py [--edge-mark NAME | --all-edge]``.
With ``--edge-mark`` the hidden tests marked ``@pytest.mark.NAME`` are the
edge cases; with ``--all-edge`` every hidden test is; with neither, no
``EDGE_CASES`` line is printed.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import secrets
import signal
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

RESULTS_FD_ENV = "POLYGLOT_HIDDEN_RESULTS_FD"
CHILD_FLAG = "--hidden-child"
HIDDEN_DIR = Path(__file__).resolve().parent
PR_SET_DUMPABLE = 4
HIDDEN_TIMEOUT_S = 120
PYTEST_ARGS = ("-q", "-p", "no:cacheprovider")
# pytest exit codes: 0 all passed, 1 some tests failed.
NORMAL_PYTEST_EXITS = frozenset({0, 1})


def make_undumpable() -> None:
    """Block same-user access to this process's /proc files (Linux, best effort)."""
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL(None, use_errno=True).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)


@dataclass(frozen=True)
class EdgeMode:
    """Which hidden tests count as edge cases."""

    enabled: bool = False
    mark: str | None = None


def parse_edge_mode(argv: list[str]) -> EdgeMode:
    """Read ``--edge-mark NAME`` or ``--all-edge`` from the command line."""
    if argv == ["--all-edge"]:
        return EdgeMode(enabled=True)
    if len(argv) == 2 and argv[0] == "--edge-mark" and argv[1]:
        return EdgeMode(enabled=True, mark=argv[1])
    if not argv:
        return EdgeMode()
    msg = f"usage: run_hidden.py [--edge-mark NAME | --all-edge], got {argv}"
    raise SystemExit(msg)


# --------------------------------------------------------------------------
# Child: hidden tests only
# --------------------------------------------------------------------------


class _Reporter:
    """Pytest plugin that streams collection and per-phase outcomes as JSON."""

    def __init__(self, sink: IO[str], mode: EdgeMode, key: str) -> None:
        self.sink = sink
        self.mode = mode
        self.key = key

    def emit(self, record: dict[str, Any]) -> None:
        self.sink.write(f"{self.key} {json.dumps(record)}\n")
        self.sink.flush()

    def pytest_configure(self, config: Any) -> None:
        if self.mode.mark is not None:
            config.addinivalue_line(
                "markers", f"{self.mode.mark}: hidden edge-case test"
            )

    def pytest_collection_modifyitems(self, items: list[Any]) -> None:
        for item in items:
            if self.mode.mark is None:
                edge = self.mode.enabled
            else:
                edge = item.get_closest_marker(self.mode.mark) is not None
            self.emit({"kind": "collected", "nodeid": item.nodeid, "edge": edge})

    def pytest_runtest_logreport(self, report: Any) -> None:
        self.emit(
            {
                "kind": "report",
                "nodeid": report.nodeid,
                "when": report.when,
                "outcome": report.outcome,
            }
        )


def hidden_child(mode: EdgeMode) -> int:
    """Run the hidden tests and stream results to the inherited pipe."""
    make_undumpable()
    key = sys.stdin.read().strip()
    import pytest  # only the child needs pytest

    fd = int(os.environ.pop(RESULTS_FD_ENV))
    with os.fdopen(fd, "w", encoding="utf-8") as sink:
        reporter = _Reporter(sink, mode, key)
        code = int(pytest.main([*PYTEST_ARGS, str(HIDDEN_DIR)], plugins=[reporter]))
        reporter.emit({"kind": "finished", "exit": code})
    return code


# --------------------------------------------------------------------------
# Parent
# --------------------------------------------------------------------------


@dataclass
class HiddenResult:
    """Tally of the hidden-test child as seen by the parent."""

    ok: bool = False
    edge_passed: int = 0
    edge_total: int = 0
    output: str = ""


@dataclass
class _Records:
    collected: dict[str, bool] = field(default_factory=dict)
    reports: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    finished: int | None = None
    corrupt: bool = False


def _parse_records(lines: list[str], key: str) -> _Records:
    rec = _Records()
    for line in lines:
        signature, _, body = line.partition(" ")
        if signature != key:
            rec.corrupt = True
            continue
        try:
            item = json.loads(body)
            kind = item["kind"]
            if kind == "collected":
                node = str(item["nodeid"])
                rec.corrupt |= node in rec.collected
                rec.collected[node] = bool(item["edge"])
            elif kind == "report":
                phase = (str(item["when"]), str(item["outcome"]))
                rec.reports.setdefault(str(item["nodeid"]), []).append(phase)
            elif kind == "finished":
                rec.corrupt |= rec.finished is not None
                rec.finished = int(item["exit"])
            else:
                rec.corrupt = True
        except ValueError, KeyError, TypeError:
            rec.corrupt = True
    return rec


def _test_passed(phases: list[tuple[str, str]]) -> bool:
    """A test passes with exactly one passing call and no failed/skipped phase."""
    calls = [outcome for when, outcome in phases if when == "call"]
    bad = any(outcome != "passed" for _, outcome in phases)
    return calls == ["passed"] and not bad and len(phases) == 3


def tally_hidden(lines: list[str], key: str, exit_code: int | None) -> HiddenResult:
    """Turn the hidden child's records and exit code into a trusted tally.

    Args:
        lines: Signed JSON records read from the results pipe.
        key: Signature every record must start with.
        exit_code: Child exit code, or None when it timed out.

    Returns:
        ``HiddenResult``. Unsigned, duplicate or unreadable records, a missing or
        mismatched ``finished`` record, or an abnormal exit make the run
        untrusted: nothing passes and the edge count is 0.

    Raises:
        None.

    Time complexity:
        O(R) for R records.

    Space complexity:
        O(T) for T collected tests.
    """
    rec = _parse_records(lines, key)
    edge_ids = {node for node, edge in rec.collected.items() if edge}
    result = HiddenResult(edge_total=len(edge_ids))
    trusted = (
        not rec.corrupt
        and exit_code in NORMAL_PYTEST_EXITS
        and rec.finished == exit_code
        and set(rec.reports) <= set(rec.collected)
    )
    if not trusted:
        return result
    passed = {node for node in rec.collected if _test_passed(rec.reports.get(node, []))}
    result.edge_passed = len(edge_ids & passed)
    result.ok = exit_code == 0 and bool(rec.collected) and passed == set(rec.collected)
    return result


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=5)


def _run_captured(
    argv: list[str],
    env: dict[str, str],
    timeout_s: int,
    pass_fds: tuple[int, ...] = (),
    stdin_text: str = "",
) -> tuple[int | None, str]:
    """Run a child in its own session with stdout+stderr captured.

    Its standard input holds ``stdin_text`` and then ends.

    Returns ``(exit code or None on timeout, decoded output)``. On timeout the
    process group is killed and the pipe is closed without waiting for EOF, so
    a stray background process cannot stall the gate.
    """
    proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        argv,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.PIPE,
        pass_fds=pass_fds,
        start_new_session=True,
    )
    for fd in pass_fds:
        os.close(fd)
    try:
        out, _ = proc.communicate(input=stdin_text.encode(), timeout=timeout_s)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        if proc.stdout is not None:
            proc.stdout.close()
        return None, f"[timed out after {timeout_s}s]\n"
    _kill_group(proc)
    return proc.returncode, out.decode("utf-8", errors="replace")


def run_hidden_child(env: dict[str, str], argv: list[str]) -> HiddenResult:
    """Run the hidden-test child and read every result record before returning."""
    read_fd, write_fd = os.pipe()
    lines: list[str] = []

    def drain() -> None:
        with os.fdopen(read_fd, "r", encoding="utf-8", errors="replace") as src:
            lines.extend(line for line in src.read().split("\n") if line)

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    child_argv = [sys.executable, str(Path(__file__).resolve()), CHILD_FLAG, *argv]
    child_env = {**env, RESULTS_FD_ENV: str(write_fd)}
    key = secrets.token_hex(16)
    code, output = _run_captured(
        child_argv, child_env, HIDDEN_TIMEOUT_S, (write_fd,), key
    )
    reader.join(timeout=10)
    if reader.is_alive():
        # Someone else still holds the write end: the results cannot be trusted.
        return HiddenResult(output=output)
    result = tally_hidden(list(lines), key, code)
    result.output = output
    return result


def main() -> int:
    """Run the hidden tests in a child, then print the token and the tally."""
    if sys.argv[1:2] == [CHILD_FLAG]:
        return hidden_child(parse_edge_mode(sys.argv[2:]))
    make_undumpable()
    mode = parse_edge_mode(sys.argv[1:])
    nonce = sys.stdin.readline().strip()
    if not nonce:
        sys.stdout.write("no hidden-test nonce on standard input\n")
        return 1
    hidden = run_hidden_child(dict(os.environ), sys.argv[1:])
    sys.stdout.write("== hidden tests ==\n" + hidden.output)
    if hidden.ok:
        sys.stdout.write(f"HIDDEN_OK {nonce}\n")
    if mode.enabled:
        tally = f"{hidden.edge_passed}/{hidden.edge_total}"
        sys.stdout.write(f"EDGE_CASES {tally} {nonce}\n")
    sys.stdout.flush()
    return 0 if hidden.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
