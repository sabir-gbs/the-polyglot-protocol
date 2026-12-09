"""Tests for ``scripts/review-pairs.py`` (blind dual-auditor review and judge).

No test calls a real model CLI: stub ``claude`` and ``codex`` executables are put
first on ``PATH``. The stubs log every call (arguments, working directory,
prompt, start and end time) so tests can check what each reviewer was sent.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from conftest import REPO_ROOT, load_script

PROFILE = REPO_ROOT / "profiles" / "uplift-benchmark.md"
TASK_ID = "t1-demo"
PAIR_ID = "t1-demo:seed-0"
CRITERIA = (
    "correctness",
    "edge_cases",
    "errors",
    "performance",
    "memory",
    "safety",
    "clarity",
    "tests",
    "scope",
    "maintainability",
)


def _mod() -> ModuleType:
    return load_script("review-pairs.py")


def _auditor_text(marker: str = "m1") -> str:
    """Return a valid auditor output with prose, 20 scores, 2 findings, a guess."""
    lines = ["Here is my review.", ""]
    for side, base in (("A", 7), ("B", 4)):
        lines.extend(
            f"SCORE {side} {name}: {(base + i) % 11}" for i, name in enumerate(CRITERIA)
        )
    lines.append(
        f"FINDING HIGH B src/main.py:12 test:test_empty :: empty input crashes {marker}"
    )
    lines.append("FINDING LOW A src/util.py:3 code :: unused helper")
    lines.append("GUESS A 70")
    lines.append("Thanks.")
    return "\n".join(lines) + "\n"


JUDGE_TEXT = (
    "Merged review follows.\n"
    "JUDGED HIGH B src/main.py:12 agreed :: empty input crashes\n"
    "JUDGED LOW A src/util.py:3 sol-only :: unused helper\n"
    "INSIGHT 1 :: A handles empty input; B crashes.\n"
    "INSIGHT 2 :: A has fewer unused helpers.\n"
)


# --------------------------------------------------------------------------- #
# Contract parsing
# --------------------------------------------------------------------------- #


def test_valid_auditor_output_parses() -> None:
    mod = _mod()
    result = mod.parse_auditor_output(_auditor_text())
    assert list(result.scores) == ["A", "B"]
    assert list(result.scores["A"]) == list(CRITERIA)
    assert result.scores["A"]["correctness"] == 7
    assert result.scores["A"]["maintainability"] == (7 + 9) % 11
    assert result.scores["B"]["correctness"] == 4
    assert result.findings == [
        {
            "severity": "HIGH",
            "side": "B",
            "location": "src/main.py:12",
            "evidence": "test:test_empty",
            "description": "empty input crashes m1",
        },
        {
            "severity": "LOW",
            "side": "A",
            "location": "src/util.py:3",
            "evidence": "code",
            "description": "unused helper",
        },
    ]
    assert result.guess == {"side": "A", "confidence": 70}


def _drop_first_score(text: str) -> str:
    lines = text.splitlines()
    first = next(i for i, line in enumerate(lines) if line.startswith("SCORE"))
    del lines[first]
    return "\n".join(lines)


def _duplicate_score(text: str) -> str:
    return text + "SCORE A correctness: 5\n"


AUDITOR_MUTATIONS: dict[str, Callable[[str], str]] = {
    "19 scores": _drop_first_score,
    "duplicate score": _duplicate_score,
    "score of 11": lambda t: t.replace(
        "SCORE A correctness: 7", "SCORE A correctness: 11"
    ),
    "unknown criterion": lambda t: t.replace("SCORE A clarity:", "SCORE A style:"),
    "FINDING SEVERE": lambda t: t.replace("FINDING LOW", "FINDING SEVERE"),
    "missing ::": lambda t: t.replace("code :: unused", "code unused"),
    "two GUESS lines": lambda t: t + "GUESS B 40\n",
    "GUESS C 50": lambda t: t.replace("GUESS A 70", "GUESS C 50"),
    "decorated score": lambda t: t.replace(
        "SCORE A correctness: 7", "**SCORE A correctness: 7**"
    ),
    "bad evidence": lambda t: t.replace("test:test_empty", "hunch"),
    "guess over 100": lambda t: t.replace("GUESS A 70", "GUESS A 101"),
}


@pytest.mark.parametrize("case", sorted(AUDITOR_MUTATIONS))
def test_auditor_contract_errors(case: str) -> None:
    mod = _mod()
    bad = AUDITOR_MUTATIONS[case](_auditor_text())
    assert bad != _auditor_text()
    with pytest.raises(mod.ContractError):
        mod.parse_auditor_output(bad)


def test_valid_judge_output_parses() -> None:
    mod = _mod()
    result = mod.parse_judge_output(JUDGE_TEXT)
    assert result.judged[0] == {
        "severity": "HIGH",
        "side": "B",
        "location": "src/main.py:12",
        "agreement": "agreed",
        "description": "empty input crashes",
    }
    assert result.judged[1]["agreement"] == "sol-only"
    assert result.insights == [
        {"rank": 1, "text": "A handles empty input; B crashes."},
        {"rank": 2, "text": "A has fewer unused helpers."},
    ]


JUDGE_NONE_TEXT = (
    "Neither auditor found a real defect.\n"
    "JUDGED NONE\n"
    "INSIGHT 1 :: A and B both pass every hidden test.\n"
)


def test_judged_none_means_no_merged_finding() -> None:
    result = _mod().parse_judge_output(JUDGE_NONE_TEXT)
    assert result.judged == []
    assert result.insights == [
        {"rank": 1, "text": "A and B both pass every hidden test."}
    ]


def test_judge_prompt_documents_judged_none() -> None:
    prompt = (REPO_ROOT / "evals" / "review" / "judge-prompt.md").read_text(
        encoding="utf-8"
    )
    assert "JUDGED NONE" in prompt


JUDGE_NONE_MUTATIONS: dict[str, Callable[[str], str]] = {
    "NONE beside a finding": lambda t: t.replace(
        "JUDGED NONE\n", "JUDGED NONE\nJUDGED LOW A src/x.py:1 agreed :: nit\n"
    ),
    "NONE twice": lambda t: t.replace("JUDGED NONE\n", "JUDGED NONE\nJUDGED NONE\n"),
    "NONE without insights": lambda t: "\n".join(
        line for line in t.splitlines() if not line.startswith("INSIGHT")
    ),
    "NONE with trailing text": lambda t: t.replace("JUDGED NONE", "JUDGED NONE found"),
}


@pytest.mark.parametrize("case", sorted(JUDGE_NONE_MUTATIONS))
def test_judged_none_contract_errors(case: str) -> None:
    mod = _mod()
    bad = JUDGE_NONE_MUTATIONS[case](JUDGE_NONE_TEXT)
    assert bad != JUDGE_NONE_TEXT
    with pytest.raises(mod.ContractError):
        mod.parse_judge_output(bad)


JUDGE_MUTATIONS: dict[str, Callable[[str], str]] = {
    "zero JUDGED lines": lambda t: "\n".join(
        line for line in t.splitlines() if not line.startswith("JUDGED")
    ),
    "INSIGHT rank gap": lambda t: t.replace("INSIGHT 2 ::", "INSIGHT 3 ::"),
    "unknown agreement tag": lambda t: t.replace("sol-only", "both"),
    "zero INSIGHT lines": lambda t: "\n".join(
        line for line in t.splitlines() if not line.startswith("INSIGHT")
    ),
    "eleven insights": lambda t: (
        t + "".join(f"INSIGHT {n} :: extra point {n}.\n" for n in range(3, 12))
    ),
}


@pytest.mark.parametrize("case", sorted(JUDGE_MUTATIONS))
def test_judge_contract_errors(case: str) -> None:
    mod = _mod()
    bad = JUDGE_MUTATIONS[case](JUDGE_TEXT)
    assert bad != JUDGE_TEXT
    with pytest.raises(mod.ContractError):
        mod.parse_judge_output(bad)


# --------------------------------------------------------------------------- #
# Profile
# --------------------------------------------------------------------------- #


def test_benchmark_profile_validates() -> None:
    validator = load_script("validate-workspace.py")
    data = validator.extract_profile_json(PROFILE.read_text(encoding="utf-8"))
    errors, warnings = validator.validate_profile(data, date(2026, 12, 5))
    assert errors == []
    assert warnings == []
    roles = _mod().load_profile(PROFILE)
    assert set(roles) == {"auditor_a", "auditor_b", "judge"}
    assert "codex exec" in roles["auditor_a"].command
    assert "--effort high" in roles["auditor_b"].command
    assert "--effort medium" in roles["judge"].command
    assert roles["auditor_a"].model != roles["auditor_b"].model
    # Claude reviewers must not load MCP servers from user or project config.
    for role in ("auditor_b", "judge"):
        assert "--strict-mcp-config" in roles[role].command, role


# --------------------------------------------------------------------------- #
# End-to-end pipeline with stub CLIs
# --------------------------------------------------------------------------- #

STUB_COMMON = """
import json, os, sys, time
from pathlib import Path

stub_dir = Path(os.environ["STUB_DIR"])


def arg_after(flag):
    args = sys.argv[1:]
    return args[args.index(flag) + 1] if flag in args else None


def setting(kind, model, default):
    path = stub_dir / f"{kind}-{model}"
    return path.read_text(encoding="utf-8") if path.is_file() else default


def parent_cmdline():
    path = Path(f"/proc/{os.getppid()}/cmdline")
    if not path.is_file():
        return ""
    return path.read_bytes().replace(b"\\0", b" ").decode("utf-8", "replace")


def mark_start(model):
    with (stub_dir / f"starts-{model}").open("a", encoding="utf-8") as handle:
        handle.write(f"{os.getpid()}\\n")
    if setting("kill", model, ""):
        os.kill(os.getpid(), 9)


