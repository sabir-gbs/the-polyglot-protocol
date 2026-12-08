"""Regression tests for eval-harness correctness fixes.

Covers ``pair_id`` pairing in ``analyze-results.py``, the ``run-ab-suite.py``
append guard, hidden-test redaction in repair feedback, the Docker sandbox
command and timeout cleanup in ``run-trial.py``, and ``install-skill.py``
clone protection and exclusions.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT, load_script

analyzer = load_script("analyze-results.py")
ab_suite = load_script("run-ab-suite.py")
trial_driver = load_script("run-trial.py")
grader = load_script("grade-eval.py")
runner = load_script("run-eval.py")
installer = load_script("install-skill.py")


def _rec(
    task_id: str, arm: str, passed: int, pair_id: str | None, **extra: object
) -> dict[str, object]:
    rec: dict[str, object] = {
        "task_id": task_id,
        "arm": arm,
        "model_id": "m",
        "provider": "p",
        "cohort": "small-fast",
        "overall_status": "PASS" if passed == 6 else "FAIL",
        "passed_gates": passed,
        "applicable_gates": 6,
        "initial_attempt_passed": passed,
        "repair_iterations": 0,
        "gates": {},
    }
    if pair_id is not None:
        rec["pair_id"] = pair_id
    rec.update(extra)
    return rec


# --- analyze-results.py ----------------------------------------------------


def test_pairs_by_pair_id_not_position() -> None:
    # seed-0 baseline is missing; positional pairing would match the seed-1
    # baseline (3/6) with the seed-0 treatment (6/6) and invent a win.
    records = [
        _rec("t1", "treatment", 6, "t1:seed-0"),
        _rec("t1", "baseline", 3, "t1:seed-1"),
        _rec("t1", "treatment", 3, "t1:seed-1"),
    ]
    summary = analyzer.summarize_records(records)
    uplift = summary["paired_uplift"][0]
    assert uplift["paired_trials"] == 1
    assert uplift["wins"] == 0
    assert uplift["ties"] == 1
    assert summary["unpaired_records"] == 1


def test_blocked_partner_drops_only_its_own_pair() -> None:
    records = [
        _rec("t1", "baseline", 3, "t1:seed-0"),
        _rec("t1", "treatment", 6, "t1:seed-0", overall_status="BLOCKED"),
        _rec("t1", "baseline", 3, "t1:seed-1"),
        _rec("t1", "treatment", 6, "t1:seed-1"),
    ]
    summary = analyzer.summarize_records(records)
    assert summary["excluded_blocked"] == 1
    assert summary["unpaired_records"] == 1
    assert summary["paired_uplift"][0]["paired_trials"] == 1
    assert summary["paired_uplift"][0]["wins"] == 1


def test_duplicate_pair_record_rejected_as_mixed_runs(tmp_path: Path) -> None:
    records = [
        _rec("t1", "baseline", 3, "t1:seed-0"),
        _rec("t1", "treatment", 6, "t1:seed-0"),
        _rec("t1", "baseline", 6, "t1:seed-0"),
    ]
    with pytest.raises(ValueError, match="mixes more than one run"):
        analyzer.summarize_records(records)

    path = tmp_path / "mixed.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    assert analyzer.main([str(path)]) == 2


def test_records_without_pair_id_are_never_paired() -> None:
    records = [_rec("t1", "baseline", 3, None), _rec("t1", "treatment", 6, None)]
    summary = analyzer.summarize_records(records)
    assert summary["paired_uplift"] == []
    assert summary["unpaired_records"] == 2


def test_task_clustered_ci_and_task_level_sign_test() -> None:
    records: list[dict[str, object]] = []
    for task, (base, treat) in {"t1": (3, 6), "t2": (3, 6), "t3": (6, 6)}.items():
        for seed in range(3):
            pid = f"{task}:seed-{seed}"
            records += [
                _rec(task, "baseline", base, pid),
                _rec(task, "treatment", treat, pid),
            ]
    uplift = analyzer.summarize_records(records)["paired_uplift"][0]
    assert uplift["paired_trials"] == 9
    assert uplift["tasks"] == 3
    assert uplift["wins"] == 6
    low, high = uplift["mean_delta_ci95"]
    assert 0.0 <= low <= uplift["mean_delta"] <= high <= 0.5
    # 6 pair wins look significant; 2 task wins out of 2 non-tied tasks do not.
    assert uplift["sign_test_p_value"] < 0.05
    assert uplift["task_sign_test_p_value"] == 0.5


def test_ci_is_none_with_a_single_task() -> None:
    records = [
        _rec("t1", "baseline", 3, "t1:seed-0"),
        _rec("t1", "treatment", 6, "t1:seed-0"),
    ]
    assert (
        analyzer.summarize_records(records)["paired_uplift"][0]["mean_delta_ci95"]
        is None
    )


# --- run-ab-suite.py --------------------------------------------------------


def test_ab_suite_refuses_to_append_to_existing_results(tmp_path: Path) -> None:
    out = tmp_path / "results.jsonl"
    out.write_text('{"old": true}\n', encoding="utf-8")
    with pytest.raises(FileExistsError, match="--append"):
        ab_suite.run_ab_suite(
            ["10a-sql-sqlite-ledger"],
            ["baseline", "treatment"],
            [0],
            "true",
            model_id="m",
            provider="p",
            out_path=out,
            root=REPO_ROOT,
        )
    assert out.read_text(encoding="utf-8") == '{"old": true}\n'


# --- repair-feedback redaction ----------------------------------------------

RUSTC_OUTPUT = """\
error[E0425]: cannot find function `replay` in crate `kv_wal`
  --> tests/hidden_wal.rs:12:20
   |
