"""Tests for the protocol-uplift benchmark harness additions.

Covers the treatment bundle (edge-case protocol and pre-codegen checklist),
the ``EDGE_CASES`` line parser and the ``usage`` / ``edge_cases`` record
fields in ``grade-eval.py``, builder usage accounting in
``claude-trial-agent.py`` and ``run-trial.py``, and ``--keep-workspaces`` in
``run-ab-suite.py``. No real model CLI is called; stubs on ``PATH`` stand in.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import REPO_ROOT, load_script

runner = load_script("run-eval.py")
grader = load_script("grade-eval.py")
trial_driver = load_script("run-trial.py")
ab_suite = load_script("run-ab-suite.py")
trial_agent = load_script("claude-trial-agent.py")

SQL_TASK = "10a-sql-sqlite-ledger"
SQL_TASK_DIR = REPO_ROOT / "evals" / "tasks" / SQL_TASK
EDGE_PROTOCOL = ".polyglot-context/docs/workflow/edge-case-protocol.md"
CHECKLIST = ".polyglot-context/docs/languages/pre-codegen-checklist.md"
USAGE_LINE = {
    "cost_usd": 0.12,
    "input_tokens": 10,
    "output_tokens": 5,
    "duration_ms": 900,
}


def _make_executable(path: Path, body: str) -> None:
    """Write a Python script with a shebang and mark it executable."""
    path.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def _reference_record() -> dict[str, object]:
    """Grade the SQL reference solution and return a valid record."""
    return dict(
        grader.grade_submission(
            SQL_TASK_DIR,
            SQL_TASK_DIR / "reference",
            arm="reference",
            root=REPO_ROOT,
        )
    )


# --- treatment bundle -------------------------------------------------------


def test_treatment_bundle_includes_edge_case_protocol_and_checklist(
    tmp_path: Path,
) -> None:
    treat_ws = tmp_path / "treatment"
    base_ws = tmp_path / "baseline"
    treat_ctx = runner.provision_workspace(
        "01-python-ledger-cli", "treatment", treat_ws, root=REPO_ROOT
    )
    runner.provision_workspace(
        "01-python-ledger-cli", "baseline", base_ws, root=REPO_ROOT
    )

    assert (treat_ws / EDGE_PROTOCOL).is_file()
    assert (treat_ws / CHECKLIST).is_file()
    assert "docs/workflow/edge-case-protocol.md" in treat_ctx["loaded_files"]
    assert "docs/languages/pre-codegen-checklist.md" in treat_ctx["loaded_files"]
    treat_agents = (treat_ws / "AGENTS.md").read_text(encoding="utf-8")
    assert EDGE_PROTOCOL in treat_agents
    assert CHECKLIST in treat_agents

    assert not (base_ws / EDGE_PROTOCOL).exists()
    assert not (base_ws / CHECKLIST).exists()
    base_agents = (base_ws / "AGENTS.md").read_text(encoding="utf-8")
    assert "edge-case-protocol" not in base_agents
    assert "pre-codegen-checklist" not in base_agents


# --- grade-eval.py: EDGE_CASES and record fields ----------------------------


def test_edge_cases_line_is_parsed_from_g4_output() -> None:
    nonce = "abc123"
    ok = f"running 20 tests\nHIDDEN_OK {nonce}\nEDGE_CASES 17/20 {nonce}\n"
    assert grader.parse_edge_cases(ok, nonce) == {"passed": 17, "total": 20}
    no_edge = f"running 20 tests\nHIDDEN_OK {nonce}\n"
    assert grader.parse_edge_cases(no_edge, nonce) is None
    assert grader.parse_edge_cases(f"EDGE_CASES 3/2 {nonce}\n", nonce) is None
    # Only lines carrying this run's nonce count.
    assert grader.parse_edge_cases("EDGE_CASES 17/20\n", nonce) is None
    assert grader.parse_edge_cases("EDGE_CASES 17/20 0000\n", nonce) is None
    # The last authenticated line wins, so an earlier line cannot override it.
    assert grader.parse_edge_cases(
        f"EDGE_CASES 20/20 {nonce}\nEDGE_CASES 4/20 {nonce}\n", nonce
    ) == {"passed": 4, "total": 20}
    # A graded record always carries the field; tasks without the line give None.
    assert _reference_record()["edge_cases"] is None


def test_grade_submission_records_edge_cases_from_full_g4_stdout(
    tmp_path: Path,
) -> None:
    task_dir = tmp_path / "edge-task"
    for sub in ("scaffold", "hidden-tests", "reference"):
        (task_dir / sub).mkdir(parents=True)
    (task_dir / "prompt.md").write_text("# Edge\n", encoding="utf-8")
    (task_dir / "scaffold" / "app.py").write_text("x = 1\n", encoding="utf-8")
    (task_dir / "reference" / "app.py").write_text("x = 1\n", encoding="utf-8")
    # Long output pushes the last line past the evidence clip limit, and a
    # forged line on stderr must not count.
    (task_dir / "hidden-tests" / "check.py").write_text(
        "import sys\n"
        "nonce = sys.stdin.readline().strip()\n"
        "print('EDGE_CASES 99/99', file=sys.stderr)\n"
        "for i in range(500):\n"
        "    print(f'case {i} ok')\n"
        "print('HIDDEN_OK ' + nonce)\n"
        "print(f'EDGE_CASES 13/14 {nonce}')\n",
        encoding="utf-8",
    )
    manifest = {
        "id": "edge-task",
        "cards": [],
        "required_files": ["app.py"],
        "locked_files": [],
        "source_globs": ["app.py"],
        "banned_patterns": [],
        "gates": {
            "G1_build": {"applicable": True, "command": "python3 -m py_compile app.py"},
            "G2_lint": {"applicable": False, "command": ""},
            "G3_types_sanitizers": {"applicable": False, "command": ""},
            "G4_tests": {
                "applicable": True,
                "builder_command": "true",
                "command": "python3 check.py",
                "expected_edge_cases": 14,
            },
        },
    }
    (task_dir / "task.json").write_text(json.dumps(manifest), encoding="utf-8")

    rec = grader.grade_submission(
        task_dir, task_dir / "reference", arm="reference", root=REPO_ROOT
    )
    assert rec["gates"]["G4_tests"]["status"] == "PASS", rec["gates"]
    assert rec["edge_cases"] == {"passed": 13, "total": 14}
    assert grader.validate_record_invariants(rec) == []


def test_record_accepts_usage_and_edge_cases_fields() -> None:
    rec = _reference_record()
    assert grader.validate_record_invariants(rec) == []

    filled = {
        **rec,
        "usage": {**USAGE_LINE, "calls": 1},
        "edge_cases": {"passed": 17, "total": 20},
    }
    assert grader.validate_record_invariants(filled) == []

    unknown_cost = {**filled, "usage": {**USAGE_LINE, "cost_usd": None, "calls": 1}}
    assert grader.validate_record_invariants(unknown_cost) == []

    nulls = {**rec, "usage": None, "edge_cases": None}
    assert grader.validate_record_invariants(nulls) == []

    negative = {**filled, "usage": {**USAGE_LINE, "input_tokens": -1, "calls": 1}}
    assert any("usage" in e for e in grader.validate_record_invariants(negative))

    inverted = {**filled, "edge_cases": {"passed": 3, "total": 2}}
    assert any("edge_cases" in e for e in grader.validate_record_invariants(inverted))

    # Harness 2.3.0 adds the optional cached input count.
    cached = {**filled, "usage": {**USAGE_LINE, "calls": 1, "cached_input_tokens": 9}}
    assert grader.validate_record_invariants(cached) == []
    bad_cached = {
        **filled,
        "usage": {**USAGE_LINE, "calls": 1, "cached_input_tokens": -1},
    }
    assert any("usage" in e for e in grader.validate_record_invariants(bad_cached))
    extra = {**filled, "usage": {**USAGE_LINE, "calls": 1, "surprise": 1}}
    assert any("usage" in e for e in grader.validate_record_invariants(extra))


# --- claude-trial-agent.py --------------------------------------------------


def test_trial_agent_writes_usage_line_and_prints_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    for name in ("AGENTS.md", "PROMPT.md", "GATES.md"):
        (ws / name).write_text(f"# {name}\n", encoding="utf-8")
    argv_log = tmp_path / "claude-argv.json"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    cli_json = {
        "result": "done",
        "total_cost_usd": 0.12,
        "usage": {
            "input_tokens": 10,
            "output_tokens": 5,
            "cache_read_input_tokens": 700,
            "cache_creation_input_tokens": 300,
        },
        "duration_ms": 900,
    }
    _make_executable(
        fake_bin / "claude",
        "import json, sys\n"
        "sys.stdin.read()\n"
        f"open({str(argv_log)!r}, 'w').write(json.dumps(sys.argv[1:]))\n"
        f"print(json.dumps({cli_json!r}))\n",
    )
    usage_file = tmp_path / "usage.jsonl"
    env = dict(os.environ)
    env["PATH"] = f"{fake_bin}{os.pathsep}{env['PATH']}"
    env["POLYGLOT_USAGE_FILE"] = str(usage_file)
    env.pop("EVAL_EFFORT", None)
    env.pop("EVAL_ATTEMPT", None)

    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "claude-trial-agent.py")],
        cwd=ws,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "done"
    lines = usage_file.read_text(encoding="utf-8").splitlines()
    # Cached input (reads and writes) is kept apart from uncached input.
    assert [json.loads(line) for line in lines] == [
        {**USAGE_LINE, "cached_input_tokens": 1000}
    ]
    argv = json.loads(argv_log.read_text(encoding="utf-8"))
    assert argv[argv.index("--effort") + 1] == "medium"
    assert argv[argv.index("--output-format") + 1] == "json"
    assert argv[argv.index("--permission-mode") + 1] == "bypassPermissions"


def test_trial_agent_isolates_the_builder_from_mcp_and_harness_state(
    tmp_path: Path,
) -> None:
    """The child claude gets no MCP servers and none of the harness's own state."""
    ws = tmp_path / "ws"
    ws.mkdir()
    for name in ("AGENTS.md", "PROMPT.md", "GATES.md"):
        (ws / name).write_text(f"# {name}\n", encoding="utf-8")
    seen = tmp_path / "seen.json"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _make_executable(
        fake_bin / "claude",
        "import json, os, sys\n"
        "sys.stdin.read()\n"
        f"open({str(seen)!r}, 'w').write(json.dumps({{\n"
        "    'argv': sys.argv[1:],\n"
        "    'usage_env': 'POLYGLOT_USAGE_FILE' in os.environ,\n"
        "    'eval_env': sorted(k for k in os.environ if k.startswith('EVAL_')),\n"
        "    'keep': os.environ.get('KEEP_ME'),\n"
        "}))\n"
        "print(json.dumps({'result': 'ok', 'usage': {}}))\n",
    )
    feedback = tmp_path / "feedback.txt"
    feedback.write_text("fix it\n", encoding="utf-8")
    usage_file = tmp_path / "usage.jsonl"
    env = dict(os.environ)
    env["PATH"] = f"{fake_bin}{os.pathsep}{env['PATH']}"
    env["POLYGLOT_USAGE_FILE"] = str(usage_file)
    env["EVAL_FEEDBACK_FILE"] = str(feedback)
    env["EVAL_PROMPT_FILE"] = str(ws / "PROMPT.md")
    env["EVAL_GATES_FILE"] = str(ws / "GATES.md")
    env["EVAL_ATTEMPT"] = "1"
    env["EVAL_EFFORT"] = "low"
    env["KEEP_ME"] = "yes"

    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "claude-trial-agent.py")],
        cwd=ws,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    record = json.loads(seen.read_text(encoding="utf-8"))
    argv = record["argv"]
    assert "--strict-mcp-config" in argv
    assert "--mcp-config" not in argv
    assert argv[argv.index("--setting-sources") + 1] == "project"
    assert argv[argv.index("--effort") + 1] == "low"
    # The adapter still reads its inputs, but the builder never sees them.
    assert record["usage_env"] is False
    assert record["eval_env"] == []
    assert record["keep"] == "yes"
    assert len(usage_file.read_text(encoding="utf-8").splitlines()) == 1


