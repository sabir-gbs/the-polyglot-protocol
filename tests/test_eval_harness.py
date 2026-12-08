"""Tests for ``run-eval.py``, ``grade-eval.py``, and ``run-trial.py``."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT, load_script

runner = load_script("run-eval.py")
grader = load_script("grade-eval.py")
trial_driver = load_script("run-trial.py")
analyzer = load_script("analyze-results.py")
ab_suite = load_script("run-ab-suite.py")
vw = load_script("validate-workspace.py")


def test_provision_baseline_vs_treatment_isolation(tmp_path: Path) -> None:
    base_ws = tmp_path / "baseline"
    treat_ws = tmp_path / "treatment"

    base_ctx = runner.provision_workspace(
        "01-python-ledger-cli", "baseline", base_ws, root=REPO_ROOT
    )
    treat_ctx = runner.provision_workspace(
        "01-python-ledger-cli", "treatment", treat_ws, root=REPO_ROOT
    )

    assert base_ctx["loaded_files"] == []
    assert not (base_ws / ".polyglot-context").exists()
    assert not (base_ws / ".eval-context.json").exists()
    assert (base_ws / "PROMPT.md").is_file()
    assert (base_ws / "GATES.md").is_file()
    assert (base_ws / "AGENTS.md").is_file()
    assert (tmp_path / "baseline.context.json").is_file()

    assert "SKILL.md" in treat_ctx["loaded_files"]
    assert "docs/languages/python.md" in treat_ctx["loaded_files"]
    assert (treat_ws / ".polyglot-context" / "SKILL.md").is_file()
    assert (treat_ws / ".polyglot-context" / "docs/languages/python.md").is_file()
    assert "docs/workflow/edge-case-protocol.md" in treat_ctx["loaded_files"]
    loop_md = (
        treat_ws / ".polyglot-context" / "docs/workflow/small-model-execution-loop.md"
    ).read_text(encoding="utf-8")
    assert "[edge-case-protocol.md](edge-case-protocol.md)" in loop_md
    assert (treat_ws / "GATES.md").is_file()
    assert ".polyglot-context/SKILL.md" in (treat_ws / "AGENTS.md").read_text(
        encoding="utf-8"
    )
    assert len(str(treat_ctx["instructions_sha256"])) == 64


def test_run_eval_safety_guards_reject_unsafe_targets(tmp_path: Path) -> None:
    unrelated = tmp_path / "important-docs"
    unrelated.mkdir()
    secret = unrelated / "notes.txt"
    secret.write_text("do not delete", encoding="utf-8")

    with pytest.raises(SystemExit, match="unrelated non-empty directory"):
        runner.provision_workspace(
            "01-python-ledger-cli", "baseline", unrelated, force=True, root=REPO_ROOT
        )
    assert secret.read_text(encoding="utf-8") == "do not delete"

    with pytest.raises(SystemExit, match="parent of repo root"):
        runner.provision_workspace(
            "01-python-ledger-cli",
            "baseline",
            REPO_ROOT.parent,
            force=True,
            root=REPO_ROOT,
        )

    with pytest.raises(SystemExit, match="invalid task_id"):
        runner.provision_workspace(
            "../01-python-ledger-cli",
            "baseline",
            tmp_path / "bad-task",
            root=REPO_ROOT,
        )

    with pytest.raises(SystemExit, match="invalid arm"):
        runner.provision_workspace(
            "01-python-ledger-cli",
            "unknown-arm",
            tmp_path / "bad-arm",
            root=REPO_ROOT,
        )


def test_grade_detects_locked_file_tampering(tmp_path: Path) -> None:
    task_dir = REPO_ROOT / "evals" / "tasks" / "01-python-ledger-cli"
    sub = tmp_path / "tampered"
    shutil.copytree(task_dir / "scaffold", sub)
    shutil.copytree(task_dir / "reference", sub, dirs_exist_ok=True)
    pyproject = sub / "pyproject.toml"
    pyproject.write_text(
        pyproject.read_text(encoding="utf-8") + "\n# tampered by candidate\n",
        encoding="utf-8",
    )

    rec = grader.grade_submission(task_dir, sub, arm="treatment", root=REPO_ROOT)
    assert rec["overall_status"] == "FAIL"
    assert rec["gates"]["G6_hygiene"]["status"] == "FAIL"
    assert (
        "modified locked file: pyproject.toml" in rec["gates"]["G6_hygiene"]["evidence"]
    )

    # Deleting a locked file in a full workspace submission must also fail G6
    pyproject.unlink()
    rec_del = grader.grade_submission(task_dir, sub, arm="treatment", root=REPO_ROOT)
    assert rec_del["overall_status"] == "FAIL"
    assert rec_del["gates"]["G6_hygiene"]["status"] == "FAIL"
    assert (
        "deleted locked file: pyproject.toml"
        in rec_del["gates"]["G6_hygiene"]["evidence"]
    )


def test_grade_rejects_missing_hidden_nonce(tmp_path: Path) -> None:
    task_dir = tmp_path / "fake-task"
    for sub in ("scaffold", "hidden-tests", "reference", "faulty"):
        (task_dir / sub).mkdir(parents=True)
    (task_dir / "prompt.md").write_text("# Fake\n", encoding="utf-8")
    (task_dir / "scaffold" / "app.py").write_text("x = 1\n", encoding="utf-8")
    (task_dir / "reference" / "app.py").write_text("x = 1\n", encoding="utf-8")
    (task_dir / "faulty" / "app.py").write_text("x = 0\n", encoding="utf-8")
    (task_dir / "hidden-tests" / "check.py").write_text(
        "print('exit 0 without nonce')\n", encoding="utf-8"
    )
    manifest = {
        "id": "fake-task",
        "cards": ["docs/languages/python.md"],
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
                "command": "python3 check.py",
                "require_nonce": True,
            },
        },
    }
    (task_dir / "task.json").write_text(json.dumps(manifest), encoding="utf-8")

    rec = grader.grade_submission(
        task_dir, task_dir / "reference", arm="reference", root=REPO_ROOT
    )
    assert rec["overall_status"] == "FAIL"
    assert rec["gates"]["G4_tests"]["status"] == "FAIL"
    assert "hidden completion token missing" in rec["gates"]["G4_tests"]["evidence"]


def test_safety_gate_ignores_comments_and_catches_live_code(tmp_path: Path) -> None:
    patterns = [{"pattern": r"\bfloat\s*\(", "reason": "no float"}]
    src = tmp_path / "sample.py"
    src.write_text("# never use float(1.0) for money\nx = 1\n", encoding="utf-8")
    clean = grader.evaluate_safety_gate(tmp_path, ["sample.py"], patterns)
    assert clean["status"] == "PASS"

    src.write_text("amount = float('1.25')\n", encoding="utf-8")
    dirty = grader.evaluate_safety_gate(tmp_path, ["sample.py"], patterns)
    assert dirty["status"] == "FAIL"
    assert "sample.py" in dirty["evidence"]

    # Comment-based suppression directives like // @ts-ignore must still be caught
    ts_file = tmp_path / "hidden_cache.ts"
    ts_file.write_text("// @ts-ignore\nexport const x = 1;\n", encoding="utf-8")
    ts_res = grader.evaluate_safety_gate(
        tmp_path,
        ["*.ts"],
        [{"pattern": "@ts-ignore", "reason": "no @ts-ignore"}],
    )
    assert ts_res["status"] == "FAIL"
    assert "hidden_cache.ts" in ts_res["evidence"]


def test_hygiene_gate_catches_rust_todo_and_unimplemented(tmp_path: Path) -> None:
    lib = tmp_path / "src" / "lib.rs"
    lib.parent.mkdir(parents=True)
    lib.write_text("pub fn run() { todo!() }\n", encoding="utf-8")
    res_todo = grader.evaluate_hygiene_gate(tmp_path, ["src/lib.rs"], ["src/*.rs"], [])
    assert res_todo["status"] == "FAIL"

    lib.write_text("pub fn run() { unimplemented!() }\n", encoding="utf-8")
    res_unimpl = grader.evaluate_hygiene_gate(
        tmp_path, ["src/lib.rs"], ["src/*.rs"], []
    )
    assert res_unimpl["status"] == "FAIL"


def test_overall_status_precedence_and_all_na_fails() -> None:
    all_na = {
        name: {"status": "N/A", "command": "", "exit_code": None, "evidence": ""}
        for name in grader.GATE_ORDER
    }
    status, passed, applicable = grader._compute_overall_status(all_na)
    assert status == "FAIL"
    assert passed == 0
    assert applicable == 0

    blocked_and_fail = dict(all_na)
    blocked_and_fail["G1_build"] = {
        "status": "BLOCKED",
        "command": "cmd",
        "exit_code": None,
        "evidence": "",
    }
    blocked_and_fail["G2_lint"] = {
        "status": "FAIL",
        "command": "cmd",
        "exit_code": 1,
        "evidence": "",
    }
    status2, _, _ = grader._compute_overall_status(blocked_and_fail)
    assert status2 == "FAIL"


def test_run_trial_driver_isolated_home_and_repair_loop(tmp_path: Path) -> None:
    agent_script = tmp_path / "mock_agent.py"
    ref_file = (
        REPO_ROOT
        / "evals"
        / "tasks"
        / "10a-sql-sqlite-ledger"
        / "reference"
        / "sql"
        / "query.sql"
    )
    ref_up = (
        REPO_ROOT
        / "evals"
        / "tasks"
        / "10a-sql-sqlite-ledger"
        / "reference"
        / "sql"
        / "up.sql"
    )
    ref_down = (
        REPO_ROOT
        / "evals"
        / "tasks"
        / "10a-sql-sqlite-ledger"
        / "reference"
        / "sql"
        / "down.sql"
    )
    faulty_query = (
        REPO_ROOT
        / "evals"
        / "tasks"
        / "10a-sql-sqlite-ledger"
        / "faulty"
        / "sql"
        / "query.sql"
    )
    agent_script.write_text(
        f"import os, shutil\n"
        f"from pathlib import Path\n"
        f"assert 'polyglot-trial-' in os.environ['HOME'], os.environ['HOME']\n"
        f"ws = Path.cwd()\n"
        f"attempt = int(os.environ['EVAL_ATTEMPT'])\n"
        f"shutil.copy2({str(ref_up)!r}, ws / 'sql' / 'up.sql')\n"
        f"shutil.copy2({str(ref_down)!r}, ws / 'sql' / 'down.sql')\n"
        f"if attempt == 0:\n"
        f"    shutil.copy2({str(faulty_query)!r}, ws / 'sql' / 'query.sql')\n"
        f"else:\n"
        f"    fb = Path(os.environ['EVAL_FEEDBACK_FILE']).read_text(encoding='utf-8')\n"
        f"    assert '[G4_tests] status=FAIL' in fb, fb\n"
        f"    assert 'unexpected page2 tie-breaker' not in fb, fb\n"
        f"    shutil.copy2({str(ref_file)!r}, ws / 'sql' / 'query.sql')\n",
        encoding="utf-8",
    )

    rec = trial_driver.run_single_trial(
        "10a-sql-sqlite-ledger",
        "treatment",
        f"{sys.executable} {agent_script} --ws {{workspace}} --p {{prompt}}",
        model_id="mock-inkling-v1",
        provider="local-test",
        cohort="small-fast",
        root=REPO_ROOT,
    )
    assert rec["overall_status"] == "PASS", rec["gates"]
    assert rec["repair_iterations"] == 1
    assert rec["initial_attempt_passed"] < rec["passed_gates"]
    assert grader.validate_record_invariants(rec) == []


def test_run_trial_handles_agent_timeout_without_crashing() -> None:
    rec = trial_driver.run_single_trial(
        "10a-sql-sqlite-ledger",
        "baseline",
        f'{sys.executable} -c "import time; time.sleep(5)"',
        model_id="slow-model",
        provider="local-test",
        cohort="small-fast",
        max_repairs=0,
        agent_timeout_seconds=1,
        root=REPO_ROOT,
    )
    assert rec["overall_status"] == "FAIL"
    assert grader.validate_record_invariants(rec) == []


def test_analyze_results_paired_uplift_and_blocked_exclusion(tmp_path: Path) -> None:
    sample_records = [
        {
            "task_id": "01-python-ledger-cli",
            "pair_id": "01-python-ledger-cli:seed-0",
            "arm": "baseline",
            "model_id": "inkling-v1",
            "provider": "test",
            "cohort": "small-fast",
            "overall_status": "FAIL",
            "passed_gates": 3,
            "applicable_gates": 6,
            "initial_attempt_passed": 3,
            "repair_iterations": 3,
            "gates": {},
        },
        {
            "task_id": "01-python-ledger-cli",
            "pair_id": "01-python-ledger-cli:seed-0",
            "arm": "treatment",
            "model_id": "inkling-v1",
            "provider": "test",
            "cohort": "small-fast",
            "overall_status": "PASS",
            "passed_gates": 6,
            "applicable_gates": 6,
            "initial_attempt_passed": 6,
            "repair_iterations": 0,
            "gates": {},
        },
        {
            "task_id": "08-go-worker-pool",
            "arm": "treatment",
            "model_id": "inkling-v1",
            "provider": "test",
            "cohort": "small-fast",
            "overall_status": "BLOCKED",
            "passed_gates": 2,
            "applicable_gates": 6,
            "initial_attempt_passed": 2,
            "repair_iterations": 0,
            "gates": {},
        },
    ]
    jsonl = tmp_path / "results.jsonl"
    jsonl.write_text(
        "".join(json.dumps(r) + "\n" for r in sample_records), encoding="utf-8"
    )
    summary = analyzer.summarize_records(analyzer.load_records(jsonl))
    assert summary["excluded_blocked"] == 1
    assert summary["paired_uplift"][0]["wins"] == 1
    assert summary["paired_uplift"][0]["mean_delta"] == 0.5


@pytest.mark.parametrize(
    "task_id",
    [
        "01-python-ledger-cli",
        "02-ts-node-bounded-worker",
        "03-react-accessible-directory",
        "04-js-safe-config-merger",
        "05-rust-log-aggregator",
        "06-c-tlv-parser",
        "07-cpp-ring-buffer",
        "10a-sql-sqlite-ledger",
        "11-python-cron-window",
        "12-rust-kv-wal",
        "13-ts-rate-limiter",
        "14-python-log-query",
        "15-rust-text-diff",
        "16-c-base64-codec",
        "17-cpp-order-book",
        "18-ts-semver-resolver",
        "19-python-word-rank",
        "20-rust-range-merge",
        "21-c-utf8-validator",
    ],
)
def test_locally_runnable_tasks_reference_pass_and_faulty_fail_at_g4(
    task_id: str,
) -> None:
    task_dir = REPO_ROOT / "evals" / "tasks" / task_id
    ref_rec = grader.grade_submission(
        task_dir, task_dir / "reference", arm="reference", root=REPO_ROOT
    )
    faulty_rec = grader.grade_submission(
        task_dir, task_dir / "faulty", arm="faulty", root=REPO_ROOT
    )

    assert grader.validate_record_invariants(ref_rec) == []
    assert grader.validate_record_invariants(faulty_rec) == []

    if ref_rec["overall_status"] == "BLOCKED":
        pytest.skip(f"toolchain missing on host for {task_id}")

    assert ref_rec["overall_status"] == "PASS", ref_rec["gates"]
    assert ref_rec["passed_gates"] == ref_rec["applicable_gates"]
    assert faulty_rec["overall_status"] == "FAIL", faulty_rec["gates"]
    assert faulty_rec["gates"]["G4_tests"]["status"] == "FAIL", faulty_rec["gates"]
    assert faulty_rec["gates"]["G5_safety"]["status"] == "PASS", faulty_rec["gates"]


def test_treatment_bundle_has_zero_broken_markdown_links(tmp_path: Path) -> None:
    treat_ws = tmp_path / "treat-links"
    runner.provision_workspace(
        "03-react-accessible-directory", "treatment", treat_ws, root=REPO_ROOT
    )
    bundle = treat_ws / ".polyglot-context"
    broken = [
        err
        for err in vw.check_markdown_links(bundle)
        if err.startswith("broken markdown link:")
    ]
    assert broken == [], broken


def test_baseline_retry_control_arm_has_no_cards_and_retry_instructions(
    tmp_path: Path,
) -> None:
    ws = tmp_path / "control"
    ctx = runner.provision_workspace(
        "01-python-ledger-cli", "baseline-retry", ws, root=REPO_ROOT
    )
    assert ctx["loaded_files"] == []
    assert not (ws / ".polyglot-context").exists()
    agents = (ws / "AGENTS.md").read_text(encoding="utf-8")
    assert "up to 3 targeted repair iterations" in agents


def test_strict_schema_validator_catches_extra_keys_and_bad_types() -> None:
    task_dir = REPO_ROOT / "evals" / "tasks" / "10a-sql-sqlite-ledger"
    rec = dict(
        grader.grade_submission(
            task_dir,
            task_dir / "reference",
            arm="reference",
            pair_id="10a-sql-sqlite-ledger:seed-0",
            root=REPO_ROOT,
        )
    )
    assert grader.validate_record_invariants(rec) == []

    bad = dict(rec)
    bad["unexpected_field"] = 1
    bad["protocol_git_sha"] = "NOT_A_SHA"
    bad["date"] = "not-a-date"
    bad["temperature"] = 9.0
    errors = grader.validate_record_invariants(bad)
    assert any("unexpected additionalProperties" in e for e in errors)
    assert any("protocol_git_sha" in e for e in errors)
    assert any("date" in e for e in errors)
    assert any("temperature" in e for e in errors)


def test_per_gate_negative_controls_each_gate_fails_independently(
    tmp_path: Path,
) -> None:
    task_dir = REPO_ROOT / "evals" / "tasks" / "01-python-ledger-cli"

    def _grade_mutated(name: str, mutate_fn: object) -> dict[str, dict[str, object]]:
        sub = tmp_path / f"mut-{name}"
        shutil.copytree(task_dir / "scaffold", sub)
        shutil.copytree(task_dir / "reference", sub, dirs_exist_ok=True)
        assert callable(mutate_fn)
        mutate_fn(sub)
        res = grader.grade_submission(task_dir, sub, arm="treatment", root=REPO_ROOT)
        gates: dict[str, dict[str, object]] = res["gates"]
        return gates

    # G1_build: syntax error
    g1_gates = _grade_mutated(
        "g1",
        lambda d: (d / "src" / "ledger_cli.py").write_text("def broken(:\n", "utf-8"),
    )
    assert g1_gates["G1_build"]["status"] == "FAIL"

    # G2_lint: unused import triggers Ruff
    g2_gates = _grade_mutated(
        "g2",
        lambda d: (d / "src" / "ledger_cli.py").write_text(
            "import os\n" + (d / "src" / "ledger_cli.py").read_text("utf-8"), "utf-8"
        ),
    )
    assert g2_gates["G2_lint"]["status"] == "FAIL"

    # G3_types_sanitizers: mypy strict type error
    g3_gates = _grade_mutated(
        "g3",
        lambda d: (d / "src" / "ledger_cli.py").write_text(
            (d / "src" / "ledger_cli.py").read_text("utf-8")
            + "\n_bad_typed: int = 'oops'\n",
            "utf-8",
        ),
    )
    assert g3_gates["G3_types_sanitizers"]["status"] == "FAIL"

    # G5_safety: banned float(
    g5_gates = _grade_mutated(
        "g5",
        lambda d: (d / "src" / "ledger_cli.py").write_text(
            (d / "src" / "ledger_cli.py").read_text("utf-8")
            + "\n_unsafe_val = float('1.0')\n",
            "utf-8",
        ),
    )
    assert g5_gates["G5_safety"]["status"] == "FAIL"

    # G6_hygiene: TODO stub marker
    g6_gates = _grade_mutated(
        "g6",
        lambda d: (d / "src" / "ledger_cli.py").write_text(
            (d / "src" / "ledger_cli.py").read_text("utf-8") + "\n# TODO: finish\n",
            "utf-8",
        ),
    )
    assert g6_gates["G6_hygiene"]["status"] == "FAIL"


def test_docker_sandbox_cmd_mounts_only_workspace(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    fb = tmp_path / "fb.txt"
    fb.write_text("", encoding="utf-8")
    cmd = trial_driver.build_docker_sandbox_cmd(
        "polyglot-eval:ci",
        ["agent", "--prompt", "/workspace/PROMPT.md"],
        workspace=ws,
        feedback_file=fb,
        attempt=0,
    )
    assert "--network=none" in cmd
    assert f"{ws.resolve()}:/workspace" in cmd
    assert str(REPO_ROOT) not in " ".join(cmd)


def test_run_ab_suite_counterbalanced_schedule_and_execution(tmp_path: Path) -> None:
    schedule = ab_suite.build_schedule(
        ["10a-sql-sqlite-ledger"],
        ["baseline", "baseline-retry", "treatment"],
        [0, 1],
    )
    assert len(schedule) == 6
    assert {row[3] for row in schedule} == {
        "10a-sql-sqlite-ledger:seed-0",
        "10a-sql-sqlite-ledger:seed-1",
    }

    agent = tmp_path / "suite_agent.py"
    ref_dir = REPO_ROOT / "evals" / "tasks" / "10a-sql-sqlite-ledger" / "reference"
    faulty_dir = REPO_ROOT / "evals" / "tasks" / "10a-sql-sqlite-ledger" / "faulty"
    agent.write_text(
        f"import shutil\nfrom pathlib import Path\nws = Path.cwd()\n"
        f"src = Path({str(ref_dir)!r}) if (ws / '.polyglot-context').is_dir() "
        f"else Path({str(faulty_dir)!r})\n"
        f"for f in ('up.sql', 'down.sql', 'query.sql'):\n"
        f"    shutil.copy2(src / 'sql' / f, ws / 'sql' / f)\n",
        encoding="utf-8",
    )
    out_jsonl = tmp_path / "suite.jsonl"
    summary = ab_suite.run_ab_suite(
        ["10a-sql-sqlite-ledger"],
        ["baseline", "treatment"],
        [0],
        f"{sys.executable} {agent}",
        model_id="mock-inkling-v1",
        provider="local",
        out_path=out_jsonl,
        # The stub copies grader files, so it needs the uncontained mode.
        isolation="home",
        allow_host_repo_access=True,
        root=REPO_ROOT,
    )
    assert summary["total_records"] == 2
    assert summary["paired_uplift"][0]["wins"] == 1
    assert len(out_jsonl.read_text(encoding="utf-8").splitlines()) == 2


def test_run_ab_suite_max_repairs_zero_records_first_attempt(tmp_path: Path) -> None:
    faulty_dir = REPO_ROOT / "evals" / "tasks" / "10a-sql-sqlite-ledger" / "faulty"
    calls = tmp_path / "calls.txt"
    agent = tmp_path / "faulty_agent.py"
    agent.write_text(
        f"import shutil\nfrom pathlib import Path\nws = Path.cwd()\n"
        f"with open({str(calls)!r}, 'a') as fh:\n    fh.write('x')\n"
        f"for f in ('up.sql', 'down.sql', 'query.sql'):\n"
        f"    shutil.copy2(Path({str(faulty_dir)!r}) / 'sql' / f, ws / 'sql' / f)\n",
        encoding="utf-8",
    )
    out_jsonl = tmp_path / "suite.jsonl"
    ab_suite.run_ab_suite(
        ["10a-sql-sqlite-ledger"],
        ["baseline"],
        [0],
        f"{sys.executable} {agent}",
        model_id="mock-inkling-v1",
        provider="local",
        out_path=out_jsonl,
        max_repairs=0,
        # The stub copies grader files, so it needs the uncontained mode.
        isolation="home",
        allow_host_repo_access=True,
        root=REPO_ROOT,
    )
    rec = json.loads(out_jsonl.read_text(encoding="utf-8").splitlines()[0])
    assert calls.read_text(encoding="utf-8") == "x"
    assert rec["repair_iterations"] == 0
    assert rec["gates"]["G4_tests"]["status"] == "FAIL"


def test_run_ab_suite_cli_parses_max_repairs() -> None:
    args = ab_suite.build_parser().parse_args(
        [
            "--tasks",
            "19-python-word-rank",
            "--agent-cmd",
            "agent",
            "--model-id",
            "m",
            "--provider",
            "p",
            "--out",
            "o.jsonl",
            "--max-repairs",
            "0",
        ]
    )
    assert args.max_repairs == 0
    with pytest.raises(SystemExit):
        ab_suite.build_parser().parse_args(
            [
                "--tasks",
                "t",
                "--agent-cmd",
                "a",
                "--model-id",
                "m",
                "--provider",
                "p",
                "--out",
                "o",
                "--max-repairs",
                "4",
            ]
        )


def _provision_cli(workspace: Path, arm: str, *extra: str) -> str:
    """Provision task 01 through the real CLI and return its ``GATES.md``."""
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "run-eval.py"),
            "--task",
            "01-python-ledger-cli",
            "--arm",
            arm,
            "--workspace",
            str(workspace),
            *extra,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return (workspace / "GATES.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("arm", ["baseline", "baseline-retry"])
def test_minimal_baseline_gates_keep_the_contract_only(
    tmp_path: Path, arm: str
) -> None:
    gates = _provision_cli(tmp_path / "ws", arm, "--baseline-gates-mode", "minimal")

    assert "- `src/ledger_cli.py`" in gates  # required file
    assert "python3 -m py_compile src/ledger_cli.py" in gates  # build
    assert "pytest -v -s tests" in gates  # the builder's own tests
    assert "ruff" not in gates
    assert "mypy" not in gates
    assert "Banned" not in gates
    assert "float" not in gates


def test_minimal_mode_leaves_the_treatment_gates_whole(tmp_path: Path) -> None:
    full = _provision_cli(tmp_path / "a", "treatment")
    minimal = _provision_cli(
        tmp_path / "b", "treatment", "--baseline-gates-mode", "minimal"
    )

    assert minimal == full
    assert "Banned Unsafe Patterns" in full


def test_bundle_links_are_resolved_without_reading_the_host(tmp_path: Path) -> None:
    # A bundle folder whose path happens to be a symlink on this host.
    (tmp_path / "real").mkdir()
    (tmp_path / "alias").symlink_to(tmp_path / "real")
    folder = Path(*(tmp_path / "alias").parts[1:])

    text = runner._sanitize_bundle_markdown(
        "[a](other.md#part) [b](./sub/../other.md) [c](../gone.md)\n",
        rel_path=folder / "page.md",
        bundled_paths=frozenset({folder / "other.md"}),
    )

    assert text == "[a](other.md#part) [b](./sub/../other.md) `c`\n"
