"""Strategy B: Gamma-Driven-Breakout.

NOT a strategy the interviewee trades. It is derived from (a) his description of self-reinforcing
dealer hedging (45:01-45:25) and of steep moves that 'cross the level' (1:44:34), and (b) the textbook
negative-gamma mechanism. Everything here is hypothesis (category C) with own rules (category D).
Trade in the direction of a confirmed break of a gamma level while the scenario regime is NEGATIVE.
"""
from __future__ import annotations

from .base import (LONG, SHORT, Context, Signal, common_gates, current_regime, flow_confirms, no_trade,
                   targets)

NAME = "gamma_driven_breakout"

DEFAULTS = {
    "enabled": True,
    "require_negative_gamma": True,
    "break_atr": 0.3,                 # close must clear the level by this many ATR
    "max_extension_atr": 2.0,         # ... but not be further away than this (no chasing)
    "min_slope": 0.4,                 # ATR per bar in break direction
    "min_volume_z": 1.5,
    "min_vol_expansion": 1.2,         # short/long realised vol
    "stop_atr": 0.8,                  # stop back inside the broken level
    "max_stop_pct": 0.015,
    "min_target_atr": 1.5,
    "allow_r_fallback": True,         # beyond the walls there is often no further gamma level
    "fallback_r": 3.0,                # 2R does not survive taker costs for stops below ~0.35 % (see docs)
    "require_orderflow": False,
    "min_flow_imbalance": 0.1,
    "use_sessions": False,
    "skip_major_expiry_day": True,
    "max_levels_age_min": 20,
    "max_hold_bars": 120,
    "reentry_atr": 0.2,               # close back inside the level by this much => failed breakout
}


def _levels(lv: dict) -> list[tuple[float, str]]:
    out = [(lv[k], k) for k in ("flip", "call_wall", "put_wall") if lv.get(k)]
    known = {x for x, _ in out}
    out += [(k, "gamma_strike") for k, _ in lv.get("significant", []) if k not in known]
    return out


def evaluate(ctx: Context, params: dict | None = None) -> Signal:
    p = {**DEFAULTS, **(params or {})}
    if not p["enabled"]:
        return no_trade(NAME, ctx, "strategy disabled")
    gate = common_gates(NAME, ctx, p, 62)
    if gate:
        return gate
    lv, st, c = ctx.levels, ctx.structure, ctx.candles
    last, prev, atr = c[-1], c[-2], st.atr
    reg = current_regime(lv, last.close)
    if p["require_negative_gamma"] and reg != "NEGATIVE":
        s = no_trade(NAME, ctx, f"gamma regime {reg}: breakout requires NEGATIVE")
        s.regime = reg
        return s
    if st.slope is None or st.volume_z is None or st.vol_expansion is None:
        return no_trade(NAME, ctx, "momentum/volume/volatility metrics unavailable")
    broken = []
    for level, kind in _levels(lv):
        for d in (1, -1):
            clear = d * (last.close - level)
            if d * (prev.close - level) <= 0 and p["break_atr"] * atr <= clear <= p["max_extension_atr"] * atr:
                broken.append((clear, level, kind, d))
    if not broken:
        s = no_trade(NAME, ctx, "no gamma level broken on the last bar")
        s.regime = reg
        return s
    _, level, kind, d = min(broken)  # most recently crossed = smallest clearance
    fails = []
    if d * st.slope < p["min_slope"]:
        fails.append(f"momentum too weak (slope {d * st.slope:.2f} < {p['min_slope']})")
    if d * (last.close - last.open) <= 0:
        fails.append("break bar closes against the break direction")
    if st.volume_z < p["min_volume_z"]:
        fails.append(f"no volume acceleration (z {st.volume_z:.2f} < {p['min_volume_z']})")
    if st.vol_expansion < p["min_vol_expansion"]:
        fails.append(f"no volatility expansion ({st.vol_expansion:.2f} < {p['min_vol_expansion']})")
    flow = flow_confirms(ctx, d, p["min_flow_imbalance"])
    if p["require_orderflow"] and flow is not True:
        fails.append("order flow does not confirm" if flow is False else "order-flow data missing")
    if fails:
        s = no_trade(NAME, ctx, f"break of {kind} {level:.6g} not confirmed", *fails)
        s.regime = reg
        return s
    entry = last.close
    stop = level - d * p["stop_atr"] * atr
    dist = d * (entry - stop)
    if dist <= 0 or dist / entry > p["max_stop_pct"]:
        return no_trade(NAME, ctx, f"stop distance {dist / entry:.3%} outside limits (risk not controllable)")
    tg = targets(lv, entry, d, p["min_target_atr"] * atr)
    flags = []
    if tg:
        tp1, tp2 = tg[0], (tg[1] if len(tg) > 1 else None)
    elif p["allow_r_fallback"]:
        tp1, tp2 = entry + d * p["fallback_r"] * dist, None
        flags.append("TP_R_FALLBACK")
    else:
        return no_trade(NAME, ctx, "no target available")
    return Signal(NAME, ctx.coin, ctx.now_ms, LONG if d > 0 else SHORT,
                  [f"confirmed {'up' if d > 0 else 'down'}-break of {kind} {level:.6g} in NEGATIVE gamma"],
                  entry, stop, tp1, tp2, level, kind, reg,
                  {"slope_atr": st.slope, "volume_z": st.volume_z, "vol_expansion": st.vol_expansion,
                   "orderflow": flow, "clearance_atr": d * (entry - level) / atr}, flags)


def invalidated(meta: dict, ctx: Context, params: dict | None = None) -> str | None:
    p = {**DEFAULTS, **(params or {})}
    d = 1 if meta["action"] == LONG else -1
    atr = ctx.structure.atr
    if atr and d * (ctx.candles[-1].close - meta["level"]) < -p["reentry_atr"] * atr:
        return f"failed breakout: close back through {meta['level_kind']} {meta['level']:.6g}"
    return None
