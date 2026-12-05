from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from src.word_rank import format_rows, parse_top, rank_words

SCRIPT = Path(__file__).resolve().parents[1] / "src" / "word_rank.py"


def run_cli(args: list[str], stdin: bytes) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(  # noqa: S603
        [sys.executable, str(SCRIPT), *args],
        input=stdin,
        capture_output=True,
        check=False,
    )


def test_rank_words_counts_and_orders_by_frequency() -> None:
    assert rank_words("b a a c c c", 10) == [("c", 3), ("a", 2), ("b", 1)]


def test_rank_words_limits_rows() -> None:
    assert rank_words("b a a c c c", 2) == [("c", 3), ("a", 2)]


def test_format_rows() -> None:
    assert format_rows([("a", 2), ("b", 1)]) == "2\ta\n1\tb\n"


def test_parse_top_accepts_plain_number() -> None:
    assert parse_top(["--top", "5"]) == 5


def test_parse_top_rejects_missing_flag() -> None:
    with pytest.raises(ValueError):
        parse_top([])


def test_cli_end_to_end() -> None:
    proc = run_cli(["--top", "2"], b"the cat saw the dog the end\n")
    assert proc.returncode == 0
    assert proc.stdout == b"3\tthe\n1\tcat\n"
