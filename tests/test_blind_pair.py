"""Tests for ``scripts/blind-pair.py``."""

from __future__ import annotations

import json
import os
from pathlib import Path

from conftest import load_script

blind = load_script("blind-pair.py")

STRIPPED_DIRS = [
    ".polyglot-context",
    ".git",
    "target",
    "node_modules",
    "__pycache__",
    "build",
    "dist",
]
STRIPPED_FILES = [
    "AGENTS.md",
    "GATES.md",
    "PROMPT.md",
    "run.log",
    # Workspace marker that run-eval.py writes into every kept workspace.
    ".polyglot-eval-workspace",
]


def make_arm(root: Path, *, extra_comment: str = "") -> Path:
    """Create a submission folder with source, tests, and protocol debris."""
    root.mkdir(parents=True)
    (root / "src").mkdir()
    (root / "src" / "main.py").write_bytes(
        b"def f():\n    return 1\n" + extra_comment.encode()
    )
    (root / "tests").mkdir()
    (root / "tests" / "test_main.py").write_bytes(b"def test_f():\n    assert True\n")
    for name in STRIPPED_DIRS:
        (root / name).mkdir()
        (root / name / "x.txt").write_text("polyglot", encoding="utf-8")
    for name in STRIPPED_FILES:
        (root / name).write_text("polyglot protocol", encoding="utf-8")
    return root


def run(
    tmp_path: Path, *, comment: str = "", pair_id: str = "p1", seed: int = 1
) -> tuple[dict[str, object], Path]:
    """Blind one pair and return the mapping and output directory."""
    base = make_arm(tmp_path / "base")
    treat = make_arm(tmp_path / "treat", extra_comment=comment)
    out = tmp_path / "out"
    mapping = blind.blind_pair(base, treat, pair_id=pair_id, seed=seed, out_dir=out)
    return mapping, out


def test_assignment_is_seeded_and_balanced() -> None:
    first = [blind.assign_sides(f"pair-{i}", 7) for i in range(200)]
    second = [blind.assign_sides(f"pair-{i}", 7) for i in range(200)]
    assert first == second
    on_a = sum(1 for sides in first if sides["A"] == "treatment")
    assert 80 <= on_a <= 120
    for sides in first:
        assert {sides["A"], sides["B"]} == {"baseline", "treatment"}


def test_protocol_files_and_build_outputs_are_removed(tmp_path: Path) -> None:
    mapping, out = run(tmp_path)
    for side in ("A", "B"):
        for name in STRIPPED_DIRS + STRIPPED_FILES:
            assert not (out / side / name).exists(), (side, name)
        assert (out / side / "src" / "main.py").read_bytes() == (
            b"def f():\n    return 1\n"
        )
        assert (out / side / "tests" / "test_main.py").read_bytes() == (
            b"def test_f():\n    assert True\n"
        )
    assert mapping["pair_id"] == "p1"


def test_leak_scan_flags_protocol_markers(tmp_path: Path) -> None:
    mapping, _ = run(tmp_path, comment="# per polyglot edge-case matrix\n")
    leaks = mapping["leaks"]
    assert isinstance(leaks, dict)
    treatment_side = "A" if mapping["A"] == "treatment" else "B"
    baseline_side = "B" if treatment_side == "A" else "A"
    assert leaks[treatment_side]
    assert any("polyglot" in item for item in leaks[treatment_side])
    assert leaks[baseline_side] == []


def test_clean_copy_has_empty_leaks(tmp_path: Path) -> None:
    mapping, _ = run(tmp_path)
    assert mapping["leaks"] == {"A": [], "B": []}


