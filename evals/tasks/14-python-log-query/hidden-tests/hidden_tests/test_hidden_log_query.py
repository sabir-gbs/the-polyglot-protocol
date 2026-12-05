"""Hidden acceptance tests for task 14-python-log-query.

Every test runs the CLI as a separate process, so an import error in the
submission fails each test instead of hiding the edge-case total. Tests marked
``edge_case`` are counted in the ``EDGE_CASES`` tally printed by
``run_hidden.py``.
"""

from __future__ import annotations

import json
import math
import random
import resource
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import MAX_EMAX, MAX_PREC, MIN_EMIN, Context, Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

CLI = Path("src/log_query.py")
edge_case = pytest.mark.edge_case


@dataclass(frozen=True)
class Result:
    code: int
    stdout_bytes: bytes
    stdout: str
    stderr: str

    def rows(self) -> list[dict[str, Any]]:
        # Split on "\n" only: output may legally contain U+2028 and friends.
        assert self.stdout == "" or self.stdout.endswith("\n")
        lines = self.stdout.split("\n")[:-1] if self.stdout else []
        return [json.loads(line) for line in lines]

    def stderr_lines(self) -> list[str]:
        return [line for line in self.stderr.split("\n") if line.strip()]


def run_cli(
    tmp_path: Path,
    data: bytes | None,
    *args: str,
    stdin: bytes | None = None,
    cwd: Path | None = None,
) -> Result:
    argv = [sys.executable, str(CLI.resolve())]
    if data is not None:
        log = tmp_path / "input.jsonl"
        log.write_bytes(data)
        argv.append(str(log))
    argv.extend(args)
    proc = subprocess.run(  # noqa: S603
        argv, input=stdin, capture_output=True, check=False, timeout=60, cwd=cwd
    )
    return Result(
        code=proc.returncode,
        stdout_bytes=proc.stdout,
        stdout=proc.stdout.decode("utf-8"),
        stderr=proc.stderr.decode("utf-8", errors="replace"),
    )


def jl(*records: dict[str, Any]) -> bytes:
    return "".join(json.dumps(r) + "\n" for r in records).encode("utf-8")


def rec(ts: str, **fields: Any) -> dict[str, Any]:
    return {"ts": ts, **fields}


T0 = "2026-01-01T00:00:00Z"
# 5000 digits: 10**4999 + 1.
HUGE = "1" + "0" * 4998 + "1"


# --------------------------------------------------------------------------
# Core behavior (not counted as edge cases)
# --------------------------------------------------------------------------


def test_group_by_with_default_percentiles(tmp_path: Path) -> None:
    data = jl(
        rec(T0, svc="api", ms=3),
        rec(T0, svc="db", ms=10),
        rec(T0, svc="api", ms=1.5),
        rec(T0, svc="api", ms=2),
    )
    res = run_cli(tmp_path, data, "--group-by", "svc", "--metric", "ms")
    assert res.code == 0, res.stderr
    assert res.stderr == ""
    rows = res.rows()
    assert rows == [
        {
            "group": "api",
            "count": 3,
            "min": "1.5",
            "max": "3",
            "sum": "6.5",
            "p50": "2",
            "p90": "3",
            "p99": "3",
        },
        {
            "group": "db",
            "count": 1,
            "min": "10",
            "max": "10",
            "sum": "10",
            "p50": "10",
            "p90": "10",
            "p99": "10",
        },
    ]
    assert list(rows[0]) == ["group", "count", "min", "max", "sum", "p50", "p90", "p99"]


def test_compact_output_format(tmp_path: Path) -> None:
    data = jl(
        rec(T0, svc="api", ms=3), rec(T0, svc="api", ms=1.5), rec(T0, svc="api", ms=2)
    )
    res = run_cli(
        tmp_path, data, "--group-by", "svc", "--metric", "ms", "--percentiles", "50,100"
    )
    assert res.code == 0, res.stderr
    assert res.stdout == (
        '{"group":"api","count":3,"min":"1.5","max":"3","sum":"6.5",'
        '"p50":"2","p100":"3"}\n'
    )


def test_no_group_by_gives_null_group_and_count_only(tmp_path: Path) -> None:
    data = jl(rec(T0, svc="a"), rec(T0, svc="b"), rec(T0))
    res = run_cli(tmp_path, data)
    assert res.code == 0, res.stderr
    assert res.rows() == [{"group": None, "count": 3}]


def test_where_filters_are_anded_and_match_strings_only(tmp_path: Path) -> None:
    data = jl(
        rec(T0, level="error", region="eu", note="a=b"),
        rec(T0, level="error", region="us", note="a=b"),
        rec(T0, level="info", region="eu", note="a=b"),
        rec(T0, level="error", region="eu", note="a"),
        rec(T0, level=5, region="eu", note="a=b"),
        rec(T0, region="eu", note="a=b"),
    )
    res = run_cli(
        tmp_path,
        data,
        "--where",
        "level=error",
        "--where",
        "region=eu",
        "--where",
        "note=a=b",
    )
    assert res.code == 0, res.stderr
    assert res.rows() == [{"group": None, "count": 1}]

    num = run_cli(tmp_path, jl(rec(T0, level=5)), "--where", "level=5")
    assert num.code == 1
    assert num.stdout == ""


