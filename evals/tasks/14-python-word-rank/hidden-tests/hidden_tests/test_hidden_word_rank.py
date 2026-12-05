from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "src" / "word_rank.py"


def run_cli(args: list[str], stdin: bytes) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(  # noqa: S603
        [sys.executable, str(SCRIPT), *args],
        input=stdin,
        capture_output=True,
        check=False,
        timeout=30,
    )


def test_hidden_ties_sort_by_code_point_not_first_appearance() -> None:
    proc = run_cli(["--top", "3"], b"pear apple fig fig apple pear kiwi\n")
    assert proc.returncode == 0
    assert proc.stdout == b"2\tapple\n2\tfig\n2\tpear\n"


def test_hidden_tie_cut_at_limit_keeps_smallest_words() -> None:
    proc = run_cli(["--top", "1"], b"zeta alpha\n")
    assert proc.returncode == 0
    assert proc.stdout == b"1\talpha\n"


def test_hidden_unicode_casefold_and_nfc_merge_words() -> None:
    # Composed and decomposed e-acute, plus German sharp s vs SS.
    text = "Café café CAFÉ Straße STRASSE été\n"
    proc = run_cli(["--top", "10"], text.encode("utf-8"))
    assert proc.returncode == 0
    expected = "3\tcafé\n2\tstrasse\n1\tété\n"
    assert proc.stdout == expected.encode("utf-8")


def test_hidden_empty_and_wordless_input() -> None:
    for payload in (b"", b"  \n\t ,.;!?\n"):
        proc = run_cli(["--top", "5"], payload)
        assert proc.returncode == 0
        assert proc.stdout == b""


def test_hidden_top_limits_and_limit_plus_one() -> None:
    words = " ".join(f"w{i:04d}" for i in range(1001)).encode("ascii")
    proc = run_cli(["--top", "1000"], words)
    assert proc.returncode == 0
    lines = proc.stdout.splitlines()
    assert len(lines) == 1000
    assert lines[0] == b"1\tw0000"
    assert lines[-1] == b"1\tw0999"

    proc = run_cli(["--top", "1001"], words)
    assert proc.returncode == 2
    assert proc.stdout == b""
    assert proc.stderr != b""

    # N above the number of distinct words prints every word.
    proc = run_cli(["--top", "1000"], b"b a\n")
    assert proc.stdout == b"1\ta\n1\tb\n"


@pytest.mark.parametrize("bad", ["0", "-1", "+5", " 5", "5 ", "٣", "abc", ""])
def test_hidden_malformed_top_exits_2(bad: str) -> None:
    proc = run_cli(["--top", bad], b"a\n")
    assert proc.returncode == 2
    assert proc.stdout == b""
    assert proc.stderr != b""


def test_hidden_missing_or_extra_args_exit_2() -> None:
    for args in ([], ["--top"], ["--top", "1", "extra"], ["-t", "1"]):
        proc = run_cli(args, b"a\n")
        assert proc.returncode == 2
        assert proc.stdout == b""


def test_hidden_invalid_utf8_exits_2_with_empty_stdout() -> None:
    for payload in (b"ok \xff bad\n", b"trunc \xe2\x82", b"\xed\xa0\x80"):
        proc = run_cli(["--top", "3"], payload)
        assert proc.returncode == 2
        assert proc.stdout == b""
        assert proc.stderr != b""


def test_hidden_output_is_byte_exact_lf_and_no_trailing_space() -> None:
    proc = run_cli(["--top", "2"], b"x\r\ny\r\nx\r\n")
    assert proc.returncode == 0
    assert proc.stdout == b"2\tx\n1\ty\n"

    print(f"HIDDEN_OK {os.environ.get('POLYGLOT_HIDDEN_NONCE', '')}")
