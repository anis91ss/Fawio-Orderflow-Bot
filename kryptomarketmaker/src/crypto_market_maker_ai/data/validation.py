"""Data validation. Functions return a list of problems; an empty list means the data is usable."""
from __future__ import annotations

import math

from ..options.gex import OptionQuote
from .models import Candle

BAR_MS = {"1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000, "1H": 3_600_000}


def validate_candles(candles: list[Candle], bar_ms: int, now_ms: int, max_age_bars: float = 3.0,
                     min_bars: int = 1, max_gap_bars: int = 2) -> list[str]:
    problems: list[str] = []
    if len(candles) < min_bars:
        return [f"too few candles: {len(candles)} < {min_bars}"]
    prev = None
    gaps = 0
    for c in candles:
        vals = (c.open, c.high, c.low, c.close)
        if not all(math.isfinite(v) and v > 0 for v in vals) or not math.isfinite(c.vol_coin) or c.vol_coin < 0:
            problems.append(f"non-positive or non-finite values at {c.ts_ms}")
        elif c.high < max(c.open, c.close) - 1e-12 or c.low > min(c.open, c.close) + 1e-12 or c.high < c.low:
            problems.append(f"inconsistent OHLC at {c.ts_ms}")
        if c.ts_ms % bar_ms != 0:
            problems.append(f"timestamp not aligned to bar at {c.ts_ms}")
        if prev is not None:
            if c.ts_ms <= prev:
                problems.append(f"timestamps not strictly increasing at {c.ts_ms}")
            elif (c.ts_ms - prev) // bar_ms - 1 > 0:
                gaps += (c.ts_ms - prev) // bar_ms - 1
        prev = c.ts_ms
    if gaps > max_gap_bars:
        problems.append(f"{gaps} missing bars exceed tolerance {max_gap_bars}")
    last = candles[-1].ts_ms
    if last > now_ms + bar_ms:
        problems.append("last candle lies in the future (clock problem)")
    if now_ms - (last + bar_ms) > max_age_bars * bar_ms:
        problems.append(f"stale candles: last bar closed {(now_ms - last - bar_ms) / 1000:.0f}s ago")
    return problems


def validate_chain(quotes: list[OptionQuote], now_ms: int, min_quotes: int = 10,
                   max_age_ms: int = 30 * 60_000) -> list[str]:
    usable = [q for q in quotes if q.expiry_ms > now_ms and q.oi_coin > 0 and 0.01 <= q.iv <= 5.0 and q.forward > 0]
    problems = []
    if len(usable) < min_quotes:
        problems.append(f"too few usable option quotes: {len(usable)} < {min_quotes}")
        return problems
    if not any(q.kind == "C" for q in usable) or not any(q.kind == "P" for q in usable):
        problems.append("chain lacks calls or puts")
    newest = max(q.ts_ms for q in usable)
    if newest and now_ms - newest > max_age_ms:
        problems.append(f"option data stale by {(now_ms - newest) / 60000:.0f} min")
    fwds = sorted(q.forward for q in usable)
    if fwds[-1] / fwds[0] > 1.5:
        problems.append("forward prices inconsistent across chain")
    return problems


def clock_skew_ok(server_ms: int, local_ms: int, max_skew_ms: int = 5_000) -> bool:
    return abs(server_ms - local_ms) <= max_skew_ms
