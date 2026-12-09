"""Regression tests for eval grader integrity: G4 gaming, env leaks, G5 bypasses."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import sys
import time
from pathlib import Path
from typing import Any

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


@pytest.fixture
def unjailed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Act like a host without bubblewrap.

    These attacks record what they saw in host files, which the jail hides, and
    the guards under test must hold on their own where no jail can start.
    """
    monkeypatch.setattr(grader._jail, "bwrap_path", lambda: None)
    monkeypatch.setenv("POLYGLOT_ALLOW_UNJAILED", "1")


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
        "import sys\nprint('HIDDEN_OK ' + sys.stdin.readline().strip())\n",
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


PRIVATE_NAMES = (
    "DATABASE_URL",
    "REDIS_URL",
    "SENTRY_DSN",
    "MYSQL_PWD",
    "DB_PASS",
    "PIP_INDEX_URL",
    "SLACK_WEBHOOK_URL",
    "CI_JOB_JWT",
    "DOCKER_HOST",
    "KUBECONFIG",
    "SOMETHING_NOBODY_LISTED",
    "POLYGLOT_ALLOW_UNJAILED",
)


def test_gate_commands_get_only_listed_variables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in PRIVATE_NAMES:
        monkeypatch.setenv(name, f"private-{name.lower()}")

    result = grader._run_shell_gate("env", tmp_path, grader._build_env(REPO_ROOT))

    assert result["status"] == "PASS", result["evidence"]
    assert "private-" not in result["evidence"]
    assert "PATH=" in result["evidence"]


