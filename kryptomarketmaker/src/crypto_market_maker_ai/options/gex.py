"""Gamma exposure (GEX), walls, gamma flip and sensitivity analysis.

IMPORTANT: dealer positioning is NOT observable from open interest. Every signed GEX number here
is conditional on an explicit *scenario assumption* (see SCENARIOS). Outputs carry the scenario name.

Units: GEX is the USD (quote currency) delta that must be re-hedged for a 1 % move of the underlying:
    GEX_i = sign_i * gamma_i [1/USD] * OI_i [coin] * S^2 [USD^2] * 0.01
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from . import black

DAY_MS = 86_400_000

# sign applied to (call, put) gamma from the dealer's perspective
SCENARIOS: dict[str, tuple[int, int]] = {
    # classic equity-index assumption: customers overwrite calls and buy puts -> dealers long calls, short puts
    "classic": (+1, -1),
    # customers buy all options (speculative demand) -> dealers short gamma everywhere
    "dealer_short_all": (-1, -1),
    # customers sell all options (yield strategies) -> dealers long gamma everywhere
    "dealer_long_all": (+1, +1),
}


@dataclass(frozen=True)
class OptionQuote:
    underlying: str      # e.g. "BTC"
    expiry_ms: int
    strike: float
    kind: str            # 'C' | 'P'
    oi_coin: float       # open interest in coins of underlying
    iv: float            # annualised, 1.0 = 100 %
    forward: float       # forward/underlying price used by the venue
    ts_ms: int
    source: str          # "okx" | "deribit" | "synthetic"
    volume_coin: float = 0.0


@dataclass
class StrikeGex:
    strike: float
    call_gex: float = 0.0   # unsigned magnitude, USD per 1 % move
    put_gex: float = 0.0
    call_oi: float = 0.0
    put_oi: float = 0.0
    net: float = 0.0        # signed under the scenario


@dataclass
class GexProfile:
    underlying: str
    spot: float
    ts_ms: int
    scenario: str
    source: str
    strikes: list[StrikeGex] = field(default_factory=list)
    total_net: float = 0.0
    total_abs: float = 0.0
    call_wall: float | None = None
    put_wall: float | None = None
    flip: float | None = None
    regime: str = "UNKNOWN"          # POSITIVE | NEGATIVE | UNKNOWN (conditional on scenario)
    n_quotes: int = 0
    wall_metric: str = "gamma"
    is_assumption: bool = True       # always True: dealer sign is assumed, not observed

    def significant_levels(self, min_frac: float = 0.35) -> list[tuple[float, float]]:
        """Strikes whose total gamma magnitude is >= min_frac of the largest one. [(strike, magnitude)]."""
        mags = [(s.strike, s.call_gex + s.put_gex) for s in self.strikes]
        if not mags:
            return []
        top = max(m for _, m in mags)
        if top <= 0:
            return []
        return sorted((k, m) for k, m in mags if m >= min_frac * top)

    def share(self, strike: float, side: str) -> float:
        """Share of one strike in the total call (side='C') or put (side='P') gamma."""
        tot = sum(s.call_gex if side == "C" else s.put_gex for s in self.strikes)
        for s in self.strikes:
            if s.strike == strike and tot > 0:
                return (s.call_gex if side == "C" else s.put_gex) / tot
        return 0.0


def expiry_weight(dte_days: float, mode: str = "none", half_life_days: float = 7.0) -> float:
    """Extra weight on top of the natural 1/sqrt(T) scaling of gamma. Own extension (category D)."""
    if mode == "none":
        return 1.0
    if mode == "exp_decay":
        return 0.5 ** (dte_days / half_life_days)
    raise ValueError(f"unknown expiry weighting {mode!r}")


def _valid(q: OptionQuote, now_ms: int, max_dte_days: float | None) -> bool:
    if q.kind not in ("C", "P") or q.expiry_ms <= now_ms:
        return False
    if not (q.strike > 0 and q.forward > 0 and q.oi_coin > 0):
        return False
    if not (math.isfinite(q.iv) and 0.01 <= q.iv <= 5.0):
        return False
    if max_dte_days is not None and (q.expiry_ms - now_ms) / DAY_MS > max_dte_days:
        return False
    return True


def quote_gex(q: OptionQuote, spot: float, now_ms: int, iv_shift: float = 0.0,
              ref_spot: float | None = None) -> float:
    """Unsigned GEX magnitude of one quote at a (hypothetical) spot.

    ref_spot is the spot at which q.forward was observed; the forward is shifted proportionally
    (basis ratio F/S kept constant). With ref_spot=None the venue forward is used unchanged.
    """
    T = black.years_to_expiry(q.expiry_ms, now_ms)
    fwd = q.forward if not ref_spot else q.forward * spot / ref_spot
    sigma = max(q.iv * (1.0 + iv_shift), 0.01)
    g = black.gamma(fwd, q.strike, T, sigma)
    return g * q.oi_coin * spot * spot * 0.01


def total_net_gex(quotes: list[OptionQuote], spot: float, now_ms: int, scenario: str,
                  weighting: str = "none", iv_shift: float = 0.0, ref_spot: float | None = None) -> float:
    cs, ps = SCENARIOS[scenario]
    tot = 0.0
    for q in quotes:
        w = expiry_weight((q.expiry_ms - now_ms) / DAY_MS, weighting)
        tot += (cs if q.kind == "C" else ps) * w * quote_gex(q, spot, now_ms, iv_shift, ref_spot)
    return tot


def find_flip(quotes: list[OptionQuote], spot: float, now_ms: int, scenario: str,
              weighting: str = "none", span: float = 0.20, steps: int = 80, iv_shift: float = 0.0) -> float | None:
    """Spot level closest to current spot where scenario net GEX changes sign (IV held sticky-strike)."""
    if not quotes:
        return None
    xs = [spot * (1 - span + 2 * span * i / steps) for i in range(steps + 1)]
    ys = [total_net_gex(quotes, x, now_ms, scenario, weighting, iv_shift, ref_spot=spot) for x in xs]
    crossings = []
    for i in range(steps):
        y0, y1 = ys[i], ys[i + 1]
        if y0 == 0:
            crossings.append(xs[i])
        elif y0 * y1 < 0:
            crossings.append(xs[i] + (xs[i + 1] - xs[i]) * (-y0) / (y1 - y0))
    return min(crossings, key=lambda x: abs(x - spot)) if crossings else None


def compute_profile(quotes: list[OptionQuote], spot: float, now_ms: int, scenario: str = "classic",
                    max_dte_days: float | None = 7.0, weighting: str = "none",
                    wall_metric: str = "gamma", iv_shift: float = 0.0, with_flip: bool = True,
                    ref_spot: float | None = None) -> GexProfile:
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario!r}")
    if wall_metric not in ("gamma", "oi"):
        raise ValueError("wall_metric must be 'gamma' or 'oi'")
    if not (spot > 0):
        raise ValueError("spot must be positive")
    qs = [q for q in quotes if _valid(q, now_ms, max_dte_days)]
    prof = GexProfile(underlying=qs[0].underlying if qs else "", spot=spot, ts_ms=now_ms, scenario=scenario,
                      source=",".join(sorted({q.source for q in qs})), n_quotes=len(qs), wall_metric=wall_metric)
    if not qs:
        return prof
    cs, ps = SCENARIOS[scenario]
    by: dict[float, StrikeGex] = {}
    for q in qs:
        w = expiry_weight((q.expiry_ms - now_ms) / DAY_MS, weighting)
        g = w * quote_gex(q, spot, now_ms, iv_shift, ref_spot)
        s = by.setdefault(q.strike, StrikeGex(q.strike))
        if q.kind == "C":
            s.call_gex += g
            s.call_oi += q.oi_coin
            s.net += cs * g
        else:
            s.put_gex += g
            s.put_oi += q.oi_coin
            s.net += ps * g
    prof.strikes = [by[k] for k in sorted(by)]
    prof.total_net = sum(s.net for s in prof.strikes)
    prof.total_abs = sum(s.call_gex + s.put_gex for s in prof.strikes)
    ckey = (lambda s: s.call_gex) if wall_metric == "gamma" else (lambda s: s.call_oi)
    pkey = (lambda s: s.put_gex) if wall_metric == "gamma" else (lambda s: s.put_oi)
    cw = max(prof.strikes, key=ckey)
    pw = max(prof.strikes, key=pkey)
    prof.call_wall = cw.strike if ckey(cw) > 0 else None
    prof.put_wall = pw.strike if pkey(pw) > 0 else None
    if with_flip:
        prof.flip = find_flip(qs, spot, now_ms, scenario, weighting, iv_shift=iv_shift)
    if prof.total_abs > 0:
        prof.regime = "POSITIVE" if prof.total_net > 0 else "NEGATIVE"
    return prof


def sensitivity(quotes: list[OptionQuote], spot: float, now_ms: int, base_scenario: str = "classic",
                max_dte_days: float | None = 7.0, iv_shifts: tuple[float, ...] = (-0.2, 0.2),
                spot_shifts: tuple[float, ...] = (-0.01, 0.01)) -> dict:
    """Re-compute key outputs under IV/spot bumps and alternative dealer scenarios.

    Returns a dict with per-case results and stability flags used by the signal evaluator.
    """
    base = compute_profile(quotes, spot, now_ms, base_scenario, max_dte_days)
    cases: dict[str, dict] = {}

    def rec(name: str, p: GexProfile) -> None:
        cases[name] = {"call_wall": p.call_wall, "put_wall": p.put_wall, "flip": p.flip,
                       "total_net": p.total_net, "regime": p.regime}

    rec("base", base)
    for sh in iv_shifts:
        rec(f"iv{sh:+.0%}", compute_profile(quotes, spot, now_ms, base_scenario, max_dte_days, iv_shift=sh))
    for sh in spot_shifts:
        rec(f"spot{sh:+.1%}", compute_profile(quotes, spot * (1 + sh), now_ms, base_scenario, max_dte_days,
                                               ref_spot=spot))
    for sc in SCENARIOS:
        if sc != base_scenario:
            rec(f"scenario:{sc}", compute_profile(quotes, spot, now_ms, sc, max_dte_days))
    bumps = [v for k, v in cases.items() if k.startswith(("iv", "spot"))]
    return {
        "cases": cases,
        "walls_stable": all(c["call_wall"] == base.call_wall and c["put_wall"] == base.put_wall for c in bumps),
        "regime_stable_bumps": all(c["regime"] == base.regime for c in bumps),
        # regime sign depends on the unobservable dealer assumption if scenarios disagree
        "regime_scenario_dependent": len({v["regime"] for k, v in cases.items()
                                          if k == "base" or k.startswith("scenario:")}) > 1,
    }


def scale_levels(profile: GexProfile, ratio: float) -> dict:
    """Map option-underlying levels to the traded instrument (perp) via price ratio perp/index.

    Mirrors the interview practice of converting NDX levels into NQ prices.
    """
    f = lambda x: None if x is None else x * ratio
    return {
        "call_wall": f(profile.call_wall), "put_wall": f(profile.put_wall), "flip": f(profile.flip),
        "significant": [(k * ratio, m) for k, m in profile.significant_levels()],
        "regime": profile.regime, "scenario": profile.scenario, "total_net": profile.total_net,
        "total_abs": profile.total_abs, "ts_ms": profile.ts_ms, "source": profile.source,
        "n_quotes": profile.n_quotes,
        "call_wall_share": profile.share(profile.call_wall, "C") if profile.call_wall else 0.0,
        "put_wall_share": profile.share(profile.put_wall, "P") if profile.put_wall else 0.0,
    }