def test_build_folders_only_stripped_at_root(tmp_path: Path) -> None:
    base = make_arm(tmp_path / "base")
    treat = make_arm(tmp_path / "treat")
    for arm in (base, treat):
        (arm / "src" / "build").mkdir()
        (arm / "src" / "build" / "real.py").write_text("x = 1\n", encoding="utf-8")
        (arm / "src" / "__pycache__").mkdir()
        (arm / "src" / "__pycache__" / "c.pyc").write_text("c", encoding="utf-8")
    out = tmp_path / "out"
    blind.blind_pair(base, treat, pair_id="p", seed=1, out_dir=out)
    for side in ("A", "B"):
        assert (out / side / "src" / "build" / "real.py").is_file()
        assert not (out / side / "src" / "__pycache__").exists()
        assert not (out / side / "build").exists()


def test_leak_markers_use_word_boundaries(tmp_path: Path) -> None:
    mapping, _ = run(tmp_path, comment="# scored run of the tests\n")
    assert mapping["leaks"] == {"A": [], "B": []}
    mapping, _ = run(
        tmp_path / "again", comment="# the RED run first\n", pair_id="p2", seed=2
    )
    leaks = mapping["leaks"]
    assert isinstance(leaks, dict)
    assert any("red run" in item for side in leaks.values() for item in side)


def test_leak_markers_match_suffixed_and_dotted_forms(tmp_path: Path) -> None:
    text = "# polyglots, red runs, .polyglot-context, edge-case matrix\n"
    mapping, _ = run(tmp_path, comment=text)
    leaks = mapping["leaks"]
    assert isinstance(leaks, dict)
    joined = " ".join(item for side in leaks.values() for item in side)
    for marker in ("polyglot", "red run", ".polyglot-context", "edge-case matrix"):
        assert marker in joined, marker


def test_symlinks_are_skipped_and_reported(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.py").write_text("polyglot secret\n", encoding="utf-8")
    base = make_arm(tmp_path / "base")
    treat = make_arm(tmp_path / "treat")
    for arm in (base, treat):
        (arm / "src" / "linkdir").symlink_to(outside, target_is_directory=True)
        (arm / "src" / "linkfile.py").symlink_to(outside / "secret.py")
    out = tmp_path / "out"
    mapping = blind.blind_pair(base, treat, pair_id="p", seed=1, out_dir=out)
    skipped = mapping["skipped_symlinks"]
    assert isinstance(skipped, dict)
    for side in ("A", "B"):
        assert skipped[side] == ["src/linkdir", "src/linkfile.py"]
        assert not (out / side / "src" / "linkdir").exists()
        assert not (out / side / "src" / "linkfile.py").exists()
    assert mapping["leaks"] == {"A": [], "B": []}


def test_copies_do_not_keep_source_mtime(tmp_path: Path) -> None:
    base = make_arm(tmp_path / "base")
    treat = make_arm(tmp_path / "treat")
    for arm in (base, treat):
        os.utime(arm / "src" / "main.py", (1_000_000_000, 1_000_000_000))
    out = tmp_path / "out"
    blind.blind_pair(base, treat, pair_id="p", seed=1, out_dir=out)
    for side in ("A", "B"):
        assert (out / side / "src" / "main.py").stat().st_mtime > 1_500_000_000


def test_cli_main_writes_mapping(tmp_path: Path) -> None:
    base = make_arm(tmp_path / "base")
    treat = make_arm(tmp_path / "treat")
    out = tmp_path / "nested" / "out"
    args = ["--pair-id", "p9", "--seed", "3", "--baseline", str(base)]
    args += ["--treatment", str(treat), "--out", str(out)]
    assert blind.main(args) == 0
    mapping = json.loads((out / "sealed-mapping.json").read_text(encoding="utf-8"))
    assert mapping["pair_id"] == "p9"
    assert (out / "A" / "src" / "main.py").is_file()


def test_mapping_file_is_outside_review_folders(tmp_path: Path) -> None:
    mapping, out = run(tmp_path)
    path = out / "sealed-mapping.json"
    assert path.is_file()
    assert json.loads(path.read_text(encoding="utf-8")) == mapping
    for side in ("A", "B"):
        assert not list((out / side).rglob("sealed-mapping.json"))
