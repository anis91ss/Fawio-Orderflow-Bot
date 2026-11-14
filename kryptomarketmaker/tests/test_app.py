"""End-to-end pipeline on SYNTHETIC data through the same App code path that live operation uses."""
import copy

import pytest

from crypto_market_maker_ai.app import App
from crypto_market_maker_ai.config import load_config, validate_config
from crypto_market_maker_ai.data import synthetic as syn
from crypto_market_maker_ai.data.http import DataError
from crypto_market_maker_ai.data.models import FundingRate, OrderFlow
from crypto_market_maker_ai.data.storage import Store

M = 60_000


class FakeOkx:
    def __init__(self, closes, vols=None, put_heavy=False):
        self.all = syn.candles_from_closes(closes, vols=vols)
        self.visible, self.put_heavy, self.fail, self.funding = len(self.all), put_heavy, False, []

    def now(self):
        return self.all[self.visible - 1].ts_ms + M + 1000

    def instrument(self, inst_id, inst_type="SWAP"):
        return syn.spec(inst_id) if inst_id.startswith("BTC") else None

    def account_fee_rates(self, *a):
        return None

    def candles(self, inst_id, bar="1m", limit=300, ct_val=1.0):
        if self.fail:
            raise DataError("simulated outage")
        return self.all[max(0, self.visible - limit):self.visible]

    def order_flow(self, inst_id):
        return OrderFlow()

    def funding_history(self, inst_id, limit=10):
        return self.funding

    def option_chain(self, family):
        px = self.all[self.visible - 1].close
        return syn.chain(now_ms=self.now(), put_heavy=self.put_heavy, forward=px)


def make(tmp_path, closes, vols=None, put_heavy=False, visible=None, db="a.sqlite"):
    cfg = load_config()
    cfg = copy.deepcopy(cfg)
    cfg["instruments"]["coins"] = {
        "BTC": {"swap": "BTC-USDT-SWAP", "spot": "BTC-USDT", "options": [{"source": "okx", "family": "BTC-USD"}]},
        "ZEC": {"swap": "ZEC-USDT-SWAP", "spot": "ZEC-USDT", "options": []}}
    cfg["strategies"]["options_analytics"]["refresh_minutes"] = 0
    fake = FakeOkx(closes, vols, put_heavy)
    if visible:
        fake.visible = visible
    app = App(cfg, Store(tmp_path / db, "synthetic"), fake, None, clock=fake.now)
    app.start()
    return app, fake


def test_default_config_matches_agreed_parameters():
    cfg = load_config()
    r, f = cfg["risk"], cfg["fees"]
    assert (r["start_equity"], r["leverage"], r["risk_per_trade"], r["max_daily_loss"], r["mode"]) == \
        (10000, 1, 0.005, 0.02, "paper")
    assert (f["swap"]["maker"], f["swap"]["taker"], f["spot"]["maker"], f["spot"]["taker"]) == \
        (0.0002, 0.0005, 0.0008, 0.0010)
    assert list(cfg["instruments"]["coins"]) == ["BTC", "ETH", "SOL", "XRP", "ZEC"]
    assert cfg["instruments"]["coins"]["ZEC"]["options"] == []
    bad = copy.deepcopy(cfg); bad["risk"]["mode"] = "live"
    with pytest.raises(ValueError):
        validate_config(bad)
    bad = copy.deepcopy(cfg); bad["risk"]["risk_per_trade"] = 0.5
    with pytest.raises(ValueError):
        validate_config(bad)