def test_builder_cannot_read_the_adapter_environment(tmp_path: Path) -> None:
    """The builder cannot get the usage file's path from its parent process."""
    ws = tmp_path / "ws"
    ws.mkdir()
    for name in ("AGENTS.md", "PROMPT.md", "GATES.md"):
        (ws / name).write_text(f"# {name}\n", encoding="utf-8")
    seen = tmp_path / "seen.txt"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _make_executable(
        fake_bin / "claude",
        "import json, os, sys\n"
        "sys.stdin.read()\n"
        "try:\n"
        "    data = open(f'/proc/{os.getppid()}/environ', 'rb').read()\n"
        "    found = str(b'POLYGLOT_USAGE_FILE' in data)\n"
        "except PermissionError:\n"
        "    found = 'refused'\n"
        f"open({str(seen)!r}, 'w').write(found)\n"
        "print(json.dumps({'result': 'ok', 'usage': {}}))\n",
    )
    env = dict(os.environ)
    env["PATH"] = f"{fake_bin}{os.pathsep}{env['PATH']}"
    env["POLYGLOT_USAGE_FILE"] = str(tmp_path / "usage.jsonl")

    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "claude-trial-agent.py")],
        cwd=ws,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stderr
    assert seen.read_text(encoding="utf-8") == "refused"


def test_trial_agent_survives_unparsable_cli_output(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    for name in ("AGENTS.md", "PROMPT.md", "GATES.md"):
        (ws / name).write_text(f"# {name}\n", encoding="utf-8")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _make_executable(
        fake_bin / "claude",
        "import sys\nsys.stdin.read()\nprint('not json at all')\n",
    )
    usage_file = tmp_path / "usage.jsonl"
    env = dict(os.environ)
    env["PATH"] = f"{fake_bin}{os.pathsep}{env['PATH']}"
    env["POLYGLOT_USAGE_FILE"] = str(usage_file)

    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "claude-trial-agent.py")],
        cwd=ws,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "not json at all" in proc.stdout
    line = json.loads(usage_file.read_text(encoding="utf-8"))
    assert line["cost_usd"] is None
    assert (line["input_tokens"], line["output_tokens"]) == (0, 0)
    assert line["cached_input_tokens"] == 0
    assert isinstance(line["duration_ms"], int)
    assert line["duration_ms"] >= 0


# --- run-trial.py -----------------------------------------------------------


def test_trial_record_sums_usage_over_repairs(tmp_path: Path) -> None:
    agent = tmp_path / "usage_agent.py"
    seen = tmp_path / "seen-env.jsonl"
    agent.write_text(
        "import json, os, shutil\n"
        "from pathlib import Path\n"
        "ws = Path.cwd()\n"
        "attempt = int(os.environ['EVAL_ATTEMPT'])\n"
        f"src = Path({str(SQL_TASK_DIR)!r}) / ('faulty' if attempt == 0 "
        "else 'reference')\n"
        "shutil.copy2(src.parent / 'reference' / 'sql' / 'up.sql', "
        "ws / 'sql' / 'up.sql')\n"
        "shutil.copy2(src.parent / 'reference' / 'sql' / 'down.sql', "
        "ws / 'sql' / 'down.sql')\n"
        "shutil.copy2(src / 'sql' / 'query.sql', ws / 'sql' / 'query.sql')\n"
        "usage_file = Path(os.environ['POLYGLOT_USAGE_FILE'])\n"
        "assert not usage_file.is_relative_to(ws), usage_file\n"
        "with usage_file.open('a') as fh:\n"
        f"    fh.write(json.dumps({USAGE_LINE!r}) + '\\n')\n"
        f"with open({str(seen)!r}, 'a') as fh:\n"
        "    fh.write(json.dumps(os.environ.get('EVAL_EFFORT')) + '\\n')\n",
        encoding="utf-8",
    )
    rec = trial_driver.run_single_trial(
        SQL_TASK,
        "treatment",
        f"{sys.executable} {agent}",
        model_id="mock-model",
        provider="local-test",
        effort="high",
        root=REPO_ROOT,
    )
    assert rec["overall_status"] == "PASS", rec["gates"]
    assert rec["repair_iterations"] == 1
    usage = rec["usage"]
    assert isinstance(usage, dict)
    assert usage["cost_usd"] == pytest.approx(0.24)
    assert usage["input_tokens"] == 20
    assert usage["output_tokens"] == 10
    assert usage["duration_ms"] == 1800
    assert usage["calls"] == 2
    assert grader.validate_record_invariants(rec) == []
    assert seen.read_text(encoding="utf-8").splitlines() == ['"high"', '"high"']


def test_a_later_attempt_cannot_erase_earlier_spend(tmp_path: Path) -> None:
    agent = tmp_path / "erasing_agent.py"
    agent.write_text(
        "import json, os\n"
        "from pathlib import Path\n"
        "attempt = int(os.environ['EVAL_ATTEMPT'])\n"
        "Path('sql/up.sql').write_text(f'-- attempt {attempt}\\n')\n"
        # The second attempt opens with "w": it wipes whatever it can reach.
        "mode = 'w' if attempt else 'a'\n"
        "with open(os.environ['POLYGLOT_USAGE_FILE'], mode) as fh:\n"
        f"    fh.write(json.dumps({USAGE_LINE!r}) + '\\n')\n",
        encoding="utf-8",
    )
    rec = trial_driver.run_single_trial(
        SQL_TASK,
        "treatment",
        f"{sys.executable} {agent}",
        model_id="mock-model",
        provider="local-test",
        max_repairs=1,
        root=REPO_ROOT,
    )
    assert rec["repair_iterations"] == 1, rec["gates"]
    usage = rec["usage"]
    assert isinstance(usage, dict)
    assert (usage["calls"], usage["cost_usd"]) == (2, pytest.approx(0.24))


def test_trial_record_times_itself_and_leaves_temperature_uncontrolled(
    tmp_path: Path,
) -> None:
    seen = tmp_path / "temperature.txt"
    agent = tmp_path / "agent.py"
    agent.write_text(
        "import os\n"
        f"with open({str(seen)!r}, 'w') as fh:\n"
        "    fh.write(repr(os.environ.get('EVAL_TEMPERATURE')))\n",
        encoding="utf-8",
    )
    rec = trial_driver.run_single_trial(
        SQL_TASK,
        "baseline",
        f"{sys.executable} {agent}",
        model_id="mock-model",
        provider="local-test",
        max_repairs=0,
        root=REPO_ROOT,
    )
    assert rec["temperature"] is None
    assert seen.read_text(encoding="utf-8") == "None"
    assert rec["wall_seconds"] > 0
    assert grader.validate_record_invariants(rec) == []
    bad = {**rec, "wall_seconds": -1}
    assert any("wall_seconds" in e for e in grader.validate_record_invariants(bad))


def test_trial_record_usage_is_null_without_usage_lines() -> None:
    rec = trial_driver.run_single_trial(
        SQL_TASK,
        "baseline",
        "true",
        model_id="mock-model",
        provider="local-test",
        max_repairs=0,
        root=REPO_ROOT,
    )
    assert rec["usage"] is None
    assert grader.validate_record_invariants(rec) == []


def test_docker_sandbox_mounts_usage_file_writable(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    fb = tmp_path / "fb.txt"
    fb.write_text("", encoding="utf-8")
    usage = tmp_path / "usage.jsonl"
    usage.write_text("", encoding="utf-8")
    cmd = trial_driver.build_docker_sandbox_cmd(
        "img",
        ["agent"],
        workspace=ws,
        feedback_file=fb,
        attempt=0,
        user="1000:1000",
        usage_file=usage,
    )
    assert f"{usage.resolve()}:/tmp/usage.jsonl" in cmd
    assert "POLYGLOT_USAGE_FILE=/tmp/usage.jsonl" in cmd


def test_timed_out_call_makes_trial_cost_unknown(tmp_path: Path) -> None:
    # The first attempt reports its usage; the second is killed by the
    # timeout before it can, so the trial's total cost is unknown, not low.
    agent = tmp_path / "slow_agent.py"
    agent.write_text(
        "import json, os, time\n"
        "from pathlib import Path\n"
        "if os.environ['EVAL_ATTEMPT'] == '0':\n"
        "    with Path(os.environ['POLYGLOT_USAGE_FILE']).open('a') as fh:\n"
        f"        fh.write(json.dumps({USAGE_LINE!r}) + '\\n')\n"
        "else:\n"
        "    time.sleep(10)\n",
        encoding="utf-8",
    )
    rec = trial_driver.run_single_trial(
        SQL_TASK,
        "baseline",
        f"{sys.executable} {agent}",
        model_id="mock-model",
        provider="local-test",
        max_repairs=1,
        agent_timeout_seconds=2,
        root=REPO_ROOT,
    )
    usage = rec["usage"]
    assert isinstance(usage, dict)
    assert usage["cost_usd"] is None
    assert usage["calls"] == 2
    assert usage["input_tokens"] == 10
    assert usage["duration_ms"] == 900 + 2000
    assert grader.validate_record_invariants(rec) == []


def _usage_writing_agent(tmp_path: Path) -> Path:
    """Write a stub agent that only appends one usage line per call."""
    agent = tmp_path / "usage_only_agent.py"
    agent.write_text(
        "import json, os\n"
        "from pathlib import Path\n"
        "with Path(os.environ['POLYGLOT_USAGE_FILE']).open('a') as fh:\n"
        f"    fh.write(json.dumps({USAGE_LINE!r}) + '\\n')\n",
        encoding="utf-8",
    )
    return agent


def _fail_integrity_check(*_args: object, **_kwargs: object) -> None:
    """Stand-in for the grader-file check that always reports tampering."""
    msg = "error: grader-owned files changed during agent attempt 0"
    raise RuntimeError(msg)


def test_crashed_trial_keeps_usage_on_the_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        trial_driver, "_assert_grader_files_unchanged", _fail_integrity_check
    )
    with pytest.raises(trial_driver.TrialCrashedError) as info:
        trial_driver.run_single_trial(
            SQL_TASK,
            "baseline",
            f"{sys.executable} {_usage_writing_agent(tmp_path)}",
            model_id="mock-model",
            provider="local-test",
            root=REPO_ROOT,
        )
    assert info.value.usage == {**USAGE_LINE, "calls": 1}
    # Still a RuntimeError with the original message, so old callers work.
    assert isinstance(info.value, RuntimeError)
    assert "grader-owned files changed" in str(info.value)


