"""Paper-trading engine: simulated orders, fills, positions, fees, funding, persistence.

There is no code path to a real order endpoint. All fills are simulated from confirmed candles.

Fill model (conservative, see docs/paper_trading.md):
- market / marketable order: taker, filled at the next bar's open worsened by slippage + half spread
- resting limit order: maker, filled at its limit price only if a later bar trades *through* it
- stop-loss: taker at the stop price (or at the bar open if price gapped beyond), worsened by costs
- take-profit: resting limit -> maker, needs trade-through; if stop and TP lie in the same bar the stop wins
- partial fills: per bar at most `max_participation` x bar volume
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

from ..data.models import Candle
from ..data.storage import Store
from ..risk.fees import MAKER, TAKER, FeeSchedule, classify_limit

NEW, PARTIAL, FILLED, CANCELED, EXPIRED, REJECTED = (
    "NEW", "PARTIALLY_FILLED", "FILLED", "CANCELED", "EXPIRED", "REJECTED")
ACTIVE = (NEW, PARTIAL)
EPS = 1e-12

EXEC_DEFAULTS = {
    "slippage_bps": 2.0,
    "default_spread_bps": 1.0,
    "max_participation": 0.10,      # None disables partial-fill modelling
    "limit_ttl_bars": 5,
    "tp_requires_trade_through": True,
    "tp1_fraction": 0.5,
    "breakeven_after_tp1": True,
}


@dataclass
class Order:
    id: str
    position_id: str
    coin: str
    inst_id: str
    strategy: str
    side: int
    qty: float
    type: str                       # market | limit
    limit_px: float | None
    liquidity: str                  # expected classification: maker | taker
    status: str
    created_ts_ms: int
    expires_ts_ms: int | None
    qty_step: float
    filled_qty: float = 0.0
    avg_px: float = 0.0
    reject_reason: str = ""
    plan: dict = field(default_factory=dict)   # stop, tp1, tp2, max_hold_until_ms, risk, signal, ...


@dataclass
class Position:
    id: str
    coin: str
    inst_id: str
    strategy: str
    side: int
    qty_initial: float
    qty_open: float
    entry_px: float                 # executed average
    entry_raw_px: float             # reference price before slippage/spread
    entry_ts_ms: int
    entry_liquidity: str
    stop: float
    initial_stop: float
    tp1: float | None
    tp2: float | None
    max_hold_until_ms: int | None
    qty_step: float
    status: str = "OPEN"
    tp1_done: bool = False
    gross_raw: float = 0.0
    fees: float = 0.0
    funding: float = 0.0
    slippage: float = 0.0
    realized: float = 0.0           # executed price PnL of closed quantity (before fees/funding)
    exits: list = field(default_factory=list)
    plan: dict = field(default_factory=dict)


class PaperEngine:
    def __init__(self, store: Store, fees: FeeSchedule, start_equity: float = 10_000.0,
                 exec_cfg: dict | None = None, bar_ms: int = 60_000, software_version: str = "0.0.0",
                 model_version: str = "rules-v1"):
        self.store, self.fees, self.bar_ms = store, fees, bar_ms
        self.cfg = {**EXEC_DEFAULTS, **(exec_cfg or {})}
        self.software_version, self.model_version = software_version, model_version
        saved = store.get("start_equity")
        if saved is None:
            store.set("start_equity", start_equity)
            saved = start_equity
        self.start_equity = float(saved)
        self.orders: dict[str, Order] = {o["id"]: Order(**o) for o in store.load_active("orders", ACTIVE)}
        self.positions: dict[str, Position] = {
            p["id"]: Position(**p) for p in store.load_active("positions", ("OPEN",))}

    # ---- accounting ---------------------------------------------------------------------------
    def equity(self) -> float:
        return self.start_equity + self.store.ledger_sum()

    def day_stats(self, now_ms: int) -> tuple[float, float]:
        """(equity at start of the UTC day, net PnL booked today)."""
        day0 = now_ms // 86_400_000 * 86_400_000
        return self.start_equity + self.store.ledger_sum(None, day0), self.store.ledger_sum(day0, None)

    def open_risk(self) -> float:
        r = sum(max(0.0, p.side * (p.entry_px - p.stop)) * p.qty_open for p in self.positions.values())
        return r + sum(o.plan.get("risk", 0.0) * (1 - o.filled_qty / o.qty) for o in self.orders.values())

    def open_notional(self) -> float:
        n = sum(p.qty_open * p.entry_px for p in self.positions.values())
        return n + sum((o.qty - o.filled_qty) * (o.limit_px or o.plan.get("ref_px", 0.0))
                       for o in self.orders.values())

    def open_count(self) -> int:
        return len(self.positions) + sum(1 for o in self.orders.values() if o.position_id not in self.positions)

    def has_exposure(self, coin: str, strategy: str) -> bool:
        return any(x.coin == coin and x.strategy == strategy
                   for x in list(self.positions.values()) + list(self.orders.values()))

    def _next_id(self, prefix: str) -> str:
        n = int(self.store.get("seq", 0)) + 1
        self.store.set("seq", n)
        return f"{prefix}{n:07d}"

    def _save_order(self, o: Order) -> None:
        self.store.upsert("orders", o.id, o.status, asdict(o))
        if o.status not in ACTIVE:
            self.orders.pop(o.id, None)

    def _save_pos(self, p: Position) -> None:
        self.store.upsert("positions", p.id, p.status, asdict(p))

    def _round_qty(self, qty: float, step: float) -> float:
        return round(math.floor(qty / step + 1e-9) * step, 12) if step > 0 else qty

    # ---- order entry --------------------------------------------------------------------------
    def submit_entry(self, *, coin: str, inst_id: str, strategy: str, side: int, qty: float, qty_step: float,
                     now_ms: int, ref_px: float, stop: float, tp1: float | None, tp2: float | None,
                     order_type: str = "market", limit_px: float | None = None, post_only: bool = False,
                     best_bid: float | None = None, best_ask: float | None = None,
                     max_hold_bars: int | None = None, plan: dict | None = None) -> Order:
        if side not in (1, -1) or qty <= 0 or ref_px <= 0:
            raise ValueError("invalid order")
        if side * (ref_px - stop) <= 0:
            raise ValueError("stop must be on the loss side")
        half = ref_px * self.cfg["default_spread_bps"] / 2e4
        bid = best_bid if best_bid else ref_px - half
        ask = best_ask if best_ask else ref_px + half
        status, reason, liq, otype = NEW, "", TAKER, order_type
        if order_type == "limit":
            if limit_px is None or limit_px <= 0:
                raise ValueError("limit order needs limit_px")
            liq = classify_limit(side, limit_px, bid, ask)
            if liq == TAKER:
                if post_only:
                    status, reason = REJECTED, "post-only order would cross the book"
                else:
                    otype = "market"   # marketable limit executes immediately as taker
        elif order_type != "market":
            raise ValueError("order_type must be market or limit")
        p = dict(plan or {})
        p.update(stop=stop, tp1=tp1, tp2=tp2, ref_px=ref_px, requested_type=order_type,
                 max_hold_until_ms=(now_ms + max_hold_bars * self.bar_ms) if max_hold_bars else None)
        o = Order(self._next_id("O"), self._next_id("P"), coin, inst_id, strategy, side, qty, otype,
                  limit_px if otype == "limit" else None, liq, status, now_ms,
                  now_ms + self.cfg["limit_ttl_bars"] * self.bar_ms if otype == "limit" else None,
                  qty_step, reject_reason=reason, plan=p)
        if status in ACTIVE:
            self.orders[o.id] = o
        self._save_order(o)
        return o

    def cancel(self, order_id: str, now_ms: int) -> None:
        o = self.orders.get(order_id)
        if o:
            o.status = CANCELED
            self._save_order(o)

    # ---- bar processing -----------------------------------------------------------------------
    def on_bar(self, inst_id: str, bar: Candle, spread_bps: float | None = None) -> list[dict]:
        """Advance the simulation by one confirmed bar. Returns closed-trade records."""
        spread = self.cfg["default_spread_bps"] if spread_bps is None else spread_bps
        cost = (self.cfg["slippage_bps"] + spread / 2) / 1e4
        closed: list[dict] = []
        avail = (self.cfg["max_participation"] * bar.vol_coin
                 if self.cfg["max_participation"] is not None else math.inf)
        for o in [x for x in self.orders.values() if x.inst_id == inst_id and bar.ts_ms >= x.created_ts_ms]:
            if o.expires_ts_ms is not None and bar.ts_ms >= o.expires_ts_ms:
                o.status = CANCELED if o.filled_qty > 0 else EXPIRED
                self._save_order(o)
                continue
            rem = o.qty - o.filled_qty
            fill = self._round_qty(min(rem, avail), o.qty_step)
            if fill <= 0:
                continue
            if o.type == "market":
                raw, px, liq = bar.open, bar.open * (1 + o.side * cost), TAKER
            else:
                through = (bar.low < o.limit_px) if o.side > 0 else (bar.high > o.limit_px)
                if not through:
                    continue
                raw = px = o.limit_px
                liq = MAKER
            avail -= fill
            self._entry_fill(o, fill, raw, px, liq, bar.ts_ms)
        for p in [x for x in self.positions.values() if x.inst_id == inst_id and x.entry_ts_ms <= bar.ts_ms]:
            t = self._manage(p, bar, cost)
            if t:
                closed.append(t)
        return closed

    def _entry_fill(self, o: Order, qty: float, raw: float, px: float, liq: str, ts_ms: int) -> None:
        fee = self.fees.fee(qty, px, liq)
        o.avg_px = (o.avg_px * o.filled_qty + px * qty) / (o.filled_qty + qty)
        o.filled_qty = round(o.filled_qty + qty, 12)
        o.status = FILLED if o.qty - o.filled_qty <= EPS else PARTIAL
        p = self.positions.get(o.position_id)
        if p is None:
            p = Position(o.position_id, o.coin, o.inst_id, o.strategy, o.side, 0.0, 0.0, 0.0, 0.0, ts_ms, liq,
                         o.plan["stop"], o.plan["stop"], o.plan.get("tp1"), o.plan.get("tp2"),
                         o.plan.get("max_hold_until_ms"), o.qty_step, plan=dict(o.plan))
            p.plan["entry_bar_ts_ms"] = ts_ms
            self.positions[p.id] = p
        tot = p.qty_open + qty
        p.entry_px = (p.entry_px * p.qty_open + px * qty) / tot
        p.entry_raw_px = (p.entry_raw_px * p.qty_open + raw * qty) / tot
        p.qty_open = round(tot, 12)
        p.qty_initial = round(p.qty_initial + qty, 12)
        p.fees += fee
        p.slippage += qty * abs(px - raw)
        p.plan.setdefault("fills", []).append(
            {"ts_ms": ts_ms, "qty": qty, "px": px, "raw_px": raw, "liquidity": liq, "fee": fee, "kind": "entry"})
        self.store.add_ledger(ts_ms, p.id, "fee", -fee, f"entry {liq}")
        self._save_order(o)
        self._save_pos(p)

    def _manage(self, p: Position, bar: Candle, cost: float) -> dict | None:
        d = p.side
        adverse, favourable = (bar.low, bar.high) if d > 0 else (bar.high, bar.low)
        if d * (adverse - p.stop) <= 0:
            raw = p.stop
            if p.entry_ts_ms < bar.ts_ms and d * (bar.open - p.stop) < 0:
                raw = bar.open                                    # gap beyond the stop
            reason = "breakeven_stop" if p.tp1_done else "stop_loss"
            return self._close(p, p.qty_open, raw, raw * (1 - d * cost), TAKER, bar.ts_ms, reason)
        entry_bar = p.plan.get("entry_bar_ts_ms") == bar.ts_ms
        if not (entry_bar and p.entry_liquidity == MAKER):       # intrabar order unknown -> no TP on entry bar
            strict = self.cfg["tp_requires_trade_through"]
            hit = lambda lvl: lvl is not None and (d * (favourable - lvl) > 0 if strict
                                                    else d * (favourable - lvl) >= 0)
            if not p.tp1_done and hit(p.tp1):
                q = self._round_qty(p.qty_open * self.cfg["tp1_fraction"], p.qty_step) if p.tp2 else p.qty_open
                if q <= 0 or p.qty_open - q <= EPS:
                    q = p.qty_open
                t = self._close(p, q, p.tp1, p.tp1, MAKER, bar.ts_ms, "take_profit_1")
                if t:
                    return t
                p.tp1_done = True
                if self.cfg["breakeven_after_tp1"]:
                    p.stop = p.entry_px
                self._save_pos(p)
            if p.tp1_done and hit(p.tp2):
                return self._close(p, p.qty_open, p.tp2, p.tp2, MAKER, bar.ts_ms, "take_profit_2")
        if p.max_hold_until_ms is not None and bar.ts_ms + self.bar_ms >= p.max_hold_until_ms:
            return self._close(p, p.qty_open, bar.close, bar.close * (1 - d * cost), TAKER,
                               bar.ts_ms + self.bar_ms, "time_stop")
        return None

    def close_at_market(self, position_id: str, ref_px: float, ts_ms: int, reason: str,
                        spread_bps: float | None = None) -> dict | None:
        """Strategy invalidation exit: taker at the reference price worsened by costs."""
        p = self.positions.get(position_id)
        if p is None:
            return None
        spread = self.cfg["default_spread_bps"] if spread_bps is None else spread_bps
        cost = (self.cfg["slippage_bps"] + spread / 2) / 1e4
        for o in [x for x in self.orders.values() if x.position_id == position_id]:
            o.status = CANCELED
            self._save_order(o)
        return self._close(p, p.qty_open, ref_px, ref_px * (1 - p.side * cost), TAKER, ts_ms, reason)

    def _close(self, p: Position, qty: float, raw: float, px: float, liq: str, ts_ms: int,
               reason: str) -> dict | None:
        d = p.side
        fee = self.fees.fee(qty, px, liq)
        pnl = d * (px - p.entry_px) * qty
        p.realized += pnl
        p.gross_raw += d * (raw - p.entry_raw_px) * qty
        p.fees += fee
        p.slippage += qty * abs(px - raw)
        p.qty_open = round(p.qty_open - qty, 12)
        p.exits.append({"ts_ms": ts_ms, "qty": qty, "px": px, "raw_px": raw, "liquidity": liq, "fee": fee,
                        "reason": reason})
        self.store.add_ledger(ts_ms, p.id, "pnl", pnl, reason)
        self.store.add_ledger(ts_ms, p.id, "fee", -fee, f"exit {liq}")
        if p.qty_open > EPS:
            self._save_pos(p)
            return None
        p.qty_open, p.status = 0.0, "CLOSED"
        for o in [x for x in self.orders.values() if x.position_id == p.id]:   # unfilled remainder
            o.status = CANCELED
            self._save_order(o)
        self._save_pos(p)
        self.positions.pop(p.id, None)
        trade = self._trade_record(p)
        self.store.save_trade(trade)
        return trade

    def _trade_record(self, p: Position) -> dict:
        q = sum(e["qty"] for e in p.exits)
        exit_px = sum(e["px"] * e["qty"] for e in p.exits) / q
        sig = p.plan.get("signal", {})
        return {
            "position_id": p.id, "coin": p.coin, "inst_id": p.inst_id, "strategy": p.strategy,
            "side": "LONG" if p.side > 0 else "SHORT",
            "signal_ts_ms": sig.get("ts_ms", p.entry_ts_ms), "entry_ts_ms": p.entry_ts_ms,
            "exit_ts_ms": p.exits[-1]["ts_ms"], "entry_px": p.entry_px, "exit_px": exit_px,
            "qty": p.qty_initial, "stop": p.initial_stop, "tp1": p.tp1, "tp2": p.tp2,
            "entry_liquidity": p.entry_liquidity, "exit_liquidity": [e["liquidity"] for e in p.exits],
            "exit_reasons": [e["reason"] for e in p.exits],
            "gross": p.gross_raw,                 # price PnL at reference prices, before all costs
            "slippage": p.slippage,               # execution cost (slippage + half spread)
            "fees": p.fees, "funding": p.funding,
            "net": p.realized - p.fees + p.funding,   # == gross - slippage - fees + funding
            "regime": sig.get("regime_label", sig.get("regime", "UNKNOWN")),
            "signal_reason": sig.get("reasons", []), "signal_score": sig.get("score"),
            "market_data": p.plan.get("market_data", {}), "signal": sig,
            "fills": p.plan.get("fills", []), "exits": p.exits,
            "fee_schedule": {"maker": self.fees.maker, "taker": self.fees.taker, "source": self.fees.source},
            "software_version": self.software_version, "model_version": self.model_version,
            "data_origin": self.store.data_origin, "risk_planned": p.plan.get("risk"),
        }

    # ---- funding ------------------------------------------------------------------------------
    def apply_funding(self, inst_id: str, funding_time_ms: int, rate: float, mark_px: float) -> float:
        """Books funding for positions open at the funding timestamp. Idempotent. Longs pay positive rates."""
        total = 0.0
        for p in self.positions.values():
            if p.inst_id != inst_id or not (p.entry_ts_ms < funding_time_ms):
                continue
            if not self.store.funding_mark(p.id, funding_time_ms):
                continue
            amount = -p.side * p.qty_open * mark_px * rate
            p.funding += amount
            total += amount
            self.store.add_ledger(funding_time_ms, p.id, "funding", amount, f"rate={rate}")
            self._save_pos(p)
        return total
