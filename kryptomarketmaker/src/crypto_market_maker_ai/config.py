"""Central configuration: four YAML files in config/, merged over code defaults."""
from __future__ import annotations

from pathlib import Path

import yaml

FILES = ("instruments", "strategies", "risk", "fees")


def load_config(config_dir: str | Path | None = None) -> dict:
    d = Path(config_dir) if config_dir else Path(__file__).resolve().parents[2] / "config"
    cfg = {}
    for name in FILES:
        f = d / f"{name}.yaml"
        if not f.exists():
            raise FileNotFoundError(f"missing config file {f}")
        cfg[name] = yaml.safe_load(f.read_text()) or {}
    validate_config(cfg)
    return cfg


def validate_config(cfg: dict) -> None:
    r, f = cfg["risk"], cfg["fees"]
    if not (0 < r["risk_per_trade"] <= 0.05):
        raise ValueError("risk_per_trade must be in (0, 5 %]")
    if not (0 < r["max_daily_loss"] <= 0.2):
        raise ValueError("max_daily_loss must be in (0, 20 %]")
    if r["leverage"] <= 0:
        raise ValueError("leverage must be positive")
    if r.get("mode", "paper") != "paper":
        raise ValueError("only mode 'paper' is supported; live trading is not implemented")
    for m in ("spot", "swap"):
        if not (0 <= f[m]["maker"] < 0.01 and 0 <= f[m]["taker"] < 0.01):
            raise ValueError(f"implausible fee for {m}")
    coins = cfg["instruments"]["coins"]
    if not coins:
        raise ValueError("no coins configured")
    for c, spec in coins.items():
        if "swap" not in spec:
            raise ValueError(f"{c}: swap instrument id missing")
