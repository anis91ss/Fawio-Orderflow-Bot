"""Shared strategy types. Strategies are pure functions of a Context: no I/O, no randomness, no LLM."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from ..data.models import Candle, OrderFlow
from ..market_structure.structure import Structure

LONG, SHORT, NO_TRADE = "LONG", "SHORT", "NO_TRADE"


@dataclass
class Context:
    coin: str
    inst_id: str
    now_ms: int
    candles: list[Candle]                 # confirmed bars, oldest first
    structure: Structure
    levels: dict | None                   # output of options.gex.scale_levels (+ 'spot'), None if no option data
    levels_problems: list[str] = field(default_factory=list)
    flow: OrderFlow | None = None
    sensitivity: dict | None = None
    major_expiry_day: bool = False
    in_session: bool = True


@dataclass
class Signal:
    strategy: str
    coin: str
    ts_ms: int
    action: str = NO_TRADE
    reasons: list[str] = field(default_factory=list)
    entry: float | None = None
    stop: float | None = None
    tp1: float | None = None
    tp2: float | None = None
    level: float | None = None
    level_kind: str | None = None
    regime: str = "UNKNOWN"
    confirmations: dict = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)
    data_inactive: bool = False           # True: strategy cannot run for lack of real option data
    score: float | None = None

    @property
    def side(self) -> int:
        return 1 if self.action == LONG else -1 if self.action == SHORT else 0

    def to_dict(self) -> dict:
        return asdict(self)


def no_trade(strategy: str, ctx: Context, *reasons: str, data_inactive: bool = False) -> Signal:
    return Signal(strategy, ctx.coin, ctx.now_ms, NO_TRADE, list(reasons), data_inactive=data_inactive,
                  regime=(ctx.levels or {}).get("regime", "UNKNOWN"))


def common_gates(strategy: str, ctx: Context, p: dict, min_bars: int) -> Signal | None:
    """Gates shared by both strategies. Returns a NO_TRADE signal or None if all gates pass."""
    if ctx.levels is None:
        return no_trade(strategy, ctx, "DATA_INACTIVE: no usable option data for this coin",
                        *ctx.levels_problems, data_inactive=True)
    if ctx.levels_problems:
        return no_trade(strategy, ctx, *[f"option data problem: {x}" for x in ctx.levels_problems])
    age = ctx.now_ms - ctx.levels.get("ts_ms", 0)
    if age > p.get("max_levels_age_min", 20) * 60_000:
        return no_trade(strategy, ctx, f"option levels stale ({age / 60000:.0f} min)")
    if len(ctx.candles) < min_bars:
        return no_trade(strategy, ctx, f"insufficient candles ({len(ctx.candles)} < {min_bars})")
    if ctx.structure.atr is None or ctx.structure.atr <= 0:
        return no_trade(strategy, ctx, "ATR unavailable")
    if p.get("use_sessions", True) and not ctx.in_session:
        return no_trade(strategy, ctx, "outside configured trading sessions")
    if p.get("skip_major_expiry_day", True) and ctx.major_expiry_day:
        return no_trade(strategy, ctx, "major option expiry day (interview: no trading on OPEX)")
    return None


def current_regime(levels: dict, price: float) -> str:
    """Scenario regime at the current price: snapshot regime, inverted if price crossed the flip since."""
    reg, flip, snap = levels.get("regime", "UNKNOWN"), levels.get("flip"), levels.get("spot")
    if reg in ("POSITIVE", "NEGATIVE") and flip and snap and (snap - flip) * (price - flip) < 0:
        return "NEGATIVE" if reg == "POSITIVE" else "POSITIVE"
    return reg


def targets(levels: dict, entry: float, direction: int, min_dist: float) -> list[float]:
    """Significant gamma levels beyond entry in trade direction, nearest first."""
    cands = {k for k, _ in levels.get("significant", [])}
    for key in ("call_wall", "put_wall"):
        if levels.get(key):
            cands.add(levels[key])
    out = [k for k in cands if direction * (k - entry) >= min_dist]
    return sorted(out, key=lambda k: abs(k - entry))


def flow_confirms(ctx: Context, direction: int, min_imbalance: float) -> bool | None:
    """True/False if trade-flow data exists, None if unavailable."""
    if ctx.flow is None or ctx.flow.trade_imbalance is None:
        return None
    return direction * ctx.flow.trade_imbalance >= min_imbalance
