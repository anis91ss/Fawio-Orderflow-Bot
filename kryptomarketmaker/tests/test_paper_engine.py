import pytest

from crypto_market_maker_ai.data.models import Candle
from crypto_market_maker_ai.data.storage import Store
from crypto_market_maker_ai.paper_trading import engine as E
from crypto_market_maker_ai.risk.fees import MAKER, TAKER, FeeSchedule

FEES = FeeSchedule(0.0002, 0.0005)
INST, M = "BTC-USDT-SWAP", 60_000
COST = (2.0 + 0.5) / 1e4          # slippage + half spread


def eng(store=None, **cfg):
    return E.PaperEngine(store or Store(":memory:", "synthetic"), FEES, 10_000.0,
                         {"max_participation": None, **cfg}, M, "test")


def bar(i, o, h, l, c, v=1000.0):
    return Candle(i * M, o, h, l, c, v)


def entry(e, side=1, qty=1.0, ref=100.0, stop=98.0, tp1=104.0, tp2=108.0, **kw):
    return e.submit_entry(coin="BTC", inst_id=INST, strategy="s", side=side, qty=qty, qty_step=0.01, now_ms=M,
                          ref_px=ref, stop=stop, tp1=tp1, tp2=tp2,
                          plan={"signal": {"ts_ms": M, "regime": "POSITIVE"}, "risk": 2.0}, **kw)


def test_market_entry_is_taker_with_slippage_and_fee():
    e = eng()
    o = entry(e)
    assert o.status == E.NEW and e.on_bar(INST, bar(1, 100, 101, 99.5, 100.5)) == []
    p = next(iter(e.positions.values()))
    assert o.status == E.FILLED and p.entry_liquidity == TAKER
    assert p.entry_px == pytest.approx(100 * (1 + COST)) and p.entry_raw_px == 100
    assert p.fees == pytest.approx(p.entry_px * 0.0005)
    assert e.equity() == pytest.approx(10_000 - p.fees)


def test_stop_loss_taker_and_accounting_identity():
    e = eng()
    entry(e)
    e.on_bar(INST, bar(1, 100, 101, 99.5, 100.5))
    (t,) = e.on_bar(INST, bar(2, 100.5, 100.6, 97.5, 97.8))
    assert t["exit_reasons"] == ["stop_loss"] and t["exit_liquidity"] == [TAKER]
    assert t["exit_px"] == pytest.approx(98 * (1 - COST))
    assert t["gross"] == pytest.approx(-2.0)
    assert t["net"] == pytest.approx(t["gross"] - t["slippage"] - t["fees"] + t["funding"])
    assert t["fees"] == pytest.approx(100 * (1 + COST) * 0.0005 + 98 * (1 - COST) * 0.0005)
    assert e.equity() == pytest.approx(10_000 + t["net"]) and not e.positions
    for k in ("coin", "strategy", "signal_ts_ms", "entry_ts_ms", "entry_px", "exit_px", "qty", "side", "stop",
              "tp1", "entry_liquidity", "fees", "funding", "slippage", "gross", "net", "market_data",
              "signal_reason", "regime", "software_version", "model_version"):
        assert k in t


def test_gap_through_stop_fills_at_open():
    e = eng()
    entry(e)
    e.on_bar(INST, bar(1, 100, 101, 99.5, 100.5))
    (t,) = e.on_bar(INST, bar(2, 96.0, 96.5, 95.0, 96.2))
    assert t["exit_px"] == pytest.approx(96.0 * (1 - COST))


def test_tp1_partial_maker_then_breakeven_stop():
    e = eng()
    entry(e)
    e.on_bar(INST, bar(1, 100, 101, 99.5, 100.5))
    assert e.on_bar(INST, bar(2, 100.5, 104.5, 100.2, 104.2)) == []
    p = next(iter(e.positions.values()))
    assert p.tp1_done and p.qty_open == pytest.approx(0.5) and p.stop == pytest.approx(p.entry_px)
    assert p.exits[0]["liquidity"] == MAKER and p.exits[0]["px"] == 104.0
    (t,) = e.on_bar(INST, bar(3, 104.2, 104.3, 99.9, 100.0))
    assert t["exit_reasons"] == ["take_profit_1", "breakeven_stop"] and t["net"] > 0