def test_nearest_rank_is_not_interpolated(tmp_path: Path) -> None:
    data = jl(*(rec(T0, ms=v) for v in (4, 2, 3, 1)))
    res = run_cli(tmp_path, data, "--metric", "ms", "--percentiles", "25,50,75,90")
    assert res.code == 0, res.stderr
    row = res.rows()[0]
    assert (row["p25"], row["p50"], row["p75"], row["p90"]) == ("1", "2", "3", "4")


def test_simple_time_window(tmp_path: Path) -> None:
    data = jl(
        rec("2026-01-01T00:00:00Z"),
        rec("2026-01-01T00:30:00Z"),
        rec("2026-01-01T01:00:00Z"),
        rec("2026-01-01T02:00:00Z"),
    )
    res = run_cli(
        tmp_path,
        data,
        "--since",
        "2026-01-01T00:30:00Z",
        "--until",
        "2026-01-01T02:00:00Z",
    )
    assert res.code == 0, res.stderr
    assert res.rows() == [{"group": None, "count": 2}]


def test_reads_standard_input_with_dash(tmp_path: Path) -> None:
    data = jl(rec(T0, svc="x", ms=1), rec(T0, svc="x", ms=2))
    res = run_cli(
        tmp_path, None, "-", "--group-by", "svc", "--metric", "ms", stdin=data
    )
    assert res.code == 0, res.stderr
    assert res.rows()[0]["sum"] == "3"


# --------------------------------------------------------------------------
# Edge cases (counted in EDGE_CASES)
# --------------------------------------------------------------------------


@edge_case
def test_edge_empty_input_exits_1_silently(tmp_path: Path) -> None:
    res = run_cli(tmp_path, b"", "--metric", "ms")
    assert res.code == 1
    assert res.stdout == ""
    assert res.stderr == ""

    piped = run_cli(tmp_path, None, "-", stdin=b"")
    assert piped.code == 1
    assert piped.stdout == ""
    assert piped.stderr == ""


@edge_case
def test_edge_blank_lines_are_not_malformed(tmp_path: Path) -> None:
    res = run_cli(tmp_path, b"\n   \n\t\n\r\n \t\r\n")
    assert res.code == 1
    assert res.stdout == ""
    assert res.stderr == ""


@edge_case
def test_edge_all_lines_malformed_are_counted_on_stderr(tmp_path: Path) -> None:
    data = b'not json\n{"ts": "2026-01-01T00:00:00"}\n\n[1, 2]\n'
    res = run_cli(tmp_path, data)
    assert res.code == 1
    assert res.stdout == ""
    lines = res.stderr_lines()
    assert [line.split(":", 1)[0] for line in lines[:-1]] == [
        "line 1",
        "line 2",
        "line 4",
    ]
    assert lines[-1] == "malformed lines: 3"


@edge_case
def test_edge_malformed_structure_and_timestamps(tmp_path: Path) -> None:
    good = json.dumps(rec(T0, svc="api", ms=1)).encode()
    lines = [
        good,  # 1 ok
        b'{"ts": "2026-01-01T00:00:00Z", "svc": "api", "ms": 1',  # 2 bad JSON
        b'"2026-01-01T00:00:00Z"',  # 3 not an object
        b'{"svc": "api", "ms": 1}',  # 4 ts missing
        b'{"ts": 1767225600, "svc": "api", "ms": 1}',  # 5 ts not a string
        b'{"ts": "2026-01-01", "svc": "api", "ms": 1}',  # 6 date only (naive)
        b'{"ts": "2026-01-01T00:00:00", "svc": "api", "ms": 1}',  # 7 naive
        b'{"ts": "yesterday", "svc": "api", "ms": 1}',  # 8 unparsable
        b'{"ts": "2026-01-01T00:00:00Z", "svc": "caf\xe9", "ms": 1}',  # 9 bad UTF-8
        b'{"ts": "2026-01-01T00:00:00Z", "ms": 1}',  # 10 group missing
        b'{"ts": "2026-01-01T00:00:00Z", "svc": 7, "ms": 1}',  # 11 group not str
        good,  # 12 ok
        b'{"ts": "2026-01-01T00:00:00Z", "svc": "\\ud800", "ms": 1}',  # 13 lone
        b'{"ts": "2026-01-01T00:00:00Z", "svc": "api\\udc00", "ms": 1}',  # 14 lone
        b'{"ts": "2026-01-01T00:00:00Z", "svc": "\\ude00\\ud83d", "ms": 1}',  # 15
        # 16 ok: an unpaired surrogate outside the group field is harmless.
        b'{"ts": "2026-01-01T00:00:00Z", "svc": "api", "ms": 1, "note": "\\ud800"}',
    ]
    res = run_cli(
        tmp_path, b"\n".join(lines) + b"\n", "--group-by", "svc", "--metric", "ms"
    )
    assert res.code == 0, res.stderr
    assert res.rows() == [
        {
            "group": "api",
            "count": 3,
            "min": "1",
            "max": "1",
            "sum": "3",
            "p50": "1",
            "p90": "1",
            "p99": "1",
        }
    ]
    err = res.stderr_lines()
    assert [line.split(":", 1)[0] for line in err[:-1]] == [
        f"line {n}" for n in [*range(2, 12), 13, 14, 15]
    ]
    assert err[-1] == "malformed lines: 13"


