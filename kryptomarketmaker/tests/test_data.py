import json

import pytest

from crypto_market_maker_ai.data import deribit, okx, validation
from crypto_market_maker_ai.data import synthetic as syn
from crypto_market_maker_ai.data.http import DataError, ForbiddenEndpoint, JsonHttpClient
from crypto_market_maker_ai.data.models import Candle
from crypto_market_maker_ai.data.storage import Store

M = 60_000


class FakeTransport:
    """Deterministic transport: maps path substrings to (status, body) or a list of them (sequence)."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, url, headers):
        self.calls.append(url)
        for frag, resp in self.routes.items():
            if frag in url:
                if isinstance(resp, list):
                    resp = resp.pop(0) if len(resp) > 1 else resp[0]
                if isinstance(resp, Exception):
                    raise resp
                status, body = resp
                return status, body if isinstance(body, str) else json.dumps(body)
        return 404, "{}"


def ok(data):
    return 200, {"code": "0", "msg": "", "data": data}


def client(routes):
    t = FakeTransport(routes)
    return okx.OkxClient(transport=t, sleep=lambda s: None, min_interval_s=0), t


# ---- HTTP safety and resilience -------------------------------------------------------------------
def test_order_endpoints_are_unreachable():
    c, t = client({})
    for path in ("/api/v5/trade/order", "/api/v5/trade/batch-orders", "/api/v5/account/set-leverage",
                 "/api/v5/asset/withdrawal"):
        with pytest.raises(ForbiddenEndpoint):
            c.http.get(path)
    assert t.calls == [] and not hasattr(c.http, "post")


def test_retry_on_rate_limit_and_network_error_then_success():
    c, t = client({"/public/time": [(429, "{}"), ConnectionError("reset"), ok([{"ts": "1700000000000"}])]})
    assert c.server_time_ms() == 1_700_000_000_000 and len(t.calls) == 3


def test_gives_up_with_data_error_and_does_not_retry_client_errors():
    c, t = client({"/public/time": (503, "down")})
    with pytest.raises(DataError):
        c.server_time_ms()
    assert len(t.calls) == 5
    c, t = client({"/public/time": (400, "bad")})
    with pytest.raises(DataError):
        c.server_time_ms()
    assert len(t.calls) == 1
    c, _ = client({"/public/time": (200, "not json")})
    with pytest.raises(DataError):
        c.server_time_ms()
    c, _ = client({"/public/time": (200, {"code": "50011", "msg": "rate limit", "data": []})})
    with pytest.raises(DataError):
        c.server_time_ms()


def test_rate_limiter_waits_between_requests():
    slept, now = [], [0.0]
    h = JsonHttpClient("https://x", ("/a",), min_interval_s=0.5, transport=lambda u, hd: (200, "{}"),
                       sleep=lambda s: (slept.append(s), now.__setitem__(0, now[0] + s)), clock=lambda: now[0])
    h.get("/a"); h.get("/a")
    assert slept == [pytest.approx(0.5)]


# ---- OKX parsing ------------------------------------------------------------------------------------
def test_instrument_spec_and_missing_instrument():
    row = {"instId": "BTC-USDT-SWAP", "ctVal": "0.01", "ctMult": "1", "tickSz": "0.1", "lotSz": "0.01",
           "minSz": "0.01", "state": "live"}
    c, _ = client({"instId=BTC-USDT-SWAP": ok([row]), "instId=ZEC-USDT-SWAP": ok([]),
                   "instId=FOO-USDT-SWAP": (200, {"code": "51001", "msg": "Instrument ID doesn't exist", "data": []})})
    s = c.instrument("BTC-USDT-SWAP")
    assert s.ct_val == 0.01 and s.lot_sz == 0.01 and s.tradable
    assert c.instrument("ZEC-USDT-SWAP") is None and c.instrument("FOO-USDT-SWAP") is None


def test_candles_sorted_confirmed_and_volume_in_coins():
    rows = [["120000", "101", "102", "100", "101.5", "50", "0.5", "50", "0"],
            ["60000", "100", "101", "99", "101", "200", "2.0", "200", "1"]]
    c, _ = client({"/market/candles": ok(rows)})
    cs = c.candles("BTC-USDT-SWAP")
    assert [x.ts_ms for x in cs] == [60000, 120000] and cs[0].vol_coin == 2.0
    assert cs[0].confirmed and not cs[1].confirmed
    assert c.candles("BTC-USDT")[0].vol_coin == 200.0                     # spot: base volume column


def test_option_id_and_chain_join():
    assert okx.parse_option_inst_id("BTC-USD-250627-100000-C")[1:] == (1_751_011_200_000, 100000.0, "C")
    with pytest.raises(ValueError):
        okx.parse_option_inst_id("BTC-USDT-SWAP")
    summ = [{"instId": "BTC-USD-250627-100000-C", "markVol": "0.55", "fwdPx": "99000", "ts": "1"},
            {"instId": "BTC-USD-250627-90000-P", "markVol": "", "fwdPx": "99000", "ts": "1"},
            {"instId": "garbage"}]
    oi = [{"instId": "BTC-USD-250627-100000-C", "oi": "100", "oiCcy": "12.5"}]
    c, _ = client({"/public/opt-summary": ok(summ), "/public/open-interest": ok(oi)})
    (q,) = c.option_chain("BTC-USD")
    assert (q.strike, q.kind, q.oi_coin, q.iv, q.forward, q.source) == (100000.0, "C", 12.5, 0.55, 99000.0, "okx")


def test_order_flow_degrades_gracefully_and_funding_parsing():
    trades = [{"side": "buy", "sz": "3"}, {"side": "sell", "sz": "1"}]
    c, _ = client({"/market/trades": ok(trades), "/market/books": (503, "x"),
                   "/public/funding-rate-history": ok([{"fundingTime": "200", "realizedRate": "0.0001"},
                                                       {"fundingTime": "100", "fundingRate": "-0.0002"}])})
    f = c.order_flow("BTC-USDT-SWAP")
    assert f.trade_imbalance == pytest.approx(0.5) and f.book_imbalance is None and f.spread_bps is None
    h = c.funding_history("BTC-USDT-SWAP")
    assert [(x.funding_time_ms, x.rate) for x in h] == [(100, -0.0002), (200, 0.0001)]


def test_account_fees_need_credentials(monkeypatch):
    for k in ("OKX_API_KEY", "OKX_API_SECRET", "OKX_API_PASSPHRASE"):
        monkeypatch.delenv(k, raising=False)
    c, t = client({})
    assert c.account_fee_rates("SWAP", "BTC-USDT") is None and t.calls == []
    for k in ("OKX_API_KEY", "OKX_API_SECRET", "OKX_API_PASSPHRASE"):
        monkeypatch.setenv(k, "dummy")
    c, t = client({"/account/trade-fee": ok([{"makerU": "-0.00015", "takerU": "-0.0004"}])})
    assert c.account_fee_rates("SWAP", "BTC-USDT") == {"maker": 0.00015, "taker": 0.0004, "source": "okx_account_api"}


# ---- Deribit ------------------------------------------------------------------------------------------
def test_deribit_parsing_and_routing():
    assert deribit.parse_instrument("BTC-27JUN25-100000-C") == ("BTC", 1_751_011_200_000, 100000.0, "C")
    assert deribit.parse_instrument("XRP_USDC-5JUL25-2d35-P")[2:] == (2.35, "P")
    rows = [{"instrument_name": "SOL_USDC-27JUN25-150-C", "mark_iv": 80.0, "underlying_price": 148.0,
             "open_interest": 1200.0, "creation_timestamp": 5},
            {"instrument_name": "XRP_USDC-27JUN25-2d5-C", "mark_iv": 90.0, "underlying_price": 2.4,
             "open_interest": 10.0},
            {"instrument_name": "SOL_USDC-27JUN25-150-P", "mark_iv": None, "underlying_price": 148.0,
             "open_interest": 1.0}]
    t = FakeTransport({"get_book_summary_by_currency": (200, {"result": rows})})
    d = deribit.DeribitClient(transport=t, sleep=lambda s: None, min_interval_s=0)
    (q,) = d.option_chain("SOL")
    assert (q.underlying, q.strike, q.iv, q.oi_coin, q.source) == ("SOL", 150.0, 0.8, 1200.0, "deribit")
    assert "currency=USDC" in t.calls[0]
    assert d.option_chain("ZEC") == [] and not d.supports("ZEC")
    bad = deribit.DeribitClient(transport=FakeTransport({"get_book": (200, {"error": "x"})}), sleep=lambda s: None)
    with pytest.raises(DataError):
        bad.option_chain("BTC")


# ---- Validation -----------------------------------------------------------------------------------------
def cs(n=80, start=0):
    return [Candle(start + i * M, 100, 101, 99, 100, 5.0) for i in range(n)]


def test_candle_validation():
    good = cs()
    now = good[-1].ts_ms + M + 1000
    assert validation.validate_candles(good, M, now, min_bars=70) == []
    assert "too few" in validation.validate_candles(good[:10], M, now, min_bars=70)[0]
    assert any("stale" in p for p in validation.validate_candles(good, M, now + 10 * M))
    bad = good[:-1] + [Candle(good[-1].ts_ms, 100, 99, 98, 100, 1.0)]
    assert any("OHLC" in p for p in validation.validate_candles(bad, M, now))
    neg = good[:-1] + [Candle(good[-1].ts_ms, -1, 101, 99, 100, 1.0)]
    assert any("non-positive" in p for p in validation.validate_candles(neg, M, now))
    dup = good + [good[-1]]
    assert any("increasing" in p for p in validation.validate_candles(dup, M, now))
    gap = good[:40] + good[50:]
    assert any("missing bars" in p for p in validation.validate_candles(gap, M, now))
    assert any("aligned" in p for p in validation.validate_candles(cs(start=7), M, now + 7))
    assert any("future" in p for p in validation.validate_candles(good, M, good[-1].ts_ms - 5 * M))


def test_chain_validation_and_clock():
    now = syn.T0
    ch = syn.chain(now_ms=now)
    assert validation.validate_chain(ch, now) == []
    assert "too few" in validation.validate_chain(ch[:4], now)[0]
    assert any("calls or puts" in p for p in validation.validate_chain([q for q in ch if q.kind == "C"], now))
    assert any("stale" in p for p in validation.validate_chain(ch, now + 3 * 3_600_000))
    assert validation.clock_skew_ok(1000, 2000) and not validation.clock_skew_ok(0, 60_000)


# ---- Storage ----------------------------------------------------------------------------------------------
def test_store_roundtrip_and_no_mixing_of_real_and_synthetic(tmp_path):
    db = tmp_path / "x.sqlite"
    s = Store(db, "synthetic")
    s.save_candles("I", "1m", cs(5) + [Candle(5 * M, 1, 1, 1, 1, 1, confirmed=False)])
    assert len(s.load_candles("I", "1m")) == 5                              # unconfirmed bar not stored
    s.set("k", {"a": 1}); s.add_ledger(10, "P1", "pnl", 5.0); s.add_ledger(20, "P1", "fee", -1.0)
    assert s.get("k") == {"a": 1} and s.ledger_sum() == 4.0 and s.ledger_sum(15) == -1.0
    assert s.funding_mark("P1", 100) and not s.funding_mark("P1", 100)
    s.close()
    with pytest.raises(ValueError):
        Store(db, "real")
    with pytest.raises(ValueError):
        Store(":memory:", "mixed")