def log_call(cli, model, prompt, start):
    record = {
        "cli": cli,
        "model": model,
        "cwd": os.getcwd(),
        "prompt": prompt,
        "start": start,
        "end": time.time(),
        "args": sys.argv[1:],
        "parent_cmdline": parent_cmdline(),
        "env": dict(os.environ),
    }
    with (stub_dir / "calls.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\\n")
"""

CLAUDE_STUB = """
start = time.time()
model = arg_after("--model")
prompt = sys.stdin.read()
mark_start(model)
time.sleep(float(setting("sleep", model, "0")))
text = setting("out", model, "no output configured")
cost = float(setting("cost", model, "0.01"))
log_call("claude", model, prompt, start)
print(setting("raw", model, json.dumps({
    "result": text,
    "total_cost_usd": cost,
    "usage": {"input_tokens": 1200, "output_tokens": 340},
    "duration_ms": 5,
})))
sys.exit(int(setting("exit", model, "0")))
"""

CODEX_STUB = """
start = time.time()
model = arg_after("-m")
out_file = arg_after("-o")
prompt = sys.stdin.read()
mark_start(model)
time.sleep(float(setting("sleep", model, "0")))
Path(out_file).write_text(setting("out", model, "no output"), encoding="utf-8")
log_call("codex", model, prompt, start)
usage = {
    "input_tokens": 1000,
    "cached_input_tokens": 200,
    "output_tokens": 300,
    "reasoning_output_tokens": 100,
    "total_tokens": 1300,
}
events = [{"type": "thread.started", "thread_id": "x"}]
events.append({"type": "turn.completed", "usage": usage})
print(setting("raw", model, "\\n".join(json.dumps(e) for e in events)))
sys.exit(int(setting("exit", model, "0")))
"""


def _builder_usage(cost: float) -> dict[str, object]:
    """Return a trial-record ``usage`` block with builder cost ``cost``."""
    return {
        "cost_usd": cost,
        "input_tokens": 100,
        "output_tokens": 50,
        "duration_ms": 1000,
        "calls": 1,
    }


class Harness:
    """A temp run directory, stub CLIs, and helpers to run ``review-pairs``."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.mod = _mod()
        self.roles = self.mod.load_profile(PROFILE)
        self.run_dir = tmp_path / "run"
        self.tasks_dir = tmp_path / "tasks"
        self.stub_dir = tmp_path / "stub"
        self.stub_dir.mkdir()
        self.blind_calls: list[dict[str, object]] = []
        self.strip_modes: list[str] = []
        self.keeps: list[tuple[str, ...] | None] = []
        self.blind_models: list[str | None] = []
        self.leaks: dict[str, list[str]] = {"A": [], "B": []}
        self._write_stubs(tmp_path / "bin", monkeypatch)
        self._write_run()
        # Default: every reviewer returns a valid contract.
        self.set_output("auditor_a", _auditor_text("marker-from-auditor-a"))
        self.set_output("auditor_b", _auditor_text("marker-from-auditor-b"))
        self.set_output("judge", JUDGE_TEXT)

    def _write_stubs(self, bin_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        bin_dir.mkdir()
        for name, body in (("claude", CLAUDE_STUB), ("codex", CODEX_STUB)):
            path = bin_dir / name
            path.write_text(
                f"#!{sys.executable}\n{STUB_COMMON}\n{body}", encoding="utf-8"
            )
            path.chmod(0o755)
        monkeypatch.setenv(
            "PATH", f"{bin_dir}:{Path(sys.executable).parent}:/usr/bin:/bin"
        )
        monkeypatch.setenv("STUB_DIR", str(self.stub_dir))

    def _write_run(self) -> None:
        task_dir = self.tasks_dir / TASK_ID
        task_dir.mkdir(parents=True)
        (task_dir / "prompt.md").write_text(
            "# Demo task\n\nBuild a widget counter. Handle empty input.\n",
            encoding="utf-8",
        )
        self.run_dir.mkdir()
        records = []
        for arm, g4, edge in (("baseline", "FAIL", 11), ("treatment", "PASS", 17)):
            workspace = self.run_dir / "workspaces" / TASK_ID / PAIR_ID / arm
            (workspace / "src").mkdir(parents=True)
            (workspace / "src" / "main.py").write_text(
                f"print('{arm}-code')\n", encoding="utf-8"
            )
            gates = {
                gate: {
                    "status": "PASS",
                    "command": "true",
                    "exit_code": 0,
                    "evidence": f"exit 0 in /tmp/ws/{arm}/src",
                }
                for gate in (
                    "G1_build",
                    "G2_lint",
                    "G3_types_sanitizers",
                    "G5_safety",
                    "G6_hygiene",
                )
            }
            gates["G4_tests"] = {
                "status": g4,
                "command": "pytest hidden",
                "exit_code": 0 if g4 == "PASS" else 1,
                "evidence": (
                    f"{arm.upper()} test_empty_input failed\nEDGE_CASES {edge}/20"
                ),
            }
            records.append(
                {
                    "task_id": TASK_ID,
                    "pair_id": PAIR_ID,
                    "arm": arm,
                    "seed": 0,
                    "model_id": "builder-model",
                    "overall_status": "PASS" if g4 == "PASS" else "FAIL",
                    "passed_gates": 6 if g4 == "PASS" else 5,
                    "applicable_gates": 6,
                    "gates": dict(sorted(gates.items())),
                    "edge_cases": {"passed": edge, "total": 20},
                    "usage": _builder_usage(0.0),
                }
            )
        self._write_jsonl(self.run_dir / "records.jsonl", records)
        measurements: list[dict[str, object]] = [
            {
                "task_id": TASK_ID,
                "pair_id": PAIR_ID,
                "arm": arm,
                "seed": 0,
                "model_id": "builder-model",
                "name": "diff-20k",
                "status": "OK",
                "repeats": 5,
                "wall_s": {"median": wall, "min": wall, "max": wall},
                "cpu_s": {"median": wall, "min": wall, "max": wall},
                "max_rss_kib": {"median": 2048, "min": 2000, "max": 2100},
                "gpu_mem_mib": None,
                "kpis": {"ops": {"median": ops, "unit": "ops/s"}},
                "error": None,
            }
            for arm, wall, ops in (
                ("baseline", 0.5, 900.0),
                ("treatment", 0.25, 1800.0),
            )
        ]
        self._write_jsonl(self.run_dir / "measurements.jsonl", measurements)

    def set_builder_costs(self, baseline: float, treatment: float) -> None:
        """Set each arm's builder ``usage.cost_usd`` in ``records.jsonl``."""
        path = self.run_dir / "records.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        for row in rows:
            cost = baseline if row["arm"] == "baseline" else treatment
            row["usage"] = _builder_usage(cost)
        self._write_jsonl(path, rows)

    @staticmethod
    def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
        path.write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
        )

    def set_output(self, role: str, text: str) -> None:
        (self.stub_dir / f"out-{self.roles[role].model}").write_text(
            text, encoding="utf-8"
        )

    def set_raw(self, role: str, stdout: str) -> None:
        """Make the role's stub CLI print ``stdout`` instead of its normal output."""
        (self.stub_dir / f"raw-{self.roles[role].model}").write_text(
            stdout, encoding="utf-8"
        )

    def set_value(self, kind: str, role: str, value: float) -> None:
        (self.stub_dir / f"{kind}-{self.roles[role].model}").write_text(
            str(value), encoding="utf-8"
        )

    def fake_blind_pair(
        self,
        baseline: Path,
        treatment: Path,
        *,
        pair_id: str,
        seed: int,
        out_dir: Path,
        strip_mode: str = "standard",
        keep: tuple[str, ...] | None = None,
        model_id: str | None = None,
    ) -> dict[str, object]:
        """Stand-in for Task 3's ``blind_pair``: treatment always goes to ``A``."""
        self.blind_calls.append({"pair_id": pair_id, "seed": seed})
        self.blind_models.append(model_id)
        self.strip_modes.append(strip_mode)
        self.keeps.append(keep)
        shutil.copytree(treatment, out_dir / "A")
        shutil.copytree(baseline, out_dir / "B")
        mapping: dict[str, object] = {
            "pair_id": pair_id,
            "seed": seed,
            "A": "treatment",
            "B": "baseline",
            "leaks": self.leaks,
            "strip_mode": strip_mode,
        }
        if model_id is not None:
            mapping["model_id"] = model_id
        (out_dir / "sealed-mapping.json").write_text(
            json.dumps(mapping), encoding="utf-8"
        )
        return mapping

    def run(self, *extra: str, rates: bool = True) -> int:
        # The Codex per-Mtok prices are required outside a dry run; pass them
        # unless a test checks what happens without them.
        price_flags = (
            ["--codex-usd-per-mtok-in", "2", "--codex-usd-per-mtok-out", "10"]
            if rates
            else []
        )
        argv = [
            "--run-dir",
            str(self.run_dir),
            "--profile",
            str(PROFILE),
            "--budget-usd",
            "50",
            "--tasks-dir",
            str(self.tasks_dir),
            *price_flags,
            *extra,
        ]
        code: int = self.mod.main(argv, blind_pair_fn=self.fake_blind_pair)
        return code

    def calls(self) -> list[dict[str, object]]:
        path = self.stub_dir / "calls.jsonl"
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text().splitlines()]

    def calls_for(self, role: str) -> list[dict[str, object]]:
        model = self.roles[role].model
        return [call for call in self.calls() if call["model"] == model]

    def reviews(self) -> list[dict[str, object]]:
        path = self.run_dir / "reviews.jsonl"
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text().splitlines()]

    def review(self, role: str) -> dict[str, object]:
        matches = [r for r in self.reviews() if r["role"] == role]
        assert len(matches) == 1, matches
        return matches[0]

    def spend(self) -> list[dict[str, object]]:
        path = self.run_dir / "spend.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.fixture
