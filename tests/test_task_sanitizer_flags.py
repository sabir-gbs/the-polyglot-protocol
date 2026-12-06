"""UBSan reports must fail sanitizer gates without relying on UBSAN_OPTIONS."""

from __future__ import annotations

import json
import re

import pytest
from conftest import REPO_ROOT

TASKS = ("16-c-base64-codec", "17-cpp-order-book", "21-c-utf8-validator")
SANITIZE_RE = re.compile(r"-fsanitize=\S*undefined")
# Each compiler call with UBSan must also stop on the first UBSan report.
NO_RECOVER = "-fno-sanitize-recover=all"


def _compiler_calls(command: str) -> list[str]:
    """Split a shell gate command into its gcc/g++ invocations."""
    return [part for part in re.split(r"&&|;|\|\|", command) if "-fsanitize=" in part]


@pytest.mark.parametrize("task_id", TASKS)
def test_ubsan_gate_builds_do_not_recover(task_id: str) -> None:
    task_dir = REPO_ROOT / "evals" / "tasks" / task_id
    manifest = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    checked = 0
    for gate_name, gate in manifest["gates"].items():
        for call in _compiler_calls(str(gate.get("command") or "")):
            if SANITIZE_RE.search(call):
                checked += 1
                assert NO_RECOVER in call, f"{gate_name}: {call.strip()}"
    assert checked > 0


@pytest.mark.parametrize("task_id", TASKS)
def test_prompt_sanitizer_commands_do_not_recover(task_id: str) -> None:
    prompt = (REPO_ROOT / "evals" / "tasks" / task_id / "prompt.md").read_text(
        encoding="utf-8"
    )
    for line in prompt.splitlines():
        if line.startswith(("gcc ", "g++ ")) and SANITIZE_RE.search(line):
            assert NO_RECOVER in line, line
