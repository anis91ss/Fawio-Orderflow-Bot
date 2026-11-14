"""Interface for later statistical models. Nothing is trained here.

Intended use once enough real paper trades exist: a model estimates P(win) for a rule-based signal and
may veto it. It never creates signals on its own and never relaxes a risk limit.
"""
from __future__ import annotations

from typing import Protocol

FEATURES = ["score", "rr_net", "wall_share", "approach_speed_atr", "slope_atr", "volume_z",
            "vol_expansion", "clearance_atr", "orderflow"]


class SignalModel(Protocol):
    version: str

    def fit(self, rows: list[dict], labels: list[int]) -> None: ...
    def predict_proba(self, row: dict) -> float | None: ...


class NullModel:
    """Default: no opinion. Keeps the pipeline purely deterministic."""
    version = "null-0"

    def fit(self, rows: list[dict], labels: list[int]) -> None:
        return None

    def predict_proba(self, row: dict) -> float | None:
        return None


def feature_row(trade: dict) -> dict:
    """Features known at signal time only (no look-ahead), extracted from a stored trade record."""
    sig = trade.get("signal", {})
    conf = sig.get("confirmations", {})
    row = {"coin": trade["coin"], "strategy": trade["strategy"], "side": trade["side"],
           "signal_ts_ms": trade["signal_ts_ms"], "regime": trade.get("regime"), "score": sig.get("score")}
    for k in FEATURES[1:]:
        v = conf.get(k)
        row[k] = (1.0 if v is True else 0.0 if v is False else v)
    return row


def chronological_split(trades: list[dict], test_frac: float = 0.3, embargo_ms: int = 24 * 3_600_000
                        ) -> tuple[list[dict], list[dict]]:
    """Time-ordered train/test split. Training trades must be *closed* before the test period starts,
    minus an embargo, so that no information leaks backwards."""
    ts = sorted(trades, key=lambda t: t["signal_ts_ms"])
    if not ts:
        return [], []
    cut = ts[int(len(ts) * (1 - test_frac))]["signal_ts_ms"] if len(ts) > 1 else ts[0]["signal_ts_ms"]
    train = [t for t in ts if t["exit_ts_ms"] < cut - embargo_ms]
    test = [t for t in ts if t["signal_ts_ms"] >= cut]
    return train, test
