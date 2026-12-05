"""Near-miss faulty cron scheduler: iterates local naive time so DST breaks."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

FIELD_BOUNDS: tuple[tuple[int, int, bool], ...] = (
    (0, 59, False),
    (0, 23, False),
    (1, 31, False),
    (1, 12, False),
    (0, 7, True),
)


def _parse_field(raw: str, lo: int, hi: int, *, wrap_sunday: bool) -> frozenset[int]:
    vals: set[int] = set()
    for part in raw.split(","):
        step = 1
        base = part
        if "/" in part:
            base, s_str = part.split("/", 1)
            step = int(s_str)
            if step < 1:
                raise ValueError("step must be >= 1")
        if base == "*":
            start, end = lo, hi
        elif "-" in base:
            a, b = base.split("-", 1)
            start, end = int(a), int(b)
            if start > end or start < lo or end > hi:
                raise ValueError("bad range")
        else:
            start = int(base)
            if start < lo or start > hi:
                raise ValueError("out of bounds")
            end = start
        for v in range(start, end + 1, step):
            vals.add(0 if wrap_sunday and v == 7 else v)
    return frozenset(vals)


def parse_cron(
    expr: str,
) -> tuple[
    frozenset[int], frozenset[int], frozenset[int], frozenset[int], frozenset[int]
]:
    parts = expr.strip().split()
    if len(parts) != 5:
        raise ValueError("expected 5 fields")
    p = tuple(
        _parse_field(r, lo, hi, wrap_sunday=ws)
        for r, (lo, hi, ws) in zip(parts, FIELD_BOUNDS, strict=True)
    )
    return (p[0], p[1], p[2], p[3], p[4])


def next_runs(expr: str, start_iso: str, tz_name: str, count: int) -> list[str]:
    if count < 0 or count > 500:
        raise ValueError("bad count")
    minutes, hours, doms, months, dows = parse_cron(expr)
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("bad tz") from exc
    start_dt = datetime.fromisoformat(start_iso)
    if start_dt.tzinfo is None:
        raise ValueError("naive start")
    if count == 0:
        return []
    # Near-miss bug: steps wall-clock local naive time, so nonexistent DST 02:30 fires!
    cur = start_dt.astimezone(tz).replace(tzinfo=None, second=0, microsecond=0)
    cur += timedelta(minutes=1)
    out: list[str] = []
    limit = cur + timedelta(days=366 * 8)
    while len(out) < count and cur <= limit:
        if (
            cur.month in months
            and cur.day in doms
            and ((cur.weekday() + 1) % 7) in dows
            and cur.hour in hours
            and cur.minute in minutes
        ):
            out.append(cur.replace(tzinfo=tz).isoformat())
        cur += timedelta(minutes=1)
    if len(out) < count:
        raise ValueError("no match")
    return out
