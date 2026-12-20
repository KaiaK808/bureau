#!/bin/bash
# Check prompt provenance and exercise offline regeneration in disposable repositories.
set -euo pipefail
PYTHONDONTWRITEBYTECODE=1 python3 -B "$(dirname "$0")/goldens_test.py" "$@"