@edge_case
def test_edge_metric_must_be_a_real_json_number(tmp_path: Path) -> None:
    lines = [
        b'{"ts": "2026-01-01T00:00:00Z", "ms": 5}',  # 1 ok
        b'{"ts": "2026-01-01T00:00:00Z", "ms": NaN}',  # 2
        b'{"ts": "2026-01-01T00:00:00Z", "ms": Infinity}',  # 3
        b'{"ts": "2026-01-01T00:00:00Z", "ms": -Infinity}',  # 4
        b'{"ts": "2026-01-01T00:00:00Z", "ms": true}',  # 5
        b'{"ts": "2026-01-01T00:00:00Z", "ms": "12"}',  # 6
        b'{"ts": "2026-01-01T00:00:00Z", "ms": null}',  # 7
        b'{"ts": "2026-01-01T00:00:00Z"}',  # 8
        b'{"ts": "2026-01-01T00:00:00Z", "ms": -2.5}',  # 9 ok
    ]
    res = run_cli(tmp_path, b"\n".join(lines), "--metric", "ms", "--percentiles", "50")
    assert res.code == 0, res.stderr
    assert res.rows() == [
        {
            "group": None,
            "count": 2,
            "min": "-2.5",
            "max": "5",
            "sum": "2.5",
            "p50": "-2.5",
        }
    ]
    err = res.stderr_lines()
    assert [line.split(":", 1)[0] for line in err[:-1]] == [
        f"line {n}" for n in range(2, 9)
    ]
    assert err[-1] == "malformed lines: 7"

    # Without --metric the same NaN-free lines are fine, but NaN is still bad JSON.
    plain = run_cli(tmp_path, b"\n".join(lines))
    assert plain.code == 0
    assert plain.rows() == [{"group": None, "count": 6}]
    assert plain.stderr_lines()[-1] == "malformed lines: 3"


@edge_case
def test_edge_p0_and_p100_are_min_and_max(tmp_path: Path) -> None:
    data = jl(*(rec(T0, ms=v) for v in (5, 3, 9, 1, 7)))
    res = run_cli(tmp_path, data, "--metric", "ms", "--percentiles", "0,100,0.5")
    assert res.code == 0, res.stderr
    assert res.rows() == [
        {
            "group": None,
            "count": 5,
            "min": "1",
            "max": "9",
            "sum": "25",
            "p0": "1",
            "p100": "9",
            "p0.5": "1",
        }
    ]


@edge_case
def test_edge_single_value_answers_every_percentile(tmp_path: Path) -> None:
    data = jl(rec(T0, svc="solo", ms=42.5))
    res = run_cli(
        tmp_path,
        data,
        "--group-by",
        "svc",
        "--metric",
        "ms",
        "--percentiles",
        "0,1,50,99.9,100",
    )
    assert res.code == 0, res.stderr
    assert res.rows() == [
        {
            "group": "solo",
            "count": 1,
            "min": "42.5",
            "max": "42.5",
            "sum": "42.5",
            "p0": "42.5",
            "p1": "42.5",
            "p50": "42.5",
            "p99.9": "42.5",
            "p100": "42.5",
        }
    ]


@edge_case
def test_edge_percentile_rank_is_exact(tmp_path: Path) -> None:
    rng = random.Random(1401)  # noqa: S311 - deterministic shuffle, not crypto
    hundred = list(range(1, 101))
    rng.shuffle(hundred)
    res = run_cli(
        tmp_path,
        jl(*(rec(T0, ms=v) for v in hundred)),
        "--metric",
        "ms",
        "--percentiles",
        "7,14,55,57",
    )
    assert res.code == 0, res.stderr
    row = res.rows()[0]
    assert (row["p7"], row["p14"], row["p55"], row["p57"]) == ("7", "14", "55", "57")

    thousand = list(range(1, 1001))
    rng.shuffle(thousand)
    res2 = run_cli(
        tmp_path,
        jl(*(rec(T0, ms=v) for v in thousand)),
        "--metric",
        "ms",
        "--percentiles",
        "16.1,32.2,64.9",
    )
    assert res2.code == 0, res2.stderr
    row2 = res2.rows()[0]
    assert (row2["p16.1"], row2["p32.2"], row2["p64.9"]) == ("161", "322", "649")


@edge_case
def test_edge_group_ties_sort_by_code_point(tmp_path: Path) -> None:
    order = ["beta", "alpha", "Ångström", "Alpha", "zeta", "beta", "alpha"]
    order += ["Ångström", "Alpha", "zeta", "zeta", "Zulu"]
    data = jl(*(rec(T0, svc=s) for s in order))
    res = run_cli(tmp_path, data, "--group-by", "svc")
    assert res.code == 0, res.stderr
    assert [(r["group"], r["count"]) for r in res.rows()] == [
        ("zeta", 3),
        ("Alpha", 2),
        ("alpha", 2),
        ("beta", 2),
        ("Ångström", 2),
        ("Zulu", 1),
    ]


