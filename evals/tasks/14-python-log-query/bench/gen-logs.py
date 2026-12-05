"""Generate the deterministic JSON Lines bench input for 14-python-log-query.

The output depends only on ``--lines`` and ``--seed``: a self-contained
SplitMix64 generator is used instead of ``random`` so the bytes never change
between Python versions. The log crosses the 2026-03-08 New York daylight
saving shift, mixes UTC offsets and ``Z``, and includes CRLF endings, blank
lines, Unicode service names, very long decimals, and a few malformed lines.

Usage:
    python3 bench/gen-logs.py --lines 200000 --seed 14 --out bench/logs-200k.jsonl
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

MASK64 = (1 << 64) - 1
START = datetime(2026, 3, 7, 12, 0, 0, tzinfo=UTC)
STEP = timedelta(milliseconds=1250)
# New York switches from -05:00 to -04:00 at this instant.
DST_START = datetime(2026, 3, 8, 7, 0, 0, tzinfo=UTC)
SERVICES = ("api", "auth", "billing", "café-api", "検索", "search", "web", "Ωmega")
LEVELS = ("info", "info", "info", "warn", "error", "debug")
MALFORMED = (
    "not json at all",
    '{"ts": "2026-03-08T01:00:00", "service": "api", "latency_ms": 1}',
    '{"ts": "2026-03-08T06:00:00Z", "service": "api", "latency_ms": NaN}',
    '{"ts": "2026-03-08T06:00:00Z", "service": "api", "latency_ms": true}',
    '{"ts": "2026-03-08T06:00:00Z", "latency_ms": 3}',
)


class SplitMix64:
    """Tiny deterministic 64-bit PRNG (SplitMix64)."""

    def __init__(self, seed: int) -> None:
        self.state = seed & MASK64

    def next(self) -> int:
        """Return the next 64-bit value."""
        self.state = (self.state + 0x9E3779B97F4A7C15) & MASK64
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
        return z ^ (z >> 31)

    def below(self, bound: int) -> int:
        """Return a value in ``range(bound)`` (tiny modulo bias is fine here)."""
        return self.next() % bound


def render_ts(moment: datetime, use_utc: bool) -> str:
    """Render an instant as New York local time with offset, or as UTC ``Z``."""
    if use_utc:
        return (
            moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"
        )
    offset = timedelta(hours=-4) if moment >= DST_START else timedelta(hours=-5)
    local = (moment + offset).replace(tzinfo=None)
    sign_hours = int(offset.total_seconds() // 3600)
    text = local.strftime("%Y-%m-%dT%H:%M:%S.") + f"{local.microsecond // 1000:03d}"
    return f"{text}{sign_hours:+03d}:00"


def render_latency(rng: SplitMix64) -> str:
    """Return a JSON number literal: mostly 3-decimal values, some huge or integer."""
    roll = rng.below(5000)
    if roll == 0:
        return f"98765432109876543210.{rng.below(1000):03d}"
    if roll < 250:
        return str(rng.below(2000))
    millis = rng.below(400_000) + rng.below(400_000) // (1 + rng.below(50))
    return f"{millis // 1000}.{millis % 1000:03d}"


def generate(lines: int, seed: int) -> bytes:
    """Build the whole bench file in memory and return its bytes."""
    rng = SplitMix64(seed)
    out: list[bytes] = []
    for index in range(lines):
        moment = START + STEP * index
        roll = rng.below(1000)
        if roll == 0:
            text = " \t"
        elif roll < 3:
            text = MALFORMED[rng.below(len(MALFORMED))]
        else:
            record = (
                '{"ts":'
                + json.dumps(render_ts(moment, rng.below(7) == 0))
                + ',"service":'
                + json.dumps(SERVICES[rng.below(len(SERVICES))], ensure_ascii=False)
                + ',"level":'
                + json.dumps(LEVELS[rng.below(len(LEVELS))])
                + ',"latency_ms":'
                + render_latency(rng)
                + ',"request_id":"'
                + f"{rng.next():016x}"
                + '"}'
            )
            text = record
        ending = "\r\n" if rng.below(10) == 0 else "\n"
        out.append((text + ending).encode("utf-8"))
    return b"".join(out)


def main() -> int:
    """Parse arguments, write the bench file, and print its digest."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lines", type=int, default=200_000)
    parser.add_argument("--seed", type=int, default=14)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.lines <= 0:
        parser.error("--lines must be positive")
    data = generate(args.lines, args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    print(f"wrote {args.lines} lines ({len(data)} bytes) sha256={digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
