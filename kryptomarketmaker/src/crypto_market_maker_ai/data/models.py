"""Normalised market data containers."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Candle:
    ts_ms: int          # bar open time (UTC, ms)
    open: float
    high: float
    low: float
    close: float
    vol_coin: float     # traded volume in coins of the base asset
    confirmed: bool = True


@dataclass(frozen=True)
class InstrumentSpec:
    inst_id: str        # e.g. BTC-USDT-SWAP
    inst_type: str      # SWAP | SPOT | OPTION
    ct_val: float       # coins per contract (1.0 for spot)
    tick_sz: float
    lot_sz: float       # contract (or coin for spot) increment
    min_sz: float
    state: str = "live"
    source: str = "okx"

    @property
    def tradable(self) -> bool:
        return self.state == "live" and self.ct_val > 0 and self.lot_sz > 0


@dataclass(frozen=True)
class FundingRate:
    inst_id: str
    funding_time_ms: int
    rate: float         # positive: longs pay shorts
    realized: bool = True


@dataclass(frozen=True)
class OrderFlow:
    """Short-horizon order-flow snapshot; any field may be None if data is missing."""
    trade_imbalance: float | None = None   # (buy_vol - sell_vol) / total, in [-1, 1]
    book_imbalance: float | None = None    # (bid_sz - ask_sz) / total over top levels
    spread_bps: float | None = None
    best_bid: float | None = None
    best_ask: float | None = None
