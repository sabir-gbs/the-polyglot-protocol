"""Tests for ``scripts/validate-language-guidance.py``."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from conftest import REPO_ROOT, load_script

vlg = load_script("validate-language-guidance.py")


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("python.md", True),
        ("c-sharp.md", True),
        ("shopify-liquid.md", True),
        ("validate-workspace.py", True),
        ("Python.md", False),
        ("my_lang.md", False),
        ("my lang.md", False),
    ],
)
def test_is_kebab_case(filename: str, expected: bool) -> None:
    assert vlg.is_kebab_case(filename) is expected


def test_repo_language_guidance_passes() -> None:
    errors: list[str] = vlg.validate_language_guidance(REPO_ROOT)
    assert errors == []


def test_missing_language_file_is_reported(tmp_path: Path) -> None:
    shutil.copytree(REPO_ROOT / "docs", tmp_path / "docs")
    (tmp_path / "docs" / "languages" / "rust.md").unlink()

    errors: list[str] = vlg.validate_language_guidance(tmp_path)
    assert any("missing language files" in err and "rust.md" in err for err in errors)


def test_missing_universal_guardrails_label_is_reported(tmp_path: Path) -> None:
    shutil.copytree(REPO_ROOT / "docs", tmp_path / "docs")
    ug_path = tmp_path / "docs" / "languages" / "universal-guardrails.md"
    ug_text = ug_path.read_text(encoding="utf-8").replace(
        "Characterization Refactor", ""
    )
    ug_path.write_text(ug_text, encoding="utf-8")

    errors: list[str] = vlg.validate_language_guidance(tmp_path)
    assert any("Characterization Refactor" in err for err in errors)


def test_missing_universal_guardrails_reference_in_language_file(
    tmp_path: Path,
) -> None:
    shutil.copytree(REPO_ROOT / "docs", tmp_path / "docs")
    go_path = tmp_path / "docs" / "languages" / "go.md"
    go_text = go_path.read_text(encoding="utf-8").replace(
        "universal-guardrails.md", "missing-file.md"
    )
    go_path.write_text(go_text, encoding="utf-8")

    errors: list[str] = vlg.validate_language_guidance(tmp_path)
    assert any("go.md" in err and "universal-guardrails.md" in err for err in errors)


def test_missing_index_link_is_reported(tmp_path: Path) -> None:
    shutil.copytree(REPO_ROOT / "docs", tmp_path / "docs")
    idx_path = tmp_path / "docs" / "languages" / "index.md"
    idx_text = idx_path.read_text(encoding="utf-8").replace("(zig.md)", "(other.md)")
    idx_path.write_text(idx_text, encoding="utf-8")

    errors: list[str] = vlg.validate_language_guidance(tmp_path)
    assert any("index.md: missing link to zig.md" in err for err in errors)


@pytest.mark.parametrize("deep", ["python/python.md", "typescript/typescript.md"])
def test_missing_deep_guide_link_is_reported(tmp_path: Path, deep: str) -> None:
    shutil.copytree(REPO_ROOT / "docs", tmp_path / "docs")
    idx_path = tmp_path / "docs" / "languages" / "index.md"
    idx_text = idx_path.read_text(encoding="utf-8").replace(f"({deep})", "(x.md)")
    idx_path.write_text(idx_text, encoding="utf-8")

    errors: list[str] = vlg.validate_language_guidance(tmp_path)
    assert f"index.md: missing link to {deep}" in errors


def test_tier_1_rejects_comment_only_and_ellipsis_gates(tmp_path: Path) -> None:
    shutil.copytree(REPO_ROOT / "docs", tmp_path / "docs")
    sql_path = tmp_path / "docs" / "languages" / "sql.md"
    sql_text = sql_path.read_text(encoding="utf-8")
    head, tail = sql_text.split("## Verification Gate", 1)
    _, after_gate = tail.split("## Universal Guardrails", 1)
    comment_only = (
        head
        + "## Verification Gate\n\n```sh\n# just a comment\n```\n\n"
        + "## Universal Guardrails"
        + after_gate
    )
    sql_path.write_text(comment_only, encoding="utf-8")

    c_path = tmp_path / "docs" / "languages" / "c.md"
    c_text = c_path.read_text(encoding="utf-8")
    c_path.write_text(c_text.replace("cmake --build build", "cc ..."), encoding="utf-8")

    errors: list[str] = vlg.validate_language_guidance(tmp_path)
    assert any("sql.md" in err and "only comments" in err for err in errors)
    assert any("c.md" in err and "ellipsis" in err for err in errors)


def test_tier_1_line_budget_is_enforced(tmp_path: Path) -> None:
    shutil.copytree(REPO_ROOT / "docs", tmp_path / "docs")
    py_path = tmp_path / "docs" / "languages" / "python.md"
    bloated = py_path.read_text(encoding="utf-8") + ("\nextra line" * 200)
    py_path.write_text(bloated, encoding="utf-8")

    errors: list[str] = vlg.validate_language_guidance(tmp_path)
    assert any("exceeds the compact line limit" in err for err in errors)


def test_tier_1_missing_small_model_sections_are_reported(tmp_path: Path) -> None:
    shutil.copytree(REPO_ROOT / "docs", tmp_path / "docs")
    react_path = tmp_path / "docs" / "languages" / "react.md"
    stripped = (
        react_path.read_text(encoding="utf-8")
        .replace("| Trap |", "| Item |")
        .replace("## Verification Gate", "## Checks")
    )
    react_path.write_text(stripped, encoding="utf-8")

    errors: list[str] = vlg.validate_language_guidance(tmp_path)
    assert any("| Trap |" in err for err in errors)
    assert any("Verification Gate" in err for err in errors)


def test_malformed_eval_manifest_is_rejected(tmp_path: Path) -> None:
    bad_manifest: dict[str, object] = {
        "id": "01-python-ledger-cli",
        "cards": 123,
        "gates": {
            "G1_build": {"applicable": True, "command": None},
            "G2_lint": {"applicable": "yes", "command": "echo ok"},
            "G3_types_sanitizers": {"applicable": True, "command": "echo ..."},
            "G4_tests": {"applicable": True, "command": ""},
        },
        "locked_files": ["../escape.txt"],
        "banned_patterns": [{"pattern": "[unclosed-regex", "reason": "bad"}],
    }
    errors, covered = vlg._validate_eval_manifest(
        REPO_ROOT, "01-python-ledger-cli", bad_manifest
    )
    assert covered == set()
    assert any("cards must be a non-empty list" in err for err in errors)
    assert any("G1_build" in err for err in errors)
    assert any("G2_lint.applicable must be a boolean" in err for err in errors)
    assert any("G3_types_sanitizers" in err for err in errors)
    assert any("G4_tests" in err for err in errors)
    assert any("locked_files" in err for err in errors)
    assert any("invalid regex in banned_patterns" in err for err in errors)


def test_unexpected_extra_eval_task_directory_is_rejected(tmp_path: Path) -> None:
    shutil.copytree(REPO_ROOT / "docs", tmp_path / "docs")
    shutil.copytree(REPO_ROOT / "evals", tmp_path / "evals")
    extra = tmp_path / "evals" / "tasks" / "99-extra-unlisted"
    extra.mkdir()
    errors: list[str] = vlg.check_eval_suite(tmp_path)
    assert any(
        "unexpected eval task directories" in err and "99-extra-unlisted" in err
        for err in errors
    )


def test_tier_1_missing_edge_case_checklist_is_reported(tmp_path: Path) -> None:
    shutil.copytree(REPO_ROOT / "docs", tmp_path / "docs")
    go_path = tmp_path / "docs" / "languages" / "go.md"
    renamed = go_path.read_text(encoding="utf-8").replace(
        "## Edge-Case Checklist", "## Edge Notes"
    )
    go_path.write_text(renamed, encoding="utf-8")

    errors: list[str] = vlg.validate_language_guidance(tmp_path)
    assert any("go.md" in err and "Edge-Case Checklist" in err for err in errors)


def test_tier_1_edge_case_checklist_needs_enough_items(tmp_path: Path) -> None:
    shutil.copytree(REPO_ROOT / "docs", tmp_path / "docs")
    css_path = tmp_path / "docs" / "languages" / "css.md"
    text = css_path.read_text(encoding="utf-8")
    head, rest = text.split("## Edge-Case Checklist", 1)
    _, tail = rest.split("## Verification Gate", 1)
    thin = "## Edge-Case Checklist\n\n- one\n- two\n\n## Verification Gate"
    css_path.write_text(head + thin + tail, encoding="utf-8")

    errors: list[str] = vlg.validate_language_guidance(tmp_path)
    assert any("css.md" in err and "at least 5" in err for err in errors)


def test_edge_case_protocol_doc_is_required(tmp_path: Path) -> None:
    shutil.copytree(REPO_ROOT / "docs", tmp_path / "docs")
    (tmp_path / "docs" / "workflow" / "edge-case-protocol.md").unlink()

    errors: list[str] = vlg.validate_language_guidance(tmp_path)
    assert any("edge-case-protocol.md" in err for err in errors)


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"glob": ["*.go"]}, "unknown banned_pattern key"),
        ({"globs": "*.go"}, "globs must be a non-empty list"),
        ({"globs": []}, "globs must be a non-empty list"),
        ({"code_only": "yes"}, "code_only must be a boolean"),
    ],
)
def test_misspelled_banned_pattern_scope_is_rejected(
    extra: dict[str, object], message: str
) -> None:
    rule: dict[str, object] = {"pattern": "x", "reason": "no x", **extra}

    errors: list[str] = vlg._validate_banned_patterns("08-go-worker-pool", [rule])

    assert any(message in err for err in errors), errors


def test_default_eval_tasks_match_the_task_inventory() -> None:
    inventory = json.loads(
        (REPO_ROOT / "evals" / "task-inventory.json").read_text(encoding="utf-8")
    )
    assert sorted(vlg.DEFAULT_EVAL_TASKS) == sorted(inventory["tasks"])


def test_measure_task_without_bench_files_is_reported(tmp_path: Path) -> None:
    name = "14-python-log-query"
    task = tmp_path / name
    shutil.copytree(REPO_ROOT / "evals" / "tasks" / name, task)
    expected = [f"eval task {name}: measure needs a non-empty bench/"]

    shutil.rmtree(task / "bench")
    assert vlg._validate_eval_task_package(REPO_ROOT, name, task)[0] == expected
    (task / "bench" / "empty").mkdir(parents=True)
    assert vlg._validate_eval_task_package(REPO_ROOT, name, task)[0] == expected


TIER_2 = sorted(vlg.TIER_2_FILES)


def _card_errors(tmp_path: Path, name: str, old: str, new: str) -> list[str]:
    shutil.copytree(REPO_ROOT / "docs", tmp_path / "docs")
    card = tmp_path / "docs" / "languages" / name
    text = card.read_text(encoding="utf-8")
    assert old in text, (name, old)
    card.write_text(text.replace(old, new, 1), encoding="utf-8")
    errors: list[str] = vlg.validate_language_guidance(tmp_path)
    return [error for error in errors if error.startswith(f"{name}:")]


@pytest.mark.parametrize("name", TIER_2)
def test_every_tier_2_card_has_the_small_model_sections(name: str) -> None:
    text = (REPO_ROOT / "docs" / "languages" / name).read_text(encoding="utf-8")
    sections = vlg.parse_h2_sections(text)
    for section in vlg.REQUIRED_CARD_SECTIONS:
        assert len(sections.get(section, [])) == 1, section
    assert vlg.check_card_sections(name, text, sections) == []


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("## Edge-Case Checklist", "## Edge Notes", "expected one"),
        ("git ls-files -z '*.rb'", "ruby -c path/to/file.rb", "placeholder"),
        ("git ls-files -z '*.rb'", "ruby -c <file>", "placeholder"),
    ],
)
def test_tier_2_cards_are_held_to_the_card_contract(
    tmp_path: Path, old: str, new: str, message: str
) -> None:
    errors = _card_errors(tmp_path, "ruby.md", old, new)
    assert any(message in error for error in errors), errors


def test_card_line_limit_covers_tier_2(tmp_path: Path) -> None:
    padding = "\n" * 261 + "## Tooling"
    errors = _card_errors(tmp_path, "zig.md", "## Tooling", padding)
    assert any("compact line limit" in error for error in errors), errors


def test_trap_table_needs_four_rows(tmp_path: Path) -> None:
    shutil.copytree(REPO_ROOT / "docs", tmp_path / "docs")
    card = tmp_path / "docs" / "languages" / "go.md"
    head, rest = card.read_text(encoding="utf-8").split("|---|---|---|\n", 1)
    rows, tail = rest.split("\n\n", 1)
    kept = "\n".join(rows.splitlines()[:3])
    card.write_text(f"{head}|---|---|---|\n{kept}\n\n{tail}", encoding="utf-8")
    errors = vlg.validate_language_guidance(tmp_path)
    assert any("go.md" in error and "4 rows" in error for error in errors), errors


def test_edge_case_checklists_are_not_copied_between_cards() -> None:
    seen: dict[str, str] = {}
    for name in sorted(vlg.LANGUAGE_FILES):
        text = (REPO_ROOT / "docs" / "languages" / name).read_text(encoding="utf-8")
        body = vlg.parse_h2_sections(text)["## Edge-Case Checklist"][0]
        for line in body.splitlines():
            if line.startswith("- "):
                assert line not in seen, (line, seen[line], name)
                seen[line] = name


def _suite_copy(tmp_path: Path) -> Path:
    skip = shutil.ignore_patterns("node_modules", "results", "__pycache__")
    shutil.copytree(REPO_ROOT / "docs", tmp_path / "docs")
    shutil.copytree(REPO_ROOT / "evals", tmp_path / "evals", ignore=skip)
    return tmp_path


def _rewrite_json(path: Path, key: str, value: object) -> None:
    """Set ``key`` to ``value`` in the JSON object at ``path``; None removes it."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if value is None:
        data.pop(key, None)
    else:
        data[key] = value
    path.write_text(json.dumps(data), encoding="utf-8")


