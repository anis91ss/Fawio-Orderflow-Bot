import pytest

from crypto_market_maker_ai.models import interface as mi
from crypto_market_maker_ai.reporting import stats


def tr(net, coin="BTC", strat="gamma_wall_reversal", ts=0, regime="POS_GAMMA|NORMAL", fees=1.0):
    return {"coin": coin, "strategy": strat, "side": "LONG", "net": net, "gross": net + fees, "fees": fees,
            "funding": 0.0, "slippage": 0.0, "exit_ts_ms": ts + 10, "signal_ts_ms": ts, "regime": regime,
            "signal": {"score": 70, "confirmations": {"rr_net": 2.0, "orderflow": True}}}


def test_summary_statistics():
    s = stats.summarise([tr(10, ts=1), tr(-5, ts=2), tr(20, ts=3), tr(-15, ts=4)])
    assert s["trades"] == 4 and s["win_rate"] == 0.5
    assert s["avg_win"] == 15 and s["avg_loss"] == -10
    assert s["profit_factor"] == pytest.approx(30 / 20) and s["expectancy"] == 2.5
    assert s["max_drawdown"] == 15 and s["net"] == 10 and s["fees"] == 4.0 and not s["sample_sufficient"]
    empty = stats.summarise([])
    assert empty["trades"] == 0 and empty["win_rate"] is None and empty["profit_factor"] is None


def test_report_covers_all_ten_combinations(tmp_path):
    coins, strategies = ["BTC", "ETH", "SOL", "XRP", "ZEC"], ["gamma_wall_reversal", "gamma_driven_breakout"]
    trades = [tr(10, ts=1), tr(-4, ts=2, regime="NEG_GAMMA|EXPANDING"), tr(3, coin="ETH", strat=strategies[1])]
    rep = stats.build_report(trades, coins, strategies, {"ZEC": "data-inactive"}, "synthetic")
    assert len(rep["combinations"]) == 10
    assert rep["combinations"]["BTC/gamma_wall_reversal"]["by_regime"]["NEG_GAMMA|EXPANDING"]["net"] == -4
    assert rep["combinations"]["ZEC/gamma_driven_breakout"]["data_status"] == "data-inactive"
    j, m = stats.write_report(rep, tmp_path)
    assert "SYNTHETIC" in m.read_text() and j.exists()


def test_model_interface_has_no_lookahead():
    trades = [tr(1, ts=i * 100_000_000) for i in range(10)]
    train, test = mi.chronological_split(trades, 0.3, embargo_ms=50_000_000)
    assert train and test and max(t["exit_ts_ms"] for t in train) < min(t["signal_ts_ms"] for t in test)
    row = mi.feature_row(trades[0])
    assert row["orderflow"] == 1.0 and row["score"] == 70 and "net" not in row
    assert mi.NullModel().predict_proba(row) is None
