import math

import pytest

from crypto_market_maker_ai.data import synthetic as syn
from crypto_market_maker_ai.risk import fees as F
from crypto_market_maker_ai.risk.sizing import RiskLimits, check_new_trade, position_size

SWAP = F.FeeSchedule(0.0002, 0.0005)
SPOT = F.FeeSchedule(0.0008, 0.0010)


def test_reference_example_1000_usdt():
    assert SWAP.fee(1.0, 1000.0, F.MAKER) == pytest.approx(0.20)
    assert SWAP.fee(1.0, 1000.0, F.TAKER) == pytest.approx(0.50)
    assert SPOT.fee(1.0, 1000.0, F.MAKER) == pytest.approx(0.80)
    assert SPOT.fee(1.0, 1000.0, F.TAKER) == pytest.approx(1.00)


@pytest.mark.parametrize("combo,expected", [
    ((F.MAKER, F.MAKER), 0.40), ((F.MAKER, F.TAKER), 0.70), ((F.TAKER, F.MAKER), 0.70), ((F.TAKER, F.TAKER), 1.00)])
def test_four_entry_exit_combinations(combo, expected):
    assert SWAP.round_trip(1.0, 1000.0, 1000.0, *combo) == pytest.approx(expected)


def test_fee_uses_actual_fill_value_per_leg():
    # exit at a higher price costs more than the entry leg
    assert SWAP.round_trip(2.0, 1000.0, 1100.0, F.TAKER, F.TAKER) == pytest.approx(2 * 1000 * 0.0005 + 2 * 1100 * 0.0005)
    with pytest.raises(ValueError):
        SWAP.fee(1.0, 1000.0, "limit")


def test_limit_order_is_not_automatically_maker():
    assert F.classify_limit(+1, 99.0, 99.5, 100.0) == F.MAKER
    assert F.classify_limit(+1, 100.0, 99.5, 100.0) == F.TAKER       # buy limit at the ask crosses
    assert F.classify_limit(-1, 100.5, 99.5, 100.0) == F.MAKER
    assert F.classify_limit(-1, 99.5, 99.5, 100.0) == F.TAKER


def test_position_size_respects_risk_budget_including_costs():
    r = position_size(10_000, 0.005, 100.0, 98.0, 1, syn.spec(ct_val=1.0, lot=0.01, min_sz=0.01), SWAP,
                      slippage_bps=2, spread_bps=1, leverage=10)
    assert r.ok and r.est_loss_at_stop <= 50.0 + 1e-9
    assert r.est_loss_at_stop > r.qty_coin * 2.0                     # more than the bare stop distance
    assert r.qty_coin == pytest.approx(round(r.qty_coin / 0.01) * 0.01)
    no_cost = 50.0 / 2.0
    assert r.qty_coin < no_cost


def test_position_size_short_and_notional_cap():
    spec = syn.spec(ct_val=0.01, lot=0.01, min_sz=0.01)
    r = position_size(10_000, 0.005, 100_000.0, 100_050.0, -1, spec, SWAP, leverage=1, max_notional_frac=0.4)
    assert r.ok and r.notional <= 4_000.0 + 1e-6 and r.est_loss_at_stop < 50.0


@pytest.mark.parametrize("kwargs,frag", [
    (dict(stop=101.0), "loss side"), (dict(entry=float("nan")), "non-finite"), (dict(equity=0), "invalid"),
    (dict(spec=None), "specification"), (dict(side=0), "invalid")])
def test_position_size_no_trade_cases(kwargs, frag):
    base = dict(equity=10_000, risk_frac=0.005, entry=100.0, stop=98.0, side=1, spec=syn.spec(ct_val=1.0),
                fees=SWAP)
    base.update(kwargs)
    r = position_size(**base)
    assert not r.ok and frag in r.reason


def test_size_below_minimum_is_no_trade():
    r = position_size(100, 0.005, 100_000.0, 99_000.0, 1, syn.spec(ct_val=0.01, lot=1, min_sz=1), SWAP)
    assert not r.ok and "minimum" in r.reason


def test_daily_loss_and_exposure_limits():
    lim = RiskLimits()
    ok = dict(day_start_equity=10_000, pnl_today=0.0, open_risk=0.0, new_risk=50.0, open_positions=0,
              open_notional=0.0, new_notional=4_000.0, equity=10_000)
    assert check_new_trade(lim, **ok) == (True, "")
    assert not check_new_trade(lim, **{**ok, "pnl_today": -200.0})[0]            # 2 % reached
    assert not check_new_trade(lim, **{**ok, "pnl_today": -120.0, "open_risk": 50.0})[0]   # 120+50+50 > 200
    assert check_new_trade(lim, **{**ok, "pnl_today": +500.0, "open_risk": 150.0})[0]     # profits do not raise the limit use
    assert not check_new_trade(lim, **{**ok, "open_positions": 5})[0]
    assert not check_new_trade(lim, **{**ok, "open_notional": 7_000.0})[0]       # 1x leverage
    assert not check_new_trade(lim, **{**ok, "pnl_today": math.nan})[0]
