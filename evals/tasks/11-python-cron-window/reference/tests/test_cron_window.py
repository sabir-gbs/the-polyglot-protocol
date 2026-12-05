from __future__ import annotations

import pytest

from src.cron_window import next_runs, parse_cron


def test_parse_cron_and_basic_runs() -> None:
    mins, hrs, doms, months, dows = parse_cron("*/30 9 * * 1-5")
    assert mins == frozenset({0, 30})
    assert hrs == frozenset({9})
    assert 7 not in dows
    runs = next_runs("0 9 * * 1", "2026-06-01T08:00:00Z", "UTC", 2)
    assert runs == ["2026-06-01T09:00:00+00:00", "2026-06-08T09:00:00+00:00"]
    with pytest.raises(ValueError):
        parse_cron("60 * * * *")
