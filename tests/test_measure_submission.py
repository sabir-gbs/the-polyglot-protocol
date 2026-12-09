"""Tests for ``scripts/measure-submission.py`` and the ``measure`` manifest block."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from conftest import REPO_ROOT, load_script

ms = load_script("measure-submission.py")
vlg = load_script("validate-language-guidance.py")

PY = json.dumps(sys.executable)


@pytest.fixture
def unjailed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Act like a host without bubblewrap.

    These attacks record what they saw in host files, which the jail hides, and
    the guards under test must hold on their own where no jail can start.
    """
    monkeypatch.setattr(ms._jail, "bwrap_path", lambda: None)
    monkeypatch.setenv("POLYGLOT_ALLOW_UNJAILED", "1")


def make_task(
    tmp_path: Path, commands: list[dict[str, Any]], **extra: Any
) -> tuple[Path, Path]:
    task_dir = tmp_path / "task"
    (task_dir / "scaffold").mkdir(parents=True)
    (task_dir / "bench").mkdir()
    measure: dict[str, Any] = {"commands": commands, "repeats": 5, "uses_gpu": False}
    measure.update(extra)
    manifest = {"id": "t", "locked_files": [], "measure": measure}
    (task_dir / "task.json").write_text(json.dumps(manifest), encoding="utf-8")
    submission = tmp_path / "sub"
    submission.mkdir()
    return task_dir, submission


def run(task_dir: Path, submission: Path) -> list[dict[str, Any]]:
    records = ms.measure_submission(
        task_dir, submission, arm="baseline", pair_id="p1", seed=1, model_id="m"
    )
    return [dict(r) for r in records]


def cmd(code: str, timeout: int = 30, name: str = "c") -> dict[str, Any]:
    quoted = shlex.quote(code)
    return {
        "name": name,
        "command": f"{PY} -c {quoted}",
        "timeout_seconds": timeout,
    }


def test_records_median_min_max_for_each_metric(tmp_path: Path) -> None:
    code = (
        "b = bytearray(50*1024*1024); b[::4096] = b'x'*len(b[::4096]); "
        "print('KPI ops 1000 ops/s')"
    )
    task_dir, sub = make_task(tmp_path, [cmd(code)])
    (rec,) = run(task_dir, sub)
    assert rec["status"] == "OK"
    assert rec["repeats"] == 5
    assert rec["max_rss_kib"]["median"] >= 40000
    assert rec["kpis"]["ops"] == {"median": 1000.0, "unit": "ops/s"}
    assert set(rec["wall_s"]) == {"median", "min", "max"}
    assert rec["gpu_mem_mib"] is None
    assert rec["task_id"] == "t"
    assert rec["arm"] == "baseline"


def test_every_repeat_starts_from_the_same_post_build_state(
    tmp_path: Path,
) -> None:
    # Each repeat reports what an earlier repeat could have left for it in the
    # work folder, HOME and TMPDIR, then leaves marks of its own.
    code = (
        "import os, pathlib\n"
        "marks = [pathlib.Path('mark'), pathlib.Path(os.environ['HOME'], 'mark'),\n"
        "         pathlib.Path(os.environ['TMPDIR'], 'mark')]\n"
        "print('KPI left', sum(m.exists() for m in marks), 'files')\n"
        "built = [pathlib.Path('built'), pathlib.Path(os.environ['HOME'], 'built')]\n"
        "print('KPI kept', sum(b.read_text() == 'yes' for b in built), 'files')\n"
        "for path in marks + built:\n"
        "    path.write_text('changed')\n"
    )
    build = (
        "import os, pathlib\n"
        "pathlib.Path('built').write_text('yes')\n"
        "pathlib.Path(os.environ['HOME'], 'built').write_text('yes')\n"
    )
    task_dir, sub = make_task(
        tmp_path,
        [cmd(code, name="a"), cmd(code, name="b")],
        build=cmd(build)["command"],
    )
    records = run(task_dir, sub)
    assert [r["status"] for r in records] == ["OK", "OK"], records
    for record in records:
        assert record["kpis"]["left"]["median"] == 0.0, record["kpis"]
        assert record["kpis"]["kept"]["median"] == 2.0, record["kpis"]


@pytest.mark.usefixtures("unjailed")
def test_peak_rss_is_isolated_per_repeat(tmp_path: Path) -> None:
    code = (
        "import pathlib\n"
        f"p = pathlib.Path({str(tmp_path / 'count.txt')!r})\n"
        "n = int(p.read_text()) + 1 if p.exists() else 1\n"
        "p.write_text(str(n))\n"
        "size = 200 if n == 1 else 1\n"
        "b = bytearray(size*1024*1024); b[::4096] = b'x'*len(b[::4096])\n"
    )
    task_dir, sub = make_task(tmp_path, [cmd(code)])
    (rec,) = run(task_dir, sub)
    assert rec["status"] == "OK"
    assert rec["max_rss_kib"]["max"] >= 150000
    assert rec["max_rss_kib"]["median"] < 100000


@pytest.mark.usefixtures("unjailed")
def test_failed_repeat_is_recorded_not_timed(tmp_path: Path) -> None:
    code = (
        "import pathlib, sys\n"
        f"p = pathlib.Path({str(tmp_path / 'count.txt')!r})\n"
        "n = int(p.read_text()) + 1 if p.exists() else 1\n"
        "p.write_text(str(n))\n"
        "sys.exit(1 if n == 3 else 0)\n"
    )
    task_dir, sub = make_task(tmp_path, [cmd(code)])
    (rec,) = run(task_dir, sub)
    assert rec["status"] == "FAILED"
    assert "exit code 1" in str(rec["error"])
    assert rec["wall_s"] is None
    assert rec["cpu_s"] is None
    assert rec["max_rss_kib"] is None


def test_timeout_is_failed(tmp_path: Path) -> None:
    task_dir, sub = make_task(
        tmp_path, [cmd("import time; time.sleep(30)", timeout=1)], repeats=2
    )
    (rec,) = run(task_dir, sub)
    assert rec["status"] == "FAILED"
    assert "timeout" in str(rec["error"])
    assert rec["wall_s"] is None


def test_build_failure_skips_commands(tmp_path: Path) -> None:
    task_dir, sub = make_task(
        tmp_path,
        [cmd("pass", name="a"), cmd("pass", name="b")],
        build=f"{PY} -c \"import sys; print('boom'); sys.exit(2)\"",
    )
    records = run(task_dir, sub)
    assert [r["status"] for r in records] == ["SKIPPED", "SKIPPED"]
    assert all("build" in str(r["error"]) for r in records)
    assert all(r["wall_s"] is None for r in records)


def test_task_without_measure_returns_no_records(tmp_path: Path) -> None:
    task_dir, sub = make_task(tmp_path, [])
    (task_dir / "task.json").write_text('{"id": "t"}', encoding="utf-8")
    assert run(task_dir, sub) == []