@edge_case
def test_edge_window_across_dst_spring_forward(tmp_path: Path) -> None:
    # New York springs forward at 2026-03-08 07:00Z (02:00 -05:00 -> 03:00 -04:00).
    data = jl(
        rec("2026-03-08T01:30:00-05:00"),  # 06:30Z  before since
        rec("2026-03-08T01:59:59-05:00"),  # 06:59:59Z kept
        rec("2026-03-08T03:00:00-04:00"),  # 07:00Z  kept
        rec("2026-03-08T07:15:00Z"),  # 07:15Z  kept
        rec("2026-03-08T03:30:00-04:00"),  # 07:30Z  == until, excluded
        rec("2026-03-08T04:00:00-04:00"),  # 08:00Z  after
    )
    res = run_cli(
        tmp_path,
        data,
        "--since",
        "2026-03-08T01:45:00-05:00",
        "--until",
        "2026-03-08T07:30:00Z",
    )
    assert res.code == 0, res.stderr
    assert res.rows() == [{"group": None, "count": 3}]


@edge_case
def test_edge_window_across_dst_fall_back(tmp_path: Path) -> None:
    # New York falls back at 2026-11-01 06:00Z; 01:30 local happens twice.
    data = jl(
        rec("2026-11-01T01:30:00-04:00", svc="w"),  # 05:30Z kept
        rec("2026-11-01T01:10:00-05:00", svc="w"),  # 06:10Z after until
        rec("2026-11-01T01:30:00-05:00", svc="w"),  # 06:30Z after until
        rec("2026-11-01T00:59:00-04:00", svc="w"),  # 04:59Z before since
    )
    res = run_cli(
        tmp_path,
        data,
        "--since",
        "2026-11-01T01:00:00-04:00",
        "--until",
        "2026-11-01T01:45:00-04:00",
        "--group-by",
        "svc",
    )
    assert res.code == 0, res.stderr
    assert res.rows() == [{"group": "w", "count": 1}]


@edge_case
def test_edge_window_bounds_compare_instants_not_text(tmp_path: Path) -> None:
    data = jl(
        rec("2026-01-01T01:00:00+01:00"),  # == since (00:00Z), inclusive
        rec("2025-12-31T23:59:59Z"),  # just before since
        rec("2025-12-31T20:59:59-05:00"),  # 01:59:59Z kept
        rec("2026-01-01T03:00:00+01:00"),  # == until (02:00Z), exclusive
        rec("2026-01-01T00:30:00.250000+00:00"),  # kept
    )
    res = run_cli(
        tmp_path,
        data,
        "--since",
        "2026-01-01T00:00:00Z",
        "--until",
        "2026-01-01T02:00:00+00:00",
    )
    assert res.code == 0, res.stderr
    assert res.rows() == [{"group": None, "count": 3}]


@edge_case
def test_edge_crlf_lines_and_line_numbers(tmp_path: Path) -> None:
    data = (
        b'{"ts": "2026-01-01T00:00:00Z", "svc": "api", "ms": 2}\r\n'
        b"\r\n"
        b'{"ts": "2026-01-01T00:00:00Z", "svc": "api", "ms": 4}\r\n'
        b'{"ts": "2026-01-01T00:00:00Z", "svc": "api"}\r\n'
        b'{"ts": "2026-01-01T00:00:00Z", "svc": "db", "ms": 1}\r\n'
    )
    res = run_cli(tmp_path, data, "--group-by", "svc", "--metric", "ms")
    assert res.code == 0, res.stderr
    assert [(r["group"], r["count"], r["sum"]) for r in res.rows()] == [
        ("api", 2, "6"),
        ("db", 1, "1"),
    ]
    err = res.stderr_lines()
    assert len(err) == 2
    assert err[0].startswith("line 4: ")
    assert err[1] == "malformed lines: 1"


@edge_case
def test_edge_last_line_without_newline(tmp_path: Path) -> None:
    body = (
        b'{"ts": "2026-01-01T00:00:00Z", "ms": 1}\n'
        b'{"ts": "2026-01-01T00:00:00Z", "ms": 2}'
    )
    res = run_cli(tmp_path, body, "--metric", "ms")
    assert res.code == 0, res.stderr
    assert res.rows()[0]["count"] == 2
    assert res.rows()[0]["sum"] == "3"
    assert res.stderr == ""

    crlf_tail = body.replace(b"\n", b"\r\n") + b"\r"
    res2 = run_cli(tmp_path, crlf_tail, "--metric", "ms")
    assert res2.code == 0, res2.stderr
    assert res2.rows()[0]["count"] == 2
    assert res2.stderr == ""

    lone = run_cli(
        tmp_path, b'{"ts": "2026-01-01T00:00:00Z", "ms": 7.25}', "--metric", "ms"
    )
    assert lone.code == 0, lone.stderr
    assert lone.rows()[0]["max"] == "7.25"


