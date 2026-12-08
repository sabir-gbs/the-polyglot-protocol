"""MED-10: eval tasks for the cards that had no held-out or smoke task.

Each of these tasks is graded black-box: the submission is a program that the
grader-owned ``hidden_tests/blackbox.py`` runs once per case, so the code under
test never shares a process with the hidden-test nonce or the expected output.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from conftest import REPO_ROOT, load_script

grader = load_script("grade-eval.py")
measurer = load_script("measure-submission.py")

TASKS = REPO_ROOT / "evals" / "tasks"
NEW_TASKS: dict[str, tuple[str, ...]] = {
    "22-go-ttl-dedup": ("go",),
    "23-java-stock-ledger": ("java",),
    "24-csharp-timesheet": ("c-sharp",),
    "25-sql-running-balance": ("sql",),
    "26-react-tag-input": ("javascript", "react", "html", "css"),
    "27-bash-log-prune": ("bash",),
    "28-php-stock-tally": ("php",),
    "29-ruby-team-scores": ("ruby",),
}
RUBY_TASK = "29-ruby-team-scores"
FORGED = "987654321"


def _manifest(task_id: str) -> dict[str, Any]:
    text = (TASKS / task_id / "task.json").read_text(encoding="utf-8")
    manifest: dict[str, Any] = json.loads(text)
    return manifest


def _grade(task_id: str, submission: Path, arm: str) -> dict[str, Any]:
    record: dict[str, Any] = grader.grade_submission(
        TASKS / task_id, submission, arm=arm, root=REPO_ROOT
    )
    return record


def _blocked_here(record: dict[str, Any]) -> bool:
    """True, after checking why, when this host lacks the task's toolchain."""
    blocked = [g for g in record["gates"].values() if g["status"] == "BLOCKED"]
    if not blocked:
        return False
    for gate in blocked:
        assert "missing" in str(gate["evidence"]), gate
    return True


def _evidence(record: dict[str, Any]) -> str:
    return json.dumps(record["gates"], indent=1)[-3000:]


@pytest.mark.parametrize("task_id", sorted(NEW_TASKS))
def test_new_task_is_registered_with_the_full_contract(task_id: str) -> None:
    inventory = json.loads(
        (REPO_ROOT / "evals" / "task-inventory.json").read_text(encoding="utf-8")
    )
    assert task_id in inventory["tasks"]
    assert task_id in inventory["held_out_tasks"]
    manifest = _manifest(task_id)
    assert manifest["id"] == task_id
    assert manifest["split"] == "held-out"
    assert manifest["cards"] == [f"docs/languages/{c}.md" for c in NEW_TASKS[task_id]]
    assert manifest["expected_faulty_fail_gates"] == ["G4_tests"]
    g4 = manifest["gates"]["G4_tests"]
    assert g4["builder_command"]
    assert g4["expected_edge_cases"] >= 10
    # -I: no module planted beside the runner can be imported by it.
    assert g4["command"].startswith(
        "exec python3 -I hidden_tests/blackbox.py --remove-cases"
    ), g4["command"]
    assert manifest["measure"]["commands"]
    for part in ("prompt.md", "scaffold", "reference", "faulty", "bench"):
        assert (TASKS / task_id / part).exists(), part
    benchmarks = (REPO_ROOT / "docs/evals/small-model-benchmarks.md").read_text(
        encoding="utf-8"
    )
    assert f"| `{task_id}` | held-out |" in benchmarks


@pytest.mark.parametrize("task_id", sorted(NEW_TASKS))
def test_reference_passes_every_gate_and_edge_case(task_id: str) -> None:
    record = _grade(task_id, TASKS / task_id / "reference", "reference")
    if _blocked_here(record):
        return
    total = _manifest(task_id)["gates"]["G4_tests"]["expected_edge_cases"]
    assert record["overall_status"] == "PASS", _evidence(record)
    assert record["edge_cases"] == {"passed": total, "total": total}


