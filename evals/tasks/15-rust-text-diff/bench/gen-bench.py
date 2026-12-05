"""Generate the deterministic 20,000-line bench pair for ``15-rust-text-diff``.

Writes ``a.txt`` (20,000 code-like lines) and ``b.txt`` (the same file with a
few hundred scattered replacements, insertions, and deletions, including edits
near both ends so prefix/suffix trimming alone cannot solve it). The output is
byte-identical on every run, so the committed files can be checked with
``python gen-bench.py --check``.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

LINE_COUNT = 20_000
EDIT_COUNT = 300
SEED = 20_261_205


class Lcg:
    """Small linear congruential generator, stable across Python versions."""

    def __init__(self, seed: int) -> None:
        """Start the generator from ``seed``."""
        self.state = seed

    def below(self, limit: int) -> int:
        """Return a pseudo-random integer in ``[0, limit)``.

        Args:
            limit: Exclusive upper bound, at least 1.

        Returns:
            Next value of the sequence reduced to ``[0, limit)``.

        Raises:
            None.

        Time complexity:
            O(1).

        Space complexity:
            O(1).
        """
        self.state = (self.state * 6364136223846793005 + 1442695040888963407) % (
            1 << 64
        )
        return (self.state >> 33) % limit


def make_old(rng: Lcg) -> list[str]:
    """Build the old file as code-like lines with some repeated lines.

    Args:
        rng: Seeded generator.

    Returns:
        ``LINE_COUNT`` lines, each ending in ``\\n``.

    Raises:
        None.

    Time complexity:
        O(L), where L is ``LINE_COUNT``.

    Space complexity:
        O(L).
    """
    lines: list[str] = []
    for i in range(LINE_COUNT):
        kind = i % 10
        if kind == 9:
            lines.append("}\n")
        elif kind == 4:
            lines.append("\n")
        else:
            value = rng.below(100_000)
            lines.append(f"    let v{i} = compute({value}, {i % 37}); // step {kind}\n")
    return lines


def make_new(old: list[str], rng: Lcg) -> list[str]:
    """Apply ``EDIT_COUNT`` scattered edits to a copy of ``old``.

    Args:
        old: Lines of the old file.
        rng: Seeded generator (continues the sequence used for ``old``).

    Returns:
        Lines of the new file.

    Raises:
        None.

    Time complexity:
        O(E * L) for list inserts and deletes, where E is ``EDIT_COUNT``.

    Space complexity:
        O(L).
    """
    new = list(old)
    spots = {2, len(old) - 3}
    while len(spots) < EDIT_COUNT:
        spots.add(rng.below(len(old)))
    # Edit from the end backwards so earlier positions stay valid.
    for n, spot in enumerate(sorted(spots, reverse=True)):
        action = n % 3
        if action == 0:
            new[spot] = f"    let changed{n} = refresh({rng.below(1000)});\n"
        elif action == 1:
            del new[spot]
        else:
            new.insert(spot, f'    log("inserted {n}");\n')
    return new


def main(argv: list[str] | None = None) -> int:
    """Write (or verify) ``a.txt`` and ``b.txt`` next to this script.

    Args:
        argv: Optional argument list; ``--check`` compares instead of writing.

    Returns:
        ``0`` on success, ``1`` when ``--check`` finds a difference.

    Raises:
        OSError: If the files cannot be written or read.

    Time complexity:
        O(E * L).

    Space complexity:
        O(L).
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify files only")
    args = parser.parse_args(argv)

    rng = Lcg(SEED)
    old = make_old(rng)
    new = make_new(old, rng)
    out_dir = Path(__file__).resolve().parent
    outputs = {"a.txt": "".join(old), "b.txt": "".join(new)}
    for name, text in outputs.items():
        path = out_dir / name
        data = text.encode("utf-8")
        if args.check:
            if not path.is_file() or path.read_bytes() != data:
                sys.stderr.write(f"{name} differs from the generator output\n")
                return 1
        else:
            path.write_bytes(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