@edge_case
def test_edge_unicode_field_names_and_values(tmp_path: Path) -> None:
    lines = [
        '{"ts": "2026-01-01T00:00:00Z", "服务": "検索", '
        '"région": "Île-de-France", "délai": 3}',
        '{"ts": "2026-01-01T00:00:00Z", "\\u670d\\u52a1": "\\u691c\\u7d22", '
        '"r\\u00e9gion": "\\u00cele-de-France", "d\\u00e9lai": 5}',
        '{"ts": "2026-01-01T00:00:00Z", "服务": "検索", '
        '"région": "Bretagne", "délai": 100}',
        '{"ts": "2026-01-01T00:00:00Z", "服务": "café ☕", '
        '"région": "Île-de-France", "délai": 1}',
        # A surrogate pair escape is one character (U+1F600), same as raw text.
        '{"ts": "2026-01-01T00:00:00Z", "服务": "\\ud83d\\ude00", '
        '"région": "Île-de-France", "délai": 7}',
        '{"ts": "2026-01-01T00:00:00Z", "服务": "😀", '
        '"région": "Île-de-France", "délai": 2}',
    ]
    data = ("\n".join(lines) + "\n").encode("utf-8")
    res = run_cli(
        tmp_path,
        data,
        "--group-by",
        "服务",
        "--where",
        "région=Île-de-France",
        "--metric",
        "délai",
        "--percentiles",
        "50",
    )
    assert res.code == 0, res.stderr
    assert res.rows() == [
        {"group": "検索", "count": 2, "min": "3", "max": "5", "sum": "8", "p50": "3"},
        {"group": "😀", "count": 2, "min": "2", "max": "7", "sum": "9", "p50": "2"},
        {
            "group": "café ☕",
            "count": 1,
            "min": "1",
            "max": "1",
            "sum": "1",
            "p50": "1",
        },
    ]
    assert "検索".encode() in res.stdout_bytes
    assert "café ☕".encode() in res.stdout_bytes
    assert "😀".encode() in res.stdout_bytes
    assert b"\\u" not in res.stdout_bytes


@edge_case
def test_edge_unicode_line_separators_are_not_line_breaks(tmp_path: Path) -> None:
    lines = [
        '{"ts": "2026-01-01T00:00:00Z", "svc": "a", "msg": "one\u2028two"}',
        '{"ts": "2026-01-01T00:00:00Z", "svc": "a", "msg": "para\u2029graph"}',
        '{"ts": "2026-01-01T00:00:00Z", "svc": "a", "msg": "next\u0085line"}',
        '{"ts": "2026-01-01T00:00:00Z", "svc": "b\u2028c"}',
    ]
    data = ("\n".join(lines) + "\n").encode("utf-8")
    res = run_cli(tmp_path, data, "--group-by", "svc")
    assert res.code == 0, res.stderr
    assert res.stderr == ""
    assert res.rows() == [{"group": "a", "count": 3}, {"group": "b\u2028c", "count": 1}]


@edge_case
def test_edge_numbers_beyond_float_precision(tmp_path: Path) -> None:
    lines = [
        '{"ts": "2026-01-01T00:00:00Z", "g": "big", "v": 9007199254740993}',
        '{"ts": "2026-01-01T00:00:00Z", "g": "big", '
        '"v": 12345678901234567890.123456789012}',
        '{"ts": "2026-01-01T00:00:00Z", "g": "big", "v": 1}',
        '{"ts": "2026-01-01T00:00:00Z", "g": "fine", "v": 0.1}',
        '{"ts": "2026-01-01T00:00:00Z", "g": "fine", "v": 0.2}',
        '{"ts": "2026-01-01T00:00:00Z", "g": "fine", "v": 1e-7}',
        '{"ts": "2026-01-01T00:00:00Z", "g": "fine", "v": 2.50}',
        '{"ts": "2026-01-01T00:00:00Z", "g": "zeros", "v": 1.50}',
        '{"ts": "2026-01-01T00:00:00Z", "g": "zeros", "v": 2.50}',
        '{"ts": "2026-01-01T00:00:00Z", "g": "zeros", "v": 3E+2}',
        # Integers longer than 4300 digits are valid JSON numbers too.
        f'{{"ts": "2026-01-01T00:00:00Z", "g": "huge", "v": {HUGE}}}',
        '{"ts": "2026-01-01T00:00:00Z", "g": "huge", "v": 0.5}',
    ]
    # ... and in a field that is not the metric, the line is still valid.
    lines[3] = lines[3][:-1] + f', "id": {"7" * 5000}}}'
    data = ("\n".join(lines) + "\n").encode("utf-8")
    res = run_cli(
        tmp_path, data, "--group-by", "g", "--metric", "v", "--percentiles", "50"
    )
    assert res.code == 0, res.stderr
    assert res.rows() == [
        {
            "group": "fine",
            "count": 4,
            "min": "0.0000001",
            "max": "2.50",
            "sum": "2.8000001",
            "p50": "0.1",
        },
        {
            "group": "big",
            "count": 3,
            "min": "1",
            "max": "12345678901234567890.123456789012",
            "sum": "12354686100489308884.123456789012",
            "p50": "9007199254740993",
        },
        {
            "group": "zeros",
            "count": 3,
            "min": "1.50",
            "max": "300",
            "sum": "304.00",
            "p50": "2.50",
        },
        {
            "group": "huge",
            "count": 2,
            "min": "0.5",
            "max": HUGE,
            "sum": HUGE[:-1] + "1.5",
            "p50": "0.5",
        },
    ]
    assert res.stderr == ""