def test_tp1_and_tp2_and_trade_through_rule():
    e = eng()
    entry(e)
    e.on_bar(INST, bar(1, 100, 101, 99.5, 100.5))
    assert e.on_bar(INST, bar(2, 100.5, 104.0, 100.2, 103.9)) == []      # touch only: no fill
    assert not next(iter(e.positions.values())).tp1_done
    (t,) = e.on_bar(INST, bar(3, 103.9, 108.5, 103.5, 108.2))
    assert t["exit_reasons"] == ["take_profit_1", "take_profit_2"] and t["exit_liquidity"] == [MAKER, MAKER]
    assert t["gross"] == pytest.approx(0.5 * 4 + 0.5 * 8)


def test_stop_wins_when_stop_and_tp_in_same_bar():
    e = eng()
    entry(e)
    e.on_bar(INST, bar(1, 100, 101, 99.5, 100.5))
    (t,) = e.on_bar(INST, bar(2, 100.5, 109.0, 97.0, 105.0))
    assert t["exit_reasons"] == ["stop_loss"]


def test_short_position_symmetry():
    e = eng()
    entry(e, side=-1, stop=102.0, tp1=96.0, tp2=None)
    e.on_bar(INST, bar(1, 100, 100.5, 99.5, 99.8))
    p = next(iter(e.positions.values()))
    assert p.entry_px == pytest.approx(100 * (1 - COST))
    (t,) = e.on_bar(INST, bar(2, 99.8, 100.0, 95.5, 95.8))
    assert t["side"] == "SHORT" and t["exit_reasons"] == ["take_profit_1"] and t["gross"] == pytest.approx(4.0)


def test_resting_limit_is_maker_and_needs_trade_through():
    e = eng()
    o = entry(e, order_type="limit", limit_px=99.5, post_only=True, best_bid=99.9, best_ask=100.1)
    assert o.liquidity == MAKER and o.status == E.NEW
    e.on_bar(INST, bar(1, 100, 100.5, 99.5, 100.2))                     # touches 99.5 only
    assert o.status == E.NEW and not e.positions
    e.on_bar(INST, bar(2, 100.2, 100.3, 99.2, 99.6))
    p = next(iter(e.positions.values()))
    assert o.status == E.FILLED and p.entry_px == 99.5 and p.slippage == 0 and p.entry_liquidity == MAKER
    assert p.fees == pytest.approx(99.5 * 0.0002)


def test_crossing_limit_is_taker_or_rejected_when_post_only():
    e = eng()
    rej = entry(e, order_type="limit", limit_px=100.2, post_only=True, best_bid=99.9, best_ask=100.1)
    assert rej.status == E.REJECTED and not e.orders
    o = entry(e, order_type="limit", limit_px=100.2, post_only=False, best_bid=99.9, best_ask=100.1)
    assert o.liquidity == TAKER and o.type == "market"
    e.on_bar(INST, bar(1, 100, 101, 99.5, 100.5))
    assert next(iter(e.positions.values())).entry_liquidity == TAKER


def test_limit_expires_and_order_states():
    e = eng(limit_ttl_bars=2)
    o = entry(e, order_type="limit", limit_px=95.0, best_bid=99.9, best_ask=100.1)
    e.on_bar(INST, bar(1, 100, 101, 99, 100))
    assert o.status == E.NEW
    e.on_bar(INST, bar(3, 100, 101, 99, 100))
    assert o.status == E.EXPIRED and not e.orders
    o2 = entry(e)
    e.cancel(o2.id, M)
    assert o2.status == E.CANCELED