def harness(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Harness:
    return Harness(tmp_path, monkeypatch)


def test_full_run_writes_ok_records_and_raw_outputs(harness: Harness) -> None:
    assert harness.run() == 0
    assert harness.blind_calls == [{"pair_id": PAIR_ID, "seed": 0}]
    records = harness.reviews()
    assert [r["role"] for r in records].count("judge") == 1
    auditor_a = harness.review("auditor_a")
    assert auditor_a["status"] == "OK"
    assert auditor_a["attempts"] == 1
    assert auditor_a["task_id"] == TASK_ID
    assert auditor_a["pair_id"] == PAIR_ID
    assert auditor_a["seed"] == 0
    assert auditor_a["model_id"] == harness.roles["auditor_a"].model
    assert auditor_a["guess"] == {"side": "A", "confidence": 70}
    judge = harness.review("judge")
    assert judge["status"] == "OK"
    assert judge["scores"] is None
    assert judge["insights"] == [
        {"rank": 1, "text": "A handles empty input; B crashes."},
        {"rank": 2, "text": "A has fewer unused helpers."},
    ]
    for record in records:
        raw = harness.run_dir / str(record["raw_path"])
        assert raw.is_file()
        assert raw.resolve().is_relative_to((harness.run_dir / "reviews").resolve())


def test_each_review_runs_in_its_own_copy_outside_the_run_dir(
    harness: Harness,
) -> None:
    assert harness.run() == 0
    cwds = {str(call["cwd"]) for call in harness.calls()}
    assert len(cwds) == 3
    for cwd in cwds:
        assert not Path(cwd).resolve().is_relative_to(harness.run_dir.resolve())
        assert not Path(cwd).resolve().is_relative_to(REPO_ROOT)


def test_invalid_review_is_retried_once_then_recorded(harness: Harness) -> None:
    harness.set_output("auditor_b", "I think both versions look fine overall.\n")
    assert harness.run() == 1
    assert len(harness.calls_for("auditor_b")) == 2
    record = harness.review("auditor_b")
    assert record["status"] == "INVALID"
    assert record["attempts"] == 2
    assert record["scores"] is None
    assert record["guess"] is None
    # The valid auditor and the judge still produce records.
    assert harness.review("auditor_a")["status"] == "OK"
    assert harness.review("judge")["status"] == "OK"


def test_leaking_pair_is_recorded_as_leak_and_never_reviewed(
    harness: Harness,
) -> None:
    harness.leaks = {"A": ["src/main.py:1: polyglot"], "B": []}
    assert harness.run() == 1
    assert harness.calls() == []
    (record,) = harness.reviews()
    assert record["status"] == "LEAK"
    assert record["pair_id"] == PAIR_ID
    assert record["attempts"] == 0
    assert record["leaks"] == {"A": ["src/main.py:1: polyglot"], "B": []}
    assert not (harness.run_dir / "spend.jsonl").exists()
    # A rerun keeps the pair excluded without calling anyone.
    assert harness.run() == 1
    assert harness.calls() == []
    assert len(harness.reviews()) == 1


@pytest.mark.parametrize("name", ["CLAUDE.md", "SKILL.md"])
def test_instruction_file_in_a_blinded_side_is_a_leak(
    harness: Harness, name: str
) -> None:
    nested = harness.run_dir / "workspaces" / TASK_ID / PAIR_ID / "baseline" / "src"
    (nested / name).write_text("# notes\n", encoding="utf-8")
    assert harness.run() == 1
    assert harness.calls() == []
    (record,) = harness.reviews()
    assert record["status"] == "LEAK"
    leaks = record["leaks"]
    assert isinstance(leaks, dict)
    assert leaks["A"] == []
    assert any(name in str(item) for item in leaks["B"])


def test_cli_failure_is_retried_once_then_recorded_as_error(
    harness: Harness,
) -> None:
    harness.set_value("exit", "auditor_b", 1)
    assert harness.run() == 1
    assert len(harness.calls_for("auditor_b")) == 2
    record = harness.review("auditor_b")
    assert record["status"] == "ERROR"
    assert record["attempts"] == 2
    # Both failed calls were still paid for, so both are in the ledger.
    roles = [entry["role"] for entry in harness.spend()]
    assert roles.count("auditor_b") == 2


def test_judge_is_skipped_and_recorded_when_no_auditor_is_valid(
    harness: Harness,
) -> None:
    harness.set_output("auditor_a", "Looks fine.\n")
    harness.set_output("auditor_b", "SCORE A correctness: 7\n")
    assert harness.run() == 1
    assert harness.calls_for("judge") == []
    judge = harness.review("judge")
    assert judge["status"] == "ERROR"
    assert judge["attempts"] == 0
    assert (harness.run_dir / str(judge["raw_path"])).is_file()
    assert harness.review("auditor_a")["status"] == "INVALID"
    assert harness.review("auditor_b")["status"] == "INVALID"


def test_auditors_run_in_parallel_then_judge(harness: Harness) -> None:
    harness.set_value("sleep", "auditor_a", 1.0)
    harness.set_value("sleep", "auditor_b", 1.0)
    started = time.monotonic()
    assert harness.run() == 0
    assert time.monotonic() - started < 10
    auditors = harness.calls_for("auditor_a") + harness.calls_for("auditor_b")
    assert len(auditors) == 2
    first_start = min(float(str(call["start"])) for call in auditors)
    last_end = max(float(str(call["end"])) for call in auditors)
    assert last_end - first_start < 1.8
    (judge_call,) = harness.calls_for("judge")
    assert float(str(judge_call["start"])) >= last_end
    judge_prompt = str(judge_call["prompt"])
    assert "marker-from-auditor-a" in judge_prompt
    assert "marker-from-auditor-b" in judge_prompt


def test_finding_with_word_guess_reaches_judge_but_guess_line_does_not(
    harness: Harness,
) -> None:
    finding = "FINDING HIGH B src/main.py:3 code :: relies on a GUESS of the cache size"
    text = _auditor_text("marker-a").replace(
        "FINDING LOW A src/util.py:3 code :: unused helper", finding
    )
    assert finding in text
    harness.set_output("auditor_a", text)
    assert harness.run() == 0
    (judge_call,) = harness.calls_for("judge")
    prompt = str(judge_call["prompt"])
    assert finding in prompt.splitlines()
    assert "GUESS A 70" not in prompt
    assert re.search(r"^GUESS ", prompt, re.MULTILINE) is None
    findings = harness.review("auditor_a")["findings"]
    assert isinstance(findings, list)
    assert findings[1]["description"] == "relies on a GUESS of the cache size"


def test_strip_guess_lines_removes_only_contract_guess_lines() -> None:
    mod = _mod()
    text = "\n".join(
        [
            "Prose that mentions a GUESS in passing.",
            "FINDING LOW A src/a.py:1 code :: a GUESS-based default",
            "  GUESS A 70  ",
            "GUESS B 5",
            "end",
        ]
    )
    assert mod.strip_guess_lines(text) == "\n".join(
        [
            "Prose that mentions a GUESS in passing.",
            "FINDING LOW A src/a.py:1 code :: a GUESS-based default",
            "end",
        ]
    )


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("codex exec -m {model} - < {prompt_file}", True),
        ("/usr/local/bin/codex exec - < {prompt_file}", True),
        ("env RUST_LOG=info codex exec - < {prompt_file}", True),
        ("FOO=1 'codex' exec - < {prompt_file}", True),
        ("claude -p --model {model} < {prompt_file}", False),
        ("my-codex-wrapper run < {prompt_file}", False),
    ],
)
def test_uses_codex_finds_codex_anywhere_in_the_command(
    command: str, expected: bool
) -> None:
    mod = _mod()
    spec = mod.RoleSpec("auditor_a", "h", "m", command)
    assert mod.uses_codex(spec) is expected


def test_judge_prompt_has_no_guess_line(harness: Harness) -> None:
    harness.set_output("auditor_a", _auditor_text("marker-a"))
    harness.set_output("auditor_b", _auditor_text("marker-b"))
    assert harness.run() == 0
    (judge_call,) = harness.calls_for("judge")
    prompt = str(judge_call["prompt"])
    assert "marker-a" in prompt
    assert "marker-b" in prompt
    assert re.search(r"GUESS", prompt) is None
    # The stored auditor records keep the guess for the accuracy count.
    assert harness.review("auditor_a")["guess"] == {"side": "A", "confidence": 70}
    assert harness.review("auditor_b")["guess"] == {"side": "A", "confidence": 70}


def test_judge_prompt_contains_measurements_and_grades_but_no_arm_names(
    harness: Harness,
) -> None:
    assert harness.run() == 0
    calls = harness.calls()
    assert len(calls) == 3
    for call in calls:
        prompt = str(call["prompt"])
        assert "baseline" not in prompt.lower()
        assert "treatment" not in prompt.lower()
        assert "Build a widget counter" in prompt
        assert "diff-20k" in prompt
        assert "G4_tests" in prompt
        assert "17/20" in prompt
        assert "11/20" in prompt
        assert "1800" in prompt
        assert "SCORE" in prompt
    (judge_call,) = harness.calls_for("judge")
    assert "JUDGED" in str(judge_call["prompt"])
    # Version A holds the treatment copy in the fake blinding, so its edge-case
    # count (17/20) must be listed under A, before B's section.
    judge_prompt = str(judge_call["prompt"])
    assert judge_prompt.index("17/20") < judge_prompt.index("11/20")


def test_budget_cap_stops_before_next_call(harness: Harness) -> None:
    # Builder spend from the trial records counts toward the same cap.
    harness.set_builder_costs(40.0, 4.0)
    harness.set_value("cost", "auditor_b", 3.0)
    assert harness.run() == 3
    # Both auditors fit with a $3 hold each (44 + 3 + 3 = 50); after they
    # settle, the judge's $3 hold would pass the cap, so it is never made.
    assert len(harness.calls_for("auditor_a")) == 1
    assert len(harness.calls_for("auditor_b")) == 1
    assert harness.calls_for("judge") == []
    # Finished results are kept.
    assert harness.review("auditor_a")["status"] == "OK"
    assert harness.review("auditor_b")["status"] == "OK"
    assert [r for r in harness.reviews() if r["role"] == "judge"] == []
    total = sum(float(str(entry["cost_usd"])) for entry in harness.spend())
    assert total + 44.0 > 50.0 - 3.0  # the next call's hold no longer fits
    assert total + 44.0 <= 50.0  # and the cap itself was never passed


