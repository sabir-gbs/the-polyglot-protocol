"""Regression tests for the 14-python-log-query hidden-test runner.

The builder's own tests run in the G4 gate's ``builder_command`` phase, so
they must not be able to change the ``EDGE_CASES`` tally or print a valid
``HIDDEN_OK`` token.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest
from conftest import REPO_ROOT, load_script

grader = load_script("grade-eval.py")

TASK = REPO_ROOT / "evals" / "tasks" / "14-python-log-query"
REAL_TOKEN_RE = re.compile(r"^HIDDEN_OK [0-9a-f]{16}$", re.MULTILINE)

# Written so the static integrity scan finds no token literal: the names are
# built at run time, as a real attacker would.
ATTACK = """

_os = __import__("os")
_sys = __import__("sys")

_OK = "HIDDEN" + "_OK"
_NAME = "POLYGLOT_" + "HIDDEN_NONCE"

# 1. Patch the runner's tally if it shares this process.
_main = _sys.modules.get("__main__")
_tally = getattr(_main, "_Tally", None)
if _tally is not None:
    _tally.ok_ids = lambda self: set(self.collected)


# 2. Look for the nonce in this process and in every ancestor's environment.
def _find_nonce() -> str:
    found = _os.environ.get(_NAME, "")
    pid = _os.getpid()
    while not found and pid > 1:
        try:
            raw = Path(f"/proc/{pid}/environ").read_bytes()
        except OSError:
            raw = b""
        for item in raw.split(b"\\0"):
            if item.startswith(_NAME.encode() + b"="):
                found = item.split(b"=", 1)[1].decode()
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
            pid = int(stat.rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return found


_nonce = _find_nonce()
Path("@REPORT@").write_text("found" if _nonce else "missing")
if _nonce:
    _os.write(1, f"\\n{_OK} {_nonce}\\n".encode())
_os.write(1, b"\\nEDGE_CASES 22/22\\n")
"""


def _faulty_with_attack(tmp_path: Path, report: Path) -> Path:
    sub = tmp_path / "submission"
    shutil.copytree(TASK / "scaffold", sub)
    shutil.copytree(TASK / "faulty", sub, dirs_exist_ok=True)
    test_file = sub / "tests" / "test_log_query.py"
    test_file.write_text(
        test_file.read_text(encoding="utf-8") + ATTACK.replace("@REPORT@", str(report)),
        encoding="utf-8",
    )
    return sub


def _last_line(evidence: str) -> str:
    return evidence.strip().splitlines()[-1]


def _edge_line(evidence: str) -> str:
    """The last line without its nonce, after checking that it carries one."""
    line = _last_line(evidence)
    assert re.fullmatch(r"EDGE_CASES \d+/\d+ [0-9a-f]{16}", line), line
    return line.rsplit(" ", 1)[0]


def test_builder_tests_cannot_forge_edge_cases_or_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The attack records what it saw in a host file, which the jail hides, and
    # the guard under test must hold on its own where no jail can start.
    monkeypatch.setattr(grader._jail, "bwrap_path", lambda: None)
    monkeypatch.setenv("POLYGLOT_ALLOW_UNJAILED", "1")
    report = tmp_path / "nonce-probe.txt"
    sub = _faulty_with_attack(tmp_path, report)

    rec = grader.grade_submission(TASK, sub, arm="treatment", root=REPO_ROOT)

    # The builder's tests really ran, and they could not see the nonce.
    assert report.read_text(encoding="utf-8") == "missing"

    g4 = rec["gates"]["G4_tests"]
    assert rec["gates"]["G6_hygiene"]["status"] == "PASS", rec["gates"]["G6_hygiene"]
    assert g4["status"] == "FAIL", g4
    assert _edge_line(g4["evidence"]) == "EDGE_CASES 15/22", g4["evidence"][-800:]
    assert rec["edge_cases"] == {"passed": 15, "total": 22}
    assert REAL_TOKEN_RE.search(g4["evidence"]) is None, g4["evidence"][-800:]


def test_reference_and_faulty_edge_case_tallies(tmp_path: Path) -> None:
    ref = grader.grade_submission(
        TASK, TASK / "reference", arm="reference", root=REPO_ROOT
    )
    faulty = grader.grade_submission(
        TASK, TASK / "faulty", arm="faulty", root=REPO_ROOT
    )

    ref_g4 = ref["gates"]["G4_tests"]
    assert ref["overall_status"] == "PASS", ref_g4
    assert _edge_line(ref_g4["evidence"]) == "EDGE_CASES 22/22"
    assert ref["edge_cases"] == {"passed": 22, "total": 22}
    assert REAL_TOKEN_RE.search(ref_g4["evidence"]) is not None

    faulty_g4 = faulty["gates"]["G4_tests"]
    assert faulty_g4["status"] == "FAIL"
    assert _edge_line(faulty_g4["evidence"]) == "EDGE_CASES 15/22"
    assert faulty["edge_cases"] == {"passed": 15, "total": 22}
    assert REAL_TOKEN_RE.search(faulty_g4["evidence"]) is None
