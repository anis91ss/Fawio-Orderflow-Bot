import math

import pytest

from crypto_market_maker_ai.options import black

F, K, T, S = 100.0, 105.0, 0.25, 0.6


def test_known_atm_value():
    # Black-76 ATM: F*(N(d1)-N(-d1)) with d1 = sigma*sqrt(T)/2 = 0.1
    assert black.price("C", 100, 100, 1.0, 0.2) == pytest.approx(7.965567455, abs=1e-8)
    assert black.price("P", 100, 100, 1.0, 0.2) == pytest.approx(7.965567455, abs=1e-8)


def test_put_call_parity():
    for r in (0.0, 0.05):
        lhs = black.price("C", F, K, T, S, r) - black.price("P", F, K, T, S, r)
        assert lhs == pytest.approx(math.exp(-r * T) * (F - K), abs=1e-10)


def test_delta_matches_finite_difference():
    h = 1e-3
    for kind in ("C", "P"):
        num = (black.price(kind, F + h, K, T, S) - black.price(kind, F - h, K, T, S)) / (2 * h)
        assert black.delta(kind, F, K, T, S) == pytest.approx(num, abs=1e-7)
    assert black.delta("C", F, K, T, S) - black.delta("P", F, K, T, S) == pytest.approx(1.0)


def test_gamma_matches_finite_difference_and_is_same_for_calls_and_puts():
    h = 1e-2
    for kind in ("C", "P"):
        num = (black.delta(kind, F + h, K, T, S) - black.delta(kind, F - h, K, T, S)) / (2 * h)
        assert black.gamma(F, K, T, S) == pytest.approx(num, rel=1e-6)
    assert black.gamma(F, K, T, S) > 0


def test_gamma_peaks_near_the_money_and_grows_towards_expiry():
    assert black.gamma(100, 100, T, S) > black.gamma(100, 130, T, S)
    assert black.gamma(100, 100, 1 / 365, S) > black.gamma(100, 100, 30 / 365, S)


def test_vega_matches_finite_difference():
    h = 1e-5
    num = (black.price("C", F, K, T, S + h) - black.price("C", F, K, T, S - h)) / (2 * h)
    assert black.vega(F, K, T, S) == pytest.approx(num, rel=1e-6)


def test_implied_vol_roundtrip_and_bounds():
    for kind in ("C", "P"):
        px = black.price(kind, F, K, T, S)
        assert black.implied_vol(kind, px, F, K, T) == pytest.approx(S, abs=1e-6)
    assert black.implied_vol("C", 0.0, F, K, T) is None
    assert black.implied_vol("C", F + 1, F, K, T) is None          # above upper bound
    assert black.implied_vol("P", 0.5, 100, 120, T) is None        # below intrinsic


def test_premium_adjusted_delta():
    pa = black.premium_adjusted_delta("C", F, K, T, S)
    assert pa == pytest.approx(black.delta("C", F, K, T, S) - black.price("C", F, K, T, S) / F)
    assert pa < black.delta("C", F, K, T, S)


def test_invalid_inputs_raise():
    for bad in ((0, K, T, S), (F, -1, T, S), (F, K, 0, S), (F, K, T, 0), (float("nan"), K, T, S)):
        with pytest.raises(ValueError):
            black.gamma(*bad)
    with pytest.raises(ValueError):
        black.price("X", F, K, T, S)


def test_years_to_expiry():
    assert black.years_to_expiry(365 * 86_400_000, 0) == pytest.approx(1.0)
    assert black.years_to_expiry(1000, 0) == black.MIN_T
    with pytest.raises(ValueError):
        black.years_to_expiry(0, 1)
