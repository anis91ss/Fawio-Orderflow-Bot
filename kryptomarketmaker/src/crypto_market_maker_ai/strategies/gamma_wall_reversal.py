"""Strategy A: Gamma-Wall-Reversal.

Interview basis (timestamps in docs/interview_analysis.md): wait for price to reach the largest put/call
gamma (or OI) concentration; a gentle approach is bought/sold at the level, a steep approach is only
traded after the level has been recovered; stop by structure just beyond the swing extreme; targets are
the next large levels; a level that is replaced by a new maximum is no longer traded.
Long at the put wall, short at the call wall.
"""
from __future__ import annotations

from .base import (LONG, SHORT, Context, Signal, common_gates, current_regime, flow_confirms, no_trade,
                   targets)

NAME = "gamma_wall_reversal"

DEFAULTS = {
    "enabled": True,
    # ANY | NON_NEGATIVE | POSITIVE (scenario-conditional gamma regime). Default ANY: the interview does not
    # filter by regime, and under the 'classic' sign assumption a put wall usually sits in NEGATIVE gamma,
    # so NON_NEGATIVE would silently disable most long reversals. The regime is always recorded per trade.
    "regime_filter": "ANY",
    "min_wall_share": 0.12,            # wall must hold at least this share of same-side gamma
    "touch_lookback": 6,               # bars in which the wall must have been reached
    "touch_tol_atr": 0.25,             # 'reached' = within this many ATR of the wall
    "max_pierce_atr": 1.5,             # deeper penetration => level considered broken
    "slope_bars": 5,
    "steep_slope": 0.6,                # approach speed (ATR/bar) above which a reclaim is required
    "reclaim_bars": 2,                 # consecutive closes back beyond the wall after a steep approach
    "max_entry_dist_atr": 1.0,         # do not chase: entry must be this close to the wall
    "stop_buffer_atr": 0.25,
    "min_stop_atr": 0.5,
    "max_stop_pct": 0.012,
    "min_target_atr": 1.5,
    "allow_r_fallback": False,         # fall back to R-multiple targets if no gamma level exists (ext. D)
    "fallback_r": 2.0,
    "require_orderflow": False,
    "min_flow_imbalance": 0.05,
    "use_sessions": True,
    "skip_major_expiry_day": True,
    "max_levels_age_min": 20,
    "max_hold_bars": 180,
    "wall_shift_tol_pct": 0.001,
}


