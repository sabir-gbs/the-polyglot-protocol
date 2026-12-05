from __future__ import annotations

from pathlib import Path

import pytest

from ledger_cli import parse_csv_totals


def test_parse_valid_rows(tmp_path: Path) -> None:
    src = tmp_path / "rows.csv"
    src.write_text(
        "account_id,currency,amount\na1,USD,1.25\na1,USD,2.75\n", encoding="utf-8"
    )
    assert parse_csv_totals(src) == {
        "totals": [{"account_id": "a1", "currency": "USD", "total": "4.00"}]
    }


def test_rejects_bad_currency(tmp_path: Path) -> None:
    src = tmp_path / "bad.csv"
    src.write_text("account_id,currency,amount\na1,usd,1.00\n", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid ISO currency"):
        parse_csv_totals(src)
