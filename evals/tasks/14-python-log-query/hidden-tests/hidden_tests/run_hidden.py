"""Grader-owned G4 runner for task 14-python-log-query.

Runs the submission's public tests and the hidden tests in one pytest session
without stopping at the first failure. Afterwards it prints the completion
token only when every collected test passed, and it always prints the
edge-case tally as the very last stdout line:

    HIDDEN_OK <nonce>        (only when all tests passed)
    EDGE_CASES <passed>/<total>

Edge-case tests are the hidden tests marked ``@pytest.mark.edge_case``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

HIDDEN_DIR = Path(__file__).resolve().parent
EDGE_MARK = "edge_case"


class _Tally:
    """Pytest plugin that records the outcome of every collected test."""

    def __init__(self) -> None:
        self.collected: list[str] = []
        self.edge_ids: set[str] = set()
        self.hidden_ids: set[str] = set()
        self.failed: set[str] = set()
        self.passed: set[str] = set()

    def pytest_configure(self, config: pytest.Config) -> None:
        config.addinivalue_line("markers", f"{EDGE_MARK}: hidden edge-case test")

    def pytest_collection_modifyitems(self, items: list[pytest.Item]) -> None:
        for item in items:
            self.collected.append(item.nodeid)
            if Path(str(item.path)).resolve().parent == HIDDEN_DIR:
                self.hidden_ids.add(item.nodeid)
                if item.get_closest_marker(EDGE_MARK) is not None:
                    self.edge_ids.add(item.nodeid)

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        # A test passes only when setup, call, and teardown all pass.
        if report.failed or report.skipped:
            self.failed.add(report.nodeid)
        elif report.when == "call" and report.passed:
            self.passed.add(report.nodeid)

    def ok_ids(self) -> set[str]:
        return self.passed - self.failed


def main() -> int:
    """Run all tests, then print the completion token and edge-case tally."""
    tally = _Tally()
    args = ["-q", "-p", "no:cacheprovider", "tests", str(HIDDEN_DIR)]
    exit_code = int(pytest.main(args, plugins=[tally]))
    ok = tally.ok_ids()
    all_passed = (
        exit_code == 0 and bool(tally.hidden_ids) and set(tally.collected) <= ok
    )
    edge_passed = len(tally.edge_ids & ok)
    sys.stdout.flush()
    if all_passed:
        print(f"HIDDEN_OK {os.environ.get('POLYGLOT_HIDDEN_NONCE', '')}")
    print(f"EDGE_CASES {edge_passed}/{len(tally.edge_ids)}", flush=True)
    if all_passed:
        return 0
    return exit_code if exit_code != 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
