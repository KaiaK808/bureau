#!/bin/bash
# orchestrate.sh — the bureau-workflow EXECUTOR.
#
# Consumes a conflict-aware schedule (from the `conflict-aware-schedule`
# workflow brain) and drives `shepherd.sh` over it. The brain decides WHAT can
# run together; this script EXECUTES that decision durably in bash — the
# load-bearing split (planning in a workflow, execution in
# cron-friendly bash).
#
# Usage:
#   scripts/orchestrate.sh --chain TEAM-123,TEAM-124,TEAM-125,TEAM-126,TEAM-127
#       Run an explicit serial chain, one shepherd at a time, in order.
#   scripts/orchestrate.sh --schedule path/to/schedule.json
#       Read {"serialChains":[[...]],"parallelSafe":[...]} (the brain's output)
#       and run it SERIALLY (legacy default — parallelSafe flattened to chains).
#   scripts/orchestrate.sh --execute --schedule path/to/schedule.json
#       Run concurrent lanes under bureau/dispatch.lock in the common Git directory.
#       Each serialChain runs in order in one lane. Each parallelSafe ticket gets its own lane.
#
# Flags:
#   --execute          Run concurrent lanes. Serial execution takes no lane lock.
#   --max-concurrent N Overrides $BUREAU_MAX_CONCURRENT, then agents.parallel_lanes (batch default 3).
#   --no-merge         pass through to shepherd (halt before Merge)
#   --dry-run          Print the plan and shepherd commands without taking the lock.
#
# Behaviour:
#   * serialChains: each chain runs strictly in order; a ticket must reach a
#     terminal Linear state (Done) before the next starts. A non-zero shepherd
#     exit STOPS that chain/lane and is reported loudly — never silently skipped.
#   * Missing option values or a missing dispatcher exit 2. Other missing runtime helpers, execution outside Git or a different working repository stop a batch with 24.
#   * If a dispatcher, batch or stage poller holds the lock, the batch exits 21 immediately without starting a lane.
#   * Each lane keeps the exclusive lock until it finishes, even if the batch parent dies.
#   * Up to MAX_CONCURRENT lanes run in separate `.worktrees/shepherd-lane-<i>` worktrees via `shepherd.sh --worktree`.
#   * The schedule must keep conflicting tickets out of parallelSafe. Shepherds inherit BUREAU_RUNNER_* and BUREAU_CODEX_MODEL_* settings.
#
# Exit codes mirror bureau-config.sh::exit_class for the FIRST failing ticket;
# 0 only if every scheduled ticket reached Done.

set -uo pipefail

environment_error() {
  echo "orchestrate: $*" >&2
  exit 24
}

