"""Hidden cases for 24-csharp-timesheet."""

from __future__ import annotations

from typing import Any

PROGRAM = ["dotnet", "app/Timesheet.dll"]
GERMAN = {"LANG": "de_DE.UTF-8", "LC_ALL": "de_DE.UTF-8"}


def ok(name: str, stdin: str, stdout: str) -> dict[str, Any]:
    return {
        "name": name,
        "argv": PROGRAM,
        "env": GERMAN,
        "stdin": stdin,
        "stdout": stdout,
    }


def bad(name: str, stdin: str, line: int) -> dict[str, Any]:
    return {
        "name": name,
        "argv": PROGRAM,
        "env": GERMAN,
        "stdin": stdin,
        "exit": 1,
        "stderr_has": f"line {line}",
    }


CASES: list[dict[str, Any]] = [
    ok(
        "sums one week",
        "ana;2026-03-02;8\nana;2026-03-03;7\nbo;2026-03-02;4\n",
        "ana;2026-W10;15.00\nbo;2026-W10;4.00\n",
    ),
    ok("empty input", "", ""),
    ok(
        "empty lines and crlf",
        "\r\nana;2026-03-02;8\r\n\r\n",
        "ana;2026-W10;8.00\n",
    ),
    ok(
        "decimals use a point in any culture",
        "ana;2026-03-02;7.5\nana;2026-03-03;0.25\n",
        "ana;2026-W10;7.75\n",
    ),
    ok(
        "names in ordinal order",
        "alice;2026-03-02;1\nZoe;2026-03-02;2\n",
        "Zoe;2026-W10;2.00\nalice;2026-W10;1.00\n",
    ),
    ok(
        "accented name sorts after z",
        "Åsa;2026-03-02;1\nZed;2026-03-02;2\n",
        "Zed;2026-W10;2.00\nÅsa;2026-W10;1.00\n",
    ),
    ok("new year in the old week-year", "ana;2027-01-01;1\n", "ana;2026-W53;1.00\n"),
    ok("old year in the new week-year", "ana;2025-12-29;1\n", "ana;2026-W01;1.00\n"),
    ok(
        "week spans the calendar years",
        "ana;2026-12-31;1\nana;2027-01-01;2\n",
        "ana;2026-W53;3.00\n",
    ),
    ok(
        "weeks in time order",
        "ana;2027-01-04;1\nana;2026-12-28;2\nana;2026-03-02;3\n",
        "ana;2026-W10;3.00\nana;2026-W53;2.00\nana;2027-W01;1.00\n",
    ),
    ok(
        "names are case sensitive",
        "Ana;2026-03-02;1\nana;2026-03-02;2\n",
        "Ana;2026-W10;1.00\nana;2026-W10;2.00\n",
    ),
    ok(
        "name kept exactly",
        " Mary Jane ;2026-03-02;1\n",
        " Mary Jane ;2026-W10;1.00\n",
    ),
    ok("leap day", "ana;2028-02-29;24\n", "ana;2028-W09;24.00\n"),
    ok(
        "exactly a full day in parts",
        "ana;2026-03-02;12.50\nana;2026-03-02;11.5\n",
        "ana;2026-W10;24.00\n",
    ),
    bad("over a day in parts", "ana;2026-03-02;12\nana;2026-03-02;12.01\n", 2),
    bad("zero hours", "ana;2026-03-02;0\n", 1),
    bad("over 24 hours", "ana;2026-03-02;24.01\n", 1),
    bad("comma decimal", "ana;2026-03-02;7,5\n", 1),
    bad("three decimals", "ana;2026-03-02;1.005\n", 1),
    bad("signed hours", "ana;2026-03-02;+1\n", 1),
    bad("not a real date", "ana;2026-02-29;1\n", 1),
    bad("short date", "ana;2026-3-2;1\n", 1),
    bad("blank name", "   ;2026-03-02;1\n", 1),
    bad("extra field after a good line", "a;2026-03-02;1\na;2026-03-02;1;x\n", 2),
    bad("empty lines are counted", "a;2026-03-02;1\n\nbad\n", 3),
]
