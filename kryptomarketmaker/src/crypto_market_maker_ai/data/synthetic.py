"""SYNTHETIC data generators for tests, the demo and the execution self-test.

Nothing produced here describes a real market. Stores fed with it must use data_origin='synthetic'.
"""
from __future__ import annotations

from ..options.gex import OptionQuote
from .models import Candle, InstrumentSpec

T0 = 1_750_060_800_000   # 2025-06-16 08:00:00 UTC (a Monday, inside the default session window)


def chain(coin: str = "BTC", spot: float = 100_000.0, now_ms: int = T0, put_wall: float = 99_000.0,
          call_wall: float = 101_000.0, step: float = 500.0, n: int = 8, iv: float = 0.5,
          dte_hours: float = 24.0, base_oi: float = 50.0, wall_oi: float = 1500.0,
          put_heavy: bool = False, forward: float | None = None) -> list[OptionQuote]:
    """Chain with dominant put OI at put_wall and call OI at call_wall. put_heavy scales all put OI by 4
    (net gamma negative under the 'classic' scenario)."""
    exp = now_ms + int(dte_hours * 3_600_000)
    fwd = forward or spot      # strikes are centred on `spot`; `forward` is the price the venue reports
    out = []
    for i in range(-n, n + 1):
        k = spot + i * step
        coi = wall_oi if k == call_wall else base_oi
        poi = (wall_oi if k == put_wall else base_oi) * (4.0 if put_heavy else 1.0)
        out.append(OptionQuote(coin, exp, k, "C", coi, iv, fwd, now_ms, "synthetic"))
        out.append(OptionQuote(coin, exp, k, "P", poi, iv, fwd, now_ms, "synthetic"))
    return out


def candles_from_closes(closes: list[float], start_ms: int = T0, bar_ms: int = 60_000,
                        wick: float = 5.0, vols: list[float] | None = None, vol: float = 100.0) -> list[Candle]:
    out, prev = [], closes[0]
    for i, c in enumerate(closes):
        o = prev
        out.append(Candle(start_ms + i * bar_ms, o, max(o, c) + wick, min(o, c) - wick, c,
                          vols[i] if vols else vol))
        prev = c
    return out


def spec(inst_id: str = "BTC-USDT-SWAP", ct_val: float = 0.01, tick: float = 0.1, lot: float = 0.01,
         min_sz: float = 0.01) -> InstrumentSpec:
    return InstrumentSpec(inst_id, "SWAP", ct_val, tick, lot, min_sz, "live", "synthetic")


def reversal_path(put_wall: float = 99_000.0, n_flat: int = 70) -> list[float]:
    """Flat oscillation above the wall, gentle drift down to it, then a rejection bar."""
    flat = [put_wall + 400 + (30 if i % 2 else -30) for i in range(n_flat)]
    drift = [put_wall + 400 - 15 * i + (18 if i % 2 else -18) for i in range(1, 25)]   # choppy, slow
    return flat + drift + [put_wall + 6, put_wall + 30]


def steep_reversal_path(put_wall: float = 99_000.0, n_flat: int = 70, reclaim: int = 2) -> list[float]:
    """Fast drop that pierces the wall, followed by `reclaim` closes back above it."""
    flat = [put_wall + 400 + (30 if i % 2 else -30) for i in range(n_flat)]
    drop = [put_wall + 300, put_wall + 180, put_wall + 60, put_wall - 40]
    return flat + drop + [put_wall + 25 + 15 * i for i in range(reclaim)]


def breakout_path(put_wall: float = 99_000.0, n_flat: int = 70) -> tuple[list[float], list[float]]:
    """Volatile range above the put wall, then an accelerating high-volume break below it. (closes, volumes)"""
    flat = [put_wall + 600 + (60 if i % 2 else -60) for i in range(n_flat)]
    drop = [put_wall + 350, put_wall + 100, put_wall - 250]
    return flat + drop, [100.0] * n_flat + [300.0, 600.0, 1500.0]