def test_no_call_starts_when_its_hold_could_pass_the_cap(harness: Harness) -> None:
    # $0.10 under the cap, but a call of unknown cost is charged $3.
    harness.set_builder_costs(40.0, 9.9)
    assert harness.run() == 3
    assert harness.calls() == []
    assert harness.reviews() == []


def test_budget_already_reached_makes_no_call(harness: Harness) -> None:
    harness.set_builder_costs(25.0, 25.0)
    assert harness.run() == 3
    assert harness.calls() == []
    assert harness.reviews() == []


def test_claude_cost_and_codex_tokens_are_recorded(
    harness: Harness, tmp_path: Path
) -> None:
    harness.set_value("cost", "auditor_b", 0.25)
    assert harness.run() == 0
    auditor_b = harness.review("auditor_b")
    assert auditor_b["cost_usd"] == pytest.approx(0.25)
    assert auditor_b["tokens"] == {"input": 1200, "output": 340}
    auditor_a = harness.review("auditor_a")
    assert auditor_a["tokens"] == {"input": 1000, "output": 300}
    # 1000 input tokens at $2/Mtok plus 300 output tokens at $10/Mtok.
    assert auditor_a["cost_usd"] == pytest.approx(0.005)
    ledger = {str(entry["role"]): entry for entry in harness.spend()}
    assert ledger["auditor_a"]["estimated"] is True
    assert ledger["auditor_a"]["stage"] == "review"
    assert ledger["auditor_a"]["cost_usd"] == pytest.approx(0.005)
    assert ledger["auditor_b"]["estimated"] is False
    assert ledger["auditor_b"]["cost_usd"] == pytest.approx(0.25)
    assert ledger["judge"]["stage"] == "judge"


def test_claude_error_result_is_charged_its_cost(harness: Harness) -> None:
    # Claude error results carry total_cost_usd and usage but no "result".
    error_result = {
        "type": "result",
        "subtype": "error_max_turns",
        "is_error": True,
        "total_cost_usd": 1.5,
        "usage": {"input_tokens": 9000, "output_tokens": 100},
        "duration_ms": 50,
    }
    harness.set_raw("auditor_b", json.dumps(error_result))
    assert harness.run() == 1
    charges = [e for e in harness.spend() if e["role"] == "auditor_b"]
    assert [e["cost_usd"] for e in charges] == [1.5, 1.5]
    assert all(e["estimated"] is False for e in charges)
    record = harness.review("auditor_b")
    assert record["status"] == "ERROR"
    assert record["cost_usd"] == pytest.approx(3.0)
    assert record["tokens"] == {"input": 18000, "output": 200}


def test_claude_is_error_beats_a_parsable_answer(harness: Harness) -> None:
    # The CLI exits 0 but says the run failed: the text is not a review.
    harness.set_raw(
        "auditor_b",
        json.dumps(
            {
                "type": "result",
                "subtype": "error_during_execution",
                "is_error": True,
                "result": _auditor_text(),
                "total_cost_usd": 0.5,
            }
        ),
    )
    assert harness.run() == 1
    record = harness.review("auditor_b")
    assert record["status"] == "ERROR", record
    error = harness.run_dir / str(record["raw_path"])
    assert "error_during_execution" in error.with_suffix(".error.txt").read_text()


def test_redaction_leaves_ordinary_prose_alone() -> None:
    mod = _mod()
    prose = (
        "There is inconsistent treatment of CRLF against the baseline "
        "behaviour; a baseline implementation would pass."
    )
    leaks = (
        "see /r/workspaces/m/t/p/treatment/a.py and /r/workspaces/m/t/p/baseline\n"
        "in .polyglot-context/AGENTS.md of the-polyglot-protocol\n"
        "retry dir baseline-retry, key t1_treatment\n"
        'arm=baseline, "arm": "treatment", the treatment arm'
    )
    rendered = mod.render_prompt(
        "{{task}}\n\n{{evidence}}",
        {
            "task": prose,
            "evidence": leaks,
        },
    )
    assert rendered.startswith(prose), rendered
    after = rendered.removeprefix(prose).lower()
    for word in ("treatment", "baseline", "polyglot"):
        assert word not in after, rendered


@pytest.mark.parametrize(
    "line",
    [
        "Auditor A: FINDING HIGH B src/main.py:12 code :: crash",
        "My finding <HIGH>: it crashes",
        "Version A: SCORE A correctness: 3",
        "Final answer: GUESS B 90",
    ],
)
def test_prefixed_auditor_contract_line_is_rejected(line: str) -> None:
    mod = _mod()
    with pytest.raises(mod.ContractError, match="malformed contract line"):
        mod.parse_auditor_output(_auditor_text() + line + "\n")


@pytest.mark.parametrize(
    "line",
    [
        "Merged: JUDGED CRITICAL B src/main.py:1 agreed :: data loss",
        "Also judged: NONE",
        "Next: INSIGHT 3 :: more",
    ],
)
def test_prefixed_judge_contract_line_is_rejected(line: str) -> None:
    mod = _mod()
    with pytest.raises(mod.ContractError, match="malformed contract line"):
        mod.parse_judge_output(JUDGE_TEXT + line + "\n")


def test_prose_about_findings_and_scores_is_still_ignored() -> None:
    mod = _mod()
    prose = (
        "My main finding is high memory use; the score is close.\n"
        "I guess B was built carefully, and I judged it on the code.\n"
    )
    assert len(mod.parse_auditor_output(prose + _auditor_text()).findings) == 2
    assert len(mod.parse_judge_output(prose + JUDGE_TEXT).judged) == 2


def test_spend_ledger_records_how_long_each_call_took(harness: Harness) -> None:
    assert harness.run() == 0
    durations = [entry["duration_s"] for entry in harness.spend()]
    assert len(durations) == 3
    assert all(isinstance(d, float) and d > 0 for d in durations), durations


def _review_subprocess(
    harness: Harness, *extra: str
) -> subprocess.CompletedProcess[str]:
    """Run the real script; the harness's stub CLIs stay first on ``PATH``."""
    return subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "review-pairs.py"),
            *("--run-dir", str(harness.run_dir), "--profile", str(PROFILE)),
            *("--tasks-dir", str(harness.tasks_dir), "--budget-usd", "50", *extra),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_review_cli_rejects_a_zero_timeout(harness: Harness) -> None:
    done = _review_subprocess(harness, "--timeout-seconds", "0", "--dry-run")
    assert done.returncode == 2, done.stderr
    assert "must be at least 1" in done.stderr
    assert "Traceback" not in done.stderr


def test_review_dry_run_reports_a_file_error_without_a_traceback(
    harness: Harness,
) -> None:
    (harness.run_dir / "blind").write_text("a file where the folder goes")
    done = _review_subprocess(harness, "--dry-run")
    assert done.returncode == 2, done.stderr
    assert done.stderr.rstrip().splitlines()[-1].startswith("ERROR "), done.stderr
    assert "Traceback" not in done.stderr
    assert harness.calls() == []


def test_missing_codex_rate_flags_exit_2_unless_dry_run(harness: Harness) -> None:
    assert harness.run(rates=False) == 2
    assert harness.calls() == []
    assert harness.reviews() == []
    assert harness.run("--codex-usd-per-mtok-in", "2", rates=False) == 2
    assert harness.run("--dry-run", rates=False) == 0
    assert harness.calls() == []


def test_timeout_is_charged_the_unknown_call_ceiling(harness: Harness) -> None:
    harness.set_value("sleep", "auditor_a", 5)
    assert harness.run("--timeout-seconds", "1", "--unknown-call-usd", "0.75") == 1
    record = harness.review("auditor_a")
    assert record["status"] == "ERROR"
    assert record["attempts"] == 2
    assert record["cost_usd"] is None
    charges = [e for e in harness.spend() if e["role"] == "auditor_a"]
    assert [e["cost_usd"] for e in charges] == [0.75, 0.75]
    assert all(e["estimated"] is True for e in charges)


def test_unrecognised_codex_usage_is_charged_default_ceiling(
    harness: Harness,
) -> None:
    harness.set_raw("auditor_a", json.dumps({"type": "turn.completed"}))
    assert harness.run() == 0
    assert harness.review("auditor_a")["cost_usd"] is None
    charges = [e for e in harness.spend() if e["role"] == "auditor_a"]
    assert [e["cost_usd"] for e in charges] == [3.0]
    assert charges[0]["estimated"] is True


def test_estimated_ceiling_charges_count_toward_the_budget(harness: Harness) -> None:
    harness.set_builder_costs(20.0, 27.5)
    harness.set_raw("auditor_a", "not json at all")
    assert harness.run() == 3
    assert harness.calls_for("judge") == []


def test_codex_usage_counts_separate_reasoning_tokens() -> None:
    mod = _mod()
    events = "\n".join(
        [
            "not json",
            json.dumps({"type": "item.completed", "item": {"text": "hi"}}),
            json.dumps(
                {
                    "type": "turn.completed",
                    "usage": {
                        "input_tokens": 10,
                        "cached_input_tokens": 0,
                        "output_tokens": 5,
                        "reasoning_output_tokens": 3,
                        "total_tokens": 18,
                    },
                }
            ),
        ]
    )
    assert mod.find_token_usage(events) == {"input": 10, "output": 8}
    assert mod.find_token_usage("prose only") is None


