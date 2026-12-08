"""RC review: nothing is compiled while a hidden-test nonce can be read.

A compiler can open files by name, and the gate shell's standard input is one
(``/proc/2/fd/0`` in the jail). So hidden tests are built by a step that is
given no nonce, and only the finished test program receives it.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest
from conftest import REPO_ROOT, load_script

grader = load_script("grade-eval.py")

TASKS = REPO_ROOT / "evals" / "tasks"
# Reads the nonce before it builds anything, so its --build cannot see it.
BLACKBOX = "exec python3 -I hidden_tests/blackbox.py "
BUILDERS = re.compile(r"(?<![\w.])(?:gcc|g\+\+|javac|cargo|go|dotnet build)(?![\w+])")


def _gate(
    tmp_path: Path, spec: dict[str, object]
) -> tuple[dict[str, object], list[str]]:
    stage = tmp_path / "hidden"
    stage.mkdir()
    sink: list[str] = []
    result, _ = grader._evaluate_tests_gate(
        spec,
        stage,
        lambda: stage,
        lambda: stage,
        grader._build_env(REPO_ROOT),
        "n0nce",
        sink,
        root=REPO_ROOT,
    )
    return dict(result), sink


def test_the_hidden_build_step_gets_no_nonce(tmp_path: Path) -> None:
    spec: dict[str, object] = {
        "hidden_build_command": 'cat "/proc/$$/fd/0" > seen.txt',
        "command": 'test -f seen.txt && read n && echo "HIDDEN_OK $n" '
        '&& echo "build saw [$(cat seen.txt)]"',
    }
    result, sink = _gate(tmp_path, spec)
    assert result["status"] == "PASS", result["evidence"]
    assert "build saw []" in sink[0], sink


def test_a_failed_hidden_build_never_runs_the_tests(tmp_path: Path) -> None:
    spec: dict[str, object] = {
        "hidden_build_command": "echo broken >&2; exit 3",
        "command": 'echo ran > ran.txt; read n; echo "HIDDEN_OK $n"',
    }
    result, sink = _gate(tmp_path, spec)
    assert (result["status"], result["exit_code"]) == ("FAIL", 3), result
    assert "broken" in str(result["evidence"])
    assert not (tmp_path / "hidden" / "ran.txt").exists()
    assert sink == []


def test_no_task_builds_while_it_holds_the_nonce() -> None:
    offenders = {}
    for path in sorted(TASKS.glob("*/task.json")):
        gate = json.loads(path.read_text(encoding="utf-8"))["gates"]["G4_tests"]
        command = str(gate["command"])
        if command.startswith(BLACKBOX):
            continue
        if BUILDERS.search(command) or any(s in command for s in ("&&", "||", ";")):
            offenders[path.parent.name] = command
    assert offenders == {}


# Writes what ``cargo test --no-run --test NAME`` leaves behind: the test
# binary and its dep file, in the folder given by LAYOUT.
STUB_CARGO = """\
#!/bin/sh
while [ "$1" != "--test" ]; do shift; done
mkdir -p "$LAYOUT"
printf '#!/bin/sh\\necho %s\\n' "$2" > "$LAYOUT/$2-0f0f"
chmod +x "$LAYOUT/$2-0f0f"
: > "$LAYOUT/$2-0f0f.d"
"""
RUST_TASKS = sorted(path.name for path in TASKS.glob("*-rust-*"))


@pytest.mark.parametrize(
    "layout",
    ["target/debug/deps", "target/debug/build/crate/0f0f/out"],
    ids=["deps", "build-dir"],
)
@pytest.mark.parametrize("task_id", RUST_TASKS)
def test_rust_build_step_finds_the_test_binary(
    tmp_path: Path, task_id: str, layout: str
) -> None:
    # Newer cargo releases moved test binaries out of ``deps``.
    tools, stage = tmp_path / "tools", tmp_path / "stage"
    tools.mkdir()
    stage.mkdir()
    (tools / "cargo").write_text(STUB_CARGO, encoding="utf-8")
    (tools / "cargo").chmod(0o755)
    manifest = json.loads((TASKS / task_id / "task.json").read_text("utf-8"))
    gate = manifest["gates"]["G4_tests"]
    env = {"PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "LAYOUT": layout}
    for command in (gate["hidden_build_command"], gate["command"]):
        done = subprocess.run(
            ["/bin/sh", "-c", command],
            cwd=stage,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("hidden_"), done.stdout


C_TASKS = sorted(
    path.name for kind in ("*-c-*", "*-cpp-*") for path in TASKS.glob(kind)
)


@pytest.mark.parametrize("task_id", C_TASKS)
def test_the_symbol_check_reads_the_object_that_is_linked(task_id: str) -> None:
    # Compiling a source a second time can define symbols the check never saw.
    manifest = json.loads((TASKS / task_id / "task.json").read_text("utf-8"))
    command = manifest["gates"]["G4_tests"]["hidden_build_command"]
    steps = [shlex.split(step) for step in command.split(" && ")]
    (check,) = [step for step in steps if "symbols" in step]
    checked, link = check[-1], steps[-1]
    (compiled,) = [step for step in steps if "-c" in step and step[-1] == checked]
    assert checked in link, link
    assert compiled[compiled.index("-c") + 1] not in link, link
