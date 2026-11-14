"""Deribit public option data (free, no account) as supplementary source.

Used for underlyings without OKX options (SOL, XRP: linear USDC options) and as cross-check for BTC/ETH.
Endpoint: GET /api/v2/public/get_book_summary_by_currency?currency=<BTC|ETH|USDC>&kind=option
open_interest is reported in units of the underlying coin; mark_iv in percent.
"""
from __future__ import annotations

import datetime as dt

from ..options.gex import OptionQuote
from .http import DataError, JsonHttpClient, Transport

ALLOWED = ("/api/v2/public/",)
MONTHS = {m: i + 1 for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"])}
# coin -> (deribit currency parameter, instrument prefix)
ROUTES = {"BTC": ("BTC", "BTC-"), "ETH": ("ETH", "ETH-"),
          "SOL": ("USDC", "SOL_USDC-"), "XRP": ("USDC", "XRP_USDC-")}


def parse_instrument(name: str) -> tuple[str, int, float, str]:
    """'BTC-27DEC24-100000-C' or 'XRP_USDC-27DEC24-0d55-P' -> (coin, expiry_ms, strike, kind)."""
    parts = name.split("-")
    if len(parts) != 4 or parts[3] not in ("C", "P"):
        raise ValueError(f"not a Deribit option: {name}")
    coin = parts[0].split("_")[0]
    ds = parts[1]
    day, mon, yr = int(ds[:-5]), MONTHS[ds[-5:-2]], 2000 + int(ds[-2:])
    exp = dt.datetime(yr, mon, day, 8, tzinfo=dt.timezone.utc)  # 08:00 UTC expiry
    return coin, int(exp.timestamp() * 1000), float(parts[2].replace("d", ".")), parts[3]


class DeribitClient:
    def __init__(self, base_url: str = "https://www.deribit.com", transport: Transport | None = None, **kw):
        self.http = JsonHttpClient(base_url, ALLOWED, transport=transport, **kw)

    def supports(self, coin: str) -> bool:
        return coin in ROUTES

    def option_chain(self, coin: str) -> list[OptionQuote]:
        if coin not in ROUTES:
            return []
        currency, prefix = ROUTES[coin]
        resp = self.http.get("/api/v2/public/get_book_summary_by_currency",
                             {"currency": currency, "kind": "option"})
        rows = resp.get("result") if isinstance(resp, dict) else None
        if not isinstance(rows, list):
            raise DataError(f"Deribit malformed response: {str(resp)[:200]}")
        out = []
        for r in rows:
            name = r.get("instrument_name", "")
            if not name.startswith(prefix):
                continue
            try:
                c, exp_ms, strike, kind = parse_instrument(name)
            except (ValueError, KeyError):
                continue
            iv, fwd, oi = r.get("mark_iv"), r.get("underlying_price"), r.get("open_interest")
            if not iv or not fwd or oi is None:
                continue
            out.append(OptionQuote(c, exp_ms, strike, kind, float(oi), float(iv) / 100.0, float(fwd),
                                   int(r.get("creation_timestamp", 0)), "deribit",
                                   float(r.get("volume") or 0.0)))
        return out