@edge_case
def test_edge_command_line_rules_and_usage_errors(tmp_path: Path) -> None:
    data = jl(rec(T0, svc="api", ms=1))
    bad_invocations: list[tuple[str, ...]] = [
        ("--since", "2026-01-01T00:00:00"),  # naive
        ("--until", "not-a-time"),
        ("--since", "2026-01-02T00:00:00Z", "--until", "2026-01-01T00:00:00Z"),
        ("--since", "2026-01-01T00:00:00Z", "--until", "2026-01-01T01:00:00+01:00"),
        ("--metric", "ms", "--percentiles", "101"),
        ("--metric", "ms", "--percentiles", "50,abc"),
        ("--metric", "ms", "--percentiles", "50,,90"),
        ("--metric", "ms", "--percentiles", "-1"),
        ("--metric", "ms", "--percentiles", "50,50.0"),
        ("--percentiles", "50"),
        ("--where", "svc"),
        ("--where", "=api"),
        ("--no-such-option",),
        ("--group", "svc"),  # abbreviation of --group-by
        ("--metric", "ms", "--percent", "50"),  # abbreviation of --percentiles
        ("--metric",),  # option without its value
        ("second.jsonl",),  # two INPUT arguments
        ("--metric", "ms", "--percentiles", ""),  # empty item
        ("--metric", "ms", "--percentiles="),  # empty item, inline form
    ]
    for extra in bad_invocations:
        res = run_cli(tmp_path, data, *extra)
        assert res.code == 2, (extra, res.code, res.stderr)
        assert res.stdout == "", extra
        assert res.stderr.strip() != "", extra

    # --opt=VALUE is the same as --opt VALUE.
    inline = run_cli(
        tmp_path, data, "--group-by=svc", "--metric=ms", "--percentiles=50"
    )
    assert inline.code == 0, inline.stderr
    assert inline.rows() == [
        {"group": "api", "count": 1, "min": "1", "max": "1", "sum": "1", "p50": "1"}
    ]

    # A repeated option (other than --where) takes its last value.
    repeated = run_cli(
        tmp_path,
        jl(rec(T0, svc="api", ms=1), rec(T0, svc="db", ms=2)),
        "--metric",
        "nope",
        "--metric=ms",
        "--percentiles=90",
        "--percentiles",
        "50",
        "--group-by",
        "ms",
        "--group-by=svc",
        "--since",
        "2027-01-01T00:00:00Z",
        "--since",
        "2025-01-01T00:00:00Z",
    )
    assert repeated.code == 0, repeated.stderr
    assert repeated.rows() == [
        {"group": "api", "count": 1, "min": "1", "max": "1", "sum": "1", "p50": "1"},
        {"group": "db", "count": 1, "min": "2", "max": "2", "sum": "2", "p50": "2"},
    ]

    # A value is the next argument even when it starts with "-".
    dash_fields = jl(
        {"ts": T0, "-x": "1", "-delta": 4},
        {"ts": T0, "-x": "2", "-delta": 6},
        {"ts": T0, "-x": "1", "-delta": 5},
    )
    dash_value = run_cli(
        tmp_path,
        dash_fields,
        "--where",
        "-x=1",
        "--metric",
        "-delta",
        "--percentiles",
        "50",
    )
    assert dash_value.code == 0, dash_value.stderr
    assert dash_value.rows() == [
        {"group": None, "count": 2, "min": "4", "max": "5", "sum": "9", "p50": "4"}
    ]

    # "--" ends the options, so an INPUT whose name starts with "-" can be read.
    (tmp_path / "-dash.jsonl").write_bytes(jl(rec(T0, svc="x"), rec(T0, svc="x")))
    dashed = run_cli(
        tmp_path, None, "--group-by", "svc", "--", "-dash.jsonl", cwd=tmp_path
    )
    assert dashed.code == 0, dashed.stderr
    assert dashed.rows() == [{"group": "x", "count": 2}]
    as_option = run_cli(tmp_path, None, "-dash.jsonl", cwd=tmp_path)
    assert as_option.code == 2
    assert as_option.stdout == ""

    missing = run_cli(tmp_path, None, str(tmp_path / "does-not-exist.jsonl"))
    assert missing.code == 2
    assert missing.stdout == ""
    assert missing.stderr.strip() != ""

    no_input = run_cli(tmp_path, None)
    assert no_input.code == 2
    assert no_input.stdout == ""


@edge_case
def test_edge_exit_code_1_when_everything_filtered_out(tmp_path: Path) -> None:
    data = jl(
        rec("2026-01-01T00:00:00Z", svc="api"), rec("2026-01-02T00:00:00Z", svc="db")
    )
    late = run_cli(tmp_path, data, "--since", "2027-01-01T00:00:00Z")
    assert late.code == 1
    assert late.stdout == ""
    assert late.stderr == ""

    nomatch = run_cli(tmp_path, data, "--where", "svc=web", "--group-by", "svc")
    assert nomatch.code == 1
    assert nomatch.stdout == ""

    # Malformed lines plus one kept record still succeed.
    mixed = data + b"garbage\n"
    ok = run_cli(tmp_path, mixed, "--group-by", "svc")
    assert ok.code == 0
    assert ok.rows() == [{"group": "api", "count": 1}, {"group": "db", "count": 1}]
    assert ok.stderr_lines() == [ok.stderr_lines()[0], "malformed lines: 1"]
    assert ok.stderr_lines()[0].startswith("line 3: ")


