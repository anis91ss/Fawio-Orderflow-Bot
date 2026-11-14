import pytest

from crypto_market_maker_ai.data import synthetic as syn
from crypto_market_maker_ai.options import black, gex
from crypto_market_maker_ai.options.gex import OptionQuote

NOW = syn.T0
EXP = NOW + 86_400_000


def q(kind, strike, oi, iv=0.5, fwd=100.0, exp=EXP):
    return OptionQuote("BTC", exp, strike, kind, oi, iv, fwd, NOW, "synthetic")


def test_gex_unit_formula():
    quote = q("C", 100.0, 10.0)
    g = black.gamma(100.0, 100.0, black.years_to_expiry(EXP, NOW), 0.5)
    assert gex.quote_gex(quote, 100.0, NOW) == pytest.approx(g * 10.0 * 100.0 ** 2 * 0.01)


def test_walls_and_signs_classic():
    p = gex.compute_profile(syn.chain(now_ms=NOW), 100_000.0, NOW)
    assert (p.call_wall, p.put_wall) == (101_000.0, 99_000.0)
    cw = next(s for s in p.strikes if s.strike == 101_000.0)
    assert cw.net == pytest.approx(cw.call_gex - cw.put_gex)        # calls +, puts - under 'classic'
    assert p.total_abs > 0 and p.is_assumption and p.scenario == "classic"


def test_scenarios_change_sign_but_not_walls():
    ch = syn.chain(now_ms=NOW)
    short = gex.compute_profile(ch, 100_000.0, NOW, "dealer_short_all")
    long_ = gex.compute_profile(ch, 100_000.0, NOW, "dealer_long_all")
    assert short.regime == "NEGATIVE" and long_.regime == "POSITIVE"
    assert short.total_net == pytest.approx(-long_.total_net)
    assert (short.call_wall, short.put_wall) == (long_.call_wall, long_.put_wall)
    with pytest.raises(ValueError):
        gex.compute_profile(ch, 100_000.0, NOW, "made_up")


def test_gamma_flip_is_a_zero_of_net_gex():
    ch = [q("P", 95.0, 1000.0), q("C", 105.0, 1000.0)]
    p = gex.compute_profile(ch, 100.0, NOW)
    assert p.flip is not None and 95.0 < p.flip < 105.0
    eps = 0.2
    lo = gex.total_net_gex(ch, p.flip - eps, NOW, "classic", ref_spot=100.0)
    hi = gex.total_net_gex(ch, p.flip + eps, NOW, "classic", ref_spot=100.0)
    assert lo < 0 < hi                                               # negative below, positive above


def test_no_flip_when_sign_never_changes():
    assert gex.compute_profile([q("C", 100.0, 10.0)], 100.0, NOW).flip is None


def test_filters_invalid_and_far_expiries():
    ch = [q("C", 100.0, 10.0), q("C", 100.0, 0.0), q("P", 100.0, 5.0, iv=9.0), q("P", 90.0, 5.0, exp=NOW - 1),
          q("C", 110.0, 99.0, exp=NOW + 30 * 86_400_000)]
    p = gex.compute_profile(ch, 100.0, NOW, max_dte_days=7)
    assert p.n_quotes == 1 and p.put_wall is None and p.call_wall == 100.0
    assert gex.compute_profile(ch, 100.0, NOW, max_dte_days=None).n_quotes == 2
    empty = gex.compute_profile([], 100.0, NOW)
    assert empty.regime == "UNKNOWN" and empty.call_wall is None


def test_oi_wall_metric_and_expiry_weighting():
    ch = [q("C", 100.0, 10.0), q("C", 140.0, 500.0)]                 # far strike: big OI, tiny gamma
    assert gex.compute_profile(ch, 100.0, NOW, wall_metric="gamma").call_wall == 100.0
    assert gex.compute_profile(ch, 100.0, NOW, wall_metric="oi").call_wall == 140.0
    assert gex.expiry_weight(7, "exp_decay", 7) == pytest.approx(0.5)
    assert gex.expiry_weight(3, "none") == 1.0


def test_sensitivity_and_scaling():
    ch = syn.chain(now_ms=NOW)
    s = gex.sensitivity(ch, 100_000.0, NOW)
    assert s["walls_stable"] is True and s["regime_scenario_dependent"] is True
    assert {"base", "iv-20%", "iv+20%", "scenario:dealer_short_all"} <= set(s["cases"])
    lv = gex.scale_levels(gex.compute_profile(ch, 100_000.0, NOW), 1.001)
    assert lv["put_wall"] == pytest.approx(99_000.0 * 1.001)
    assert 0 < lv["put_wall_share"] <= 1 and lv["scenario"] == "classic"