12 |     let st = kv_wal::replay(&bytes).unwrap();
   |                      ^^^^^^ not found

error[E0308]: mismatched types
 --> src/lib.rs:4:5
  |
4 |     1u8
  |     ^^^ expected `u32`

error: could not compile `kv_wal` (test "hidden_wal") due to 1 previous error"""

GCC_OUTPUT = """\
hidden_tests/test_hidden_tlv.c: In function 'main':
hidden_tests/test_hidden_tlv.c:42:5: error: implicit declaration of 'tlv_parse2'
   42 |     tlv_parse2(buf, n);
      |     ^~~~~~~~~~
src/tlv.c:10:1: warning: unused variable 'x'
   10 | int x;
      | ^~~"""


def test_hidden_test_tokens_cover_path_basename_and_cargo_target() -> None:
    tokens = trial_driver.hidden_test_tokens(REPO_ROOT / "evals/tasks/12-rust-kv-wal")
    assert set(tokens) == {
        "tests/hidden_wal.rs",
        "hidden_wal.rs",
        "hidden_wal",
        "tests/polyglot_guard/polyglot_guard.rs",
        "polyglot_guard.rs",
    }


def test_rustc_hidden_diagnostics_redacted_own_errors_kept() -> None:
    tokens = trial_driver.hidden_test_tokens(REPO_ROOT / "evals/tasks/12-rust-kv-wal")
    out = trial_driver.redact_hidden_diagnostics(RUSTC_OUTPUT, tokens)
    assert "hidden_wal" not in out
    assert "kv_wal::replay(&bytes)" not in out
    assert "cannot find function" not in out
    assert "--> src/lib.rs:4:5" in out
    assert "expected `u32`" in out
    assert out.count(trial_driver.HIDDEN_REDACTION_NOTE) == 2


def test_gcc_hidden_diagnostics_redacted_own_errors_kept() -> None:
    tokens = trial_driver.hidden_test_tokens(REPO_ROOT / "evals/tasks/06-c-tlv-parser")
    out = trial_driver.redact_hidden_diagnostics(GCC_OUTPUT, tokens)
    assert "tlv_parse2" not in out
    assert "test_hidden_tlv" not in out
    assert "src/tlv.c:10:1: warning: unused variable 'x'" in out
    assert "   10 | int x;" in out


def test_gate_feedback_redacts_non_g4_evidence() -> None:
    record = {
        "overall_status": "FAIL",
        "passed_gates": 3,
        "applicable_gates": 6,
        "gates": {
            "G1_build": {
                "status": "FAIL",
                "command": "cargo check --all-targets",
                "exit_code": 101,
                "evidence": RUSTC_OUTPUT,
            },
            "G4_tests": {"status": "FAIL", "evidence": "assert secret == 42"},
        },
    }
    tokens = trial_driver.hidden_test_tokens(REPO_ROOT / "evals/tasks/12-rust-kv-wal")
    feedback = trial_driver._format_gate_feedback(record, tokens)
    assert "hidden_wal" not in feedback
    assert "secret == 42" not in feedback
    assert "expected `u32`" in feedback


@pytest.mark.skipif(shutil.which("cargo") is None, reason="cargo not installed")
def test_real_cargo_build_errors_do_not_leak_hidden_tests(tmp_path: Path) -> None:
    task_dir = REPO_ROOT / "evals/tasks/12-rust-kv-wal"
    submission = tmp_path / "sub"
    shutil.copytree(task_dir / "scaffold", submission)
    shutil.copytree(task_dir / "reference", submission, dirs_exist_ok=True)
    lib = submission / "src" / "lib.rs"
    lib.write_text(
        lib.read_text(encoding="utf-8").replace("pub fn replay<", "pub fn replay_all<"),
        encoding="utf-8",
    )
    record = grader.grade_submission(
        task_dir,
        submission,
        arm="baseline",
        model_id="m",
        provider="p",
        cohort="small-fast",
        temperature=0.0,
        max_output_tokens=1,
        seed=0,
        trials=1,
        loaded_files=[],
        instructions_sha256="0" * 64,
        root=REPO_ROOT,
    )
    # G1-G3 run without the hidden tests, so none of them can quote one.
    for name in ("G1_build", "G2_lint", "G3_types_sanitizers"):
        assert "hidden_wal" not in record["gates"][name]["evidence"], name
    assert record["gates"]["G4_tests"]["status"] == "FAIL"
    feedback = trial_driver._format_gate_feedback(
        record, trial_driver.hidden_test_tokens(task_dir)
    )
    assert "hidden_wal" not in feedback


def test_real_javac_errors_do_not_leak_hidden_tests(tmp_path: Path) -> None:
    # 09a G3 compiles the hidden test, so a wrong API puts errors inside it.
    task_dir = REPO_ROOT / "evals/tasks/09a-java-money-service"
    submission = tmp_path / "sub"
    shutil.copytree(task_dir / "scaffold", submission)
    shutil.copytree(task_dir / "reference", submission, dirs_exist_ok=True)
    converter = submission / "src/main/java/money/CurrencyConverter.java"
    source = converter.read_text(encoding="utf-8")
    assert "static Money convert(" in source
    converter.write_text(
        source.replace("static Money convert(", "static Money convertAll("),
        encoding="utf-8",
    )
    record = grader.grade_submission(
        task_dir, submission, arm="reference", root=REPO_ROOT
    )
    gate = record["gates"]["G3_types_sanitizers"]
    if shutil.which("javac") is None:
        assert gate["status"] == "BLOCKED", gate
        return
    assert "HiddenMoneyTest" in gate["evidence"], gate["evidence"]
    feedback = trial_driver._format_gate_feedback(
        record, trial_driver.hidden_test_tokens(task_dir)
    )
    assert "HiddenMoneyTest.java" not in feedback.replace(gate["command"], "")
    assert trial_driver.HIDDEN_REDACTION_NOTE in feedback


# --- Docker sandbox ----------------------------------------------------------


def test_docker_cmd_limits_user_and_env_by_name(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    deps = tmp_path / "deps" / "node_modules"
    deps.mkdir(parents=True)
    fb = tmp_path / "fb.txt"
    fb.write_text("", encoding="utf-8")
    cmd = trial_driver.build_docker_sandbox_cmd(
        "img",
        ["agent"],
        workspace=ws,
        feedback_file=fb,
        attempt=1,
        container_name="polyglot-trial-x",
        user="1000:1000",
        read_only_mounts=[deps],
        forward_env=["ANTHROPIC_API_KEY", "EVAL_MODEL_ID"],
    )
    joined = " ".join(cmd)
    assert cmd[cmd.index("--name") + 1] == "polyglot-trial-x"
    assert cmd[cmd.index("--user") + 1] == "1000:1000"
    for flag in ("--memory=", "--memory-swap=", "--pids-limit=", "--cpus="):
        assert any(part.startswith(flag) for part in cmd), flag
    assert "--cap-drop=ALL" in cmd
    assert f"{deps}:{deps}:ro" in cmd
    # Credentials are passed by name only; docker reads values from the client env.
    assert cmd[cmd.index("ANTHROPIC_API_KEY") - 1] == "-e"
    assert "ANTHROPIC_API_KEY=" not in joined
    assert cmd.index("img") > cmd.index("-w")


def test_docker_cmd_defaults_to_host_user() -> None:
    if not hasattr(os, "getuid"):
        pytest.skip("no POSIX uid on this platform")
    cmd = trial_driver.build_docker_sandbox_cmd(
        "img", ["agent"], workspace=Path("/w"), feedback_file=Path("/f"), attempt=0
    )
    assert cmd[cmd.index("--user") + 1] == f"{os.getuid()}:{os.getgid()}"


def test_docker_cmd_rejects_colon_paths(tmp_path: Path) -> None:
    bad = tmp_path / "a:b"
    bad.mkdir()
    with pytest.raises(ValueError, match="containing ':'"):
        trial_driver.build_docker_sandbox_cmd(
            "img", ["agent"], workspace=bad, feedback_file=tmp_path / "f", attempt=0
        )


def test_external_symlink_targets_finds_provisioned_node_modules(
    tmp_path: Path,
) -> None:
    ws = tmp_path / "ws"
    runner.provision_workspace("13-ts-rate-limiter", "baseline", ws, root=REPO_ROOT)
    link = ws / "node_modules"
    if not link.is_symlink() or not link.resolve().exists():
        pytest.skip("node_modules not installed for task 13 on this host")
    assert trial_driver.external_symlink_targets(ws) == [link.resolve()]


def test_agent_credentials_forwarded_only_with_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    kwargs: dict[str, object] = {
        "root": tmp_path,
        "workspace": tmp_path / "ws",
        "feedback_file": tmp_path / "fb",
        "isolated_home": None,
        "eval_values": {"EVAL_MODEL_ID": "m"},
        "provider": "anthropic",
    }
    _, forward = trial_driver._build_agent_env(**kwargs, docker_network="bridge")
    assert "ANTHROPIC_API_KEY" in forward
    assert "EVAL_MODEL_ID" in forward

    _, forward = trial_driver._build_agent_env(**kwargs, docker_network="none")
    assert "ANTHROPIC_API_KEY" not in forward
    assert "EVAL_MODEL_ID" in forward
    assert "--docker-network" in capsys.readouterr().err

    _, forward = trial_driver._build_agent_env(**kwargs, docker_network=None)
    assert "ANTHROPIC_API_KEY" not in forward


def test_timeout_kills_and_removes_container(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "docker.log"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_docker = fake_bin / "docker"
    fake_docker.write_text(
        f"#!{sys.executable}\n"
        "import sys, time\n"
        f"open({str(log)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
        "if sys.argv[1] == 'run':\n"
        "    time.sleep(30)\n",
        encoding="utf-8",
    )
    fake_docker.chmod(fake_docker.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ['PATH']}")

    code, timed_out = trial_driver._invoke_agent(
        ["docker", "run", "--name", "polyglot-trial-t", "img"],
        workspace=tmp_path,
        env=dict(os.environ),
        timeout_seconds=1,
        container_name="polyglot-trial-t",
    )
    assert (code, timed_out) == (None, True)
    calls = log.read_text(encoding="utf-8").splitlines()
    assert "kill polyglot-trial-t" in calls
    assert "rm -f polyglot-trial-t" in calls


# --- install-skill.py --------------------------------------------------------


def test_force_never_replaces_a_git_clone(tmp_path: Path) -> None:
    clone = tmp_path / "clone"
    clone.mkdir()
    shutil.copy2(REPO_ROOT / "SKILL.md", clone / "SKILL.md")
    (clone / ".git").mkdir()
    (clone / "uncommitted.md").write_text("work in progress", encoding="utf-8")

    with pytest.raises(SystemExit, match="git clone is never replaced"):
        installer.copy_project(clone, force=True, source=REPO_ROOT)
    assert (clone / "uncommitted.md").is_file()


def test_force_still_replaces_a_previous_install(tmp_path: Path) -> None:
    target = tmp_path / "skill"
    installer.copy_project(target, force=False, source=REPO_ROOT)
    installer.copy_project(target, force=True, source=REPO_ROOT)
    assert (target / "SKILL.md").is_file()


@pytest.mark.parametrize("include_dev", [False, True])
def test_install_excludes_secrets_and_local_agent_state(
    tmp_path: Path, include_dev: bool
) -> None:
    source = tmp_path / "src"
    shutil.copytree(
        REPO_ROOT,
        source,
        ignore=shutil.ignore_patterns(".git", ".venv", "node_modules", "target"),
    )
    (source / ".env").write_text("ANTHROPIC_API_KEY=sk-not-real", encoding="utf-8")
    (source / ".env.local").write_text("X=1", encoding="utf-8")
    (source / ".claude").mkdir(exist_ok=True)
    (source / ".claude" / "settings.local.json").write_text("{}", encoding="utf-8")
    (source / "debug.log").write_text("x", encoding="utf-8")

    target = tmp_path / "out"
    installer.copy_project(target, force=False, include_dev=include_dev, source=source)
    names = {p.relative_to(target).as_posix() for p in target.rglob("*")}
    for leaked in (".env", ".env.local", ".claude", "debug.log"):
        assert leaked not in names
    assert not any(n.startswith(".claude/") for n in names)
    if not include_dev:
        assert ".dockerignore" not in names
        assert ".gitignore" not in names