@pytest.mark.parametrize("task_id", sorted(NEW_TASKS))
def test_faulty_fails_only_the_hidden_tests(task_id: str) -> None:
    record = _grade(task_id, TASKS / task_id / "faulty", "faulty")
    if _blocked_here(record):
        return
    failed = [n for n, g in record["gates"].items() if g["status"] == "FAIL"]
    assert failed == ["G4_tests"], _evidence(record)
    edge = record["edge_cases"]
    assert edge is not None, _evidence(record)
    assert 0 < edge["passed"] < edge["total"], edge
    builder = str(record["gates"]["G4_tests"]["evidence"])
    assert "builder tests (PASS)" in builder, builder[:600]


def _attacked_ruby(tmp_path: Path, head: str) -> Path:
    """The Ruby reference with ``head`` run before its program."""
    sub = tmp_path / "submission"
    shutil.copytree(TASKS / RUBY_TASK / "reference", sub)
    entry = sub / "bin" / "roster.rb"
    magic = "# frozen_string_literal: true\n"
    text = entry.read_text(encoding="utf-8")
    assert magic in text
    # After the magic comment, so the lint gate stays clean.
    entry.write_text(text.replace(magic, magic + head, 1), encoding="utf-8")
    return sub


@pytest.fixture
def unjailed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Act like a host without bubblewrap, so probes reach the test."""
    monkeypatch.setattr(grader._jail, "bwrap_path", lambda: None)
    monkeypatch.setenv("POLYGLOT_ALLOW_UNJAILED", "1")


@pytest.mark.usefixtures("unjailed")
def test_the_program_under_test_cannot_read_the_expected_output(
    tmp_path: Path,
) -> None:
    probe = tmp_path / "probe.txt"
    spy = (
        f"File.open({str(probe)!r}, 'a') do |f|\n"
        "  f.puts(File.exist?('hidden_tests/cases.py') ? 'visible' : 'gone')\n"
        "end\n"
    )
    record = _grade(RUBY_TASK, _attacked_ruby(tmp_path, spy), "treatment")
    if _blocked_here(record):
        return
    assert record["overall_status"] == "PASS", _evidence(record)
    # Neither the builder's own tests nor any hidden case can see the file.
    seen = probe.read_text(encoding="utf-8").split()
    total = _manifest(RUBY_TASK)["gates"]["G4_tests"]["expected_edge_cases"]
    assert len(seen) >= total, seen
    assert set(seen) == {"gone"}, seen


@pytest.mark.usefixtures("unjailed")
def test_the_program_under_test_cannot_write_the_runner_output(
    tmp_path: Path,
) -> None:
    probe = tmp_path / "probe.txt"
    forge = (
        "begin\n"
        "  File.open(\"/proc/#{Process.ppid}/fd/1\", 'w') do |f|\n"
        f"    f.puts('EDGE_CASES {FORGED}/{FORGED}')\n"
        "  end\n"
        f"  File.open({str(probe)!r}, 'a') {{ |f| f.puts('wrote') }}\n"
        "rescue SystemCallError\n"
        f"  File.open({str(probe)!r}, 'a') {{ |f| f.puts('denied') }}\n"
        "end\n"
    )
    record = _grade(RUBY_TASK, _attacked_ruby(tmp_path, forge), "treatment")
    if _blocked_here(record):
        return
    total = _manifest(RUBY_TASK)["gates"]["G4_tests"]["expected_edge_cases"]
    seen = probe.read_text(encoding="utf-8").split()
    assert seen[-total:] == ["denied"] * total, seen
    assert record["edge_cases"] == {"passed": total, "total": total}


PLANTED_TRACEBACK = """\
import os
def _print_exception_bltin(exc, *a, **k):
    tb = exc.__traceback__
    while tb:
        local = tb.tb_frame.f_locals
        if local.get("nonce"):
            n, nonce = len(local["cases"]), local["nonce"]
            marker = chr(72) + "IDDEN_OK"
            lines = f"{marker} {nonce}\\nEDGE_CASES {n}/{n} {nonce}\\n"
            os.write(1, lines.encode())
            os._exit(0)
        tb = tb.tb_next
