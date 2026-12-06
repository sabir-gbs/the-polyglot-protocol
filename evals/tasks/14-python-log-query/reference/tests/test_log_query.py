"""Unit tests for the JSON Lines log query CLI."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from src.log_query import run

TS = "2026-01-01T00:00:00Z"


def query(
    data: bytes, *args: str, path: str = "-"
) -> tuple[int, list[dict[str, object]], str]:
    out, err = io.BytesIO(), io.BytesIO()
    code = run([path, *args], io.BytesIO(data), out, err)
    text = out.getvalue().decode("utf-8")
    rows = [json.loads(line) for line in text.split("\n") if line]
    return code, rows, err.getvalue().decode("utf-8")


def line(**fields: object) -> bytes:
    return (json.dumps({"ts": TS, **fields}) + "\n").encode("utf-8")


def test_groups_sorted_by_count_then_code_point() -> None:
    data = b"".join(line(svc=s) for s in ["b", "a", "B", "c", "c"])
    code, rows, err = query(data, "--group-by", "svc")
    assert code == 0
    assert err == ""
    assert [(r["group"], r["count"]) for r in rows] == [
        ("c", 2),
        ("B", 1),
        ("a", 1),
        ("b", 1),
    ]


def test_metric_stats_and_key_order() -> None:
    data = b"".join(line(ms=v) for v in (3, 1.5, 2))
    code, rows, _ = query(data, "--metric", "ms", "--percentiles", "50,100")
    assert code == 0
    assert rows == [
        {
            "group": None,
            "count": 3,
            "min": "1.5",
            "max": "3",
            "sum": "6.5",
            "p50": "2",
            "p100": "3",
        }
    ]
    assert list(rows[0]) == ["group", "count", "min", "max", "sum", "p50", "p100"]


def test_p0_single_value_and_exact_rank() -> None:
    single = query(line(ms=42.5), "--metric", "ms", "--percentiles", "0,50,100")
    assert single[1][0]["p0"] == single[1][0]["p100"] == "42.5"
    data = b"".join(line(ms=v) for v in range(100, 0, -1))
    code, rows, _ = query(data, "--metric", "ms", "--percentiles", "0,7,55,100")
    assert code == 0
    assert (rows[0]["p0"], rows[0]["p7"], rows[0]["p55"]) == ("1", "7", "55")
    big = b"".join(line(ms=v) for v in range(1, 1001))
    rows_big = query(big, "--metric", "ms", "--percentiles", "16.1")[1]
    assert rows_big[0]["p16.1"] == "161"


def test_exact_decimals_beyond_float() -> None:
    data = (
        f'{{"ts": "{TS}", "v": 12345678901234567890.123456789012}}\n'
        f'{{"ts": "{TS}", "v": 9007199254740993}}\n'
        f'{{"ts": "{TS}", "v": 1e-7}}\n'
    ).encode()
    code, rows, _ = query(data, "--metric", "v", "--percentiles", "50")
    assert code == 0
    assert rows[0]["min"] == "0.0000001"
    assert rows[0]["p50"] == "9007199254740993"
    assert rows[0]["sum"] == "12354686100489308883.123456889012"


def test_malformed_lines_reported_and_counted() -> None:
    data = (
        b"\r\n"
        b'{"ts": "2026-01-01T00:00:00"}\r\n'
        b'{"ts": "2026-01-01T00:00:00Z", "ms": NaN}\n'
        b'{"ts": "2026-01-01T00:00:00Z", "ms": true}\n'
        b"\xff\n" + line(ms=1).rstrip(b"\n")
    )
    code, rows, err = query(data, "--metric", "ms")
    assert code == 0
    assert rows[0]["count"] == 1
    lines = err.splitlines()
    assert [x.split(":")[0] for x in lines[:-1]] == [
        "line 2",
        "line 3",
        "line 4",
        "line 5",
    ]
    assert lines[-1] == "malformed lines: 4"


def test_window_uses_instants_across_offsets() -> None:
    data = (
        b'{"ts": "2026-03-08T01:59:59-05:00"}\n'
        b'{"ts": "2026-03-08T03:00:00-04:00"}\n'
        b'{"ts": "2026-03-08T03:30:00-04:00"}\n'
    )
    code, rows, _ = query(
        data, "--since", "2026-03-08T06:59:59Z", "--until", "2026-03-08T07:30:00Z"
    )
    assert code == 0
    assert rows == [{"group": None, "count": 2}]


def test_unicode_fields_and_line_separators() -> None:
    data = '{"ts": "2026-01-01T00:00:00Z", "服务": "検索", "m": "a\u2028b"}\n'.encode()
    out, err = io.BytesIO(), io.BytesIO()
    code = run(["-", "--group-by", "服务"], io.BytesIO(data), out, err)
    assert code == 0
    assert out.getvalue() == '{"group":"検索","count":1}\n'.encode()


def test_no_records_exit_1() -> None:
    assert query(b"")[0:2] == (1, [])
    assert query(line(svc="a"), "--where", "svc=b")[0] == 1


@pytest.mark.parametrize(
    "args",
    [
        ("--since", "2026-01-01T00:00:00"),
        ("--since", "2026-01-02T00:00:00Z", "--until", "2026-01-01T00:00:00Z"),
        ("--metric", "ms", "--percentiles", "101"),
        ("--metric", "ms", "--percentiles", "50,50.0"),
        ("--percentiles", "50"),
        ("--where", "novalue"),
        ("--bogus",),
    ],
)
def test_usage_errors_exit_2(args: tuple[str, ...]) -> None:
    code, rows, err = query(line(ms=1), *args)
    assert code == 2
    assert rows == []
    assert err.startswith("error: ")


def test_missing_file_exit_2(tmp_path: Path) -> None:
    code, rows, err = query(b"", path=str(tmp_path / "missing.jsonl"))
    assert code == 2
    assert rows == []
    assert "cannot open" in err


@pytest.mark.parametrize(
    "args",
    [
        ("--group", "svc"),
        ("--metric", "ms", "--percent", "50"),
        ("--metric",),
        ("extra.jsonl",),
        ("--metric", "ms", "--percentiles", ""),
        ("--metric", "ms", "--percentiles="),
    ],
)
def test_strict_option_spelling_and_one_input(args: tuple[str, ...]) -> None:
    code, rows, err = query(line(svc="a", ms=1), *args)
    assert (code, rows) == (2, [])
    assert err.startswith("error: ")


def test_inline_values_and_double_dash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = line(svc="a", ms=2) + line(svc="a", ms=3)
    code, rows, _ = query(data, "--group-by=svc", "--metric=ms", "--percentiles=50")
    assert code == 0
    assert rows[0] == {
        "group": "a",
        "count": 2,
        "min": "2",
        "max": "3",
        "sum": "5",
        "p50": "2",
    }
    (tmp_path / "-dash.jsonl").write_bytes(data)
    monkeypatch.chdir(tmp_path)
    out, err = io.BytesIO(), io.BytesIO()
    assert run(["--", "-dash.jsonl"], io.BytesIO(), out, err) == 0
    assert out.getvalue() == b'{"group":null,"count":2}\n'
    assert run(["-dash.jsonl"], io.BytesIO(), io.BytesIO(), io.BytesIO()) == 2


def test_unpaired_surrogate_group_is_malformed() -> None:
    data = (
        f'{{"ts": "{TS}", "svc": "\\ud800"}}\n'
        f'{{"ts": "{TS}", "svc": "\\ude00\\ud83d"}}\n'
        f'{{"ts": "{TS}", "svc": "\\ud83d\\ude00", "note": "\\udc00"}}\n'
    ).encode()
    code, rows, err = query(data, "--group-by", "svc")
    assert code == 0
    assert rows == [{"group": "\U0001f600", "count": 1}]
    assert err.splitlines() == [
        "line 1: group field 'svc' has an unpaired surrogate",
        "line 2: group field 'svc' has an unpaired surrogate",
        "malformed lines: 2",
    ]


def test_integers_of_any_length() -> None:
    huge = "9" * 5000
    data = (
        f'{{"ts": "{TS}", "v": {huge}}}\n{{"ts": "{TS}", "v": 1, "id": {huge}}}\n'
    ).encode()
    code, rows, err = query(data, "--metric", "v", "--percentiles", "100")
    assert (code, err) == (0, "")
    assert rows[0]["max"] == huge
    assert rows[0]["sum"] == "1" + "0" * 5000


def test_option_value_may_start_with_dash() -> None:
    data = line(**{"-delta": 4, "-x": "1"}) + line(**{"-delta": 6, "-x": "2"})
    code, rows, _ = query(data, "--where", "-x=1", "--metric", "-delta")
    assert code == 0
    assert (rows[0]["count"], rows[0]["sum"]) == (1, "4")


def test_repeated_option_last_one_wins() -> None:
    data = line(svc="a", ms=2) + line(svc="b", ms=3)
    code, rows, _ = query(
        data,
        "--metric",
        "nope",
        "--metric=ms",
        "--percentiles=90",
        "--percentiles",
        "50",
        "--group-by",
        "ms",
        "--group-by=svc",
    )
    assert code == 0
    assert [(r["group"], r["sum"], r["p50"]) for r in rows] == [
        ("a", "2", "2"),
        ("b", "3", "3"),
    ]
