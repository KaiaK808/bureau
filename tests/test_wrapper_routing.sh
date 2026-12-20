#!/bin/bash
# Project launch routing and disabled controls; only local fake prefixes.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHONDONTWRITEBYTECODE=1 python3 "$ROOT/tests/wrapper_routing_test.py"
