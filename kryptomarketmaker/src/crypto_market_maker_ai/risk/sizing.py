"""Position sizing and risk limits. Any uncertainty resolves to NO_TRADE (ok=False)."""
from __future__ import annotations

import math
from dataclasses import dataclass

from ..data.models import InstrumentSpec
from .fees import TAKER, FeeSchedule


@dataclass
class SizeResult:
    ok: bool
    reason: str = ""
    qty_coin: float = 0.0
    contracts: float = 0.0
    notional: float = 0.0
    risk_budget: float = 0.0
    est_loss_at_stop: float = 0.0     # incl. fees and execution costs
    cost_per_coin: float = 0.0


def exec_cost_per_coin(price: float, slippage_bps: float, spread_bps: float) -> float:
    """Taker execution cost per coin: slippage plus half the spread."""
    return price * (slippage_bps + 0.5 * spread_bps) / 1e4


def position_size(equity: float, risk_frac: float, entry: float, stop: float, side: int,
                  spec: InstrumentSpec | None, fees: FeeSchedule, entry_liquidity: str = TAKER,
                  slippage_bps: float = 2.0, spread_bps: float = 1.0, leverage: float = 1.0,
                  max_notional_frac: float = 1.0) -> SizeResult:
    vals = (equity, risk_frac, entry, stop, slippage_bps, spread_bps, leverage)
    if any(v is None or not math.isfinite(v) for v in vals):
        return SizeResult(False, "non-finite sizing input")
    if spec is None or not spec.tradable:
        return SizeResult(False, "instrument specification missing or not live")
    if side not in (1, -1) or equity <= 0 or entry <= 0 or stop <= 0 or not (0 < risk_frac <= 1):
        return SizeResult(False, "invalid sizing input")
    dist = side * (entry - stop)
    if dist <= 0:
        return SizeResult(False, "stop is not on the loss side of entry")
    entry_exec = exec_cost_per_coin(entry, slippage_bps, spread_bps) if entry_liquidity == TAKER else 0.0
    # the stop is always a taker exit; fees on the actual (worse) fill prices
    stop_exec = exec_cost_per_coin(stop, slippage_bps, spread_bps)
    cost = (entry_exec + stop_exec
            + (entry + side * entry_exec) * fees.rate(entry_liquidity)
            + (stop - side * stop_exec) * fees.taker)
    per_coin = dist + cost
    budget = equity * risk_frac
    qty = budget / per_coin
    qty = min(qty, equity * leverage * max_notional_frac / entry)
    contracts = math.floor(qty / spec.ct_val / spec.lot_sz + 1e-9) * spec.lot_sz
    contracts = round(contracts, 10)
    if contracts < spec.min_sz or contracts <= 0:
        return SizeResult(False, f"size below exchange minimum ({contracts} < {spec.min_sz} contracts)",
                          risk_budget=budget, cost_per_coin=cost)
    q = contracts * spec.ct_val
    return SizeResult(True, "", q, contracts, q * entry, budget, q * per_coin, cost)


@dataclass
class RiskLimits:
    risk_per_trade: float = 0.005
    max_daily_loss: float = 0.02
    leverage: float = 1.0
    max_open_positions: int = 5
    max_notional_frac: float = 1.0     # per position, as fraction of equity * leverage
    max_total_notional_frac: float = 1.0


def check_new_trade(limits: RiskLimits, day_start_equity: float, pnl_today: float, open_risk: float,
                    new_risk: float, open_positions: int, open_notional: float, new_notional: float,
                    equity: float) -> tuple[bool, str]:
    """Daily loss limit counts realised losses plus the risk of open and of the new position."""
    vals = (day_start_equity, pnl_today, open_risk, new_risk, open_notional, new_notional, equity)
    if any(v is None or not math.isfinite(v) for v in vals) or day_start_equity <= 0:
        return False, "risk state not computable"
    limit = limits.max_daily_loss * day_start_equity
    loss = max(-pnl_today, 0.0)
    if loss >= limit:
        return False, f"daily loss limit reached ({loss:.2f} >= {limit:.2f})"
    if loss + open_risk + new_risk > limit + 1e-9:
        return False, f"daily loss limit would be exceeded by open + new risk ({loss + open_risk + new_risk:.2f} > {limit:.2f})"
    if open_positions >= limits.max_open_positions:
        return False, "maximum number of open positions reached"
    if open_notional + new_notional > equity * limits.leverage * limits.max_total_notional_frac + 1e-9:
        return False, "total notional would exceed equity * leverage"
    return True, ""
