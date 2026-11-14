"""Maker/taker fee model. Fees are always charged per fill on the executed notional (qty * fill price)."""
from __future__ import annotations

from dataclasses import dataclass

MAKER, TAKER = "maker", "taker"
COMBOS = [(MAKER, MAKER), (MAKER, TAKER), (TAKER, MAKER), (TAKER, TAKER)]


@dataclass(frozen=True)
class FeeSchedule:
    maker: float            # as fraction, 0.0002 = 0.02 %
    taker: float
    source: str = "config_default"   # 'config_default' or 'okx_account_api'

    def rate(self, liquidity: str) -> float:
        if liquidity == MAKER:
            return self.maker
        if liquidity == TAKER:
            return self.taker
        raise ValueError(f"liquidity must be maker or taker, got {liquidity!r}")

    def fee(self, qty: float, fill_price: float, liquidity: str) -> float:
        if qty < 0 or fill_price <= 0:
            raise ValueError("qty must be >= 0 and price > 0")
        return qty * fill_price * self.rate(liquidity)

    def round_trip(self, qty: float, entry_px: float, exit_px: float, entry_liq: str, exit_liq: str) -> float:
        return self.fee(qty, entry_px, entry_liq) + self.fee(qty, exit_px, exit_liq)


def classify_limit(side: int, limit_px: float, best_bid: float, best_ask: float) -> str:
    """A limit order is only a maker order if it rests in the book.

    Buy limit at/above the best ask (or sell limit at/below the best bid) executes immediately -> taker.
    """
    if side > 0:
        return TAKER if limit_px >= best_ask else MAKER
    return TAKER if limit_px <= best_bid else MAKER


def schedule_from_config(cfg: dict, market: str) -> FeeSchedule:
    m = cfg[market]
    return FeeSchedule(float(m["maker"]), float(m["taker"]), m.get("source", "config_default"))
