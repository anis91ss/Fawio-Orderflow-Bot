#!/usr/bin/env bash
# Functional check with live market data. Hard cap: 15 minutes. Paper only.
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHONPATH=src python3 -m crypto_market_maker_ai check-instruments
PYTHONPATH=src python3 -m crypto_market_maker_ai live-check --minutes "${1:-10}"