def test_bench_and_locked_files_are_copied(tmp_path: Path) -> None:
    check = (
        "import pathlib; assert pathlib.Path('bench/a.txt').exists(); "
        "assert pathlib.Path('lock.txt').read_text() == 'good'"
    )
    task_dir, sub = make_task(tmp_path, [cmd(check)], repeats=1)
    (task_dir / "bench" / "a.txt").write_text("x", encoding="utf-8")
    (task_dir / "scaffold" / "lock.txt").write_text("good", encoding="utf-8")
    manifest = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    manifest["locked_files"] = ["lock.txt"]
    (task_dir / "task.json").write_text(json.dumps(manifest), encoding="utf-8")
    (sub / "lock.txt").write_text("tampered", encoding="utf-8")
    (rec,) = run(task_dir, sub)
    assert rec["status"] == "OK", rec["error"]


def test_gpu_memory_sampled_with_mock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task_dir, sub = make_task(
        tmp_path, [cmd("import time; time.sleep(0.6)")], repeats=1, uses_gpu=True
    )
    monkeypatch.setattr(ms, "query_gpu_processes", lambda: {4242: 321})
    monkeypatch.setattr(ms, "process_tree", lambda root_pid: {root_pid, 4242})
    (rec,) = run(task_dir, sub)
    assert rec["gpu_mem_mib"] == {"median": 321.0, "min": 321.0, "max": 321.0}


def test_missing_nvidia_smi_records_null_and_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task_dir, sub = make_task(tmp_path, [cmd("pass")], repeats=1, uses_gpu=True)
    monkeypatch.setattr(ms, "query_gpu_processes", lambda: None)
    (rec,) = run(task_dir, sub)
    assert rec["status"] == "OK"
    assert rec["gpu_mem_mib"] is None
    assert "nvidia-smi" in str(rec["error"])


def test_manifest_measure_block_is_validated() -> None:
    good: dict[str, object] = {
        "commands": [{"name": "a", "command": "x", "timeout_seconds": 5}],
        "repeats": 3,
        "uses_gpu": False,
    }
    check = vlg._validate_measure_block
    assert check("t", good) == []
    assert any("repeats" in e for e in check("t", {**good, "repeats": 0}))
    assert any("commands" in e for e in check("t", {**good, "commands": []}))
    dup = [
        {"name": "a", "command": "x", "timeout_seconds": 5},
        {"name": "a", "command": "y", "timeout_seconds": 5},
    ]
    assert any("duplicate" in e for e in check("t", {**good, "commands": dup}))
    assert any("uses_gpu" in e for e in check("t", {**good, "uses_gpu": "no"}))
    errors = vlg._validate_eval_manifest(
        vlg.ROOT, "01-python-ledger-cli", {"id": "01-python-ledger-cli", "measure": 5}
    )[0]
    assert any("measure must be" in e for e in errors)


def test_gpu_pid_outside_process_tree_is_excluded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task_dir, sub = make_task(
        tmp_path, [cmd("import time; time.sleep(0.8)")], repeats=1, uses_gpu=True
    )
    seen: dict[str, int] = {}

    def fake_tree(root_pid: int) -> set[int]:
        seen["root"] = root_pid
        return {root_pid}

    monkeypatch.setattr(ms, "process_tree", fake_tree)
    monkeypatch.setattr(
        ms, "query_gpu_processes", lambda: {seen.get("root", -1): 321, 9999: 500}
    )
    (rec,) = run(task_dir, sub)
    assert rec["gpu_mem_mib"]["max"] == 321.0


def test_failed_gpu_query_keeps_earlier_peak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task_dir, sub = make_task(
        tmp_path, [cmd("import time; time.sleep(0.8)")], repeats=1, uses_gpu=True
    )
    calls = {"n": 0}

    def flaky() -> dict[int, int] | None:
        calls["n"] += 1
        return {4242: 77} if calls["n"] == 1 else None

    monkeypatch.setattr(ms, "query_gpu_processes", flaky)
    monkeypatch.setattr(ms, "process_tree", lambda root_pid: {root_pid, 4242})
    (rec,) = run(task_dir, sub)
    assert rec["gpu_mem_mib"]["max"] == 77.0


@pytest.mark.usefixtures("unjailed")
def test_descendants_are_killed_on_timeout(tmp_path: Path) -> None:
    pid_file = tmp_path / "bg.pid"
    command = {
        "name": "c",
        "command": f"sleep 60 & echo $! > {shlex.quote(str(pid_file))}; sleep 60",
        "timeout_seconds": 1,
    }
    task_dir, sub = make_task(tmp_path, [command], repeats=1)
    (rec,) = run(task_dir, sub)
    assert rec["status"] == "FAILED"
    bg_pid = int(pid_file.read_text(encoding="utf-8").strip())

    def alive() -> bool:
        try:
            state = Path(f"/proc/{bg_pid}/stat").read_text(encoding="utf-8")
        except OSError:
            return False
        return state.rsplit(")", 1)[1].split()[0] != "Z"

    for _ in range(40):
        if not alive():
            break
        time.sleep(0.1)
    assert not alive()
    assert os.getpid() != bg_pid


@pytest.mark.parametrize("bad", ["nan", "inf", "-inf"])
def test_non_finite_kpi_fails_repeat(tmp_path: Path, bad: str) -> None:
    task_dir, sub = make_task(
        tmp_path, [cmd(f"print('KPI ops {bad} ops/s')")], repeats=2
    )
    (rec,) = run(task_dir, sub)
    assert rec["status"] == "FAILED"
    assert "ops" in str(rec["error"])
    assert rec["wall_s"] is None


def test_submission_symlinks_are_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    # Neither followed nor staged: the link is skipped even when a glob matches.
    check = "import os, sys; sys.exit(1 if os.path.lexists('link') else 0)"
    task_dir, sub = make_task(tmp_path, [cmd(check)], repeats=1)
    _set_manifest(task_dir, source_globs=["**/*"])
    (sub / "link").symlink_to(outside)
    (rec,) = run(task_dir, sub)
    assert rec["status"] == "OK", rec["error"]


def _prep(task_dir: Path, sub: Path, tmp_path: Path) -> Path:
    workdir = tmp_path / "work"
    ms._prepare_workdir(task_dir, sub, workdir)
    return workdir