@edge_case
def test_edge_standard_input_is_read_as_raw_bytes(tmp_path: Path) -> None:
    # The same line rules hold for "-" as for a file: split on b"\n" only,
    # drop one trailing b"\r", decode each line as UTF-8 on its own.
    lines = [
        b'{"ts": "2026-01-01T00:00:00Z", "svc": "a", "ms": 1}\r',  # 1 ok (CRLF)
        b'{"ts": "2026-01-01T00:00:00Z",\r "svc": "a", "ms": 2}',  # 2 ok: CR is space
        # 3 malformed: a lone CR does not end a line, so this is two values.
        b'{"ts": "2026-01-01T00:00:00Z", "svc": "a", "ms": 3}\r'
        b'{"ts": "2026-01-01T00:00:00Z", "svc": "a", "ms": 4}',
        b'{"ts": "2026-01-01T00:00:00Z", "svc": "caf\xc3\xa9", "ms": 5}',  # 4 ok
        b'{"ts": "2026-01-01T00:00:00Z", "svc": "caf\xe9", "ms": 6}',  # 5 bad UTF-8
        b"\r",  # 6 blank once its CR is removed
        '{"ts": "2026-01-01T00:00:00Z", "svc": "a b\u0085", "ms": 7}'.encode(),  # 7
        b'{"ts": "2026-01-01T00:00:00Z", "svc": "a", "ms": 8}\r\r',  # 8 ok: CR is space
        b"\x0c",  # 9 form feed: not blank, not JSON
        b"\xc2\xa0",  # 10 no-break space: not blank, not JSON
        b" \t ",  # 11 blank
        b'{"ts": "2026-01-01T00:00:00Z", "svc": "a", "ms": 9}\r',  # 12 ok, no final LF
    ]
    res = run_cli(
        tmp_path,
        None,
        "-",
        "--group-by",
        "svc",
        "--metric",
        "ms",
        "--percentiles",
        "50",
        stdin=b"\n".join(lines),
    )
    assert res.code == 0, res.stderr
    assert res.rows() == [
        {"group": "a", "count": 4, "min": "1", "max": "9", "sum": "20", "p50": "2"},
        {
            "group": "a b\u0085",
            "count": 1,
            "min": "7",
            "max": "7",
            "sum": "7",
            "p50": "7",
        },
        {"group": "café", "count": 1, "min": "5", "max": "5", "sum": "5", "p50": "5"},
    ]
    err = res.stderr_lines()
    assert [line.split(":", 1)[0] for line in err[:-1]] == [
        f"line {n}" for n in (3, 5, 9, 10)
    ]
    assert err[-1] == "malformed lines: 4"


# --------------------------------------------------------------------------
# Large input under the prompt's memory limit (128 MiB of address space)
# --------------------------------------------------------------------------

MIB = 1 << 20
MEMORY_LIMIT = 128 * MIB
BIG_LOG_BYTES = 200 * MIB
BIG_PERCENTILES = ("0", "50", "99.9", "100")
BIG_SINCE_S = 1800  # 2026-01-01T00:30:00Z
BIG_UNTIL_S = 46800  # 2026-01-01T13:00:00Z
BIG_ARGS = (
    "--group-by",
    "svc",
    "--metric",
    "ms",
    "--percentiles",
    ",".join(BIG_PERCENTILES),
    "--since",
    "2026-01-01T00:30:00Z",
    "--until",
    "2026-01-01T08:00:00-05:00",
)
BIG_OFFSETS_MIN = (0, 0, -300, 330)
EXACT = Context(prec=MAX_PREC, Emax=MAX_EMAX, Emin=MIN_EMIN)
FEED_STDIN = (
    "import shutil, sys\n"
    "with open(sys.argv[1], 'rb') as src:\n"
    "    shutil.copyfileobj(src, sys.stdout.buffer, 1 << 20)\n"
)


@dataclass
class BigLog:
    path: Path
    rows: list[dict[str, Any]]
    malformed: list[int]


def _big_ts(i: int) -> str:
    offset = BIG_OFFSETS_MIN[i % len(BIG_OFFSETS_MIN)]
    hh, mm, ss = i // 3600, i // 60 % 60, i % 60
    local = hh * 60 + mm + offset
    day, minute = divmod(local, 24 * 60)
    frac = f".{i % 1000:03d}" if i % 7 == 0 else ""
    if offset == 0:
        zone = "Z" if i % 4 == 0 else "+00:00"
    else:
        sign = "+" if offset > 0 else "-"
        zone = f"{sign}{abs(offset) // 60:02d}:{abs(offset) % 60:02d}"
    date = "2026-01-01" if day == 0 else "2025-12-31"
    return f"{date}T{minute // 60:02d}:{minute % 60:02d}:{ss:02d}{frac}{zone}"


def _money(n: int) -> str:
    sign = "-" if n < 0 else ""
    return f"{sign}{abs(n) // 100}.{abs(n) % 100:02d}"


def _big_prefix(i: int, svc: str, ms: str) -> bytes:
    return (
        f'{{"ts": "{_big_ts(i)}", "svc": {json.dumps(svc, ensure_ascii=False)}, '
        f'"ms": {ms}, "pad": "'
    ).encode()


