"""Report hidden edge-case results after pytest's own summary.

Prints ``HIDDEN_OK <nonce>`` only when every hidden test passed, then
``EDGE_CASES <passed>/<total>`` as the last stdout line.
"""

from __future__ import annotations

import os

import pytest

_HIDDEN_DIR = "hidden_tests"
_counts = {"passed": 0, "total": 0}


def _is_hidden(nodeid: str) -> bool:
    return nodeid.replace("\\", "/").split("/", 1)[0] == _HIDDEN_DIR


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    _counts["total"] = sum(1 for item in items if _is_hidden(item.nodeid))


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.when == "call" and report.passed and _is_hidden(report.nodeid):
        _counts["passed"] += 1


def pytest_unconfigure() -> None:
    passed, total = _counts["passed"], _counts["total"]
    if total > 0 and passed == total:
        print(f"\nHIDDEN_OK {os.environ.get('POLYGLOT_HIDDEN_NONCE', '')}")
    print(f"EDGE_CASES {passed}/{total}", flush=True)