def _split_errors(root: Path) -> list[str]:
    errors: list[str] = vlg.check_eval_suite(root)
    return [error for error in errors if "split" in error]


@pytest.mark.parametrize("task_id", ["01-python-ledger-cli", "14-python-log-query"])
def test_missing_split_is_reported(tmp_path: Path, task_id: str) -> None:
    root = _suite_copy(tmp_path)
    _rewrite_json(root / "evals" / "tasks" / task_id / "task.json", "split", None)
    errors = _split_errors(root)
    assert len(errors) == 1, errors
    assert task_id in errors[0]


@pytest.mark.parametrize(
    ("task_id", "split"),
    [
        ("01-python-ledger-cli", "held-out"),
        ("14-python-log-query", "core"),
        ("19-python-word-rank", "held-out"),
        ("11-python-cron-window", "heldout"),
    ],
)
def test_mismatched_split_is_reported(tmp_path: Path, task_id: str, split: str) -> None:
    root = _suite_copy(tmp_path)
    _rewrite_json(root / "evals" / "tasks" / task_id / "task.json", "split", split)
    errors = _split_errors(root)
    assert len(errors) == 1, errors
    assert task_id in errors[0]
    assert repr(split) in errors[0]


def test_split_list_naming_an_unknown_task_is_reported(tmp_path: Path) -> None:
    root = _suite_copy(tmp_path)
    inventory = root / "evals" / "task-inventory.json"
    listed = json.loads(inventory.read_text(encoding="utf-8"))["edge_case_tasks"]
    _rewrite_json(inventory, "edge_case_tasks", [*listed, "99-gone"])
    errors = _split_errors(root)
    assert len(errors) == 1, errors
    assert "99-gone" in errors[0]


