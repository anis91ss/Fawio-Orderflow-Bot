"""Black-76 pricing and Greeks on the forward price.

Conventions (see docs/mathematical_models.md):
- F forward/futures price in quote currency (USD/USDT/USDC) per 1 coin
- K strike in the same unit, T time to expiry in years (ACT/365), sigma annualised IV (1.0 = 100 %)
- r continuously compounded rate, default 0 (crypto options are margined, forward already carries basis)
- Delta/Gamma are per 1 coin of underlying: delta dimensionless, gamma in 1/quote-currency
"""
from __future__ import annotations

import math

SQRT_2PI = math.sqrt(2.0 * math.pi)
YEAR_SECONDS = 365.0 * 24 * 3600
MIN_T = 5 * 60 / YEAR_SECONDS  # floor of 5 minutes to keep expiring options finite


def norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / SQRT_2PI


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _check(F: float, K: float, T: float, sigma: float) -> None:
    if not (F > 0 and K > 0 and T > 0 and sigma > 0):
        raise ValueError(f"invalid Black-76 inputs F={F} K={K} T={T} sigma={sigma}")
    if not all(map(math.isfinite, (F, K, T, sigma))):
        raise ValueError("non-finite Black-76 input")


def d1_d2(F: float, K: float, T: float, sigma: float) -> tuple[float, float]:
    _check(F, K, T, sigma)
    vol_t = sigma * math.sqrt(T)
    d1 = (math.log(F / K) + 0.5 * vol_t * vol_t) / vol_t
    return d1, d1 - vol_t


def price(kind: str, F: float, K: float, T: float, sigma: float, r: float = 0.0) -> float:
    """Option value in quote currency per 1 coin. kind: 'C' or 'P'."""
    d1, d2 = d1_d2(F, K, T, sigma)
    df = math.exp(-r * T)
    if kind == "C":
        return df * (F * norm_cdf(d1) - K * norm_cdf(d2))
    if kind == "P":
        return df * (K * norm_cdf(-d2) - F * norm_cdf(-d1))
    raise ValueError(f"kind must be 'C' or 'P', got {kind!r}")


def delta(kind: str, F: float, K: float, T: float, sigma: float, r: float = 0.0) -> float:
    d1, _ = d1_d2(F, K, T, sigma)
    df = math.exp(-r * T)
    if kind == "C":
        return df * norm_cdf(d1)
    if kind == "P":
        return df * (norm_cdf(d1) - 1.0)
    raise ValueError(f"kind must be 'C' or 'P', got {kind!r}")


def gamma(F: float, K: float, T: float, sigma: float, r: float = 0.0) -> float:
    """d(delta)/dF, identical for calls and puts. Unit: 1/quote currency."""
    d1, _ = d1_d2(F, K, T, sigma)
    return math.exp(-r * T) * norm_pdf(d1) / (F * sigma * math.sqrt(T))


def vega(F: float, K: float, T: float, sigma: float, r: float = 0.0) -> float:
    """dPrice/dSigma per 1.00 (=100 vol points) change in sigma."""
    d1, _ = d1_d2(F, K, T, sigma)
    return math.exp(-r * T) * F * norm_pdf(d1) * math.sqrt(T)


def premium_adjusted_delta(kind: str, F: float, K: float, T: float, sigma: float, r: float = 0.0) -> float:
    """Delta of an inverse (coin-settled) option whose premium is paid in coin.

    PA delta = BS delta - price/F. Relevant for OKX/Deribit BTC and ETH inverse options.
    """
    return delta(kind, F, K, T, sigma, r) - price(kind, F, K, T, sigma, r) / F


def implied_vol(kind: str, target_price: float, F: float, K: float, T: float, r: float = 0.0,
                lo: float = 1e-4, hi: float = 10.0, tol: float = 1e-8, max_iter: int = 200) -> float | None:
    """Bisection on Black-76 price. Returns None if the price is outside no-arbitrage bounds."""
    if not (F > 0 and K > 0 and T > 0) or target_price is None or target_price <= 0:
        return None
    df = math.exp(-r * T)
    intrinsic = df * max(F - K, 0.0) if kind == "C" else df * max(K - F, 0.0)
    upper = df * F if kind == "C" else df * K
    if target_price < intrinsic - 1e-12 or target_price >= upper:
        return None
    if price(kind, F, K, T, lo, r) > target_price or price(kind, F, K, T, hi, r) < target_price:
        return None
    for _ in range(max_iter):
        mid = 0.5 * (lo + hi)
        if price(kind, F, K, T, mid, r) > target_price:
            hi = mid
        else:
            lo = mid
        if hi - lo < tol:
            break
    return 0.5 * (lo + hi)


def years_to_expiry(expiry_ms: int, now_ms: int) -> float:
    """ACT/365 year fraction, floored at MIN_T. Raises if already expired."""
    if expiry_ms <= now_ms:
        raise ValueError("option already expired")
    return max((expiry_ms - now_ms) / 1000.0 / YEAR_SECONDS, MIN_T)
