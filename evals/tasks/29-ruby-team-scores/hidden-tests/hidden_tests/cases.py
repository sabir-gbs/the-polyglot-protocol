"""Hidden cases for 29-ruby-team-scores."""

from __future__ import annotations

from typing import Any

PROGRAM = ["ruby", "bin/roster.rb"]
C_LOCALE = {"LANG": "C", "LC_ALL": "C"}


def ok(name: str, stdin: str, stdout: str) -> dict[str, Any]:
    return {
        "name": name,
        "argv": PROGRAM,
        "env": C_LOCALE,
        "stdin": stdin,
        "stdout": stdout,
    }


def bad(name: str, stdin: str | bytes, line: int) -> dict[str, Any]:
    return {
        "name": name,
        "argv": PROGRAM,
        "env": C_LOCALE,
        "stdin": stdin,
        "exit": 1,
        "stderr_has": f"line {line}",
    }


CASES: list[dict[str, Any]] = [
    ok(
        "totals by team",
        "red,ana,3\nblue,bo,5\nred,cy,4\n",
        "red 7 ana;cy\nblue 5 bo\n",
    ),
    ok("empty input", "", ""),
    ok("only empty lines", "\n\r\n\n", ""),
    ok("crlf endings", "a,x,1\r\na,y,2\r\n", "a 3 x;y\n"),
    ok("no final newline", "a,x,1", "a 1 x\n"),
    ok(
        "equal totals order by name",
        "zulu,a,2\nmike,b,2\nalpha,c,2\n",
        "alpha 2 c\nmike 2 b\nzulu 2 a\n",
    ),
    ok("byte order puts capitals first", "abe,x,1\nZed,y,1\n", "Zed 1 y\nabe 1 x\n"),
    ok(
        "players listed once in byte order",
        "t,bo,1\nt,Al,2\nt,bo,3\nt,al,4\n",
        "t 10 Al;al;bo\n",
    ),
    ok("leading zeros are decimal", "t,p,010\n", "t 10 p\n"),
    ok("eight after a zero", "t,p,08\nt,p,09\n", "t 17 p\n"),
    ok(
        "totals beyond 64 bits",
        "t,p,18446744073709551615\nt,q,18446744073709551615\n",
        "t 36893488147419103230 p;q\n",
    ),
    ok("padding is removed", "  t\t, p ,\t5\nt,p,1\n", "t 6 p\n"),
    ok(
        "non-ascii names in the C locale",
        "Équipe,José,2\nÉquipe,Zoë,1\n",
        "Équipe 3 José;Zoë\n",
    ),
    bad("negative points", "a,b,-1\n", 1),
    bad("signed points", "a,b,+5\n", 1),
    bad("decimal points", "a,b,5.0\n", 1),
    bad("underscored points", "a,b,1_000\n", 1),
    bad("missing field after a good line", "a,b,1\na,b\n", 2),
    bad("extra empty field", "a,b,1,\n", 1),
    bad("empty team", "  ,b,1\n", 1),
    bad("empty player", "a,,1\n", 1),
    bad("invalid utf-8", b"a,\xff,1\n", 1),
    bad("empty lines are counted", "a,b,1\n\nbad\n", 3),
]
