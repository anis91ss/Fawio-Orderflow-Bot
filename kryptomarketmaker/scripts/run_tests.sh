#!/usr/bin/env bash
# Fast deterministic unit and integration tests (no network).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHONPATH=src python3 -m pytest -q "$@"