# Resolve relative file links against the directory containing each link.
SCRIPT=${BASH_SOURCE[0]}
while [ -L "$SCRIPT" ]; do
  parent=$(dirname "$SCRIPT")
  SCRIPT=$(readlink "$SCRIPT") || environment_error "cannot resolve $0"
  case "$SCRIPT" in /*) ;; *) SCRIPT="$parent/$SCRIPT" ;; esac
done
SCRIPT_DIR=$(CDPATH='' cd -P -- "$(dirname "$SCRIPT")" && pwd -P) || environment_error "cannot locate $0"
REPO_DIR=$(dirname "$SCRIPT_DIR")
# The dependency-free environment library also guards inherited numeric knobs.
# shellcheck source=templates/scripts/bureau-env.sh
source "$SCRIPT_DIR/bureau-env.sh" || environment_error "cannot load bureau-env.sh"
declare -F bureau_number >/dev/null || environment_error "bureau-env.sh lacks bureau_number"
if [ -f "${BUREAU_CONFIG:-$REPO_DIR/.bureau.json}" ]; then
  # shellcheck source=templates/scripts/bureau-config.sh
  source "$SCRIPT_DIR/bureau-config.sh" || environment_error "cannot load bureau-config.sh"
  declare -F bureau_get >/dev/null || environment_error "bureau-config.sh lacks bureau_get"
fi
# Test seam: tests inject a stub shepherd via $SHEPHERD_BIN to exercise the
# executor's concurrency / ordering / honest-exit without a real pipeline.
SHEPHERD="${SHEPHERD_BIN:-$REPO_DIR/scripts/shepherd.sh}"

CHAIN_CSV=""
SCHEDULE_FILE=""
PASSTHRU=()
DRY_RUN=0
EXECUTE=0
# The shared reader defaults to 2 for dispatch; keep the legacy batch default
# unless the configuration explicitly supplies a non-null lane cap.
MAX_CONCURRENT=3
if declare -F bureau_get >/dev/null && [ "$(bureau_get '.agents.parallel_lanes != null')" = true ]; then
  MAX_CONCURRENT="$BUREAU_PARALLEL_LANES"
fi
MAX_CONCURRENT=$(bureau_number BUREAU_MAX_CONCURRENT "${BUREAU_MAX_CONCURRENT-$MAX_CONCURRENT}" 3 1 1000)

ORIG_ARGS=("$@")
while [ $# -gt 0 ]; do
  case "$1" in
    --chain|--schedule|--max-concurrent)
      if [ "$#" -lt 2 ] || [[ "$2" == --* ]]; then
        echo "orchestrate: $1 requires a value" >&2
        exit 2
      fi ;;
  esac
  case "$1" in
    --chain)          CHAIN_CSV="$2"; shift 2 ;;
    --schedule)       SCHEDULE_FILE="$2"; shift 2 ;;
    --execute)        EXECUTE=1; shift ;;
    --max-concurrent) MAX_CONCURRENT="$2"; shift 2 ;;
    --no-merge)       PASSTHRU+=("--no-merge"); shift ;;
    --dry-run)        DRY_RUN=1; shift ;;
    *) echo "orchestrate: unknown arg '$1'" >&2; exit 2 ;;
  esac
done

if ! [[ "$MAX_CONCURRENT" =~ ^[0-9]{1,10}$ ]] || ! [ "$MAX_CONCURRENT" -ge 1 ] || ! [ "$MAX_CONCURRENT" -le 1000 ]; then
  echo "orchestrate: --max-concurrent must be a whole number from 1 to 1000" >&2
  exit 2
fi
MAX_CONCURRENT=$(bureau_number BUREAU_MAX_CONCURRENT "$MAX_CONCURRENT" 3 1 1000)

# A "lane" is a comma-joined ticket set that runs serially within itself; lanes
# run concurrently in --execute mode. In legacy mode every lane is just a serial
# chain run one-at-a-time in the shared worktree.
declare -a LANES=()
if [ -n "$CHAIN_CSV" ]; then
  LANES+=("$CHAIN_CSV")
elif [ -n "$SCHEDULE_FILE" ]; then
  if ! command -v jq >/dev/null 2>&1; then
    echo "orchestrate: jq required to read --schedule" >&2; exit 2
  fi
  if ! jq -e '
    (.parallelSafe | type == "array") and (.serialChains | type == "array")
    and ((.blocked // []) | length == 0)
    and all(.serialChains[]; type == "array" and length > 0)
    and ([.parallelSafe[], .serialChains[][]] as $ids |
      all($ids[]; type == "string" and test("^[A-Z][A-Z0-9]*-[0-9]+$"))
      and ($ids | length) == ($ids | unique | length))
  ' "$SCHEDULE_FILE" >/dev/null; then
    echo "orchestrate: invalid schedule or unresolved blast-radius predictions" >&2; exit 25
  fi
  # Each serialChain → one lane.
  while IFS= read -r line; do
    [ -n "$line" ] && LANES+=("$line")
  done < <(jq -r '.serialChains[]? | join(",")' "$SCHEDULE_FILE")
  # parallelSafe → one lane PER ticket.
  PSAFE="$(jq -r '.parallelSafe[]? ' "$SCHEDULE_FILE" 2>/dev/null)"
  if [ -n "$PSAFE" ]; then
    if [ "$EXECUTE" = "1" ]; then
      while IFS= read -r t; do
        [ -n "$t" ] && LANES+=("$t")
      done <<< "$PSAFE"
    else
      # Legacy: no per-worktree concurrency → run them serially, logged loudly
      # (no silent cap). Use --execute for real
      # concurrency.
      echo "orchestrate: NOTE — parallelSafe set present; running SERIALLY"
      echo "             (pass --execute for concurrent per-worktree lanes):"
      while IFS= read -r t; do
        [ -n "$t" ] && { echo "               - $t"; LANES+=("$t"); }
      done <<< "$PSAFE"
    fi
  fi
else
  echo "orchestrate: need --chain CSV or --schedule FILE" >&2; exit 2
fi

# Reuse the dispatcher's Git checks unless the command changed checkout.
inherited_batch_lock() {
  [ "${BUREAU_BATCH_LOCKED:-0}" = 1 ] || return 1
  python3 -I -B - "$REPO_DIR" "$SCRIPT_DIR/bureau-runtime.py" <<'PY'
import fcntl, os, runpy, subprocess, sys
from pathlib import Path
try:
    fd = int(os.environ['BUREAU_BATCH_LOCK_FD'])
    path = Path(os.environ['BUREAU_BATCH_LOCK_PATH'])
    if fd < 3 or not os.path.samefile(fd, path):
        sys.exit(1)
    checked = {Path(os.environ['BUREAU_BATCH_LOCK_REPO']), Path(os.environ['BUREAU_BATCH_LOCK_CWD'])}
    changed = {Path(sys.argv[1]), Path.cwd()} - checked
    if changed:
        common_for = runpy.run_path(sys.argv[2])['common_for']
        if any(common_for(location) / 'bureau' / 'dispatch.lock' != path for location in changed):
            sys.exit(1)
    # A fresh open of the same inode lacks the dispatcher's offset past EOF.
    if os.lseek(fd, 0, os.SEEK_CUR) != os.fstat(fd).st_size + 1:
        sys.exit(1)
    # Only an exclusive holder blocks a fresh shared lock. Never convert the inherited lock.
    with path.open() as probe:
        try:
            fcntl.flock(probe, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit(0)
except (KeyError, ValueError, OverflowError, OSError, subprocess.CalledProcessError):
    pass
sys.exit(1)
PY
}

if [ "$EXECUTE" = 1 ] && [ "$DRY_RUN" != 1 ]; then
  for helper in "$SCRIPT_DIR/bureau-runtime.py" "$SHEPHERD"; do
    [ -f "$helper" ] && [ -r "$helper" ] || environment_error "missing or unreadable $helper"
  done
  python3 -I -B -c "" 2>/dev/null || environment_error "batch execution requires python3"
  declare -F bureau_exec_runtime >/dev/null || environment_error "bureau-env.sh lacks bureau_exec_runtime"
  if ! inherited_batch_lock; then
    export BUREAU_MAX_CONCURRENT="$MAX_CONCURRENT"
    bureau_exec_runtime python3 -I -B "$SCRIPT_DIR/bureau-dispatch.py" --repo "$REPO_DIR" batch -- bash "$SCRIPT" ${ORIG_ARGS[@]+"${ORIG_ARGS[@]}"}
    environment_error "batch hand-off returned unexpectedly (status $?)"
  fi
  # With stdout closed Bash 3.2 can flush the banner into the jobs count.
  { : 2>&1; } 2>/dev/null || exec >/dev/null
fi
unset BUREAU_BATCH_LOCKED BUREAU_BATCH_LOCK_FD BUREAU_BATCH_LOCK_PATH BUREAU_BATCH_LOCK_REPO BUREAU_BATCH_LOCK_CWD

echo "═══════════════════════════════════════"
echo "  orchestrate — bureau-workflow executor"
echo "  lanes: ${#LANES[@]}"
if [ "$EXECUTE" = "1" ]; then
  echo "  mode: EXECUTE (concurrent, cap ${MAX_CONCURRENT})"
else
  echo "  mode: serial (legacy; --execute for concurrency)"
fi
[ "$DRY_RUN" = "1" ] && echo "  DRY-RUN: no shepherds will be launched"
echo "═══════════════════════════════════════"

# Run one lane's tickets in order. $2 = optional worktree dir (empty ⇒ shepherd
# default). Returns the first non-zero shepherd exit; stops the lane there.
run_chain() {
  local csv="$1"
  local wt="${2:-}"
  local wt_args=()
  [ -n "$wt" ] && wt_args=(--worktree "$wt")
  IFS=',' read -ra tickets <<< "$csv"
  echo ""
  echo "── lane${wt:+ [$wt]}: ${tickets[*]} ──"
  local t rc
  for t in "${tickets[@]}"; do
    t="$(echo "$t" | tr -d '[:space:]')"
    [ -z "$t" ] && continue
    echo "[orchestrate] → shepherd $t ${PASSTHRU[*]:-}"
    if [ "$DRY_RUN" = "1" ]; then
      echo "[orchestrate]   (dry-run) bash $SHEPHERD --no-tmux ${wt_args[*]:-} ${PASSTHRU[*]:-} $t"
      continue
    fi
    # `${arr[@]+"${arr[@]}"}` expands to nothing on an empty array and to the
    # quoted elements otherwise — the portable idiom that survives `set -u` on
    # bash 3.2 (macOS), where a bare "${arr[@]}" on an empty array errors.
    bash "$SHEPHERD" --no-tmux ${wt_args[@]+"${wt_args[@]}"} ${PASSTHRU[@]+"${PASSTHRU[@]}"} "$t"
    rc=$?
    if [ "$rc" -ne 0 ]; then
      echo "[orchestrate] ✗ $t exited $rc — STOPPING this lane (downstream tickets" >&2
      echo "              depend on / conflict with it; do not skip ahead)." >&2
      return "$rc"
    fi
    echo "[orchestrate] ✓ $t reached terminal state"
  done
  return 0
}

OVERALL_RC=0

if [ "$EXECUTE" = "1" ]; then
  # ── Concurrent lane executor ──────────────────────────────────────────────
  # Launch each lane in the background in its own worktree, throttled to
  # MAX_CONCURRENT live jobs. bash-3.2-safe: `jobs -rp` counts running bg jobs
  # (no `wait -n`); we reap every PID at the end and keep the first failure.
  declare -a PIDS=()
  declare -a PID_LABEL=()
  i=0
  for lane in "${LANES[@]}"; do
    # Throttle: block until a slot frees.
    while [ "$(bureau_number orchestrate.running_jobs "$(jobs -rp | wc -l | tr -d ' ')" 1000 0 1000)" -ge "$MAX_CONCURRENT" ]; do
      sleep 2
    done
    wt="$REPO_DIR/.worktrees/shepherd-lane-${i}"
    run_chain "$lane" "$wt" &
    PIDS+=($!)
    PID_LABEL+=("lane-${i}: ${lane}")
    i=$((i + 1))
    # Small stagger so concurrent `git worktree add` calls don't race on the
    # repo's worktree metadata lock.
    sleep 1
  done

  # Reap all lanes; record the first failure (honest aggregate exit).
  FIRST_FAIL=""
  j=0
  while [ "$j" -lt "${#PIDS[@]}" ]; do
    wait "${PIDS[$j]}"
    rc=$?
    if [ "$rc" -ne 0 ]; then
      echo "[orchestrate] ✗ ${PID_LABEL[$j]} → rc=$rc" >&2
      if [ -z "$FIRST_FAIL" ]; then
        OVERALL_RC="$rc"
        FIRST_FAIL="${PID_LABEL[$j]}"
      fi
    else
      echo "[orchestrate] ✓ ${PID_LABEL[$j]} done"
    fi
    j=$((j + 1))
  done
else
  # ── Legacy serial path (unchanged) ────────────────────────────────────────
  for lane in "${LANES[@]}"; do
    # NOTE: do NOT write `if ! run_chain ...; then rc=$?` — `$?` there is the
    # exit status of the `!` pipeline (0 when run_chain failed), so a halted
    # lane would be reported as success. Capture run_chain's own status directly.
    run_chain "$lane"
    rc=$?
    if [ "$rc" -ne 0 ]; then
      OVERALL_RC="$rc"
      break
    fi
  done
fi

echo ""
echo "═══════════════════════════════════════"
if [ "$OVERALL_RC" -eq 0 ]; then
  echo "  orchestrate: all scheduled tickets reached Done"
else
  echo "  orchestrate: halted (rc=$OVERALL_RC) — see the failing ticket above"
fi
echo "═══════════════════════════════════════"
exit "$OVERALL_RC"
