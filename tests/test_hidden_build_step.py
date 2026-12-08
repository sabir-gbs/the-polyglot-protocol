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
import shutil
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
# binary and its dep file, in the given LAYOUT. Folders are chosen as cargo
# does: the flag, then the environment, then ``target``. Only the newer layout
# has a build folder of its own; an older cargo ignores that setting.
STUB_CARGO = """\
#!/bin/sh
target=${CARGO_TARGET_DIR:-target}
while [ $# -gt 0 ]; do
    case $1 in
        --target-dir) target=$2; shift ;;
        --test) name=$2; shift ;;
    esac
    shift
done
case $LAYOUT in
    debug/deps) out=$target/$LAYOUT ;;
    *) out=${CARGO_BUILD_BUILD_DIR:-$target}/$LAYOUT ;;
esac
mkdir -p "$out"
printf '#!/bin/sh\\necho %s\\n' "$name" > "$out/$name-0f0f"
chmod +x "$out/$name-0f0f"
: > "$out/$name-0f0f.d"
"""
RUST_TASKS = sorted(path.name for path in TASKS.glob("*-rust-*"))


@pytest.mark.parametrize("moved", [False, True], ids=["default", "moved"])
@pytest.mark.parametrize(
    "layout",
    ["debug/deps", "debug/build/crate/0f0f/out"],
    ids=["deps", "build-dir"],
)
@pytest.mark.parametrize("task_id", RUST_TASKS)
def test_rust_build_step_finds_the_test_binary(
    tmp_path: Path, task_id: str, layout: str, moved: bool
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
    if moved:
        # The step pins its folders itself, whatever the environment says.
        env["CARGO_TARGET_DIR"] = str(tmp_path / "elsewhere")
        env["CARGO_BUILD_BUILD_DIR"] = str(tmp_path / "elsewhere-build")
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


@pytest.mark.parametrize(
    "name",
    ["CARGO_TARGET_DIR", "CARGO_BUILD_TARGET_DIR", "CARGO_BUILD_BUILD_DIR"],
)
def test_a_callers_cargo_folder_does_not_reach_the_gates(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str
) -> None:
    # The jail is read-only outside the stage, so a cargo gate would fail there.
    monkeypatch.setenv(name, str(tmp_path / "elsewhere"))
    assert name not in grader._build_env(REPO_ROOT)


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


# An exported object whose name belongs to the task's API.
API_GLOBALS = {
    "06-c-tlv-parser": ("src/tlv.c", 'const char tlv_version[] = "1";\n'),
    "16-c-base64-codec": ("src/b64.c", 'const char b64_version[] = "1";\n'),
    "17-cpp-order-book": ("src/order_book.cpp", "namespace ob { int depth = 1; }\n"),
    "21-c-utf8-validator": ("src/utf8check.c", "int utf8_calls = 0;\n"),
}


@pytest.mark.parametrize("task_id", sorted(API_GLOBALS))
def test_a_solution_may_export_a_variable_of_its_own_api(
    tmp_path: Path, task_id: str
) -> None:
    # The sanitizer adds a global of its own beside every exported variable.
    task = TASKS / task_id
    sub = tmp_path / "submission"
    shutil.copytree(task / "reference", sub)
    source, declaration = API_GLOBALS[task_id]
    path = sub / source
    path.write_text(path.read_text(encoding="utf-8") + declaration, encoding="utf-8")
    record = grader.grade_submission(task, sub, arm="reference", root=REPO_ROOT)
    gate = record["gates"]["G4_tests"]
    assert gate["status"] == "PASS", str(gate["evidence"])[-800:]