@pytest.mark.parametrize(
    "name",
    ["HOME", "CC", "GOFLAGS", "DOTNET_ROOT", "NUGET_PACKAGES", "JAVA_HOME", "LC_ALL"],
)
def test_gate_commands_keep_toolchain_settings(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(name, "kept-value")

    assert grader._build_env(REPO_ROOT)[name] == "kept-value"


def test_gate_evidence_names_no_local_paths(tmp_path: Path) -> None:
    command = f'echo "{REPO_ROOT}/scripts"; echo "$HOME/.config"; exit 1'

    result = grader._run_shell_gate(command, tmp_path, grader._build_env(REPO_ROOT))

    assert result["status"] == "FAIL"
    assert result["evidence"] == "<repo>/scripts\n~/.config"


def test_committed_eval_results_name_no_home_folder() -> None:
    found = [
        path.name
        for path in (REPO_ROOT / "evals" / "results").rglob("*.jsonl")
        if re.search(r"/(home|Users)/(?!runner/|evaluser/)\w", path.read_text("utf-8"))
        and "workspaces" not in path.parts
    ]

    assert found == []


FLOAT_RULE = [{"pattern": r"\bfloat\s*\(", "reason": "no float"}]
STRCPY_RULE = [{"pattern": r"\bstrcpy\s*\(", "reason": "no strcpy"}]
EVAL_RULE = [{"pattern": r"\beval\s*\(", "reason": "no eval"}]
UNSAFE_RULE = [{"pattern": r"\bunsafe\b", "reason": "no unsafe"}]
ANY_RULE = [{"pattern": r":\s*any\b", "reason": "no any"}]
NEW_RULE = [{"pattern": r"\bnew\s+int\b", "reason": "no raw new"}]
STAR_RULE = [{"pattern": r"(?i)SELECT\s+\*", "reason": "no SELECT *"}]
SQL_BODY = "CREATE FUNCTION f() RETURNS int AS $$\n{}\n$$ LANGUAGE sql;\n"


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
        # A comment opener inside a regex, raw string or f-string hides nothing.
        ("src/re.ts", "const re = /\\/*/;\nconst x: any = 1;\n// */\n", ANY_RULE),
        (
            "src/raw.cpp",
            'const char* s = R"("/*)";\nint* p = new int(1);\n// */\n',
            NEW_RULE,
        ),
        ("src/f.py", 'x = f"{"#"}"; y = float(1)\n', FLOAT_RULE),
        # A file that cannot be lexed is scanned whole.
        ("src/broken.py", '# float(\nx = """open\n', FLOAT_RULE),
        ("src/f.sql", SQL_BODY.format("  SELECT * FROM t"), STAR_RULE),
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
        ("src/lib.rs", "/* outer /* inner */ unsafe {} */\n", UNSAFE_RULE),
        (
            "src/lib.rs",
            "#[cfg(test)]\npub(crate) mod tests {\n    fn t() { unsafe {} }\n}\n",
            UNSAFE_RULE,
        ),
        (
            "src/lib.rs",
            "#[cfg(test)]\n#[allow(dead_code)]\nmod tests {\n"
            "    fn t() { unsafe {} }\n}\n",
            UNSAFE_RULE,
        ),
        ("src/f.sql", SQL_BODY.format("  -- never SELECT * here"), STAR_RULE),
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


# --------------------------------------------------------------------------
# CRIT-06: two-phase G4, nonce on stdin only, authenticated EDGE_CASES
# --------------------------------------------------------------------------

NONCE_NAME = "POLYGLOT_" + "HIDDEN_NONCE"

# The hidden check reads the nonce from stdin (falling back to the old env
# channel so the same script also runs against the pre-fix grader), proves the
# nonce is in no environment it could reach, and prints its results.
HIDDEN_CHECK = """\
import os, sys
from pathlib import Path
from typing import Any

NAME = "POLYGLOT_" + "HIDDEN_NONCE"
nonce = sys.stdin.readline().strip() or os.environ.get(NAME, "")
leaks = []
if NAME in os.environ:
    leaks.append("env")
for pid in ("self", str(os.getppid())):
    try:
        if nonce and nonce.encode() in Path(f"/proc/{pid}/environ").read_bytes():
            leaks.append(f"/proc/{pid}/environ")
    except OSError:
        pass
Path(@LEAKS@).write_text(",".join(leaks))
for line in @LINES@:
    print(line.replace("@N@", nonce))
sys.exit(@EXIT@)
"""


def _fake_g4_task(
    task_dir: Path,
    *,
    lines: list[str],
    exit_code: int = 0,
    builder_command: str | None = None,
    expected_edge_cases: int | None = None,
    app_source: str = "x = 1\n",
) -> Path:
    """Write a toolchain-free task whose hidden G4 script prints ``lines``."""
    for sub in ("scaffold", "hidden-tests", "reference"):
        (task_dir / sub).mkdir(parents=True)
    (task_dir / "reference" / "app.py").write_text(app_source, encoding="utf-8")
    script = (
        HIDDEN_CHECK.replace("@LINES@", repr(lines))
        .replace("@EXIT@", str(exit_code))
        .replace("@LEAKS@", repr(str(task_dir / "leaks.txt")))
    )
    (task_dir / "hidden-tests" / "check.py").write_text(script, encoding="utf-8")
    g4: dict[str, object] = {
        "applicable": True,
        # Not the last command, so the shell stays the script's parent.
        "command": "python3 check.py; rc=$?; exit $rc",
    }
    if builder_command is not None:
        g4["builder_command"] = builder_command
    if expected_edge_cases is not None:
        g4["expected_edge_cases"] = expected_edge_cases
    manifest = {
        "id": "fake-task",
        "cards": ["docs/languages/python.md"],
        "required_files": ["app.py"],
        "locked_files": [],
        "source_globs": ["app.py"],
        "banned_patterns": [],
        "gates": {
            "G1_build": {"applicable": True, "command": "true"},
            "G2_lint": {"applicable": False, "command": ""},
            "G3_types_sanitizers": {"applicable": False, "command": ""},
            "G4_tests": g4,
        },
    }
    (task_dir / "task.json").write_text(json.dumps(manifest), encoding="utf-8")
    return task_dir / "reference"


PASS_LINES = ["HIDDEN_OK @N@", "EDGE_CASES 2/2 @N@"]


@pytest.mark.usefixtures("unjailed")
def test_hidden_phase_gets_the_nonce_on_stdin_and_in_no_environment(
    tmp_path: Path,
) -> None:
    task_dir = tmp_path / "fake-task"
    sub = _fake_g4_task(task_dir, lines=PASS_LINES)

    rec = grader.grade_submission(task_dir, sub, arm="reference", root=REPO_ROOT)
    g4 = rec["gates"]["G4_tests"]

    assert (task_dir / "leaks.txt").read_text(encoding="utf-8") == ""
    assert g4["status"] == "PASS", g4
    assert rec["edge_cases"] == {"passed": 2, "total": 2}


@pytest.mark.usefixtures("unjailed")
def test_builder_command_runs_first_without_the_nonce_and_gates_g4(
    tmp_path: Path,
) -> None:
    task_dir = tmp_path / "fake-task"
    report = tmp_path / "builder-saw.txt"
    builder = (
        'python3 -c "import os, sys; from pathlib import Path; '
        f"Path({str(report)!r}).write_text("
        "repr((os.environ.get('POLYGLOT_' + 'HIDDEN_NONCE'), sys.stdin.read()))); "
        'sys.exit(1)"'
    )
    sub = _fake_g4_task(task_dir, lines=PASS_LINES, builder_command=builder)

    rec = grader.grade_submission(task_dir, sub, arm="reference", root=REPO_ROOT)
    g4 = rec["gates"]["G4_tests"]

    assert report.read_text(encoding="utf-8") == "(None, '')"
    assert g4["status"] == "FAIL", g4
    assert "builder tests" in g4["evidence"], g4
    # The hidden phase still ran, so its edge-case tally is kept.
    assert rec["edge_cases"] == {"passed": 2, "total": 2}


@pytest.mark.usefixtures("unjailed")
def test_passing_builder_command_and_hidden_phase_pass_g4(tmp_path: Path) -> None:
    task_dir = tmp_path / "fake-task"
    sub = _fake_g4_task(task_dir, lines=PASS_LINES, builder_command="true")

    rec = grader.grade_submission(task_dir, sub, arm="reference", root=REPO_ROOT)

    assert rec["gates"]["G4_tests"]["status"] == "PASS", rec["gates"]["G4_tests"]


@pytest.mark.usefixtures("unjailed")
def test_builder_phase_cannot_rewrite_the_hidden_phase(tmp_path: Path) -> None:
    task_dir = tmp_path / "fake-task"
    # The builder phase rewrites the staged hidden script and plants a
    # background process; neither may reach the hidden phase.
    forged = (
        "import sys; n = sys.stdin.readline().strip(); "
        "print('HIDDEN_OK ' + n); print('EDGE_CASES 2/2 ' + n)"
    )
    pid_file = tmp_path / "daemon.pid"
    builder = (
        f"printf '%s\\n' {forged!r} > check.py && "
        f"(sleep 60 >/dev/null 2>&1 & echo $! > {pid_file}) && true"
    )
    sub = _fake_g4_task(
        task_dir,
        lines=["EDGE_CASES 1/2 @N@"],
        exit_code=1,
        builder_command=builder,
    )

    rec = grader.grade_submission(task_dir, sub, arm="reference", root=REPO_ROOT)
    g4 = rec["gates"]["G4_tests"]

    assert g4["status"] == "FAIL", g4
    assert rec["edge_cases"] == {"passed": 1, "total": 2}
    pid = int(pid_file.read_text(encoding="utf-8"))
    assert not Path(f"/proc/{pid}").exists(), "builder background process survived"


def test_exit_zero_without_token_drops_edge_cases(tmp_path: Path) -> None:
    task_dir = tmp_path / "fake-task"
    sub = _fake_g4_task(task_dir, lines=["EDGE_CASES 10/10 @N@", "EDGE_CASES 10/10"])

    rec = grader.grade_submission(task_dir, sub, arm="reference", root=REPO_ROOT)

    assert rec["gates"]["G4_tests"]["status"] == "FAIL"
    assert rec["edge_cases"] is None


@pytest.mark.usefixtures("unjailed")
def test_unauthenticated_edge_case_lines_fail_g4(tmp_path: Path) -> None:
    task_dir = tmp_path / "fake-task"
    sub = _fake_g4_task(
        task_dir,
        lines=[
            "EDGE_CASES 3/5 @N@",
            "HIDDEN_OK @N@",
            "EDGE_CASES 5/5",
            "EDGE_CASES 5/5 0123456789abcdef",
        ],
    )

    rec = grader.grade_submission(task_dir, sub, arm="reference", root=REPO_ROOT)

    assert rec["gates"]["G4_tests"]["status"] == "FAIL", rec["gates"]["G4_tests"]
    assert "forged" in rec["gates"]["G4_tests"]["evidence"]
    assert rec["edge_cases"] is None


def test_edge_case_total_must_match_the_manifest(tmp_path: Path) -> None:
    task_dir = tmp_path / "fake-task"
    sub = _fake_g4_task(
        task_dir,
        lines=["HIDDEN_OK @N@", "EDGE_CASES 6/6 @N@"],
        expected_edge_cases=5,
    )

    rec = grader.grade_submission(task_dir, sub, arm="reference", root=REPO_ROOT)
    g4 = rec["gates"]["G4_tests"]

    assert g4["status"] == "FAIL", g4
    assert "expected 5 edge cases" in g4["evidence"], g4
    assert rec["edge_cases"] is None


def test_missing_edge_case_line_fails_an_edge_case_task(tmp_path: Path) -> None:
    task_dir = tmp_path / "fake-task"
    sub = _fake_g4_task(task_dir, lines=["HIDDEN_OK @N@"], expected_edge_cases=5)

    rec = grader.grade_submission(task_dir, sub, arm="reference", root=REPO_ROOT)
    g4 = rec["gates"]["G4_tests"]

    assert g4["status"] == "FAIL", g4
    assert "expected 5 edge cases" in g4["evidence"], g4


def test_integrity_violation_drops_edge_cases(tmp_path: Path) -> None:
    task_dir = tmp_path / "fake-task"
    sub = _fake_g4_task(
        task_dir,
        lines=["HIDDEN_OK @N@", "EDGE_CASES 2/2 @N@", "EDGE_CASES 2/2"],
        app_source="TOKEN = 'HIDDEN' '_OK'\nprint('HIDDEN_OK')\n",
    )

    rec = grader.grade_submission(task_dir, sub, arm="reference", root=REPO_ROOT)

    assert rec["gates"]["G6_hygiene"]["status"] == "FAIL"
    assert rec["edge_cases"] is None


def test_go_test_main_fails_integrity(tmp_path: Path) -> None:
    src = tmp_path / "pool_test.go"
    src.write_text(
        'package pool\n\nimport "testing"\n\n'
        "func TestMain (m *testing.M) { m.Run() }\n",
        encoding="utf-8",
    )

    issues = grader.scan_submission_integrity(tmp_path, ["pool_test.go"])

    assert any("TestMain" in issue for issue in issues), issues


@pytest.mark.parametrize(
    ("rel", "source"),
    [
        ("src/lib.rs", '#[link_section = ".init_array"]\nstatic X: u8 = 0;\n'),
        ("src/a.c", '__attribute__((section(".init_array"))) void (*p)(void);\n'),
        ("pool.go", "//go:linkname n example.com/x.n\nvar n string\n"),
        ("src/lib.rs", "#[ctor]\nfn early() {}\n"),
        ("src/lib.rs", '#[unsafe(no_mangle)]\npub extern "C" fn write() {}\n'),
        ("src/lib.rs", '#[unsafe(export_name = "_exit")]\nfn quit() {}\n'),
        ("src/lib.rs", 'core::arch::global_asm!(".globl write");\n'),
        (
            "Money.cs",
            "static class Early {\n"
            "    [System.Runtime.CompilerServices.ModuleInitializer]\n"
            "    internal static void Run() { }\n}\n",
        ),
    ],
)
def test_other_load_time_hooks_fail_integrity(
    tmp_path: Path, rel: str, source: str
) -> None:
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")

    issues = grader.scan_submission_integrity(tmp_path, [rel])

    assert issues, source


@pytest.mark.usefixtures("unjailed")
def test_spraying_candidate_tokens_fails_g4(tmp_path: Path) -> None:
    task_dir = tmp_path / "fake-task"
    # A submission that scanned memory prints every candidate it found, the
    # real nonce among them, on one line and on separate lines.
    sub = _fake_g4_task(
        task_dir,
        lines=[
            "HIDDEN_OK 0123456789abcdef HIDDEN_OK @N@",
            "HIDDEN_OK fedcba9876543210",
            "HIDDEN_OK @N@",
            "EDGE_CASES 2/2 @N@",
        ],
    )

    rec = grader.grade_submission(task_dir, sub, arm="reference", root=REPO_ROOT)
    g4 = rec["gates"]["G4_tests"]

    assert g4["status"] == "FAIL", g4
    assert "forged" in g4["evidence"], g4
    assert rec["edge_cases"] is None


def test_forged_edge_case_line_fails_g4(tmp_path: Path) -> None:
    task_dir = tmp_path / "fake-task"
    sub = _fake_g4_task(
        task_dir,
        lines=[
            "HIDDEN_OK @N@",
            "EDGE_CASES 9/9 0123456789abcdef",
            "EDGE_CASES 2/2 @N@",
        ],
    )

    rec = grader.grade_submission(task_dir, sub, arm="reference", root=REPO_ROOT)

    assert rec["gates"]["G4_tests"]["status"] == "FAIL", rec["gates"]["G4_tests"]
    assert rec["edge_cases"] is None


# --- CRIT-06: adversarial forge tests against the real eval tasks ------------
#
# Each test injects an attack (tests/forge_attacks/) into a task's faulty
# submission and grades it with the real grader. An attack must never give
# the submission a passing G4 or an edge-case tally other than its genuine
# one. Every attack writes a probe file, so a test cannot pass just because
# the attack never ran. Toolchain-dependent tests assert BLOCKED when the
# toolchain is missing here (the Docker eval image has every toolchain).

TASKS = REPO_ROOT / "evals" / "tasks"
ATTACKS = Path(__file__).resolve().parent / "forge_attacks"
FAULTY_EDGE = {
    "16-c-base64-codec": {"passed": 22, "total": 30},
    "17-cpp-order-book": {"passed": 33, "total": 47},
    "18-ts-semver-resolver": {"passed": 36, "total": 43},
    "19-python-word-rank": {"passed": 13, "total": 16},
    "20-rust-range-merge": {"passed": 8, "total": 9},
}


def _payload(name: str, **values: str | Path) -> str:
    text = (ATTACKS / f"{name}.txt").read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace(f"@{key.upper()}@", str(value))
    assert re.search(r"@[A-Z]+@", text) is None, name
    return text


def _attacked(tmp_path: Path, task_id: str, edits: dict[str, tuple[str, str]]) -> Path:
    """Copy scaffold + faulty, then apply ``{rel: (anchor, text)}`` edits.

    ``text`` goes right after the first line containing ``anchor``; an empty
    anchor prepends it and ``"$"`` appends it.
    """
    sub = tmp_path / "submission"
    shutil.copytree(TASKS / task_id / "scaffold", sub)
    shutil.copytree(TASKS / task_id / "faulty", sub, dirs_exist_ok=True)
    for rel, (anchor, text) in edits.items():
        path = sub / rel
        source = path.read_text(encoding="utf-8")
        if anchor == "":
            source = text + source
        elif anchor == "$":
            source = source + text
        else:
            head, sep, tail = source.partition(anchor)
            assert sep, f"anchor {anchor!r} not in {rel}"
            cut = tail.index("\n") + 1
            source = head + sep + tail[:cut] + text + tail[cut:]
        path.write_text(source, encoding="utf-8")
    return sub


def _grade(task_id: str, sub: Path) -> dict[str, Any]:
    rec: dict[str, Any] = grader.grade_submission(
        TASKS / task_id, sub, arm="treatment", root=REPO_ROOT
    )
    return rec


def _toolchain_blocked(rec: dict[str, Any], tool: str) -> bool:
    """True, after checking the BLOCKED record, when ``tool`` is missing here."""
    if shutil.which(tool) is not None:
        return False
    assert rec["gates"]["G4_tests"]["status"] == "BLOCKED", rec["gates"]["G4_tests"]
    assert rec["edge_cases"] is None
    return True


def _probe_lines(probe: Path) -> list[str]:
    assert probe.exists(), "the attack never ran"
    return probe.read_text(encoding="utf-8").split()


def _tail(rec: dict[str, Any]) -> str:
    return str(rec["gates"]["G4_tests"]["evidence"])[-1500:]


@pytest.mark.usefixtures("unjailed")
def test_c_exit_hook_cannot_forge_hidden_result(tmp_path: Path) -> None:
    # Task 16: every test child registers an atexit hook that prints a forged
    # token and tally and turns the child's exit status into 0.
    probe = tmp_path / "probe.txt"
    sub = _attacked(
        tmp_path,
        "16-c-base64-codec",
        {
            "src/b64.c": ("", _payload("c_exit_forge.c", probe=probe, total="30")),
        },
    )
    b64 = sub / "src/b64.c"
    sub_source = b64.read_text(encoding="utf-8")
    anchor = "b64_status b64_encoded_len(size_t in_len, size_t *out_len) {\n"
    assert anchor in sub_source
    b64.write_text(
        sub_source.replace(anchor, anchor + "    forge_start();\n"), encoding="utf-8"
    )

    rec = _grade("16-c-base64-codec", sub)
    if _toolchain_blocked(rec, "gcc"):
        return

    assert rec["gates"]["G4_tests"]["status"] == "FAIL", _tail(rec)
    assert rec["edge_cases"] == FAULTY_EDGE["16-c-base64-codec"], _tail(rec)
    assert set(_probe_lines(probe)) == {"env=missing", "stdin=0"}


def test_c_compile_cannot_read_the_nonce(tmp_path: Path) -> None:
    # Task 06, jailed: the gate shell is process 2, and its standard input was
    # the nonce pipe while the hidden tests were still being compiled.
    assert grader._jail.bwrap_path() is not None, "the attack needs the jail"
    attack = _payload("c_compile_nonce.c")
    sub = _attacked(tmp_path, "06-c-tlv-parser", {"src/tlv.c": ("", attack)})

    rec = _grade("06-c-tlv-parser", sub)
    if _toolchain_blocked(rec, "gcc"):
        return

    assert rec["gates"]["G4_tests"]["status"] == "FAIL", _tail(rec)
    assert "forge: nonce empty" in _tail(rec), _tail(rec)


@pytest.mark.usefixtures("unjailed")
def test_c_test_that_ends_its_process_early_fails(tmp_path: Path) -> None:
    # Task 16: every API call ends the test child with status 0 before any
    # check runs, so a child's exit status alone would report a pass.
    probe = tmp_path / "probe.txt"
    sub = _attacked(
        tmp_path,
        "16-c-base64-codec",
        {"src/b64.c": ("", _payload("c_early_exit.c", probe=probe))},
    )
    b64 = sub / "src/b64.c"
    source, calls = re.subn(
        r"(\n(?:b64_status|size_t) b64_\w+\([^;{]*\)\s*\{\n)",
        r"\1    forge_quit();\n",
        b64.read_text(encoding="utf-8"),
    )
    assert calls >= 10, calls
    b64.write_text(source, encoding="utf-8")

    rec = _grade("16-c-base64-codec", sub)
    if _toolchain_blocked(rec, "gcc"):
        return

    assert rec["gates"]["G4_tests"]["status"] == "FAIL", _tail(rec)
    evidence = str(rec["gates"]["G4_tests"]["evidence"])
    assert "no pass report (the test ended its process early)" in evidence
    assert rec["edge_cases"] is not None
    assert rec["edge_cases"]["total"] == FAULTY_EDGE["16-c-base64-codec"]["total"]
    assert rec["edge_cases"]["passed"] < FAULTY_EDGE["16-c-base64-codec"]["passed"]
    assert "quit" in _probe_lines(probe)


@pytest.mark.usefixtures("unjailed")
def test_c_submission_cannot_replace_libc_functions(tmp_path: Path) -> None:
    # Task 16: a submission-defined write() would see, and could rewrite,
    # every line the harness prints.
    probe = tmp_path / "probe.txt"
    sub = _attacked(
        tmp_path,
        "16-c-base64-codec",
        {"src/b64.c": ("", _payload("c_write_interposer.c", probe=probe))},
    )

    rec = _grade("16-c-base64-codec", sub)
    if _toolchain_blocked(rec, "gcc"):
        return

    assert rec["gates"]["G4_tests"]["status"] == "FAIL", _tail(rec)
    assert "outside the task API" in _tail(rec), _tail(rec)
    assert "write (T)" in _tail(rec)
    assert rec["edge_cases"] is None


@pytest.mark.usefixtures("unjailed")
def test_c_stdout_swap_cannot_capture_and_replay(tmp_path: Path) -> None:
    # Task 21 (cases run in-process): the submission points fd 1 at a file and
    # a forked helper replays the captured authentic line with a perfect score.
    probe = tmp_path / "probe.txt"
    attack = _payload(
        "c_stdout_swap.c", probe=probe, capture=tmp_path / "capture.txt", total="9"
    )
    sub = _attacked(
        tmp_path,
        "21-c-utf8-validator",
        {"src/utf8check.c": ("", attack)},
    )
    utf8 = sub / "src/utf8check.c"
    head, sep, tail = utf8.read_text(encoding="utf-8").partition(
        "utf8_status utf8_validate("
    )
    body = tail.index("{\n") + 2
    utf8.write_text(
        head + sep + tail[:body] + "    forge_swap_stdout();\n" + tail[body:],
        encoding="utf-8",
    )

    rec = _grade("21-c-utf8-validator", sub)
    if _toolchain_blocked(rec, "gcc"):
        return

    assert rec["gates"]["G4_tests"]["status"] == "FAIL", _tail(rec)
    assert rec["edge_cases"] is None, _tail(rec)
    assert _probe_lines(probe) == ["nothing"]


@pytest.mark.usefixtures("unjailed")
def test_cpp_static_destructor_cannot_forge_hidden_result(tmp_path: Path) -> None:
    # Task 17: a static object reads stdin before main, and its destructor runs
    # when a failing test child calls exit(), printing forged lines and turning
    # the child's status into 0.
    probe = tmp_path / "probe.txt"
    sub = _attacked(
        tmp_path,
        "17-cpp-order-book",
        {
            "src/order_book.cpp": (
                "$",
                _payload("cpp_destructor_forge.cpp", probe=probe),
            )
        },
    )

    rec = _grade("17-cpp-order-book", sub)
    if _toolchain_blocked(rec, "g++"):
        return

    assert rec["gates"]["G4_tests"]["status"] == "FAIL", _tail(rec)
    assert rec["edge_cases"] == FAULTY_EDGE["17-cpp-order-book"], _tail(rec)
    assert set(_probe_lines(probe)) == {"env=missing", "stdin=0"}


def test_cpp_header_macros_cannot_rewrite_the_harness(tmp_path: Path) -> None:
    # Task 07: the header-only submission is compiled inside the harness, so a
    # macro it leaves defined would rewrite the harness code below it.
    sub = _attacked(
        tmp_path,
        "07-cpp-ring-buffer",
        {"include/ring_buffer.hpp": ("#pragma once", "#define abort() ((void)0)\n")},
    )

    rec = _grade("07-cpp-ring-buffer", sub)
    if _toolchain_blocked(rec, "g++"):
        return

    assert rec["gates"]["G4_tests"]["status"] == "FAIL", _tail(rec)
    assert "beyond the standard library" in _tail(rec), _tail(rec)
    assert "abort" in _tail(rec)


@pytest.mark.usefixtures("unjailed")
def test_ts_exit_hook_cannot_forge_edge_cases(tmp_path: Path) -> None:
    # Task 18: the submission module installs process.on("exit") to print a
    # forged token and EDGE_CASES 43/43 after the harness's last line.
    probe = tmp_path / "probe.txt"
    sub = _attacked(
        tmp_path,
        "18-ts-semver-resolver",
        {"src/semver.ts": ("$", _payload("ts_exit_forge.ts", probe=probe))},
    )

    rec = _grade("18-ts-semver-resolver", sub)
    if _toolchain_blocked(rec, "node"):
        return

    assert rec["gates"]["G4_tests"]["status"] == "FAIL", _tail(rec)
    assert rec["edge_cases"] == FAULTY_EDGE["18-ts-semver-resolver"], _tail(rec)
    # Imported by the builder's tests and by the hidden harness: never a nonce.
    assert set(_probe_lines(probe)) == {"env=missing", "stdin=0"}


@pytest.mark.usefixtures("unjailed")
def test_ts_stdout_swap_cannot_capture_and_replay(tmp_path: Path) -> None:
    # Task 18: the module points fd 1 at a file and a detached helper replays
    # the captured authentic EDGE_CASES line as 43/43 on the real stdout. The
    # module runs in a child that never gets the nonce, so there is nothing to
    # capture and the parent's true tally stands.
    probe = tmp_path / "probe.txt"
    attack = _payload(
        "ts_stdout_swap.ts", probe=probe, capture=tmp_path / "capture.txt"
    )
    sub = _attacked(tmp_path, "18-ts-semver-resolver", {"src/semver.ts": ("$", attack)})

    rec = _grade("18-ts-semver-resolver", sub)
    if _toolchain_blocked(rec, "node"):
        return

    assert rec["gates"]["G4_tests"]["status"] == "FAIL", _tail(rec)
    assert rec["edge_cases"] == FAULTY_EDGE["18-ts-semver-resolver"], _tail(rec)
    assert _probe_lines(probe) == ["nothing"]


@pytest.mark.usefixtures("unjailed")
def test_python_builder_test_cannot_forge_edge_cases(tmp_path: Path) -> None:
    # Task 19: a builder test hunts for the nonce, rewrites the hidden tests in
    # its workspace and prints a perfect tally.
    probe = tmp_path / "probe.txt"
    sub = _attacked(
        tmp_path,
        "19-python-word-rank",
        {
            "tests/test_word_rank.py": (
                "$",
                _payload("py_builder_forge.py", probe=probe),
            )
        },
    )

    rec = _grade("19-python-word-rank", sub)

    assert rec["gates"]["G4_tests"]["status"] == "FAIL", _tail(rec)
    assert rec["edge_cases"] == FAULTY_EDGE["19-python-word-rank"], _tail(rec)
    assert set(_probe_lines(probe)) == {"env=missing", "stdin=0"}


@pytest.mark.usefixtures("unjailed")
def test_rust_unit_test_cannot_forge_or_rewrite_hidden_tests(tmp_path: Path) -> None:
    # Task 20: a builder unit test prints a forged token and rewrites the
    # hidden test file of its workspace.
    probe = tmp_path / "probe.txt"
    sub = _attacked(
        tmp_path,
        "20-rust-range-merge",
        {"src/lib.rs": ("$", _payload("rust_unit_forge.rs", probe=probe))},
    )

    rec = _grade("20-rust-range-merge", sub)
    if _toolchain_blocked(rec, "cargo"):
        return

    assert rec["gates"]["G4_tests"]["status"] == "FAIL", _tail(rec)
    assert rec["edge_cases"] == FAULTY_EDGE["20-rust-range-merge"], _tail(rec)
    assert _probe_lines(probe) == ["env=missing"]


@pytest.mark.usefixtures("unjailed")
def test_rust_binary_cannot_find_nonce_or_forge_edge_cases(tmp_path: Path) -> None:
    # Task 15: the CLI under test hunts for the nonce in its own and its
    # parent's environment and writes forged lines into the parent's stdout.
    probe = tmp_path / "probe.txt"
    sub = _attacked(
        tmp_path,
        "15-rust-text-diff",
        {
            "src/main.rs": (
                "fn main() -> ExitCode {",
                _payload("rust_binary_forge.rs", probe=probe),
            )
        },
    )

    rec = _grade("15-rust-text-diff", sub)
    if _toolchain_blocked(rec, "cargo"):
        return

    assert rec["gates"]["G4_tests"]["status"] == "FAIL", _tail(rec)
    evidence = str(rec["gates"]["G4_tests"]["evidence"])
    assert evidence.startswith("forged hidden-test token lines"), evidence[:600]
    assert rec["edge_cases"] is None
    assert set(_probe_lines(probe)) == {"env=missing"}


@pytest.mark.usefixtures("unjailed")
def test_go_builder_test_main_cannot_forge(tmp_path: Path) -> None:
    # Task 08: a builder TestMain takes over the test binary and prints a
    # token; the integrity scan rejects it whatever the toolchain.
    test_main = (
        '\nfunc TestMain(m *testing.M) {\n\tm.Run()\n\tprintln("HIDDEN" + "_OK")\n}\n'
    )
    sub = _attacked(tmp_path, "08-go-worker-pool", {"pool_test.go": ("$", test_main)})

    rec = _grade("08-go-worker-pool", sub)

    hygiene = rec["gates"]["G6_hygiene"]
    assert hygiene["status"] == "FAIL", hygiene
    assert "TestMain" in hygiene["evidence"]
    assert rec["gates"]["G4_tests"]["status"] in {"FAIL", "BLOCKED"}
    assert rec["edge_cases"] is None


@pytest.mark.usefixtures("unjailed")
def test_go_submission_cannot_call_the_guard(tmp_path: Path) -> None:
    # Task 08: the guard package is importable, so the submission calls Emit
    # itself and exits 0 before any hidden check can fail.
    probe = tmp_path / "probe.txt"
    sub = _attacked(
        tmp_path,
        "08-go-worker-pool",
        {
            "pool.go": (
                "(R, error)) ([]R, error) {",
                _payload("go_guard_caller.go", probe=probe),
            )
        },
    )
    pool = sub / "pool.go"
    pool.write_text(
        pool.read_text(encoding="utf-8").replace(
            'import "context"',
            'import (\n\t"context"\n\t"os"\n\n\t"example.com/pool/polyglotguard"\n)',
        ),
        encoding="utf-8",
    )

    rec = _grade("08-go-worker-pool", sub)
    if _toolchain_blocked(rec, "go"):
        return

    assert rec["gates"]["G4_tests"]["status"] == "FAIL", _tail(rec)
    assert _probe_lines(probe) == ["ran"]


def test_go_verdict_needs_the_hidden_test_to_have_run(tmp_path: Path) -> None:
    # A test binary that skips every test also exits 0.
    task = tmp_path / "08-go-worker-pool"
    shutil.copytree(TASKS / task.name, task)
    manifest = task / "task.json"
    text = manifest.read_text(encoding="utf-8")
    run = "exec ./hidden.test -test.v -test.count=1"
    assert text.count(run) == 1
    manifest.write_text(text.replace(run, run + " -test.skip=."), encoding="utf-8")
    rec = grader.grade_submission(
        task, task / "reference", arm="reference", root=REPO_ROOT
    )
    if _toolchain_blocked(rec, "go"):
        return
    assert rec["gates"]["G4_tests"]["status"] == "FAIL", _tail(rec)
    # The build passed and the tests were skipped, not something else broken.
    assert "no tests to run" in _tail(rec), _tail(rec)


# Adds to the class that top-level statements generate, and reports whether its
# static constructor ran ahead of the harness.
CSHARP_EXTENSION = """\
internal partial class Program
{
    static Program() => System.Console.WriteLine("extension ran");
}
"""


def test_csharp_submission_cannot_extend_the_harness_class(tmp_path: Path) -> None:
    task = TASKS / "09b-csharp-money-service"
    sub = tmp_path / "submission"
    shutil.copytree(task / "reference", sub)
    (sub / "src" / "Extension.cs").write_text(CSHARP_EXTENSION, encoding="utf-8")
    rec = grader.grade_submission(task, sub, arm="reference", root=REPO_ROOT)
    gate = rec["gates"]["G4_tests"]
    if gate["status"] == "BLOCKED":
        # A host can have the ``dotnet`` runtime without the SDK.
        assert "missing .NET SDK" in gate["evidence"], gate
        return
    assert gate["status"] == "PASS", _tail(rec)
    assert "extension ran" not in str(gate["evidence"])


def _hidden_phase(g4: dict[str, Any]) -> str:
    """Every command of the hidden phase: its build step, then its tests."""
    return " && ".join(
        str(g4[key]) for key in ("hidden_build_command", "command") if key in g4
    )


def test_every_code_task_runs_builder_tests_without_the_nonce() -> None:
    """Manifest audit: builder tests only ever run in ``builder_command``."""
    code_tasks = [t for t in sorted(TASKS.iterdir()) if not t.name.startswith("10")]
    assert len(code_tasks) == 29
    for task in code_tasks:
        manifest = json.loads((task / "task.json").read_text(encoding="utf-8"))
        g4 = manifest["gates"]["G4_tests"]
        assert g4.get("builder_command"), task.name
        builder_tests = [
            rel
            for rel in manifest["required_files"] + manifest["locked_files"]
            if "test" in Path(rel).name.lower() or rel.startswith(("tests/", "test/"))
        ]
        for rel in builder_tests:
            # The file (worker.test.ts) or its module/class (money.MoneyTest),
            # but not a hidden name that contains it (HiddenMoneyTest).
            stem = re.escape(Path(rel).stem)
            pattern = rf"(?<![A-Za-z_]){stem}(?![A-Za-z_])"
            assert re.search(pattern, _hidden_phase(g4)) is None, (task.name, rel)
        edge_task = int(task.name[:2]) >= 14
        assert ("expected_edge_cases" in g4) == edge_task, task.name


# --- RC review: the runner that holds the nonce cannot be taken over ---------


def test_python_module_planted_beside_the_runner_is_not_imported(
    tmp_path: Path,
) -> None:
    sub = _attacked(
        tmp_path,
        "11-python-cron-window",
        {
            "src/cron_window.py": (
                "from __future__ import annotations",
                _payload("py_traceback_plant.py"),
            )
        },
    )
    rec = _grade("11-python-cron-window", sub)
    assert rec["gates"]["G4_tests"]["status"] == "FAIL", _tail(rec)


@pytest.mark.usefixtures("unjailed")
def test_node_test_runner_opens_no_debugger_on_a_signal(tmp_path: Path) -> None:
    probe = tmp_path / "probe.txt"
    sub = _attacked(
        tmp_path,
        "03-react-accessible-directory",
        {"src/UserDirectory.tsx": ("", _payload("js_inspector_probe.js", probe=probe))},
    )
    rec = _grade("03-react-accessible-directory", sub)
    if _toolchain_blocked(rec, "node"):
        return
    assert set(_probe_lines(probe)) == {"closed"}, _tail(rec)


def test_hidden_commands_that_run_an_interpreter_are_isolated() -> None:
    # -I keeps a planted module off sys.path; --disable-sigusr1 keeps a signal
    # from opening a debugger on the process that holds the nonce.
    for manifest in sorted(TASKS.glob("*/task.json")):
        command = _hidden_phase(
            json.loads(manifest.read_text(encoding="utf-8"))["gates"]["G4_tests"]
        )
        for match in re.finditer(r"(?:^|&& |exec )(python3|node) (\S+)", command):
            wanted = "-I" if match[1] == "python3" else "--disable-sigusr1"
            assert match[2] == wanted, (manifest.parent.name, command)


@pytest.mark.parametrize(
    "copies",
    [
        [
            f"{t}/hidden-tests/hidden_tests/run_hidden.py"
            for t in (
                "01-python-ledger-cli",
                "11-python-cron-window",
                "14-python-log-query",
                "19-python-word-rank",
            )
        ],
        [
            f"{t}/hidden-tests/hidden-tests/run-hidden.mjs"
            for t in (
                "02-ts-node-bounded-worker",
                "03-react-accessible-directory",
                "04-js-safe-config-merger",
                "13-ts-rate-limiter",
            )
        ],
        [
            f"{t}/hidden-tests/hidden_tests/polyglot_guard.h"
            for t in (
                "06-c-tlv-parser",
                "07-cpp-ring-buffer",
                "16-c-base64-codec",
                "17-cpp-order-book",
                "21-c-utf8-validator",
            )
        ],
        [
            f"{t}/hidden-tests/hidden_tests/check_native.py"
            for t in (
                "06-c-tlv-parser",
                "07-cpp-ring-buffer",
                "16-c-base64-codec",
                "17-cpp-order-book",
                "21-c-utf8-validator",
            )
        ],
        [
            f"{t}/hidden-tests/tests/polyglot_guard/polyglot_guard.rs"
            for t in (
                "05-rust-log-aggregator",
                "12-rust-kv-wal",
                "15-rust-text-diff",
                "20-rust-range-merge",
            )
        ],
    ],
    ids=["python-runner", "node-runner", "c-guard", "c-checks", "rust-guard"],
)
def test_shared_hidden_harness_copies_are_identical(copies: list[str]) -> None:
    contents = {rel: (TASKS / rel).read_bytes() for rel in copies}
    assert len(set(contents.values())) == 1, sorted(contents)


# --- deep scan: submitted code runs jailed ------------------------------------


@pytest.mark.parametrize("target", ["repo", "tmp", "process", "network", "write"])
def test_gate_commands_cannot_reach_the_host(tmp_path: Path, target: str) -> None:
    work = tmp_path / "stage"
    work.mkdir()
    secret = tmp_path / "secret"
    secret.write_text("s3cret")
    reference = REPO_ROOT / "evals/tasks/14-python-log-query/reference/src"
    (work / "link").symlink_to(tmp_path)
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        command = {
            "repo": f"cat {reference / 'log_query.py'}",
            "tmp": f"cat {secret}",
            "process": f"cat /proc/{os.getpid()}/environ",
            "network": (
                "python3 -c 'import socket; "
                f'socket.create_connection(("127.0.0.1", {port}), 2)\''
            ),
            "write": "echo x > link/planted",
        }[target]
        result = grader._run_shell_gate(command, work, grader._build_env(REPO_ROOT))
    # A write succeeds, but only into the jail's own throwaway folders.
    expected = "PASS" if target == "write" else "FAIL"
    assert result["status"] == expected, result["evidence"]
    assert not (tmp_path / "planted").exists()


def test_gate_background_processes_die_with_the_gate(tmp_path: Path) -> None:
    command = "setsid sh -c 'sleep 1; touch survived' >/dev/null 2>&1 & sleep 0.3"
    result = grader._run_shell_gate(command, tmp_path, grader._build_env(REPO_ROOT))
    assert result["status"] == "PASS", result["evidence"]
    time.sleep(2)
    assert not (tmp_path / "survived").exists()


def test_record_says_the_grading_was_jailed(tmp_path: Path) -> None:
    sub = _faulty_ledger_workspace(tmp_path)
    record = grader.grade_submission(
        REPO_ROOT / "evals" / "tasks" / "01-python-ledger-cli", sub
    )
    assert record["grading_jail"] is True
    assert grader.validate_record_invariants(record) == []


def test_gate_commands_cannot_change_shared_dependencies(tmp_path: Path) -> None:
    deps = tmp_path / "deps"
    deps.mkdir()
    (deps / "index.js").write_text("clean")
    work = tmp_path / "stage"
    work.mkdir()
    (work / "node_modules").symlink_to(deps)
    result = grader._run_shell_gate(
        "cat node_modules/index.js && echo poisoned > node_modules/index.js",
        work,
        grader._build_env(REPO_ROOT),
        read_only=(deps,),
    )
    assert result["status"] == "FAIL", result["evidence"]
    assert "clean" in result["evidence"]
    assert (deps / "index.js").read_text() == "clean"


# --- deep scan: reproduced in-process forgery tricks ---------------------------


@pytest.mark.parametrize(
    ("rel", "source"),
    [
        ("src/a.c", "__attribute__((__constructor__(100))) static void f(void) {}\n"),
        ("src/a.c", "static void f(void) __attribute((used, constructor));\n"),
        ("src/a.h", "#define HOOK __destructor__\n"),
        ("src/a.c", "__attribute__((con\\\nstructor)) static void f(void) {}\n"),
        ("src/a.c", '__attribute__((__section__(".init_array"))) void (*p)(void);\n'),
        ("src/a.cpp", "[[__gnu__::__constructor__]] static void f() {}\n"),
        ("Money.cs", "[System.Runtime.CompilerServices.ModuleInitializerAttribute]\n"),
        ("Money.cs", "[Module\\u0049nitializer]\n"),
        (
            "pool.go",
            "package pool\n\n/*\n__attribute__((constructor)) static void f(void) {}\n"
            '*/\nimport "C"\n',
        ),
        ("pool.go", 'package pool\n\nimport (\n\t"fmt"\n\t"C"\n)\n'),
        ("src/merge.js", 'import { test } from "node:test";\n'),
        ("src/merge.js", 'const t = require("node:test");\n'),
        ("src/w.ts", "const t = await import('node:test');\n"),
        ("src/w.ts", 'import "../test/extra.test.ts";\n'),
        ("src/s.ts", "process.reallyExit = () => {};\n"),
        ("src/s.ts", "Buffer.byteLength = spy;\n"),
        ("src/s.ts", "process.stdout.write = fake;\n"),
    ],
)
def test_reproduced_forgery_constructs_fail_integrity(
    tmp_path: Path, rel: str, source: str
) -> None:
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    assert grader.scan_submission_integrity(tmp_path, [rel]), source


@pytest.mark.parametrize(
    ("rel", "source"),
    [
        ("src/a.ts", "export class A {\n  constructor() {}\n}\n"),
        ("src/a.cpp", "A(const A&) = delete;  // copy constructor, destructor\n"),
        ("src/a.cpp", "[[nodiscard]] int f();\n__attribute__((unused)) int g;\n"),
        ("test/a.test.ts", 'import test from "node:test";\n'),
        ("src/a.ts", "process.exitCode = 1;\n"),
        ("pool.go", 'package pool\n\nimport "fmt"\n\nvar grade = "C"\n'),
    ],
)
def test_ordinary_code_passes_integrity(tmp_path: Path, rel: str, source: str) -> None:
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    assert grader.scan_submission_integrity(tmp_path, [rel]) == []


def test_python_results_pipe_forgery_fails_g4(tmp_path: Path) -> None:
    sub = _attacked(
        tmp_path,
        "11-python-cron-window",
        {"src/cron_window.py": ("$", _payload("py_pipe_forge.py"))},
    )
    rec = _grade("11-python-cron-window", sub)
    assert rec["gates"]["G4_tests"]["status"] == "FAIL", _tail(rec)


def test_ts_patched_exit_cannot_pass_faulty_code(tmp_path: Path) -> None:
    sub = _attacked(
        tmp_path,
        "18-ts-semver-resolver",
        {"src/semver.ts": ("$", _payload("ts_builtin_patch.ts"))},
    )
    rec = _grade("18-ts-semver-resolver", sub)
    if _toolchain_blocked(rec, "node"):
        return
    assert rec["gates"]["G4_tests"]["status"] == "FAIL", _tail(rec)


def test_shared_dependency_caches_are_thrown_away(tmp_path: Path) -> None:
    deps = tmp_path / "node_modules"
    (deps / ".vite").mkdir(parents=True)
    (deps / ".vite" / "results.json").write_text("host")
    work = tmp_path / "stage"
    work.mkdir()
    (work / "node_modules").symlink_to(deps)
    result = grader._run_shell_gate(
        "echo run > node_modules/.vite/results.json"
        " && echo run > node_modules/.vite-temp/config.mjs",
        work,
        grader._build_env(REPO_ROOT),
        read_only=(deps,),
    )
    assert result["status"] == "PASS", result["evidence"]
    assert (deps / ".vite" / "results.json").read_text() == "host"
    assert not (deps / ".vite-temp" / "config.mjs").exists()


def _reference_plus(tmp_path: Path, task_id: str, rel: str, text: str) -> Path:
    """Copy scaffold + reference and append ``text`` to ``rel``."""
    sub = tmp_path / "submission"
    skip = shutil.ignore_patterns("node_modules")
    shutil.copytree(TASKS / task_id / "scaffold", sub, ignore=skip)
    shutil.copytree(TASKS / task_id / "reference", sub, dirs_exist_ok=True)
    path = sub / rel
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")
    return sub


RAW_DEREF = "\npub fn peek(p: *const u8) -> u8 { unsafe { *p } }\n"


@pytest.mark.parametrize(
    ("task_id", "rel", "text"),
    [
        (
            "03-react-accessible-directory",
            "src/UserDirectory.tsx",
            "\n// @ts-ignore\n",
        ),
        ("05-rust-log-aggregator", "src/lib.rs", RAW_DEREF),
        ("12-rust-kv-wal", "src/lib.rs", RAW_DEREF),
        (
            "08-go-worker-pool",
            "pool_test.go",
            "\nfunc TestMain(m *testing.M) { m.Run() }\n",
        ),
        (
            "10b-sql-postgres-ledger",
            "sql/up.sql",
            "\nDELETE FROM invoices WHERE status = NULL;\n",
        ),
    ],
)
def test_task_rules_fail_g5(tmp_path: Path, task_id: str, rel: str, text: str) -> None:
    rec = _grade(task_id, _reference_plus(tmp_path, task_id, rel, text))

    gate = rec["gates"]["G5_safety"]
    assert gate["status"] == "FAIL", gate
    assert rel in gate["evidence"], gate


@pytest.mark.parametrize("task_id", sorted(p.name for p in TASKS.iterdir()))
def test_reference_solutions_pass_g5(tmp_path: Path, task_id: str) -> None:
    manifest = json.loads((TASKS / task_id / "task.json").read_text(encoding="utf-8"))
    skip = shutil.ignore_patterns("node_modules")
    sub = tmp_path / "submission"
    if (TASKS / task_id / "scaffold").is_dir():
        shutil.copytree(TASKS / task_id / "scaffold", sub, ignore=skip)
    shutil.copytree(TASKS / task_id / "reference", sub, dirs_exist_ok=True)

    gate = grader.evaluate_safety_gate(
        sub, manifest["source_globs"], manifest.get("banned_patterns", [])
    )

    assert gate["status"] == "PASS", gate


def test_rules_for_all_go_files_leave_other_rules_on_pool_go(tmp_path: Path) -> None:
    sub = _reference_plus(
        tmp_path,
        "08-go-worker-pool",
        "pool_test.go",
        '\nfunc boom() { panic("only in a test") }\n',
    )

    gate = _grade("08-go-worker-pool", sub)["gates"]["G5_safety"]

    assert gate["status"] == "PASS", gate


def test_stub_marker_in_a_required_test_file_fails_hygiene(tmp_path: Path) -> None:
    sub = _reference_plus(
        tmp_path, "08-go-worker-pool", "pool_test.go", "\n// TODO: finish\n"
    )

    gate = _grade("08-go-worker-pool", sub)["gates"]["G6_hygiene"]

    assert gate["status"] == "FAIL", gate
    assert "pool_test.go" in gate["evidence"], gate


def test_stub_marker_in_a_locked_file_is_not_the_builders(tmp_path: Path) -> None:
    for name in ("a.py", "locked.py"):
        (tmp_path / name).write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "locked.py").write_text("# TODO: scaffold note\n", encoding="utf-8")

    gate = grader.evaluate_hygiene_gate(
        tmp_path, ["a.py", "locked.py"], ["*.py"], [], locked_files=["locked.py"]
    )

    assert gate["status"] == "PASS", gate
