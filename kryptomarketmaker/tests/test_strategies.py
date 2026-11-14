from conftest import make_ctx, mirror

from crypto_market_maker_ai.data import synthetic as syn
from crypto_market_maker_ai.data.models import OrderFlow
from crypto_market_maker_ai.risk.fees import TAKER, FeeSchedule
from crypto_market_maker_ai.signals import evaluator
from crypto_market_maker_ai.strategies import gamma_breakout as B
from crypto_market_maker_ai.strategies import gamma_wall_reversal as A

FEES = FeeSchedule(0.0002, 0.0005)


# ---- Strategy A ---------------------------------------------------------------------------------
def test_reversal_long_gentle_approach_with_rejection():
    s = A.evaluate(make_ctx(syn.reversal_path()))
    assert s.action == "LONG" and s.level == 99_000.0 and s.level_kind == "put_wall"
    assert s.stop < s.entry < s.tp1 and s.tp1 == 101_000.0
    assert s.confirmations["approach"] == "gentle"


def test_reversal_waits_without_rejection_candle():
    s = A.evaluate(make_ctx(syn.reversal_path()[:-1]))
    assert s.action == "NO_TRADE" and any("rejection" in r for r in s.reasons)


def test_reversal_steep_approach_needs_recovered_level():
    assert A.evaluate(make_ctx(syn.steep_reversal_path(reclaim=1))).action == "NO_TRADE"
    s = A.evaluate(make_ctx(syn.steep_reversal_path(reclaim=2)))
    assert s.action == "LONG" and s.confirmations["approach"] == "steep"
    assert s.stop < 99_000.0 - 40                                   # below the swing low


def test_reversal_short_is_mirror_at_call_wall():
    s = A.evaluate(make_ctx(mirror(syn.reversal_path())))
    assert s.action == "SHORT" and s.level == 101_000.0 and s.tp1 == 99_000.0 and s.stop > s.entry


def test_reversal_level_broken_too_deep():
    path = syn.reversal_path()[:-2] + [98_700.0, 99_020.0]
    s = A.evaluate(make_ctx(path))
    assert s.action == "NO_TRADE"


def test_reversal_regime_filter_blocks_negative_gamma():
    s = A.evaluate(make_ctx(syn.reversal_path(), put_heavy=True), {"regime_filter": "NON_NEGATIVE"})
    assert s.action == "NO_TRADE" and "NEGATIVE" in s.reasons[0]
    assert A.evaluate(make_ctx(syn.reversal_path(), put_heavy=True)).action == "LONG"        # default ANY
    assert A.evaluate(make_ctx(syn.reversal_path()), {"regime_filter": "POSITIVE"}).action == "LONG"


def test_gates_data_inactive_stale_session_disabled_orderflow():
    s = A.evaluate(make_ctx(syn.reversal_path(), coin="ZEC", levels=False))
    assert s.action == "NO_TRADE" and s.data_inactive and "DATA_INACTIVE" in s.reasons[0]
    assert B.evaluate(make_ctx(syn.reversal_path(), coin="ZEC", levels=False)).data_inactive
    assert "stale" in A.evaluate(make_ctx(syn.reversal_path(), level_age_min=45)).reasons[0]
    assert "sessions" in A.evaluate(make_ctx(syn.reversal_path(), sessions=[["20:00", "21:00"]])).reasons[0]
    assert "disabled" in A.evaluate(make_ctx(syn.reversal_path()), {"enabled": False}).reasons[0]
    assert "problem" in A.evaluate(make_ctx(syn.reversal_path(), problems=["x"])).reasons[0]
    need = {"require_orderflow": True}
    assert A.evaluate(make_ctx(syn.reversal_path()), need).action == "NO_TRADE"               # data missing
    assert A.evaluate(make_ctx(syn.reversal_path(), flow=OrderFlow(-0.5)), need).action == "NO_TRADE"
    assert A.evaluate(make_ctx(syn.reversal_path(), flow=OrderFlow(0.3)), need).action == "LONG"


