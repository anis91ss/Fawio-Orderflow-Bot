"""Rule-based signal quality score (0-100). Deterministic; no model, no LLM.

The weights are engineering defaults (category D), not fitted parameters. They exist so that later
paper-trading data can be used to test whether the score has any predictive value at all.
"""
from __future__ import annotations

from ..risk.fees import MAKER, FeeSchedule
from ..risk.sizing import exec_cost_per_coin
from ..strategies.base import NO_TRADE, Context, Signal

DEFAULTS = {"min_score": 50.0, "min_rr_net": 1.2}


def net_reward_risk(sig: Signal, fees: FeeSchedule, entry_liquidity: str, slippage_bps: float,
                    spread_bps: float) -> float | None:
    """(reward to TP1 - costs) / (risk to stop + costs), per coin, after fees and execution costs."""
    if None in (sig.entry, sig.stop, sig.tp1):
        return None
    d = sig.side
    reward, risk = d * (sig.tp1 - sig.entry), d * (sig.entry - sig.stop)
    if reward <= 0 or risk <= 0:
        return None
    e_exec = exec_cost_per_coin(sig.entry, slippage_bps, spread_bps) if entry_liquidity != MAKER else 0.0
    s_exec = exec_cost_per_coin(sig.stop, slippage_bps, spread_bps)
    fee_in = sig.entry * fees.rate(entry_liquidity)
    win_cost = e_exec + fee_in + sig.tp1 * fees.maker           # TP rests in the book -> maker
    loss_cost = e_exec + fee_in + s_exec + sig.stop * fees.taker  # stop is a taker exit
    net_reward = reward - win_cost
    return net_reward / (risk + loss_cost) if net_reward > 0 else 0.0


def evaluate(sig: Signal, ctx: Context, fees: FeeSchedule, entry_liquidity: str, slippage_bps: float,
             spread_bps: float, params: dict | None = None) -> Signal:
    """Sets sig.score; downgrades to NO_TRADE if the score or the net reward:risk is insufficient."""
    p = {**DEFAULTS, **(params or {})}
    if sig.action == NO_TRADE:
        return sig
    rr = net_reward_risk(sig, fees, entry_liquidity, slippage_bps, spread_bps)
    parts: dict[str, float] = {}
    lv, sens = ctx.levels or {}, ctx.sensitivity or {}
    share = lv.get(f"{sig.level_kind}_share") if sig.level_kind in ("call_wall", "put_wall") else None
    parts["level_quality"] = 25.0 * min((share if share is not None else 0.2) / 0.4, 1.0)
    parts["walls_stable"] = 15.0 if sens.get("walls_stable") else 0.0
    parts["regime_robust"] = 10.0 if sens and not sens.get("regime_scenario_dependent", True) else 0.0
    flow = sig.confirmations.get("orderflow")
    parts["orderflow"] = 15.0 if flow is True else 5.0 if flow is None else 0.0
    parts["reward_risk"] = 0.0 if rr is None else 25.0 * min(rr / 3.0, 1.0)
    age_min = (ctx.now_ms - lv.get("ts_ms", 0)) / 60_000 if lv else 1e9
    parts["freshness"] = 10.0 if age_min <= 5 else 5.0 if age_min <= 15 else 0.0
    if "TP_R_FALLBACK" in sig.flags:
        parts["fallback_penalty"] = -10.0
    sig.score = max(0.0, min(100.0, sum(parts.values())))
    sig.confirmations["score_parts"] = parts
    sig.confirmations["rr_net"] = rr
    reject = []
    if rr is None or rr < p["min_rr_net"]:
        reject.append(f"net reward:risk {rr if rr is None else round(rr, 2)} < {p['min_rr_net']}")
    if sig.score < p["min_score"]:
        reject.append(f"signal score {sig.score:.0f} < {p['min_score']:.0f}")
    if reject:
        sig.reasons = [f"rejected {sig.action} setup"] + reject + sig.reasons
        sig.action = NO_TRADE
    return sig
