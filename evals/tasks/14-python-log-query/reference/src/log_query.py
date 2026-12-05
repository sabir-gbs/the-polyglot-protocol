"""Query JSON Lines logs: validate, filter, group, and summarize a metric.

Every non-blank line is validated before any filtering. Kept records are
grouped, and an optional numeric metric is summarized with exact decimal
arithmetic and exact nearest-rank percentiles.

Exit codes: 0 when at least one group is printed, 1 when no record is kept,
2 for usage errors.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import MAX_EMAX, MAX_PREC, MIN_EMIN, Context, Decimal
from fractions import Fraction
from typing import BinaryIO, NoReturn

EXIT_OK = 0
EXIT_NO_RECORDS = 1
EXIT_USAGE = 2
DEFAULT_PERCENTILES = "50,90,99"
PERCENTILE_RE = re.compile(r"[0-9]+(?:\.[0-9]+)?")
BLANK_BYTES = b" \t"
# Wide enough that adding any two finite decimals is exact (no rounding).
EXACT_CONTEXT = Context(prec=MAX_PREC, Emax=MAX_EMAX, Emin=MIN_EMIN)


class UsageError(Exception):
    """Raised for invalid command-line input (exit code 2)."""


class MalformedLineError(Exception):
    """Raised when one input line fails validation; the message is the reason."""


@dataclass(frozen=True)
class Query:
    """Validated command-line query.

    Attributes:
        since: Inclusive lower bound, timezone-aware, or None.
        until: Exclusive upper bound, timezone-aware, or None.
        where: ``(field, value)`` pairs that must all match string fields.
        group_by: Field whose string value names the group, or None.
        metric: Numeric field to summarize, or None.
        percentiles: ``(label, exact value)`` pairs in command-line order.
    """

    since: datetime | None
    until: datetime | None
    where: tuple[tuple[str, str], ...]
    group_by: str | None
    metric: str | None
    percentiles: tuple[tuple[str, Fraction], ...]


@dataclass
class Group:
    """Running state for one output group."""

    count: int = 0
    values: list[Decimal] = field(default_factory=list)


class _Parser(argparse.ArgumentParser):
    """Argument parser that raises ``UsageError`` instead of exiting."""

    def error(self, message: str) -> NoReturn:
        raise UsageError(message)


def _build_parser() -> _Parser:
    parser = _Parser(prog="log_query", add_help=True)
    parser.add_argument("input", help="JSON Lines file, or - for stdin")
    parser.add_argument("--since", help="inclusive start (aware ISO-8601)")
    parser.add_argument("--until", help="exclusive end (aware ISO-8601)")
    parser.add_argument("--where", action="append", default=[], metavar="FIELD=VALUE")
    parser.add_argument("--group-by", dest="group_by", metavar="FIELD")
    parser.add_argument("--metric", metavar="FIELD")
    parser.add_argument("--percentiles", metavar="LIST")
    return parser


def parse_aware_timestamp(text: str) -> datetime | None:
    """Parse an ISO-8601 timestamp that must carry a UTC offset.

    Args:
        text: Candidate timestamp text.

    Returns:
        Aware ``datetime``, or None when unparsable or naive.

    Raises:
        None.

    Time complexity:
        O(len(text)).

    Space complexity:
        O(1).
    """
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _parse_bound(name: str, raw: str | None) -> datetime | None:
    if raw is None:
        return None
    parsed = parse_aware_timestamp(raw)
    if parsed is None:
        msg = f"--{name} must be an ISO-8601 timestamp with a UTC offset: {raw!r}"
        raise UsageError(msg)
    return parsed


def parse_percentiles(raw: str) -> tuple[tuple[str, Fraction], ...]:
    """Parse a comma-separated percentile list into exact values.

    Args:
        raw: Text such as ``"50,90,99.9"``.

    Returns:
        ``(label, value)`` pairs in input order; label is ``p`` + the item.

    Raises:
        UsageError: On an empty, non-numeric, out-of-range, or duplicate item.

    Time complexity:
        O(len(raw)).

    Space complexity:
        O(k) for k items.
    """
    result: list[tuple[str, Fraction]] = []
    seen: set[Fraction] = set()
    for item in raw.split(","):
        if PERCENTILE_RE.fullmatch(item) is None:
            msg = f"invalid percentile {item!r}: expected a number from 0 to 100"
            raise UsageError(msg)
        value = Fraction(item)
        if value > 100:
            msg = f"percentile {item!r} is above 100"
            raise UsageError(msg)
        if value in seen:
            msg = f"duplicate percentile {item!r}"
            raise UsageError(msg)
        seen.add(value)
        result.append((f"p{item}", value))
    return tuple(result)


def _parse_where(items: Iterable[str]) -> tuple[tuple[str, str], ...]:
    pairs: list[tuple[str, str]] = []
    for item in items:
        key, sep, value = item.partition("=")
        if not sep or not key:
            msg = f"--where expects FIELD=VALUE with a non-empty FIELD: {item!r}"
            raise UsageError(msg)
        pairs.append((key, value))
    return tuple(pairs)


def parse_query(argv: Sequence[str]) -> tuple[str, Query]:
    """Validate the command line into an input path and a ``Query``.

    Args:
        argv: Arguments without the program name.

    Returns:
        Tuple of ``(input path or "-", query)``.

    Raises:
        UsageError: On any invalid argument combination.

    Time complexity:
        O(len(argv)).

    Space complexity:
        O(len(argv)).
    """
    args = _build_parser().parse_args(list(argv))
    since = _parse_bound("since", args.since)
    until = _parse_bound("until", args.until)
    if since is not None and until is not None and since >= until:
        msg = "--since must be earlier than --until"
        raise UsageError(msg)
    if args.percentiles is not None and args.metric is None:
        msg = "--percentiles requires --metric"
        raise UsageError(msg)
    percentiles: tuple[tuple[str, Fraction], ...] = ()
    if args.metric is not None:
        percentiles = parse_percentiles(args.percentiles or DEFAULT_PERCENTILES)
    query = Query(
        since=since,
        until=until,
        where=_parse_where(args.where),
        group_by=args.group_by,
        metric=args.metric,
        percentiles=percentiles,
    )
    return str(args.input), query


def _reject_constant(name: str) -> Decimal:
    # json accepts NaN/Infinity by default; strict JSON does not.
    msg = f"non-standard JSON constant {name}"
    raise ValueError(msg)


def decode_line(raw: bytes, query: Query) -> tuple[datetime, dict[str, object]]:
    """Validate one non-blank line and return its timestamp and object.

    Args:
        raw: Line bytes without the line terminator.
        query: Active query (decides group and metric checks).

    Returns:
        Tuple of ``(aware timestamp, decoded object)``. JSON numbers with a
        fraction or exponent decode to ``Decimal``; integers stay ``int``.

    Raises:
        MalformedLineError: When any validation rule fails.

    Time complexity:
        O(len(raw)).

    Space complexity:
        O(len(raw)).
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise MalformedLineError("invalid UTF-8") from exc
    try:
        obj: object = json.loads(
            text, parse_float=Decimal, parse_constant=_reject_constant
        )
    except (ValueError, RecursionError) as exc:
        raise MalformedLineError(f"invalid JSON ({exc})") from exc
    if not isinstance(obj, dict):
        raise MalformedLineError("not a JSON object")
    ts_raw = obj.get("ts")
    if not isinstance(ts_raw, str):
        raise MalformedLineError("ts is missing or not a string")
    ts = parse_aware_timestamp(ts_raw)
    if ts is None:
        raise MalformedLineError(f"ts is not a timestamp with a UTC offset: {ts_raw!r}")
    if query.group_by is not None and not isinstance(obj.get(query.group_by), str):
        raise MalformedLineError(
            f"group field {query.group_by!r} missing or not a string"
        )
    if query.metric is not None and metric_value(obj, query.metric) is None:
        raise MalformedLineError(f"metric {query.metric!r} missing or not a number")
    return ts, obj


