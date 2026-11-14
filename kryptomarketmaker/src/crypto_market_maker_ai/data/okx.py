"""OKX v5 market data adapter (public REST, read-only).

Endpoints used (all GET, see docs/data_sources.md):
  /api/v5/public/instruments, /public/underlying, /public/funding-rate, /public/funding-rate-history,
  /public/open-interest, /public/opt-summary, /public/liquidation-orders, /public/time
  /api/v5/market/ticker, /market/candles, /market/trades, /market/books
Optional authenticated read: /api/v5/account/trade-fee (only if credentials are supplied via env).
No /api/v5/trade/* path is reachable: the allowlist in JsonHttpClient blocks it.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import os

from ..options.gex import OptionQuote
from .http import DataError, JsonHttpClient, Transport
from .models import Candle, FundingRate, InstrumentSpec, OrderFlow

ALLOWED = ("/api/v5/public/", "/api/v5/market/", "/api/v5/rubik/", "/api/v5/account/trade-fee")
EXPIRY_HOUR_UTC = 8  # OKX options expire 08:00 UTC


def _f(x, default=None):
    try:
        return float(x) if x not in (None, "") else default
    except (TypeError, ValueError):
        return default


def parse_option_inst_id(inst_id: str) -> tuple[str, int, float, str]:
    """'BTC-USD-241227-100000-C' -> ('BTC', expiry_ms, 100000.0, 'C')."""
    parts = inst_id.split("-")
    if len(parts) != 5 or parts[4] not in ("C", "P"):
        raise ValueError(f"not an OKX option id: {inst_id}")
    d = dt.datetime.strptime(parts[2], "%y%m%d").replace(hour=EXPIRY_HOUR_UTC, tzinfo=dt.timezone.utc)
    return parts[0], int(d.timestamp() * 1000), float(parts[3]), parts[4]


class OkxClient:
    def __init__(self, base_url: str = "https://www.okx.com", transport: Transport | None = None, **kw):
        self.http = JsonHttpClient(base_url, ALLOWED, transport=transport, **kw)

    def _data(self, path: str, params: dict | None = None, headers: dict | None = None) -> list:
        resp = self.http.get(path, params, headers)
        if not isinstance(resp, dict) or str(resp.get("code")) != "0":
            raise DataError(f"OKX error on {path}: code={resp.get('code')!r} msg={resp.get('msg')!r}"
                            if isinstance(resp, dict) else f"OKX malformed response on {path}")
        data = resp.get("data")
        if not isinstance(data, list):
            raise DataError(f"OKX response without data list on {path}")
        return data

    # ---- instruments -------------------------------------------------------------------------
    def instrument(self, inst_id: str, inst_type: str = "SWAP") -> InstrumentSpec | None:
        """Returns None if the instrument does not exist (never invented)."""
        try:
            rows = self._data("/api/v5/public/instruments", {"instType": inst_type, "instId": inst_id})
        except DataError as e:
            if "51001" in str(e) or "doesn't exist" in str(e):  # instrument ID does not exist
                return None
            raise
        for r in rows:
            if r.get("instId") == inst_id:
                ct_val = 1.0 if inst_type == "SPOT" else _f(r.get("ctVal"), 0.0) * _f(r.get("ctMult"), 1.0)
                return InstrumentSpec(inst_id, inst_type, ct_val, _f(r.get("tickSz"), 0.0),
                                      _f(r.get("lotSz"), 0.0), _f(r.get("minSz"), 0.0), r.get("state", ""))
        return None

    def option_underlyings(self) -> list[str]:
        rows = self._data("/api/v5/public/underlying", {"instType": "OPTION"})
        out: list[str] = []
        for r in rows:
            out.extend(r if isinstance(r, list) else [r])
        return [str(x) for x in out]

    def server_time_ms(self) -> int:
        return int(self._data("/api/v5/public/time")[0]["ts"])

    # ---- prices ------------------------------------------------------------------------------
    def ticker(self, inst_id: str) -> dict:
        r = self._data("/api/v5/market/ticker", {"instId": inst_id})[0]
        return {"last": _f(r.get("last")), "bid": _f(r.get("bidPx")), "ask": _f(r.get("askPx")),
                "ts_ms": int(r.get("ts", 0))}

    def index_price(self, index_id: str) -> float | None:
        rows = self._data("/api/v5/market/index-tickers", {"instId": index_id})
        return _f(rows[0].get("idxPx")) if rows else None

    def candles(self, inst_id: str, bar: str = "1m", limit: int = 300, ct_val: float = 1.0) -> list[Candle]:
        """Oldest first. OKX returns [ts,o,h,l,c,vol,volCcy,volCcyQuote,confirm], newest first."""
        rows = self._data("/api/v5/market/candles", {"instId": inst_id, "bar": bar, "limit": limit})
        out = []
        for r in rows:
            if inst_id.endswith("-SWAP"):  # vol = contracts, volCcy = coins
                vol_coin = _f(r[6], None) if len(r) > 6 else None
                if vol_coin is None:
                    vol_coin = _f(r[5], 0.0) * ct_val
            else:                          # spot: vol already in base coin
                vol_coin = _f(r[5], 0.0)
            out.append(Candle(int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), vol_coin,
                              confirmed=(len(r) < 9 or str(r[8]) == "1")))
        return sorted(out, key=lambda c: c.ts_ms)

    def order_flow(self, inst_id: str, depth: int = 20, trades: int = 200) -> OrderFlow:
        """Trade and book imbalance. Missing parts stay None instead of raising."""
        ti = bi = spread = bid = ask = None
        try:
            rows = self._data("/api/v5/market/trades", {"instId": inst_id, "limit": trades})
            buy = sum(_f(r.get("sz"), 0.0) for r in rows if r.get("side") == "buy")
            sell = sum(_f(r.get("sz"), 0.0) for r in rows if r.get("side") == "sell")
            ti = (buy - sell) / (buy + sell) if buy + sell > 0 else None
        except DataError:
            pass
        try:
            b = self._data("/api/v5/market/books", {"instId": inst_id, "sz": depth})[0]
            bids = [(float(x[0]), float(x[1])) for x in b.get("bids", [])]
            asks = [(float(x[0]), float(x[1])) for x in b.get("asks", [])]
            if bids and asks:
                bid, ask = bids[0][0], asks[0][0]
                bs, a_s = sum(s for _, s in bids), sum(s for _, s in asks)
                bi = (bs - a_s) / (bs + a_s) if bs + a_s > 0 else None
                if ask > bid > 0:
                    spread = (ask - bid) / ((ask + bid) / 2) * 1e4
        except DataError:
            pass
        return OrderFlow(ti, bi, spread, bid, ask)

    # ---- derivatives -------------------------------------------------------------------------
    def funding_rate(self, inst_id: str) -> dict:
        r = self._data("/api/v5/public/funding-rate", {"instId": inst_id})[0]
        return {"rate": _f(r.get("fundingRate")), "funding_time_ms": int(r.get("fundingTime") or 0),
                "next_funding_time_ms": int(r.get("nextFundingTime") or 0)}

    def funding_history(self, inst_id: str, limit: int = 20) -> list[FundingRate]:
        rows = self._data("/api/v5/public/funding-rate-history", {"instId": inst_id, "limit": limit})
        out = []
        for r in rows:
            rate = _f(r.get("realizedRate"), _f(r.get("fundingRate")))
            if rate is not None and r.get("fundingTime"):
                out.append(FundingRate(inst_id, int(r["fundingTime"]), rate))
        return sorted(out, key=lambda x: x.funding_time_ms)

    def open_interest(self, inst_id: str, inst_type: str = "SWAP") -> dict | None:
        rows = self._data("/api/v5/public/open-interest", {"instType": inst_type, "instId": inst_id})
        if not rows:
            return None
        return {"oi_contracts": _f(rows[0].get("oi")), "oi_coin": _f(rows[0].get("oiCcy")),
                "ts_ms": int(rows[0].get("ts", 0))}

    def liquidations(self, inst_family: str, limit: int = 100) -> list[dict]:
        rows = self._data("/api/v5/public/liquidation-orders",
                          {"instType": "SWAP", "instFamily": inst_family, "state": "filled", "limit": limit})
        out = []
        for r in rows:
            for d in r.get("details", []):
                out.append({"side": d.get("side"), "pos_side": d.get("posSide"), "px": _f(d.get("bkPx")),
                            "sz": _f(d.get("sz")), "ts_ms": int(d.get("ts", 0))})
        return out

    # ---- options -----------------------------------------------------------------------------
    def option_chain(self, inst_family: str) -> list[OptionQuote]:
        """Join opt-summary (IV, forward) with open interest (oiCcy, in coins). e.g. inst_family='BTC-USD'."""
        summ = self._data("/api/v5/public/opt-summary", {"instFamily": inst_family})
        oi_rows = self._data("/api/v5/public/open-interest", {"instType": "OPTION", "instFamily": inst_family})
        oi = {r.get("instId"): _f(r.get("oiCcy"), 0.0) for r in oi_rows}
        out = []
        for r in summ:
            try:
                und, exp_ms, strike, kind = parse_option_inst_id(r["instId"])
            except (KeyError, ValueError):
                continue
            iv, fwd = _f(r.get("markVol")), _f(r.get("fwdPx"))
            if iv is None or fwd is None or fwd <= 0:
                continue
            out.append(OptionQuote(und, exp_ms, strike, kind, oi.get(r["instId"], 0.0) or 0.0, iv, fwd,
                                   int(r.get("ts", 0)), "okx"))
        return out

    # ---- optional authenticated fee lookup (read-only) -----------------------------------------
    def account_fee_rates(self, inst_type: str, inst_id_or_family: str) -> dict | None:
        """Maker/taker rates from /account/trade-fee if OKX_API_KEY/OKX_API_SECRET/OKX_API_PASSPHRASE
        are set in the environment. Keys are never written to disk. Returns None without credentials."""
        key, sec, pw = (os.environ.get(k) for k in ("OKX_API_KEY", "OKX_API_SECRET", "OKX_API_PASSPHRASE"))
        if not (key and sec and pw):
            return None
        path = "/api/v5/account/trade-fee"
        params = {"instType": inst_type}
        params["instId" if inst_type == "SPOT" else "instFamily"] = inst_id_or_family
        qs = "&".join(f"{k}={v}" for k, v in params.items())
        ts = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + \
            f"{dt.datetime.now(dt.timezone.utc).microsecond // 1000:03d}Z"
        sig = base64.b64encode(hmac.new(sec.encode(), f"{ts}GET{path}?{qs}".encode(), hashlib.sha256).digest())
        headers = {"OK-ACCESS-KEY": key, "OK-ACCESS-SIGN": sig.decode(), "OK-ACCESS-TIMESTAMP": ts,
                   "OK-ACCESS-PASSPHRASE": pw}
        rows = self._data(path, params, headers)
        if not rows:
            return None
        r = rows[0]
        maker = _f(r.get("makerU") if inst_type != "SPOT" else r.get("maker"), _f(r.get("maker")))
        taker = _f(r.get("takerU") if inst_type != "SPOT" else r.get("taker"), _f(r.get("taker")))
        if maker is None or taker is None:
            return None
        # OKX reports fees as negative numbers (rebates positive); we store cost as positive rate
        return {"maker": -maker, "taker": -taker, "source": "okx_account_api"}
