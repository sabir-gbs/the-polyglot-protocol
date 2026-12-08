"""Hidden cases for 22-go-ttl-dedup."""

from __future__ import annotations

from typing import Any

MAX = 9223372036854775807
LONG_KEY = "k" * 1_048_576


def case(
    name: str,
    stdin: str,
    stdout: str = "",
    *,
    ttl: str = "10",
    exit_code: int = 0,
    line: int = 0,
) -> dict[str, Any]:
    return {
        "name": name,
        "argv": ["./app", "-ttl", ttl],
        "stdin": stdin,
        "stdout": stdout,
        "exit": exit_code,
        "stderr_has": f"line {line}" if line else "",
    }


def usage(name: str, *args: str) -> dict[str, Any]:
    return {"name": name, "argv": ["./app", *args], "stdin": "1 a\n", "exit": 2}


def bad(name: str, stdin: str, line: int = 1, stdout: str = "") -> dict[str, Any]:
    return case(name, stdin, stdout, exit_code=1, line=line)


CASES: list[dict[str, Any]] = [
    case("drops a repeat inside the window", "0 a\n3 a\n", "0 a\n"),
    case("passes at exactly the window", "0 a\n10 a\n", "0 a\n10 a\n"),
    case("drops one millisecond short", "0 a\n9 a\n", "0 a\n"),
    case("a dropped event does not extend", "0 a\n5 a\n10 a\n", "0 a\n10 a\n"),
    case("keys are independent", "0 a\n1 b\n2 a\n3 b\n", "0 a\n1 b\n"),
    case("equal timestamps are allowed", "5 a\n5 b\n5 a\n", "5 a\n5 b\n"),
    case("empty input", ""),
    case("empty lines are skipped", "\n1 a\n\n2 b\n", "1 a\n2 b\n"),
    case("crlf endings", "1 a\r\n2 b\r\n", "1 a\n2 b\n"),
    case("no final newline", "1 a", "1 a\n"),
    case("line is written as read", "007 Ünï\n", "007 Ünï\n"),
    case("key at the limit", f"1 {LONG_KEY}\n", f"1 {LONG_KEY}\n"),
    bad("key over the limit", f"1 {'k' * 1_048_577}\n"),
    case(
        "huge window does not overflow",
        "5 a\n10 a\n",
        "5 a\n",
        ttl=str(MAX),
    ),
    case("largest timestamp", f"0 a\n{MAX} a\n", f"0 a\n{MAX} a\n"),
    bad("timestamp goes backwards", "5 a\n4 b\n", 2, "5 a\n"),
    bad("negative timestamp", "-1 a\n"),
    bad("signed timestamp", "+5 a\n"),
    bad("timestamp overflows", f"{MAX + 1} a\n"),
    bad("missing key", "5\n"),
    bad("empty key", "5 \n"),
    bad("space in key", "5 a b\n"),
    bad("empty lines are counted", "1 a\n\nbad\n", 3, "1 a\n"),
    usage("zero window", "-ttl", "0"),
    usage("negative window", "-ttl", "-5"),
    usage("missing window"),
    usage("window is not a number", "-ttl", "soon"),
    usage("extra argument", "-ttl", "5", "file.txt"),
]