def test_partial_fills_limited_by_bar_volume():
    e = eng(max_participation=0.1)
    o = entry(e, qty=1.0)
    e.on_bar(INST, bar(1, 100, 100.5, 99.5, 100.0, v=4.0))              # max 0.4
    assert o.status == E.PARTIAL and o.filled_qty == pytest.approx(0.4)
    e.on_bar(INST, bar(2, 100, 100.5, 99.5, 100.0, v=100.0))
    p = next(iter(e.positions.values()))
    assert o.status == E.FILLED and p.qty_open == pytest.approx(1.0) and len(p.plan["fills"]) == 2
    assert p.fees == pytest.approx(sum(f["qty"] * f["px"] * 0.0005 for f in p.plan["fills"]))


def test_funding_sign_idempotency_and_timing():
    e = eng()
    entry(e)
    e.on_bar(INST, bar(1, 100, 101, 99.5, 100.5))
    assert e.apply_funding(INST, 1 * M, 0.0001, 100.0) == 0.0          # position opened at this instant: no
    assert e.apply_funding(INST, 5 * M, 0.0001, 100.0) == pytest.approx(-0.01)   # long pays positive rate
    assert e.apply_funding(INST, 5 * M, 0.0001, 100.0) == 0.0          # idempotent
    assert e.apply_funding(INST, 6 * M, -0.0002, 100.0) == pytest.approx(+0.02)
    (t,) = e.on_bar(INST, bar(7, 100.5, 100.6, 97.5, 97.8))
    assert t["funding"] == pytest.approx(0.01)
    assert t["net"] == pytest.approx(t["gross"] - t["slippage"] - t["fees"] + t["funding"])
    assert e.equity() == pytest.approx(10_000 + t["net"])


def test_time_stop_and_invalidation_exit():
    e = eng()
    e.submit_entry(coin="BTC", inst_id=INST, strategy="s", side=1, qty=1.0, qty_step=0.01, now_ms=M, ref_px=100.0,
                   stop=98.0, tp1=110.0, tp2=None, max_hold_bars=2)
    e.on_bar(INST, bar(1, 100, 101, 99.5, 100.5))
    (t,) = e.on_bar(INST, bar(2, 100.5, 101, 100, 100.8))
    assert t["exit_reasons"] == ["time_stop"]
    entry(e)
    e.on_bar(INST, bar(3, 100, 101, 99.5, 100.5))
    pid = next(iter(e.positions))
    t = e.close_at_market(pid, 100.4, 4 * M, "invalidated: test")
    assert t["exit_reasons"] == ["invalidated: test"] and t["exit_liquidity"] == [TAKER]
    assert e.close_at_market("nope", 1.0, 0, "x") is None


def test_state_survives_restart(tmp_path):
    db = tmp_path / "p.sqlite"
    e = eng(Store(db, "synthetic"))
    entry(e)
    pending = entry(e, order_type="limit", limit_px=95.0, best_bid=99.9, best_ask=100.1)
    e.on_bar(INST, bar(1, 100, 101, 99.5, 100.5))
    eq, risk = e.equity(), e.open_risk()
    e.store.close()
    e2 = eng(Store(db, "synthetic"))
    assert len(e2.positions) == 1 and pending.id in e2.orders
    assert e2.equity() == pytest.approx(eq) and e2.open_risk() == pytest.approx(risk)
    assert e2.has_exposure("BTC", "s") and e2.open_count() == 2
    (t,) = e2.on_bar(INST, bar(2, 100.5, 100.6, 97.5, 97.8))
    assert t["exit_reasons"] == ["stop_loss"] and len(e2.store.load_trades()) == 1


def test_day_stats_and_invalid_orders():
    e = eng()
    entry(e)
    e.on_bar(INST, bar(1, 100, 101, 99.5, 100.5))
    (t,) = e.on_bar(INST, bar(2, 100.5, 100.6, 97.5, 97.8))
    day0, pnl = e.day_stats(3 * M)
    assert day0 == 10_000 and pnl == pytest.approx(t["net"])
    day0, pnl = e.day_stats(86_400_000 + M)
    assert day0 == pytest.approx(10_000 + t["net"]) and pnl == 0
    with pytest.raises(ValueError):
        entry(e, stop=101.0)
    with pytest.raises(ValueError):
        entry(e, qty=0)
