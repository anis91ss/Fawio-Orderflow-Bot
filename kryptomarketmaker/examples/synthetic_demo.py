"""SYNTHETIC end-to-end demo: gamma levels -> signal -> risk -> paper order -> exit -> report.

Run:  PYTHONPATH=src python3 examples/synthetic_demo.py
Nothing here says anything about real markets.
"""
import json

from crypto_market_maker_ai.__main__ import synthetic_selftest
from crypto_market_maker_ai.config import load_config
from crypto_market_maker_ai.data import synthetic as syn
from crypto_market_maker_ai.options import gex

cfg = load_config()
chain = syn.chain()
profile = gex.compute_profile(chain, 100_000.0, syn.T0)
print("SYNTHETIC chain:", len(chain), "quotes")
print("call wall", profile.call_wall, "| put wall", profile.put_wall, "| flip", profile.flip,
      "| regime", profile.regime, f"(scenario {profile.scenario}, assumption)")
print("sensitivity flags:", {k: v for k, v in gex.sensitivity(chain, 100_000.0, syn.T0).items() if k != "cases"})
print("pipeline:", json.dumps(synthetic_selftest(cfg), indent=2))
