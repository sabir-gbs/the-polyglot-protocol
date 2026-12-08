"""UBSan reports must fail sanitizer commands without relying on UBSAN_OPTIONS."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from conftest import REPO_ROOT

TASKS = REPO_ROOT / "evals" / "tasks"
TASK_IDS = sorted(path.parent.name for path in TASKS.glob("*/task.json"))
UBSAN_RE = re.compile(r"-fsanitize=[\w,-]*undefined")
# Without this, UBSan prints its report and the program still exits 0.
NO_RECOVER_RE = re.compile(r"-fno-sanitize-recover=(?:all|undefined)\b")


def _manifest(task_id: str) -> dict[str, Any]:
    manifest: dict[str, Any] = json.loads(
        (TASKS / task_id / "task.json").read_text(encoding="utf-8")
    )
    return manifest


def _ubsan_texts(task_id: str) -> list[tuple[str, str]]:
    """Return ``(where, text)`` for every compiler call or prompt line with UBSan."""
    manifest = _manifest(task_id)
    commands = [
        (f"public_commands[{index}]", command)
        for index, command in enumerate(manifest.get("public_commands", []))
    ]
    commands += [
        (f"gates.{name}.{key}", value)
        for name, gate in manifest["gates"].items()
        for key, value in gate.items()
        if isinstance(value, str)
    ]
    texts = [
        (where, call.strip())
        for where, command in commands
        for call in re.split(r"&&|;|\|\|", command)
    ]
    prompt = (TASKS / task_id / "prompt.md").read_text(encoding="utf-8")
    texts += [("prompt.md", line) for line in prompt.splitlines()]
    return [(where, text) for where, text in texts if UBSAN_RE.search(text)]


@pytest.mark.parametrize("task_id", TASK_IDS)
def test_every_ubsan_build_does_not_recover(task_id: str) -> None:
    for where, text in _ubsan_texts(task_id):
        assert NO_RECOVER_RE.search(text), f"{where}: {text}"


def test_the_ubsan_scan_finds_the_native_tasks() -> None:
    assert len([task_id for task_id in TASK_IDS if _ubsan_texts(task_id)]) >= 5


C_OVERFLOW = """
#include <limits.h>
__attribute__((constructor)) static void overflow_probe(void) {
    volatile int big = INT_MAX;
    volatile int sum = big + 1;
    (void)sum;
}
"""
CPP_OVERFLOW = """
#include <climits>
inline const int overflow_probe = [] {
    volatile int big = INT_MAX;
    return big + 1;
}();
"""


@pytest.mark.parametrize(
    ("task_id", "source", "overflow"),
    [
        ("06-c-tlv-parser", "src/tlv.c", C_OVERFLOW),
        ("07-cpp-ring-buffer", "include/ring_buffer.hpp", CPP_OVERFLOW),
    ],
)
def test_signed_overflow_fails_the_public_sanitizer_command(
    tmp_path: Path, task_id: str, source: str, overflow: str
) -> None:
    work = tmp_path / "work"
    shutil.copytree(TASKS / task_id / "scaffold", work)
    shutil.copytree(TASKS / task_id / "reference", work, dirs_exist_ok=True)
    target = work / source
    target.write_text(target.read_text(encoding="utf-8") + overflow, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "UBSAN_OPTIONS"}

    result = subprocess.run(
        ["/bin/sh", "-c", _manifest(task_id)["public_commands"][1]],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )

    assert "signed integer overflow" in result.stderr, result.stderr
    assert result.returncode != 0, result.stderr
