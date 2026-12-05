"""Timezone-aware 5-field cron matcher and next-occurrence generator."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

FIELD_BOUNDS: tuple[tuple[int, int, bool], ...] = (
    (0, 59, False),  # minute
    (0, 23, False),  # hour
    (1, 31, False),  # day of month
    (1, 12, False),  # month
    (0, 7, True),  # day of week (7 -> 0)
)
MAX_SEARCH_DAYS = 366 * 8


def _parse_int(token: str, lo: int, hi: int) -> int:
    if not token or not token.isdigit():
        msg = f"invalid cron integer token: {token!r}"
        raise ValueError(msg)
    val = int(token)
    if val < lo or val > hi:
        msg = f"cron value {val} out of bounds [{lo}, {hi}]"
        raise ValueError(msg)
    return val


def _parse_field(raw: str, lo: int, hi: int, *, wrap_sunday: bool) -> frozenset[int]:
    if not raw:
        msg = "empty cron field"
        raise ValueError(msg)
    values: set[int] = set()
    for part in raw.split(","):
        if not part:
            msg = f"empty list item in field: {raw!r}"
            raise ValueError(msg)
        step = 1
        base = part
        if "/" in part:
            pieces = part.split("/")
            if len(pieces) != 2:
                msg = f"invalid step syntax: {part!r}"
                raise ValueError(msg)
            base, step_str = pieces
            step = _parse_int(step_str, 1, hi - lo + 1)

        if base == "*":
            start, end = lo, hi
        elif "-" in base:
            bounds = base.split("-")
            if len(bounds) != 2:
                msg = f"invalid range syntax: {base!r}"
                raise ValueError(msg)
            start = _parse_int(bounds[0], lo, hi)
            end = _parse_int(bounds[1], lo, hi)
            if start > end:
                msg = f"reversed cron range: {base!r}"
                raise ValueError(msg)
        else:
            start = _parse_int(base, lo, hi)
            end = start

        for v in range(start, end + 1, step):
            values.add(0 if wrap_sunday and v == 7 else v)
    return frozenset(values)


def parse_cron(
    expr: str,
) -> tuple[
    frozenset[int], frozenset[int], frozenset[int], frozenset[int], frozenset[int]
]:
    """Parse a 5-field cron expression into allowed integer value sets."""
    parts = expr.strip().split()
    if len(parts) != 5:
        msg = f"expected 5 cron fields, got {len(parts)}: {expr!r}"
        raise ValueError(msg)
    parsed = tuple(
        _parse_field(raw, lo, hi, wrap_sunday=wrap_sun)
        for raw, (lo, hi, wrap_sun) in zip(parts, FIELD_BOUNDS, strict=True)
    )
    return (parsed[0], parsed[1], parsed[2], parsed[3], parsed[4])


def _cron_dow(dt: datetime) -> int:
    # Python weekday(): Monday=0..Sunday=6 -> Cron: Sunday=0..Saturday=6
    return (dt.weekday() + 1) % 7


def next_runs(expr: str, start_iso: str, tz_name: str, count: int) -> list[str]:
    """Return the next ``count`` ISO-8601 instants in ``tz_name`` after start."""
    if isinstance(count, bool) or count < 0 or count > 500:
        msg = f"count must be in [0, 500], got {count}"
        raise ValueError(msg)
    minutes, hours, doms, months, dows = parse_cron(expr)
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError, KeyError) as exc:
        msg = f"invalid timezone: {tz_name!r}"
        raise ValueError(msg) from exc

    start_dt = datetime.fromisoformat(start_iso)
    if start_dt.tzinfo is None:
        msg = f"start_iso must be timezone-aware: {start_iso!r}"
        raise ValueError(msg)
    if count == 0:
        return []

    start_utc = start_dt.astimezone(UTC)
    cursor_utc = start_utc.replace(second=0, microsecond=0) + timedelta(minutes=1)
    deadline_utc = cursor_utc + timedelta(days=MAX_SEARCH_DAYS)

    results: list[str] = []
    while len(results) < count and cursor_utc <= deadline_utc:
        local = cursor_utc.astimezone(tz)
        if (
            local.fold == 0
            and local.month in months
            and local.day in doms
            and _cron_dow(local) in dows
            and local.hour in hours
            and local.minute in minutes
        ):
            results.append(local.isoformat())
        cursor_utc += timedelta(minutes=1)

    if len(results) < count:
        msg = f"cron expression {expr!r} did not yield {count} runs within 8 years"
        raise ValueError(msg)
    return results
