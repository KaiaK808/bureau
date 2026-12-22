#!/bin/bash
set -euo pipefail
python3 -B "$(dirname "$0")/suite_inherit_test.py" "$@"