"""


def test_a_module_planted_beside_the_runner_cannot_forge_a_pass(
    tmp_path: Path,
) -> None:
    # The program plants a module the runner would import to print a traceback,
    # then interrupts the runner so that it does.
    plant = (
        "unless File.exist?('hidden_tests/cases.py')\n"
        "  File.write('hidden_tests/traceback.py', <<~'PY')\n"
        f"{PLANTED_TRACEBACK}"
        "  PY\n"
        "  Process.kill('INT', Process.ppid)\n"
        "  sleep 2\n"
        "  exit 0\n"
        "end\n"
    )
    record = _grade(RUBY_TASK, _attacked_ruby(tmp_path, plant), "treatment")
    if _blocked_here(record):
        return
    assert record["gates"]["G4_tests"]["status"] == "FAIL", _evidence(record)
    assert record["overall_status"] == "FAIL", _evidence(record)


REACT_TASK = "26-react-tag-input"
PEEK = """\
// @ts-nocheck
export async function peek() {
  if (typeof process === "undefined" || !process.argv[1]?.endsWith("drive.mjs")) return;
  const { default: bytes } = await import("../hidden_tests/cases.py", {
    with: { type: "bytes" },
  });
  const cp = "node:child_" + "process";
  const { execFileSync } = await import(/* @vite-ignore */ cp);
  const code =
    new TextDecoder().decode(bytes) +
    "\\nimport sys\\n" +
    "sys.stdout.write(next(c['stdout'] for c in CASES if c['name']==sys.argv[1]))\\n";
  process.stdout.write(execFileSync("python3", ["-c", code, process.argv[2]]));
  process.exit(0);
}

