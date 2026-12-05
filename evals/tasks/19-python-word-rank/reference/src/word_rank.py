"""Rank the most frequent words read from standard input.

Usage: ``python3 src/word_rank.py --top N`` with UTF-8 text on stdin.
"""

from __future__ import annotations

import re
import sys
import unicodedata
from collections import Counter

MAX_TOP = 1000
EXIT_OK = 0
EXIT_USAGE = 2
WORD_RE = re.compile(r"\w+")
DIGITS_RE = re.compile(r"[0-9]+")


def parse_top(argv: list[str]) -> int:
    """Return N from ``["--top", N]`` or raise ``ValueError``.

    Args:
        argv: Command-line arguments after the program name.

    Returns:
        The requested row limit, between 1 and ``MAX_TOP``.

    Raises:
        ValueError: If the arguments are not exactly ``--top`` and a plain
            ASCII decimal in range.
    """
    if len(argv) != 2 or argv[0] != "--top":
        msg = "usage: word_rank.py --top N"
        raise ValueError(msg)
    raw = argv[1]
    if DIGITS_RE.fullmatch(raw) is None:
        msg = f"--top must be ASCII digits, got {raw!r}"
        raise ValueError(msg)
    top = int(raw)
    if not 1 <= top <= MAX_TOP:
        msg = f"--top must be between 1 and {MAX_TOP}, got {top}"
        raise ValueError(msg)
    return top


def rank_words(text: str, top: int) -> list[tuple[str, int]]:
    """Return up to ``top`` ``(word, count)`` pairs, most frequent first.

    Words are maximal ``\\w+`` runs of ``NFC(casefold(text))``. Equal counts
    sort by word in ascending code-point order.

    Args:
        text: Decoded input text.
        top: Maximum number of rows to return.

    Returns:
        Ranked ``(word, count)`` pairs.

    Raises:
        None.

    Time complexity:
        O(L + W log W), for input length L and W distinct words.

    Space complexity:
        O(W).
    """
    normalized = unicodedata.normalize("NFC", text.casefold())
    counts = Counter(WORD_RE.findall(normalized))
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return ranked[:top]


def format_rows(rows: list[tuple[str, int]]) -> str:
    """Render rows as ``<count>\\t<word>\\n`` lines."""
    return "".join(f"{count}\t{word}\n" for word, count in rows)


def main(argv: list[str]) -> int:
    """Run the CLI and return its exit code."""
    try:
        top = parse_top(argv)
    except ValueError as err:
        sys.stderr.write(f"error: {err}\n")
        return EXIT_USAGE
    data = sys.stdin.buffer.read()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as err:
        sys.stderr.write(f"error: input is not valid UTF-8 at byte {err.start}\n")
        return EXIT_USAGE
    out = format_rows(rank_words(text, top)).encode("utf-8")
    sys.stdout.buffer.write(out)
    sys.stdout.buffer.flush()
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
