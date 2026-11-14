#!/usr/bin/env bash
# Unattended paper trading (simulation only). Stop with Ctrl+C; state is restored on restart.
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHONPATH=src exec python3 -m crypto_market_maker_ai run "$@"