def metric_value(obj: dict[str, object], name: str) -> Decimal | None:
    """Return the field as an exact ``Decimal``, or None if it is not a number.

    Booleans are excluded even though ``bool`` subclasses ``int``.
    """
    value = obj.get(name)
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, Decimal):
        return value
    return None


def record_matches(ts: datetime, obj: dict[str, object], query: Query) -> bool:
    """Apply the time window (as instants) and every ``--where`` filter."""
    if query.since is not None and ts < query.since:
        return False
    if query.until is not None and ts >= query.until:
        return False
    return all(obj.get(key) == value for key, value in query.where)


def iter_lines(stream: BinaryIO) -> Iterable[tuple[int, bytes]]:
    """Yield ``(line number, bytes)`` split on ``\\n`` only, minus one ``\\r``.

    Binary iteration splits on b"\\n" alone, so U+2028 and friends inside
    JSON strings never break a line. A missing final newline is fine.
    """
    for number, raw in enumerate(stream, start=1):
        line = raw[:-1] if raw.endswith(b"\n") else raw
        if line.endswith(b"\r"):
            line = line[:-1]
        yield number, line


def nearest_rank(sorted_values: Sequence[Decimal], percentile: Fraction) -> Decimal:
    """Return the nearest-rank percentile of non-empty ascending values.

    Args:
        sorted_values: Values sorted ascending; must not be empty.
        percentile: Exact percentile from 0 to 100.

    Returns:
        ``v[max(1, ceil(p * n / 100))]`` using 1-based indexing.

    Raises:
        None.

    Time complexity:
        O(1).

    Space complexity:
        O(1).
    """
    n = len(sorted_values)
    rank = max(1, math.ceil(percentile * n / 100))
    return sorted_values[rank - 1]


