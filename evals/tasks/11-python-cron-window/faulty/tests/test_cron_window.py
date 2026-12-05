from __future__ import annotations

from src.cron_window import next_runs


def test_basic() -> None:
    assert len(next_runs("0 9 * * *", "2026-06-01T00:00:00Z", "UTC", 1)) == 1
