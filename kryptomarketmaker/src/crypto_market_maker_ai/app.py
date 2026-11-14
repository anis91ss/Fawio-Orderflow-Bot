"""Orchestration: one deterministic cycle per poll, usable for the live check and unattended paper trading."""
from __future__ import annotations

import hashlib
import json
import logging
import statistics
import time

from . import __version__
from .data import validation
from .data.http import DataError
from .data.models import InstrumentSpec, OrderFlow
from .data.storage import Store
from .market_structure import structure as ms
from .options import gex
from .paper_trading.engine import REJECTED, PaperEngine
from .risk.fees import MAKER, TAKER, FeeSchedule, schedule_from_config
from .risk.sizing import RiskLimits, check_new_trade, position_size
from .signals import evaluator
from .strategies import gamma_breakout, gamma_wall_reversal
from .strategies.base import NO_TRADE, Context

log = logging.getLogger("cmmai")
STRATEGIES = {gamma_wall_reversal.NAME: gamma_wall_reversal, gamma_breakout.NAME: gamma_breakout}


class App:
    def __init__(self, cfg: dict, store: Store, okx, deribit=None, clock=lambda: int(time.time() * 1000)):
        self.cfg, self.store, self.okx, self.deribit, self.clock = cfg, store, okx, deribit, clock
        self.bar = cfg["instruments"].get("bar", "1m")
        self.bar_ms = validation.BAR_MS[self.bar]
        self.coins: dict = cfg["instruments"]["coins"]
        r = cfg["risk"]
        self.limits = RiskLimits(r["risk_per_trade"], r["max_daily_loss"], r["leverage"],
                                 r["max_open_positions"], r["max_notional_frac"], r["max_total_notional_frac"])
        self.exec_cfg = r.get("execution", {})
        self.fees: FeeSchedule = schedule_from_config(cfg["fees"], "swap")
        self.specs: dict[str, InstrumentSpec | None] = {}
        self.inactive: dict[str, str] = {}
        self.levels: dict[str, dict] = {}       # coin -> {"ts": ms, "levels":..., "problems": [...], "sens":...}
        self.engine: PaperEngine | None = None
        self.status: dict[str, dict] = {}

    # ---- start-up -----------------------------------------------------------------------------
    def start(self) -> None:
        """Resolve instruments and fees, then restore paper-trading state from the database."""
        for coin, c in self.coins.items():
            try:
                spec = self.okx.instrument(c["swap"], "SWAP")
            except DataError as e:
                log.warning("%s: instrument lookup failed: %s", coin, e)
                spec = None
            self.specs[coin] = spec if spec and spec.tradable else None
            if self.specs[coin] is None:
                self.inactive[coin] = "instrument unavailable on OKX (not traded)"
            elif not c.get("options"):
                self.inactive[coin] = "no option market: strategies data-inactive"
        if self.cfg["fees"].get("use_account_fees"):
            try:
                acct = self.okx.account_fee_rates("SWAP", next(iter(self.coins.values()))["swap"][:-5])
                if acct:
                    self.fees = FeeSchedule(acct["maker"], acct["taker"], acct["source"])
            except DataError as e:
                log.warning("account fee lookup failed, using config defaults: %s", e)
        self.engine = PaperEngine(self.store, self.fees, self.cfg["risk"]["start_equity"],
                                  {k: v for k, v in self.exec_cfg.items() if k != "entry_order"},
                                  self.bar_ms, __version__, self.model_version())
        log.info("started: equity=%.2f fees=%s open_positions=%d inactive=%s", self.engine.equity(),
                 self.fees, len(self.engine.positions), self.inactive)

    def model_version(self) -> str:
        h = hashlib.sha256(json.dumps(self.cfg["strategies"], sort_keys=True).encode()).hexdigest()[:8]
        return f"rules-v1+{h}"

    # ---- option levels --------------------------------------------------------------------------
    def refresh_levels(self, coin: str, perp_px: float, now_ms: int) -> dict:
        oa = self.cfg["strategies"]["options_analytics"]
        cached = self.levels.get(coin)
        if cached and now_ms - cached["ts"] < oa["refresh_minutes"] * 60_000:
            return cached
        out = {"ts": now_ms, "levels": None, "problems": [], "sens": None}
        sources = self.coins[coin].get("options") or []
        if not sources:
            out["problems"].append("no option market configured for this coin")
        for src in sources:
            try:
                if src["source"] == "okx":
                    quotes = self.okx.option_chain(src["family"])
                elif src["source"] == "deribit" and self.deribit is not None:
                    quotes = self.deribit.option_chain(coin)
                else:
                    continue
            except DataError as e:
                out["problems"].append(f"{src['source']}: {e}")
                continue
            quotes = [q for q in quotes if q.expiry_ms > now_ms
                      and (q.expiry_ms - now_ms) / gex.DAY_MS <= oa["max_dte_days"]]
            probs = validation.validate_chain(quotes, now_ms, oa.get("min_quotes", 10))
            if probs:
                out["problems"] += [f"{src['source']}: {p}" for p in probs]
                continue
            near = min(q.expiry_ms for q in quotes)
            opt_spot = statistics.median(q.forward for q in quotes if q.expiry_ms == near)
            prof = gex.compute_profile(quotes, opt_spot, now_ms, oa["scenario"], oa["max_dte_days"],
                                       oa["expiry_weighting"], oa["wall_metric"])
            lv = gex.scale_levels(prof, perp_px / opt_spot)
            lv.update(spot=perp_px, option_spot=opt_spot, ts_ms=now_ms)
            out.update(levels=lv, problems=[],
                       sens=gex.sensitivity(quotes, opt_spot, now_ms, oa["scenario"], oa["max_dte_days"]))
            self.store.save_gex(coin, now_ms, prof.source, prof.scenario,
                                {"levels": lv, "sensitivity": out["sens"]})
            break
        self.levels[coin] = out
        return out

    # ---- one cycle ------------------------------------------------------------------------------
    def cycle(self) -> dict:
        summary = {}
        for coin in self.coins:
            try:
                summary[coin] = self._cycle_coin(coin)
            except DataError as e:
                summary[coin] = {"error": str(e)}
                log.warning("%s: data error, no action: %s", coin, e)
        self.status = summary
        return summary

    def _cycle_coin(self, coin: str) -> dict:
        spec, inst = self.specs.get(coin), self.coins[coin]["swap"]
        if spec is None:
            return {"skipped": self.inactive.get(coin, "no instrument")}
        now = self.clock()
        candles = [c for c in self.okx.candles(inst, self.bar, self.cfg["instruments"].get("candle_history", 300),
                                               spec.ct_val) if c.confirmed]
        problems = validation.validate_candles(candles, self.bar_ms, now, min_bars=70)
        if problems:
            log.warning("%s: candle validation failed: %s", coin, problems)
            return {"candle_problems": problems}
        self.store.save_candles(inst, self.bar, candles)
        try:
            flow = self.okx.order_flow(inst)
        except DataError:
            flow = OrderFlow()
        key = f"last_bar:{inst}"
        last_done = self.store.get(key)
        new_bars = [c for c in candles if last_done is not None and c.ts_ms > last_done]
        if last_done is not None and candles[0].ts_ms > last_done + self.bar_ms and \
                any(p.inst_id == inst for p in self.engine.positions.values()):
            log.warning("%s: bar history gap after downtime (%d -> %d); open positions were not simulated "
                        "for the missing bars", coin, last_done, candles[0].ts_ms)
        closed = []
        funding = self._funding_events(inst)
        for b in new_bars:                      # strictly chronological: funding due before a bar, then the bar
            self._apply_funding(inst, funding, b.ts_ms, b.open)
            closed += self.engine.on_bar(inst, b, flow.spread_bps)
        self._apply_funding(inst, funding, candles[-1].ts_ms + self.bar_ms, candles[-1].close)
        self.store.set(key, candles[-1].ts_ms)
        for t in closed:
            log.info("TRADE CLOSED %s %s %s net=%.4f reasons=%s", t["coin"], t["strategy"], t["side"],
                     t["net"], t["exit_reasons"])
        last = candles[-1]
        sig_ts = last.ts_ms + self.bar_ms
        lv = self.refresh_levels(coin, last.close, now)
        st = ms.analyse(candles)
        ctx = Context(coin, inst, sig_ts, candles, st, lv["levels"], lv["problems"], flow, lv["sens"],
                      ms.is_major_expiry_day(sig_ts), ms.in_sessions(sig_ts, self.cfg["strategies"].get("sessions")))
        result = {"price": last.close, "new_bars": len(new_bars), "closed": len(closed), "signals": {},
                  "levels": bool(lv["levels"]), "level_problems": lv["problems"]}
        if last_done is not None and not new_bars:
            return result   # nothing new: signals are evaluated once per confirmed bar
        for name, mod in STRATEGIES.items():
            params = self.cfg["strategies"].get(name, {})
            open_pos = [p for p in self.engine.positions.values() if p.coin == coin and p.strategy == name]
            if open_pos:
                for p in open_pos:
                    why = mod.invalidated(p.plan.get("signal", {}), ctx, params)
                    if why:
                        t = self.engine.close_at_market(p.id, last.close, sig_ts, f"invalidated: {why}",
                                                        flow.spread_bps)
                        log.info("INVALIDATION EXIT %s %s: %s net=%s", coin, name, why, t and t["net"])
                result["signals"][name] = "position open"
                continue
            if self.engine.has_exposure(coin, name):
                result["signals"][name] = "order pending"
                continue
            result["signals"][name] = self._signal(coin, inst, spec, mod, params, ctx, flow, st, lv)
        return result

    def _signal(self, coin, inst, spec, mod, params, ctx: Context, flow: OrderFlow, st, lv) -> str:
        ex = self.exec_cfg
        entry_liq = MAKER if ex.get("entry_order") == "limit_post_only" else TAKER
        slip = ex.get("slippage_bps", 2.0)
        spread = flow.spread_bps if flow.spread_bps is not None else ex.get("default_spread_bps", 1.0)
        sig = mod.evaluate(ctx, params)
        sig = evaluator.evaluate(sig, ctx, self.fees, entry_liq, slip, spread,
                                 self.cfg["strategies"].get("evaluator"))
        label = ms.regime_label(sig.regime, st)
        order_info = None
        if sig.action != NO_TRADE:
            eq = self.engine.equity()
            size = position_size(eq, self.limits.risk_per_trade, sig.entry, sig.stop, sig.side, spec, self.fees,
                                 entry_liq, slip, spread, self.limits.leverage, self.limits.max_notional_frac)
            if not size.ok:
                sig.reasons.insert(0, f"risk: {size.reason}")
                sig.action = NO_TRADE
            else:
                day0, pnl = self.engine.day_stats(ctx.now_ms)
                ok, why = check_new_trade(self.limits, day0, pnl, self.engine.open_risk(), size.est_loss_at_stop,
                                          self.engine.open_count(), self.engine.open_notional(), size.notional, eq)
                if not ok:
                    sig.reasons.insert(0, f"risk: {why}")
                    sig.action = NO_TRADE
                else:
                    side = sig.side
                    sd = sig.to_dict()
                    sd["regime_label"] = label
                    market_data = {"levels": lv["levels"], "sensitivity_flags": {
                        k: v for k, v in (lv["sens"] or {}).items() if k != "cases"},
                        "structure": st.to_dict(), "flow": flow.__dict__, "last_bar": ctx.candles[-1].__dict__,
                        "data_origin": self.store.data_origin}
                    limit_px = None
                    if entry_liq == MAKER:
                        limit_px = (flow.best_bid if side > 0 else flow.best_ask) or sig.entry
                    o = self.engine.submit_entry(
                        coin=coin, inst_id=inst, strategy=mod.NAME, side=side, qty=size.qty_coin,
                        qty_step=spec.ct_val * spec.lot_sz, now_ms=ctx.now_ms, ref_px=sig.entry, stop=sig.stop,
                        tp1=sig.tp1, tp2=sig.tp2, order_type="limit" if entry_liq == MAKER else "market",
                        limit_px=limit_px, post_only=entry_liq == MAKER, best_bid=flow.best_bid,
                        best_ask=flow.best_ask, max_hold_bars={**mod.DEFAULTS, **params}["max_hold_bars"],
                        plan={"signal": sd, "risk": size.est_loss_at_stop, "market_data": market_data,
                              "contracts": size.contracts})
                    order_info = {"order_id": o.id, "status": o.status, "qty": size.qty_coin,
                                  "contracts": size.contracts, "risk": size.est_loss_at_stop}
                    if o.status == REJECTED:
                        sig.reasons.insert(0, f"order rejected: {o.reject_reason}")
                    log.info("ORDER %s %s %s qty=%s status=%s score=%.0f", coin, mod.NAME, sig.action,
                             size.qty_coin, o.status, sig.score or 0)
        # persist: every actionable signal, NO_TRADE only when its reasons change
        payload = sig.to_dict()
        payload.update(regime_label=label, order=order_info)
        fp = hashlib.sha256(json.dumps([sig.action, sig.reasons[:3]], sort_keys=True).encode()).hexdigest()
        k = f"sigfp:{coin}:{mod.NAME}"
        if sig.action != NO_TRADE or self.store.get(k) != fp:
            self.store.save_signal(ctx.now_ms, coin, mod.NAME, sig.action, sig.score, payload)
            self.store.set(k, fp)
        return sig.action if sig.action != NO_TRADE else f"NO_TRADE: {sig.reasons[0] if sig.reasons else ''}"

    def _funding_events(self, inst: str) -> list:
        """Funding history is only needed while a position or order exists on the instrument."""
        if not any(x.inst_id == inst for x in list(self.engine.positions.values()) + list(self.engine.orders.values())):
            return []
        try:
            return self.okx.funding_history(inst, 10)
        except DataError as e:
            log.warning("%s: funding data unavailable, funding not booked this cycle: %s", inst, e)
            return []

    def _apply_funding(self, inst: str, events: list, up_to_ms: int, mark_px: float) -> None:
        for fr in events:
            if fr.funding_time_ms <= up_to_ms:
                amt = self.engine.apply_funding(inst, fr.funding_time_ms, fr.rate, mark_px)
                if amt:
                    log.info("FUNDING %s rate=%s amount=%.6f", inst, fr.rate, amt)

    # ---- loops ----------------------------------------------------------------------------------
    def run(self, max_seconds: float | None = None, sleep=time.sleep) -> int:
        """Poll until max_seconds elapsed (None = until interrupted). Returns the number of cycles."""
        poll, t0, n = self.cfg["risk"].get("poll_seconds", 20), time.monotonic(), 0
        while max_seconds is None or time.monotonic() - t0 < max_seconds:
            s = self.cycle()
            n += 1
            log.info("cycle %d: %s", n, json.dumps(s, default=str)[:1500])
            rest = poll if max_seconds is None else min(poll, max_seconds - (time.monotonic() - t0))
            if rest > 0:
                sleep(rest)
        return n