def exact_sum(values: Iterable[Decimal]) -> Decimal:
    """Sum decimals with no rounding, keeping decimal trailing zeros."""
    total = Decimal(0)
    for value in values:
        total = EXACT_CONTEXT.add(total, value)
    return total


def render_decimal(value: Decimal) -> str:
    """Render a decimal in plain positional notation (no exponent)."""
    return format(value, "f")


def summarize(key: str | None, group: Group, query: Query) -> dict[str, object]:
    """Build the ordered output object for one group."""
    row: dict[str, object] = {"group": key, "count": group.count}
    if query.metric is None:
        return row
    ordered = sorted(group.values)
    row["min"] = render_decimal(ordered[0])
    row["max"] = render_decimal(ordered[-1])
    row["sum"] = render_decimal(exact_sum(ordered))
    for label, percentile in query.percentiles:
        row[label] = render_decimal(nearest_rank(ordered, percentile))
    return row


def aggregate(
    stream: BinaryIO, query: Query, stderr: BinaryIO
) -> dict[str | None, Group]:
    """Validate, filter, and group every line; report malformed lines.

    Args:
        stream: Binary input stream.
        query: Validated query.
        stderr: Binary stream for per-line reports and the summary line.

    Returns:
        Mapping from group key to its running state (only kept records).

    Raises:
        OSError: If reading the stream fails.

    Time complexity:
        O(B) for B input bytes.

    Space complexity:
        O(G + K) for G groups and K kept metric values.
    """
    groups: dict[str | None, Group] = {}
    malformed = 0
    for number, line in iter_lines(stream):
        if not line.strip(BLANK_BYTES):
            continue
        try:
            ts, obj = decode_line(line, query)
        except MalformedLineError as exc:
            malformed += 1
            stderr.write(f"line {number}: {exc}\n".encode())
            continue
        if not record_matches(ts, obj, query):
            continue
        key = None if query.group_by is None else str(obj[query.group_by])
        group = groups.setdefault(key, Group())
        group.count += 1
        if query.metric is not None:
            value = metric_value(obj, query.metric)
            if value is not None:
                group.values.append(value)
    if malformed:
        stderr.write(f"malformed lines: {malformed}\n".encode())
    return groups


def _sort_key(item: tuple[str | None, Group]) -> tuple[int, str]:
    key, group = item
    return (-group.count, key or "")


def run(
    argv: Sequence[str], stdin: BinaryIO, stdout: BinaryIO, stderr: BinaryIO
) -> int:
    """Run the CLI against explicit binary streams and return the exit code.

    Args:
        argv: Arguments without the program name.
        stdin: Stream read when the input path is ``-``.
        stdout: Stream for JSON result lines.
        stderr: Stream for errors and malformed-line reports.

    Returns:
        0 when a group was printed, 1 when nothing was kept, 2 on usage error.

    Raises:
        None.

    Time complexity:
        O(B + K log K) for B input bytes and K kept metric values.

    Space complexity:
        O(G + K).
    """
    try:
        path, query = parse_query(argv)
        if path == "-":
            groups = aggregate(stdin, query, stderr)
        else:
            try:
                handle = open(path, "rb")
            except OSError as exc:
                msg = f"cannot open input {path!r}: {exc.strerror}"
                raise UsageError(msg) from exc
            with handle:
                groups = aggregate(handle, query, stderr)
    except UsageError as exc:
        stderr.write(f"error: {exc}\n".encode())
        return EXIT_USAGE
    if not groups:
        return EXIT_NO_RECORDS
    for key, group in sorted(groups.items(), key=_sort_key):
        row = summarize(key, group, query)
        line = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
        stdout.write(line.encode("utf-8") + b"\n")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    """Entry point: run with process arguments and standard streams."""
    args = sys.argv[1:] if argv is None else argv
    code = run(args, sys.stdin.buffer, sys.stdout.buffer, sys.stderr.buffer)
    sys.stdout.buffer.flush()
    sys.stderr.buffer.flush()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
