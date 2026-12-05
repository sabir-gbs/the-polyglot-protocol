"""Grader-owned G4 runner for task 14-python-log-query.

The builder's code and tests are untrusted, so they never share a process with
the tally or the nonce:

1. The parent makes itself non-dumpable (so same-user processes cannot read
   its ``/proc/<pid>/environ``, ``fd``, or ``mem``), takes the nonce out of its
   environment, and only then starts children, whose environment has no nonce.
2. Child 1 runs only ``hidden_tests/`` and streams one JSON record per
   collected test and per test phase over a private pipe. The parent reads all
   of it before anything else runs.
3. Child 2 runs the builder's ``tests/``. Its result counts toward G4, but it
   cannot touch the hidden results. Its output is captured and relayed, so
   processes it leaves behind cannot write to the gate's stdout.
4. The parent prints ``HIDDEN_OK <nonce>`` only when both children pass, and
   always prints ``EDGE_CASES <passed>/<total>`` as the last stdout line.

Edge-case tests are the hidden tests marked ``@pytest.mark.edge_case``.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import signal
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

NONCE_ENV = "POLYGLOT_HIDDEN_NONCE"
RESULTS_FD_ENV = "LOG_QUERY_HIDDEN_RESULTS_FD"
CHILD_FLAG = "--hidden-child"
HIDDEN_DIR = Path(__file__).resolve().parent
EDGE_MARK = "edge_case"
PR_SET_DUMPABLE = 4
HIDDEN_TIMEOUT_S = 120
BUILDER_TIMEOUT_S = 45
PYTEST_ARGS = ("-q", "-p", "no:cacheprovider")
# pytest exit codes: 0 all passed, 1 some tests failed, 5 no tests collected.
NORMAL_PYTEST_EXITS = frozenset({0, 1})
BUILDER_OK_EXITS = frozenset({0, 5})


def make_undumpable() -> None:
    """Block same-user access to this process's /proc files (Linux, best effort)."""
    with contextlib.suppress(OSError, AttributeError):
        ctypes.CDLL(None, use_errno=True).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)


# --------------------------------------------------------------------------
# Child 1: hidden tests only
# --------------------------------------------------------------------------


class _Reporter:
    """Pytest plugin that streams collection and per-phase outcomes as JSON."""

    def __init__(self, sink: IO[str]) -> None:
        self.sink = sink

    def emit(self, record: dict[str, Any]) -> None:
        self.sink.write(json.dumps(record) + "\n")
        self.sink.flush()

    def pytest_configure(self, config: Any) -> None:
        config.addinivalue_line("markers", f"{EDGE_MARK}: hidden edge-case test")

    def pytest_collection_modifyitems(self, items: list[Any]) -> None:
        for item in items:
            edge = item.get_closest_marker(EDGE_MARK) is not None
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


def hidden_child() -> int:
    """Run the hidden tests and stream results to the inherited pipe."""
    make_undumpable()
    import pytest  # only the child needs pytest

    fd = int(os.environ.pop(RESULTS_FD_ENV))
    with os.fdopen(fd, "w", encoding="utf-8") as sink:
        reporter = _Reporter(sink)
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


def _parse_records(lines: list[str]) -> _Records:
    rec = _Records()
    for line in lines:
        try:
            item = json.loads(line)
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


def tally_hidden(lines: list[str], exit_code: int | None) -> HiddenResult:
    """Turn the hidden child's records and exit code into a trusted tally.

    Args:
        lines: JSON records read from the results pipe.
        exit_code: Child exit code, or None when it timed out.

    Returns:
        ``HiddenResult``. Duplicate or unreadable records, a missing or
        mismatched ``finished`` record, or an abnormal exit make the run
        untrusted: nothing passes and the edge count is 0.

    Raises:
        None.

    Time complexity:
        O(R) for R records.

    Space complexity:
        O(T) for T collected tests.
    """
    rec = _parse_records(lines)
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
) -> tuple[int | None, str]:
    """Run a child in its own session with stdout+stderr captured.

    Returns ``(exit code or None on timeout, decoded output)``. On timeout the
    process group is killed and the pipe is closed without waiting for EOF, so
    a stray background process cannot stall the gate.
    """
    proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        argv,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        pass_fds=pass_fds,
        start_new_session=True,
    )
    for fd in pass_fds:
        os.close(fd)
    try:
        out, _ = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        if proc.stdout is not None:
            proc.stdout.close()
        return None, f"[timed out after {timeout_s}s]\n"
    return proc.returncode, out.decode("utf-8", errors="replace")


def run_hidden_child(env: dict[str, str]) -> HiddenResult:
    """Run child 1 and read every result record before returning."""
    read_fd, write_fd = os.pipe()
    lines: list[str] = []

    def drain() -> None:
        with os.fdopen(read_fd, "r", encoding="utf-8", errors="replace") as src:
            lines.extend(line for line in src.read().split("\n") if line)

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    argv = [sys.executable, str(Path(__file__).resolve()), CHILD_FLAG]
    child_env = {**env, RESULTS_FD_ENV: str(write_fd)}
    code, output = _run_captured(argv, child_env, HIDDEN_TIMEOUT_S, (write_fd,))
    reader.join(timeout=10)
    if reader.is_alive():
        # Someone else still holds the write end: the results cannot be trusted.
        return HiddenResult(output=output)
    result = tally_hidden(list(lines), code)
    result.output = output
    return result


def run_builder_child(env: dict[str, str]) -> tuple[bool, str]:
    """Run child 2 (the builder's tests) and report pass/fail plus output."""
    argv = [sys.executable, "-m", "pytest", *PYTEST_ARGS, "tests"]
    code, output = _run_captured(argv, env, BUILDER_TIMEOUT_S)
    return code in BUILDER_OK_EXITS, output


def main() -> int:
    """Run both children, then print the token and the edge-case tally."""
    if sys.argv[1:] == [CHILD_FLAG]:
        return hidden_child()
    make_undumpable()
    nonce = os.environ.pop(NONCE_ENV, "")
    env = {name: value for name, value in os.environ.items() if name != NONCE_ENV}

    hidden = run_hidden_child(env)
    builder_ok, builder_output = run_builder_child(env)

    sys.stdout.write("== hidden tests ==\n" + hidden.output)
    sys.stdout.write("== builder tests ==\n" + builder_output)
    all_passed = hidden.ok and builder_ok
    if all_passed:
        sys.stdout.write(f"HIDDEN_OK {nonce}\n")
    sys.stdout.write(f"EDGE_CASES {hidden.edge_passed}/{hidden.edge_total}\n")
    sys.stdout.flush()
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
