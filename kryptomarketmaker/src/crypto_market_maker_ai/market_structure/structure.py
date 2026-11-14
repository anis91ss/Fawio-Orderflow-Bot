"""Market structure metrics from candles: ATR, realised volatility, slope, volume z-score, regime label."""
from __future__ import annotations

import math
import statistics
from dataclasses import asdict, dataclass

from ..data.models import Candle


def atr(candles: list[Candle], n: int = 14) -> float | None:
    """Simple average true range over the last n bars (needs n+1 candles)."""
    if len(candles) < n + 1:
        return None
    trs = []
    for prev, c in zip(candles[-n - 1:-1], candles[-n:]):
        trs.append(max(c.high - c.low, abs(c.high - prev.close), abs(c.low - prev.close)))
    return sum(trs) / n


def realized_vol(candles: list[Candle], n: int) -> float | None:
    """Standard deviation of log returns over the last n bars (per-bar, not annualised)."""
    if len(candles) < n + 1:
        return None
    rets = [math.log(b.close / a.close) for a, b in zip(candles[-n - 1:-1], candles[-n:])]
    return statistics.pstdev(rets)


def slope_atr(candles: list[Candle], n: int, atr_value: float | None, end_offset: int = 0) -> float | None:
    """Average price change per bar over n bars, in ATR units. end_offset shifts the window back."""
    end = len(candles) - end_offset
    if atr_value is None or atr_value <= 0 or end - n - 1 < 0:
        return None
    return (candles[end - 1].close - candles[end - 1 - n].close) / (n * atr_value)


def volume_z(candles: list[Candle], n: int = 30) -> float | None:
    """z-score of the last bar's volume against the n preceding bars."""
    if len(candles) < n + 1:
        return None
    ref = [c.vol_coin for c in candles[-n - 1:-1]]
    sd = statistics.pstdev(ref)
    if sd <= 0:
        return None
    return (candles[-1].vol_coin - statistics.fmean(ref)) / sd


@dataclass
class Structure:
    atr: float | None
    rv_short: float | None
    rv_long: float | None
    vol_expansion: float | None   # rv_short / rv_long
    slope: float | None           # ATR units per bar
    volume_z: float | None
    vol_state: str                # EXPANDING | CONTRACTING | NORMAL | UNKNOWN

    def to_dict(self) -> dict:
        return asdict(self)


def analyse(candles: list[Candle], atr_n: int = 14, rv_short_n: int = 10, rv_long_n: int = 60,
            slope_n: int = 5, vol_n: int = 30, expansion_hi: float = 1.3, expansion_lo: float = 0.75) -> Structure:
    a = atr(candles, atr_n)
    rs, rl = realized_vol(candles, rv_short_n), realized_vol(candles, rv_long_n)
    exp = rs / rl if rs is not None and rl else None
    state = "UNKNOWN" if exp is None else (
        "EXPANDING" if exp >= expansion_hi else "CONTRACTING" if exp <= expansion_lo else "NORMAL")
    return Structure(a, rs, rl, exp, slope_atr(candles, slope_n, a), volume_z(candles, vol_n), state)


def regime_label(gamma_regime: str, structure: Structure) -> str:
    """Combined label stored with every signal/trade, e.g. 'NEG_GAMMA|EXPANDING'."""
    g = {"POSITIVE": "POS_GAMMA", "NEGATIVE": "NEG_GAMMA"}.get(gamma_regime, "UNKNOWN_GAMMA")
    return f"{g}|{structure.vol_state}"


def in_sessions(ts_ms: int, sessions: list[list[str]] | None) -> bool:
    """sessions: [["08:00","10:00"], ...] in UTC; None/empty means always allowed."""
    if not sessions:
        return True
    minute = (ts_ms // 60_000) % 1440
    for start, end in sessions:
        s = int(start[:2]) * 60 + int(start[3:])
        e = int(end[:2]) * 60 + int(end[3:])
        if (s <= minute < e) if s <= e else (minute >= s or minute < e):
            return True
    return False


def is_major_expiry_day(ts_ms: int) -> bool:
    """Last Friday of the month (monthly/quarterly crypto option expiry on OKX and Deribit, 08:00 UTC)."""
    import datetime as dt
    d = dt.datetime.fromtimestamp(ts_ms / 1000, dt.timezone.utc).date()
    if d.weekday() != 4:
        return False
    return (d + dt.timedelta(days=7)).month != d.month