def _side(ctx: Context, p: dict, direction: int) -> Signal:
    """direction=+1: long at put wall; direction=-1: short at call wall."""
    lv, st, c = ctx.levels, ctx.structure, ctx.candles
    kind = "put_wall" if direction > 0 else "call_wall"
    wall = lv.get(kind)
    if not wall:
        return no_trade(NAME, ctx, f"no {kind} available")
    share = lv.get(f"{kind}_share", 0.0)
    if share < p["min_wall_share"]:
        return no_trade(NAME, ctx, f"{kind} not dominant (share {share:.2f} < {p['min_wall_share']})")
    atr, last, n = st.atr, c[-1], p["touch_lookback"]
    look = c[-n:]
    if direction * (c[-n - 1].close - wall) <= 0:
        return no_trade(NAME, ctx, f"price did not approach {kind} from the tradable side")
    ext = lambda b: b.low if direction > 0 else b.high
    pens = [direction * (wall - ext(b)) for b in look]          # >0: pierced through the wall
    tol = p["touch_tol_atr"] * atr
    touched = [i for i, pen in enumerate(pens) if pen >= -tol]
    if not touched:
        return no_trade(NAME, ctx, f"{kind} {wall:.6g} not reached within {n} bars (waiting)")
    if max(pens) > p["max_pierce_atr"] * atr:
        return no_trade(NAME, ctx, f"{kind} pierced by more than {p['max_pierce_atr']} ATR (level broken)")
    # approach speed towards the wall, measured up to the first touch bar
    first = touched[0]
    end_offset = len(look) - first - 1
    sb, end = p["slope_bars"], len(c) - end_offset
    speed = None
    if end - sb - 1 >= 0:
        speed = -direction * (c[end - 1].close - c[end - 1 - sb].close) / (sb * atr)
    steep = speed is not None and speed >= p["steep_slope"]
    rel = direction * (last.close - wall)
    if steep:
        k = p["reclaim_bars"]
        if first > len(look) - 1 - k:
            return no_trade(NAME, ctx, "steep approach: waiting for level to be recovered")
        if not all(direction * (b.close - wall) > 0 for b in look[-k:]):
            return no_trade(NAME, ctx, "steep approach: level not yet recovered")
    else:
        if rel <= 0 or direction * (last.close - last.open) <= 0:
            return no_trade(NAME, ctx, "gentle approach: no rejection candle beyond the wall yet")
    if rel > p["max_entry_dist_atr"] * atr:
        return no_trade(NAME, ctx, "price already too far from the wall (no chasing)")
    flow = flow_confirms(ctx, direction, p["min_flow_imbalance"])
    if p["require_orderflow"] and flow is not True:
        return no_trade(NAME, ctx, "order flow does not confirm" if flow is False else "order-flow data missing")
    entry = last.close
    swing = min(b.low for b in look) if direction > 0 else max(b.high for b in look)
    stop = swing - direction * p["stop_buffer_atr"] * atr
    if direction * (entry - stop) < p["min_stop_atr"] * atr:
        stop = entry - direction * p["min_stop_atr"] * atr
    dist = direction * (entry - stop)
    if dist <= 0 or dist / entry > p["max_stop_pct"]:
        return no_trade(NAME, ctx, f"stop distance {dist / entry:.3%} outside limits (risk not controllable)")
    tg = targets(lv, entry, direction, p["min_target_atr"] * atr)
    flags = []
    if tg:
        tp1, tp2 = tg[0], (tg[1] if len(tg) > 1 else None)
    elif p["allow_r_fallback"]:
        tp1, tp2 = entry + direction * p["fallback_r"] * dist, None
        flags.append("TP_R_FALLBACK")
    else:
        return no_trade(NAME, ctx, "no gamma level available as target")
    sig = Signal(NAME, ctx.coin, ctx.now_ms, LONG if direction > 0 else SHORT,
                 [f"{'gentle' if not steep else 'steep'} approach to {kind} {wall:.6g}, "
                  f"{'rejection candle' if not steep else 'level recovered'}"],
                 entry, stop, tp1, tp2, wall, kind, current_regime(lv, entry),
                 {"approach": "steep" if steep else "gentle", "approach_speed_atr": speed,
                  "wall_share": share, "orderflow": flow, "max_pierce_atr": max(pens) / atr}, flags)
    return sig


def evaluate(ctx: Context, params: dict | None = None) -> Signal:
    p = {**DEFAULTS, **(params or {})}
    if not p["enabled"]:
        return no_trade(NAME, ctx, "strategy disabled")
    gate = common_gates(NAME, ctx, p, max(p["touch_lookback"] + p["slope_bars"] + 2, 20))
    if gate:
        return gate
    reg = current_regime(ctx.levels, ctx.candles[-1].close)
    rf = p["regime_filter"]
    if (rf == "POSITIVE" and reg != "POSITIVE") or (rf == "NON_NEGATIVE" and reg == "NEGATIVE"):
        return no_trade(NAME, ctx, f"gamma regime {reg} blocked by regime_filter={rf}")
    reasons = []
    for direction in (1, -1):
        s = _side(ctx, p, direction)
        if s.action != "NO_TRADE":
            return s
        reasons += s.reasons
    out = no_trade(NAME, ctx, *reasons)
    out.regime = reg
    return out


def invalidated(meta: dict, ctx: Context, params: dict | None = None) -> str | None:
    """Post-entry invalidation. Returns a reason string if the open trade should be closed."""
    p = {**DEFAULTS, **(params or {})}
    if ctx.levels is None:
        return None
    direction = 1 if meta["action"] == LONG else -1
    wall_now, wall_then = ctx.levels.get(meta["level_kind"]), meta["level"]
    if wall_now and direction * (wall_then - wall_now) > p["wall_shift_tol_pct"] * wall_then:
        return f"{meta['level_kind']} moved away from {wall_then:.6g} to {wall_now:.6g}"
    if p["regime_filter"] != "ANY" and current_regime(ctx.levels, ctx.candles[-1].close) == "NEGATIVE":
        return "gamma regime turned NEGATIVE"
    return None