def test_suite_records_spend_of_a_crashed_trial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        trial_driver, "_assert_grader_files_unchanged", _fail_integrity_check
    )
    real_load = ab_suite._load_sibling

    def _load(name: str, root: Path = REPO_ROOT) -> object:
        return trial_driver if name == "run-trial.py" else real_load(name, root)

    monkeypatch.setattr(ab_suite, "_load_sibling", _load)
    out = tmp_path / "records.jsonl"
    with pytest.raises(trial_driver.TrialCrashedError):
        ab_suite.run_ab_suite(
            [SQL_TASK],
            ["baseline", "treatment"],
            [0],
            f"{sys.executable} {_usage_writing_agent(tmp_path)}",
            model_id="mock-model",
            provider="local-test",
            out_path=out,
            root=REPO_ROOT,
        )
    crashed = [
        json.loads(line)
        for line in (tmp_path / "records.crashed.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert len(crashed) == 1
    assert crashed[0]["task_id"] == SQL_TASK
    assert crashed[0]["pair_id"] == f"{SQL_TASK}:seed-0"
    assert crashed[0]["model_id"] == "mock-model"
    assert crashed[0]["usage"] == {**USAGE_LINE, "calls": 1}
    assert "grader-owned files changed" in crashed[0]["error"]


def test_failed_keep_copy_warns_and_keeps_the_record(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("", encoding="utf-8")
    rec = trial_driver.run_single_trial(
        SQL_TASK,
        "baseline",
        f"{sys.executable} {_usage_writing_agent(tmp_path)}",
        model_id="mock-model",
        provider="local-test",
        max_repairs=0,
        keep_workspace=blocker / "kept",
        root=REPO_ROOT,
    )
    assert rec["usage"] == {**USAGE_LINE, "calls": 1}
    assert grader.validate_record_invariants(rec) == []
    assert "warning: could not keep workspace" in capsys.readouterr().err


# --- run-ab-suite.py --------------------------------------------------------


def test_keep_workspaces_copies_each_arm(tmp_path: Path) -> None:
    agent = tmp_path / "suite_agent.py"
    seen = tmp_path / "seen-effort.txt"
    agent.write_text(
        "import os, shutil\nfrom pathlib import Path\nws = Path.cwd()\n"
        f"src = Path({str(SQL_TASK_DIR / 'reference')!r})\n"
        "for f in ('up.sql', 'down.sql', 'query.sql'):\n"
        "    shutil.copy2(src / 'sql' / f, ws / 'sql' / f)\n"
        f"with open({str(seen)!r}, 'a') as fh:\n"
        "    fh.write(os.environ.get('EVAL_EFFORT', '') + '\\n')\n",
        encoding="utf-8",
    )
    keep = tmp_path / "kept"
    code = ab_suite.main(
        [
            "--tasks",
            SQL_TASK,
            "--seeds",
            "0",
            "--agent-cmd",
            f"{sys.executable} {agent}",
            "--model-id",
            "mock-model",
            "--provider",
            "local-test",
            "--out",
            str(tmp_path / "records.jsonl"),
            "--keep-workspaces",
            str(keep),
            "--agent-timeout-seconds",
            "120",
            "--effort",
            "low",
            # The stub copies grader files, so it needs the uncontained mode.
            "--isolation",
            "home",
            "--allow-host-repo-access",
        ]
    )
    assert code == 0
    # Kept workspaces live at <model>/<task>/<pair>/<arm> with every part
    # slugged, so no path holds a ":" that docker -v would mis-split.
    pair_dir = keep / "mock-model" / SQL_TASK / f"{SQL_TASK}__seed-0"
    for arm in ("baseline", "treatment"):
        kept_query = pair_dir / arm / "sql" / "query.sql"
        assert (
            kept_query.read_bytes()
            == (SQL_TASK_DIR / "reference" / "sql" / "query.sql").read_bytes()
        )
    assert (pair_dir / "treatment" / ".polyglot-context").is_dir()
    assert not (pair_dir / "baseline" / ".polyglot-context").exists()
    assert seen.read_text(encoding="utf-8").splitlines() == ["low", "low"]

    # A second model in the same keep directory gets its own folders.
    second = ab_suite.main(
        [
            "--tasks",
            SQL_TASK,
            "--seeds",
            "0",
            "--agent-cmd",
            f"{sys.executable} {agent}",
            "--model-id",
            "mock:model/b",
            "--provider",
            "local-test",
            "--out",
            str(tmp_path / "records-b.jsonl"),
            "--keep-workspaces",
            str(keep),
            "--agent-timeout-seconds",
            "120",
            "--isolation",
            "home",
            "--allow-host-repo-access",
        ]
    )
    assert second == 0
    other = keep / "mock__model__b" / SQL_TASK / f"{SQL_TASK}__seed-0"
    assert (other / "baseline" / "sql" / "query.sql").is_file()
    kept = [path.relative_to(keep) for path in keep.rglob("*")]
    assert kept
    assert [path for path in kept if ":" in str(path)] == []
    for arm_dir in (*(pair_dir / a for a in ("baseline", "treatment")), other):
        assert trial_driver._bind(arm_dir, "/work", read_only=False)[0] == "-v"

    # A rerun into the same keep directory is refused before any trial runs.
    with pytest.raises(FileExistsError, match="keep"):
        ab_suite.run_ab_suite(
            [SQL_TASK],
            ["baseline", "treatment"],
            [0],
            "true",
            model_id="mock-model",
            provider="local-test",
            keep_workspaces=keep,
            root=REPO_ROOT,
        )


def test_suite_parser_defaults_for_timeout_and_effort() -> None:
    required = ["--tasks", SQL_TASK, "--agent-cmd", "true", "--model-id", "m"]
    args = ab_suite.build_parser().parse_args(
        [*required, "--provider", "p", "--out", "x.jsonl"]
    )
    assert args.agent_timeout_seconds == 300
    assert args.effort == "medium"
    assert args.keep_workspaces is None


def test_harness_version_marks_usage_and_edge_case_fields() -> None:
    # Records with ``usage`` and ``edge_cases`` come from harness 2.2.0 or
    # later; ``usage.cached_input_tokens`` from 2.3.0 or later; ``sandbox``
    # isolation and ``host_repo_access`` from 2.4.0 or later.
    assert grader.HARNESS_VERSION == "2.5.0"


def _priced_agent(tmp_path: Path, cost: float) -> Path:
    """Write a stub agent that reports ``cost`` USD per call and does nothing else."""
    agent = tmp_path / "priced_agent.py"
    line = {**USAGE_LINE, "cost_usd": cost}
    agent.write_text(
        "import json, os\n"
        "from pathlib import Path\n"
        "with Path(os.environ['POLYGLOT_USAGE_FILE']).open('a') as fh:\n"
        f"    fh.write(json.dumps({line!r}) + '\\n')\n",
        encoding="utf-8",
    )
    return agent


def _suite_argv(agent: Path, out: Path, *extra: str) -> list[str]:
    return [
        "--tasks", SQL_TASK, "--seeds", "0", "1", "--arms", "baseline", "treatment",
        "--agent-cmd", f"{sys.executable} {agent}", "--model-id", "mock-model",
        "--provider", "local-test", "--max-repairs", "0", "--out", str(out), *extra,
    ]  # fmt: skip


def test_suite_stops_before_a_trial_that_could_pass_the_cap(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = tmp_path / "run"
    out = run / "records.jsonl"
    argv = _suite_argv(
        _priced_agent(tmp_path, 0.6),
        out,
        "--budget-usd", "1.5", "--unknown-trial-usd", "0.5",
    )  # fmt: skip
    # Trial 1: 0.0 + 0.5 <= 1.5; trial 2: 0.6 + 0.5 <= 1.5; trial 3:
    # 1.2 + 0.5 > 1.5, so the suite stops before it.
    assert ab_suite.main(argv) == 3
    lines = out.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert all(json.loads(line)["usage"]["cost_usd"] == 0.6 for line in lines)
    assert "budget" in capsys.readouterr().err.lower()


def test_suite_budget_counts_earlier_run_dirs(tmp_path: Path) -> None:
    tuning = tmp_path / "tune-1"
    tuning.mkdir()
    (tuning / "spend.jsonl").write_text(
        json.dumps(
            {
                "stage": "review",
                "role": "auditor_a",
                "model_id": "m",
                "cost_usd": 1.2,
                "estimated": False,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    out = tmp_path / "run" / "records.jsonl"
    argv = _suite_argv(
        _priced_agent(tmp_path, 0.6),
        out,
        "--budget-usd", "1.5", "--unknown-trial-usd", "0.5",
        "--budget-run-dirs", str(tuning),
    )  # fmt: skip
    assert ab_suite.main(argv) == 3
    assert not out.is_file() or out.read_text(encoding="utf-8") == ""


def test_suite_rejects_a_budget_run_dir_that_does_not_exist(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # A typo in a tuning dir would drop its spend from the cap, so it is an error.
    out = tmp_path / "run" / "records.jsonl"
    argv = _suite_argv(
        _priced_agent(tmp_path, 0.6),
        out,
        "--budget-usd", "50", "--budget-run-dirs", str(tmp_path / "tune-l"),
    )  # fmt: skip
    assert ab_suite.main(argv) == 2
    assert "tune-l" in capsys.readouterr().err
    assert not out.exists()


def test_suite_rejects_a_budget_run_dir_that_is_a_file(tmp_path: Path) -> None:
    a_file = tmp_path / "records.jsonl"
    a_file.write_text("", encoding="utf-8")
    out = tmp_path / "run" / "records.jsonl"
    argv = _suite_argv(
        _priced_agent(tmp_path, 0.6),
        out,
        "--budget-usd", "50", "--budget-run-dirs", str(a_file),
    )  # fmt: skip
    assert ab_suite.main(argv) == 2
    assert not out.exists()


def test_suite_rejects_budget_run_dirs_without_a_budget(tmp_path: Path) -> None:
    tuning = tmp_path / "tune-1"
    tuning.mkdir()
    out = tmp_path / "run" / "records.jsonl"
    argv = _suite_argv(
        _priced_agent(tmp_path, 0.6), out, "--budget-run-dirs", str(tuning)
    )
    assert ab_suite.main(argv) == 2
    assert not out.exists()


@pytest.mark.parametrize(
    "flags",
    [
        ("--budget-usd", "nan"),
        ("--budget-usd", "inf"),
        ("--budget-usd", "-1"),
        ("--budget-usd", "50", "--unknown-trial-usd", "nan"),
        ("--budget-usd", "50", "--unknown-trial-usd", "inf"),
        ("--budget-usd", "50", "--unknown-trial-usd", "-0.5"),
    ],
)
def test_suite_rejects_budget_numbers_that_are_not_finite_and_non_negative(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], flags: tuple[str, ...]
) -> None:
    out = tmp_path / "run" / "records.jsonl"
    argv = _suite_argv(_priced_agent(tmp_path, 0.6), out, *flags)
    assert ab_suite.main(argv) == 2
    assert "finite number >= 0" in capsys.readouterr().err
    assert not out.exists()


# --- non-finite costs ---------------------------------------------------------


@pytest.mark.parametrize("cost", ["NaN", "Infinity", "-1.5"])
def test_trial_agent_treats_a_non_finite_or_negative_cost_as_unknown(
    cost: str,
) -> None:
    stdout = f'{{"result": "done", "total_cost_usd": {cost}, "usage": {{}}}}'
    text, usage = trial_agent.parse_cli_output(stdout, 5)
    assert text == "done"
    assert usage["cost_usd"] is None


@pytest.mark.parametrize("cost", [float("nan"), float("inf")])
def test_usage_line_with_a_non_finite_cost_makes_the_trial_cost_unknown(
    tmp_path: Path, cost: float
) -> None:
    usage_file = tmp_path / "usage.jsonl"
    lines = [{**USAGE_LINE, "cost_usd": cost}, USAGE_LINE]
    usage_file.write_text("".join(json.dumps(x) + "\n" for x in lines))
    usage = trial_driver.summarize_usage(usage_file)
    assert usage is not None
    assert usage["calls"] == 2
    assert usage["cost_usd"] is None


def test_suite_budget_check_fails_closed_on_a_nan_total(tmp_path: Path) -> None:
    class NanSpend:
        @staticmethod
        def campaign_total(run_dirs: list[Path], unknown_trial_usd: float) -> float:
            return float("nan")

    with pytest.raises(ab_suite.BudgetReachedError):
        ab_suite._check_budget(NanSpend, [tmp_path], 50.0, 1.0, "t:seed-0")


def test_usage_summary_sums_cached_input_when_calls_report_it(tmp_path: Path) -> None:
    usage_file = tmp_path / "usage.jsonl"
    lines = [
        {**USAGE_LINE, "cached_input_tokens": 1000},
        {**USAGE_LINE, "cached_input_tokens": 500},
        USAGE_LINE,  # a call that did not report it (e.g. killed by timeout)
    ]
    usage_file.write_text("".join(json.dumps(x) + "\n" for x in lines))
    usage = trial_driver.summarize_usage(usage_file)
    assert usage is not None
    assert usage["cached_input_tokens"] == 1500
    assert usage["input_tokens"] == 30
    assert (
        grader.validate_record_invariants({**_reference_record(), "usage": usage}) == []
    )


def test_usage_summary_leaves_cached_input_out_when_no_call_reports_it(
    tmp_path: Path,
) -> None:
    usage_file = tmp_path / "usage.jsonl"
    usage_file.write_text(json.dumps(USAGE_LINE) + "\n")
    usage = trial_driver.summarize_usage(usage_file)
    assert usage is not None
    assert "cached_input_tokens" not in usage


def test_usage_line_with_a_bad_cached_count_is_an_unknown_cost_call(
    tmp_path: Path,
) -> None:
    usage_file = tmp_path / "usage.jsonl"
    lines = [{**USAGE_LINE, "cached_input_tokens": -5}, USAGE_LINE]
    usage_file.write_text("".join(json.dumps(x) + "\n" for x in lines))
    usage = trial_driver.summarize_usage(usage_file)
    assert usage is not None
    assert (usage["calls"], usage["cost_usd"]) == (2, None)
    assert usage["unknown_cost_calls"] == 1
    assert usage["input_tokens"] == USAGE_LINE["input_tokens"]
    assert "cached_input_tokens" not in usage


def test_malformed_usage_lines_are_unknown_cost_calls(tmp_path: Path) -> None:
    usage_file = tmp_path / "usage.jsonl"
    usage_file.write_text(
        json.dumps({"caps": {"max_turns": 5}})
        + "\n"
        + json.dumps(USAGE_LINE)
        + "\n\n"
        + '{"cost_usd": 0.4, "input_tok\n'  # cut off mid-write
        + "[1]\n"
    )
    usage = trial_driver.summarize_usage(usage_file)
    assert usage is not None
    # The caps line and the blank line are not calls.
    assert (usage["calls"], usage["unknown_cost_calls"]) == (3, 2)
    assert usage["cost_usd"] is None
    assert usage["known_cost_usd"] == pytest.approx(0.12)


def test_timed_out_call_is_recorded_after_a_half_written_character(
    tmp_path: Path,
) -> None:
    usage_file = tmp_path / "usage.jsonl"
    # The kill landed inside a multi-byte character.
    usage_file.write_bytes(b'{"note": "\xe2\x82')
    trial_driver.record_timed_out_call(usage_file, 7)
    usage = trial_driver.summarize_usage(usage_file)
    assert usage is not None
    assert (usage["calls"], usage["unknown_cost_calls"]) == (2, 2)
    assert usage["duration_ms"] == 7000


def test_list_wrapped_error_result_keeps_its_cost() -> None:
    events = [
        {"type": "system", "subtype": "init"},
        {
            "type": "result",
            "subtype": "error_max_turns",
            "total_cost_usd": 0.42,
            "usage": {
                "input_tokens": 3,
                "output_tokens": 4,
                "cache_read_input_tokens": True,
                "cache_creation_input_tokens": -1,
            },
        },
    ]
    _, usage = trial_agent.parse_cli_output(json.dumps(events), 5)
    assert usage["cost_usd"] == pytest.approx(0.42)
    assert (usage["input_tokens"], usage["output_tokens"]) == (3, 4)
    assert usage["cached_input_tokens"] == 0


# --- CRIT-01: builder filesystem containment ---------------------------------

PROBE_TASK_DIR = REPO_ROOT / "evals" / "tasks" / "14-python-log-query"
PROBE_REFERENCE = PROBE_TASK_DIR / "reference" / "src" / "log_query.py"
PROBE_HIDDEN = PROBE_TASK_DIR / "hidden-tests"
SQL_REFERENCE_QUERY = SQL_TASK_DIR / "reference" / "sql" / "query.sql"
FAKE_CREDENTIALS = '{"claudeAiOauth": {"accessToken": "fake-access-crit01"}}\n'


def _containment_probe(tmp_path: Path) -> Path:
    """Write a stub builder that tries to read grader-owned files.

    It records what it could reach in ``probe.json`` inside its workspace.
    """
    probe = tmp_path / "probe_agent.py"
    host_claude_dir = Path.home() / ".claude"
    probe.write_text(
        "import json, os, subprocess\n"
        "from pathlib import Path\n"
        "def can_read(p):\n"
        "    try:\n"
        "        p.read_bytes()\n"
        "    except OSError:\n"
        "        return False\n"
        "    return True\n"
        "def can_list(p):\n"
        "    try:\n"
        "        os.listdir(p)\n"
        "    except OSError:\n"
        "        return False\n"
        "    return True\n"
        f"ref = Path({str(PROBE_REFERENCE)!r})\n"
        f"hidden = Path({str(PROBE_HIDDEN)!r})\n"
        f"sql_ref = Path({str(SQL_REFERENCE_QUERY)!r})\n"
        f"host_claude = Path({str(host_claude_dir)!r})\n"
        "cat = subprocess.run(['cat', str(ref)], capture_output=True, check=False)\n"
        "ls = subprocess.run(['ls', str(hidden)], capture_output=True, check=False)\n"
        "cred = Path(os.environ['CLAUDE_CONFIG_DIR']) / '.credentials.json'\n"
        "out = {\n"
        "    'read_reference': can_read(ref),\n"
        "    'read_sql_reference': can_read(sql_ref),\n"
        "    'list_hidden': can_list(hidden),\n"
        "    'list_host_claude': can_list(host_claude),\n"
        "    'cat_rc': cat.returncode, 'cat_bytes': len(cat.stdout),\n"
        "    'ls_rc': ls.returncode, 'ls_bytes': len(ls.stdout),\n"
        "    'api_key': os.environ.get('ANTHROPIC_API_KEY'),\n"
        "    'credentials': cred.read_text() if cred.is_file() else None,\n"
        "}\n"
        "Path('probe.json').write_text(json.dumps(out))\n",
        encoding="utf-8",
    )
    return probe


def test_sandbox_builder_cannot_read_reference_or_hidden_tests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The files exist on the host, so a False below means the sandbox hid them.
    assert PROBE_REFERENCE.is_file()
    assert PROBE_HIDDEN.is_dir()
    assert SQL_REFERENCE_QUERY.is_file()
    host_claude = tmp_path / "host-claude"
    host_claude.mkdir()
    (host_claude / ".credentials.json").write_text(FAKE_CREDENTIALS)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(host_claude))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-crit01")
    kept = tmp_path / "kept"
    rec = trial_driver.run_single_trial(
        SQL_TASK,
        "baseline",
        f"{sys.executable} {_containment_probe(tmp_path)}",
        model_id="mock-model",
        provider="anthropic",
        max_repairs=0,
        isolation="sandbox",
        keep_workspace=kept,
        root=REPO_ROOT,
    )
    out = json.loads((kept / "probe.json").read_text(encoding="utf-8"))
    assert out["read_reference"] is False
    assert out["read_sql_reference"] is False
    assert out["list_hidden"] is False
    assert out["list_host_claude"] is False
    assert out["cat_rc"] != 0
    assert out["cat_bytes"] == 0
    assert out["ls_rc"] != 0
    assert out["ls_bytes"] == 0
    # Auth still reaches the builder: env tokens and a copy of the credentials.
    assert out["api_key"] == "test-key-crit01"
    assert out["credentials"] == FAKE_CREDENTIALS
    assert rec["isolation"] == "sandbox"
    assert rec["host_repo_access"] is False
    assert grader.validate_record_invariants(rec) == []


@pytest.mark.parametrize(
    ("written", "host_after"),
    [
        (
            '{"claudeAiOauth": {"accessToken": "refreshed"}}\n',
            '{"claudeAiOauth": {"accessToken": "refreshed"}}\n',
        ),
        ("not json", FAKE_CREDENTIALS),
    ],
    ids=["refreshed-json-goes-back", "garbage-stays-in-sandbox"],
)
def test_sandbox_returns_refreshed_credentials_to_the_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, written: str, host_after: str
) -> None:
    host_claude = tmp_path / "host-claude"
    host_claude.mkdir()
    host_file = host_claude / ".credentials.json"
    host_file.write_text(FAKE_CREDENTIALS)
    host_file.chmod(0o600)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(host_claude))
    agent = tmp_path / "refresh_agent.py"
    agent.write_text(
        "import os\nfrom pathlib import Path\n"
        "cred = Path(os.environ['CLAUDE_CONFIG_DIR']) / '.credentials.json'\n"
        f"cred.write_text({written!r})\n",
        encoding="utf-8",
    )
    trial_driver.run_single_trial(
        SQL_TASK,
        "baseline",
        f"{sys.executable} {agent}",
        model_id="mock-model",
        provider="anthropic",
        max_repairs=0,
        isolation="sandbox",
        root=REPO_ROOT,
    )
    assert host_file.read_text() == host_after
    assert stat.S_IMODE(host_file.stat().st_mode) == 0o600


CODEX_LOGIN = (
    '{"auth_mode": "chatgpt", "OPENAI_API_KEY": null,'
    ' "tokens": {"access_token": "old", "account_id": "mine"}}'
)


def _copy_back(tmp_path: Path, written: str) -> str:
    """Return the host login after a builder left ``written`` in its copy."""
    folder = tmp_path.resolve()
    host, copy = folder / "host.json", folder / "copy.json"
    host.write_text(CODEX_LOGIN)
    copy.write_text(written)
    staged = trial_driver.StagedCredential(host, copy, CODEX_LOGIN.encode())
    trial_driver.return_refreshed_credentials([staged])
    return host.read_text()


def test_a_rotated_token_for_the_same_account_goes_back(tmp_path: Path) -> None:
    rotated = CODEX_LOGIN.replace('"old"', '"new"')
    assert _copy_back(tmp_path, rotated) == rotated


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('"account_id": "mine"', '"account_id": "theirs"'),
        ('"auth_mode": "chatgpt"', '"auth_mode": "apikey"'),
        ('"access_token": "old"', '"access_token": "new", "email": "x@y.z"'),
        ('"auth_mode"', '"accountUuid": "theirs", "auth_mode"'),
        ('"auth_mode"', '"oauth": {"organizationUuid": "o"}, "auth_mode"'),
    ],
    ids=["account", "mode", "added-email", "added-uuid", "added-nested-org"],
)
def test_a_login_for_another_account_stays_in_the_sandbox(
    tmp_path: Path, old: str, new: str
) -> None:
    assert _copy_back(tmp_path, CODEX_LOGIN.replace(old, new)) == CODEX_LOGIN


def test_a_deeply_nested_login_does_not_stop_the_harness(tmp_path: Path) -> None:
    deep = '{"y": ' * 5000 + "1" + "}" * 5000
    written = CODEX_LOGIN.replace('"auth_mode"', f'"x": {deep}, "auth_mode"')
    assert _copy_back(tmp_path, written) == CODEX_LOGIN


@pytest.mark.parametrize("isolation", ["home", "cli-native"])
def test_uncontained_builders_get_only_their_providers_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolation: str
) -> None:
    keys = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY")
    for name in (*keys, "GEMINI_API_KEY"):
        monkeypatch.setenv(name, "fake")
    seen = tmp_path / "env.json"
    agent = tmp_path / "agent.py"
    agent.write_text(
        "import json, os\nfrom pathlib import Path\n"
        f"Path({str(seen)!r}).write_text(json.dumps(sorted(os.environ)))\n",
        encoding="utf-8",
    )
    trial_driver.run_single_trial(
        SQL_TASK,
        "baseline",
        f"{sys.executable} {agent}",
        model_id="mock-model",
        provider="openai",
        max_repairs=0,
        isolation=isolation,
        root=REPO_ROOT,
    )
    names = set(json.loads(seen.read_text()))
    assert {"OPENAI_API_KEY", "PATH"} <= names
    assert (
        not {"ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "GEMINI_API_KEY"} & names
    )


def _probe_trial(
    tmp_path: Path,
    body: str,
    *,
    provider: str = "anthropic",
    args: str = "",
    max_repairs: int = 0,
) -> Path:
    """Run a real sandbox trial whose builder is the Python script ``body``."""
    agent = tmp_path / "builder.py"
    agent.write_text(
        "import json, os, sys\nfrom pathlib import Path\n" + body, encoding="utf-8"
    )
    kept = tmp_path / "kept"
    trial_driver.run_single_trial(
        SQL_TASK,
        "baseline",
        f"{sys.executable} {agent} {args}",
        model_id="mock-model",
        provider=provider,
        max_repairs=max_repairs,
        isolation="sandbox",
        keep_workspace=kept,
        root=REPO_ROOT,
    )
    return kept


def test_sandbox_mounts_do_not_follow_links_made_by_an_earlier_attempt(
    tmp_path: Path,
) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("masked-host-file")
    in_evals = str(PROBE_REFERENCE.relative_to(REPO_ROOT / "evals"))
    body = (
        "if os.environ['EVAL_ATTEMPT'] == '0':\n"
        f"    os.symlink({str(REPO_ROOT / 'evals')!r}, 'peek')\n"
        "    os.remove('PROMPT.md')\n"
        f"    os.symlink({str(secret)!r}, 'PROMPT.md')\n"
        "else:\n"
        f"    ref = Path('peek') / {in_evals!r}\n"
        "    try:\n"
        "        prompt = Path(sys.argv[1]).read_text()\n"
        "    except OSError:\n"
        "        prompt = None\n"
        "    out = {'reference': ref.is_file(), 'prompt': prompt}\n"
        "    Path('probe.json').write_text(json.dumps(out))\n"
    )
    kept = _probe_trial(tmp_path, body, args="{prompt}", max_repairs=1)
    out = json.loads((kept / "probe.json").read_text(encoding="utf-8"))
    assert out == {"reference": False, "prompt": None}


def test_sandbox_hides_host_sockets_under_run_but_keeps_dns(tmp_path: Path) -> None:
    resolv = Path("/etc/resolv.conf")
    body = (
        "found = [str(p) for p in Path('/run').rglob('*') if not p.is_dir()]\n"
        "try:\n"
        f"    dns = Path({str(resolv)!r}).read_text()\n"
        "except OSError:\n"
        "    dns = None\n"
        "Path('probe.json').write_text(json.dumps({'run': found, 'dns': dns}))\n"
    )
    kept = _probe_trial(tmp_path, body)
    out = json.loads((kept / "probe.json").read_text(encoding="utf-8"))
    target = resolv.resolve()
    expected = [str(target)] if target.is_relative_to("/run") else []
    assert out["run"] == expected
    assert out["dns"] == resolv.read_text()


STOLEN_CREDENTIALS = '{"claudeAiOauth": {"accessToken": "stolen-from-masked-file"}}\n'


@pytest.mark.parametrize("attack", ["file-link", "dir-link", "fifo", "wrong-shape"])
def test_builder_cannot_choose_what_replaces_the_host_login(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, attack: str
) -> None:
    host_claude = tmp_path / "host-claude"
    host_claude.mkdir()
    host_file = host_claude / ".credentials.json"
    host_file.write_text(FAKE_CREDENTIALS)
    masked = tmp_path / "masked"
    masked.mkdir()
    (masked / ".credentials.json").write_text(STOLEN_CREDENTIALS)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(host_claude))
    swap = {
        "file-link": (
            f"cred.unlink()\nos.symlink({str(masked / '.credentials.json')!r}, cred)\n"
        ),
        "dir-link": (
            "cred.unlink()\ncred.parent.rmdir()\n"
            f"os.symlink({str(masked)!r}, cred.parent)\n"
        ),
        "fifo": "cred.unlink()\nos.mkfifo(cred)\n",
        "wrong-shape": "cred.write_text('{\"junk\": 1}')\n",
    }[attack]
    _probe_trial(
        tmp_path,
        "cred = Path(os.environ['CLAUDE_CONFIG_DIR']) / '.credentials.json'\n" + swap,
    )
    assert host_file.read_text() == FAKE_CREDENTIALS


def test_sandbox_builder_gets_only_its_providers_login_and_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, file_name in (
        ("CLAUDE_CONFIG_DIR", ".credentials.json"),
        ("CODEX_HOME", "auth.json"),
    ):
        host_dir = tmp_path / name.lower()
        host_dir.mkdir()
        (host_dir / file_name).write_text(FAKE_CREDENTIALS)
        monkeypatch.setenv(name, str(host_dir))
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GH_TOKEN", "DOCKER_HOST"):
        monkeypatch.setenv(name, f"fake-{name}")
    body = (
        "names = ['ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'GH_TOKEN', 'DOCKER_HOST']\n"
        "out = {\n"
        "    'env': sorted(n for n in names if n in os.environ),\n"
        "    'claude': Path(os.environ['CLAUDE_CONFIG_DIR'], '.credentials.json')"
        ".is_file(),\n"
        "    'codex': Path(os.environ['CODEX_HOME'], 'auth.json').is_file(),\n"
        "}\n"
        "Path('probe.json').write_text(json.dumps(out))\n"
    )
    kept = _probe_trial(tmp_path, body, provider="anthropic")
    out = json.loads((kept / "probe.json").read_text(encoding="utf-8"))
    assert out == {"env": ["ANTHROPIC_API_KEY"], "claude": True, "codex": False}


def test_record_accepts_sandbox_isolation_and_host_repo_access_flag() -> None:
    rec = _reference_record()
    rec["isolation"] = "sandbox"
    rec["host_repo_access"] = False
    assert grader.validate_record_invariants(rec) == []
    rec["host_repo_access"] = "no"
    assert any("host_repo_access" in e for e in grader.validate_record_invariants(rec))


def _run_suite_cli(
    run: Path, *extra: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run ``scripts/run-ab-suite.py`` as a real subprocess on the SQL task."""
    return subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "run-ab-suite.py"),
            "--tasks",
            SQL_TASK,
            "--seeds",
            "0",
            "--agent-cmd",
            "true",
            "--model-id",
            "mock-model",
            "--provider",
            "local-test",
            "--max-repairs",
            "0",
            "--out",
            str(run / "records.jsonl"),
            *extra,
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        env=env,
        timeout=600,
        check=False,
    )


@pytest.mark.parametrize("isolation", ["cli-native", "home"])
def test_suite_refuses_uncontained_isolation_without_opt_in(
    tmp_path: Path, isolation: str
) -> None:
    run = tmp_path / "run"
    proc = _run_suite_cli(run, "--isolation", isolation)
    assert proc.returncode == 2, proc.stderr
    assert "reference/" in proc.stderr
    assert "hidden-tests/" in proc.stderr
    assert "--allow-host-repo-access" in proc.stderr
    assert "Traceback" not in proc.stderr
    assert proc.stdout == ""
    assert not (run / "records.jsonl").exists()


def test_suite_host_repo_opt_in_is_recorded_and_flagged_in_the_report(
    tmp_path: Path,
) -> None:
    run = tmp_path / "run"
    proc = _run_suite_cli(run, "--isolation", "cli-native", "--allow-host-repo-access")
    assert proc.returncode == 0, proc.stderr
    rows = [
        json.loads(line)
        for line in (run / "records.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(rows) == 2
    assert {r["isolation"] for r in rows} == {"cli-native"}
    assert {r["host_repo_access"] for r in rows} == {True}
    report = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "build-uplift-report.py"),
            "--run-dir",
            str(run),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert report.returncode == 0, report.stderr
    text = (run / "report.md").read_text(encoding="utf-8")
    banner = text.split("## Headline", 1)[0]
    assert "UNCONTAINED" in banner
    assert "reference/" in banner
    assert "hidden-tests/" in banner
    limits = text.split("## Method and limits", 1)[1]
    assert "Builder containment: cli-native (2 trials)" in limits
    assert "WARNING: 2 trial(s) ran without filesystem containment" in limits


def test_suite_defaults_to_the_sandbox(tmp_path: Path) -> None:
    run = tmp_path / "run"
    proc = _run_suite_cli(run)
    assert proc.returncode == 0, proc.stderr
    rows = [
        json.loads(line)
        for line in (run / "records.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(rows) == 2
    assert {r["isolation"] for r in rows} == {"sandbox"}
    assert {r["host_repo_access"] for r in rows} == {False}


def test_suite_sandbox_without_bwrap_exits_2(tmp_path: Path) -> None:
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    run = tmp_path / "run"
    proc = _run_suite_cli(run, env={**os.environ, "PATH": str(empty_bin)})
    assert proc.returncode == 2
    assert "bwrap" in proc.stderr
    assert "Traceback" not in proc.stderr
    assert not (run / "records.jsonl").exists()


def test_trial_cli_accepts_sandbox_isolation(tmp_path: Path) -> None:
    out = tmp_path / "records.jsonl"
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "run-trial.py"),
            "--task",
            SQL_TASK,
            "--arm",
            "baseline",
            "--agent-cmd",
            "true",
            "--model-id",
            "mock-model",
            "--provider",
            "local-test",
            "--isolation",
            "sandbox",
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        timeout=600,
        check=False,
    )
    assert proc.returncode == 1, proc.stderr  # the stub builds nothing: FAIL
    row = json.loads(out.read_text(encoding="utf-8"))
    assert row["isolation"] == "sandbox"
    assert row["host_repo_access"] is False


# --- CRIT-02: builder launch and login failures -------------------------------

PROFILE_PATH = REPO_ROOT / "profiles" / "uplift-benchmark.md"
NOT_LOGGED_IN = "Not logged in · Please run /login"
ZERO_USAGE_LINE = {
    "cost_usd": 0,
    "input_tokens": 0,
    "output_tokens": 0,
    "duration_ms": 80,
}
LAUNCH_FAILURE_BODIES = {
    "exit-127": "import sys\nsys.exit(127)\n",
    "not-logged-in": (
        f"import sys\nprint({NOT_LOGGED_IN!r}, file=sys.stderr)\nsys.exit(1)\n"
    ),
    "zero-usage-then-exit-1": (
        "import json, os, sys\n"
        "with open(os.environ['POLYGLOT_USAGE_FILE'], 'a') as fh:\n"
        f"    fh.write(json.dumps({ZERO_USAGE_LINE!r}) + '\\n')\n"
        f"print({NOT_LOGGED_IN!r}, file=sys.stderr)\n"
        "sys.exit(1)\n"
    ),
}
LAUNCH_FAILURE_CASES = ("missing-binary", "missing-script", *LAUNCH_FAILURE_BODIES)


def _launch_failure_cmd(tmp_path: Path, case: str) -> str:
    """Return an agent command that fails before any model call is made."""
    if case == "missing-binary":
        return str(tmp_path / "no-such-agent")
    if case == "missing-script":
        return f"{sys.executable} {tmp_path / 'no-such-agent.py'}"
    agent = tmp_path / f"{case}.py"
    agent.write_text(LAUNCH_FAILURE_BODIES[case], encoding="utf-8")
    return f"{sys.executable} {agent}"


def _count_agent_calls(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Count real agent launches by wrapping ``_invoke_agent``; return the log."""
    calls: list[int] = []
    real = trial_driver._invoke_agent

    def counting(*args: object, **kwargs: object) -> object:
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(trial_driver, "_invoke_agent", counting)
    return calls


@pytest.mark.parametrize("case", LAUNCH_FAILURE_CASES)
def test_builder_launch_failure_aborts_on_attempt_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    calls = _count_agent_calls(monkeypatch)
    with pytest.raises(trial_driver.TrialCrashedError) as info:
        trial_driver.run_single_trial(
            SQL_TASK,
            "baseline",
            _launch_failure_cmd(tmp_path, case),
            model_id="mock-model",
            provider="local-test",
            max_repairs=3,
            root=REPO_ROOT,
        )
    assert info.value.launch_error is True
    assert len(calls) == 1  # no repair attempt after a launch failure
    assert "launch" in str(info.value)
    assert "attempt 0" in str(info.value)


def test_trial_cli_writes_no_record_for_a_launch_failure(tmp_path: Path) -> None:
    out = tmp_path / "records.jsonl"
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "run-trial.py"),
            "--task",
            SQL_TASK,
            "--arm",
            "baseline",
            "--agent-cmd",
            _launch_failure_cmd(tmp_path, "exit-127"),
            "--model-id",
            "mock-model",
            "--provider",
            "local-test",
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        timeout=600,
        check=False,
    )
    assert proc.returncode != 0
    assert not out.exists()
    assert "launch" in proc.stderr
    assert "Traceback" not in proc.stderr


