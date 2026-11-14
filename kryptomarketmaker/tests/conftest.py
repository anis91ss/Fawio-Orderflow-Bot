import pytest

from crypto_market_maker_ai.data import synthetic as syn
from crypto_market_maker_ai.market_structure import structure as ms
from crypto_market_maker_ai.options import gex
from crypto_market_maker_ai.strategies.base import Context


def make_ctx(closes, vols=None, put_heavy=False, flow=None, coin="BTC", levels=True, sessions=None,
             level_age_min=0.0, problems=None):
    """Context on SYNTHETIC data. Levels are computed at spot 100000 with ratio 1."""
    cs = syn.candles_from_closes(closes, vols=vols)
    now = cs[-1].ts_ms + 60_000
    lv = sens = None
    if levels:
        q = syn.chain(now_ms=now, put_heavy=put_heavy)
        lv = gex.scale_levels(gex.compute_profile(q, 100_000.0, now), 1.0)
        lv.update(spot=closes[0], ts_ms=now - int(level_age_min * 60_000))
        sens = gex.sensitivity(q, 100_000.0, now)
    return Context(coin, f"{coin}-USDT-SWAP", now, cs, ms.analyse(cs), lv, problems or [], flow, sens,
                   ms.is_major_expiry_day(now), ms.in_sessions(now, sessions))


def mirror(closes):
    return [200_000.0 - c for c in closes]


@pytest.fixture
def ctx_factory():
    return make_ctx
