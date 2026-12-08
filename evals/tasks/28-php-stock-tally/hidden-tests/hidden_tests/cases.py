"""Hidden cases for 28-php-stock-tally."""

from __future__ import annotations

from typing import Any

PROGRAM = ["php", "bin/tally.php"]
MAX = 9223372036854775807


def ok(name: str, stdin: str, stdout: str) -> dict[str, Any]:
    return {"name": name, "argv": PROGRAM, "stdin": stdin, "stdout": stdout}


def bad(name: str, stdin: str, line: int) -> dict[str, Any]:
    return {
        "name": name,
        "argv": PROGRAM,
        "stdin": stdin,
        "exit": 1,
        "stderr_has": f"line {line}",
    }


CASES: list[dict[str, Any]] = [
    ok("sums per code", "pen,2\nink,1\npen,3\n", "ink,1\npen,5\n"),
    ok("empty input", "", ""),
    ok("only empty lines", "\n\r\n", ""),
    ok("crlf endings", "a,1\r\na,2\r\n", "a,3\n"),
    ok("no final newline", "a,1", "a,1\n"),
    ok("digit codes in byte order", "9,1\n10,1\n2,1\n", "10,1\n2,1\n9,1\n"),
    ok("leading zero codes stay apart", "7,1\n007,2\n", "007,2\n7,1\n"),
    ok("exponent codes stay apart", "10,1\n1e1,2\n", "10,1\n1e1,2\n"),
    ok(
        "digits sort before capitals before small",
        "a,1\nA,2\n1,3\n",
        "1,3\nA,2\na,1\n",
    ),
    ok("zero keeps the code", "z,0\n", "z,0\n"),
    ok("leading zeros are decimal", "a,010\n", "a,10\n"),
    ok("largest total stays exact", f"a,{MAX - 1}\na,1\n", f"a,{MAX}\n"),
    ok("padded largest quantity", f"a,000{MAX}\n", f"a,{MAX}\n"),
    bad("total overflows", f"a,{MAX}\na,1\n", 2),
    bad("quantity too large", f"a,{MAX + 1}\n", 1),
    bad("negative quantity", "a,-1\n", 1),
    bad("signed quantity", "a,+1\n", 1),
    bad("spaced quantity", "a, 1\n", 1),
    bad("decimal quantity", "a,1.5\n", 1),
    bad("code too long", "abcdefghijklmnopq,1\n", 1),
    bad("code with a dash", "a-b,1\n", 1),
    bad("three fields", "a,1,2\n", 1),
    bad("missing quantity after a good line", "a,1\nb\n", 2),
    bad("empty lines are counted", "a,1\n\n,1\n", 3),
]