def test_task_in_two_split_lists_is_reported(tmp_path: Path) -> None:
    root = _suite_copy(tmp_path)
    inventory = root / "evals" / "task-inventory.json"
    listed = json.loads(inventory.read_text(encoding="utf-8"))["held_out_tasks"]
    _rewrite_json(inventory, "held_out_tasks", [*listed, "19-python-word-rank"])
    errors = _split_errors(root)
    assert len(errors) == 1, errors
    assert "19-python-word-rank" in errors[0]
    assert "more than one split list" in errors[0]


@pytest.mark.parametrize("content", [None, "{not json", "[]"])
def test_unreadable_inventory_is_reported(tmp_path: Path, content: str | None) -> None:
    root = _suite_copy(tmp_path)
    inventory = root / "evals" / "task-inventory.json"
    if content is None:
        inventory.unlink()
    else:
        inventory.write_text(content, encoding="utf-8")
    errors: list[str] = vlg.check_eval_suite(root)
    assert any("cannot read evals/task-inventory.json" in e for e in errors), errors


def test_every_manifest_declares_its_inventory_split() -> None:
    inventory = json.loads(
        (REPO_ROOT / "evals" / "task-inventory.json").read_text(encoding="utf-8")
    )
    expected = dict.fromkeys(inventory["tasks"], "core")
    expected.update(dict.fromkeys(inventory["held_out_tasks"], "held-out"))
    expected.update(dict.fromkeys(inventory["edge_case_tasks"], "edge-case"))
    declared = {
        task_id: json.loads(
            (REPO_ROOT / "evals" / "tasks" / task_id / "task.json").read_text(
                encoding="utf-8"
            )
        ).get("split")
        for task_id in inventory["tasks"]
    }
    assert declared == expected
    assert sum(split == "core" for split in declared.values()) == 12
