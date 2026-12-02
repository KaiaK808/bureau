#!/bin/bash
# Compatibility entry point. New pipelines use run_stage_for + bureau-provider.py.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# The compatibility entry uses the same remote snapshots and secret boundary.
# shellcheck source=templates/scripts/bureau-config.sh
source "$SCRIPT_DIR/bureau-config.sh"
export BUREAU_RUNNER_IMPLEMENT=codex
SCHEMA=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --model) export BUREAU_CODEX_MODEL_IMPLEMENT="$2"; shift 2 ;;
    --sandbox) export BUREAU_SANDBOX_IMPLEMENT="$2"; shift 2 ;;
    --read-only) export BUREAU_SANDBOX_IMPLEMENT=read-only; shift ;;
    --schema) SCHEMA="$2"; shift 2 ;;
    --) shift; break ;;
    -*) echo "Unknown flag: $1" >&2; exit 2 ;;
    *) break ;;
  esac
done
ARGS=()
[ -n "$SCHEMA" ] && ARGS+=(--schema "$SCHEMA")
if [ "$#" = 1 ]; then
  run_stage_for implement ${ARGS[@]+"${ARGS[@]}"} "$1"
elif [ "$#" = 0 ]; then
  PROMPT_FILE=$(mktemp)
  trap 'rm -f "$PROMPT_FILE"' EXIT
  cat > "$PROMPT_FILE"
  run_stage_for implement ${ARGS[@]+"${ARGS[@]}"} --prompt-file "$PROMPT_FILE"
else
  echo 'Expected one prompt or stdin' >&2; exit 2
fi
