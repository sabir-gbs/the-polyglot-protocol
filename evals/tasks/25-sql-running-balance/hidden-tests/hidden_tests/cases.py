"""Hidden cases for 25-sql-running-balance."""

from __future__ import annotations

import json
from typing import Any

Row = tuple[Any, ...]
STATEMENT = ("entry_id", "posted_at", "amount_cents", "balance_cents")
BALANCES = ("account_id", "name", "balance_cents", "entry_count")
DAY1 = "2026-01-01T09:00:00Z"
DAY2 = "2026-01-02T09:00:00Z"
DAY3 = "2026-01-03T09:00:00Z"
VOID = "2026-02-01T00:00:00Z"
ACCOUNTS = [(1, "ana"), (2, "bo")]


def _printed(columns: Row, rows: list[Row]) -> str:
    lines = [json.dumps(list(columns))]
    lines += [json.dumps(list(row), ensure_ascii=False) for row in rows]
    return "".join(f"{line}\n" for line in lines)


def case(
    name: str,
    query: str,
    entries: list[Row],
    rows: list[Row],
    *,
    accounts: list[Row] | None = None,
    account_id: int = 1,
) -> dict[str, Any]:
    params = {"account_id": account_id} if query == "statement" else {}
    return {
        "name": name,
        "argv": ["python3", "-I", "hidden_tests/sql_case.py", query],
        "stdin": json.dumps(
            {
                "accounts": ACCOUNTS if accounts is None else accounts,
                "entries": entries,
                "params": params,
            }
        ),
        "stdout": _printed(STATEMENT if query == "statement" else BALANCES, rows),
    }


def live(entry_id: int, account: int, posted: str, cents: int) -> Row:
    return (entry_id, account, posted, cents, None)


def voided(entry_id: int, account: int, posted: str, cents: int) -> Row:
    return (entry_id, account, posted, cents, VOID)


BIG = 2**53

CASES: list[dict[str, Any]] = [
    case(
        "running balance",
        "statement",
        [live(1, 1, DAY1, 500), live(2, 1, DAY2, -200), live(3, 1, DAY3, 50)],
        [(1, DAY1, 500, 500), (2, DAY2, -200, 300), (3, DAY3, 50, 350)],
    ),
    case(
        "ordered by time, not by id",
        "statement",
        [live(1, 1, DAY3, 1), live(2, 1, DAY1, 10), live(3, 1, DAY2, 100)],
        [(2, DAY1, 10, 10), (3, DAY2, 100, 110), (1, DAY3, 1, 111)],
    ),
    case(
        "equal times get one balance each",
        "statement",
        [live(5, 1, DAY1, 10), live(4, 1, DAY1, 20), live(6, 1, DAY1, 30)],
        [(4, DAY1, 20, 20), (5, DAY1, 10, 30), (6, DAY1, 30, 60)],
    ),
    case(
        "voided entries are left out of the balance",
        "statement",
        [live(1, 1, DAY1, 100), voided(2, 1, DAY2, 999), live(3, 1, DAY3, 1)],
        [(1, DAY1, 100, 100), (3, DAY3, 1, 101)],
    ),
    case(
        "other accounts are left out",
        "statement",
        [live(1, 1, DAY1, 5), live(2, 2, DAY1, 7), live(3, 1, DAY2, 5)],
        [(2, DAY1, 7, 7)],
        account_id=2,
    ),
    case("account without entries", "statement", [], []),
    case("unknown account", "statement", [live(1, 1, DAY1, 5)], [], account_id=99),
    case("only voided entries", "statement", [voided(1, 1, DAY1, 5)], []),
    case(
        "balance below zero",
        "statement",
        [live(1, 1, DAY1, -5), live(2, 1, DAY2, -6)],
        [(1, DAY1, -5, -5), (2, DAY2, -6, -11)],
    ),
    case(
        "large amounts stay exact",
        "statement",
        [live(1, 1, DAY1, BIG), live(2, 1, DAY2, 1)],
        [(1, DAY1, BIG, BIG), (2, DAY2, 1, BIG + 1)],
    ),
    case(
        "every account is listed",
        "balances",
        [live(1, 2, DAY1, 40)],
        [(2, "bo", 40, 1), (1, "ana", 0, 0)],
    ),
    case(
        "only voided entries count as none",
        "balances",
        [voided(1, 1, DAY1, 70), live(2, 2, DAY1, 3)],
        [(2, "bo", 3, 1), (1, "ana", 0, 0)],
    ),
    case(
        "equal balances order by account",
        "balances",
        [live(1, 3, DAY1, 9), live(2, 1, DAY1, 9), live(3, 2, DAY1, 10)],
        [(2, "b", 10, 1), (1, "a", 9, 1), (3, "c", 9, 1)],
        accounts=[(3, "c"), (1, "a"), (2, "b")],
    ),
    case(
        "negative balances sort below zero",
        "balances",
        [live(1, 1, DAY1, -1)],
        [(2, "bo", 0, 0), (1, "ana", -1, 1)],
    ),
    case(
        "voided entries are not counted",
        "balances",
        [live(1, 1, DAY1, 2), voided(2, 1, DAY2, 8), live(3, 1, DAY3, 3)],
        [(1, "ana", 5, 2), (2, "bo", 0, 0)],
    ),
    case("no accounts", "balances", [], [], accounts=[]),
    case(
        "names with quotes and accents",
        "balances",
        [],
        [(1, 'O\'Brien "Zoë"', 0, 0)],
        accounts=[(1, 'O\'Brien "Zoë"')],
    ),
]