def test_reversal_invalidation_when_wall_moves():
    ctx = make_ctx(syn.reversal_path())
    meta = A.evaluate(ctx).to_dict()
    assert A.invalidated(meta, ctx) is None
    ctx.levels["put_wall"] = 98_500.0
    assert "moved" in A.invalidated(meta, ctx)


# ---- Strategy B ---------------------------------------------------------------------------------
def test_breakout_short_below_put_wall_in_negative_gamma():
    closes, vols = syn.breakout_path()
    s = B.evaluate(make_ctx(closes, vols, put_heavy=True))
    assert s.action == "SHORT" and s.level == 99_000.0 and s.regime == "NEGATIVE"
    assert s.stop > 99_000.0 > s.entry > s.tp1


def test_breakout_long_is_mirror():
    closes, vols = syn.breakout_path()
    ctx = make_ctx(mirror(closes), vols, put_heavy=True)
    ctx.levels["regime"] = "NEGATIVE"
    s = B.evaluate(ctx)
    assert s.action == "LONG" and s.level == 101_000.0 and s.stop < 101_000.0 < s.entry


def test_breakout_requires_negative_gamma_volume_and_momentum():
    closes, vols = syn.breakout_path()
    assert "requires NEGATIVE" in B.evaluate(make_ctx(closes, vols)).reasons[0]
    quiet = B.evaluate(make_ctx(closes, None, put_heavy=True))
    assert quiet.action == "NO_TRADE"
    weak = B.evaluate(make_ctx(closes, [100.0] * (len(closes) - 1) + [120.0], put_heavy=True))
    assert weak.action == "NO_TRADE" and any("volume" in r for r in weak.reasons)
    nobreak = B.evaluate(make_ctx(closes[:-1], vols[:-1], put_heavy=True))
    assert "no gamma level broken" in nobreak.reasons[0]


def test_breakout_invalidation_on_failed_break():
    closes, vols = syn.breakout_path()
    ctx = make_ctx(closes, vols, put_heavy=True)
    meta = B.evaluate(ctx).to_dict()
    assert B.invalidated(meta, ctx) is None
    back = make_ctx(closes + [99_090.0], vols + [200.0], put_heavy=True)
    assert "failed breakout" in B.invalidated(meta, back)


def test_strategies_are_independent():
    closes, vols = syn.breakout_path()
    ctx = make_ctx(closes, vols, put_heavy=True)
    assert B.evaluate(ctx).action == "SHORT" and A.evaluate(ctx).action == "NO_TRADE"
    assert A.evaluate(ctx, {"enabled": False}).reasons == ["strategy disabled"]
    assert B.evaluate(ctx, {"enabled": False}).action == "NO_TRADE"


# ---- Evaluator ----------------------------------------------------------------------------------
def test_evaluator_scores_and_rejects_poor_reward_risk():
    ctx = make_ctx(syn.reversal_path())
    good = evaluator.evaluate(A.evaluate(ctx), ctx, FEES, TAKER, 2.0, 1.0)
    assert good.action == "LONG" and 0 <= good.score <= 100 and good.confirmations["rr_net"] > 1.2
    poor = A.evaluate(ctx)
    poor.tp1 = poor.entry + 30.0                                     # reward smaller than round-trip costs
    poor = evaluator.evaluate(poor, ctx, FEES, TAKER, 2.0, 1.0)
    assert poor.action == "NO_TRADE" and "reward:risk" in " ".join(poor.reasons)
    strict = evaluator.evaluate(A.evaluate(ctx), ctx, FEES, TAKER, 2.0, 1.0, {"min_score": 101})
    assert strict.action == "NO_TRADE"


def test_evaluator_is_deterministic():
    ctx = make_ctx(syn.reversal_path())
    a = evaluator.evaluate(A.evaluate(ctx), ctx, FEES, TAKER, 2.0, 1.0)
    b = evaluator.evaluate(A.evaluate(ctx), ctx, FEES, TAKER, 2.0, 1.0)
    assert a.to_dict() == b.to_dict()
