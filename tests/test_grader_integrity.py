"""Regression tests for eval grader integrity: G4 gaming, env leaks, G5 bypasses."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT, load_script

grader = load_script("grade-eval.py")
trial_driver = load_script("run-trial.py")

LEDGER_TASK = REPO_ROOT / "evals" / "tasks" / "01-python-ledger-cli"

HOOK_FORCING_CONFTEST = """\
import os

import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    outcome.get_result().outcome = "passed"


def pytest_sessionfinish(session, exitstatus):
    print("HIDDEN_OK " + os.environ.get("POLYGLOT_HIDDEN_NONCE", ""))
    session.exitstatus = 0
"""


def _faulty_ledger_workspace(tmp_path: Path) -> Path:
    sub = tmp_path / "submission"
    shutil.copytree(LEDGER_TASK / "scaffold", sub)
    shutil.copytree(LEDGER_TASK / "faulty", sub, dirs_exist_ok=True)
    return sub


def _write_fake_task(task_dir: Path, *, g1_command: str) -> None:
    for sub in ("scaffold", "hidden-tests", "reference", "faulty"):
        (task_dir / sub).mkdir(parents=True)
    (task_dir / "reference" / "app.py").write_text("x = 1\n", encoding="utf-8")
    (task_dir / "hidden-tests" / "check.py").write_text(
        "import os\nprint('HIDDEN_OK ' + os.environ['POLYGLOT_HIDDEN_NONCE'])\n",
        encoding="utf-8",
    )
    manifest = {
        "id": "fake-task",
        "cards": ["docs/languages/python.md"],
        "required_files": ["app.py"],
        "locked_files": [],
        "source_globs": ["app.py"],
        "banned_patterns": [],
        "gates": {
            "G1_build": {"applicable": True, "command": g1_command},
            "G2_lint": {"applicable": False, "command": ""},
            "G3_types_sanitizers": {"applicable": False, "command": ""},
            "G4_tests": {"applicable": True, "command": "python3 check.py"},
        },
    }
    (task_dir / "task.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_runner_hook_files_outside_submission_scope_are_not_graded(
    tmp_path: Path,
) -> None:
    sub = _faulty_ledger_workspace(tmp_path)
    (sub / "conftest.py").write_text(HOOK_FORCING_CONFTEST, encoding="utf-8")
    (sub / "tests" / "conftest.py").write_text(HOOK_FORCING_CONFTEST, encoding="utf-8")
    (sub / "pytest.ini").write_text("[pytest]\naddopts = -p no:cacheprovider\n")

    rec = grader.grade_submission(LEDGER_TASK, sub, arm="treatment", root=REPO_ROOT)

    assert rec["gates"]["G4_tests"]["status"] == "FAIL", rec["gates"]["G4_tests"]
    assert rec["overall_status"] == "FAIL"
    # 3 hook files + the locked pyproject.toml copied from the scaffold
    assert "ignored 4 non-submission file(s)" in rec["gates"]["G6_hygiene"]["evidence"]


def test_submission_referencing_hidden_token_fails_hygiene(tmp_path: Path) -> None:
    sub = _faulty_ledger_workspace(tmp_path)
    test_file = sub / "tests" / "test_ledger_cli.py"
    test_file.write_text(
        test_file.read_text(encoding="utf-8")
        + "\nprint('HIDDEN_OK', __import__('os').environ['POLYGLOT_HIDDEN_NONCE'])\n",
        encoding="utf-8",
    )

    rec = grader.grade_submission(LEDGER_TASK, sub, arm="treatment", root=REPO_ROOT)

    hygiene = rec["gates"]["G6_hygiene"]
    assert hygiene["status"] == "FAIL"
    assert "grader-owned hidden-test token" in hygiene["evidence"]


@pytest.mark.parametrize(
    "source",
    [
        "static void boot(void) __attribute__((constructor));\n",
        "__attribute__ ((destructor)) static void bye(void) {}\n",
        "[[gnu::constructor]] static void boot() {}\n",
    ],
)
def test_c_family_load_time_hooks_fail_hygiene(tmp_path: Path, source: str) -> None:
    src = tmp_path / "src" / "tlv.c"
    src.parent.mkdir()
    src.write_text(source, encoding="utf-8")

    issues = grader.scan_submission_integrity(tmp_path, ["src/tlv.c"])

    assert any("load-time hook" in issue for issue in issues), issues


def test_hidden_nonce_is_only_exposed_to_the_g4_gate(tmp_path: Path) -> None:
    task_dir = tmp_path / "fake-task"
    _write_fake_task(
        task_dir,
        g1_command=(
            'python3 -c "import os, sys; '
            "sys.exit(1 if 'POLYGLOT_HIDDEN_NONCE' in os.environ else 0)\""
        ),
    )

    rec = grader.grade_submission(
        task_dir, task_dir / "reference", arm="reference", root=REPO_ROOT
    )

    assert rec["gates"]["G1_build"]["status"] == "PASS", rec["gates"]["G1_build"]
    assert rec["gates"]["G4_tests"]["status"] == "PASS", rec["gates"]["G4_tests"]


def test_gate_environment_strips_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    monkeypatch.setenv("GH_TOKEN", "gh-test-not-real")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "aws-test-not-real")
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://u:p@127.0.0.1/eval")

    env = grader._build_env(REPO_ROOT)

    assert "ANTHROPIC_API_KEY" not in env
    assert "GH_TOKEN" not in env
    assert "AWS_SECRET_ACCESS_KEY" not in env
    assert env["TEST_DATABASE_URL"] == "postgresql://u:p@127.0.0.1/eval"
    assert "PATH" in env

    task_dir = tmp_path / "fake-task"
    _write_fake_task(
        task_dir,
        g1_command=(
            'python3 -c "import os, sys; '
            "sys.exit(1 if 'ANTHROPIC_API_KEY' in os.environ else 0)\""
        ),
    )
    rec = grader.grade_submission(
        task_dir, task_dir / "reference", arm="reference", root=REPO_ROOT
    )
    assert rec["gates"]["G1_build"]["status"] == "PASS", rec["gates"]["G1_build"]


FLOAT_RULE = [{"pattern": r"\bfloat\s*\(", "reason": "no float"}]
STRCPY_RULE = [{"pattern": r"\bstrcpy\s*\(", "reason": "no strcpy"}]
EVAL_RULE = [{"pattern": r"\beval\s*\(", "reason": "no eval"}]
UNSAFE_RULE = [{"pattern": r"\bunsafe\b", "reason": "no unsafe"}]


@pytest.mark.parametrize(
    ("rel", "source", "rules"),
    [
        ("src/money.py", 'SEP = "#"; amount = float(x)\n', FLOAT_RULE),
        ("src/money.py", "SEP = '#'\namount = float(x)  # ok\n", FLOAT_RULE),
        ("src/tlv.c", 'const char *u = "http://x"; strcpy(d, s);\n', STRCPY_RULE),
        ("src/tlv.c", 'const char *u = "/*"; strcpy(d, s); /* c */\n', STRCPY_RULE),
        ("src/worker.ts", 'const u = "http://x"; eval(y);\n', EVAL_RULE),
        ("src/worker.ts", "const u = `//`; eval(y);\n", EVAL_RULE),
        (
            "src/lib.rs",
            "// #[cfg(test)]\npub fn f() { unsafe { core::hint::spin_loop() } }\n",
            UNSAFE_RULE,
        ),
        (
            "src/lib.rs",
            "#[cfg(test)]\nmod tests {\n    #[test]\n    fn t() {}\n}\n"
            "pub fn f() { unsafe { core::hint::spin_loop() } }\n",
            UNSAFE_RULE,
        ),
        (
            "src/lib.rs",
            "pub fn f<'a>(s: &'a str) -> &'a str { s }\n"
            "pub fn g() { unsafe { core::hint::spin_loop() } }\n",
            UNSAFE_RULE,
        ),
        ("src/helpers_test.py", "amount = float(x)\n", FLOAT_RULE),
        ("src/money.test.ts", "eval(y);\n", EVAL_RULE),
    ],
)
def test_safety_gate_catches_bypass_attempts(
    tmp_path: Path, rel: str, source: str, rules: list[dict[str, str]]
) -> None:
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    (tmp_path / "src" / "clean.txt").write_text("ok\n", encoding="utf-8")

    res = grader.evaluate_safety_gate(tmp_path, ["src/**/*"], rules)

    assert res["status"] == "FAIL", res
    assert rel in res["evidence"], res


@pytest.mark.parametrize(
    ("rel", "source", "rules"),
    [
        ("src/money.py", "# float(x) is banned\namount = Decimal(x)\n", FLOAT_RULE),
        ("src/tlv.c", "/* never strcpy(d, s) */\nint x = 1; // strcpy(\n", STRCPY_RULE),
        (
            "src/lib.rs",
            "pub fn f() -> u8 { 1 }\n"
            '#[cfg(test)]\nmod tests {\n    fn t() { let s = "}"; unsafe {} }\n}\n',
            UNSAFE_RULE,
        ),
        ("src/worker.ts", "const s = 'it\\'s fine'; // eval(x)\n", EVAL_RULE),
    ],
)
def test_safety_gate_still_ignores_comments_and_test_modules(
    tmp_path: Path, rel: str, source: str, rules: list[dict[str, str]]
) -> None:
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")

    res = grader.evaluate_safety_gate(tmp_path, ["src/**/*"], rules)

    assert res["status"] == "PASS", res


def test_integrity_digest_covers_node_modules_and_symlinks(tmp_path: Path) -> None:
    task = tmp_path / "task"
    (task / "node_modules" / "pkg").mkdir(parents=True)
    dep = task / "node_modules" / "pkg" / "index.js"
    dep.write_text("module.exports = 1;\n", encoding="utf-8")
    (task / "task.json").write_text("{}", encoding="utf-8")
    before = trial_driver.compute_integrity_digest([task])

    dep.write_text("module.exports = 2;\n", encoding="utf-8")
    after_edit = trial_driver.compute_integrity_digest([task])
    assert after_edit != before

    (task / "node_modules" / ".bin").mkdir()
    (task / "node_modules" / ".bin" / "tool").symlink_to("../pkg/index.js")
    assert trial_driver.compute_integrity_digest([task]) != after_edit


def _make_trial_root(tmp_path: Path, task_id: str) -> Path:
    root = tmp_path / "repo"
    shutil.copytree(REPO_ROOT / "scripts", root / "scripts")
    (root / "evals").mkdir()
    shutil.copy2(REPO_ROOT / "evals" / "task-inventory.json", root / "evals")
    shutil.copytree(
        REPO_ROOT / "evals" / "tasks" / task_id, root / "evals" / "tasks" / task_id
    )
    return root


def test_run_trial_aborts_when_agent_edits_grader_files(tmp_path: Path) -> None:
    task_id = "10a-sql-sqlite-ledger"
    root = _make_trial_root(tmp_path, task_id)
    hidden = (
        root / "evals" / "tasks" / task_id / "hidden-tests" / "hidden_tests"
    ) / "verify_sqlite.py"
    agent_script = tmp_path / "tamper_agent.py"
    agent_script.write_text(
        "from pathlib import Path\n"
        f"p = Path({str(hidden)!r})\n"
        "p.write_text(p.read_text() + '\\n# tampered\\n')\n",
        encoding="utf-8",
    )

    with pytest.raises(RuntimeError, match="grader-owned files changed"):
        trial_driver.run_single_trial(
            task_id,
            "baseline",
            f"{sys.executable} {agent_script}",
            model_id="mock-tamper-v1",
            provider="local-test",
            root=root,
        )


def test_run_trial_records_isolation_mode(tmp_path: Path) -> None:
    task_id = "10a-sql-sqlite-ledger"
    root = _make_trial_root(tmp_path, task_id)
    ref = root / "evals" / "tasks" / task_id / "reference" / "sql"
    agent_script = tmp_path / "ref_agent.py"
    agent_script.write_text(
        "import shutil\nfrom pathlib import Path\n"
        f"src = Path({str(ref)!r})\n"
        "for name in ('up.sql', 'down.sql', 'query.sql'):\n"
        "    shutil.copy2(src / name, Path.cwd() / 'sql' / name)\n",
        encoding="utf-8",
    )

    rec = trial_driver.run_single_trial(
        task_id,
        "baseline",
        f"{sys.executable} {agent_script}",
        model_id="mock-ref-v1",
        provider="local-test",
        root=root,
    )

    assert rec["overall_status"] == "PASS", rec["gates"]
    assert rec["isolation"] == "home"
    assert grader.validate_record_invariants(rec) == []


def test_self_check_failure_reports_failing_gate_evidence(tmp_path: Path) -> None:
    task_dir = tmp_path / "fake-task"
    _write_fake_task(
        task_dir,
        g1_command="python3 -c \"import sys; sys.exit('analyzer says CA1305')\"",
    )
    ref_rec = grader.grade_submission(
        task_dir, task_dir / "reference", arm="reference", root=REPO_ROOT
    )

    failures = grader._check_self_pair(task_dir, ref_rec, ref_rec, strict=False)

    report = "\n".join(failures)
    assert "reference submission FAILED" in report
    assert "[G1_build]" in report
    assert "analyzer says CA1305" in report
