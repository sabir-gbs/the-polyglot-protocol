"""Hidden cases for 23-java-stock-ledger."""

from __future__ import annotations

from typing import Any

PROGRAM = [
    "java",
    "-Duser.language=tr",
    "-Duser.country=TR",
    "-cp",
    "out",
    "stock.Main",
]
MAX = 9223372036854775807
HEADER = "sku,delta,note\n"


def ok(name: str, body: str, stdout: str, *, line: int = 0) -> dict[str, Any]:
    return {
        "name": name,
        "argv": PROGRAM,
        "stdin": HEADER + body,
        "stdout": stdout,
        "stderr_has": f"line {line}: rejected" if line else "",
    }


def bad(name: str, stdin: str, line: int) -> dict[str, Any]:
    return {
        "name": name,
        "argv": PROGRAM,
        "stdin": stdin,
        "exit": 1,
        "stderr_has": f"line {line}",
    }


CASES: list[dict[str, Any]] = [
    ok(
        "applies movements",
        "BOLT,5,in\nNUT,2,in\nBOLT,-1,out\n",
        "BOLT,4\nNUT,2\nrejected,0\n",
    ),
    ok("header only", "", "rejected,0\n"),
    ok("crlf endings", "A,1,x\r\nA,2,y\r\n", "A,3\nrejected,0\n"),
    ok("no final newline", "A,1,x", "A,1\nrejected,0\n"),
    ok("empty note", "A,1,\nA,2,\n", "A,3\nrejected,0\n"),
    ok(
        "upper case ignores the locale",
        "pin,1,a\nPIN,2,b\nPin,3,c\n",
        "PIN,6\nrejected,0\n",
    ),
    ok(
        "ascii order of skus",
        "b,1,\nA,1,\n9,1,\n-X,1,\n",
        "-X,1\n9,1\nA,1\nB,1\nrejected,0\n",
    ),
    ok("drain to exactly zero", "A,3,\nA,-3,\n", "A,0\nrejected,0\n"),
    ok("below zero is rejected", "A,1,\nA,-2,\n", "A,1\nrejected,1\n", line=3),
    ok("later movements still apply", "A,-1,\nA,4,\n", "A,4\nrejected,1\n", line=2),
    ok("a rejected sku is listed", "Z,-1,\n", "Z,0\nrejected,1\n", line=2),
    ok("largest stock", f"A,{MAX},\n", f"A,{MAX}\nrejected,0\n"),
    ok("overflow is rejected", f"A,{MAX},\nA,1,\n", f"A,{MAX}\nrejected,1\n", line=3),
    ok("smallest delta is rejected", f"A,-{MAX + 1},\n", "A,0\nrejected,1\n", line=2),
    bad("empty input", "", 1),
    bad("wrong header", "sku,qty,note\nA,1,\n", 1),
    bad("delta out of range", f"{HEADER}A,{MAX + 1},\n", 2),
    bad("signed delta", f"{HEADER}A,+1,\n", 2),
    bad("decimal delta", f"{HEADER}A,1.5,\n", 2),
    bad("sku too long", f"{HEADER}{'a' * 33},1,\n", 2),
    bad("space in sku", f"{HEADER}a b,1,\n", 2),
    bad("four fields", f"{HEADER}A,1,x,y\n", 2),
    bad("two fields after a good line", f"{HEADER}A,1,\nA,1\n", 3),
    bad("empty lines are counted", f"{HEADER}A,1,\n\n,1,\n", 4),
]
