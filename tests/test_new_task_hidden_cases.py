"""RC review: hidden cases of tasks 22 and 25-27 judge the contract itself.

Each test stages a task as the grader's hidden phase does and runs its G4
command, so it needs only that task's runtime, not its linters.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from conftest import REPO_ROOT

TASKS = REPO_ROOT / "evals" / "tasks"
NONCE = "feedfacecafebeef"


def _load(task_id: str, name: str) -> ModuleType:
    path = TASKS / task_id / "hidden-tests" / "hidden_tests" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"{name}_{task_id}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _hidden(
    tmp_path: Path, task_id: str, edits: dict[str, Callable[[str], str]]
) -> tuple[set[str], str]:
    """Run the hidden cases on the reference after ``edits``.

    Returns the names of the failed cases and the whole output.
    """
    task = TASKS / task_id
    stage = tmp_path / "stage"
    skip = shutil.ignore_patterns("node_modules")
    shutil.copytree(task / "scaffold", stage, ignore=skip)
    shutil.copytree(task / "reference", stage, dirs_exist_ok=True)
    for rel, edit in edits.items():
        path = stage / rel
        before = path.read_text(encoding="utf-8")
        after = edit(before)
        assert after != before, rel
        path.write_text(after, encoding="utf-8")
    shutil.copytree(task / "hidden-tests", stage, dirs_exist_ok=True)
    modules = task / "scaffold" / "node_modules"
    if modules.is_dir():
        (stage / "node_modules").symlink_to(modules.resolve())
    manifest = json.loads((task / "task.json").read_text(encoding="utf-8"))
    result = subprocess.run(
        ["/bin/sh", "-c", manifest["gates"]["G4_tests"]["command"]],
        cwd=stage,
        input=f"{NONCE}\n",
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    output = result.stdout + result.stderr
    tally = re.search(rf"EDGE_CASES (\d+)/(\d+) {NONCE}", output)
    assert tally is not None, output[-2000:]
    expected = manifest["gates"]["G4_tests"]["expected_edge_cases"]
    assert int(tally[2]) == expected, tally[0]
    failed = set(re.findall(r"^FAIL ([^:\n]+):", result.stdout, re.MULTILINE))
    assert len(failed) == int(tally[2]) - int(tally[1]), output[-2000:]
    return failed, output


def _replace(old: str, new: str) -> Callable[[str], str]:
    def edit(text: str) -> str:
        assert old in text, old
        return text.replace(old, new)

    return edit


# --- 22: the longest key the contract allows ----------------------------------


def test_go_task_accepts_a_key_of_exactly_the_limit() -> None:
    limit = 1_048_576
    cases = _load("22-go-ttl-dedup", "cases").CASES
    exact = [
        c
        for c in cases
        if c.get("exit", 0) == 0 and c.get("stdin") == f"1 {'k' * limit}\n"
    ]
    assert exact, "no accepted case with the longest allowed key"
    echo = "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"
    runner = _load("22-go-ttl-dedup", "blackbox")
    assert runner.run_case({**exact[0], "argv": [sys.executable, "-c", echo]}) == ""


# --- 25: index.sql only creates indexes ---------------------------------------


def test_sql_reference_passes_every_hidden_case(tmp_path: Path) -> None:
    failed, output = _hidden(tmp_path, "25-sql-running-balance", {})
    assert not failed, output[-2000:]


TRIGGER = """\
CREATE TRIGGER hide_voided AFTER INSERT ON entries
WHEN NEW.voided_at IS NOT NULL
BEGIN DELETE FROM entries WHERE id = NEW.id; END;
"""


@pytest.mark.parametrize("create", ["CREATE TRIGGER", "CREATE TEMP TRIGGER"])
def test_sql_index_file_cannot_add_a_trigger(tmp_path: Path, create: str) -> None:
    # A trigger that deletes voided rows lets queries ignore voided_at.
    trigger = TRIGGER.replace("CREATE TRIGGER", create)
    failed, output = _hidden(
        tmp_path,
        "25-sql-running-balance",
        {"sql/index.sql": lambda text: text + trigger},
    )
    assert len(failed) == len(_load("25-sql-running-balance", "cases").CASES), output


@pytest.mark.parametrize("statement", ["ANALYZE;\n", "PRAGMA optimize;\n"])
def test_sql_index_file_may_refresh_planner_statistics(
    tmp_path: Path, statement: str
) -> None:
    failed, output = _hidden(
        tmp_path,
        "25-sql-running-balance",
        {"sql/index.sql": lambda text: text + statement},
    )
    assert not failed, output[-2000:]


# --- 26: valid React solutions are not failed ---------------------------------

REACT = "26-react-tag-input"
FLAT_CHECK = "    if (event.nativeEvent.isComposing) {\n      return;\n    }\n"
NESTED_CSS = """\
.tag-input {
  .tag-input__list {
    display: flex;
    flex-wrap: wrap;

    li {
      display: inline-flex;
    }
  }

  input,
  button {
    &:focus-visible {
      @media screen {
        outline: 2px solid Highlight;
      }
    }
  }
}
"""


def test_react_composition_events_are_a_valid_way_to_track_an_ime(
    tmp_path: Path,
) -> None:
    tracked = {
        "src/TagInput.jsx": lambda text: (
            text.replace(
                FLAT_CHECK,
                "    if (composing.current) {\n      return;\n    }\n",
            )
            .replace(
                '  const [draft, setDraft] = useState("");\n',
                '  const [draft, setDraft] = useState("");\n'
                "  const composing = useRef(false);\n",
            )
            .replace(
                "        onKeyDown={handleKeyDown}\n",
                "        onKeyDown={handleKeyDown}\n"
                "        onCompositionStart={() => {\n"
                "          composing.current = true;\n"
                "        }}\n"
                "        onCompositionEnd={() => {\n"
                "          composing.current = false;\n"
                "        }}\n",
            )
        )
    }
    failed, output = _hidden(tmp_path, REACT, tracked)
    assert not failed, output[-2000:]


def test_react_ignoring_the_ime_still_fails(tmp_path: Path) -> None:
    failed, output = _hidden(
        tmp_path, REACT, {"src/TagInput.jsx": _replace(FLAT_CHECK, "")}
    )
    assert failed == {"composing"}, output[-2000:]


def test_react_nested_css_is_read(tmp_path: Path) -> None:
    failed, output = _hidden(
        tmp_path, REACT, {"src/TagInput.css": lambda _: NESTED_CSS}
    )
    assert not failed, output[-2000:]


@pytest.mark.parametrize("hidden", ["none", "0"])
def test_react_removed_focus_outline_fails(tmp_path: Path, hidden: str) -> None:
    failed, output = _hidden(
        tmp_path,
        REACT,
        {"src/TagInput.css": _replace("2px solid Highlight", hidden)},
    )
    assert failed == {"styles"}, output[-2000:]


# --- 27: only regular files directly inside the directory ----------------------


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("-mindepth 1 -maxdepth 1 -type f", "-mindepth 1 -type f"),
        ("-maxdepth 1 -type f", "-maxdepth 1 -xtype f"),
    ],
    ids=["searches-subdirectories", "follows-links"],
)
def test_bash_near_misses_are_caught(tmp_path: Path, old: str, new: str) -> None:
    if shutil.which("find") is None:
        pytest.fail("GNU findutils is required")
    failed, output = _hidden(
        tmp_path, "27-bash-log-prune", {"bin/prune.sh": _replace(old, new)}
    )
    assert failed, output[-2000:]


def test_bash_reference_passes_every_hidden_case(tmp_path: Path) -> None:
    failed, output = _hidden(tmp_path, "27-bash-log-prune", {})
    assert not failed, output[-2000:]