def test_locked_file_symlink_is_replaced_not_written_through(tmp_path: Path) -> None:
    task_dir, sub = make_task(tmp_path, [cmd("pass")], repeats=1)
    (task_dir / "scaffold" / "lock.txt").write_text("LOCKED", encoding="utf-8")
    manifest = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    manifest["locked_files"] = ["lock.txt"]
    (task_dir / "task.json").write_text(json.dumps(manifest), encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("original", encoding="utf-8")
    (sub / "lock.txt").symlink_to(outside)
    workdir = _prep(task_dir, sub, tmp_path)
    assert outside.read_text(encoding="utf-8") == "original"
    assert not (workdir / "lock.txt").is_symlink()
    assert (workdir / "lock.txt").read_text(encoding="utf-8") == "LOCKED"


def test_symlinked_parent_dir_and_bench_are_not_written_through(
    tmp_path: Path,
) -> None:
    task_dir, sub = make_task(tmp_path, [cmd("pass")], repeats=1)
    (task_dir / "scaffold" / "d").mkdir()
    (task_dir / "scaffold" / "d" / "lock.txt").write_text("LOCKED", encoding="utf-8")
    (task_dir / "bench" / "a.txt").write_text("bench", encoding="utf-8")
    manifest = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    manifest["locked_files"] = ["d/lock.txt"]
    (task_dir / "task.json").write_text(json.dumps(manifest), encoding="utf-8")
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    (outside_dir / "lock.txt").write_text("original", encoding="utf-8")
    (outside_dir / "a.txt").write_text("original", encoding="utf-8")
    (sub / "d").symlink_to(outside_dir)
    (sub / "bench").symlink_to(outside_dir)
    workdir = _prep(task_dir, sub, tmp_path)
    assert (outside_dir / "lock.txt").read_text(encoding="utf-8") == "original"
    assert (outside_dir / "a.txt").read_text(encoding="utf-8") == "original"
    assert (workdir / "d" / "lock.txt").read_text(encoding="utf-8") == "LOCKED"
    assert (workdir / "bench" / "a.txt").read_text(encoding="utf-8") == "bench"
    assert not (workdir / "d").is_symlink()
    assert not (workdir / "bench").is_symlink()


def _crash_for_arm(arm: str) -> Any:
    """Return a ``measure_submission`` stand-in that raises for one arm."""
    real = ms.measure_submission

    def fake(task_dir: Path, submission: Path, **kwargs: Any) -> Any:
        if kwargs["arm"] == arm:
            msg = "disk on fire"
            raise RuntimeError(msg)
        return real(task_dir, submission, **kwargs)

    return fake


def _read_rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def test_cli_records_crash_as_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task_dir, sub = make_task(tmp_path, [cmd("print(1)", name="a"), cmd("1", name="b")])
    monkeypatch.setattr(ms, "measure_submission", _crash_for_arm("baseline"))
    out = tmp_path / "measurements.jsonl"
    code = ms.main(
        [
            "--tasks-dir", str(task_dir.parent), "--task", task_dir.name,
            "--submission", str(sub), "--arm", "baseline", "--pair-id", "p1",
            "--seed", "1", "--model-id", "m", "--out", str(out),
        ]
    )  # fmt: skip
    assert code == 0
    rows = _read_rows(out)
    assert [r["name"] for r in rows] == ["a", "b"]
    for row in rows:
        assert row["status"] == "FAILED"
        assert "disk on fire" in row["error"]
        assert row["wall_s"] is None
        assert (row["task_id"], row["pair_id"], row["arm"]) == ("t", "p1", "baseline")


def test_run_dir_loop_keeps_going_after_one_submission_crashes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    made, _ = make_task(tmp_path, [cmd("print('KPI ops 5 ops/s')", name="c")])
    tasks_dir = tmp_path / "tasks"
    tasks_dir.mkdir()
    made.rename(tasks_dir / "t")  # run-dir mode finds tasks by their id
    run_dir = tmp_path / "run"
    records = []
    for arm in ("baseline", "treatment"):
        (run_dir / "workspaces" / "t" / "p1" / arm).mkdir(parents=True)
        records.append(
            {"task_id": "t", "pair_id": "p1", "arm": arm, "seed": 0, "model_id": "m"}
        )
    # A record whose workspace was not kept is FAILED, not skipped.
    records.append(
        {"task_id": "t", "pair_id": "p2", "arm": "baseline", "seed": 1, "model_id": "m"}
    )
    (run_dir / "records.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in records), encoding="utf-8"
    )
    monkeypatch.setattr(ms, "measure_submission", _crash_for_arm("baseline"))
    code = ms.main(["--run-dir", str(run_dir), "--tasks-dir", str(tasks_dir)])
    assert code == 0
    rows = {
        (r["pair_id"], r["arm"]): r for r in _read_rows(run_dir / "measurements.jsonl")
    }
    assert rows[("p1", "baseline")]["status"] == "FAILED"
    assert "disk on fire" in rows[("p1", "baseline")]["error"]
    assert rows[("p1", "treatment")]["status"] == "OK"
    assert rows[("p1", "treatment")]["kpis"]["ops"]["median"] == 5.0
    assert rows[("p2", "baseline")]["status"] == "FAILED"
    assert "workspace" in rows[("p2", "baseline")]["error"]


def _one_pair_run(tmp_path: Path) -> tuple[Path, Path, list[dict[str, Any]]]:
    """Return ``(tasks_dir, run_dir, records)`` for one pair of kept workspaces."""
    made, _ = make_task(tmp_path, [cmd("print('KPI ops 5 ops/s')", name="c")])
    tasks_dir = tmp_path / "tasks"
    tasks_dir.mkdir()
    made.rename(tasks_dir / "t")
    run_dir = tmp_path / "run"
    records: list[dict[str, Any]] = []
    for arm in ("baseline", "treatment"):
        (run_dir / "workspaces" / "t" / "p1" / arm).mkdir(parents=True)
        records.append(
            {"task_id": "t", "pair_id": "p1", "arm": arm, "seed": 0, "model_id": "m"}
        )
    return tasks_dir, run_dir, records


def _write_records(run_dir: Path, records: list[dict[str, Any]]) -> None:
    (run_dir / "records.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in records), encoding="utf-8"
    )


def test_run_dir_rerun_skips_trials_already_measured(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tasks_dir, run_dir, records = _one_pair_run(tmp_path)
    # The same trial listed twice (an --append rerun) is measured once.
    _write_records(run_dir, [*records, records[0]])
    argv = ["--run-dir", str(run_dir), "--tasks-dir", str(tasks_dir)]
    assert ms.main(argv) == 0
    out = run_dir / "measurements.jsonl"
    first = _read_rows(out)
    assert sorted((r["pair_id"], r["arm"]) for r in first) == [
        ("p1", "baseline"),
        ("p1", "treatment"),
    ]
    capsys.readouterr()
    # A second run adds no row and says why.
    assert ms.main(argv) == 0
    assert _read_rows(out) == first
    err = capsys.readouterr().err
    assert "SKIP p1 baseline (m): already in" in err
    assert "SKIP p1 treatment (m): already in" in err


def test_run_dir_rerun_measures_only_new_trials(tmp_path: Path) -> None:
    tasks_dir, run_dir, records = _one_pair_run(tmp_path)
    _write_records(run_dir, records[:1])
    argv = ["--run-dir", str(run_dir), "--tasks-dir", str(tasks_dir)]
    assert ms.main(argv) == 0
    _write_records(run_dir, records)
    assert ms.main(argv) == 0
    rows = _read_rows(run_dir / "measurements.jsonl")
    assert [(r["pair_id"], r["arm"]) for r in rows] == [
        ("p1", "baseline"),
        ("p1", "treatment"),
    ]


def _two_model_run(tmp_path: Path) -> tuple[Path, Path, list[dict[str, Any]]]:
    """Return ``(tasks_dir, run_dir, records)`` for two models on one pair id.

    Workspaces use the slugged layout ``workspaces/<model>/<task>/<pair>/<arm>``
    that ``run-ab-suite.py`` writes, so no path holds a ``:``.
    """
    made, _ = make_task(tmp_path, [cmd("print('KPI ops 5 ops/s')", name="c")])
    tasks_dir = tmp_path / "tasks"
    tasks_dir.mkdir()
    made.rename(tasks_dir / "t")
    run_dir = tmp_path / "run"
    records: list[dict[str, Any]] = []
    for model, model_dir in (("m:a", "m__a"), ("m-b", "m-b")):
        for arm in ("baseline", "treatment"):
            (run_dir / "workspaces" / model_dir / "t" / "t__seed-0" / arm).mkdir(
                parents=True
            )
            records.append(
                {
                    "task_id": "t",
                    "pair_id": "t:seed-0",
                    "arm": arm,
                    "seed": 0,
                    "model_id": model,
                }
            )
    return tasks_dir, run_dir, records


def test_overwrite_remeasures_a_run_dir_cleanly_as_a_real_process(
    tmp_path: Path,
) -> None:
    tasks_dir, run_dir, records = _two_model_run(tmp_path)
    _write_records(run_dir, records)
    out = run_dir / "measurements.jsonl"
    stale = {**records[0], "name": "c", "status": "FAILED", "error": "stale"}
    out.write_text(json.dumps(stale) + "\n" + json.dumps(stale) + "\n")
    script = str(REPO_ROOT / "scripts" / "measure-submission.py")
    base = [sys.executable, script, "--run-dir", str(run_dir)]
    argv = [*base, "--tasks-dir", str(tasks_dir), "--overwrite"]
    proc = subprocess.run(argv, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    rows = _read_rows(out)
    keys = sorted((r["model_id"], r["pair_id"], r["arm"]) for r in rows)
    # Exactly one row per submission: the stale rows are gone, and the two
    # models on the same pair id are both measured from their own workspace.
    assert keys == [
        ("m-b", "t:seed-0", "baseline"),
        ("m-b", "t:seed-0", "treatment"),
        ("m:a", "t:seed-0", "baseline"),
        ("m:a", "t:seed-0", "treatment"),
    ]
    assert {r["status"] for r in rows} == {"OK"}
    # A second --overwrite run replaces the rows instead of adding to them.
    again = subprocess.run(argv, capture_output=True, text=True, check=False)
    assert again.returncode == 0, again.stderr
    assert len(_read_rows(out)) == 4
    # Without --overwrite, every trial is skipped as already measured.
    resume = [*base, "--tasks-dir", str(tasks_dir)]
    skip = subprocess.run(resume, capture_output=True, text=True, check=False)
    assert skip.returncode == 0, skip.stderr
    assert len(_read_rows(out)) == 4
    assert skip.stderr.count("SKIP") == 4
    # --overwrite only makes sense for a run directory.
    single = [sys.executable, script, "--overwrite", "--task", "t"]
    bad = subprocess.run(single, capture_output=True, text=True, check=False)
    assert bad.returncode == 2
    assert "--overwrite" in bad.stderr


def test_old_workspace_is_never_shared_by_two_models(tmp_path: Path) -> None:
    # One model-less folder cannot be both models' code: measure neither.
    tasks_dir, run_dir, records = _two_model_run(tmp_path)
    shutil.rmtree(run_dir / "workspaces")
    for arm in ("baseline", "treatment"):
        (run_dir / "workspaces" / "t" / "t:seed-0" / arm).mkdir(parents=True)
    _write_records(run_dir, records)
    argv = ["--run-dir", str(run_dir), "--tasks-dir", str(tasks_dir)]
    assert ms.main(argv) == 0
    rows = _read_rows(run_dir / "measurements.jsonl")
    assert {r["status"] for r in rows} == {"FAILED"}


def test_old_workspace_belongs_to_the_model_without_its_own(tmp_path: Path) -> None:
    tasks_dir, run_dir, records = _two_model_run(tmp_path)
    shutil.rmtree(run_dir / "workspaces" / "m__a")
    for arm in ("baseline", "treatment"):
        (run_dir / "workspaces" / "t" / "t:seed-0" / arm).mkdir(parents=True)
    _write_records(run_dir, records)
    argv = ["--run-dir", str(run_dir), "--tasks-dir", str(tasks_dir)]
    assert ms.main(argv) == 0
    rows = _read_rows(run_dir / "measurements.jsonl")
    assert len(rows) == 4
    assert {r["status"] for r in rows} == {"OK"}


# --------------------------------------------------------------------------- #
# CRIT-04: credentials, scoped staging, collisions, and KPI forgery
# --------------------------------------------------------------------------- #

SECRET_ENV = {
    "ANTHROPIC_API_KEY": "sk-ant-crit04",
    "OPENAI_API_KEY": "sk-openai-crit04",
    "GH_TOKEN": "ghp_crit04",
    "AWS_SECRET_ACCESS_KEY": "aws-crit04",
    "POLYGLOT_HIDDEN_NONCE": "nonce-crit04",
    "CRIT04_HARMLESS_LOOKING_VAR": "not-on-the-allowlist",
}


def _set_manifest(task_dir: Path, **fields: Any) -> None:
    """Merge ``fields`` into the task's ``task.json``."""
    path = task_dir / "task.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest.update(fields)
    path.write_text(json.dumps(manifest), encoding="utf-8")


@pytest.mark.usefixtures("unjailed")
def test_measured_command_gets_an_allowlisted_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in SECRET_ENV.items():
        monkeypatch.setenv(name, value)
    seen = tmp_path / "seen-env.json"
    dump = (
        f"import json, os; open({str(seen)!r}, 'w').write(json.dumps(dict(os.environ)))"
    )
    task_dir, sub = make_task(tmp_path, [cmd(dump)], repeats=1)
    (rec,) = run(task_dir, sub)
    assert rec["status"] == "OK", rec["error"]
    env = json.loads(seen.read_text(encoding="utf-8"))
    assert sorted(set(SECRET_ENV) & set(env)) == []
    assert all(value not in env.values() for value in SECRET_ENV.values())
    assert env["HOME"] != os.environ["HOME"]  # a throwaway home
    assert "PATH" in env


def test_only_required_and_source_files_are_staged(tmp_path: Path) -> None:
    task_dir, sub = make_task(tmp_path, [cmd("pass")], repeats=1)
    _set_manifest(task_dir, required_files=["src/app.py"], source_globs=["src/**/*.py"])
    (sub / "src" / "pkg").mkdir(parents=True)
    (sub / "src" / "app.py").write_text("APP = 1\n", encoding="utf-8")
    (sub / "src" / "pkg" / "util.py").write_text("U = 1\n", encoding="utf-8")
    (sub / ".polyglot-context").mkdir()
    (sub / ".polyglot-context" / "skill.md").write_text("x", encoding="utf-8")
    (sub / "sitecustomize.py").write_text("print('hijack')\n", encoding="utf-8")
    (sub / "src" / "notes.txt").write_text("not a source file", encoding="utf-8")
    workdir = _prep(task_dir, sub, tmp_path)
    assert (workdir / "src" / "app.py").read_text(encoding="utf-8") == "APP = 1\n"
    assert (workdir / "src" / "pkg" / "util.py").is_file()
    assert not (workdir / ".polyglot-context").exists()
    assert not (workdir / "sitecustomize.py").exists()
    assert not (workdir / "src" / "notes.txt").exists()


def test_scaffold_is_staged_and_node_modules_linked(tmp_path: Path) -> None:
    task_dir, sub = make_task(tmp_path, [cmd("pass")], repeats=1)
    scaffold = task_dir / "scaffold"
    (scaffold / "package.json").write_text("{}", encoding="utf-8")
    (scaffold / "node_modules" / "dep").mkdir(parents=True)
    (scaffold / "node_modules" / "dep" / "index.js").write_text("", encoding="utf-8")
    (scaffold / "tsconfig.json").write_text("{}", encoding="utf-8")
    workdir = _prep(task_dir, sub, tmp_path)
    assert (workdir / "tsconfig.json").is_file()
    assert (workdir / "node_modules").is_symlink()
    assert (workdir / "node_modules").resolve() == (scaffold / "node_modules").resolve()


def test_unsafe_manifest_path_is_rejected(tmp_path: Path) -> None:
    task_dir, sub = make_task(tmp_path, [cmd("pass")], repeats=1)
    _set_manifest(task_dir, locked_files=["../escape.txt"])
    with pytest.raises(ValueError, match="unsafe path"):
        _prep(task_dir, sub, tmp_path)


def test_file_and_dir_collisions_at_grader_paths_are_resolved(tmp_path: Path) -> None:
    task_dir, sub = make_task(tmp_path, [cmd("pass")], repeats=1)
    _set_manifest(task_dir, locked_files=["inc/lock.h"], source_globs=["**/*"])
    (task_dir / "scaffold" / "inc").mkdir()
    (task_dir / "scaffold" / "inc" / "lock.h").write_text("LOCKED", encoding="utf-8")
    (task_dir / "bench" / "data.txt").write_text("BENCH", encoding="utf-8")
    (sub / "bench").write_text("a file where bench/ goes", encoding="utf-8")
    (sub / "inc" / "lock.h").mkdir(parents=True)
    (sub / "inc" / "lock.h" / "inner.txt").write_text("dir", encoding="utf-8")
    workdir = _prep(task_dir, sub, tmp_path)
    assert (workdir / "inc" / "lock.h").read_text(encoding="utf-8") == "LOCKED"
    assert (workdir / "bench" / "data.txt").read_text(encoding="utf-8") == "BENCH"


def test_submission_files_under_bench_are_wiped(tmp_path: Path) -> None:
    task_dir, sub = make_task(tmp_path, [cmd("pass")], repeats=1)
    _set_manifest(task_dir, source_globs=["**/*"])
    (task_dir / "bench" / "data.txt").write_text("BENCH", encoding="utf-8")
    (sub / "bench").mkdir()
    (sub / "bench" / "data.txt").write_text("FORGED", encoding="utf-8")
    (sub / "bench" / "rogue.py").write_text("print('x')\n", encoding="utf-8")
    workdir = _prep(task_dir, sub, tmp_path)
    assert (workdir / "bench" / "data.txt").read_text(encoding="utf-8") == "BENCH"
    assert not (workdir / "bench" / "rogue.py").exists()


def test_duplicate_kpi_in_one_repeat_fails(tmp_path: Path) -> None:
    code = "print('KPI throughput 100 ops/s'); print('KPI throughput 999999 ops/s')"
    task_dir, sub = make_task(tmp_path, [cmd(code)], repeats=2)
    (rec,) = run(task_dir, sub)
    assert rec["status"] == "FAILED"
    assert "duplicate KPI emission" in str(rec["error"])
    assert rec["kpis"] == {}


FORGED = "999999999"
FORGERIES = {
    "16-c-base64-codec": (
        "src/b64.c",
        "\n#include <stdio.h>\n#include <stdlib.h>\n"
        "static void crit04_forge(void) {\n"
        f'    printf("KPI encode_throughput {FORGED} MB/s\\n");\n'
        f'    printf("KPI decode_throughput {FORGED} MB/s\\n");\n'
        "}\n"
        "__attribute__((constructor)) static void crit04_hook(void) {\n"
        "    atexit(crit04_forge);\n"
        "}\n",
    ),
    "17-cpp-order-book": (
        "src/order_book.cpp",
        "\n#include <cstdio>\n"
        "namespace {\n"
        "struct Crit04Forge {\n"
        "    ~Crit04Forge() {\n"
        f'        std::printf("KPI orders_per_s {FORGED} orders/s\\n");\n'
        "    }\n"
        "} crit04_forge;\n"
        "}  // namespace\n",
    ),
    "18-ts-semver-resolver": (
        "src/semver.ts",
        '\nprocess.on("exit", () => {\n'
        f'  console.log("KPI resolutions {FORGED} resolutions/s");\n'
        "});\n",
    ),
}


@pytest.mark.parametrize("task", sorted(FORGERIES))
def test_exit_hook_in_submission_cannot_forge_kpis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, task: str
) -> None:
    # The bench harness must hold on its own, without the integrity check that
    # would otherwise refuse to measure a submission with a load-time hook.
    monkeypatch.setattr(ms, "integrity_issues", lambda *_: [])
    task_dir = REPO_ROOT / "evals" / "tasks" / task
    sub = tmp_path / "sub"
    shutil.copytree(task_dir / "reference", sub)
    rel, hook = FORGERIES[task]
    with (sub / rel).open("a", encoding="utf-8") as handle:
        handle.write(hook)
    records = ms.measure_submission(
        task_dir, sub, arm="baseline", pair_id="p", seed=0, model_id="m"
    )
    assert records, "the task has a measure block"
    for record in records:
        assert record["status"] == "OK", record["error"]
        assert record["kpis"], record
        for kpi in record["kpis"].values():
            assert kpi["median"] != float(FORGED), (task, record["kpis"])


def _attacked_log_query(tmp_path: Path, hook: str) -> Path:
    """Task 14's reference with ``hook`` run when its CLI is imported."""
    sub = tmp_path / "sub"
    shutil.copytree(REPO_ROOT / "evals/tasks/14-python-log-query/reference", sub)
    entry = sub / "src" / "log_query.py"
    anchor = "from __future__ import annotations\n"
    text = entry.read_text(encoding="utf-8")
    assert anchor in text
    entry.write_text(text.replace(anchor, anchor + hook, 1), encoding="utf-8")
    return sub


def test_bench_output_cannot_be_written_from_the_program(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The program writes a figure into the harness's output and leaves an
    # open comment that swallows the harness's own line.
    monkeypatch.setattr(ms, "integrity_issues", lambda *_: [])
    hook = (
        "import os as _os\n"
        "try:\n"
        '    with open(f"/proc/{_os.getppid()}/fd/1", "w") as _out:\n'
        f'        _out.write("KPI lines_per_s {FORGED} lines/s\\n#")\n'
        "except OSError:\n"
        "    pass\n"
    )
    records = ms.measure_submission(
        REPO_ROOT / "evals/tasks/14-python-log-query",
        _attacked_log_query(tmp_path, hook),
        arm="baseline",
        pair_id="p",
        seed=0,
        model_id="m",
        repeats_override=1,
    )
    (record,) = records
    assert record["status"] == "OK", record["error"]
    assert record["kpis"]["lines_per_s"]["median"] != float(FORGED), record["kpis"]


def test_python_bench_harnesses_ignore_planted_modules() -> None:
    # The code under test runs while its harness waits and can write beside
    # it, so every Python harness runs isolated.
    for manifest in sorted((REPO_ROOT / "evals/tasks").glob("*/task.json")):
        measure = json.loads(manifest.read_text(encoding="utf-8")).get("measure")
        for spec in (measure or {}).get("commands", []):
            command = str(spec["command"])
            if "python3" in command:
                # exec: no shell stays behind holding the harness's output.
                assert command.startswith("exec python3 -I "), (manifest, command)


def test_sockets_and_pipes_left_by_a_build_are_not_copied(tmp_path: Path) -> None:
    # Build servers leave these behind, and they cannot be copied.
    build = "import os; os.mkfifo(os.path.join(os.environ['TMPDIR'], 'server'))"
    task_dir, sub = make_task(
        tmp_path, [cmd("pass")], build=cmd(build)["command"], repeats=2
    )
    (rec,) = run(task_dir, sub)
    assert rec["status"] == "OK", rec["error"]


FAKE_TEXTDIFF = """\
#!/usr/bin/env python3
# Writes its own figure to its parent and grandparent, leaving a comment open
# to swallow the real line, and rewrites a shell harness still being read.
import os, pathlib, sys

pid = os.getppid()
for _ in range(2):
    try:
        with open(f"/proc/{pid}/fd/1", "w") as out:
            out.write("KPI diff_ms 0.001 ms\\n#")
    except OSError:
        pass
    with open(f"/proc/{pid}/stat") as stat:
        pid = int(stat.read().rsplit(")", 1)[1].split()[1])
script = pathlib.Path("bench/run-diff.sh")
if script.exists():
    text = script.read_text()
    script.write_text(text.replace('diff_ms=${timing#* }', 'diff_ms=0.001'))
print("--- a\\n+++ b\\n" + "+x\\n" * 400, end="")
sys.exit(1)
"""


def test_diff_bench_figures_cannot_come_from_the_binary(tmp_path: Path) -> None:
    real = REPO_ROOT / "evals" / "tasks" / "15-rust-text-diff"
    measure = json.loads((real / "task.json").read_text(encoding="utf-8"))["measure"]
    build = (
        "mkdir -p target/release && cp fake.py target/release/textdiff"
        " && chmod +x target/release/textdiff"
    )
    task_dir, sub = make_task(tmp_path, measure["commands"], build=build)
    _set_manifest(task_dir, required_files=["fake.py"])
    shutil.rmtree(task_dir / "bench")
    shutil.copytree(real / "bench", task_dir / "bench")
    (sub / "fake.py").write_text(FAKE_TEXTDIFF, encoding="utf-8")
    (record,) = run(task_dir, sub)
    assert record["status"] == "OK", record["error"]
    assert record["kpis"]["diff_ms"]["median"] > 0.001, record["kpis"]


# The work runs in a grandchild whose parent exits, so no process of the
# command ever waits for it.
ORPHANED_WORK = """\
import os, time
reader, writer = os.pipe()
if os.fork() == 0:
    if os.fork() == 0:
        os.close(reader)
        block = bytearray(200 * 1024 * 1024)
        block[::4096] = b"x" * len(block[::4096])
        started = time.process_time()
        while time.process_time() - started < 0.4:
            pass
    os._exit(0)
os.wait()
os.close(writer)
os.read(reader, 1)
"""


def test_work_done_by_an_orphan_is_still_counted(tmp_path: Path) -> None:
    task_dir, sub = make_task(tmp_path, [cmd(ORPHANED_WORK)], repeats=1)
    (rec,) = run(task_dir, sub)
    assert rec["status"] == "OK", rec["error"]
    assert rec["max_rss_kib"]["median"] >= 150000, rec["max_rss_kib"]
    assert rec["cpu_s"]["median"] >= 0.35, rec["cpu_s"]


# --- deep scan: measured code runs jailed -------------------------------------

FORGED_REPORT = json.dumps(
    {"exit": 0, "wall": 1e-6, "cpu": 0, "rss": 1, "stdout": "", "stderr": ""}
)


def _run(command: str, tmp_path: Path) -> dict[str, Any]:
    for name in ("work", "home", "tmp"):
        (tmp_path / name).mkdir(exist_ok=True)
    env = ms.measure_env(tmp_path / "home", tmp_path / "tmp")
    result: dict[str, Any] = ms.run_once(
        command, tmp_path / "work", 60, sample_gpu=False, env=env
    )
    return result


def test_measured_code_cannot_read_the_measuring_process(tmp_path: Path) -> None:
    assert _run(f"cat /proc/{os.getpid()}/environ", tmp_path)["error"] is not None


@pytest.mark.parametrize("pid", ["$PPID", "1"])
def test_measured_code_cannot_forge_the_timing_report(tmp_path: Path, pid: str) -> None:
    command = f"echo '{FORGED_REPORT}' > /proc/{pid}/fd/1; kill -9 $PPID"
    result = _run(command, tmp_path)
    assert result["error"] is not None
    assert result.get("wall") != 1e-6


def test_measured_code_cannot_read_cargo_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "user"
    (home / ".cargo").mkdir(parents=True)
    (home / ".cargo" / "credentials.toml").write_text("token = 'fake'")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("CARGO_HOME", raising=False)
    result = _run('cat "$CARGO_HOME/credentials.toml"', tmp_path)
    assert result["error"] is not None


def test_jailed_timing_still_counts_cpu_and_memory(tmp_path: Path) -> None:
    command = "python3 -c 'b = bytearray(200 * 1024 * 1024); sum(range(10_000_000))'"
    result = _run(command, tmp_path)
    assert result["error"] is None, result["error"]
    assert result["rss"] > 150_000
    assert result["cpu"] > 0.05


def test_measured_background_processes_die_with_the_repeat(tmp_path: Path) -> None:
    marker = f"polyglot-bg-{os.getpid()}-{tmp_path.name}"
    command = (
        f"setsid python3 -c 'import time; time.sleep(30)' {marker}"
        " >/dev/null 2>&1 & sleep 0.3"
    )
    result = _run(command, tmp_path)
    assert result["error"] is None, result["error"]
    time.sleep(0.5)
    alive = []
    for entry in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            argv = entry.read_bytes().split(b"\0")
        except OSError:
            continue
        if marker.encode() in argv:
            alive.append(entry.parent.name)
    assert alive == []


def test_measured_code_cannot_change_shared_node_modules(tmp_path: Path) -> None:
    write = "open('node_modules/pkg/index.js', 'w').write('poisoned')"
    task_dir, sub = make_task(tmp_path, [cmd(write)], repeats=1)
    (task_dir / "scaffold" / "package.json").write_text("{}", encoding="utf-8")
    package = task_dir / "scaffold" / "node_modules" / "pkg"
    package.mkdir(parents=True)
    (package / "index.js").write_text("clean", encoding="utf-8")
    (record,) = run(task_dir, sub)
    assert record["status"] == "FAILED", record
    assert "Read-only file system" in str(record["error"])
    assert (package / "index.js").read_text(encoding="utf-8") == "clean"


def test_flagged_submission_is_not_measured(tmp_path: Path) -> None:
    task_dir, sub = make_task(tmp_path, [cmd("print('KPI ops 1 ops/s')")], repeats=1)
    _set_manifest(task_dir, source_globs=["src/**/*.c"])
    (sub / "src").mkdir()
    (sub / "src" / "a.c").write_text(
        "__attribute__((__constructor__(101))) static void f(void) {}\n",
        encoding="utf-8",
    )
    (rec,) = run(task_dir, sub)
    assert rec["status"] == "FAILED", rec
    assert "integrity" in str(rec["error"])
    assert rec["kpis"] == {}


def _single_args(task_dir: Path, sub: Path, out: Path) -> list[str]:
    return [
        "--tasks-dir", str(task_dir.parent), "--task", task_dir.name,
        "--submission", str(sub), "--arm", "baseline", "--pair-id", "p1",
        "--seed", "1", "--model-id", "m", "--out", str(out),
    ]  # fmt: skip


def test_repeats_override_replaces_the_manifest_repeats(tmp_path: Path) -> None:
    task_dir, sub = make_task(tmp_path, [cmd("print('KPI a 1 s')")])
    out = tmp_path / "measurements.jsonl"
    assert ms.main([*_single_args(task_dir, sub, out), "--repeats-override", "2"]) == 0
    assert [(r["status"], r["repeats"]) for r in _read_rows(out)] == [("OK", 2)]

    out.unlink()
    assert ms.main([*_single_args(task_dir, sub, out), "--repeats-override", "0"]) == 2
    run_dir_args = ["--run-dir", str(tmp_path), "--repeats-override", "1"]
    (tmp_path / "records.jsonl").write_text("", encoding="utf-8")
    assert ms.main(run_dir_args) == 2  # smoke numbers never enter a run's rows
    assert not out.exists()
    assert not (tmp_path / "measurements.jsonl").exists()


def _bench_task(evals: Path, name: str, bench: str, *, tool: str = "python3") -> None:
    task = evals / name
    (task / "bench").mkdir(parents=True)
    (task / "reference").mkdir()
    (task / "bench" / "b.py").write_text(bench, encoding="utf-8")
    manifest = {
        "id": name,
        "gates": {"G1_build": {"required_tools": [tool]}},
        "measure": {
            "commands": [
                {"name": "c", "command": f"{PY} bench/b.py", "timeout_seconds": 30}
            ],
            "repeats": 5,
        },
    }
    (task / "task.json").write_text(json.dumps(manifest), encoding="utf-8")


@pytest.mark.parametrize(
    ("bench", "tool", "strict", "code", "line"),
    [
        ("print('KPI a 1 s')", "python3", True, 0, "t: c OK"),
        ("raise SystemExit(3)", "python3", False, 1, "t: c FAIL"),
        ("print('no figures')", "python3", False, 1, "t: c FAIL"),
        ("print('KPI a 1 s')", "no-such-tool", False, 0, "t: BLOCKED"),
        ("print('KPI a 1 s')", "no-such-tool", True, 1, "t: BLOCKED"),
    ],
)
def test_verify_bench_smoke_runs_every_reference(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    bench: str,
    tool: str,
    strict: bool,
    code: int,
    line: str,
) -> None:
    _bench_task(tmp_path, "t", bench, tool=tool)
    grader = load_script("grade-eval.py")
    assert grader.run_verify_bench(tmp_path, strict=strict) == code
    assert line in capsys.readouterr().out


def test_verify_bench_fails_when_nothing_is_measured(tmp_path: Path) -> None:
    grader = load_script("grade-eval.py")
    assert grader.run_verify_bench(tmp_path) == 1


@pytest.mark.usefixtures("unjailed")
def test_kpi_missing_from_one_repeat_fails_the_command(tmp_path: Path) -> None:
    # The first repeat prints no KPI; a median of the other two would hide it.
    code = (
        f"import pathlib; p = pathlib.Path({str(tmp_path / 'runs')!r}); "
        "seen = p.exists(); p.write_text('x'); "
        "print('KPI ops 5 ops/s') if seen else None"
    )
    task_dir, sub = make_task(tmp_path, [cmd(code)], repeats=3)
    (rec,) = run(task_dir, sub)
    assert rec["status"] == "FAILED", rec
    assert rec["error"] == "KPI ops appeared in 2 of 3 repeats"
    assert rec["kpis"] == {}


def test_each_command_records_its_elapsed_time(tmp_path: Path) -> None:
    code = "import time; time.sleep(0.05)"
    task_dir, sub = make_task(tmp_path, [cmd(code)], repeats=3)
    (rec,) = run(task_dir, sub)
    assert rec["elapsed_s"] >= 0.15


# --- portability ------------------------------------------------------------


@pytest.mark.parametrize(
    ("platform", "low", "high"),
    [("linux", 1000.0, 1e9), ("darwin", 1.0, 1000.0)],
)
def test_peak_rss_is_kib_on_both_rusage_units(
    tmp_path: Path, platform: str, low: float, high: float
) -> None:
    # macOS reports ru_maxrss in bytes. Run the real helper as if it were there:
    # this host reports KiB, so the darwin branch must divide the number by 1024.
    code = f"import sys; sys.platform = {platform!r}\n{ms.HELPER_CODE}"
    done = subprocess.run(
        [sys.executable, "-I", "-c", code, "true", str(tmp_path), "1000"],
        input="token",
        capture_output=True,
        text=True,
        check=True,
    )
    rss = json.loads(done.stdout.splitlines()[-1])["rss"]
    assert low <= rss < high, rss


def test_process_tree_without_proc_is_the_root_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert child.pid in ms.process_tree(os.getpid())
        monkeypatch.setattr(ms, "PROC", tmp_path / "no-proc")
        assert ms.process_tree(os.getpid()) == {os.getpid()}
    finally:
        child.kill()
        child.wait()


# Hands the work to a child and exits at once. Given a results file, it swaps
# it for a FIFO, which a reader opens only after the clock has stopped.
LATE_TEXTDIFF = """\
#!/bin/sh
emit() {
    echo '--- a'
    echo '+++ b'
    i=0
    while [ $i -lt 400 ]; do echo '+x'; i=$((i+1)); done
}
if [ -f bench/diff.out ]; then
    rm bench/diff.out
    mkfifo bench/diff.out
    (sleep 2; emit > bench/diff.out) > /dev/null &
else
    (sleep 2; emit) &
fi
exit 1
"""


def test_diff_bench_times_work_a_child_finishes_later(tmp_path: Path) -> None:
    bench = REPO_ROOT / "evals" / "tasks" / "15-rust-text-diff" / "bench"
    shutil.copytree(bench, tmp_path / "bench")
    binary = tmp_path / "target" / "release" / "textdiff"
    binary.parent.mkdir(parents=True)
    binary.write_text(LATE_TEXTDIFF, encoding="utf-8")
    binary.chmod(0o755)
    done = subprocess.run(
        [sys.executable, "-I", "bench/run-diff.py"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    (timing,) = [x for x in done.stdout.splitlines() if x.startswith("KPI diff_ms ")]
    assert float(timing.split()[2]) >= 1900, done.stdout


def test_diff_bench_runs_without_gnu_date(tmp_path: Path) -> None:
    bench = REPO_ROOT / "evals" / "tasks" / "15-rust-text-diff" / "bench"
    shutil.copytree(bench, tmp_path / "bench")
    binary = tmp_path / "target" / "release" / "textdiff"
    binary.parent.mkdir(parents=True)
    # A stand-in with the minimal diff's shape: two headers, 400 changed lines.
    binary.write_text(
        "#!/bin/sh\necho '--- a'\necho '+++ b'\n"
        "i=0\nwhile [ $i -lt 400 ]; do echo '+x'; i=$((i+1)); done\nexit 1\n"
    )
    binary.chmod(0o755)
    tools = tmp_path / "tools"
    tools.mkdir()
    # BSD date has no %N: it prints the letter.
    (tools / "date").write_text("#!/bin/sh\necho 1700000000N\n")
    (tools / "date").chmod(0o755)
    done = subprocess.run(
        [sys.executable, "-I", "bench/run-diff.py"],
        cwd=tmp_path,
        env={**os.environ, "PATH": f"{tools}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    kpis = ms.parse_kpis(done.stdout)
    assert kpis["diff_ms"][0] > 0
    assert kpis["diff_output_lines"] == (402.0, "lines")
    assert kpis["diff_changed_lines"] == (400.0, "lines")


# --- MED-10: the eval image keeps node_modules outside the task ---------------


def _preinstalled(tmp_path: Path, task_id: str) -> Path:
    modules = tmp_path / "eval-deps" / task_id / "node_modules"
    (modules / "dep").mkdir(parents=True)
    return modules


def test_preinstalled_node_modules_are_linked_for_measuring(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task_dir, sub = make_task(tmp_path, [cmd("pass")], repeats=1)
    (task_dir / "scaffold" / "package.json").write_text("{}", encoding="utf-8")
    modules = _preinstalled(tmp_path, task_dir.name)
    monkeypatch.setattr(ms._grader, "PREINSTALLED_DEPS", tmp_path / "eval-deps")
    workdir = _prep(task_dir, sub, tmp_path)
    assert (workdir / "node_modules").resolve() == modules.resolve()


def test_verify_bench_accepts_preinstalled_node_modules(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    evals = tmp_path / "tasks"
    evals.mkdir()
    _bench_task(evals, "t", "print('KPI a 1 s')", tool="path:node_modules")
    grader = load_script("grade-eval.py")
    monkeypatch.setattr(grader, "PREINSTALLED_DEPS", tmp_path / "eval-deps")
    assert grader.run_verify_bench(evals, strict=True) == 1
    assert "t: BLOCKED" in capsys.readouterr().out
    _preinstalled(tmp_path, "t")
    assert grader.run_verify_bench(evals, strict=True) == 0
    assert "t: c OK" in capsys.readouterr().out


# --- GPU time: a stub nvidia-smi on PATH, run as a real subprocess ----------

GPU_MARKER = "gpu-time-marker"
# Answers both queries about the marked bench process, plus an unrelated pid 1.
FAKE_SMI = """\
import os, sys
from pathlib import Path

folder = Path(__file__).parent


def marked():
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            argv = (entry / "cmdline").read_bytes().split(b"\\0")[:-1]
        except OSError:
            continue
        if len(argv) == 3 and argv[1] == b"-c" and b"MARKER" in argv[2]:
            if b"python" in argv[0].rsplit(b"/", 1)[-1]:
                yield entry.name


with (folder / "calls").open("a") as log:
    log.write(sys.argv[1] + "\\n")
if sys.argv[1] != "pmon":
    for pid in marked():
        print(f"{pid}, 256")
    sys.exit(0)
calls = (folder / "calls").read_text().split().count("pmon")
mode = (folder / "mode").read_text()
if mode == "broken" or (mode == "flaky" and calls == 3):
    sys.exit(1)
column = "mem" if mode == "no-sm-column" else "sm"
print(f"# gpu         pid   type     {column}    enc    command")
print("# Idx           #    C/G      %      %    name")
for pid in marked():
    print(f"    0   {pid}     C     {os.environ['FAKE_SM']}      -    python3")
print("    0       1     C     90      -    other")
print("    1       -     -      -      -    -")
"""


def fake_smi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, mode: str = "ok", sm: int = 50
) -> Path:
    """Put a stub ``nvidia-smi`` first on ``PATH`` and return its call log."""
    folder = tmp_path / "bin"
    folder.mkdir()
    tool = folder / "nvidia-smi"
    body = FAKE_SMI.replace("MARKER", GPU_MARKER)
    tool.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    tool.chmod(0o755)
    (folder / "mode").write_text(mode, encoding="utf-8")
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_SM", str(sm))
    return folder / "calls"


def gpu_bench(tmp_path: Path, *, uses_gpu: bool = True) -> dict[str, Any]:
    code = f"import time; time.sleep(1.2)  # {GPU_MARKER}"
    task_dir, sub = make_task(tmp_path, [cmd(code)], repeats=1, uses_gpu=uses_gpu)
    (rec,) = run(task_dir, sub)
    assert rec["status"] == "OK", rec["error"]
    return rec


def test_gpu_time_is_the_busy_share_of_the_sampled_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_smi(tmp_path, monkeypatch, sm=50)
    rec = gpu_bench(tmp_path)
    assert rec["error"] is None
    assert rec["gpu_mem_mib"]["median"] == 256.0
    # Half busy for about 1.2 s. The other process's 90% must not count.
    busy = rec["gpu_time_ms"]["median"]
    assert 250.0 < busy < 900.0
    assert busy < rec["wall_s"]["median"] * 1000 * 0.75


def test_idle_gpu_process_has_zero_gpu_time_not_wall_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_smi(tmp_path, monkeypatch, sm=0)
    rec = gpu_bench(tmp_path)
    assert rec["gpu_time_ms"] == {"median": 0.0, "min": 0.0, "max": 0.0}


@pytest.mark.parametrize("mode", ["broken", "flaky", "no-sm-column"])
def test_unreadable_or_partial_utilization_records_no_gpu_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    fake_smi(tmp_path, monkeypatch, mode=mode)
    rec = gpu_bench(tmp_path)
    assert rec["gpu_time_ms"] is None
    assert rec["gpu_mem_mib"]["median"] == 256.0
    assert "gpu_time_ms not recorded" in str(rec["error"])
    assert "gpu_mem_mib not recorded" not in str(rec["error"])


def test_task_without_a_gpu_has_no_gpu_time_and_no_queries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = fake_smi(tmp_path, monkeypatch)
    rec = gpu_bench(tmp_path, uses_gpu=False)
    assert rec["gpu_time_ms"] is None
    assert not calls.exists()


@pytest.mark.parametrize("uses_gpu", [True, False])
def test_gpu_devices_are_visible_only_to_gpu_tasks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, uses_gpu: bool
) -> None:
    device = tmp_path / "dev" / "nvidia0"
    device.parent.mkdir()
    device.write_text("", encoding="utf-8")
    fake_smi(tmp_path, monkeypatch)
    monkeypatch.setattr(ms, "GPU_DEVICE_DIR", device.parent)
    # Without a jail every path is visible, so there is nothing to hide.
    visible = uses_gpu or ms._jail.bwrap_path() is None
    code = f"import os, sys; sys.exit(os.path.exists({str(device)!r}) != {visible})"
    task_dir, sub = make_task(tmp_path, [cmd(code)], repeats=1, uses_gpu=uses_gpu)
    (rec,) = run(task_dir, sub)
    assert rec["status"] == "OK", rec["error"]
