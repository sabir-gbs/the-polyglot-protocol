"""The language guides agree with each other and with the repository's tooling."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest
from conftest import REPO_ROOT, load_script

vlg = load_script("validate-language-guidance.py")
LANGUAGES = REPO_ROOT / "docs" / "languages"
GUIDELINES = REPO_ROOT / "docs" / "language-guidelines.md"
DEEP_TS = LANGUAGES / "typescript" / "typescript.md"
# A hashed requirement continues on the next line, so a ``\`` may follow.
PIN_RE = re.compile(r"^\s*([A-Za-z0-9_.-]+)==([0-9][0-9.]*)[ \t\\]*$", re.MULTILINE)


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _baseline(area: str) -> str:
    """Return the first backticked version in the baseline table row ``area``."""
    row = re.search(
        rf"^\| {re.escape(area)} \|[^|`]*`([^`]+)`", _text(GUIDELINES), re.M
    )
    assert row, f"no baseline row for {area}"
    return row.group(1).removeprefix(".NET ").rstrip("+")


def _fence(path: Path, language: str, marker: str) -> str:
    """Return the fenced ``language`` block of ``path`` that contains ``marker``."""
    blocks = re.findall(rf"```{language}\n(.*?)```", _text(path), re.DOTALL)
    found = [textwrap.dedent(b) for b in blocks if marker in b]
    assert len(found) == 1, f"{path.name}: {len(found)} {language} blocks with {marker}"
    return found[0]


def test_python_guide_pins_match_the_development_requirements() -> None:
    required = dict(PIN_RE.findall(_text(REPO_ROOT / "requirements-dev.txt")))
    guide = PIN_RE.findall(_text(LANGUAGES / "python" / "python.md"))

    stale = [
        (n, v, required[n]) for n, v in guide if n in required and v != required[n]
    ]
    assert stale == []
    assert set(required) >= {"ruff", "mypy", "pytest"}
    assert {n for n, _ in guide} >= {"ruff", "mypy", "pytest"}


def test_node_major_is_the_same_everywhere() -> None:
    version = _baseline("Node.js")
    version = version if version[0].isdigit() else ""
    assert version, "the Node.js row has no version"
    major = version.split(".")[0]

    dockerfile = _text(REPO_ROOT / "evals" / "environment" / "Dockerfile")
    assert f"ARG NODE_VERSION={version}\n" in dockerfile
    workflow = _text(REPO_ROOT / ".github" / "workflows" / "ci.yml")
    assert f'node-version: "{major}"' in workflow
    for card in ("typescript.md", "javascript.md", "nodejs.md"):
        assert f"Active LTS (`{major}+`)" in _text(LANGUAGES / card), card
    deep = _text(DEEP_TS)
    assert f"Active LTS `{version}`" in deep
    assert f"with Node.js `{version}`" in deep
    assert f'"node": ">={major}"' in deep
    types = re.findall(r"@types/node(?:@|\": \")(\d+)\.", deep)
    assert types == [major, major]


@pytest.mark.parametrize(
    ("card", "area"),
    [
        ("dart.md", "Dart"),
        ("kotlin.md", "Kotlin"),
        ("lua.md", "Lua"),
        ("php.md", "PHP"),
        ("r.md", "R"),
        ("ruby.md", "Ruby"),
        ("zig.md", "Zig"),
    ],
)
def test_card_states_the_baseline_version(card: str, area: str) -> None:
    stated = re.search(
        r"(?:currently|latest verified release is) `([0-9.]+)`",
        _text(LANGUAGES / card),
    )
    assert stated, card
    assert stated.group(1) == _baseline(area)


def test_go_card_pins_its_vulnerability_scanner() -> None:
    card = _text(LANGUAGES / "go.md")
    assert "@latest" not in card
    assert re.search(r"cmd/govulncheck@v\d+\.\d+\.\d+\n", card)


def test_python_card_snippet_leaves_no_temp_file_behind(tmp_path: Path) -> None:
    namespace: dict[str, object] = {}
    code = _fence(LANGUAGES / "python.md", "python", "def append_price")
    exec(compile(code, "python.md", "exec"), namespace)  # noqa: S102 - our own card
    append_price = namespace["append_price"]
    assert callable(append_price)
    target = tmp_path / "prices.json"
    assert [str(p) for p in append_price(target, " 1.50 ")] == ["1.50"]
    assert json.loads(_text(target)) == ["1.50"]

    # Replacing a directory with a file fails after the temp file is written.
    blocked = tmp_path / "out" / "taken"
    blocked.mkdir(parents=True)
    with pytest.raises(OSError, match="taken"):
        append_price(blocked, "2")

    assert [p.name for p in blocked.parent.iterdir()] == ["taken"]


def test_node_card_snippet_runs_every_item_without_a_cast(tmp_path: Path) -> None:
    code = _fence(LANGUAGES / "nodejs.md", "ts", "mapWithConcurrency")
    assert not re.search(r"\bas [A-Z]", code)
    script = tmp_path / "pool.mts"
    script.write_text(
        code
        + """
let calls = 0;
const echo = async (item: unknown): Promise<unknown> => (calls++, item);
const seen = await mapWithConcurrency([undefined, 1, 2, 3], 2, echo);
const stopped = new AbortController();
stopped.abort();
const skipped = await mapWithConcurrency([1, 2], 2, echo, stopped.signal);
const values = seen.map((r) => r.ok && String(r.value));
console.log(JSON.stringify([values, skipped, calls]));
""",
        encoding="utf-8",
    )
    node = shutil.which("node")
    assert node, "node is needed to run the card snippet"
    proc = subprocess.run(
        [node, str(script)], capture_output=True, text=True, check=False, timeout=60
    )

    assert proc.returncode == 0, proc.stderr
    aborted = {"ok": False, "error": "aborted"}
    values = ["undefined", "1", "2", "3"]
    assert json.loads(proc.stdout) == [values, [aborted] * 2, len(values)]


def test_no_test_file_uses_unittest_cases() -> None:
    banned = "unittest." + "TestCase"
    users = [p.name for p in (REPO_ROOT / "tests").glob("*.py") if banned in _text(p)]
    assert users == []


def test_decision_matrix_names_every_language_card() -> None:
    matrix = _text(LANGUAGES / "decision-matrix.md")
    assert [c for c in sorted(vlg.LANGUAGE_FILES) if f"`{c}`" not in matrix] == []


@pytest.mark.parametrize("path", ["AGENTS.md", "docs/languages/readme.md"])
def test_entry_points_name_the_edge_case_and_do_not_generate_rules(path: str) -> None:
    text = _text(REPO_ROOT / path)
    assert "edge-case-protocol.md" in text
    assert "do-not-generate-policy.md" in text


def test_maintenance_policy_names_its_checks() -> None:
    policy = _text(LANGUAGES / "maintenance-policy.md")
    for needed in ("validate-workspace.py", "--verify-self", "pytest", "30 days"):
        assert needed in policy, needed


def test_install_commands_have_node_and_react_rows() -> None:
    table = _text(LANGUAGES / "install-version-commands.md")
    for area in ("Node.js", "React"):
        assert re.search(rf"^\| {re.escape(area)} \| `", table, re.M), area


def test_contributor_guide_names_every_profile_and_script() -> None:
    guide = _text(REPO_ROOT / "docs" / "AGENTS.md")
    profiles = [p.stem for p in (REPO_ROOT / "profiles").glob("*.md")]
    scripts = [p.name for p in (REPO_ROOT / "scripts").glob("*.py")]
    missing = [n for n in [*profiles, *scripts] if f"`{n}`" not in guide]
    assert sorted(missing) == []
