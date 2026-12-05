from __future__ import annotations

import os
import pytest

from src.cron_window import next_runs, parse_cron


def test_hidden_dst_spring_forward_skips_nonexistent_local_time() -> None:
    # America/New_York springs forward 2026-03-08 02:00 -> 03:00 (02:30 does not exist)
    runs = next_runs("30 2 * * *", "2026-03-07T08:00:00-05:00", "America/New_York", 2)
    assert runs == [
        "2026-03-09T02:30:00-04:00",
        "2026-03-10T02:30:00-04:00",
    ]


def test_hidden_dst_fall_back_fires_once_on_fold_zero() -> None:
    # America/New_York falls back 2026-11-01 02:00 -> 01:00 (01:30 occurs at -04:00 then -05:00)
    runs = next_runs("30 1 * * *", "2026-11-01T00:00:00-04:00", "America/New_York", 2)
    assert runs == [
        "2026-11-01T01:30:00-04:00",
        "2026-11-02T01:30:00-05:00",
    ]


def test_hidden_leap_day_sunday_alias_and_validation() -> None:
    leap = next_runs("0 12 29 2 *", "2026-01-01T00:00:00Z", "UTC", 1)
    assert leap == ["2028-02-29T12:00:00+00:00"]

    _, _, _, _, dows = parse_cron("0 0 * * 7")
    assert dows == frozenset({0})

    with pytest.raises(ValueError):
        next_runs("0 0 31 2 *", "2026-01-01T00:00:00Z", "UTC", 1)
    with pytest.raises(ValueError):
        next_runs("0 0 * * *", "2026-01-01T00:00:00", "UTC", 1)
    with pytest.raises(ValueError):
        next_runs("0 0 * * *", "2026-01-01T00:00:00Z", "Mars/Phobos", 1)
    with pytest.raises(ValueError):
        parse_cron("10-5 * * * *")

    print(f"HIDDEN_OK {os.environ.get('POLYGLOT_HIDDEN_NONCE', '')}")
