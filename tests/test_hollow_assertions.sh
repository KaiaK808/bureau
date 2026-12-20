#!/bin/bash
# Run the static repository assertion lint and its negative controls.
set -euo pipefail
PYTHONDONTWRITEBYTECODE=1 python3 -B "$(dirname "$0")/test_hollow_assertions.py" "$@"
