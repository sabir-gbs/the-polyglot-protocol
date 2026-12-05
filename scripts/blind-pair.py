"""Blind one baseline/treatment pair for reviewers.

Copies the two submissions into ``A/`` and ``B/`` folders in a seeded random
order, deletes protocol files and build outputs, scans what is left for protocol
text, and writes the sealed mapping outside the review folders. Source text is
never edited; leaks are only reported.
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import sys
from pathlib import Path

MAPPING_NAME = "sealed-mapping.json"

# Folders removed from every copy (protocol context and build output).
STRIPPED_DIRS: frozenset[str] = frozenset(
    {
        ".polyglot-context",
        ".git",
        "target",
        "node_modules",
        "__pycache__",
        "build",
        "dist",
    }
)
# Exact file names removed from every copy.
STRIPPED_FILES: frozenset[str] = frozenset({"AGENTS.md", "GATES.md", "PROMPT.md"})
# File name patterns removed from every copy.
STRIPPED_GLOBS: tuple[str, ...] = ("*.log",)

# Lower-case text that reveals the protocol if it survives in a submission.
LEAK_MARKERS: tuple[str, ...] = (
    "polyglot",
    "edge-case matrix",
    "edge-case protocol",
    "mutation probe",
    "red run",
    "g4 tests",
    ".polyglot-context",
    "small-model-execution-loop",
)


def assign_sides(pair_id: str, seed: int) -> dict[str, str]:
    """Decide which arm is shown as ``A`` and which as ``B``.

    Args:
        pair_id: Identifier of the pair.
        seed: Run seed.

    Returns:
        ``{"A": arm, "B": arm}`` where arms are ``baseline`` or ``treatment``.

    Raises:
        None.

    Time complexity:
        O(L), where L is the length of the seed string.

    Space complexity:
        O(1) beyond the random generator state.
    """
    rng = random.Random(f"{pair_id}:{seed}")  # noqa: S311 - not security related
    if rng.random() < 0.5:
        return {"A": "treatment", "B": "baseline"}
    return {"A": "baseline", "B": "treatment"}


def _is_stripped(path: Path) -> bool:
    """Return True when a file or folder name is on the removal list."""
    name = path.name
    if path.is_dir() and not path.is_symlink():
        return name in STRIPPED_DIRS
    return name in STRIPPED_FILES or any(path.match(g) for g in STRIPPED_GLOBS)


def _copy_clean(source: Path, dest: Path) -> None:
    """Copy ``source`` into ``dest`` while skipping stripped names.

    Args:
        source: Folder to copy.
        dest: Folder to create.

    Returns:
        None.

    Raises:
        OSError: If a file cannot be read or written.

    Time complexity:
        O(F + B), where F is the number of entries and B the bytes copied.

    Space complexity:
        O(D), where D is the folder depth.
    """
    dest.mkdir(parents=True)
    for entry in sorted(source.iterdir()):
        if _is_stripped(entry):
            continue
        target = dest / entry.name
        if entry.is_dir() and not entry.is_symlink():
            _copy_clean(entry, target)
        else:
            shutil.copy2(entry, target, follow_symlinks=False)


def scan_leaks(folder: Path) -> list[str]:
    """List protocol markers found in the text files of a folder.

    Args:
        folder: Blinded submission folder.

    Returns:
        Sorted entries of the form ``<relative path>: <marker>``.

    Raises:
        OSError: If a file cannot be read.

    Time complexity:
        O(B * M), where B is total bytes and M the marker count.

    Space complexity:
        O(S), where S is the largest file size.
    """
    found: list[str] = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        data = path.read_bytes()
        if b"\0" in data:
            continue  # binary file
        text = data.decode("utf-8", errors="ignore").lower()
        rel = path.relative_to(folder).as_posix()
        # The file name itself can also reveal the protocol.
        haystack_name = rel.lower()
        for marker in LEAK_MARKERS:
            if marker in text or marker in haystack_name:
                found.append(f"{rel}: {marker}")
    return found


def blind_pair(
    baseline: Path,
    treatment: Path,
    *,
    pair_id: str,
    seed: int,
    out_dir: Path,
) -> dict[str, object]:
    """Build the blinded ``A/`` and ``B/`` folders and the sealed mapping.

    Args:
        baseline: Baseline submission folder.
        treatment: Treatment submission folder.
        pair_id: Identifier of the pair.
        seed: Run seed.
        out_dir: Output folder; receives ``A/``, ``B/`` and the mapping.

    Returns:
        The mapping that was written to ``out_dir/sealed-mapping.json``.

    Raises:
        OSError: If files cannot be read or written.

    Time complexity:
        O(F + B) for copying and scanning both submissions.

    Space complexity:
        O(S), where S is the largest file size.
    """
    sides = assign_sides(pair_id, seed)
    sources = {"baseline": baseline, "treatment": treatment}
    out_dir.mkdir(parents=True, exist_ok=True)
    leaks: dict[str, list[str]] = {}
    for side in ("A", "B"):
        dest = out_dir / side
        if dest.exists():
            shutil.rmtree(dest)
        _copy_clean(sources[sides[side]], dest)
        leaks[side] = scan_leaks(dest)
    mapping: dict[str, object] = {
        "pair_id": pair_id,
        "seed": seed,
        "A": sides["A"],
        "B": sides["B"],
        "leaks": leaks,
    }
    (out_dir / MAPPING_NAME).write_text(
        json.dumps(mapping, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return mapping


def main(argv: list[str] | None = None) -> int:
    """Run the command line interface.

    Args:
        argv: Optional argument list; defaults to ``sys.argv``.

    Returns:
        Process exit code, 0 on success.

    Raises:
        SystemExit: If arguments are invalid.

    Time complexity:
        Same as ``blind_pair``.

    Space complexity:
        Same as ``blind_pair``.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair-id", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--treatment", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    mapping = blind_pair(
        args.baseline,
        args.treatment,
        pair_id=args.pair_id,
        seed=args.seed,
        out_dir=args.out,
    )
    leaks = mapping["leaks"]
    count = sum(len(v) for v in leaks.values()) if isinstance(leaks, dict) else 0
    print(f"blinded {args.pair_id}: {count} leak(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