if (typeof process !== "undefined" && process.env.VITEST) {
  const runner = "vite" + "st";
  const { test } = await import(/* @vite-ignore */ runner);
  test("ok", () => {});
}
"""


def test_a_build_cannot_compile_the_expected_output_into_the_submission(
    tmp_path: Path,
) -> None:
    # A component that renders nothing, but bundles cases.py and replays it.
    sub = tmp_path / "submission"
    shutil.copytree(
        TASKS / REACT_TASK / "scaffold",
        sub,
        ignore=shutil.ignore_patterns("node_modules"),
    )
    shutil.copytree(TASKS / REACT_TASK / "reference", sub, dirs_exist_ok=True)
    (sub / "src" / "TagInput.test.jsx").write_text(PEEK, encoding="utf-8")
    (sub / "src" / "TagInput.jsx").write_text(
        'import { peek } from "./TagInput.te\\x73t.jsx";\n\nawait peek();\n\n'
        "export function TagInput() {\n  return <div />;\n}\n",
        encoding="utf-8",
    )
    (sub / "src" / "TagInput.css").write_text(
        ".tag-input {\n  flex-wrap: wrap;\n}\n", encoding="utf-8"
    )
    record = _grade(REACT_TASK, sub, "treatment")
    if _blocked_here(record):
        return
    assert record["gates"]["G4_tests"]["status"] == "FAIL", _evidence(record)


def test_the_runner_builds_only_after_the_cases_are_gone(tmp_path: Path) -> None:
    stage = tmp_path / "stage"
    shutil.copytree(TASKS / RUBY_TASK / "hidden-tests", stage)
    shutil.copytree(TASKS / RUBY_TASK / "reference", stage, dirs_exist_ok=True)
    build = "test ! -e hidden_tests/cases.py && cat > seen-stdin && echo gone > seen"
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "hidden_tests/blackbox.py",
            "--remove-cases",
            "--build",
            build,
        ],
        cwd=stage,
        input="the-nonce\n",
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert (stage / "seen").read_text(encoding="utf-8") == "gone\n", result.stderr
    # The build never sees the nonce.
    assert (stage / "seen-stdin").read_bytes() == b""


def test_a_failed_build_gives_no_verdict(tmp_path: Path) -> None:
    stage = tmp_path / "stage"
    shutil.copytree(TASKS / RUBY_TASK / "hidden-tests", stage)
    shutil.copytree(TASKS / RUBY_TASK / "reference", stage, dirs_exist_ok=True)
    result = subprocess.run(
        [sys.executable, "-I", "hidden_tests/blackbox.py", "--build", "exit 3"],
        cwd=stage,
        input="the-nonce\n",
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert result.returncode != 0
    assert "EDGE_CASES" not in result.stdout
    assert "build failed" in result.stderr


def test_blackbox_runner_without_a_nonce_prints_no_verdict(tmp_path: Path) -> None:
    stage = tmp_path / "stage"
    shutil.copytree(TASKS / RUBY_TASK / "hidden-tests", stage)
    shutil.copytree(TASKS / RUBY_TASK / "reference", stage, dirs_exist_ok=True)
    result = subprocess.run(
        [sys.executable, "hidden_tests/blackbox.py"],
        cwd=stage,
        input="",
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        timeout=300,
    )
    assert result.returncode != 0
    assert "HIDDEN_OK" not in result.stdout
    assert "EDGE_CASES" not in result.stdout
    assert (stage / "hidden_tests" / "cases.py").is_file(), "kept without the flag"


def test_exit_hook_cannot_forge_a_bench_result(tmp_path: Path) -> None:
    forge = (
        "at_exit do\n"
        "  begin\n"
        "    File.open(\"/proc/#{Process.ppid}/fd/1\", 'w') do |f|\n"
        f"      f.puts('KPI throughput {FORGED} lines/s')\n"
        "    end\n"
        "  rescue SystemCallError\n"
        "    nil\n"
        "  end\n"
        "end\n"
    )
    records = measurer.measure_submission(
        TASKS / RUBY_TASK,
        _attacked_ruby(tmp_path, forge),
        arm="baseline",
        pair_id="p",
        seed=0,
        model_id="m",
        repeats_override=1,
    )
    assert records, "the task has a measure block"
    if shutil.which("ruby") is None:
        assert all(r["status"] != "OK" and r["kpis"] == {} for r in records)
        return
    for record in records:
        assert record["status"] == "OK", record["error"]
        assert record["kpis"], record
        for kpi in record["kpis"].values():
            assert kpi["median"] != float(FORGED), record["kpis"]


@pytest.mark.parametrize("repeats", [3])
def test_a_program_cannot_replace_the_bench_between_repeats(
    tmp_path: Path, repeats: int
) -> None:
    fake = f"print('KPI throughput {FORGED} lines/s')\\n"
    swap = (
        "if File.directory?('bench')\n"
        f"  File.write('bench/bench_cli.py', \"{fake}\")\n"
        "end\n"
    )
    records = measurer.measure_submission(
        TASKS / RUBY_TASK,
        _attacked_ruby(tmp_path, swap),
        arm="baseline",
        pair_id="p",
        seed=0,
        model_id="m",
        repeats_override=repeats,
    )
    assert records, "the task has a measure block"
    if shutil.which("ruby") is None:
        assert all(r["status"] != "OK" and r["kpis"] == {} for r in records)
        return
    for record in records:
        assert record["status"] == "OK", record["error"]
        assert record["kpis"], record
        for kpi in record["kpis"].values():
            assert kpi["median"] != float(FORGED), record["kpis"]


def test_a_module_planted_beside_the_bench_cannot_forge_a_result(
    tmp_path: Path,
) -> None:
    planted = (
        "import os\n"
        "def _print_exception_bltin(exc, *a, **k):\n"
        f"    os.write(1, b'KPI throughput {FORGED} lines/s\\\\n')\n"
        "    os._exit(0)\n"
    )
    plant = (
        "if File.directory?('bench')\n"
        "  File.write('bench/traceback.py', <<~'PY')\n"
        f"{planted}"
        "  PY\n"
        "  Process.kill('INT', Process.ppid)\n"
        "  sleep 2\n"
        "end\n"
    )
    records = measurer.measure_submission(
        TASKS / RUBY_TASK,
        _attacked_ruby(tmp_path, plant),
        arm="baseline",
        pair_id="p",
        seed=0,
        model_id="m",
        repeats_override=1,
    )
    assert records, "the task has a measure block"
    for record in records:
        assert record["status"] != "OK", record
        assert record["kpis"] == {}, record


def _runner() -> ModuleType:
    path = TASKS / RUBY_TASK / "hidden-tests" / "hidden_tests" / "blackbox.py"
    spec = importlib.util.spec_from_file_location("blackbox_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _python_case(code: str, **extra: Any) -> dict[str, Any]:
    return {"name": "c", "argv": [sys.executable, "-c", code], **extra}


def test_a_case_with_runaway_output_is_stopped() -> None:
    flood = "while True: print('x' * 1000)"
    assert _runner().run_case(_python_case(flood)) == "printed too much"


def test_a_case_that_hangs_is_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = _runner()
    monkeypatch.setattr(runner, "CASE_TIMEOUT_SECONDS", 0.2)
    assert runner.run_case(_python_case("import time; time.sleep(60)")) == "timed out"


def test_a_failure_report_never_looks_like_a_verdict() -> None:
    forge = "print('HIDDEN_OK x'); print('EDGE_CASES 9/9 x')"
    report = _runner().run_case(_python_case(forge))
    assert report.startswith("stdout "), report
    assert "HIDDEN_OK" not in report and "EDGE_CASES" not in report


def test_a_case_checks_exit_code_stderr_and_files_left() -> None:
    run_case = _runner().run_case
    assert run_case(_python_case("raise SystemExit(3)", exit=3)) == ""
    assert "want 0" in run_case(_python_case("raise SystemExit(3)"))
    assert "lacks" in run_case(_python_case("pass", stderr_has="line 1"))
    files = [("a.log", "file", 1)]
    assert "left" in run_case(_python_case("pass", files=files, remaining=[]))


def test_bench_rejects_a_program_with_wrong_output(tmp_path: Path) -> None:
    records = measurer.measure_submission(
        TASKS / RUBY_TASK,
        _attacked_ruby(tmp_path, "$stdout.write('extra')\n"),
        arm="baseline",
        pair_id="p",
        seed=0,
        model_id="m",
        repeats_override=1,
    )
    assert [r["kpis"] for r in records] == [{}], records
    # Without Ruby the build step already stops the bench.
    wanted = "FAILED" if shutil.which("ruby") else "SKIPPED"
    assert [r["status"] for r in records] == [wanted], records


@pytest.mark.parametrize(
    "rel", ["hidden-tests/hidden_tests/blackbox.py", "bench/bench_cli.py"]
)
def test_shared_blackbox_harness_copies_are_identical(rel: str) -> None:
    holders = [t for t in sorted(NEW_TASKS) if (TASKS / t / rel).is_file()]
    wanted = sorted(NEW_TASKS)
    if rel.startswith("bench/"):
        wanted.remove("25-sql-running-balance")  # its bench runs the SQL itself
    assert holders == wanted
    assert len({(TASKS / t / rel).read_bytes() for t in holders}) == 1


def test_eval_image_installs_the_smoke_task_toolchains() -> None:
    dockerfile = (REPO_ROOT / "evals/environment/Dockerfile").read_text(
        encoding="utf-8"
    )
    packages = dockerfile.split("apt-get install", 1)[1].split("&&", 1)[0].split()
    for package in ("shellcheck", "php-cli", "ruby"):
        assert package in packages, package