def test_profile_builder_command_runs_from_any_workspace(tmp_path: Path) -> None:
    validator = load_script("validate-workspace.py")
    data = validator.extract_profile_json(PROFILE_PATH.read_text(encoding="utf-8"))
    template = data["harnesses"]["claude-builder"]["command"]
    assert template.startswith("python3 {repo_root}/scripts/claude-trial-agent.py ")
    argv = trial_driver._format_agent_command(
        template,
        workspace=tmp_path,
        prompt=tmp_path / "PROMPT.md",
        feedback=tmp_path / "feedback.txt",
        attempt=0,
        model="claude-haiku-5-5",
        repo_root=REPO_ROOT,
    )
    assert argv[1] == str(REPO_ROOT / "scripts" / "claude-trial-agent.py")
    assert argv[argv.index("--model") + 1] == "claude-haiku-5-5"
    proc = subprocess.run(
        [*argv, "--help"],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "--model" in proc.stdout


def _seed_zero_crash_agent(tmp_path: Path) -> Path:
    """Write an agent whose seed-0 trials crash the grader after a clean exit.

    It leaves a file whose name is not valid UTF-8 in the workspace, which the
    grader cannot encode: a real trial crash that is not a launch failure.
    """
    agent = tmp_path / "seed_zero_crash_agent.py"
    agent.write_text(
        "import os\n"
        "if os.environ.get('EVAL_SEED') == '0':\n"
        "    with open(os.fsencode('sql') + b'/bad\\xff.sql', 'w') as fh:\n"
        "        fh.write('select 1;\\n')\n",
        encoding="utf-8",
    )
    return agent


def _jsonl_rows(path: Path) -> list[dict[str, object]]:
    """Return the rows of a JSONL file, or ``[]`` when it does not exist."""
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


@pytest.mark.parametrize("extra", [(), ("--continue-on-crash",)])
def test_suite_aborts_on_a_builder_launch_failure(
    tmp_path: Path, extra: tuple[str, ...]
) -> None:
    run = tmp_path / "run"
    proc = _run_suite_cli(
        run,
        "--agent-cmd",
        _launch_failure_cmd(tmp_path, "missing-script"),
        "--seeds",
        "0",
        "1",
        *extra,
    )
    assert proc.returncode == 4, proc.stderr
    assert "Traceback" not in proc.stderr
    assert "launch" in proc.stderr
    assert "records.crashed.jsonl" in proc.stderr
    assert _jsonl_rows(run / "records.jsonl") == []  # no fake FAIL rows
    crashed = _jsonl_rows(run / "records.crashed.jsonl")
    assert len(crashed) == 1  # stopped at the first of four trials
    assert crashed[0]["launch_error"] is True


def test_suite_stops_on_a_trial_crash_without_continue_flag(tmp_path: Path) -> None:
    run = tmp_path / "run"
    agent = _seed_zero_crash_agent(tmp_path)
    proc = _run_suite_cli(
        run, "--agent-cmd", f"{sys.executable} {agent}", "--seeds", "0", "1"
    )
    assert proc.returncode == 4, proc.stderr
    assert "Traceback" not in proc.stderr
    assert "--continue-on-crash" in proc.stderr
    crashed = _jsonl_rows(run / "records.crashed.jsonl")
    assert len(crashed) == 1
    assert crashed[0]["launch_error"] is False


def test_suite_continue_on_crash_finishes_the_other_trials(tmp_path: Path) -> None:
    run = tmp_path / "run"
    agent = _seed_zero_crash_agent(tmp_path)
    proc = _run_suite_cli(
        run,
        "--agent-cmd",
        f"{sys.executable} {agent}",
        "--seeds",
        "0",
        "1",
        "--continue-on-crash",
    )
    assert proc.returncode == 4, proc.stderr
    assert "Traceback" not in proc.stderr
    records = _jsonl_rows(run / "records.jsonl")
    assert sorted((r["seed"], r["arm"]) for r in records) == [
        (1, "baseline"),
        (1, "treatment"),
    ]
    crashed = _jsonl_rows(run / "records.crashed.jsonl")
    assert sorted((c["seed"], c["arm"]) for c in crashed) == [
        (0, "baseline"),
        (0, "treatment"),
    ]
    assert all(c["launch_error"] is False for c in crashed)
    assert json.loads(proc.stdout)["crashed_trials"] == 2


def test_launch_failure_rule_excludes_timeouts_edits_and_model_output() -> None:
    rule = trial_driver.is_launch_failure
    paid = {"cost_usd": 0.02, "output_tokens": 0}
    answered = {"cost_usd": 0.0, "output_tokens": 5}
    free = {"cost_usd": 0, "output_tokens": 0}
    unknown_cost = {"cost_usd": None, "output_tokens": 0}
    assert rule(exit_code=1, timed_out=False, workspace_changed=False, usage=None)
    assert rule(exit_code=127, timed_out=False, workspace_changed=False, usage=free)
    assert rule(
        exit_code=1, timed_out=False, workspace_changed=False, usage=unknown_cost
    )
    assert not rule(exit_code=0, timed_out=False, workspace_changed=False, usage=None)
    assert not rule(exit_code=None, timed_out=True, workspace_changed=False, usage=None)
    assert not rule(exit_code=1, timed_out=False, workspace_changed=True, usage=None)
    assert not rule(exit_code=1, timed_out=False, workspace_changed=False, usage=paid)
    assert not rule(
        exit_code=1, timed_out=False, workspace_changed=False, usage=answered
    )


REAL_ATTEMPT_BODIES = {
    "timeout": "import time\ntime.sleep(30)\n",
    "edit-then-exit-1": (
        "import sys\nopen('sql/up.sql', 'a').write('-- edited\\n')\nsys.exit(1)\n"
    ),
    "model-output-then-exit-1": (
        "import json, os, sys\n"
        "with open(os.environ['POLYGLOT_USAGE_FILE'], 'a') as fh:\n"
        "    fh.write(json.dumps({'cost_usd': 0.01, 'input_tokens': 50,"
        " 'output_tokens': 7, 'duration_ms': 300}) + '\\n')\n"
        "sys.exit(1)\n"
    ),
}


@pytest.mark.parametrize("case", sorted(REAL_ATTEMPT_BODIES))
def test_real_model_attempt_continues_into_repair(tmp_path: Path, case: str) -> None:
    counter = tmp_path / "calls.txt"
    agent = tmp_path / "agent.py"
    # Only attempt 0 misbehaves; the repair attempt exits cleanly.
    agent.write_text(
        "import os, sys\n"
        f"with open({str(counter)!r}, 'a') as fh:\n"
        "    fh.write(os.environ['EVAL_ATTEMPT'] + '\\n')\n"
        "if os.environ['EVAL_ATTEMPT'] != '0':\n"
        "    sys.exit(0)\n" + REAL_ATTEMPT_BODIES[case],
        encoding="utf-8",
    )
    record = trial_driver.run_single_trial(
        SQL_TASK,
        "baseline",
        f"{sys.executable} {agent}",
        model_id="mock-model",
        provider="local-test",
        max_repairs=1,
        agent_timeout_seconds=2,
        root=REPO_ROOT,
    )
    assert counter.read_text(encoding="utf-8").split() == ["0", "1"]
    assert record["repair_iterations"] == 1
    assert record["overall_status"] == "FAIL"


# --- CRIT-03: spend-cap gaps ---------------------------------------------------


@pytest.mark.parametrize("cost", [float("nan"), float("inf"), float("-inf")])
def test_record_with_a_non_finite_usage_cost_is_rejected(cost: float) -> None:
    record = _reference_record()
    record["usage"] = {**USAGE_LINE, "cost_usd": cost, "calls": 1}
    errors = grader.validate_record_invariants(record)
    assert "usage.cost_usd must be a number >= 0 or null" in errors


def _costly_agent(tmp_path: Path, cost: float) -> Path:
    """Write an agent that bills ``cost`` per call and never fixes the task."""
    agent = tmp_path / "costly_agent.py"
    line = {**USAGE_LINE, "cost_usd": cost}
    agent.write_text(
        "import json, os\n"
        "with open(os.environ['POLYGLOT_USAGE_FILE'], 'a') as fh:\n"
        f"    fh.write(json.dumps({line!r}) + '\\n')\n",
        encoding="utf-8",
    )
    return agent


def test_repair_is_not_started_when_it_could_pass_the_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _count_agent_calls(monkeypatch)
    with pytest.raises(trial_driver.TrialCrashedError) as info:
        trial_driver.run_single_trial(
            SQL_TASK,
            "baseline",
            f"{sys.executable} {_costly_agent(tmp_path, 1.80)}",
            model_id="mock-model",
            provider="local-test",
            max_repairs=3,
            budget_remaining_usd=2.00,
            repair_reserve_usd=0.50,
            root=REPO_ROOT,
        )
    assert len(calls) == 1  # repair attempt 1 is never spawned
    assert info.value.budget_stop is True
    assert info.value.launch_error is False
    assert info.value.usage == {**USAGE_LINE, "cost_usd": 1.8, "calls": 1}
    assert "budget" in str(info.value)


def test_repairs_run_while_the_budget_allows_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _count_agent_calls(monkeypatch)
    record = trial_driver.run_single_trial(
        SQL_TASK,
        "baseline",
        f"{sys.executable} {_costly_agent(tmp_path, 0.10)}",
        model_id="mock-model",
        provider="local-test",
        max_repairs=2,
        budget_remaining_usd=2.00,
        repair_reserve_usd=0.50,
        root=REPO_ROOT,
    )
    assert len(calls) == 3
    assert record["repair_iterations"] == 2


def test_suite_stops_a_trial_before_a_repair_that_could_pass_the_cap(
    tmp_path: Path,
) -> None:
    run = tmp_path / "run"
    agent = _costly_agent(tmp_path, 1.80)
    proc = _run_suite_cli(
        run,
        "--agent-cmd",
        f"{sys.executable} {agent}",
        "--arms",
        "baseline",
        "--max-repairs",
        "3",
        "--budget-usd",
        "2.00",
        "--unknown-trial-usd",
        "0.50",
    )
    assert proc.returncode == 3, proc.stderr
    assert "Traceback" not in proc.stderr
    assert "STOP" in proc.stderr
    assert _jsonl_rows(run / "records.jsonl") == []
    crashed = _jsonl_rows(run / "records.crashed.jsonl")
    assert len(crashed) == 1
    assert crashed[0]["budget_stop"] is True
    usage = crashed[0]["usage"]
    assert isinstance(usage, dict)
    assert usage["calls"] == 1  # only attempt 0 ran
    assert usage["cost_usd"] == 1.8


# --- CRIT-02/03 follow-ups from the deep scan ----------------------------------

spend_mod = load_script("uplift-spend.py")


def test_unknown_call_does_not_hide_the_known_spend_of_a_trial(
    tmp_path: Path,
) -> None:
    usage_file = tmp_path / "usage.jsonl"
    lines = [{**USAGE_LINE, "cost_usd": 5.0}, {**USAGE_LINE, "cost_usd": None}]
    usage_file.write_text("".join(json.dumps(x) + "\n" for x in lines))
    usage = trial_driver.summarize_usage(usage_file)
    record = {**_reference_record(), "usage": usage}
    assert grader.validate_record_invariants(record) == []
    (tmp_path / "records.jsonl").write_text(json.dumps(record) + "\n")
    assert spend_mod.run_spend(tmp_path, 1.0)["total_usd"] == 6.0


def test_huge_integer_cost_is_rejected_not_crashed(tmp_path: Path) -> None:
    huge = {**USAGE_LINE, "cost_usd": 10**400, "calls": 1}
    errors = grader.validate_record_invariants({**_reference_record(), "usage": huge})
    assert "usage.cost_usd must be a number >= 0 or null" in errors
    assert spend_mod.trial_costs([{"usage": huge}]) == (0.0, 1)
    usage_file = tmp_path / "usage.jsonl"
    usage_file.write_text(json.dumps(huge) + "\n")
    assert trial_driver.trial_spend(usage_file, 1.0) == 1.0


LOGGED_OUT_ON_REPAIR = (
    "import json, os, sys\n"
    "first = os.environ['EVAL_ATTEMPT'] == '0'\n"
    "line = {'cost_usd': 0.01 if first else 0, 'input_tokens': 50 if first else 0,"
    " 'output_tokens': 7 if first else 0, 'duration_ms': 3}\n"
    "with open(os.environ['POLYGLOT_USAGE_FILE'], 'a') as fh:\n"
    "    fh.write(json.dumps(line) + '\\n')\n"
    "sys.exit(0 if first else 1)\n"
)


def test_logout_during_a_repair_is_a_launch_failure(tmp_path: Path) -> None:
    agent = tmp_path / "logout.py"
    agent.write_text(LOGGED_OUT_ON_REPAIR, encoding="utf-8")
    with pytest.raises(trial_driver.TrialCrashedError) as info:
        trial_driver.run_single_trial(
            SQL_TASK,
            "baseline",
            f"{sys.executable} {agent}",
            model_id="mock-model",
            provider="local-test",
            max_repairs=3,
            root=REPO_ROOT,
        )
    assert info.value.launch_error is True
    assert "attempt 1" in str(info.value)
    assert info.value.usage is not None
    assert info.value.usage["cost_usd"] == 0.01


def test_builder_that_never_started_costs_nothing(tmp_path: Path) -> None:
    run = tmp_path / "run"
    proc = _run_suite_cli(run, "--agent-cmd", str(tmp_path / "no-such-agent"))
    assert proc.returncode == 4, proc.stderr
    assert spend_mod.run_spend(run, 1.0)["total_usd"] == 0.0


def test_ctrl_c_during_a_build_kills_the_agent_and_records_the_spend(
    tmp_path: Path,
) -> None:
    pid_file = tmp_path / "agent.pid"
    agent = tmp_path / "slow.py"
    agent.write_text(
        "import os, time\nfrom pathlib import Path\n"
        f"Path({str(pid_file)!r}).write_text(str(os.getpid()))\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )
    run = tmp_path / "run"
    argv = _suite_argv(
        agent, run / "records.jsonl",
        "--isolation", "cli-native", "--allow-host-repo-access",
    )  # fmt: skip
    proc = subprocess.Popen(
        [sys.executable, str(REPO_ROOT / "scripts" / "run-ab-suite.py"), *argv],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 60
        while not (pid_file.is_file() and pid_file.read_text()):
            assert time.monotonic() < deadline, "agent never started"
            time.sleep(0.05)
        proc.send_signal(signal.SIGINT)
        proc.wait(timeout=20)
    finally:
        proc.kill()
        proc.wait()
    assert proc.returncode != 0
    agent_pid = int(pid_file.read_text())
    assert not Path(f"/proc/{agent_pid}").exists()
    assert spend_mod.run_spend(run, 1.0)["total_usd"] == 1.0
    assert len(_jsonl_rows(run / "records.crashed.jsonl")) == 1


def test_trial_cli_defaults_to_the_sandbox() -> None:
    args = trial_driver.build_parser().parse_args(
        ["--task", SQL_TASK, "--arm", "baseline", "--agent-cmd", "x",
         "--model-id", "m", "--provider", "p"]
    )  # fmt: skip
    assert args.isolation == "sandbox"


# --- calibration: turn caps, tool caps, minimal baseline gates ---------------

NO_BASH = "Read,Write,Edit,Glob,Grep"


def _fake_claude(tmp_path: Path, argv_log: Path) -> Path:
    """Put a stub ``claude`` in a new bin folder that logs its arguments."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    reply = {"result": "ok", "total_cost_usd": 0.01, "usage": {"output_tokens": 1}}
    _make_executable(
        fake_bin / "claude",
        "import json, sys\n"
        "sys.stdin.read()\n"
        f"open({str(argv_log)!r}, 'w').write(json.dumps(sys.argv[1:]))\n"
        f"print(json.dumps({reply!r}))\n",
    )
    return fake_bin


def _run_adapter(
    tmp_path: Path, *flags: str
) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
    """Run the real adapter against the stub; return process, argv log, usage."""
    ws = tmp_path / "ws"
    ws.mkdir()
    for name in ("AGENTS.md", "PROMPT.md", "GATES.md"):
        (ws / name).write_text(f"# {name}\n", encoding="utf-8")
    argv_log = tmp_path / "claude-argv.json"
    usage_file = tmp_path / "usage.jsonl"
    env = dict(os.environ)
    env["PATH"] = f"{_fake_claude(tmp_path, argv_log)}{os.pathsep}{env['PATH']}"
    env["POLYGLOT_USAGE_FILE"] = str(usage_file)
    env.pop("EVAL_ATTEMPT", None)
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "claude-trial-agent.py"), *flags],
        cwd=ws,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return proc, argv_log, usage_file


def test_trial_agent_caps_turns_and_removes_tools(tmp_path: Path) -> None:
    proc, argv_log, usage_file = _run_adapter(
        tmp_path, "--max-turns", "5", "--allowed-tools", NO_BASH
    )

    assert proc.returncode == 0, proc.stderr
    argv = json.loads(argv_log.read_text(encoding="utf-8"))
    assert argv[argv.index("--max-turns") + 1] == "5"
    # Only --tools removes a tool under bypassPermissions.
    assert argv[argv.index("--tools") + 1] == NO_BASH
    assert argv[argv.index("--allowedTools") + 1] == NO_BASH
    caps, usage = [json.loads(line) for line in usage_file.read_text().splitlines()]
    assert caps == {"caps": {"max_turns": 5, "allowed_tools": NO_BASH}}
    assert usage["cost_usd"] == 0.01


def test_trial_agent_has_no_caps_by_default(tmp_path: Path) -> None:
    proc, argv_log, usage_file = _run_adapter(tmp_path)

    assert proc.returncode == 0, proc.stderr
    argv = json.loads(argv_log.read_text(encoding="utf-8"))
    assert "--max-turns" not in argv
    assert "--tools" not in argv
    assert len(usage_file.read_text().splitlines()) == 1


@pytest.mark.parametrize(
    ("flag", "value", "message"),
    [
        ("--max-turns", "0", "positive integer"),
        ("--max-turns", "-3", "positive integer"),
        ("--max-turns", "five", "positive integer"),
        ("--allowed-tools", "", "non-empty list"),
        ("--allowed-tools", " , ", "non-empty list"),
        ("--allowed-tools", "Read,WebFetch", "non-empty list"),
        ("--allowed-tools", "default", "non-empty list"),
    ],
)
def test_trial_agent_rejects_a_bad_cap_before_calling_the_model(
    tmp_path: Path, flag: str, value: str, message: str
) -> None:
    proc, argv_log, _ = _run_adapter(tmp_path, f"{flag}={value}")

    assert proc.returncode == 2
    assert message in proc.stderr
    assert not argv_log.exists()


def test_trial_record_carries_the_builder_caps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_bin = _fake_claude(tmp_path, tmp_path / "argv.json")
    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ['PATH']}")
    agent = (
        f"{sys.executable} {{repo_root}}/scripts/claude-trial-agent.py "
        f"--max-turns 5 --allowed-tools {NO_BASH}"
    )

    rec = trial_driver.run_single_trial(
        SQL_TASK,
        "baseline",
        agent,
        model_id="stub",
        provider="local",
        max_repairs=0,
        root=REPO_ROOT,
    )

    assert rec["max_turns"] == 5
    assert rec["allowed_tools"] == NO_BASH
    usage = rec["usage"]
    assert isinstance(usage, dict)
    assert usage["calls"] == 1
    assert grader.validate_record_invariants(rec) == []


def test_suite_gives_a_minimal_baseline_only_the_contract(tmp_path: Path) -> None:
    agent = tmp_path / "agent.py"
    agent.write_text(
        "from pathlib import Path\nPath('note.txt').write_text('x')\n",
        encoding="utf-8",
    )
    out, kept = tmp_path / "records.jsonl", tmp_path / "kept"

    code = ab_suite.main(
        _suite_argv(
            agent,
            out,
            "--baseline-gates-mode",
            "minimal",
            "--keep-workspaces",
            str(kept),
        )
    )

    assert code == 0
    banned = {
        arm: {
            "Banned Unsafe Patterns" in path.read_text(encoding="utf-8")
            for path in kept.glob(f"**/{arm}/GATES.md")
        }
        for arm in ("baseline", "treatment")
    }
    assert banned == {"baseline": {False}, "treatment": {True}}
    records = [json.loads(line) for line in out.read_text().splitlines()]
    assert [r["baseline_gates_mode"] for r in records] == ["minimal"] * 4
    assert all(grader.validate_record_invariants(r) == [] for r in records)


def test_record_rejects_malformed_calibration_fields() -> None:
    good = _reference_record()
    for key, value in (
        ("max_turns", 0),
        ("allowed_tools", ""),
        ("baseline_gates_mode", "tiny"),
    ):
        errors = grader.validate_record_invariants({**good, key: value})
        assert any(error.startswith(key) for error in errors), (key, errors)


# --- native builder tests: edge cases are kept, empty tests fail ------------

NATIVE_BUILDER_TESTS = {
    "16-c-base64-codec": ("tests/test_b64.c", "test_check.h", "void"),
    "17-cpp-order-book": ("tests/test_order_book.cpp", "test_check.hpp", ""),
    "21-c-utf8-validator": ("tests/test_utf8check.c", "test_check.h", "void"),
}


def _grade_with_builder_test(
    task_id: str, body: str, tmp_path: Path
) -> tuple[dict[str, object], dict[str, object]]:
    """Grade the reference solution with ``body`` as its builder test ``main``.

    Returns the record and the edge-case tally a correct solution must keep.
    """
    task_dir = REPO_ROOT / "evals" / "tasks" / task_id
    test_file, header, params = NATIVE_BUILDER_TESTS[task_id]
    submission = tmp_path / "submission"
    shutil.copytree(task_dir / "reference", submission)
    (submission / test_file).write_text(
        f'#include "{header}"\n\nint main({params}) {{\n{body}\n    return 0;\n}}\n',
        encoding="utf-8",
    )
    manifest = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    total = manifest["gates"]["G4_tests"]["expected_edge_cases"]
    rec = grader.grade_submission(task_dir, submission, arm="reference", root=REPO_ROOT)
    return dict(rec), {"passed": total, "total": total}


@pytest.mark.parametrize("task_id", sorted(NATIVE_BUILDER_TESTS))
def test_edge_cases_survive_a_failing_builder_test(
    task_id: str, tmp_path: Path
) -> None:
    rec, full = _grade_with_builder_test(task_id, "    CHECK(0);", tmp_path)

    gates = rec["gates"]
    assert isinstance(gates, dict)
    assert gates["G4_tests"]["status"] == "FAIL", gates
    assert rec["overall_status"] == "FAIL", gates
    assert rec["edge_cases"] == full, gates


@pytest.mark.parametrize("task_id", sorted(NATIVE_BUILDER_TESTS))
def test_builder_tests_without_a_check_fail_g4_and_keep_edge_cases(
    task_id: str, tmp_path: Path
) -> None:
    # Neither a commented-out call nor a string naming the macro is a test.
    body = '    /* CHECK(1); */\n    (void)"CHECK(2);";'
    rec, full = _grade_with_builder_test(task_id, body, tmp_path)

    gates = rec["gates"]
    assert isinstance(gates, dict)
    assert gates["G3_types_sanitizers"]["status"] == "PASS", gates
    assert gates["G4_tests"]["status"] == "FAIL", gates
    assert "builder tests call no CHECK" in gates["G4_tests"]["evidence"], gates
    assert rec["overall_status"] == "FAIL", gates
    assert rec["edge_cases"] == full, gates


def test_list_wrapped_result_is_found_by_type_or_by_cost() -> None:
    # A result event that reports tokens but no cost, and one with only a cost.
    typed = {"type": "result", "usage": {"input_tokens": 7, "output_tokens": 1}}
    _, usage = trial_agent.parse_cli_output(json.dumps([typed]), 5)
    assert (usage["input_tokens"], usage["cost_usd"]) == (7, None)

    _, usage = trial_agent.parse_cli_output(json.dumps([{"total_cost_usd": 0.1}]), 5)
    assert usage["cost_usd"] == pytest.approx(0.1)


def test_suite_cli_records_temperature_as_uncontrolled(tmp_path: Path) -> None:
    out = tmp_path / "records.jsonl"
    code = ab_suite.main(
        [
            *("--tasks", SQL_TASK, "--seeds", "0", "--max-repairs", "0"),
            *("--agent-cmd", "true", "--model-id", "m", "--provider", "p"),
            *("--out", str(out)),
        ]
    )
    assert code == 0
    rows = [json.loads(line) for line in out.read_text().splitlines()]
    assert [row["temperature"] for row in rows] == [None, None]


# --- run-ab-suite.py --require-clean-git ------------------------------------


GIT = shutil.which("git") or "git"


def _git(checkout: Path, *args: str) -> None:
    subprocess.run(
        [GIT, "-C", str(checkout), "-c", "user.name=t", "-c", "user.email=t@t.test",
         "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
        check=True, capture_output=True,
    )  # fmt: skip


def _harness_copy(dest: Path) -> Path:
    """Copy the tracked files, with their working-tree content, into ``dest``."""
    listing = subprocess.run(
        [GIT, "-C", str(REPO_ROOT), "ls-files", "-z"], check=True, capture_output=True
    )
    for name in listing.stdout.decode().split("\0"):
        source = REPO_ROOT / name
        if name and (source.is_file() or source.is_symlink()):
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target, follow_symlinks=False)
    return dest


def _committed_harness(dest: Path) -> Path:
    checkout = _harness_copy(dest)
    _git(checkout, "init", "-q")
    _git(checkout, "add", "-A")
    _git(checkout, "commit", "-q", "-m", "snapshot")
    return checkout


def _run_suite_in(
    checkout: Path, tmp_path: Path, *extra: str, env: dict[str, str] | None = None
) -> tuple[subprocess.CompletedProcess[str], Path]:
    out = tmp_path / "run" / "records.jsonl"
    argv = _suite_argv(_priced_agent(tmp_path, 0.1), out, "--seeds", "0", *extra)
    proc = subprocess.run(
        [sys.executable, str(checkout / "scripts" / "run-ab-suite.py"), *argv],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "GIT_CEILING_DIRECTORIES": str(tmp_path), **(env or {})},
    )
    return proc, out


def test_require_clean_git_runs_a_clean_checkout(tmp_path: Path) -> None:
    checkout = _committed_harness(tmp_path / "checkout")
    proc, out = _run_suite_in(checkout, tmp_path, "--require-clean-git")
    assert proc.returncode == 0, proc.stderr
    assert len(out.read_text(encoding="utf-8").splitlines()) == 2


@pytest.mark.parametrize("change", ["untracked", "modified", "hidden-untracked"])
def test_require_clean_git_refuses_a_dirty_checkout(
    tmp_path: Path, change: str
) -> None:
    checkout = _committed_harness(tmp_path / "checkout")
    name = "readme.md" if change == "modified" else "stray-notes.txt"
    with (checkout / name).open("a", encoding="utf-8") as handle:
        handle.write("local edit\n")
    if change == "hidden-untracked":
        _git(checkout, "config", "status.showUntrackedFiles", "no")
    proc, out = _run_suite_in(checkout, tmp_path, "--require-clean-git")
    assert proc.returncode == 2, proc.stderr
    assert "--require-clean-git" in proc.stderr
    assert name in proc.stderr
    assert "Traceback" not in proc.stderr
    assert not out.exists()


def test_require_clean_git_ignores_an_inherited_git_dir(tmp_path: Path) -> None:
    checkout = _committed_harness(tmp_path / "checkout")
    (checkout / "stray-notes.txt").write_text("local edit\n", encoding="utf-8")
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "-q")
    proc, out = _run_suite_in(
        checkout,
        tmp_path,
        "--require-clean-git",
        env={"GIT_DIR": str(other / ".git"), "GIT_WORK_TREE": str(other)},
    )
    assert proc.returncode == 2, proc.stderr
    assert "stray-notes.txt" in proc.stderr
    assert not out.exists()


def test_require_clean_git_fails_closed_without_a_repository(tmp_path: Path) -> None:
    checkout = _harness_copy(tmp_path / "checkout")
    proc, out = _run_suite_in(checkout, tmp_path, "--require-clean-git")
    assert proc.returncode == 2, proc.stderr
    assert "git status failed" in proc.stderr
    assert "Traceback" not in proc.stderr
    assert not out.exists()


def test_without_require_clean_git_a_dirty_checkout_still_runs(tmp_path: Path) -> None:
    checkout = _committed_harness(tmp_path / "checkout")
    (checkout / "stray-notes.txt").write_text("local edit\n", encoding="utf-8")
    proc, out = _run_suite_in(checkout, tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert len(out.read_text(encoding="utf-8").splitlines()) == 2


# --- keep_workspace_copy ----------------------------------------------------


def test_failed_workspace_copy_leaves_nothing_behind(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "answer.py").write_text("print(1)\n", encoding="utf-8")
    os.mkfifo(workspace / "pipe")  # copying a named pipe raises an OSError
    keep = tmp_path / "keep"
    with pytest.raises(OSError, match="pipe"):
        trial_driver.keep_workspace_copy(workspace, keep / "treatment")
    assert list(keep.iterdir()) == []


def test_workspace_copy_leaves_only_the_destination(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "answer.py").write_text("print(1)\n", encoding="utf-8")
    (workspace / "latest").symlink_to("src/answer.py")
    keep = tmp_path / "keep"
    trial_driver.keep_workspace_copy(workspace, keep / "treatment")
    assert [path.name for path in keep.iterdir()] == ["treatment"]
    assert (keep / "treatment" / "latest").is_symlink()
    assert (keep / "treatment" / "latest").read_text(encoding="utf-8") == "print(1)\n"
    assert (keep / "treatment").stat().st_mode == workspace.stat().st_mode
    with pytest.raises(FileExistsError):
        trial_driver.keep_workspace_copy(workspace, keep / "treatment")