def test_multi_turn_codex_usage_is_cumulative_not_summed() -> None:
    # `codex exec --json` puts the thread's running total on every
    # `turn.completed`, so the last event already is the whole call.
    mod = _mod()
    turns = [
        {"input_tokens": 100, "cached_input_tokens": 40, "output_tokens": 20},
        {"input_tokens": 260, "cached_input_tokens": 150, "output_tokens": 55},
    ]
    events = "\n".join(
        json.dumps({"type": "turn.completed", "usage": usage}) for usage in turns
    )
    assert mod.find_token_usage(events) == {"input": 260, "output": 55}
    assert mod.find_cached_input_tokens(events) == 150


def test_dry_run_makes_no_model_calls(harness: Harness) -> None:
    assert harness.run("--dry-run") == 0
    assert harness.calls() == []
    assert harness.reviews() == []
    assert not (harness.run_dir / "spend.jsonl").exists()
    prompts = sorted((harness.run_dir / "reviews").rglob("*prompt*.md"))
    assert prompts, "dry run should write the rendered prompts for inspection"


def test_rerun_reuses_finished_reviews(harness: Harness) -> None:
    assert harness.run() == 0
    assert len(harness.calls()) == 3
    assert harness.run() == 0
    assert len(harness.calls()) == 3
    assert len(harness.reviews()) == 3


def test_only_pair_filters_and_unknown_pair_is_an_error(harness: Harness) -> None:
    assert harness.run("--only-pair", "missing:seed-9") == 2
    assert harness.calls() == []
    assert harness.run("--only-pair", PAIR_ID) == 0
    assert len(harness.calls()) == 3


def test_builder_spend_in_other_run_dirs_shares_the_cap(
    harness: Harness, tmp_path: Path
) -> None:
    # A tuning run dir whose builds (one with unknown cost) used up the budget.
    tuning = tmp_path / "tune-1"
    tuning.mkdir()
    rows = [
        {"pair_id": "x", "usage": _builder_usage(48.0)},
        {"pair_id": "y", "usage": None},
    ]
    (tuning / "records.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
    )
    code = harness.run("--budget-run-dirs", str(tuning), "--unknown-trial-usd", "2.0")
    assert code == 3
    assert harness.calls() == []
    assert harness.reviews() == []


