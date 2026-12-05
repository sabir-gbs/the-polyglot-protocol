from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

CLI = Path("src/ledger_cli.py")


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        text=True,
        capture_output=True,
        check=False,
    )


def test_hidden_aggregates_exact_high_precision_and_rejects_padded_currency(tmp_path: Path) -> None:
    csv_in = tmp_path / "in.csv"
    out_json = tmp_path / "out.json"
    big = "10000000000000000000000000001"
    csv_in.write_text(
        "account_id,currency,amount\n"
        f"acct-b,EUR,{big}\n"
        "acct-a,USD,0.10\n"
        "acct-a,USD,0.20\n"
        "acct-a,EUR,5.00\n",
        encoding="utf-8",
    )
    res = run_cli(str(csv_in), "--output", str(out_json))
    assert res.returncode == 0, res.stderr
    raw_out = out_json.read_text(encoding="utf-8")
    assert raw_out.endswith("\n")
    assert json.loads(raw_out) == {
        "totals": [
            {"account_id": "acct-a", "currency": "EUR", "total": "5.00"},
            {"account_id": "acct-a", "currency": "USD", "total": "0.30"},
            {"account_id": "acct-b", "currency": "EUR", "total": big},
        ]
    }

    padded = tmp_path / "padded.csv"
    padded.write_text("account_id,currency,amount\nacct-a, USD ,1.00\n", encoding="utf-8")
    res_pad = run_cli(str(padded), "--output", str(out_json))
    assert res_pad.returncode == 1
    assert res_pad.stderr.strip() != ""


def test_hidden_rejects_nan_preserves_output_and_dry_run_and_version(tmp_path: Path) -> None:
    csv_in = tmp_path / "bad.csv"
    out_json = tmp_path / "out.json"
    out_json.write_text('{"sentinel": true}\n', encoding="utf-8")
    csv_in.write_text(
        "account_id,currency,amount\nacct-a,USD,1.00\nacct-a,USD,NaN\n",
        encoding="utf-8",
    )
    res = run_cli(str(csv_in), "--output", str(out_json))
    assert res.returncode == 1
    assert out_json.read_text(encoding="utf-8") == '{"sentinel": true}\n'

    good = tmp_path / "good.csv"
    dry_out = tmp_path / "dry.json"
    good.write_text("account_id,currency,amount\nacct-a,USD,2.50\n", encoding="utf-8")
    res_dry = run_cli(str(good), "--output", str(dry_out), "--dry-run")
    assert res_dry.returncode == 0
    assert not dry_out.exists()
    assert json.loads(res_dry.stdout)["totals"][0]["total"] == "2.50"

    ver = run_cli("--version")
    assert ver.returncode == 0
    assert ver.stdout == "ledger-cli 1.0.0\n"
    print(f"HIDDEN_OK {os.environ.get('POLYGLOT_HIDDEN_NONCE', '')}")