def _write_big_log(path: Path) -> BigLog:
    """Write ~200 MiB of mostly long lines, tracking the expected result.

    Every MiB boundary of the file lands on something a careless reader might
    split wrongly: a CR just before its LF, an LF, or a multi-byte UTF-8
    character cut in two. Some lines are 1 MiB long.
    """
    rng = random.Random(1414)  # noqa: S311 - deterministic data, not crypto
    groups: dict[str, list[Decimal]] = {}
    malformed: list[int] = []
    out: list[bytes] = []
    offset = 0
    number = 0
    i = 0
    feature = 0
    with path.open("wb") as handle:
        while offset < BIG_LOG_BYTES:
            i += 1
            roll = rng.random()
            svc = "api" if roll < 0.5 else ("db" if roll < 0.8 else "検索")
            ms = _money(rng.randint(-5000, 2_000_000))
            bad = i % 997 == 0 or i % 1999 == 5
            ms_field = f'"{ms}"' if i % 997 == 0 else ms
            prefix = _big_prefix(i, svc, ms_field)
            to_boundary = MIB - offset % MIB
            if 512 <= to_boundary <= 16384 and not bad:
                kind = feature % 4
                feature += 1
                head = to_boundary - len(prefix)
                if kind == 0:  # CR is the last byte before the boundary
                    line = prefix + b"x" * (head - 3) + b'"}\r\n'
                elif kind == 1:  # LF is the last byte before the boundary
                    line = prefix + b"x" * (head - 3) + b'"}\n'
                elif kind == 2:  # "é" straddles the boundary
                    line = prefix + b"x" * (head - 1) + "é".encode() + b'x"}\n'
                else:  # U+2028 straddles the boundary
                    line = prefix + b"x" * (head - 2) + " ".encode() + b'"}\r\n'
            else:
                size = MIB - 4096 if i % 4001 == 2 else rng.randint(2000, 6000)
                pad = b"x" * size
                if i % 1999 == 5:
                    pad = pad[:100] + b"\xff" + pad[100:]
                end = b'"}\r\n' if i % 3 == 0 else b'"}\n'
                line = prefix + pad + end
            assert len(line) <= MIB
            number += 1
            if bad:
                malformed.append(number)
            elif BIG_SINCE_S <= i < BIG_UNTIL_S:
                groups.setdefault(svc, []).append(Decimal(ms))
            out.append(line)
            offset += len(line)
            if i % 1499 == 0:
                blank = b" \t\r\n" if i % 2 else b"\n"
                number += 1
                out.append(blank)
                offset += len(blank)
            if len(out) >= 512:
                handle.write(b"".join(out))
                out.clear()
        # The last line has no final newline.
        tail = _big_prefix(i + 1, "db", "1.00") + b'x"}'
        out.append(tail)
        number += 1
        if BIG_SINCE_S <= i + 1 < BIG_UNTIL_S:
            groups.setdefault("db", []).append(Decimal("1.00"))
        handle.write(b"".join(out))
    return BigLog(path, _expected_rows(groups), malformed)


def _expected_rows(groups: dict[str, list[Decimal]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for key, values in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        ordered = sorted(values)
        total = Decimal(0)
        for value in ordered:
            total = EXACT.add(total, value)
        row: dict[str, Any] = {
            "group": key,
            "count": len(ordered),
            "min": format(ordered[0], "f"),
            "max": format(ordered[-1], "f"),
            "sum": format(total, "f"),
        }
        for label in BIG_PERCENTILES:
            rank = max(1, math.ceil(Fraction(label) * len(ordered) / 100))
            row[f"p{label}"] = format(ordered[rank - 1], "f")
        rows.append(row)
    return rows


@pytest.fixture(scope="module")
def big_log(tmp_path_factory: pytest.TempPathFactory) -> Iterator[BigLog]:
    path = tmp_path_factory.mktemp("big") / "big.jsonl"
    log = _write_big_log(path)
    assert path.stat().st_size > BIG_LOG_BYTES
    yield log
    path.unlink()


def _limit_memory() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))


def run_limited(args: list[str], stdin: Any = subprocess.DEVNULL) -> Result:
    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, str(CLI.resolve()), *args],
        stdin=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        preexec_fn=_limit_memory,
    )
    if stdin is not subprocess.DEVNULL:
        stdin.close()  # the child owns the read end now
    try:
        out, err = proc.communicate(timeout=60)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise
    return Result(
        code=proc.returncode,
        stdout_bytes=out,
        stdout=out.decode("utf-8"),
        stderr=err.decode("utf-8", errors="replace"),
    )


def _check_big_result(res: Result, log: BigLog) -> None:
    assert res.code == 0, res.stderr[-2000:]
    assert res.rows() == log.rows
    err = res.stderr_lines()
    assert [line.split(":", 1)[0] for line in err[:-1]] == [
        f"line {n}" for n in log.malformed
    ]
    assert err[-1] == f"malformed lines: {len(log.malformed)}"


@edge_case
def test_edge_large_file_within_memory_limit(big_log: BigLog) -> None:
    res = run_limited([str(big_log.path), *BIG_ARGS])
    _check_big_result(res, big_log)


@edge_case
def test_edge_large_standard_input_within_memory_limit(big_log: BigLog) -> None:
    feeder = subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", FEED_STDIN, str(big_log.path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    try:
        res = run_limited(["-", *BIG_ARGS], stdin=feeder.stdout)
    finally:
        try:
            feeder.wait(timeout=60)
        except subprocess.TimeoutExpired:
            feeder.kill()
            feeder.wait()
    _check_big_result(res, big_log)