def test_build_rows_in_the_review_ledger_are_ignored(harness: Harness) -> None:
    # Builds are counted from records only, never twice from spend.jsonl.
    (harness.run_dir / "spend.jsonl").write_text(
        json.dumps(
            {
                "stage": "build",
                "role": "worker",
                "model_id": "builder-model",
                "cost_usd": 50.0,
                "estimated": False,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    assert harness.run() == 0
    assert len(harness.calls()) == 3


def test_missing_budget_run_dir_is_bad_input(harness: Harness, tmp_path: Path) -> None:
    # A typo in a tuning dir would drop its spend from the cap, so it is an error.
    assert harness.run("--budget-run-dirs", str(tmp_path / "tune-l")) == 2
    a_file = tmp_path / "spend.jsonl"
    a_file.write_text("", encoding="utf-8")
    assert harness.run("--budget-run-dirs", str(a_file)) == 2
    assert harness.calls() == []
    assert harness.reviews() == []


@pytest.mark.parametrize("value", ["nan", "inf", "-1"])
def test_budget_that_is_not_finite_and_non_negative_is_bad_input(
    harness: Harness, value: str
) -> None:
    # A NaN cap compares false against any spend, so it would never stop.
    assert harness.run("--budget-usd", value) == 2
    assert harness.calls() == []


def test_run_harness_resolves_relative_paths_outside_workdir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = _mod()
    monkeypatch.chdir(tmp_path)
    pair_dir = Path("run") / "reviews" / "p"
    pair_dir.mkdir(parents=True)
    prompt = pair_dir / "auditor_b-prompt.md"
    prompt.write_text("hello\n", encoding="utf-8")
    workdir = tmp_path / "private-copy"
    workdir.mkdir()
    spec = mod.RoleSpec("auditor_b", "h", "m", "cat < {prompt_file}")
    call = mod.run_harness(
        spec,
        workdir=workdir,
        prompt_file=prompt,
        output_file=pair_dir / "auditor_b-attempt-1.txt",
        timeout_seconds=30,
        rates=None,
    )
    assert call.error is None, (pair_dir / "auditor_b-attempt-1.stderr").read_text()
    assert call.text == "hello\n"


def test_codex_cost_uses_cached_rate_when_given() -> None:
    mod = _mod()
    event = {
        "type": "turn.completed",
        "usage": {
            "input_tokens": 1_000_000,
            "cached_input_tokens": 800_000,
            "output_tokens": 100_000,
        },
    }
    stdout = json.dumps(event) + "\n"
    _, plain = mod.parse_call_usage(stdout, (2.0, 10.0))
    _, cached = mod.parse_call_usage(stdout, (2.0, 10.0, 0.1))
    assert plain.cost_usd == pytest.approx(2.0 + 1.0)
    assert cached.cost_usd == pytest.approx(0.2 * 2.0 + 0.8 * 0.1 + 1.0)
    assert cached.estimated is True


def test_cached_rate_needs_input_and_output_rates() -> None:
    mod = _mod()
    args = argparse.Namespace(
        codex_usd_per_mtok_in=None,
        codex_usd_per_mtok_out=None,
        codex_usd_per_mtok_cached=0.1,
    )
    with pytest.raises(ValueError, match="cached"):
        mod._rates(args)


@pytest.mark.parametrize("flag", ["in", "out", "cached"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1.0])
def test_codex_rates_must_be_finite_and_non_negative(flag: str, value: float) -> None:
    # A NaN price makes every cost NaN, and a NaN spend never reaches the cap.
    mod = _mod()
    rates = {"in": 2.0, "out": 10.0, "cached": 0.1}
    rates[flag] = value
    args = argparse.Namespace(
        codex_usd_per_mtok_in=rates["in"],
        codex_usd_per_mtok_out=rates["out"],
        codex_usd_per_mtok_cached=rates["cached"],
    )
    with pytest.raises(ValueError, match="finite"):
        mod._rates(args)


def test_nan_codex_rate_flag_is_bad_input(harness: Harness) -> None:
    flags = ("--codex-usd-per-mtok-in", "nan", "--codex-usd-per-mtok-out", "10")
    assert harness.run(*flags, rates=False) == 2
    assert harness.calls() == []
    assert harness.reviews() == []


def test_budget_charges_the_ceiling_for_a_non_finite_cost(tmp_path: Path) -> None:
    mod = _mod()
    ledger = tmp_path / "spend.jsonl"
    budget = mod.Budget(ledger, 10.0, 3.0)
    for cost in (float("nan"), float("inf"), -1.0):
        assert budget.reserve(3.0)
        budget.settle("auditor_a", "m", mod.CallUsage(cost, None, True), 3.0)
    rows = [json.loads(line) for line in ledger.read_text().splitlines()]
    assert [row["cost_usd"] for row in rows] == [3.0, 3.0, 3.0]
    assert all(row["estimated"] is True for row in rows)
    assert budget.spent == pytest.approx(9.0)


def test_budget_fails_closed_when_the_spend_is_not_a_number(tmp_path: Path) -> None:
    mod = _mod()
    budget = mod.Budget(tmp_path / "spend.jsonl", 10.0, spent_usd=float("nan"))
    assert budget.reserve(0.0) is False
    assert budget.reserved == 0.0


def test_codex_cost_that_overflows_is_unknown() -> None:
    mod = _mod()
    event = {
        "type": "turn.completed",
        "usage": {"input_tokens": 1_000_000, "output_tokens": 1_000_000},
    }
    _, usage = mod.parse_call_usage(json.dumps(event) + "\n", (1e308, 1e308))
    assert usage.cost_usd is None
    assert usage.estimated is True


def test_progress_lines_are_flushed_per_pair(monkeypatch: pytest.MonkeyPatch) -> None:
    # Under a redirect stdout is block-buffered; each pair's line must still
    # show up while a long review runs.
    mod = _mod()

    class Stream:
        def __init__(self) -> None:
            self.text = ""
            self.flushed: list[str] = []

        def write(self, text: str) -> int:
            self.text += text
            return len(text)

        def flush(self) -> None:
            self.flushed.append(self.text)

    stream = Stream()
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(
        mod,
        "review_pair",
        lambda ctx, pair: [{"role": "judge", "status": "OK"}],
    )
    pairs = [
        argparse.Namespace(pair_id="p:seed-0", model_id="m"),
        argparse.Namespace(pair_id="p:1", model_id="m"),
    ]
    assert mod._review_all(None, pairs) == 0
    assert stream.flushed == [
        "p:seed-0 [m]: judge=OK\n",
        "p:seed-0 [m]: judge=OK\np:1 [m]: judge=OK\n",
    ]


# --------------------------------------------------------------------------- #
# CRIT-02: reviewer launch and login failures
# --------------------------------------------------------------------------- #

# Trimmed from a real ``claude -p --output-format json`` run without a login.
NOT_LOGGED_IN_JSON = json.dumps(
    {
        "type": "result",
        "subtype": "success",
        "is_error": True,
        "api_error": "no_credential",
        "result": "Not logged in · Please run /login",
        "total_cost_usd": 0,
        "usage": {
            "input_tokens": 0,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
            "output_tokens": 0,
        },
        "duration_ms": 81,
    }
)
SECOND_PAIR_ID = "t1-demo:seed-1"


def _add_second_pair(harness: Harness) -> None:
    """Copy the harness pair to a second pair, ``seed-1``, in the run dir."""
    run_dir = harness.run_dir
    shutil.copytree(
        run_dir / "workspaces" / TASK_ID / PAIR_ID,
        run_dir / "workspaces" / TASK_ID / SECOND_PAIR_ID,
    )
    for name in ("records.jsonl", "measurements.jsonl"):
        path = run_dir / name
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        extra = [{**row, "pair_id": SECOND_PAIR_ID, "seed": 1} for row in rows]
        Harness._write_jsonl(path, rows + extra)


def _run_review_cli(
    harness: Harness, bin_dir: Path
) -> subprocess.CompletedProcess[str]:
    """Run ``scripts/review-pairs.py`` as a real subprocess with ``bin_dir`` CLIs.

    ``PATH`` holds only ``bin_dir`` and the interpreter's folder, so a host
    ``claude`` or ``codex`` can never stand in for a missing stub.
    """
    env = {
        "PATH": f"{bin_dir}:{Path(sys.executable).parent}",
        "STUB_DIR": str(harness.stub_dir),
        "HOME": str(harness.stub_dir),
        # This PATH has no bwrap, and the graded task is the test's own stub.
        "POLYGLOT_ALLOW_UNJAILED": "1",
    }
    return subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "review-pairs.py"),
            "--run-dir",
            str(harness.run_dir),
            "--profile",
            str(PROFILE),
            "--budget-usd",
            "50",
            "--tasks-dir",
            str(harness.tasks_dir),
            "--codex-usd-per-mtok-in",
            "2",
            "--codex-usd-per-mtok-out",
            "10",
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=600,
        check=False,
    )


def test_missing_reviewer_binary_is_free_aborts_and_resumes(
    harness: Harness, tmp_path: Path
) -> None:
    _add_second_pair(harness)
    full_bin = tmp_path / "bin"
    codex_only = tmp_path / "bin-codex-only"
    codex_only.mkdir()
    (codex_only / "codex").symlink_to(full_bin / "codex")

    first = _run_review_cli(harness, codex_only)
    assert first.returncode == 4, first.stderr
    assert "Traceback" not in first.stderr
    assert "launch" in first.stderr
    auditor_b = harness.roles["auditor_b"].model
    charges = [e for e in harness.spend() if e["model_id"] == auditor_b]
    assert [e["cost_usd"] for e in charges] == [0.0]  # not the $3 ceiling
    assert all(e["estimated"] is False for e in charges)
    statuses = {(r["pair_id"], r["role"]): r["status"] for r in harness.reviews()}
    assert statuses[(PAIR_ID, "auditor_b")] == "LAUNCH_ERROR"
    # The run stopped: no judge on the first pair, nothing on the second.
    assert (PAIR_ID, "judge") not in statuses
    assert all(pair != SECOND_PAIR_ID for pair, _role in statuses)
    assert not (harness.run_dir / "blind" / SECOND_PAIR_ID).exists()

    second = _run_review_cli(harness, full_bin)
    assert second.returncode == 0, second.stderr
    latest = {(r["pair_id"], r["role"]): r["status"] for r in harness.reviews()}
    for pair in (PAIR_ID, SECOND_PAIR_ID):
        for role in ("auditor_a", "auditor_b", "judge"):
            assert latest[(pair, role)] == "OK", (pair, role)
    # The finished auditor_a review of the first pair was reused, not rerun.
    assert len(harness.calls_for("auditor_a")) == 2
    assert len(harness.calls_for("auditor_b")) == 2


def test_not_logged_in_reviewer_is_a_free_launch_error(harness: Harness) -> None:
    harness.set_raw("auditor_b", NOT_LOGGED_IN_JSON)
    harness.set_value("exit", "auditor_b", 1)
    assert harness.run() == 4
    assert len(harness.calls_for("auditor_b")) == 1  # not retried
    record = harness.review("auditor_b")
    assert record["status"] == "LAUNCH_ERROR"
    assert record["cost_usd"] == 0.0
    charges = [e for e in harness.spend() if e["role"] == "auditor_b"]
    assert [e["cost_usd"] for e in charges] == [0.0]
    assert harness.calls_for("judge") == []


def test_launch_failure_rule_keeps_model_errors_as_errors() -> None:
    mod = _mod()
    usage = mod.CallUsage
    free = usage(0.0, {"input": 0, "output": 0}, estimated=False)
    unknown = usage(None, None, estimated=True)
    paid = usage(0.01, {"input": 1200, "output": 0}, estimated=False)
    assert mod.is_launch_failure(127, "", unknown)
    assert mod.is_launch_failure(1, NOT_LOGGED_IN_JSON, free)
    assert mod.is_launch_failure(2, "sh: 1: claude: not found\n", unknown)
    assert not mod.is_launch_failure(0, "", unknown)
    assert not mod.is_launch_failure(1, '{"type": "thread.started"}\n', unknown)
    assert not mod.is_launch_failure(1, "{}", paid)
    assert not mod.is_launch_failure(None, "", unknown)  # a timeout


# --------------------------------------------------------------------------- #
# CRIT-03: spend cap under concurrency and failures
# --------------------------------------------------------------------------- #


def _review_ctx(harness: Harness, budget: object) -> tuple[object, object, Path]:
    """Return ``(ctx, pair, blind_dir)`` to call ``run_review`` directly."""
    mod = harness.mod
    pairs, _skipped = mod.find_pairs(harness.run_dir)
    ctx = mod.ReviewContext(
        run_dir=harness.run_dir,
        tasks_dir=harness.tasks_dir,
        roles=harness.roles,
        blind_fn=harness.fake_blind_pair,
        templates={},
        measurements=[],
        existing={},
        budget=budget,
        rates=(2.0, 10.0),
    )
    blind_dir, _mapping = mod.ensure_blinded(ctx, pairs[0])
    return ctx, pairs[0], blind_dir


def test_budget_reserve_lets_one_of_two_racing_calls_through(tmp_path: Path) -> None:
    mod = _mod()
    budget = mod.Budget(tmp_path / "spend.jsonl", 3.50, 3.00)
    barrier = threading.Barrier(2)
    granted: list[bool] = []

    def race() -> None:
        barrier.wait()
        granted.append(budget.reserve(3.00))

    threads = [threading.Thread(target=race) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(granted) == [False, True]
    assert budget.reserved == pytest.approx(3.00)
    budget.settle("auditor_a", "m", mod.CallUsage(0.40, None, False), 3.00)
    assert budget.reserved == 0.0
    assert budget.spent == pytest.approx(0.40)


def test_parallel_auditors_cannot_overshoot_the_cap(harness: Harness) -> None:
    mod = harness.mod
    for role in ("auditor_a", "auditor_b"):
        harness.set_value("sleep", role, 0.5)
    budget = mod.Budget(harness.run_dir / "spend.jsonl", 3.50, 3.00)
    ctx, pair, blind_dir = _review_ctx(harness, budget)
    barrier = threading.Barrier(2)
    outcomes: dict[str, str] = {}

    def review(role: str) -> None:
        barrier.wait()
        try:
            record = mod.run_review(ctx, pair, role, "prompt", blind_dir)
            outcomes[role] = str(record["status"])
        except mod.BudgetReachedError:
            outcomes[role] = "BUDGET_EXCEEDED"

    threads = [
        threading.Thread(target=review, args=(role,))
        for role in ("auditor_a", "auditor_b")
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(outcomes.values()) == ["BUDGET_EXCEEDED", "OK"]
    assert len(harness.calls()) == 1  # exactly one subprocess ran
    assert budget.spent <= 3.50
    assert budget.reserved == 0.0


@pytest.mark.parametrize("error", [OSError("disk full"), KeyboardInterrupt()])
def test_call_is_charged_when_saving_its_output_fails(
    harness: Harness, monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    mod = harness.mod
    budget = mod.Budget(harness.run_dir / "spend.jsonl", 50.0, 0.75)
    ctx, pair, blind_dir = _review_ctx(harness, budget)
    real_write = Path.write_text

    def failing_write(
        self: Path,
        data: str,
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
    ) -> int:
        if self.suffix == ".stdout":
            raise error
        return real_write(self, data, encoding, errors, newline)

    with monkeypatch.context() as patch, pytest.raises(type(error)):
        patch.setattr(Path, "write_text", failing_write)
        mod.run_review(ctx, pair, "auditor_b", "prompt", blind_dir)
    assert len(harness.calls_for("auditor_b")) == 1  # the paid call did run
    assert (harness.run_dir / "spend.jsonl").is_file()
    rows = [(r["role"], r["cost_usd"], r["estimated"]) for r in harness.spend()]
    assert rows == [("auditor_b", 0.75, True)]
    assert budget.reserved == 0.0
    assert budget.spent == pytest.approx(0.75)


def test_interrupted_call_is_killed_and_charged(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = harness.mod
    harness.set_value("sleep", "auditor_b", 30)
    budget = mod.Budget(harness.run_dir / "spend.jsonl", 50.0, 0.75)
    ctx, pair, blind_dir = _review_ctx(harness, budget)
    started: list[int] = []
    real_communicate = subprocess.Popen.communicate

    def interrupted(
        self: subprocess.Popen[str],
        data: str | None = None,
        timeout: float | None = None,
    ) -> tuple[str, str]:
        if not started:
            started.append(self.pid)
            raise KeyboardInterrupt
        return real_communicate(self, data, timeout)

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(subprocess.Popen, "communicate", interrupted)
        mod.run_review(ctx, pair, "auditor_b", "prompt", blind_dir)
    with pytest.raises(ProcessLookupError):
        os.kill(started[0], 0)  # the reviewer process was killed and reaped
    rows = [(r["role"], r["cost_usd"], r["estimated"]) for r in harness.spend()]
    assert rows == [("auditor_b", 0.75, True)]
    assert budget.reserved == 0.0


def _role_on(harness: Harness, cli: str) -> str:
    """Return an auditor role whose profile command runs ``cli``."""
    for role in ("auditor_a", "auditor_b"):
        if harness.roles[role].command.split()[0] == cli:
            return role
    msg = f"no auditor uses {cli}"
    raise AssertionError(msg)


def test_killed_reviewer_is_charged_and_is_not_a_launch_error(
    harness: Harness,
) -> None:
    role = _role_on(harness, "claude")
    harness.set_value("kill", role, 1)
    harness.run()
    record = harness.review(role)
    assert record["status"] == "ERROR"
    charges = [e for e in harness.spend() if e["role"] == role]
    assert charges
    assert all(float(str(e["cost_usd"])) > 0 and e["estimated"] for e in charges)


CODEX_LOGGED_OUT = "\n".join(
    json.dumps(event)
    for event in (
        {"type": "thread.started", "thread_id": "x"},
        {"type": "turn.started"},
        {"type": "error", "message": "unexpected status 401 Unauthorized"},
        {
            "type": "turn.failed",
            "error": {"message": "unexpected status 401 Unauthorized"},
        },
    )
)


def test_logged_out_codex_reviewer_is_a_free_launch_error(harness: Harness) -> None:
    role = _role_on(harness, "codex")
    harness.set_raw(role, CODEX_LOGGED_OUT)
    harness.set_value("exit", role, 1)
    assert harness.run() == 4
    assert len(harness.calls_for(role)) == 1  # not retried
    assert harness.review(role)["status"] == "LAUNCH_ERROR"
    charges = [e for e in harness.spend() if e["role"] == role]
    assert [e["cost_usd"] for e in charges] == [0.0]


def test_codex_failure_after_model_work_is_not_a_launch_error() -> None:
    mod = _mod()
    unknown = mod.CallUsage(None, None, estimated=True)
    worked = CODEX_LOGGED_OUT + '\n{"type": "item.completed", "item": {}}\n'
    other = '{"type": "turn.failed", "error": {"message": "stream disconnected"}}'
    assert mod.is_launch_failure(1, CODEX_LOGGED_OUT, unknown)
    assert not mod.is_launch_failure(1, worked, unknown)
    assert not mod.is_launch_failure(1, other, unknown)
    assert not mod.is_launch_failure(137, "", unknown)
    assert not mod.is_launch_failure(-9, "", unknown)


def test_ctrl_c_stops_parallel_auditors_and_keeps_finished_work(
    harness: Harness, tmp_path: Path
) -> None:
    slow, fast = _role_on(harness, "claude"), _role_on(harness, "codex")
    harness.set_value("sleep", slow, 60)
    env = {
        "PATH": f"{tmp_path / 'bin'}:{Path(sys.executable).parent}:/usr/bin:/bin",
        "STUB_DIR": str(harness.stub_dir),
        "HOME": str(harness.stub_dir),
    }
    argv = [
        sys.executable, str(REPO_ROOT / "scripts" / "review-pairs.py"),
        "--run-dir", str(harness.run_dir), "--profile", str(PROFILE),
        "--budget-usd", "50", "--tasks-dir", str(harness.tasks_dir),
        "--codex-usd-per-mtok-in", "2", "--codex-usd-per-mtok-out", "10",
    ]  # fmt: skip
    proc = subprocess.Popen(
        argv, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    starts = harness.stub_dir / f"starts-{harness.roles[slow].model}"
    try:
        deadline = time.monotonic() + 30
        while not (starts.is_file() and harness.calls_for(fast)):
            assert time.monotonic() < deadline, "reviewers never started"
            time.sleep(0.05)
        time.sleep(1)  # let the fast review finish
        proc.send_signal(signal.SIGINT)
        proc.wait(timeout=15)
    finally:
        proc.kill()
        proc.wait()
    assert proc.returncode != 0
    pids = starts.read_text(encoding="utf-8").split()
    assert len(pids) == 1  # the interrupted call is never retried
    assert not Path(f"/proc/{pids[0]}").exists()
    statuses = {r["role"]: r["status"] for r in harness.reviews()}
    assert statuses == {fast: "OK"}
    charges = [e for e in harness.spend() if e["role"] == slow]
    assert [e["estimated"] for e in charges] == [True]
    assert float(str(charges[0]["cost_usd"])) > 0


# --------------------------------------------------------------------------- #
# HIGH-01: pair filtering, reviewer path isolation, code-only blinding
# --------------------------------------------------------------------------- #


def _edit_records(harness: Harness, arm: str, **changes: object) -> None:
    """Change fields of one arm's record in ``records.jsonl``."""
    path = harness.run_dir / "records.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    for row in rows:
        if row["arm"] == arm:
            row.update(changes)
    Harness._write_jsonl(path, rows)


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"overall_status": "BLOCKED"}, "BLOCKED"),
        ({"task_id": "t2-other"}, "task_id differs"),
        ({"model_id": "other-model"}, "model_id differs"),
    ],
)
def test_blocked_or_mismatched_pair_is_skipped_with_no_reviewer_call(
    harness: Harness,
    capsys: pytest.CaptureFixture[str],
    changes: dict[str, object],
    reason: str,
) -> None:
    _edit_records(harness, "baseline", **changes)
    assert harness.run() == 0
    assert harness.calls() == []
    assert harness.blind_calls == []
    assert harness.reviews() == []
    assert not (harness.run_dir / "spend.jsonl").exists()
    err = capsys.readouterr().err
    assert f"SKIP {PAIR_ID} [" in err
    assert reason in err
    pairs, skipped = harness.mod.find_pairs(harness.run_dir)
    assert pairs == []
    assert len(skipped) == 1
    assert reason in skipped[0]


def test_reviewers_never_see_the_run_dir_in_argv_cwd_env_or_prompt(
    harness: Harness, tmp_path: Path
) -> None:
    # A distinctive run dir name, so a leak of it is never a coincidence.
    run_dir = tmp_path / "zq7-uplift-run"
    harness.run_dir.rename(run_dir)
    harness.run_dir = run_dir
    path = run_dir / "records.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    for row in rows:
        workspace = run_dir / "workspaces" / TASK_ID / PAIR_ID / str(row["arm"])
        row["gates"]["G4_tests"]["evidence"] += f"\nfailed in {workspace}/src/main.py"
    Harness._write_jsonl(path, rows)
    bin_dir = tmp_path / "bin"
    done = _run_review_cli(harness, bin_dir)
    assert done.returncode == 0, done.stderr
    calls = harness.calls()
    assert len(calls) == 3
    secrets = (str(run_dir), str(run_dir.resolve()), run_dir.name)
    for call in calls:
        env, args = call["env"], call["args"]
        assert isinstance(env, dict)
        assert isinstance(args, list)
        seen = {
            "argv": " ".join(str(a) for a in args),
            "cwd": str(call["cwd"]),
            "prompt": str(call["prompt"]),
            "shell": str(call["parent_cmdline"]),
            "env": " ".join(f"{k}={v}" for k, v in env.items()),
        }
        for where, text in seen.items():
            for secret in secrets:
                assert secret not in text, (call["cli"], where, secret)
        assert "failed in" in str(call["prompt"])
    # The answers still land under the run dir after each call ends.
    for record in harness.reviews():
        assert record["status"] == "OK"
        raw = run_dir / str(record["raw_path"])
        assert raw.is_file()
        assert raw.read_text(encoding="utf-8").strip()
        assert raw.with_suffix(".stdout").is_file()
    (codex_args,) = [call["args"] for call in calls if call["cli"] == "codex"]
    assert isinstance(codex_args, list)
    out_file = Path(str(codex_args[codex_args.index("-o") + 1]))
    assert not out_file.exists(), "the reviewer's temp output dir is removed"


def test_code_only_is_the_review_default_and_standard_is_selectable(
    harness: Harness,
) -> None:
    assert harness.run() == 0
    assert harness.strip_modes == ["code-only"]
    mapping = json.loads(
        (
            harness.run_dir
            / "blind"
            / "builder-model"
            / "t1-demo__seed-0"
            / "sealed-mapping.json"
        ).read_text()
    )
    assert mapping["strip_mode"] == "code-only"
    for call in harness.calls():
        prompt = str(call["prompt"])
        assert "test files, comments, and docstrings were removed" in prompt
        assert "Score `tests` 0 for both versions" in prompt


def test_standard_strip_mode_flag_reaches_blinding_and_prompt(
    harness: Harness,
) -> None:
    assert harness.run("--strip-mode", "standard") == 0
    assert harness.strip_modes == ["standard"]
    for call in harness.calls():
        assert "were removed" not in str(call["prompt"])


def test_strip_mode_that_differs_from_the_sealed_blinding_is_refused(
    harness: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    assert harness.run("--strip-mode", "standard", "--dry-run") == 0
    assert harness.run() == 1
    assert harness.calls() == []
    err = capsys.readouterr().err
    assert "blinded with strip mode 'standard'" in err
    assert "--strip-mode code-only" in err


def test_bad_strip_mode_is_rejected_by_the_real_cli(harness: Harness) -> None:
    done = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "review-pairs.py"),
            "--run-dir",
            str(harness.run_dir),
            "--budget-usd",
            "1",
            "--strip-mode",
            "tests-only",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2
    assert "invalid choice" in done.stderr


# --- deep scan: blinding stays honest across the review -------------------------


def test_blinding_is_limited_to_the_graded_files(harness: Harness) -> None:
    task_dir = harness.tasks_dir / TASK_ID
    manifest = {"source_globs": ["src/**/*.py"], "required_files": ["src/main.py"]}
    (task_dir / "task.json").write_text(json.dumps(manifest), encoding="utf-8")
    (task_dir / "scaffold").mkdir()
    (task_dir / "scaffold" / "pyproject.toml").write_text("", encoding="utf-8")
    assert harness.run() == 0
    keep = harness.keeps[0]
    assert keep is not None
    assert set(keep) == {"src/**/*.py", "src/main.py", "pyproject.toml"}


def test_reblinding_changed_code_reviews_it_again(harness: Harness) -> None:
    assert harness.run() == 0
    assert len(harness.calls()) == 3
    shutil.rmtree(harness.run_dir / "blind")
    assert harness.run() == 0
    assert len(harness.calls()) == 3  # same code: the saved reviews still stand
    shutil.rmtree(harness.run_dir / "blind")
    workspace = harness.run_dir / "workspaces" / TASK_ID / PAIR_ID / "treatment"
    (workspace / "src" / "main.py").write_text("print('new')\n", encoding="utf-8")
    assert harness.run() == 0
    assert len(harness.calls()) == 6


def test_reviewer_gets_no_caller_folder(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CALLER_RUN_FOLDER", str(harness.run_dir))
    monkeypatch.setenv("OLDPWD", str(harness.run_dir))
    assert harness.run() == 0
    for call in harness.calls():
        env = call["env"]
        assert isinstance(env, dict)
        assert "CALLER_RUN_FOLDER" not in env
        assert "OLDPWD" not in env
    workdir = harness.run_dir.parent / "private"
    built = harness.mod.reviewer_env(harness.run_dir, workdir)
    assert built["PWD"] == str(workdir)


def _mini_pair(tmp_path: Path, mod: ModuleType, source: str) -> tuple[Any, Any]:
    """A real one-file task whose hidden test needs the text ``# needed``."""
    task = tmp_path / "tasks" / "mini"
    for folder in ("scaffold", "hidden-tests"):
        (task / folder).mkdir(parents=True)
    (task / "hidden-tests" / "check.py").write_text(
        "import sys\n"
        "nonce = sys.stdin.readline().strip()\n"
        "text = open('app.py').read()\n"
        "if 'NEEDED' in text and '# needed' not in text:\n"
        "    sys.exit(1)\n"
        "print('HIDDEN_OK ' + nonce)\n",
        encoding="utf-8",
    )
    manifest = {
        "id": "mini",
        "cards": ["docs/languages/python.md"],
        "required_files": ["app.py"],
        "source_globs": ["app.py"],
        "locked_files": [],
        "banned_patterns": [],
        "gates": {
            "G1_build": {"applicable": True, "command": "python3 -m py_compile app.py"},
            "G2_lint": {"applicable": False, "command": ""},
            "G3_types_sanitizers": {"applicable": False, "command": ""},
            "G4_tests": {"applicable": True, "command": "python3 check.py"},
        },
    }
    (task / "task.json").write_text(json.dumps(manifest), encoding="utf-8")
    (task / "prompt.md").write_text("Write app.py.\n", encoding="utf-8")
    grader = load_script("grade-eval.py")
    workspaces, records = {}, {}
    for arm in ("baseline", "treatment"):
        workspaces[arm] = tmp_path / "run" / "workspaces" / "mini" / "mini-s1" / arm
        workspaces[arm].mkdir(parents=True)
        (workspaces[arm] / "app.py").write_text(source, encoding="utf-8")
        records[arm] = grader.grade_submission(
            task, workspaces[arm], arm=arm, seed=1, pair_id="mini-s1"
        )
        assert records[arm]["gates"]["G4_tests"]["status"] == "PASS"
    ctx = mod.ReviewContext(
        run_dir=tmp_path / "run",
        tasks_dir=tmp_path / "tasks",
        roles={},
        blind_fn=load_script("blind-pair.py").blind_pair,
        templates={},
        measurements=[],
        existing={},
        verify_fn=mod.verify_stripped,
    )
    pair = mod.Pair("mini", "mini-s1", 1, records, workspaces)
    return ctx, pair


@pytest.mark.parametrize(
    ("source", "used"),
    [
        ("x = 1  # plain note\n", "code-only"),
        ("x = 1  # needed\nFLAG = 'NEEDED'\n", "standard"),
    ],
)
def test_stripped_copy_that_behaves_differently_is_not_used(
    tmp_path: Path, source: str, used: str
) -> None:
    mod = _mod()
    ctx, pair = _mini_pair(tmp_path, mod, source)
    _, mapping = mod.ensure_blinded(ctx, pair)
    assert mapping["strip_mode"] == used
    assert mapping["requested_strip_mode"] == "code-only"
    assert ("strip_fallback" in mapping) is (used == "standard")
    # A second look reads the sealed mapping and accepts it unchanged.
    assert mod.ensure_blinded(ctx, pair)[1] == mapping


def test_command_line_checks_the_stripped_copies(tmp_path: Path) -> None:
    mod = _mod()
    ctx, pair = _mini_pair(tmp_path, mod, "x = 1  # needed\nFLAG = 'NEEDED'\n")
    (ctx.run_dir / "records.jsonl").write_text(
        "".join(json.dumps(pair.records[arm]) + "\n" for arm in pair.records),
        encoding="utf-8",
    )
    argv = ["--run-dir", str(ctx.run_dir), "--profile", str(PROFILE)]
    argv += ["--tasks-dir", str(ctx.tasks_dir), "--budget-usd", "1", "--dry-run"]
    assert mod.main(argv) == 0
    [sealed] = (ctx.run_dir / "blind").rglob("sealed-mapping.json")
    mapping = json.loads(sealed.read_text(encoding="utf-8"))
    assert mapping["strip_mode"] == "standard"
    assert mapping["strip_fallback"]


def test_old_folders_are_never_shared_by_two_models(harness: Harness) -> None:
    # A second model with no workspace of its own must not be reviewed on the
    # first model's code, and the first cannot be told apart from it.
    path = harness.run_dir / "records.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    Harness._write_jsonl(path, rows + [{**r, "model_id": "other-b"} for r in rows])
    pairs, skipped = harness.mod.find_pairs(harness.run_dir)
    assert pairs == []
    assert len(skipped) == 2
    assert all("no kept workspace" in note for note in skipped)


def test_reviews_saved_before_models_were_keyed_are_reused(harness: Harness) -> None:
    assert harness.run() == 0
    shutil.rmtree(harness.run_dir / "blind")
    path = harness.run_dir / "reviews.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    for row in rows:
        del row["builder_model_id"]
    Harness._write_jsonl(path, rows)
    calls = len(harness.calls())
    assert harness.run() == 0
    assert len(harness.calls()) == calls


SECOND_MODEL = "builder:model/b"
SECOND_MODEL_DIR = "builder__model__b"


def _add_second_model(harness: Harness) -> None:
    """Add a second builder model on the same task and seed (same ``pair_id``).

    Its workspaces use the slugged layout ``workspaces/<model>/<task>/<pair>/``
    that ``run-ab-suite.py`` writes; the first model keeps the legacy layout.
    """
    run_dir = harness.run_dir
    for arm in ("baseline", "treatment"):
        shutil.copytree(
            run_dir / "workspaces" / TASK_ID / PAIR_ID / arm,
            run_dir
            / "workspaces"
            / SECOND_MODEL_DIR
            / TASK_ID
            / "t1-demo__seed-0"
            / arm,
        )
    for name, ops in (("records.jsonl", None), ("measurements.jsonl", 4321.0)):
        path = run_dir / name
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        extra = []
        for row in rows:
            row2 = {**row, "model_id": SECOND_MODEL}
            if ops is not None:
                value = ops if row["arm"] == "baseline" else ops * 2
                row2["kpis"] = {"ops": {"median": value, "unit": "ops/s"}}
            extra.append(row2)
        Harness._write_jsonl(path, rows + extra)


def test_two_models_on_one_task_and_seed_are_reviewed_as_two_pairs(
    harness: Harness,
) -> None:
    _add_second_model(harness)
    run_dir = harness.run_dir
    pairs, skipped = harness.mod.find_pairs(run_dir)
    assert skipped == []
    assert [(p.model_id, p.pair_id) for p in pairs] == [
        ("builder-model", PAIR_ID),
        (SECOND_MODEL, PAIR_ID),
    ]
    assert pairs[0].workspaces["baseline"] == (
        run_dir / "workspaces" / TASK_ID / PAIR_ID / "baseline"
    )
    assert pairs[1].workspaces["baseline"] == (
        run_dir
        / "workspaces"
        / SECOND_MODEL_DIR
        / TASK_ID
        / "t1-demo__seed-0"
        / "baseline"
    )
    assert harness.run() == 0
    assert sorted(harness.blind_models, key=str) == ["builder-model", SECOND_MODEL]
    sealed = sorted(
        p.relative_to(run_dir).as_posix()
        for p in (run_dir / "blind").rglob("sealed-mapping.json")
    )
    assert sealed == [
        "blind/builder-model/t1-demo__seed-0/sealed-mapping.json",
        f"blind/{SECOND_MODEL_DIR}/t1-demo__seed-0/sealed-mapping.json",
    ]
    written = [
        p.relative_to(run_dir).as_posix()
        for top in ("blind", "reviews")
        for p in (run_dir / top).rglob("*")
    ]
    assert written
    assert [p for p in written if ":" in p] == []
    reviews = harness.reviews()
    assert len(reviews) == 6
    assert sorted({(str(r["builder_model_id"]), r["pair_id"]) for r in reviews}) == [
        ("builder-model", PAIR_ID),
        (SECOND_MODEL, PAIR_ID),
    ]
    raw_dirs = {Path(str(r["raw_path"])).parent.as_posix() for r in reviews}
    assert raw_dirs == {
        "reviews/builder-model/t1-demo__seed-0",
        f"reviews/{SECOND_MODEL_DIR}/t1-demo__seed-0",
    }
    # Each model's reviewers see that model's measurements, never the other's.
    judges = [str(c["prompt"]) for c in harness.calls_for("judge")]
    assert len(judges) == 2
    assert sorted(("8642" in j, "1800" in j) for j in judges) == [
        (False, True),
        (True, False),
    ]
    # A rerun finds both pairs reviewed and makes no new call.
    calls = len(harness.calls())
    assert harness.run() == 0
    assert len(harness.calls()) == calls


def test_judge_measurement_line_includes_gpu_time() -> None:
    line = load_script("review-pairs.py")._format_measurement(
        {
            "name": "bench",
            "status": "OK",
            "repeats": 3,
            "gpu_time_ms": {"median": 40.0, "min": 38.0, "max": 41.0},
            "gpu_mem_mib": {"median": 512.0, "min": 512.0, "max": 512.0},
        }
    )
    assert "gpu_time_ms median 40.0 (min 38.0, max 41.0)" in line
    assert "gpu_mem_mib median 512.0" in line