def test_reversal_trade_end_to_end_and_no_forced_trades(tmp_path):
    base = syn.reversal_path()
    rally = [base[-1] + 300 * i for i in range(1, 9)]
    app, fake = make(tmp_path, base + rally, visible=len(base) - 1)
    s = app.cycle()
    assert s["ZEC"] == {"skipped": "instrument unavailable on OKX (not traded)"}
    assert s["BTC"]["signals"]["gamma_wall_reversal"].startswith("NO_TRADE")      # nothing forced
    assert not app.engine.orders and not app.engine.positions
    fake.visible += 1
    s = app.cycle()
    assert s["BTC"]["signals"] == {"gamma_wall_reversal": "LONG",
                                   "gamma_driven_breakout": s["BTC"]["signals"]["gamma_driven_breakout"]}
    assert s["BTC"]["signals"]["gamma_driven_breakout"].startswith("NO_TRADE")
    (o,) = app.engine.orders.values()
    assert o.plan["risk"] <= 50.0 and o.qty * o.plan["ref_px"] <= 4000.0 + 1e-6
    assert app.cycle()["BTC"]["new_bars"] == 0 and len(app.engine.orders) == 1    # same bar: no duplicate
    fake.visible += 1
    s = app.cycle()
    assert s["BTC"]["signals"]["gamma_wall_reversal"] == "position open" and len(app.engine.positions) == 1
    fake.visible = len(fake.all)
    app.cycle()
    (t,) = app.store.load_trades()
    assert t["exit_reasons"][-1] == "take_profit_1" and t["net"] > 0 and t["data_origin"] == "synthetic"
    # under the 'classic' assumption the put wall lies in negative-gamma territory (recorded, not filtered)
    assert t["regime"].startswith("NEG_GAMMA") and t["market_data"]["levels"]["put_wall"] == pytest.approx(99000, rel=1e-3)
    assert app.engine.equity() == pytest.approx(10_000 + t["net"])
    n = app.store.db.execute("SELECT COUNT(*) FROM signals WHERE action='LONG'").fetchone()[0]
    assert n == 1 and app.store.db.execute("SELECT COUNT(*) FROM gex_snapshots").fetchone()[0] > 0


def test_breakout_trade_and_failed_breakout_invalidation(tmp_path):
    closes, vols = syn.breakout_path()
    after = [closes[-1] - 20, closes[-1] + 330]          # falls a little, then snaps back above the level
    app, fake = make(tmp_path, closes + after, vols + [300.0, 300.0], put_heavy=True, visible=len(closes) - 1)
    app.cycle()
    fake.visible += 1
    assert app.cycle()["BTC"]["signals"]["gamma_driven_breakout"] == "SHORT"
    fake.visible += 1
    app.cycle()
    assert len(app.engine.positions) == 1
    fake.visible += 1
    app.cycle()
    (t,) = app.store.load_trades()
    assert t["side"] == "SHORT" and (t["exit_reasons"][-1].startswith("invalidated") or
                                     t["exit_reasons"][-1] == "stop_loss")
    assert t["net"] < 0 and -t["net"] <= 50.0 * 1.5       # loss stays in the order of the risk budget


def test_daily_loss_limit_blocks_new_trades(tmp_path):
    base = syn.reversal_path()
    app, fake = make(tmp_path, base, visible=len(base) - 1)
    app.cycle()
    app.store.add_ledger(fake.now(), "X", "pnl", -200.0, "simulated earlier losses today")
    fake.visible += 1
    s = app.cycle()["BTC"]["signals"]["gamma_wall_reversal"]
    assert s.startswith("NO_TRADE: risk: daily loss limit") and not app.engine.orders


def test_data_outage_causes_no_action_and_restart_restores_state(tmp_path):
    base = syn.reversal_path()
    rally = [base[-1] + 300 * i for i in range(1, 9)]
    app, fake = make(tmp_path, base + rally, visible=len(base) - 1)
    app.cycle(); fake.visible += 1; app.cycle(); fake.visible += 1; app.cycle()
    assert len(app.engine.positions) == 1
    fake.fail = True
    assert "error" in app.cycle()["BTC"] and len(app.engine.positions) == 1
    app.store.close()
    app2, fake2 = make(tmp_path, base + rally, visible=fake.visible)
    assert len(app2.engine.positions) == 1                                 # restored from SQLite
    fake2.funding = [FundingRate("BTC-USDT-SWAP", fake2.all[fake.visible].ts_ms, 0.0001)]
    fake2.visible = len(fake2.all)
    app2.cycle()
    (t,) = app2.store.load_trades()
    assert t["funding"] < 0 and t["net"] == pytest.approx(t["gross"] - t["slippage"] - t["fees"] + t["funding"])


def test_stale_market_data_is_rejected(tmp_path):
    base = syn.reversal_path()
    app, fake = make(tmp_path, base)
    app.clock = lambda: fake.now() + 30 * M
    assert "candle_problems" in app.cycle()["BTC"]
