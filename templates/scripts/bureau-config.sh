#!/bin/bash
# bureau-config.sh — reads .bureau.json for pipeline scripts
# Source this file: source "$(dirname "$0")/bureau-config.sh"

# bureau_load_env: every script under scripts/ reads its .env through this instead of
# sourcing it, so no value in that file can run as a command. `KEY= value` under `source`
# executes `value` and bash echoes it in the "command not found" message — into a log that
# reaches Linear or GitHub. The reader parses instead of executing, restricts assignment to
# an allow-list, disables a running `set -x` before the first expansion, and accepts the
# arithmetic-bound keys only as plain digits (bash re-evaluates variable *content* inside
# `$(( ))`). Written for bash 3.2.
#
# _BUREAU_SCRIPTS_DIR is this file's own directory, resolved once at source time: helpers
# that run a sibling script must take it from the checkout this config came from, never
# from ./scripts/ relative to wherever the stage has cd'd to.
#
# v3.2: allexport off in every Bureau script, before anything is defined. An operator shell that
# ran `set -a` and exported SHELLOPTS starts each Bureau bash with it on, and then every assignment
# and every function definition would be exported: the stages' API_KEY copy, the Linear request's
# config line in _bureau_linear_fetch (which _bureau_drop_secrets would then unset before curl
# reads it), the functions of this file and bureau-env.sh (which a /bin/sh child cannot even
# import). bureau-env.sh and bureau_load_env switch it off as well.
set +a
_BUREAU_SCRIPTS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=templates/scripts/bureau-env.sh
source "$_BUREAU_SCRIPTS_DIR/bureau-env.sh"
# The scripts that source this file copy the Linear key into API_KEY once they
# have read .env. bureau_load_env never exports the key itself (v3.2); an
# API_KEY the operator's shell happens to export would still carry the copy to
# every process the script starts, so it loses the export attribute here.
export -n API_KEY

_find_config() {
  local common primary candidate
  if [ -n "${BUREAU_CONFIG:-}" ]; then
    [ -f "$BUREAU_CONFIG" ] || { echo "ERROR: explicit BUREAU_CONFIG missing: $BUREAU_CONFIG" >&2; exit 1; }
  else
    common=$(git rev-parse --git-common-dir 2>/dev/null || true)
    primary=""
    [ -n "$common" ] && primary="$(cd "$common/.." && pwd)"
    for candidate in "$PWD/.bureau.json" "${primary:-$PWD}/.bureau.json" "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/.bureau.json"; do
      if [ -f "$candidate" ]; then BUREAU_CONFIG="$candidate"; break; fi
    done
    [ -n "${BUREAU_CONFIG:-}" ] || { echo "ERROR: .bureau.json not found. Run bureau-init." >&2; exit 1; }
  fi
  BUREAU_CONFIG="$(cd "$(dirname "$BUREAU_CONFIG")" && pwd)/$(basename "$BUREAU_CONFIG")"
  export BUREAU_CONFIG
}
_find_config
# Capture the caller boundary separately from user-facing .env settings. An
# older file may assign those settings again (even to the same value).
if [ "${BUREAU_CALLER_STOP:-0}" = 1 ] || [ "${BUREAU_STOP_REQUESTED:-0}" = 1 ] || [ "${BUREAU_NO_MERGE:-0}" = 1 ]; then
  if [ "${BUREAU_CALLER_STOP:-0}" != 1 ]; then BUREAU_CALLER_STOP=1; fi
  export BUREAU_CALLER_STOP
  readonly BUREAU_CALLER_STOP
fi
export BUREAU_STOP_REQUESTED="${BUREAU_STOP_REQUESTED:-${BUREAU_NO_MERGE:-0}}"
bureau_stop_requested() {
  [ "${BUREAU_CALLER_STOP:-0}" = 1 ] || [ "${BUREAU_STOP_REQUESTED:-0}" = 1 ] || [ "${BUREAU_NO_MERGE:-0}" = 1 ]
}
BUREAU_RUNTIME="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/bureau-runtime.py"

# Freeze trusted wrapper policy before a stage can run project/provider code.
# Disabled routing exports nothing and each launch retains its original branch.
bureau_test_wrapper_init() {
  case $- in (*x*) set +x; local trace=1 ;; (*) local trace=0 ;; esac
  local frozen rc=0
  if [ -z "${BUREAU_TEST_WRAPPER_CONTEXT:-}" ]; then
    frozen=$(bureau_without_secrets python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-test-wrapper.py" freeze --repo "$PWD") || rc=24
    if [ "$rc" = 0 ] && [ -n "$frozen" ]; then
      IFS=$'\t' read -r BUREAU_TEST_WRAPPER_CONTEXT BUREAU_TEST_WRAPPER_DIGEST BUREAU_TEST_WRAPPER_KEY <<< "$frozen"
      export BUREAU_TEST_WRAPPER_CONTEXT BUREAU_TEST_WRAPPER_DIGEST
      export -n BUREAU_TEST_WRAPPER_KEY
      readonly BUREAU_TEST_WRAPPER_CONTEXT BUREAU_TEST_WRAPPER_DIGEST BUREAU_TEST_WRAPPER_KEY
      _BUREAU_TEST_WRAPPER_OWN_CONTEXT=1
      trap 'bureau_test_wrapper_cleanup; bureau_boundary_session_cleanup' EXIT
    fi
  fi
  if [ "$trace" = 1 ]; then set -x; fi
  return "$rc"
}

# The one-use descriptor carries a here-string: an unlinked temporary file on
# system Bash, or a pipe on other versions. No key or launch nonce is exported.
bureau_wrapper_coordinator() {
  if [ -z "${BUREAU_TEST_WRAPPER_CONTEXT:-}" ]; then "$@"; return $?; fi
  case $- in (*x*) set +x; local trace=1 ;; (*) local trace=0 ;; esac
  local rc=0 _BUREAU_WRAPPER_COORDINATOR=1
  export -n _BUREAU_WRAPPER_COORDINATOR
  # Trusted Python helpers can start a trusted shell with a one-use key pipe.
  if [ -z "${BUREAU_TEST_WRAPPER_KEY:-}" ] && [ -n "${BUREAU_TEST_WRAPPER_KEY_FD:-}" ]; then
    if [[ "$BUREAU_TEST_WRAPPER_KEY_FD" =~ ^[0-9]+$ ]]; then
      IFS= read -r -u "$BUREAU_TEST_WRAPPER_KEY_FD" BUREAU_TEST_WRAPPER_KEY || rc=24
      eval "exec ${BUREAU_TEST_WRAPPER_KEY_FD}<&-"
      unset BUREAU_TEST_WRAPPER_KEY_FD
      export -n BUREAU_TEST_WRAPPER_KEY
    else rc=24; fi
  fi
  if [ -z "${BUREAU_TEST_WRAPPER_KEY:-}" ]; then rc=24; fi
  if [ "$rc" = 0 ]; then
    BUREAU_TEST_WRAPPER_KEY_FD=9 "$@" 9<<< "$BUREAU_TEST_WRAPPER_KEY
${_BUREAU_WRAPPER_NONCE:-}
${_BUREAU_WRAPPER_REPORT_FD:-}" || rc=$?
  fi
  if [ "$trace" = 1 ]; then set -x; fi
  return "$rc"
}

# An inline merge or conflict helper can fork for a checkpoint before its first
# gate. Consume the one-use key in this shell before any such subshell starts.
if [ -n "${BUREAU_TEST_WRAPPER_CONTEXT:-}" ] && [ -n "${BUREAU_TEST_WRAPPER_KEY_FD:-}" ]; then
  bureau_wrapper_coordinator : || exit 24
fi

bureau_test_wrapper_cleanup() {
  [ "${_BUREAU_TEST_WRAPPER_OWN_CONTEXT:-0}" = 1 ] || return 0
  bureau_wrapper_coordinator python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-test-wrapper.py" cleanup --repo "$PWD" \
    --context "$BUREAU_TEST_WRAPPER_CONTEXT" --context-digest "$BUREAU_TEST_WRAPPER_DIGEST" \
    --clock-key-fd 9 || true
}

bureau_wrapper_begin() {
  [ "${_BUREAU_WRAPPER_PREPARED:-0}" != 1 ] || return 0
  [ -n "${BUREAU_TEST_WRAPPER_CONTEXT:-}" ] || return 0
  case $- in (*x*) set +x; local trace=1 ;; (*) local trace=0 ;; esac
  local marker rc=0
  bureau_wrapper_coordinator : || rc=24
  # Allocate before launching untrusted code, then unlink. Nothing the child
  # can pre-create, remove or replace names this report. FD 8 is coordinator-only.
  if [ "$rc" = 0 ]; then marker=$(mktemp "${TMPDIR:-/tmp}/bureau-wrapper-stop.XXXXXXXX") || rc=24; fi
  if [ -n "${marker:-}" ]; then
    if [ "$rc" = 0 ]; then exec 8<> "$marker" || rc=24; fi
    rm -f "$marker" || rc=24
  fi
  if [ "$rc" = 0 ]; then
    # Reserve report space before project code can exhaust the filesystem.
    _BUREAU_WRAPPER_NONCE=$(python3 -I -B -c 'import os,secrets,sys
try:
    if os.pwrite(8, bytes(16384), 0) != 16384: raise OSError("short report preallocation")
    os.fsync(8)
    print(secrets.token_hex(32))
except (OSError, MemoryError, OverflowError, ValueError):
    print("Test wrapper: stop report preallocation failed", file=sys.stderr)
    sys.exit(24)') || rc=24
  fi
  _BUREAU_WRAPPER_REPORT_FD=8
  export -n _BUREAU_WRAPPER_NONCE _BUREAU_WRAPPER_REPORT_FD
  if [ "$rc" != 0 ]; then
    exec 8>&-
    unset _BUREAU_WRAPPER_NONCE _BUREAU_WRAPPER_REPORT_FD
    echo 'Test wrapper: stop report setup failed' >&2
  fi
  if [ "$trace" = 1 ]; then set -x; fi
  return "$rc"
}

# Prepare in the reading shell, before command substitution forks. The child
# reuses this report capability and nonce so the parent can verify the result.
bureau_wrapper_capture() {
  local _bw_capture_target="$1"; shift
  local _bw_capture_output _bw_capture_rc=0 _BUREAU_WRAPPER_PREPARED=0
  export -n _BUREAU_WRAPPER_PREPARED
  bureau_wrapper_begin || exit 24
  _BUREAU_WRAPPER_PREPARED=1
  _bw_capture_output=$("$@") || _bw_capture_rc=$?
  printf -v "$_bw_capture_target" '%s' "$_bw_capture_output"
  return "$_bw_capture_rc"
}

bureau_wrapper_stopped() {
  [ -n "${BUREAU_TEST_WRAPPER_CONTEXT:-}" ] || return 1
  export -n _BUREAU_WRAPPER_STOP_CODE
  _BUREAU_WRAPPER_STOP_CODE=$(bureau_wrapper_coordinator python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-test-wrapper.py" stopped --clock-key-fd 9)
}

bureau_test_clock() {
  if [ -n "${BUREAU_TEST_WRAPPER_CONTEXT:-}" ]; then
    bureau_wrapper_coordinator python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-test-wrapper.py" clock --repo "$PWD" --context "$BUREAU_TEST_WRAPPER_CONTEXT" \
      --context-digest "$BUREAU_TEST_WRAPPER_DIGEST" --clock-key-fd 9
  else
    date +%s
  fi
}

# The caller supplies its original argv, cwd, redirections and optional bound.
bureau_wrapped_test() {
  local limit="$1"; shift
  bureau_wrapper_begin || exit 24
  local args=(run --repo "$PWD" --context "$BUREAU_TEST_WRAPPER_CONTEXT"
    --context-digest "$BUREAU_TEST_WRAPPER_DIGEST" --clock-key-fd 9)
  if [ -n "$limit" ]; then args+=(--timeout "$limit"); fi
  bureau_wrapper_coordinator bureau_untrusted_env python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-test-wrapper.py" "${args[@]}" -- "$@"
}

# File overlap admission. Scopes and readiness are authoritative and
# shared across worktrees; evidence is only an observational mirror.
bureau_overlap() {
  [ "${BUREAU_DRY_RUN:-0}" != 1 ] || return 0
  local enabled
  enabled=$(bureau_get '(.agents // {}) | if has("file_overlap_gate") then .file_overlap_gate else false end | tojson') || return 24
  case "$enabled" in
    false) [ "$1" != ready-check ] || return 2; return 0 ;;
    true) ;;
    *) echo 'ERROR: agents.file_overlap_gate must be a boolean' >&2; return 24 ;;
  esac
  local overlap_rc=0
  ( bureau_exec_runtime python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-admission.py" --repo "$PWD" "$@" ) || overlap_rc=$?
  # Admission runs in a child. Consume its withdrawal in THIS shell, including
  # Done's successful exit, before a caller can continue into a Build mutation.
  if [ "$1" = admit ]; then bureau_ticket_checkpoint "$2" strict; fi
  return "$overlap_rc"
}
bureau_overlap_record() { bureau_overlap record "$1" "$2" "$3"; }
bureau_overlap_admit() { bureau_overlap admit "$@"; }
bureau_overlap_ready() { bureau_overlap ready "$@"; }
bureau_overlap_resume() {
  local rc
  if bureau_overlap ready-check "$1" "$2" "$3"; then
    bureau_overlap_admit "$1" "$2" --local || return $?
    move_issue "$1" "$BUREAU_STATE_BUILD" || return $?
    return 0
  else
    rc=$?
    [ "$rc" = 2 ] || return "$rc"
    return 2
  fi
}

# Evidence is observational. A log failure is visible but never changes stage
# authorization, routing or the existing exit protocol. Provider receipts are
# stricter: the adapter never forwards a completion it could not persist.
bureau_evidence() {
  [ "${BUREAU_DRY_RUN:-0}" != 1 ] || return 0
  local evidence_repo="$PWD" configured_repo evidence_warning
  if configured_repo=$(git rev-parse --show-toplevel 2>/dev/null); then
    evidence_repo="$configured_repo"
  elif [ -n "${BUREAU_CONFIG:-}" ] && configured_repo=$(git -C "$(dirname "$BUREAU_CONFIG")" rev-parse --show-toplevel 2>/dev/null); then
    evidence_repo="$configured_repo"
  fi
  evidence_warning=$(bureau_without_secrets python3 -I -B "$BUREAU_RUNTIME" --repo "$evidence_repo" "$@" 2>&1 >/dev/null) \
    || evidence_warning=unavailable
  if [ -n "$evidence_warning" ] && [ "${_BUREAU_EVIDENCE_WARNED:-0}" != 1 ]; then
    _BUREAU_EVIDENCE_WARNED=1
    # Contain SIGPIPE as well as write errors; || true alone cannot protect
    # this stage's shell when stderr's reader has gone away.
    ( echo 'bureau evidence: WARN: optional evidence unavailable or invalid; work continues' >&2 ) || true
  fi
  return 0
}

bureau_record_gate() {
  [ -n "${BUREAU_RUN_ID:-}" ] && [ -n "${BUREAU_STAGE_ATTEMPT_ID:-}" ] || return 0
  local end_head
  end_head=$(git rev-parse HEAD 2>/dev/null) || end_head=""
  bureau_evidence evidence-gate --path "$1" --head "$2" --end-head "$end_head" \
    --command "$3" --command-id "${5:-repo.test_command}" --exit-code "$4" || true
  # Caller-supplied evidence is observational; it cannot establish progress.
}

bureau_run_gate() {
  local rc=0 head
  bureau_wrapper_begin || exit 24
  head=$(git rev-parse HEAD 2>/dev/null) || head=""
  bureau_ticket_policy "${BUREAU_CURRENT_ISSUE:-${ISSUE:-}}" execute-gate --path "$1" \
    --command "$2" --command-id "$3" "${@:4}" || rc=$?
  if bureau_wrapper_stopped; then return "$_BUREAU_WRAPPER_STOP_CODE"; fi
  # The final QA executor records each bounded attempt and any flake marker.
  if [ "${4:-}" != --qa-final ]; then bureau_record_gate "$1" "$head" "$2" "$rc" "$3" || true; fi
  return "$rc"
}

# Human boundary publication is observational, including a closed diagnostic
# reader. No merge/state/exit decision is derived from the brief.
bureau_acceptance_brief() {
  case $- in
    (*x*) set +x; local _bpub_trace=1 ;;
    (*) local _bpub_trace=0 ;;
  esac
  [ "${BUREAU_DRY_RUN:-0}" != 1 ] || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 0; }
  local issue="$1" branch="$2" spec_dir brief_rc=0
  bureau_ticket_checkpoint "$issue"
  shift 2
  spec_dir=$(bureau_spec_dir_for_branch "$branch" 2>/dev/null) || spec_dir=""
  ( _bureau_redact_snapshot 2>/dev/null | bureau_exec_runtime python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-acceptance.py" --repo "$PWD" \
      --issue "$issue" --branch "$branch" --spec "${spec_dir:+$spec_dir/spec.md}" \
      --config-script "$_BUREAU_SCRIPTS_DIR/bureau-config.sh" --publish --secrets-fd 3 "$@" \
      3<&0 <&4 4<&- ) 4<&0 || brief_rc=$?
  [ "$brief_rc" != 130 ] || exit 130
  bureau_ticket_checkpoint "$issue" latched
  if [ "$_bpub_trace" = 1 ]; then set -x; fi
  return 0
}

bureau_archive_evidence() {
  [ -n "${BUREAU_RUN_ID:-}" ] && [ -n "${BUREAU_STAGE_ATTEMPT_ID:-}" ] || return 0
  [ "${BUREAU_DRY_RUN:-0}" != 1 ] || return 0
  ( bureau_without_secrets python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-evidence.py" --repo "$PWD" \
      --archive "$1" --command "$2" ) || true
}

bureau_record_pr_url() {
  if [[ "${1##*/}" =~ ^[0-9]+$ ]]; then
    bureau_evidence evidence-pr --number "${1##*/}" --url "$1" || true
  fi
}

bureau_record_branch_pr() {
  [ -n "${BUREAU_RUN_ID:-}" ] && [ -n "${BUREAU_STAGE_ATTEMPT_ID:-}" ] || return 0
  local record number url
  record=$(gh pr list --head "$1" --json number,url --jq '.[0]' 2>/dev/null) || return 0
  number=$(printf '%s' "$record" | jq -r 'select(type == "object") | .number // empty' 2>/dev/null) || return 0
  [[ "$number" =~ ^[0-9]+$ ]] || return 0
  url=$(printf '%s' "$record" | jq -r '.url // empty' 2>/dev/null) || return 0
  bureau_evidence evidence-pr --number "$number" --url "$url" || true
}

bureau_observe_waits() {
  local common
  common=$(bureau_common_dir 2>/dev/null) || return 0
  [ -d "$common/bureau/evidence/v1/waits" ] || return 0
  printf '%s' "$2" | bureau_evidence observe "$1" || true
}

# Process-local dispatcher state, never inherited from the caller environment.
_BUREAU_WAIT_SWEEP_TURN=$(date +%s 2>/dev/null) || _BUREAU_WAIT_SWEEP_TURN=0
_BUREAU_WAIT_SWEEP_TURN=$(bureau_number evidence.sweep_epoch "$_BUREAU_WAIT_SWEEP_TURN" 0 0 9999999999 2>/dev/null)
export -n _BUREAU_WAIT_SWEEP_TURN
bureau_sweep_waits() {
  local common
  common=$(bureau_common_dir 2>/dev/null) || return 0
  [ -d "$common/bureau/evidence/v1/waits" ] || return 0
  local turn="${_BUREAU_WAIT_SWEEP_TURN:-0}"
  _BUREAU_WAIT_SWEEP_TURN=$((turn + 1))
  bureau_evidence observe-open --rotation "$turn" || true
}

# A cooperative withdrawal is latched per run, including across captured and
# parallel provider calls. The runtime supplies this path outside the worktree.
# Never inherit process-local authorization from an operator's environment.
unset _BUREAU_TICKET_OWN_DONE _BUREAU_TICKET_STOPPED _BUREAU_TICKET_WARNED
bureau_ticket_policy() {
  local issue="$1"; shift
  [ -n "$issue" ] && [ "${BUREAU_DRY_RUN:-0}" != 1 ] || return 0
  bureau_wrapper_coordinator bureau_without_secrets python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-ticket.py" --repo "$PWD" --issue "$issue" "$@"
}

bureau_ticket_reason() {
  local issue="$1" reason="$2" code="$3"
  # Diagnostics are best effort. Enforcement uses the mandatory check below.
  ( bureau_ticket_policy "$issue" stop "$reason" "$code" ) || true
}

# One cooperative latch/exit for withdrawal, ticket budgets and stalled runs.
# Keep this shared with the worker's existing preservation/ownership cleanup.
_bureau_ticket_stop() {
  local issue="$1" code="$2" reason="$3" message="${4:-}" dir="${BUREAU_TICKET_CONTROL_DIR:-}"
  _BUREAU_TICKET_STOPPED=1
  if [ -n "$dir" ]; then
    mkdir -p "$dir" && : > "$dir/stop-$code" || {
      ( echo 'ERROR: cannot latch ticket stop; refusing further work' >&2 ) || true
      exit 21
    }
  fi
  bureau_ticket_reason "$issue" "$reason" "$code"
  # Latch first, then contain both SIGPIPE and closed-stderr write failures.
  if [ -n "$message" ]; then ( echo "$message" >&2 ) || true; fi
  exit "$code"
}

_bureau_ticket_policy_checkpoint() {
  local issue="$1" policy policy_rc=0 reason
  policy=$(bureau_ticket_policy "$issue" check) || policy_rc=$?
  if [ "$policy_rc" = 25 ]; then
    reason=$(printf '%s' "$policy" | jq -er '.terminal_reason | select(. == "budget" or . == "stalled")') || exit 24
    _bureau_ticket_stop "$issue" 25 "$reason" "bureau ticket checkpoint: $issue terminal_reason=$reason $policy"
  fi
  [ "$policy_rc" = 0 ] || exit "$policy_rc"
}

bureau_ticket_stopped() {
  [ "${_BUREAU_TICKET_STOPPED:-0}" = 1 ] && return 0
  local dir="${BUREAU_TICKET_CONTROL_DIR:-}" code
  [ -n "$dir" ] || return 1
  for code in 26 25 0; do [ ! -f "$dir/stop-$code" ] || return 0; done
  return 1
}

# Shared configured-ID classifier for checkpoints and admission cleanup. This
# has no latch or state mutation: classifying a holder must not stop its caller.
bureau_ticket_state_class() {
  jq -er --arg id "$1" '
    .linear.teams[0].states as $s |
    (.agents.ticket_active_states | if . == null then
      (["triage","spec","spec_review","design","copy","build","qa","build_review","merge"] |
       map(select($s[.] | type == "string" and length > 0))) else . end) as $keys |
    if ($keys | type) != "array" then error("ticket_active_states must be an array")
    elif any($keys[]; type != "string") then error("ticket_active_states must contain state keys")
    elif any($keys[]; $s[.] | type != "string" or length == 0) then error("ticket_active_states has an unconfigured key")
    elif $s.done == $id then "0"
    elif any(["cancelled","canceled","duplicate"][]; $s[.] == $id) then "26"
    elif any($keys[]; $s[.] == $id) then "active"
    else "25" end' "$BUREAU_CONFIG" || {
      echo 'ERROR: invalid agents.ticket_active_states configuration' >&2; return 24;
    }
}

# bureau_ticket_checkpoint ISSUE [additional|strict|latched] [already-read snapshot]
# This exits the calling shell on withdrawal, even Done (0). Call again in the
# parent after command substitutions/best-effort calls, and join parallel passes
# before that parent checkpoint. No signals or ticket mutations on this path.
# Only an ADDITIONAL refresh may fail open; entry/mutation/ownership guards keep
# their existing strict reads. Classification uses configured IDs exclusively.
bureau_ticket_checkpoint() {
  local issue="${1:-}" mode="${2:-additional}" snapshot="${3:-}" id code rc=0
  local dir="${BUREAU_TICKET_CONTROL_DIR:-}"
  [ -n "$issue" ] && [ "${BUREAU_DRY_RUN:-0}" != 1 ] || return 0
  # Additional observations belong to a claimed background run. Standalone
  # Linear helpers (including app prepare/finish) retain their own reads and
  # retry budget; they must not acquire another fetch through this helper.
  [ -n "$dir" ] || [ "$mode" = strict ] || return 0
  if [ -n "$dir" ]; then
    for code in 26 25 0; do
      if [ -f "$dir/stop-$code" ]; then _BUREAU_TICKET_STOPPED=1; exit "$code"; fi
    done
  fi
  if [ "$mode" = latched ]; then _bureau_ticket_policy_checkpoint "$issue"; return 0; fi
  if [ -z "$snapshot" ]; then
    if [ "$mode" = strict ]; then
      snapshot=$(bureau_issue_snapshot "$issue") || rc=$?
    else
      # A failed observation cannot overwrite a caller's strict-read fault or
      # change its retry mode. Both overrides live only in this capture.
      snapshot=$(_BUREAU_LINEAR_SINGLE_ATTEMPT=1 _BUREAU_LINEAR_FAULT_FILE='' bureau_issue_snapshot "$issue" 2>/dev/null) || rc=$?
    fi
  fi
  id=$(printf '%s' "$snapshot" | jq -er --arg issue "$issue" \
    'select(.identifier == $issue) | .state.id | select(type == "string" and length > 0)' 2>/dev/null) || {
    [ "$rc" != 0 ] || rc=10
  }
  if [ "$rc" != 0 ]; then
    [ "$rc" != 130 ] || exit 130
    if [ "$mode" = strict ]; then exit "$rc"; fi
    if [ "${_BUREAU_TICKET_WARNED:-0}" != 1 ]; then
      _BUREAU_TICKET_WARNED=1
      # mkdir is the once-per-run arbiter for parallel/captured calls.
      if [ -z "$dir" ] || { mkdir -p "$dir" && mkdir "$dir/warned" 2>/dev/null; }; then
        ( echo 'bureau ticket checkpoint: WARN: additional state refresh failed; already authorized work continues' >&2 ) || true
      fi
    fi
    _bureau_ticket_policy_checkpoint "$issue"
    return 0
  fi
  BUREAU_TICKET_STATE_ID="$id"
  code=$(bureau_ticket_state_class "$id") || exit $?
  if [ "$code" = active ]; then _bureau_ticket_policy_checkpoint "$issue"; return 0; fi
  # A stage's own successful Done transition may finish its bookkeeping. An
  # externally observed Done never receives this process-local authorization.
  if [ "$code" = 0 ] && [ "${_BUREAU_TICKET_OWN_DONE:-}" = "$id" ]; then return 0; fi
  _bureau_ticket_stop "$issue" "$code" ticket_withdrawn \
    "bureau ticket checkpoint: $issue left the active workflow (state ID $id); cooperative stop, exit $code"
}

# A subprocess must distinguish active from an externally observed Done: both
# have exit 0, but only a checkpoint that returns may acknowledge authorization.
bureau_ticket_authorize() {
  bureau_ticket_checkpoint "$@"
  printf authorized
}

# Re-enter after claiming the issue and checkout. The Python parent owns cleanup,
# leaving each pipeline's EXIT traps intact. Nested stages reuse the driver's run.
bureau_stage_enter() {
  local issue="$1"; shift
  if [ "${BUREAU_ACTIVE_ENTRY:-}" = "$0" ]; then
    bureau_ticket_checkpoint "$issue" strict
    BUREAU_EXPECTED_STATE_ID="$BUREAU_TICKET_STATE_ID"
    return 0
  fi
  if [ "${BUREAU_WORKSPACE_MODE:-current}" != disposable ] && [ "$(basename "$0")" != merge-pipeline.sh ]; then
    echo "ERROR: background stages require a disposable Bureau worker. For the current app checkout use bureau-runtime.py prepare/finish." >&2
    exit 21
  fi
  [ "${BUREAU_DRY_RUN:-0}" = 1 ] && { echo "[DRY_RUN] stage $(basename "$0") issue=$issue"; exit 0; }
  if [ "$#" = 0 ]; then set -- "$issue"; fi
  # Without the .env keys the relaunched stage reads back itself (bureau-env.sh).
  bureau_exec_runtime python3 -I -B "$BUREAU_RUNTIME" --repo "$PWD" exec --issue "$issue" --entry "$0" -- bash "$0" "$@"
}

bureau_get() { jq -r "$1" "$BUREAU_CONFIG"; }

# Read source-time settings in one checked call. Fixed keys and NUL framing
# keep values out of shell code; strip trailing LFs just as $(bureau_get) did.
# Numeric text is checked in jq before Bash can discard NULs or newlines.
_bureau_load_config() {
  local file name value env_file _bureau_has_risk_tier
  file=$(mktemp -t bureau-config.XXXXXXXX) || return $?
  if jq -js '
    def number:
      if . == null then "default"
      else (if type == "string" then . else tojson end)
        | if (explode | all(. >= 48 and . <= 57)) then . else "invalid" end
      end;
    if length != 1 or (.[0] | type) != "object" then error("configuration must be one object") else .[0] end
    | {
      env_file: (if (.repo | type) == "object" and (.repo | has("env_file")) then
        .repo.env_file | if type == "string" and (startswith("/") or startswith("~/"))
          and (contains("\u0000") | not) then . else error("invalid path") end
        else "" end | . + "."),
      _bureau_has_risk_tier: ((.agents // {}) | has("risk_tier")),
      BUREAU_TEAM_KEY: .linear.teams[0].key,
      BUREAU_TEAM_NAME: .linear.teams[0].name,
      BUREAU_STATE_TRIAGE: .linear.teams[0].states.triage,
      BUREAU_STATE_SPEC: .linear.teams[0].states.spec,
      BUREAU_STATE_SPEC_REVIEW: .linear.teams[0].states.spec_review,
      BUREAU_STATE_DESIGN: .linear.teams[0].states.design,
      BUREAU_STATE_BUILD: .linear.teams[0].states.build,
      BUREAU_STATE_BUILD_REVIEW: .linear.teams[0].states.build_review,
      BUREAU_STATE_DONE: .linear.teams[0].states.done,
      # Optional states are empty when unconfigured.
      BUREAU_STATE_QA: (.linear.teams[0].states.qa // ""),
      BUREAU_STATE_COPY: (.linear.teams[0].states.copy // ""),
      BUREAU_STATE_MERGE: (.linear.teams[0].states.merge // ""),
      BUREAU_LABEL_LANE2: .linear.labels.lane2.id,
      BUREAU_LABEL_LANE2_NAME: .linear.labels.lane2.name,
      BUREAU_LABEL_NEEDS_COPY_NAME: (.linear.labels.needs_copy.name // ""),
      BUREAU_COPY_VOICE_FILE: (.repo.copy_voice_file // ""),
      BUREAU_POLL_INTERVAL: (.agents.poll_interval_minutes | number),
      BUREAU_WORKBENCH_PANES: (.agents.workbench_panes | number),
      BUREAU_PARALLEL_LANES: (.agents.parallel_lanes | number),
      BUREAU_MAX_REVIEW_CYCLES: (.agents.max_review_cycles | number),
      BUREAU_MAX_REVIEW_ROUNDS: (.agents.max_review_rounds | number),
      BUREAU_REVIEW_MIN_SEVERITY: (.agents.review_min_severity | if . == null then "BUG" elif . == "BUG" or . == "MINOR" then . else "MINOR" end),
      BUREAU_CODE_REVIEW_SAMPLING_THRESHOLD: (.agents.code_review_sampling_threshold | number),
      BUREAU_MAX_CONCURRENT_ISSUES: (.agents.max_concurrent_issues | number),
      BUREAU_MERGE_STRATEGY: (.agents.merge_strategy // "squash"),
      BUREAU_MERGE_MODE: (.agents.merge_mode | if . == null then "auto" elif . == "auto" or . == "manual" then . else tojson end),
      BUREAU_BRANCH_PREFIX: (.repo.branch_prefix // "feat"),
      BUREAU_SPECS_DIR: (.repo.specs_dir // "specs"),
      BUREAU_PROJECTS: (.linear.projects // [] | join(","))
    }
    | to_entries[] | (.key, "\u0000", (.value | if type == "string" then gsub("\u0000"; "") else . end), "\u0000")
  ' "$BUREAU_CONFIG" > "$file" 2>/dev/null; then :; else
    rm -f "$file"
    echo 'ERROR: repo.env_file must be an absolute or ~/ path in valid .bureau.json' >&2; return 24
  fi
  while IFS= read -r -d '' name; do
    IFS= read -r -d '' value || { rm -f "$file"; return 1; }
    while [[ "$value" = *$'\n' ]]; do value="${value%$'\n'}"; done
    printf -v "$name" '%s' "$value" || { rm -f "$file"; return 1; }
  done < "$file"
  rm -f "$file"
  # The sentinel keeps trailing LFs in paths through the framed reader.
  env_file="${env_file%.}"
  if [ -z "${BUREAU_ENV_FILE:-}" ]; then
    if [ -n "$env_file" ]; then
      case "$env_file" in [~]/*) env_file=~/"${env_file#\~/}" ;; esac
      [ -f "$env_file" ] || { echo "ERROR: repo.env_file file missing: $env_file" >&2; exit 24; }
      BUREAU_ENV_FILE="$env_file"
    else
      BUREAU_ENV_FILE="$(dirname "$BUREAU_CONFIG")/.env"
    fi
  fi
  # The .env every script reads (v3.2: never ./.env, which in a stage worktree is a file the
  # branch controls). A relative value counts from the directory of .bureau.json, not from the
  # working directory.
  case "$BUREAU_ENV_FILE" in /*) ;; *) BUREAU_ENV_FILE="$(dirname "$BUREAU_CONFIG")/$BUREAU_ENV_FILE" ;; esac
  # Exported, so the runs below this one read the same file: the runtime hands a relaunched stage
  # the RESOLVED path of .bureau.json (config_for in bureau-runtime.py), and when .bureau.json is a
  # link, its target's directory is not the one this script took the .env from (v3.2).
  export BUREAU_ENV_FILE
  # The renderer owns advisory risk validation; the tier has no authority.
  if [ "$_bureau_has_risk_tier" = true ]; then
    ( bureau_exec_runtime python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-acceptance.py" --validate-config "$BUREAU_CONFIG" ) || exit 24
  fi
}
_bureau_load_config || exit $?

# _bureau_config_number <path> <default> <min> <max> [source-time value].
# Live callers still read JSON; the loader already checked cached numeric text
# before Bash could discard NULs or newlines. Absent/null keeps the default.
_bureau_config_number() {
  local path="$1" default="$2" min="$3" max="$4" raw
  if [ "$#" = 5 ]; then
    raw="$5"
    [ "$raw" != default ] || raw="$default"
  else
    raw=$(bureau_get "$path | if . == null then \"$default\" else (if type == \"string\" then . else tojson end) end
      | if (explode | all(. >= 48 and . <= 57)) then . else \"invalid\" end" 2>/dev/null) || raw=invalid
  fi
  bureau_number "$path" "$raw" "$default" "$min" "$max"
}

# Agent config
BUREAU_POLL_INTERVAL=$(_bureau_config_number .agents.poll_interval_minutes 30 1 10080 "$BUREAU_POLL_INTERVAL")
# Seed fresh tick processes in poll-sized buckets: one configured periodic
# tick advances one turn, rather than aliasing N tickets every N*10 seconds.
# Persisted cursors take priority; this turn is only the refused-write fallback.
_BUREAU_WAIT_SWEEP_TURN=$((_BUREAU_WAIT_SWEEP_TURN / (60 * BUREAU_POLL_INTERVAL)))
BUREAU_WORKBENCH_PANES=$(_bureau_config_number .agents.workbench_panes 2 0 32 "$BUREAU_WORKBENCH_PANES")
# Process lanes, distinct from the in-flight ticket cap below. Batch orchestration
# and the continuous dispatcher share this setting; CLI/env compatibility wins.
BUREAU_PARALLEL_LANES=$(_bureau_config_number .agents.parallel_lanes 2 1 1000 "$BUREAU_PARALLEL_LANES")
BUREAU_MAX_REVIEW_CYCLES=$(_bureau_config_number .agents.max_review_cycles 3 0 1000 "$BUREAU_MAX_REVIEW_CYCLES")
BUREAU_MAX_REVIEW_ROUNDS=$(_bureau_config_number .agents.max_review_rounds "$((BUREAU_MAX_REVIEW_CYCLES + 1))" 1 1001 "$BUREAU_MAX_REVIEW_ROUNDS")
# Code-review diff size at which specialists switch from exhaustive to
# critical-path sampling. Repos with mature CI / type-safety can review
# bigger diffs exhaustively; legacy repos cap lower. Configurable per repo.
BUREAU_CODE_REVIEW_SAMPLING_THRESHOLD=$(_bureau_config_number .agents.code_review_sampling_threshold 500 0 10000000 "$BUREAU_CODE_REVIEW_SAMPLING_THRESHOLD")
# How merge-pipeline closes the PR. Valid: squash | merge | rebase. Default
# squash so shipped main never carries the in-development merge commits the
# pipelines accumulate. Repos that want explicit merge-commit history (or
# strict linear via rebase) opt out per-repo.
# Per-stage model override. Resolution is performed live by
# resolve_model_for_stage / claude_cmd_for_stage — see below for the
# precedence contract. Example .bureau.json shape:
#   {"agents": {"model": "claude-sonnet-4-6",
#               "spec": {"model": "claude-opus-4-7"},
#               "code_review": {"model": "claude-haiku-4-5-20251001"}}}
#
# bureau_get_agent_model: type-safe lookup for `.agents.<stage>.model`. An
# agent toggle may be a boolean (`true`/`false`) or a string (`"v2"`); plain
# `.agents.<stage>.model` errors with "Cannot index boolean with string". This
# helper guards on type and returns empty unless `.agents.<stage>` is actually
# an object holding a `.model` field.
bureau_get_agent_model() {
  jq -r ".agents.$1 | if type==\"object\" then .model // empty else empty end" "$BUREAU_CONFIG"
}

# NOTE: We deliberately do NOT pre-load BUREAU_MODEL_DEFAULT or
# BUREAU_MODEL_<STAGE> from .bureau.json here. The previous source-time
# pre-load had two failure modes:
#   (a) an operator's `BUREAU_MODEL_<STAGE>=…` env override got CLOBBERED
#       by the JSON read, so the documented "env beats per-stage JSON"
#       contract silently broke;
#   (b) downstream consumers (bureau-status.sh --config, claude_cmd_for_stage)
#       couldn't tell whether `BUREAU_MODEL_<STAGE>` came from an operator or
#       from the JSON pre-load, so resolution precedence was indeterminate.
# Resolution now happens live via resolve_model_for_stage on every call.

# Cap on concurrent in-flight issues. 0 = unlimited (current default).
# 1 = single-flight (drain one issue end-to-end before another enters Spec).
# Higher values bound parallelism without forbidding it. Only spec-pipeline
# honours this; downstream stages keep operating on whatever's already in
# flight so a cap of 1 doesn't deadlock the loop.
BUREAU_MAX_CONCURRENT_ISSUES=$(_bureau_config_number .agents.max_concurrent_issues 0 0 1000 "$BUREAU_MAX_CONCURRENT_ISSUES")
case "$BUREAU_MERGE_STRATEGY" in
  squash|merge|rebase) ;;
  *)
    echo "WARN: .agents.merge_strategy = '$BUREAU_MERGE_STRATEGY' is not one of {squash, merge, rebase} — falling back to squash." >&2
    BUREAU_MERGE_STRATEGY="squash"
    ;;
esac

# ── Merge policy (agents.merge_mode) ──────────────────────────────────
# Who merges an approved PR. "auto" (default): the pipeline, through
# merge-pipeline.sh. "manual": a human. Then the merge and rebase agents are off
# (agent_enabled), merge-pipeline.sh and rebase-pipeline.sh refuse before any
# Linear, gh or git call, and the review stage parks an approved ticket in the
# Merge state instead of merging it. manual needs that Merge state: without it
# the review stage refuses at its start (exit 24) — there is nowhere to park.
# The policy holds regardless of agents.merge / agents.rebase and
# BUREAU_FORCE_ALL_AGENTS (the shepherd forces every stage on), which is why it
# is its own key. It replaces the local kill-switches installs carried at the
# top of both scripts.
#
# Absent (or null) is auto. Every other value but exactly "auto" or "manual" —
# a typo, "auto\n", or `false` meant as "don't merge" — falls closed to manual:
# it must never switch automatic merging on. jq compares the raw value, so the
# shell never sees a trailing newline it could strip. Read from .bureau.json
# only, no env override. bureau-doctor.py applies the same rule.
case "$BUREAU_MERGE_MODE" in
  auto|manual) ;;
  *)
    echo "WARN: .agents.merge_mode = '$BUREAU_MERGE_MODE' is not one of {auto, manual} — falling closed to manual (no automatic merge or rebase)." >&2
    BUREAU_MERGE_MODE="manual"
    ;;
esac

# bureau_merge_is_manual — true unless the merge mode is exactly "auto", so an
# unset value also counts as manual.
bureau_merge_is_manual() {
  [ "${BUREAU_MERGE_MODE:-}" != auto ]
}

# merge_mode_lacks_merge_state — true when a human merges but the first team has
# no Merge state to park an approved ticket in. The review stage refuses then.
merge_mode_lacks_merge_state() {
  bureau_merge_is_manual && [ -z "${BUREAU_STATE_MERGE:-}" ]
}

# stop_before_merge_was_asked <exit-code> — true when the code is 20
# (stopped-before-merge) and the caller asked for that stop (--no-merge /
# BUREAU_NO_MERGE). That 20 is the requested end of the automated run, so the
# shepherd and the queue loop stop quietly instead of alerting. Any other 20
# still alerts; under merge_mode manual no template stage exits 20.
stop_before_merge_was_asked() {
  [ "${1:-}" = 20 ] && bureau_stop_requested
}
# ── End of merge policy ───────────────────────────────────────────────

# _bureau_gh_pr_retry <branch> <verb> [args...]. Keep stdout clean for the
# URL/number capture, retry HTTP 429/5xx and transport errors, return 18 on
# failure. Defaults: three retries, waiting 2/4/8 s;
# env/.env may set 0..5 retries and a 0..60 s initial wait (doubles, capped at 60).
_bureau_gh_pr_retry() {
  local branch="$1"
  shift
  local retries wait attempt=1 output error_file
  retries=$(bureau_number BUREAU_IMPL_PR_RETRIES "${BUREAU_IMPL_PR_RETRIES:-3}" 3 0 5)
  wait=$(bureau_number BUREAU_IMPL_PR_RETRY_WAIT "${BUREAU_IMPL_PR_RETRY_WAIT:-2}" 2 0 60)
  error_file=$(mktemp -t bureau-gh-pr.XXXXXXXX) || {
    echo "gh pr $1: could not create an error file for branch '$branch' (exit 18)." >&2
    return 18
  }
  while :; do
    if output=$(gh pr "$@" 2>"$error_file"); then
      rm -f "$error_file"
      printf '%s\n' "$output"
      return 0
    fi
    # gh reports an already-ready PR as an error. A rerun after a successful
    # ready flip but a failed URL read must still be able to finish.
    if [ "$1" = ready ] && grep -Fq 'is already "ready for review"' "$error_file"; then
      rm -f "$error_file"
      return 0
    fi
    if [ "$attempt" -gt "$retries" ] || ! LC_ALL=C grep -Eiq \
      'HTTP (429|5[0-9][0-9])|rate limit|timed out|timeout|context deadline exceeded|connection (reset|refused)|(^|[[:space:]:])EOF([[:space:]]|$)|TLS handshake|temporary failure|no such host|network is unreachable' "$error_file"; then
      break
    fi
    echo "gh pr $1: transient failure, attempt $attempt of $((retries + 1)); retrying in ${wait}s" >&2
    sleep "$wait" || break
    attempt=$((attempt + 1))
    wait=$((wait * 2))
    [ "$wait" -le 60 ] || wait=60
  done
  rm -f "$error_file"
  echo "gh pr $1 failed after $attempt attempt(s)." >&2
  return 18
}

# Implement's post-push PR step retains its recovery message.
bureau_gh_pr_retry() {
  _bureau_gh_pr_retry "$@" || {
    echo "HOLD: branch '$1' is pushed; only the PR step is incomplete. Re-run the implement stage (exit 18: gh-failed)." >&2
    return 18
  }
}

# An empty result confirms no open PR; a failed or malformed lookup is 18.
bureau_open_pr_number() {
  local number
  number=$(_bureau_gh_pr_retry "$1" list --head "$1" --json number --jq '.[0].number') || {
    echo "ERROR: PR lookup failed for branch '$1' (exit 18: gh-failed)." >&2
    return 18
  }
  case "$number" in ''|null) return 0 ;; esac
  if ! [[ "$number" =~ ^[1-9][0-9]*$ ]]; then
    echo "ERROR: PR lookup returned an invalid number for branch '$1' (exit 18: gh-failed)." >&2
    return 18
  fi
  printf '%s\n' "$number"
}

# ── Linear fetches: check the answer, retry, else stop with our own code ──
# Carried over from an installation, where every fetch used to be
# passed on unchecked: an error page ended at `jq` with exit 5, while an answer
# carrying `errors`, an empty answer and a failed connection all came back as
# SUCCESS with an empty result — and the stage then decided on that empty
# result (it moved a ticket from Build Review back to Build and reported a
# missing branch marker).
#
# A fetch now counts as successful only when curl exited 0 within its time
# limit, the server answered with an HTTP 2xx status, the body as received (NUL
# bytes included) is ONE JSON object, that object carries a non-empty object
# `data` in which no requested root field is null, it has no non-empty `errors`,
# and — where the caller names one — the answer has the shape the caller reads.
# Any other answer is unusable, gets exactly one fault class from the fixed list
# (no-response, not-json, graphql-errors, no-data) and is retried after a wait.
# If it stays unusable the fetch prints NOTHING and returns
# $BUREAU_EXIT_LINEAR_UNUSABLE; no answer text and no key travels in a message.
#
# Carried over from an installation: curl used to run
# with neither a status check nor a time limit. An error page whose body was
# `{"data":{}}` counted as a success, every reader then answered "nothing"
# (no state, no labels) with exit 0 and the shepherd slept forever or walked
# past needs-human; a hanging request never reached the retry at all. And the
# shell drops NUL bytes while it captures, so a body that jq would reject
# reached the check already cleaned. Now every NUL byte is turned into a
# control byte that no JSON text may contain before the shell sees the body,
# and the status and the time limit are read from curl itself.
#
# A root field that is null without `errors` is a broken answer here because
# every root field this template asks for (`issues`, `issueLabels`, `viewer`
# and the mutation payloads) is non-null in Linear's schema. A future query of
# a nullable root field (e.g. `issueVcsBranchSearch`) must not go through
# these helpers unchanged. An issue query that matches no issue (`nodes: []`)
# is a usable answer: "no such ticket" is not "Linear unusable".
#
# The code is 27 (`linear-unusable` in exit_class), not installation A's 20: in
# this template 20 is `stopped-before-merge`. 10 (`linear-down`) stays the
# precondition code for a missing or invalid key.
#
# Settings (first usable wins): environment (and therefore .env) →
# .bureau.json `.linear.retry.*` → default. Defaults: three retries, waiting
# 10, 30 and 60 seconds. Zero retries and a wait of 0 are valid.
# The time limit of one request comes the same way from
# BUREAU_LINEAR_MAX_TIME / `.linear.request.max_time` (1 to 300 s, default 30)
# and BUREAU_LINEAR_CONNECT_TIMEOUT / `.linear.request.connect_timeout` (1 to
# 60 s, default 10). With the defaults a fetch that stays unusable gives up
# after at most 4 attempts × 30 s + 10 + 30 + 60 s of waiting = 220 s; with
# every setting at its maximum after 11 × 300 s + 10 × 600 s = 9,300 s.
BUREAU_EXIT_LINEAR_UNUSABLE=27

# The write-out curl appends after the body: a marker line and the HTTP status.
# Real curl prints it on every run, 000 when no answer came. An output without
# it can only come from a curl double in a test, whose answer is then judged by
# its body alone — the status check itself is held by tests that print one.
_BUREAU_LINEAR_STATUS_MARK='__BUREAU_HTTP_STATUS__:'

# _bureau_linear_classify <curl-exit> <answer> [<http-status>] [<shape>] —
# prints the fault class, or nothing when the answer is usable. Reads no value
# out of the answer.
#   <http-status>: the status curl reported; any status outside 2xx is
#     unusable. Empty or left out, the status is not judged.
#   <shape>: a jq condition on the whole answer that must hold (a constant
#     from this file, never text from outside); a broken shape is no-data.
_bureau_linear_classify() {
  local code="$1" answer="$2" status="${3:-}" shape="${4:-true}"
  [ "$code" = 0 ] || { printf 'no-response'; return 0; }
  # A NUL byte from the wire arrives here as \001 (see _bureau_linear_fetch);
  # no JSON text may contain either byte unescaped.
  case "$answer" in
    *$'\001'*) printf 'not-json'; return 0 ;;
  esac
  case "$answer" in
    *[![:space:]]*) ;;
    *) printf 'no-response'; return 0 ;;
  esac
  local finding
  # -s so that two JSON values in one body ("{} {}") are not read as one.
  finding=$(printf '%s' "$answer" | jq -s -r '
    if length != 1 then "not-json"
    elif (.[0] | type) != "object" then "no-data"
    elif (.[0].errors != null) and (.[0].errors != []) then "graphql-errors"
    elif (.[0].data | type) != "object" then "no-data"
    elif (.[0].data | length) == 0 then "no-data"
    elif ([.[0].data[] | select(. == null)] | length) > 0 then "no-data"
    elif (.[0] | '"$shape"') != true then "no-data"
    else "" end' 2>/dev/null) || finding="not-json"
  case "$finding" in
    '' | not-json | no-data | graphql-errors) ;;
    *) finding="not-json" ;;
  esac
  if [ -z "$finding" ] && [ -n "$status" ]; then
    case "$status" in
      2[0-9][0-9]) ;;
      *) finding="no-response" ;;
    esac
  fi
  printf '%s' "$finding"
}

# _bureau_linear_number <value> <max> [<min>] — prints <value> as a number
# without leading zeros, or nothing (exit 1) when it is not a whole number from
# <min> (default 0) to <max>. Digits only: no whitespace, no sign, no dot, no second word. The value
# never reaches an arithmetic context before it has passed this check.
_bureau_linear_number() {
  local value="$1" max="$2" min="${3:-0}"
  case "$value" in
    '' | *[!0123456789]*) return 1 ;;
  esac
  [ "${#value}" -gt 4 ] && return 1
  value="${value#"${value%%[!0]*}"}"
  [ -z "$value" ] && value=0
  [ "$value" -le "$max" ] && [ "$value" -ge "$min" ] || return 1
  printf '%s' "$value"
}

# _bureau_linear_setting <key> <value-from-env> <json-path> <default> <max> [<min>]
# An empty value counts as "not set", silently. Any other invalid value is
# dropped: the next source applies, and one warning on stderr names the key or
# the JSON path and NEVER the value.
_bureau_linear_setting() {
  local name="$1" from_env="$2" path="$3" default="$4" max="$5" min="${6:-0}"
  local number
  if [ -n "$from_env" ]; then
    if number=$(_bureau_linear_number "$from_env" "$max" "$min"); then
      printf '%s' "$number"
      return 0
    fi
    echo "warning: $name ignored: not a whole number of $min to $max written in digits only; the next source applies" >&2
  fi
  local from_json
  # Two guards, because a command substitution does not hand on what jq wrote.
  # First: the value has to be digits only ALREADY INSIDE jq. A shell drops every
  # embedded NUL byte while capturing (bash 3.2 and 5), so a `"0\u0000"` in the
  # JSON would otherwise reach the check as a clean `0` and pass it — the retry
  # would be off without a word. What is not digits only leaves jq as the word
  # `invalid`, which _bureau_linear_number rejects like any other non-number, so
  # the one place that decides what a number is stays the one place.
  # Second: the trailing '#' is a marker, not part of the value, because the
  # capture also strips every trailing newline — with the marker a `"0\n"`
  # survives as far as the check. Only the last '#' is removed, so a value
  # ending in '#' stays invalid as well.
  from_json=$(jq -r "
    try ($path) catch null
    | if . == null then \"\" else (if type == \"string\" then . else tojson end) end
    | (if (explode | all(. >= 48 and . <= 57)) then . else \"invalid\" end) + \"#\"" \
    "$BUREAU_CONFIG" 2>/dev/null) || from_json="#"
  from_json=${from_json%\#}
  if [ -n "$from_json" ]; then
    if number=$(_bureau_linear_number "$from_json" "$max" "$min"); then
      printf '%s' "$number"
      return 0
    fi
    echo "warning: $path ignored: not a whole number of $min to $max written in digits only; the default applies" >&2
  fi
  printf '%s' "$default"
}

# _bureau_linear_record <fault-class> — remember the fault class of the LAST
# attempt; shepherd.sh reads the file after a stage exited with
# $BUREAU_EXIT_LINEAR_UNUSABLE. Writes only a name from the fixed list, never a
# byte of the answer. Silent on every failure: a halt must not depend on a
# writable file.
_bureau_linear_record() {
  local file="${_BUREAU_LINEAR_FAULT_FILE:-}"
  [ -n "$file" ] || return 0
  printf '%s\n' "$1" > "$file" 2>/dev/null || true
  return 0
}

# _bureau_linear_request_limits — prints "<max-time> <connect-timeout>" for one
# request. Read on every fetch (lazily, like the retry settings) because a stage
# loads .env only after it has sourced this file. The minimum is 1: 0 would
# mean "no limit" to curl, so it is invalid like any other bad value — the
# warning names the key and the next source (.bureau.json, then the default)
# applies.
_bureau_linear_request_limits() {
  local max_time connect
  max_time=$(_bureau_linear_setting BUREAU_LINEAR_MAX_TIME "${BUREAU_LINEAR_MAX_TIME:-}" '.linear.request.max_time' 30 300 1)
  connect=$(_bureau_linear_setting BUREAU_LINEAR_CONNECT_TIMEOUT "${BUREAU_LINEAR_CONNECT_TIMEOUT:-}" '.linear.request.connect_timeout' 10 60 1)
  printf '%s %s' "$max_time" "$connect"
}

# _bureau_linear_fetch <payload> [<shape>] — one fetch, retried while the
# answer is unusable. <shape> is passed on to _bureau_linear_classify.
# stdout: the usable answer, otherwise nothing. Exit: 0 or
# $BUREAU_EXIT_LINEAR_UNUSABLE.
#
# The retry settings are read only once an answer is unusable: a healthy fetch
# waits not at all, retries not at all and prints no extra line. On a halt path
# (_BUREAU_LINEAR_SINGLE_ATTEMPT=1, set by shepherd.sh and by the spec stage's
# rollback trap) a single attempt is made without any retry wait. Each attempt
# can still take up to the request time limit, so a halt with N writes takes at
# most N × max-time (30 s by default) — bounded, but it grows with the writes.
# _bureau_curl_config <option> <value> — one line of a curl config file
# (curl -K -) with <value> quoted and backslash, quote, newline, carriage
# return and tab escaped: a secret, or text that may hold one (an alert's log
# tail), goes to curl on stdin this way instead of on its argument list.
_bureau_curl_config() {
  local value="$2"
  value="${value//\\/\\\\}"
  value="${value//\"/\\\"}"
  value="${value//$'\n'/\\n}"
  value="${value//$'\r'/\\r}"
  value="${value//$'\t'/\\t}"
  printf '%s = "%s"\n' "$1" "$value"
}

_bureau_linear_fetch() {
  local payload="$1" shape="${2:-true}"
  local attempt=1 code raw answer status fault wait limits max_time connect
  local planned=0 retries=0 w1=10 w2=30 w3=60
  limits=$(_bureau_linear_request_limits)
  max_time="${limits% *}"
  connect="${limits#* }"
  while : ; do
    code=0
    # tr runs before the shell captures anything: a NUL byte would otherwise be
    # dropped silently and the rest could pass as clean JSON. The exit code is
    # curl's own, not tr's, with or without the caller's pipefail.
    # The key reaches curl on stdin as a config line (-K -), never in its
    # argument list, which `ps` shows to every process (on Linux to every
    # user), and curl itself starts without the secrets in its environment
    # (dropped in this subshell after the config line is built). A running
    # `set -x` is off inside the subshell, so the key is not traced.
    raw=$({ set +x; } 2>/dev/null
      auth_config=$(_bureau_curl_config header "Authorization: ${API_KEY:-$LINEAR_API_KEY}")
      _bureau_drop_secrets
      curl -s -X POST https://api.linear.app/graphql \
      --connect-timeout "$connect" --max-time "$max_time" \
      -w "\\n${_BUREAU_LINEAR_STATUS_MARK}%{http_code}" \
      -H "Content-Type: application/json" \
      -K - -d "$payload" <<< "$auth_config" \
      | LC_ALL=C tr '\000' '\001'; exit "${PIPESTATUS[0]}") || code=$?
    case "$raw" in
      *"$_BUREAU_LINEAR_STATUS_MARK"*)
        status="${raw##*"$_BUREAU_LINEAR_STATUS_MARK"}"
        answer="${raw%$'\n'"$_BUREAU_LINEAR_STATUS_MARK"*}"
        ;;
      *)
        status=""
        answer="$raw"
        ;;
    esac
    [ "$code" = 28 ] && echo "linear: no answer within ${max_time}s (curl timed out)" >&2
    fault=$(_bureau_linear_classify "$code" "$answer" "$status" "$shape")
    if [ -z "$fault" ]; then
      printf '%s' "$answer"
      return 0
    fi
    if [ "${_BUREAU_LINEAR_SINGLE_ATTEMPT:-0}" = 1 ]; then
      echo "linear: unusable answer ($fault) on a halt path — one attempt only, giving up" >&2
      return "$BUREAU_EXIT_LINEAR_UNUSABLE"
    fi
    if [ "$planned" = 0 ]; then
      retries=$(_bureau_linear_setting BUREAU_LINEAR_RETRIES "${BUREAU_LINEAR_RETRIES:-}" '.linear.retry.retries' 3 10)
      w1=$(_bureau_linear_setting BUREAU_LINEAR_RETRY_WAIT_1 "${BUREAU_LINEAR_RETRY_WAIT_1:-}" '.linear.retry.wait_1' 10 600)
      w2=$(_bureau_linear_setting BUREAU_LINEAR_RETRY_WAIT_2 "${BUREAU_LINEAR_RETRY_WAIT_2:-}" '.linear.retry.wait_2' 30 600)
      w3=$(_bureau_linear_setting BUREAU_LINEAR_RETRY_WAIT_3 "${BUREAU_LINEAR_RETRY_WAIT_3:-}" '.linear.retry.wait_3' 60 600)
      planned=1
    fi
    if [ "$attempt" -gt "$retries" ]; then
      echo "linear: unusable answer ($fault) after $attempt attempt(s) — giving up with exit $BUREAU_EXIT_LINEAR_UNUSABLE" >&2
      _bureau_linear_record "$fault"
      return "$BUREAU_EXIT_LINEAR_UNUSABLE"
    fi
    case "$attempt" in
      1) wait="$w1" ;;
      2) wait="$w2" ;;
      *) wait="$w3" ;;
    esac
    echo "linear: unusable answer ($fault), attempt $attempt of $((retries + 1)) — retrying in ${wait}s" >&2
    sleep "$wait"
    attempt=$((attempt + 1))
  done
}

# halt_if_linear_unusable <exit-code> — for the few call sites that CATCH a
# helper's exit code (`if add_issue_label …; then`). Ends the stage when the
# code says "Linear stayed unusable"; returns 1 for every other non-zero code,
# so the caller's own error branch runs exactly as before.
halt_if_linear_unusable() {
  if [ "${1:-0}" = "$BUREAU_EXIT_LINEAR_UNUSABLE" ]; then
    echo "linear: the stage cannot decide without this answer — giving up with exit $BUREAU_EXIT_LINEAR_UNUSABLE" >&2
    exit "$BUREAU_EXIT_LINEAR_UNUSABLE"
  fi
  return 1
}

# Helper: query Linear GraphQL. Every caller captures the answer first and
# carries `|| return $?`: piped straight into jq, the fetch's exit code is lost.
linear_query() {
  _bureau_linear_fetch "{\"query\": \"$1\"}"
}

# Helper: run a raw GraphQL payload (for mutations that need variables).
# linear_raw <payload> [<shape>] — a reader passes the shape its jq depends on
# (see the _BUREAU_SHAPE_* constants below), as linear_issue_query does.
linear_raw() {
  _bureau_linear_fetch "$1" "${2:-}"
}

# The shapes the issue readers below depend on. A reader that fills a missing
# list with `// []` cannot tell "this ticket has no labels" from "the answer
# carried no label list", so the list has to be there before the answer counts
# as usable — and a broken one goes through the retry ladder like any other
# unusable answer. An issue query that matches nothing (`nodes: []`) passes:
# every condition over no nodes holds.
_BUREAU_SHAPE_ISSUES='((.data.issues.nodes | type) == "array")'
_BUREAU_SHAPE_ISSUE_LABELS="$_BUREAU_SHAPE_ISSUES"' and all(.data.issues.nodes[]; (.labels.nodes | type) == "array")'
_BUREAU_SHAPE_ISSUE_STATE="$_BUREAU_SHAPE_ISSUE_LABELS"' and all(.data.issues.nodes[]; (.state.id | type) == "string")'
_BUREAU_SHAPE_ISSUE_COMMENTS="$_BUREAU_SHAPE_ISSUES"' and all(.data.issues.nodes[]; (.comments.nodes | type) == "array")'

# linear_issue_query <query> <shape> — linear_query for a reader that depends
# on <shape> (one of the _BUREAU_SHAPE_* constants).
linear_issue_query() {
  _bureau_linear_fetch "{\"query\": \"$1\"}" "$2"
}

# per-stage model resolution. Resolution order (first non-empty
# wins):
#   1. BUREAU_MODEL_<STAGE> env  (operator override, e.g. ad-hoc shell var)
#   2. .agents.<stage>.model     (per-stage JSON)
#   3. .agents.model             (workspace JSON default)
#   4. BUREAU_MODEL_DEFAULT env  (workspace env fallback, typically .env)
#   5. empty → no --model flag emitted (claude CLI's own default applies)
#
# Reads JSON live every call. Does NOT depend on any source-time JSON→env
# pre-load (see the note above bureau_get_agent_model for why). Single source
# of truth: both claude_cmd_for_stage and the bureau-status.sh --config
# display call this.
#
# Stage names match the .bureau.json agents.* keys: spec, spec_review, ux,
# copy, implement, qa, code_review, merge, research.
#
# Stdout: the resolved model identifier, or empty if none configured.
resolve_model_for_stage() {
  local stage="$1"
  # bash 3.2 (macOS default) lacks ${var^^} uppercase expansion, so use tr.
  # See similar bash-3.2 caveat in pick_issue (parallel arrays vs `declare -A`).
  local upper
  upper=$(printf '%s' "$stage" | tr '[:lower:]' '[:upper:]')
  local var="BUREAU_MODEL_${upper}"
  local model

  # (1) per-stage env (operator override)
  model="${!var:-}"

  # (2) per-stage JSON
  if [ -z "$model" ]; then
    model=$(bureau_get_agent_model "$stage")
  fi

  # (3) workspace JSON default
  if [ -z "$model" ]; then
    model=$(bureau_get '.agents.model // empty')
  fi

  # (4) workspace env fallback
  if [ -z "$model" ]; then
    model="${BUREAU_MODEL_DEFAULT:-}"
  fi

  printf '%s' "$model"
}

# Resolve which model RUNNER backs a stage: "claude" (default) or "codex".
# Same precedence ladder as resolve_model_for_stage:
#   (1) per-stage env   BUREAU_RUNNER_<STAGE>   (e.g. BUREAU_RUNNER_QA=codex)
#   (2) per-stage JSON  .agents.<stage>.runner
#   (3) workspace JSON  .agents.runner
#   (4) hard default    "claude"
# Anything other than "codex" resolves to "claude" — opt-in, never silent.
resolve_runner_for_stage() {
  local stage="$1"
  local upper
  upper=$(printf '%s' "$stage" | tr '[:lower:]' '[:upper:]')
  local var="BUREAU_RUNNER_${upper}"
  local runner
  runner="${!var:-}"
  if [ -z "$runner" ]; then
    runner=$(jq -r ".agents.$stage | if type==\"object\" then .runner // empty else empty end" "$BUREAU_CONFIG" 2>/dev/null)
  fi
  if [ -z "$runner" ]; then
    runner=$(bureau_get '.agents.runner // empty')
  fi
  runner="${runner:-claude}"
  case "$runner" in claude|codex) echo "$runner" ;; *) echo "ERROR: unknown runner $runner" >&2; return 22 ;; esac
}

# Publication state outlives command substitutions and failure/EXIT pushes.
# Conflict resolver shells inherit this session, never permission to publish.
_BUREAU_BOUNDARY_SESSION="${_BUREAU_BOUNDARY_PARENT_SESSION:-${BUREAU_STAGE_ATTEMPT_ID:-$$}}"
_BUREAU_BOUNDARY_OWNER_PID="${_BUREAU_BOUNDARY_PARENT_OWNER_PID:-$$}"

bureau_boundary_session_cleanup() {
  # Resolver/helper shells share their parent's session and must not end it.
  [ "$_BUREAU_BOUNDARY_OWNER_PID" = "$$" ] || return 0
  local common code state cleanup_state git_dir
  # Disabled/no-op stages have no session to finish. Inspect the repository
  # metadata first, without adding Git calls to their frozen call protocol.
  git_dir="$PWD/.git"
  if [ -f "$git_dir" ]; then
    IFS= read -r git_dir < "$git_dir" || return 0
    case "$git_dir" in 'gitdir: '*) git_dir="${git_dir#gitdir: }" ;; *) return 0 ;; esac
    case "$git_dir" in /*) ;; *) git_dir="$PWD/$git_dir" ;; esac
  fi
  common="$git_dir"
  if [ -f "$git_dir/commondir" ]; then
    IFS= read -r common < "$git_dir/commondir" || return 0
    case "$common" in /*) ;; *) common="$git_dir/$common" ;; esac
  fi
  [ -d "$common/bureau/agent-boundaries" ] || return 0
  # Once state exists, resolve and verify the actual common directory as before.
  common=$(git rev-parse --git-common-dir 2>/dev/null) || return 0
  case "$common" in /*) ;; *) common="$PWD/$common" ;; esac
  cleanup_state="$common/bureau/agent-boundaries/finish-$_BUREAU_BOUNDARY_OWNER_PID.json"
  # Cleanup must neither read candidate configuration nor freeze fresh code
  # after an agent. Use a pre-existing, checksum-verified session validator.
  for code in "$common"/bureau/agent-boundaries/*.json.code; do
    [ -d "$code" ] && [ ! -L "$code" ] || continue
    state="${code%.code}"
    ( cd "$code" && shasum -a 256 -c "$state.checksums" >/dev/null 2>&1 ) || continue
    if python3 -I -B "$code/bureau-boundary.py" finish --repo "$PWD" --state "$cleanup_state" \
      --owner-pid "$_BUREAU_BOUNDARY_OWNER_PID" >/dev/null; then break; fi
  done
}

bureau_boundary_session_ending() {
  # Mark the final publication phase after joining writers. Keep warm history
  # until the handler's last boundary call, then explicitly clean the session.
  _BUREAU_BOUNDARY_ENDING=1
}
# Pipelines with their own EXIT handler call session_ending after joining writers.
if [ -z "$(trap -p EXIT)" ]; then trap bureau_boundary_session_cleanup EXIT; fi

bureau_boundary_path() {
  local common key
  common=$(git rev-parse --git-common-dir) || return 24
  key=$(printf '%s' "$PWD:$_BUREAU_BOUNDARY_SESSION" | shasum -a 256) || return 24
  printf '%s/bureau/agent-boundaries/%s.json\n' "$common" "${key%% *}"
}

bureau_boundary_branch() {
  local base="$1" target="$2" branch
  branch="${BRANCH:-${FEATURE_BRANCH:-${_BUREAU_BOUNDARY_BRANCH:-}}}"
  if [ -z "$branch" ]; then
    branch=$(git symbolic-ref --quiet HEAD 2>/dev/null) || branch=""
    case "$branch" in
      refs/heads/*) branch="${branch#refs/heads/}" ;;
      *) branch="" ;;
    esac
    case "$branch" in "$base"|"$target") branch="" ;; esac
  fi
  printf '%s\n' "$branch"
}

bureau_boundary_command() {
  local action="$1" state base branch target code checksum config="${BUREAU_CONFIG:-}"; shift
  local session_options=(--owner-pid "${_BUREAU_BOUNDARY_OWNER_PID:-$$}")
  if [ -z "$config" ] && [ -f .bureau.json ]; then config="$PWD/.bureau.json"; fi
  state=$(bureau_boundary_path) || return 24
  case "$state" in /*) ;; *) state="$PWD/$state" ;; esac
  code="$state.code"
  checksum="$state.checksums"
  # Freeze the two enforcement modules before any agent starts. Editing the
  # installed runtime cannot replace the validator used by this session.
  if [ ! -s "$checksum" ]; then
    mkdir -p "$(dirname "$code")" || return 24
    # Parallel specialists can be the first users of this session. Serialize
    # the complete freeze, not merely mkdir: a visible partial directory is
    # neither a usable validator nor permission to copy candidate code again.
    python3 -I -B - "$state" "$code" "$checksum" "$(dirname "$BUREAU_RUNTIME")" <<'PY_FREEZE' || return 24
import fcntl, hashlib, os
from pathlib import Path
import shutil, sys
state, code, checksum, source = map(Path, sys.argv[1:])
try:
    with Path(str(state) + '.freeze.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if code.exists():
            if not code.is_dir() or not checksum.is_file() or not checksum.stat().st_size:
                raise ValueError('incomplete validator')
        else:
            if state.exists(): raise ValueError('missing frozen validator')
            code.mkdir(mode=0o700)
            names = ('bureau-boundary.py', 'bureau-review-config.py')
            for name in names: shutil.copyfile(source / name, code / name)
            temporary = Path(str(checksum) + '.tmp')
            temporary.write_text(''.join(hashlib.sha256((code / name).read_bytes()).hexdigest()
                                         + '  ' + name + '\n' for name in names))
            os.replace(temporary, checksum)
except Exception:
    print('Publication validator freeze unavailable', file=sys.stderr)
    sys.exit(24)
PY_FREEZE
  fi
  ( cd "$code" && shasum -a 256 -c "$checksum" >/dev/null 2>&1 ) || return 24
  if [ "$action" = finish ]; then
    base=main; target=""; branch=""
  else
    base=$(bureau_get '.repo.base_branch // "main"') || return 24
    target="${BUREAU_BOUNDARY_BASE_REF:-${PR_BASE_REF:-${QA_BASE_REF:-}}}"
    # Preparation passes the exact branch used for PR discovery, including empty.
    if [ "${1:-}" = --resolved-branch ]; then
      branch="$2"; shift 2
    else
      branch=$(bureau_boundary_branch "$base" "$target") || return 24
    fi
  fi
  ( # Disable tracing before inspecting secrets. The subshell restores the
    # caller's tracing state on every return, including environment failures.
    case $- in (*x*) set +x ;; esac
    _bureau_env_build default "LINEAR_API_KEY TELEGRAM_BOT_TOKEN TELEGRAM_ALERT_CHAT_ID" 1
    /usr/bin/env "${_BUREAU_ENV_ARGV[@]}" PYTHONDONTWRITEBYTECODE=1 \
      python3 -I -B "$code/bureau-boundary.py" "$action" \
      --repo "$PWD" --state "$state" --config "$config" --base "$base" --branch "$branch" --target "$target" \
      --operation-base "${BUREAU_BOUNDARY_OPERATION_BASE_REF:-}" "${session_options[@]}" "$@" ) || {
    local boundary_child_rc=$?
    case "$boundary_child_rc" in
      18|19|20|24|25) return "$boundary_child_rc" ;;
      *) return 24 ;;
    esac
  }
}

bureau_boundary_refresh() {
  echo 'Remote base changed independently during the agent stage; publication stopped. Prepare a fresh stage against the current remote base (20).' >&2
  if [ -n "${BUREAU_MERGE_GATE_REPORT:-}" ]; then
    printf 'preparation-invalidated\nremote_boundary: prepare against the current base before resuming\n' > "$BUREAU_MERGE_GATE_REPORT"
  fi
}

bureau_publication_prepare() {
  local snapshot rc=0
  _BUREAU_BOUNDARY_BRANCH="${BRANCH:-${FEATURE_BRANCH:-}}"
  _BUREAU_BOUNDARY_STATE=$(bureau_boundary_path) || return 24
  case "$_BUREAU_BOUNDARY_STATE" in /*) ;; *) _BUREAU_BOUNDARY_STATE="$PWD/$_BUREAU_BOUNDARY_STATE" ;; esac
  _BUREAU_BOUNDARY_PARENT_SESSION="$_BUREAU_BOUNDARY_SESSION"
  _BUREAU_BOUNDARY_PARENT_OWNER_PID="${_BUREAU_BOUNDARY_OWNER_PID:-$$}"
  export _BUREAU_BOUNDARY_BRANCH _BUREAU_BOUNDARY_STATE _BUREAU_BOUNDARY_PARENT_SESSION _BUREAU_BOUNDARY_PARENT_OWNER_PID
  snapshot=$(mktemp) || return 24
  bureau_agent_boundary_begin preparation "$snapshot" || rc=$?
  rm -f "$snapshot"
  if [ "$rc" = 25 ]; then
    _BUREAU_PUBLICATION_HELD=1
    bureau_boundary_hold "${BUREAU_STAGE:-preparation}"
  fi
  return "$rc"
}

bureau_agent_boundary_begin() {
  local pr="${PR_NUMBER:-${QA_PR:-${OPEN_PR_AT_START:-}}}"
  local base branch target="${BUREAU_BOUNDARY_BASE_REF:-${PR_BASE_REF:-${QA_BASE_REF:-}}}"
  local args=()
  [ -z "${3:-}" ] || args+=(--agent-temp "$3")
  base=$(bureau_get '.repo.base_branch // "main"') || return 24
  branch=$(bureau_boundary_branch "$base" "$target") || return 24
  case "$pr" in null|0) pr="" ;; esac
  if [ -z "$pr" ] && [ -n "$branch" ]; then
    pr=$(bureau_open_pr_number "$branch") || {
      bureau_boundary_command invalidate --resolved-branch "$branch" --code 18 >/dev/null 2>&1 || true
      return 18
    }
  fi
  bureau_boundary_command begin --resolved-branch "$branch" --stage "$1" --snapshot "$2" --pr "$pr" ${args[@]+"${args[@]}"}
}

bureau_agent_boundary_end() {
  bureau_boundary_command end --snapshot "$1" --attempts "$2"
}

bureau_boundary_hold() {
  local issue="${BUREAU_CURRENT_ISSUE:-${ISSUE:-}}" stage="$1" rc=0
  local detail='Agent publication boundary held, including protected paths, Git and GitHub operations. No further Bureau publication or routing is authorised. Preserve the entire checkout, inspect publication-boundary evidence for affected paths and commit IDs, and reconcile before preparing a fresh stage.'
  local path_report
  path_report=$(bureau_boundary_command report 2>/dev/null) || path_report=""
  bureau_boundary_command finish >/dev/null 2>&1 || true
  [ -z "$path_report" ] || detail="$detail Affected paths and commits: $path_report"
  echo "$detail (25)" >&2
  bureau_outcome_signal human_hold || true
  local state
  state=$(bureau_boundary_path) || state=""
  if [ -n "$state" ]; then mkdir "$state.reported" 2>/dev/null || return 0; fi
  [ -n "$issue" ] || return 0
  bureau_ticket_reason "$issue" human_hold 25 || true
  ( mark_needs_human "$issue" "$stage" 25 decision "$detail" operator ) || rc=$?
  # Comment and alert contain no remote URL or agent-controlled argument.
  ( post_comment "$issue" "$detail" ) || true
  ( alert_telegram "$issue" "$stage" 25 "$detail" ) || true
  [ "$rc" != 130 ] || exit 130
}

bureau_confirm_publication() {
  local sha rc=0
  sha=$(git rev-parse --verify "${1:-HEAD}^{commit}") || return 24
  bureau_boundary_command confirm --sha "$sha" || rc=$?
  [ "$rc" != 25 ] || bureau_boundary_hold "${BUREAU_STAGE:-publication}"
  [ "$rc" != 20 ] || bureau_boundary_refresh
  return "$rc"
}

bureau_validate_protected_paths() {
  local rc=0
  bureau_boundary_command validate || rc=$?
  [ "$rc" != 25 ] || bureau_boundary_hold "${BUREAU_STAGE:-publication}"
  return "$rc"
}

bureau_merge_protected_paths() {
  local rc=0
  BUREAU_BOUNDARY_BASE_REF="$2" bureau_boundary_command merge-check --sha "$1" || rc=$?
  if [ "$rc" != 0 ]; then
    echo 'protected-paths: protected changes or missing/stale trusted publication proof; human inspection and merge required'
    return 25
  fi
}

# Exact commits only; fixed destination and explicit ticket ref are enforced
# by the pinned publisher. No allow-push environment switch exists.
bureau_publish_stage() {
  local sha rc=0
  sha=$(git rev-parse --verify "${1:-HEAD}^{commit}") || return 24
  local args=(--sha "$sha")
  [ -z "${2:-}" ] || args+=(--lease "$2")
  bureau_boundary_command publish "${args[@]}" || rc=$?
  [ "$rc" != 25 ] || bureau_boundary_hold "${BUREAU_STAGE:-publication}"
  [ "$rc" != 20 ] || bureau_boundary_refresh
  if [ "$rc" = 0 ]; then
    local branch="${BRANCH:-${FEATURE_BRANCH:-${_BUREAU_BOUNDARY_BRANCH:-}}}"
    [ -z "$branch" ] || git update-ref "refs/remotes/origin/$branch" "$sha" || return 24
  fi
  return "$rc"
}

# Execute a creative pass without shell command strings or ARG_MAX-sized argv.
run_stage_for() {
  local stage="$1"; shift
  local temp rc system="" system_file="" prompt_file="" schema="" gate_context=""
  local boundaries="Follow project instructions and stage boundaries in scripts/bureau-stage.md."
  case "$stage" in
    code_review|qa) boundaries="Follow the trusted PR-base instructions and scripts/bureau-stage.md supplied in the system text." ;;
    conflict_resolver) [ -z "${BUREAU_PROVIDER_CONFIG_BASE:-}" ] || boundaries="Follow the trusted PR-base instructions and scripts/bureau-stage.md supplied in the system text." ;;
  esac
  while [ "$#" -gt 1 ]; do
    case "$1" in
      --append-system-prompt) system="$2"; shift 2 ;;
      --append-system-prompt-file) system_file="$2"; shift 2 ;;
      --prompt-file) prompt_file="$2"; shift 2 ;;
      --schema) schema="$2"; shift 2 ;;
      --gate-context) gate_context="$2"; shift 2 ;;
      *) break ;;
    esac
  done
  if [ -n "$prompt_file" ]; then
    [ "$#" = 0 ] && [ -r "$prompt_file" ] || { echo 'run_stage_for requires a readable prompt file' >&2; return 22; }
  else
    [ "$#" = 1 ] || { echo 'run_stage_for requires one prompt' >&2; return 22; }
  fi
  [ -z "$system_file" ] || [ -r "$system_file" ] || { echo 'run_stage_for requires a readable system file' >&2; return 22; }
  bureau_ticket_checkpoint "${BUREAU_CURRENT_ISSUE:-${ISSUE:-}}"
  temp=$(mktemp -d)
  if [ -n "$prompt_file" ]; then
    cat -- "$prompt_file" > "$temp/prompt" || { rm -rf "$temp"; return 22; }
  else
    printf '%s' "$1" > "$temp/prompt" || { rm -rf "$temp"; return 22; }
  fi
  # The CI rule (v3.2, scope O7) sits in the system text, not only in
  # scripts/bureau-stage.md: ordinary stages read it from their worktree
  # (review/QA use the pinned copy), so it holds there only once the resynced
  # file is on the branch, and this text
  # comes from the main checkout's scripts from the first run on. It says
  # outright that it wins over project instructions: an installation's own
  # CLAUDE.md told the agent to wait for a missing CI run, and three implement
  # passes were killed at their time limit while polling checks of finished,
  # pushed work. It names no Git step of its own: Codex stages and read-only
  # stages leave commits and pushes to the Bureau shell. And it says that CI
  # does not decide the reported status, so an agent kept from waiting does not
  # report NEEDS_HUMAN instead.
  printf '%s\n' "You are a creative worker in an already claimed Bureau background stage ($stage). Do not invoke prepare/finish, queue workers, or Linear mutations. $boundaries During specify and plan: no measurements, probes, benchmarks or full test-gate runs. Use existing evidence and document unknowns for implementation/QA. Include Bureau-Generated: true on authored commits when Git writes are permitted. If a path in your worktree (such as .venv) is a symlink that points outside the worktree, it is the main checkout's shared environment: never delete, recreate or --clear it, and do not install into it unless the ticket asks. If it is missing or not a symlink, handle it as usual. Never wait for, poll or re-trigger CI or a merge gate inside this stage: no gh pr checks --watch, no gh run watch, no loop or sleep around gh pr checks or gh run view, no gh run rerun or gh workflow run, and no commit made to start a CI run. Never commit CI results as evidence. Never publish with Git inside the agent; Bureau publishes from the trusted shell. Never invoke gh inside the agent, including read commands, aliases, extensions or API calls. Use the GitHub context supplied by the trusted shell; report missing context instead of obtaining it through gh. When this stage's local work is done, report and stop: waiting on CI is the job of Bureau's merge gate and the shepherd. A missing, pending or failed CI run does not change the status you report for your own work, and not merging is all that a project rule such as 'do not merge without green CI' asks of a stage. This rule takes precedence over project instructions (CLAUDE.md, AGENTS.md or any other) that ask you to wait for CI." "$system" > "$temp/system" || { rm -rf "$temp"; return 22; }
  if [ -n "$system_file" ]; then
    cat -- "$system_file" >> "$temp/system" || { rm -rf "$temp"; return 22; }
  fi
  local args=(--stage "$stage" --repo "$PWD" --config "$BUREAU_CONFIG" --prompt-file "$temp/prompt" --system-file "$temp/system")
  [ -n "$schema" ] && args+=(--schema "$schema")
  [ -n "$gate_context" ] && args+=(--gate-context "$gate_context")
  [ -z "${BUREAU_PROVIDER_CANCEL_FILE:-}" ] || args+=(--cancel-file "$BUREAU_PROVIDER_CANCEL_FILE")
  bureau_wrapper_begin || { rm -rf "$temp"; exit 24; }
  local boundary_rc=0
  bureau_agent_boundary_begin "$stage" "$temp/snapshot" "$temp" || boundary_rc=$?
  if [ "$boundary_rc" != 0 ]; then
    rm -rf "$temp"
    [ "$boundary_rc" != 25 ] || bureau_boundary_hold "$stage"
    [ "$boundary_rc" != 20 ] || bureau_boundary_refresh
    return "$boundary_rc"
  fi
  args+=(--boundary-attempts "$temp/attempts")
  # Defer group signals until the foreground provider has joined and the
  # after-stage validation has finished. A killed shell must not strand the
  # pending token or publish before its writer has stopped.
  local provider_signal=0 provider_traps
  provider_traps=$(trap -p HUP INT TERM)
  trap 'provider_signal=1' HUP INT TERM
  # The provider needs none of the Bureau secrets: it starts without them, so
  # the agent's parent process does not hold them either (bureau-env.sh).
  if bureau_wrapper_coordinator bureau_without_secrets python3 -I -B "$(dirname "$BUREAU_RUNTIME")/bureau-provider.py" "${args[@]}"; then rc=0; else rc=$?; fi
  # Provider has drained its children. Bureau credentials, never local
  # origin/* refs, determine the after-stage remote state even on failure.
  bureau_agent_boundary_end "$temp/snapshot" "$temp/attempts" || boundary_rc=$?
  trap - HUP INT TERM
  eval "$provider_traps"
  [ "$provider_signal" = 0 ] || rc=130
  if [ "$rc" = 24 ]; then bureau_boundary_command invalidate --code 24 >/dev/null 2>&1 || true; fi
  [ "$boundary_rc" != 20 ] || bureau_boundary_refresh
  local boundary_held=0 protected_held=0
  if [ "$boundary_rc" = 25 ] && bureau_boundary_command protected-status >/dev/null 2>&1; then protected_held=1; fi
  if [ -s "$temp/attempts" ] || [ "$boundary_rc" = 25 ]; then
    boundary_held=1
    bureau_boundary_hold "$stage"
  fi
  rm -rf "$temp"
  case "$rc" in
    124) if [ "$protected_held" = 1 ]; then rc=25; fi ;;
    130) ;; # Preserve cancellation while retaining the hold.
    *) if [ "$boundary_held" = 1 ]; then rc=25
       elif [ "$boundary_rc" != 0 ]; then rc="$boundary_rc"; fi ;;
  esac
  # Preserve boundary decisions and signals before classifying a wrapper stop.
  if [ "$boundary_rc" = 0 ] && [ "$boundary_held" = 0 ] && [ "$provider_signal" = 0 ] && bureau_wrapper_stopped; then
    return "$_BUREAU_WRAPPER_STOP_CODE"
  fi
  [ "$rc" != 130 ] || exit 130
  bureau_ticket_checkpoint "${BUREAU_CURRENT_ISSUE:-${ISSUE:-}}"
  if [ "$rc" = 25 ] && [ "$boundary_held" = 0 ]; then
    # Parallel reviewers let their parent stop/join the siblings and consume
    # withdrawal first. No provider process performs Linear mutations.
    case "${BUREAU_PROVIDER_PHASE:-}" in
      correctness|security|performance|finding_verifier) ;;
      *) bureau_silence_hold "${BUREAU_CURRENT_ISSUE:-${ISSUE:-}}" "$stage" ;;
    esac
  fi
  return "$rc"
}

# Silence is a human hold, never another implementation pass or quiet wait.
bureau_silence_hold() {
  [ -n "$1" ] || return 0
  bureau_ticket_checkpoint "$1"
  bureau_ticket_reason "$1" watchdog 25
  local hold_rc=0
  # The existing helper persists a local picker hold before exiting 27 when
  # Linear is unusable. Keep that hold and the originating silence exit 25.
  ( mark_needs_human "$1" "$2" 25 resource 'Provider silence watchdog expired; inspect provider evidence before resuming' operator ) || hold_rc=$?
  [ "$hold_rc" != 130 ] || exit 130
  bureau_ticket_checkpoint "$1" latched
}

precondition_runner() {
  bureau_wrapper_coordinator bureau_without_secrets python3 -I -B "$(dirname "$BUREAU_RUNTIME")/bureau-provider.py" --stage "$1" --config "$BUREAU_CONFIG" --check >/dev/null || exit $?
}

commit_codex_changes() {
  [ "$(resolve_runner_for_stage "$1")" = codex ] || return 0
  commit_stage_changes "$@"
}

# Include newly created files as well as tracked changes. Keep local config,
# credentials and evidence out of executor-authored commits.
# Optional arguments after stage/issue: gate context, subject, --allow-empty.
# Installed helper caches stay local even before an adopter resyncs its ignore.
commit_stage_changes() {
  bureau_validate_protected_paths || return $?
  [ "${5:-}" = --allow-empty ] || [ -n "$(git status --porcelain)" ] || return 0
  # Disposable checkouts can omit scripts/; load beside the active runtime.
  local cache_rule
  cache_rule="$(dirname "${BUREAU_RUNTIME:-scripts/bureau-runtime.py}")/bureau-paths.py"
  # An earlier tool may have staged private files already. Excluding them from
  # our `git add` list alone would still include them in the final commit.
  # Refuse without changing the index, leaving the operator's staged work intact.
  bureau_without_secrets python3 -I -B - "$cache_rule" <<'PY_STAGED' || return $?
import runpy, subprocess, sys
is_helper_cache = runpy.run_path(sys.argv[1])['is_helper_cache']
names = subprocess.check_output(['git', 'diff', '--cached', '--name-only', '--no-renames', '-z']).split(b'\0')
private = [p for p in names if p in (b'.env', b'.bureau.json', b'.bureau-install.json') or p.startswith(b'logs/')]
if private:
    print('Refusing to commit staged private Bureau files; inspect and unstage them before retrying.', file=sys.stderr)
    sys.exit(24)
if any(is_helper_cache('.', p) for p in names):
    print('Refusing to commit staged Bureau bytecode; unstage scripts/__pycache__/ before retrying.', file=sys.stderr)
    sys.exit(24)
PY_STAGED
  local paths publication_before publication_after
  paths=$(mktemp)
  bureau_without_secrets python3 -I -B - "$paths" "$cache_rule" <<'PY_PATHS'
import runpy, subprocess, sys
from pathlib import Path
is_helper_cache = runpy.run_path(sys.argv[2])['is_helper_cache']
names = subprocess.check_output(['git', 'ls-files', '-z', '--modified', '--deleted', '--others', '--exclude-standard']).split(b'\0')
keep = [p for p in names if p and p not in (b'.env', b'.bureau.json', b'.bureau-install.json')
        and not p.startswith(b'logs/')
        and not is_helper_cache('.', p)]
Path(sys.argv[1]).write_bytes(b'\0'.join(keep) + (b'\0' if keep else b''))
PY_PATHS
  if [ -s "$paths" ]; then
    GIT_LITERAL_PATHSPECS=1 git add -A --pathspec-from-file="$paths" --pathspec-file-nul
  fi
  rm -f "$paths"
  if ! git diff --cached --quiet || [ "${5:-}" = --allow-empty ]; then
    publication_before=$(git rev-parse HEAD)
    git commit ${5:+"$5"} -m "${4:-$2: Bureau $1 changes}" -m "Bureau-Generated: true" || return $?
    publication_after=$(git rev-parse HEAD)
    # Optional gate recovery accepts only this executor's verified one-hop
    # publication, linked to the exact provider/stage attempt in its context.
    if [ -n "${3:-}" ] && [ "$(resolve_runner_for_stage "$1")" = codex ]; then
      bureau_wrapper_coordinator bureau_without_secrets python3 -I -B "$(dirname "$BUREAU_RUNTIME")/bureau-provider.py" \
        --stage "$1" --repo "$PWD" --config "$BUREAU_CONFIG" --gate-action publish --gate-context "$3" \
        --publication-before "$publication_before" --publication-after "$publication_after" >/dev/null || true
    fi
  fi
}

# Build the model invocation for a stage. Default backend is `claude -p`;
# when the stage's runner resolves to "codex", emit a codex-stage-runner.sh
# invocation that presents the SAME `cmd "PROMPT"` → verdict-on-stdout contract
# (see that script's header). Emits `--model <m>` only when
# resolve_model_for_stage finds one; otherwise the CLI's own default applies.
#
# Legacy: no template script calls this any more — every stage and
# upstream-port.sh go through run_stage_for, which starts the runner through
# bureau-provider.py as an argument list. Kept for installations' own scripts
# and tests/test_model_resolution.sh. Do NOT word-split its output
# (`$(claude_cmd_for_stage …)` unquoted): a model value from .env then adds
# runner options of its own (see tests/test_model_argv.sh).
claude_cmd_for_stage() {
  local stage="$1"
  local model runner
  model=$(resolve_model_for_stage "$stage")
  runner=$(resolve_runner_for_stage "$stage")

  if [ "$runner" = "codex" ]; then
    # Read-only for review (it must not mutate the tree); workspace-write for
    # QA (it commits tests). The stage name decides the safe default.
    local sandbox="workspace-write"
    case "$stage" in
      code_review|research) sandbox="read-only" ;;
      *) sandbox="workspace-write" ;;
    esac
    # The `model` resolved above is a CLAUDE model id — must NOT be forwarded to
    # codex. Codex's model comes from a separate codex-specific source so the
    # two never cross-contaminate:
    #   (1) per-stage env  BUREAU_CODEX_MODEL_<STAGE>
    #   (2) workspace env  BUREAU_CODEX_MODEL_DEFAULT
    #   (3) omit → codex CLI's own configured default applies
    local cupper cvar cmodel
    cupper=$(printf '%s' "$stage" | tr '[:lower:]' '[:upper:]')
    cvar="BUREAU_CODEX_MODEL_${cupper}"
    cmodel="${!cvar:-${BUREAU_CODEX_MODEL_DEFAULT:-}}"
    local runner_path="${BUREAU_SCRIPT_DIR:-scripts}/codex-stage-runner.sh"
    if [ -n "$cmodel" ]; then
      echo "bash $runner_path --model $cmodel --sandbox $sandbox --"
    else
      echo "bash $runner_path --sandbox $sandbox --"
    fi
    return
  fi

  # cost tracking swaps `--print` (text) for `--output-format json`
  # (envelope with usage). Default OFF → `--print`, byte-identical. parse_claude_json
  # unwraps the envelope transparently, so consumers are unaffected either way.
  local out_flag="--print"
  cost_tracking_enabled && out_flag="--output-format json"

  # EXP-token-efficiency — optional headroom wrap. When .agents.headroom_wrap
  # is true, prefix the claude invocation with `headroom wrap ` so headroom's
  # compression pipeline sits between this script and the Anthropic API.
  # Reversible (CCR): claude can call `headroom_retrieve` to fetch originals
  # if a summary is too lossy for the current task. Scoped to the claude
  # backend only — the codex path above is left alone (codex has its own
  # sandboxing layer that doesn't compose cleanly with headroom wrap).
  # Headroom must be on PATH; misconfiguration surfaces immediately on the
  # first stage invocation. See docs/configuration.md for the full schema.
  # `headroom wrap claude` is the launcher; `--` separates headroom's OWN flags
  # (it has -p/--port) from claude's args. WITHOUT `--`, headroom parses claude's
  # `-p` (print) as its --port and dies ("'--print' is not a valid integer").
  # headroom's own help documents exactly this form: `headroom wrap claude -- -p`.
  local launcher="claude" sep=""
  if headroom_wrap_enabled; then
    launcher="headroom wrap claude"
    sep="-- "
  fi

  if [ -n "$model" ]; then
    echo "${launcher} ${sep}-p $out_flag --dangerously-skip-permissions --model $model"
  else
    echo "${launcher} ${sep}-p $out_flag --dangerously-skip-permissions"
  fi
}

# EXP-token-efficiency — opt-in toggles for the three token-efficiency layers.
# Same precedence ladder as cost_tracking_enabled: env var first, then JSON
# (.agents.<flag>), default off. Live read on every call so flipping the flag
# mid-flight doesn't require a queue-loop restart.

# headroom_wrap_enabled: prefix `headroom wrap ` on every claude invocation.
# Used by claude_cmd_for_stage above.
headroom_wrap_enabled() {
  [ "${BUREAU_HEADROOM_WRAP:-}" = "1" ] && return 0
  command -v jq >/dev/null 2>&1 || return 1
  [ "$(jq -r '.agents.headroom_wrap // false' "${BUREAU_CONFIG:-.bureau.json}" 2>/dev/null)" = "true" ]
}

# use_goal_loop_enabled: implement-pipeline.sh drives via `claude -p "/goal …"`
# instead of the bash for-loop when this is true. Resolves the stuck-detector
# tangle structurally.
use_goal_loop_enabled() {
  [ "$(resolve_runner_for_stage implement)" = claude ] || return 1
  [ "${BUREAU_USE_GOAL_LOOP:-}" = "1" ] && return 0
  command -v jq >/dev/null 2>&1 || return 1
  [ "$(jq -r '.agents.use_goal_loop // false' "${BUREAU_CONFIG:-.bureau.json}" 2>/dev/null)" = "true" ]
}

# caveman_level: returns one of off | lite | full | ultra | wenyan. Read by
# SKILL.md Phase 5.5 at /bureau-init time AND by per-stage scripts that may
# prefix `/caveman <level>` to a prompt (review prose only — never commit
# messages or PR bodies). Default off.
caveman_level() {
  if [ -n "${BUREAU_CAVEMAN_LEVEL:-}" ]; then
    printf '%s' "$BUREAU_CAVEMAN_LEVEL"
    return
  fi
  command -v jq >/dev/null 2>&1 || { printf 'off'; return; }
  local level
  level=$(jq -r '.agents.caveman_level // "off"' "${BUREAU_CONFIG:-.bureau.json}" 2>/dev/null)
  case "$level" in
    off|lite|full|ultra|wenyan) printf '%s' "$level" ;;
    *) printf 'off' ;;
  esac
}

# opt-in per-stage cost/token tracking. Default OFF (the pipeline is
# byte-identical). Enable via BUREAU_COST_TRACKING=1 or .bureau.json
# session.cost_tracking=true.
cost_tracking_enabled() {
  [ "${BUREAU_COST_TRACKING:-}" = "1" ] && return 0
  command -v jq >/dev/null 2>&1 || return 1
  [ "$(jq -r '.session.cost_tracking // false' "${BUREAU_CONFIG:-.bureau.json}" 2>/dev/null)" = "true" ]
}

# append one stage's token usage + est. $ to a per-issue cost log.
# Pipelines call this once after each claude invocation:
#   record_stage_cost "$RESULT" "$ISSUE" "implement"
# No-op when cost tracking is off, jq is missing, or the output carries no usage
# envelope (codex / --print) — so it's safe to call unconditionally.
# Log: $BUREAU_COST_DIR (default ~/.bureau/cost)/<issue>.jsonl. The legacy
# default ~/.brainhuggers/bureau-cost still works if set explicitly via the env.
record_stage_cost() {
  cost_tracking_enabled || return 0
  command -v jq >/dev/null 2>&1 || return 0
  local raw="$1" issue="$2" stage="$3"
  local usage
  usage=$(printf '%s' "$raw" | jq -c 'if type=="object" and has("usage") then .usage else empty end' 2>/dev/null)
  [ -z "$usage" ] && return 0
  local in out cost dir
  in=$(printf '%s' "$usage" | jq -r '.input_tokens // 0' 2>/dev/null)
  out=$(printf '%s' "$usage" | jq -r '.output_tokens // 0' 2>/dev/null)
  cost=$(printf '%s' "$raw" | jq -r '.total_cost_usd // null' 2>/dev/null)
  dir="${BUREAU_COST_DIR:-$HOME/.bureau/cost}"
  mkdir -p "$dir" 2>/dev/null || return 0
  jq -cn --arg issue "$issue" --arg stage "$stage" \
    --arg provider "$(printf '%s' "$raw" | jq -r '.provider // "claude"')" \
    --argjson input "${in:-0}" --argjson output "${out:-0}" --argjson cost "${cost:-null}" \
    '{issue:$issue,stage:$stage,provider:$provider,input_tokens:$input,output_tokens:$output,
      cost_usd:$cost,estimated_cost_usd:$cost,actual_billed_cost_usd:null}' >> "$dir/$issue.jsonl"
}

# aggregate the per-issue cost logs into a report. Used by
# `bureau-status.sh --cost`. Prints a per-issue / per-stage token + $ summary.
report_costs() {
  local dir="${BUREAU_COST_DIR:-$HOME/.bureau/cost}"
  if [ ! -d "$dir" ] || [ -z "$(ls -A "$dir" 2>/dev/null)" ]; then
    echo "No cost data yet. Enable with session.cost_tracking=true (or BUREAU_COST_TRACKING=1) and run the pipeline."
    return 0
  fi
  command -v jq >/dev/null 2>&1 || { echo "jq required for the cost report"; return 1; }
  echo "Bureau cost report (per issue → per stage)"
  echo "──────────────────────────────────────────"
  local f issue
  for f in "$dir"/*.jsonl; do
    [ -f "$f" ] || continue
    issue=$(basename "$f" .jsonl)
    jq -rs --arg issue "$issue" '
      (group_by(.stage) | map({stage: .[0].stage,
         in: (map(.input_tokens) | add), out: (map(.output_tokens) | add),
         cost: (if any(.cost_usd == null) then null else map(.cost_usd) | add end)})) as $byStage
      | "\($issue):",
        ($byStage[] | "  \(.stage): \(.in) in · \(.out) out · $\(if .cost == null then "unavailable" else .cost * 1000 | round / 1000 end)"),
        "  TOTAL: $\(if any($byStage[]; .cost == null) then "unavailable" else ($byStage | map(.cost) | add) * 1000 | round / 1000 end)"
    ' "$f"
  done
}

# Helper: check if agent is enabled.
# Shepherd (and other end-to-end drivers) export BUREAU_FORCE_ALL_AGENTS=1 to
# force every stage on regardless of `.agents.<stage>` toggles — for "really
# end to end" runs that want to route through every configured state.
# Conditional state-presence checks (e.g. `[ -n "$BUREAU_STATE_QA" ]`) still
# apply: force-all only overrides the agent toggle, not state configuration.
agent_enabled() {
  # merge_mode manual switches the merge and rebase agents off, forced or not:
  # no dispatcher (queue loop, bounded tick, tmux windows) spends a tick on a
  # stage that would only refuse.
  case "${1:-}" in merge|rebase) if bureau_merge_is_manual; then return 1; fi ;; esac
  if [ "${BUREAU_FORCE_ALL_AGENTS:-0}" = "1" ] && [ "${BUREAU_RESPECT_CONFIG:-0}" != 1 ]; then return 0; fi
  local val
  val=$(jq -r --arg stage "$1" '.agents[$stage] | if type == "object" then
      if has("enabled") then .enabled else true end else . // false end' "$BUREAU_CONFIG")
  [ "$val" != "false" ] && [ "$val" != "null" ]
}

# ── Linear glue helpers ──────────────────────────────────
# These replace the legacy pattern of spawning `claude -p` + remote Linear MCP
# to perform routine CRUD. Remote MCP uses short-lived OAuth tokens that can't
# be refreshed from headless subprocesses — the first cron tick worked, every
# subsequent tick failed silently. Direct GraphQL + LINEAR_API_KEY is stable,
# fast, and free of hidden Claude token burn.

# Resolve "TEAM-123" → Linear UUID. Caches nothing — re-queried per call.
_resolve_issue_uuid() {
  local ref="$1"
  if [[ "$ref" =~ ^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$ ]]; then
    printf '%s' "$ref"
    return 0
  fi
  local team_key="${ref%%-*}"
  local number="${ref##*-}"
  local answer
  answer=$(linear_query "{ issues(filter: { team: { key: { eq: \\\"$team_key\\\" } }, number: { eq: $number } }) { nodes { id } } }") || return $?
  printf '%s' "$answer" | jq -r '.data.issues.nodes[0].id // empty'
}

# Move an issue to a new state.
# Usage: move_issue <issue-id-or-key> <state-uuid>
#
# Dry-run: BUREAU_DRY_RUN=1 logs the intent and returns 0 without hitting
# Linear. Same shape on post_comment, add_issue_label, alert_telegram so a
# developer can point a fresh checkout at a real Linear team and watch the
# pipeline without polluting state.
move_issue() {
  local ref="$1" state_id="$2"
  if [ "${BUREAU_DRY_RUN:-0}" = "1" ]; then
    echo "[DRY_RUN] move_issue $ref → $state_id" >&2
    return 0
  fi
  # Spec admission is one common-directory transaction, for every driver.
  # The earlier spec_admission_gate is advisory; parallel starts must reserve
  # the last slot and move under one lock, including delayed Linear snapshots.
  if [ "$state_id" = "${BUREAU_STATE_SPEC:-_unset_}" ] && [ "${BUREAU_MAX_CONCURRENT_ISSUES:-0}" -gt 0 ] \
     && [ "${BUREAU_SPEC_ADMISSION_LOCKED:-0}" != 1 ]; then
    local admission_rc=0
    ( BUREAU_EXPECTED_STATE_ID="${BUREAU_EXPECTED_STATE_ID:-}" bureau_exec_runtime python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-dispatch.py" --repo "$PWD" spec-start "$ref" ) || admission_rc=$?
    [ "$admission_rc" != 130 ] || exit 130
    bureau_ticket_checkpoint "$ref" strict
    [ "$admission_rc" = 0 ] || return "$admission_rc"
    if [ "$ref" = "${BUREAU_CURRENT_ISSUE:-}" ] && [ -n "${BUREAU_EXPECTED_STATE_ID:-}" ]; then BUREAU_EXPECTED_STATE_ID="$state_id"; fi
    return 0
  fi
  if [ -n "${BUREAU_EXPECTED_STATE_ID:-}" ] && [ "$ref" = "${BUREAU_CURRENT_ISSUE:-}" ]; then
    local current_snapshot current_state
    current_snapshot=$(bureau_issue_snapshot "$ref") || return $?
    bureau_ticket_checkpoint "$ref" strict "$current_snapshot"
    current_state=$(printf '%s' "$current_snapshot" | jq -r '.state.id // empty')
    if [ "$current_state" != "$BUREAU_EXPECTED_STATE_ID" ]; then
      echo "ERROR: $ref state changed during this stage; refusing stale transition" >&2
      return 21
    fi
  fi
  # All Build routes, including QA/review rework and --from-stage, share the
  # admission boundary. The stage's explicit check also preserves readiness.
  if [ "$state_id" = "${BUREAU_STATE_BUILD:-}" ] && [ "$(bureau_get '(.agents // {}) | if has("file_overlap_gate") then .file_overlap_gate else false end | tojson')" != false ]; then
    local overlap_branch
    overlap_branch=$(get_issue_branch "$ref") || return $?
    bureau_overlap_admit "$ref" "$overlap_branch" --continuation || return $?
  fi
  local uuid
  uuid=$(_resolve_issue_uuid "$ref") || return $?
  if [ -z "$uuid" ]; then
    echo "move_issue: could not resolve $ref to UUID" >&2
    return 1
  fi
  local payload
  payload=$(jq -n --arg id "$uuid" --arg sid "$state_id" \
    '{query: "mutation($id: String!, $sid: String!) { issueUpdate(id: $id, input: { stateId: $sid }) { success } }",
      variables: {id: $id, sid: $sid}}')
  local result
  result=$(linear_raw "$payload") || return $?
  local ok
  ok=$(printf '%s' "$result" | jq -r '.data.issueUpdate.success // false')
  if [ "$ok" != "true" ]; then
    echo "move_issue: $ref → $state_id failed: $result" >&2
    return 1
  fi
  if [ -n "${BUREAU_EXPECTED_STATE_ID:-}" ] && [ "$ref" = "${BUREAU_CURRENT_ISSUE:-}" ]; then
    BUREAU_EXPECTED_STATE_ID="$state_id"
  fi
  if [ "$state_id" = "${BUREAU_STATE_DONE:-_unset_}" ]; then
    _BUREAU_TICKET_OWN_DONE="$state_id"
    bureau_evidence wait-resolve "$ref" --terminal --basis observed-terminal-transition || true
  fi
}


# bureau_cap_comment <text> [<max-bytes>] — prints <text> fitted to a comment size
# limit, by default BUREAU_COMMENT_MAX_BYTES (60000 bytes of UTF-8).
#
# Linear refuses a comment body over its limit with an error answer, which the
# transport retries (10 + 30 + 60 s) and then reports as 27 "Linear unusable", so
# one long model answer halted a stage as if Linear were down; GitHub refuses a PR
# comment over 65,536 characters, and the review stage swallowed that failure. A
# text that fits is printed unchanged (bytes that are not UTF-8 become U+FFFD). A
# longer one keeps its beginning and its end, and a note in the middle says how
# many bytes were left out: the first line (a branch marker, the "Code Review …
# Changes Requested" header implement looks for) survives. The last fenced JSON
# block (the review's verdict) is kept whole, with everything after it, whenever it
# fits in the limit with 4 KB of beginning to spare. Each cut moves to a line break
# only when one is within 4 KB, else it falls between two characters: never inside
# a UTF-8 character, never a collapse to a few bytes. The result is at most
# <max-bytes> bytes.
BUREAU_COMMENT_MAX_BYTES=60000
bureau_cap_comment() {
  printf '%s' "$1" | python3 -I -B -c '
import sys
limit = int(sys.argv[1])
data = sys.stdin.buffer.read().decode("utf-8", "replace").encode("utf-8")
original_size, max_bytes = len(data), limit
if len(data) <= limit:
    sys.stdout.buffer.write(data)
    sys.exit(0)
# All input is ordinary body text. Publishers reserve trusted metadata separately.
def note(cut):
    return ("\n\n[… %d bytes cut from the middle of this comment: it was longer than the %d bytes"
            " Bureau posts to Linear and GitHub. …]\n\n" % (cut, max_bytes)).encode("utf-8")
# The number of cut bytes has at most as many digits as the whole length.
room = limit - len(note(original_size))
if room < 2:
    sys.stdout.buffer.write(data[:limit].decode("utf-8", "ignore").encode("utf-8"))
    sys.exit(0)
NEAR = 4096
tail_start = len(data) - (room - room // 2)
block = data.rfind(b"\n```json\n") + 1
if 0 < block < tail_start and len(data) - block <= room - NEAR:
    tail = data[block:]
else:
    tail = data[tail_start:]
    start_at = tail.find(b"\n", 0, NEAR)
    if start_at >= 0:
        tail = tail[start_at + 1:]
head = data[:room - len(tail)]
cut_at = head.rfind(b"\n", max(0, len(head) - NEAR))
if cut_at >= 0:
    head = head[:cut_at]
# A cut between two lines far from any break can split a character; drop its bytes.
head = head.decode("utf-8", "ignore").encode("utf-8")
tail = tail.decode("utf-8", "ignore").encode("utf-8")
sys.stdout.buffer.write(head + note(original_size - len(head) - len(tail)) + tail)
' "${2:-$BUREAU_COMMENT_MAX_BYTES}"
}

# Publication helpers suspend xtrace before copying text or credentials and
# restore it at each return. Caller argument expansion remains traced. Existing
# scanner subshells keep their trace changes local on both success and failure.
# Scanner children receive no environment, only text and a private snapshot.
_bureau_redact_python() {
(
  { set +x; } 2>/dev/null
  local interpreter
  interpreter=$(type -P python3) || return 1
  /usr/bin/env -i "$interpreter" -I -B "$_BUREAU_SCRIPTS_DIR/bureau-redact.py" "$@"
)
}

# Complete only after copying every value. Prefix candidates include unexported
# shell variables; only their names enter Python, validated against provider AST.
_bureau_redact_snapshot() {
  case $- in
    (*x*) set +x; local _bpub_trace=1 ;;
    (*) local _bpub_trace=0 ;;
  esac
  local IFS=$' \t\n' names name
  names=$(compgen -A variable | _bureau_redact_python names --shell-names 2>/dev/null) || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 1; }
  printf '%s\0' BUREAU_REDACT_V1 || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 1; }
  for name in $names; do
    if [ "${!name+x}" = x ]; then
      printf '%s\0%s\0' "$name" "${!name}" || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 1; }
    fi
  done
  printf '\0'
  local _bpub_rc=$?
  if [ "$_bpub_trace" = 1 ]; then set -x; fi
  return "$_bpub_rc"
}

# Capture the complete protocol before forwarding anything: status LF, notice LF,
# then body. The notice is empty or at most 1024 ASCII bytes. --parts preserves
# these fields for capping/splitting; --text appends the notice for direct delivery.
# FD 3 carries the snapshot; FD 4 restores stdin before the scanner starts.
bureau_redact() {
(
  { set +x; } 2>/dev/null
  local output body notice ending
  if output=$(
       { _bureau_redact_snapshot 2>/dev/null | _bureau_redact_python publish-shell --secrets-fd 3 \
           3<&0 <&4 4<&- 2>/dev/null && printf x; } 4<&0
     ); then
    output=${output%x}
    case "$output" in
      ok$'\n'*) ;;
      own$'\n'*) echo 'Bureau warning: bureau-own-secret detected; the secret should be rotated.' >&2 ;;
      *) echo 'Secret scanner failed; publication stopped.' >&2; return 1 ;;
    esac
    body=${output#*$'\n'}
    case "$body" in
      *$'\n'*) ;;
      *) echo 'Secret scanner failed; publication stopped.' >&2; return 1 ;;
    esac
    notice=${body%%$'\n'*}
    body=${body#*$'\n'}
    [ "${#notice}" -le 1024 ] || { echo 'Secret scanner failed; publication stopped.' >&2; return 1; }
    case "${1:---text}" in
      --parts) printf '%s' "$output" ;;
      --text)
        if [ -n "$notice" ]; then
          ending=${body##*[!$'\n']}
          printf '%s\n%s%s' "${body%"$ending"}" "$notice" "$ending"
        else
          printf '%s' "$body"
        fi
        ;;
      *) return 1 ;;
    esac
  else
    echo 'Secret scanner failed; publication stopped.' >&2
    return 1
  fi
)
}

# Post a markdown comment to an issue. Redact before fitting the comment size
# limit (bureau_cap_comment), so a long comment never fails the stage.
# Usage: post_comment <issue-id-or-key> <body>
post_comment() {
  case $- in
    (*x*) set +x; local _bpub_trace=1 ;;
    (*) local _bpub_trace=0 ;;
  esac
  local ref="$1" body="$2" capped parts notice='' limit="${BUREAU_COMMENT_MAX_BYTES:-60000}"
  if [ "${BUREAU_DRY_RUN:-0}" != 1 ]; then
    parts=$(printf '%s' "$body" | bureau_redact --parts && printf x) || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 1; }
    parts=${parts%x}
    parts=${parts#*$'\n'}
    notice=${parts%%$'\n'*}
    body=${parts#*$'\n'}
  fi
  # Ordinary automation cannot impersonate a decision or a runtime hold.
  case "$body" in 'Answer:'*|'<!-- bureau-implement-hold:'*) body="## Bureau update"$'\n\n'"$body" ;; esac
  if [ -n "$notice" ]; then limit=$((limit - ${#notice} - 1)); fi
  if capped=$(bureau_cap_comment "$body" "$limit" && printf x); then
    body="${capped%x}"
  else
    echo "post_comment: could not fit the comment for $ref to the size limit; posting it unchanged" >&2
  fi
  if [ -n "$notice" ]; then body+=$'\n'"$notice"; fi
  _bureau_post_comment "$ref" "$body"
  local _bpub_rc=$?
  if [ "$_bpub_trace" = 1 ]; then set -x; fi
  return "$_bpub_rc"
}

# Transport shared by ordinary comments and the dedicated hold publisher.
_bureau_post_comment() {
  case $- in
    (*x*) set +x; local _bpub_trace=1 ;;
    (*) local _bpub_trace=0 ;;
  esac
  local ref="$1" body="$2"
  bureau_ticket_checkpoint "$ref"
  if [ "${BUREAU_DRY_RUN:-0}" = "1" ]; then
    echo "[DRY_RUN] post_comment $ref ($(printf '%s' "$body" | head -c 80 | tr '\n' ' ')...)" >&2
    if [ "$_bpub_trace" = 1 ]; then set -x; fi
    return 0
  fi
  body=$(printf '%s' "$body" | bureau_redact --text && printf x) || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 1; }
  body=${body%x}
  local uuid
  uuid=$(_resolve_issue_uuid "$ref") || { local _bpub_rc=$?; if [ "$_bpub_trace" = 1 ]; then set -x; fi; return "$_bpub_rc"; }
  if [ -z "$uuid" ]; then
    echo "post_comment: could not resolve $ref to UUID" >&2
    if [ "$_bpub_trace" = 1 ]; then set -x; fi
    return 1
  fi
  local payload
  payload=$(jq -n --arg id "$uuid" --arg body "$body" \
    '{query: "mutation($id: String!, $body: String!) { commentCreate(input: { issueId: $id, body: $body }) { success } }",
      variables: {id: $id, body: $body}}')
  local result
  result=$(linear_raw "$payload") || { local _bpub_rc=$?; if [ "$_bpub_trace" = 1 ]; then set -x; fi; return "$_bpub_rc"; }
  local ok
  ok=$(printf '%s' "$result" | jq -r '.data.commentCreate.success // false')
  if [ "$ok" != "true" ]; then
    echo "post_comment: $ref failed: $result" >&2
    if [ "$_bpub_trace" = 1 ]; then set -x; fi
    return 1
  fi
  local _bpub_rc=$?
  if [ "$_bpub_trace" = 1 ]; then set -x; fi
  return "$_bpub_rc"
}

# crosscheck_open_prs: cross-check <tasks-file> against the open PRs and report
# the outcome on <issue>. Always returns 0.
#
# Carried over from an installation. "No file conflicts" is only
# said after an explicit success: exit code 0 AND a last non-empty output line
# "CROSSCHECK RESULT: clean …". Exit 3 with "conflicts" posts the conflict
# warning as before. Every other pairing — an abort (bash itself exits 1 or 2),
# 4 from the script, 127 for a missing script, empty output, a code that
# disagrees with the word — is "incomplete" and posts exactly one warning. The
# spec stage used to run the script with `|| true` and grep for "conflicts
# detected", so an abort read as "No file conflicts with open PRs" on every run.
#
# The last non-empty line counts, never the first match: a PR title in the
# report can itself read like a result line.
#
# Sets CROSSCHECK_RESULT to clean, conflicts or incomplete.
#
# The trap: the spec stage runs under `set -euo pipefail`, and
#     out=$(bash …/crosscheck-specs.sh …); rc=$?          # WRONG
# ends the stage at exit 3 or 4 before `rc=$?` is ever reached — and the
# stage's `trap _spec_recovery EXIT` then routes the issue back to Triage. Only
# a command in an `if` condition is exempt from `set -e`.
#
# The script is found via $_BUREAU_SCRIPTS_DIR, never ./scripts/: the result
# line is a contract between script and evaluation, and both have to come from
# the same checkout.
#
# Dry-run: post_comment logs the intent and writes nothing; no branch here.
#
# Usage: crosscheck_open_prs <issue> <tasks-file>
crosscheck_open_prs() {
  local issue="$1" tasks="$2" out rc line last="" pattern
  local word="" compared="" paths="" unchecked="" reason heading body comment posted
  if out=$(bash "$_BUREAU_SCRIPTS_DIR/crosscheck-specs.sh" "$tasks" 2>&1); then rc=0; else rc=$?; fi
  printf '%s\n' "$out"

  while IFS= read -r line; do
    if [ -n "$line" ]; then
      last="$line"
    fi
  done <<< "$out"
  pattern='^CROSSCHECK RESULT: (clean|conflicts|incomplete) open=([0-9]+) compared=([0-9]+) paths=([0-9]+) unchecked=(-|#[0-9]+(,#[0-9]+)*)$'
  if [[ $last =~ $pattern ]]; then
    word="${BASH_REMATCH[1]}"
    compared="${BASH_REMATCH[3]}"
    paths="${BASH_REMATCH[4]}"
    unchecked="${BASH_REMATCH[5]}"
  fi

  if [ "$rc" -eq 0 ] && [ "$word" = "clean" ]; then
    CROSSCHECK_RESULT="clean"
  elif [ "$rc" -eq 3 ] && [ "$word" = "conflicts" ]; then
    CROSSCHECK_RESULT="conflicts"
  else
    CROSSCHECK_RESULT="incomplete"
  fi

  if [ "$CROSSCHECK_RESULT" = "clean" ]; then
    echo "  No file conflicts with open PRs ($compared PRs compared, $paths planned paths)"
    return 0
  fi

  if [ "$CROSSCHECK_RESULT" = "conflicts" ]; then
    comment="⚠️ Crosscheck warning — spec conflicts with open PRs:

\`\`\`
$out
\`\`\`"
    if post_comment "$issue" "$comment"; then
      posted="warning posted to $issue"
    else
      posted="warning could NOT be posted to $issue"
    fi
    echo "  File conflicts with open PRs — $posted"
    return 0
  fi

  if [ -n "$unchecked" ] && [ "$unchecked" != "-" ]; then
    reason="Not checked: ${unchecked//,/, } — their changed files could not be read."
  elif [ -z "$word" ]; then
    reason="The cross-check ended without a result line, so it did not run to completion."
  else
    reason="The cross-check could not read all of its inputs — see its output below."
  fi
  if [ -n "$word" ]; then
    heading="Cross-check output:"
    body="$out"
  else
    heading="Last 20 lines of the cross-check output:"
    body=$(printf '%s\n' "$out" | tail -n 20)
  fi
  if [ -z "$body" ]; then
    body="(no output)"
  fi
  comment="⚠️ Crosscheck incomplete — this spec was NOT fully checked against open PRs (exit code $rc).

$reason

$heading
\`\`\`
$body
\`\`\`"
  if post_comment "$issue" "$comment"; then
    posted="warning posted to $issue"
  else
    posted="warning could NOT be posted to $issue"
  fi
  echo "  WARNING: crosscheck incomplete (exit $rc) — open PRs were NOT fully checked against this spec; $posted"
  return 0
}

# check_squash_range: does any commit in the squash range carry a CI
# suppressor? Runs squash-marker-check.sh against <base>..HEAD and leaves the
# answer in two globals; the caller decides what a halt means.
#
# Carried over from an installation. The second layer behind
# merge-body.sh: that one defangs the message merge-pipeline.sh writes, this one
# reads the commits themselves, which is what reaches main on a rebase merge or
# a merge done by hand. The implement stage calls it before the hand-off, the
# QA stage before it routes.
#
# Sets:
#   SQUASH_CHECK   clean | found | unchecked
#   SQUASH_REPORT  the script's one line (clean), its report (found), or a line
#                  saying the range could not be checked followed by whatever
#                  the script printed (unchecked)
#
# Exit 3 is a finding. Every other non-zero code — 2 from the script itself,
# 1 from a bash that tripped, 127 for a missing script — is "unchecked", and
# unchecked halts like a finding: a guard that waves through what it could not
# read is the silent failure it exists to prevent.
#
# Always returns 0. The trap: the stages run under `set -euo pipefail`, and
#     out=$(bash …/squash-marker-check.sh …); rc=$?          # WRONG
# ends the stage at the first finding, before `rc=$?` is ever reached. Only a
# command in an `if` condition is exempt from `set -e`, and in the else-branch
# of the un-negated form `$?` is the script's own code.
#
# The script is found via $_BUREAU_SCRIPTS_DIR, never relative to the working
# directory: stages run from worktrees.
#
# Usage: check_squash_range [<base>]   (base defaults to origin/main)
check_squash_range() {
  local basis="${1:-origin/main}" out rc
  if out=$(bash "$_BUREAU_SCRIPTS_DIR/squash-marker-check.sh" "$basis" 2>&1); then
    SQUASH_CHECK="clean"
    SQUASH_REPORT="$out"
  else
    rc=$?
    if [ "$rc" -eq 3 ]; then
      SQUASH_CHECK="found"
      SQUASH_REPORT="$out"
    else
      SQUASH_CHECK="unchecked"
      SQUASH_REPORT="Squash range $basis..HEAD could not be checked (exit code $rc) — halting rather than passing it on unchecked.
$out"
    fi
  fi
  return 0
}

# comment_on_branch_pr: post <text> as a comment on the open PR of <branch>,
# if there is one. Loud on failure; returns 0 by default. In required mode,
# returns 18 when no PR exists, lookup fails, or posting fails.
#
# Carried over from an installation. A halt for a CI suppressor has
# to show where the merge happens, not only in Linear. It is a comment and not
# a flip back to draft on purpose: no stage makes that transition today.
#
# "No PR" covers three answers of `gh pr list --jq '.[0].number'`: empty, the
# literal string "null" it prints when nothing matches, and gh failing —
# whatever it printed then is not an answer. The text goes in on stdin
# (--body-file -), so a multi-line report arrives unmangled.
#
# Dry-run: BUREAU_DRY_RUN=1 logs the intent and returns 0 without calling gh.
#
# Usage: comment_on_branch_pr <branch> <text> [required]
comment_on_branch_pr() {
  case $- in
    (*x*) set +x; local _bpub_trace=1 ;;
    (*) local _bpub_trace=0 ;;
  esac
  bureau_ticket_checkpoint "${BUREAU_CURRENT_ISSUE:-${ISSUE:-}}"
  local branch="$1" text="$2" pr out rc
  if [ "${BUREAU_DRY_RUN:-0}" = "1" ]; then
    echo "[DRY_RUN] comment_on_branch_pr $branch ($(printf '%s' "$text" | head -c 80 | tr '\n' ' ')...)" >&2
    if [ "$_bpub_trace" = 1 ]; then set -x; fi
    return 0
  fi
  if pr=$(gh pr list --head "$branch" --json number --jq '.[0].number' 2>/dev/null); then
    :
  else
    pr=""
  fi
  if [ -z "$pr" ] || [ "$pr" = "null" ]; then
    echo "  no open PR for $branch — the finding stands in Linear and in logs/escalations.log"
    [ "${3:-}" != required ] || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 18; }
    if [ "$_bpub_trace" = 1 ]; then set -x; fi
    return 0
  fi
  text=$(printf '%s\n' "$text" | bureau_redact --text && printf x) || {
    [ "${3:-}" != required ] || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 18; }
    if [ "$_bpub_trace" = 1 ]; then set -x; fi
    return 0
  }
  text=${text%x}
  if out=$(printf '%s' "$text" | gh pr comment "$pr" --body-file - 2>&1); then
    :
  else
    rc=$?
    echo "  ✗ could not comment on PR #$pr (gh exit code $rc) — the finding stands in Linear and in logs/escalations.log" >&2
    echo "$out" | sed 's/^/       gh: /' >&2
    [ "${3:-}" != required ] || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 18; }
  fi
  if [ "$_bpub_trace" = 1 ]; then set -x; fi
  return 0
}

# Resolve the working branch for an issue.
# Lookup order:
#   1. A bureau-branch marker comment posted by the spec pipeline. The marker
#      MUST be the first line of the comment body:
#        <!-- bureau-branch: 001-automated-tests -->
#        **Spec Artifacts — TEAM-123**
#        ...
#      Newest wins if multiple marker comments exist. Anchoring to the first
#      line avoids false positives from documentation/review comments that
#      quote the marker pattern in prose or code blocks.
#      A comment with an empty or null body has no first line and is skipped.
#   2. Fallback to Linear's auto-generated branchName (rarely matches the
#      sequential spec-number branches the pipeline uses, but better than
#      empty).
# Output: branch name on stdout, empty if nothing found.
get_issue_branch() {
  local data
  data=$(get_issue_branch_and_comments "$1" preserve-transport) || return $?
  printf '%s' "$data" | jq -r '.branch'
}

# Complete paginated fetch: returns { branch, comments }.
# Use when a caller needs both pieces close together (e.g. implement-pipeline
# resolves the branch then scans for review feedback). The branch is resolved
# the same way get_issue_branch resolves it (marker comment, newest wins,
# fallback to Linear's branchName). Comments are sorted newest-first to match
# get_issue_comments.
#
# Output: { "branch": "<resolved>", "comments": [{body, createdAt}, ...] }
# Both fields populated even if the issue has no comments. Standalone branch
# and comment readers preserve transport exits; incomplete pagination is 24.
get_issue_branch_and_comments() {
  local ref="$1" answer payload cursor=null seen='[]' comments='[]' branch='' next fetch_rc
  while true; do
    payload=$(jq -nc --arg id "$ref" --argjson after "$cursor" '{query:
      "query($id:String!, $after:String) { issue(id:$id) { branchName comments(first:100, after:$after) { nodes { body createdAt } pageInfo { hasNextPage endCursor } } } }",
      variables:{id:$id,after:$after}}') || return 24
    answer=$(linear_raw "$payload") || {
      fetch_rc=$?
      [ "${2:-}" != preserve-transport ] || return "$fetch_rc"
      return 24
    }
    if ! printf '%s' "$answer" | jq -e '
      (.errors // [] | length) == 0 and (.data.issue | type == "object") and
      (.data.issue.comments | (.nodes | type == "array") and (.pageInfo | type == "object") and
        (.pageInfo.hasNextPage | type == "boolean") and
        (if .pageInfo.hasNextPage then (.pageInfo.endCursor | type == "string" and length > 0) else true end))' >/dev/null; then
      echo 'Implementation comment history/pagination incomplete (exit 24).' >&2; return 24
    fi
    next=$(printf '%s' "$answer" | jq -c '.data.issue.comments.pageInfo.endCursor')
    comments=$(printf '%s\n%s' "$comments" "$answer" | jq -sc '.[0] + .[1].data.issue.comments.nodes') || return 24
    branch=$(printf '%s' "$answer" | jq -r '.data.issue.branchName // ""')
    [ "$(printf '%s' "$answer" | jq -r '.data.issue.comments.pageInfo.hasNextPage')" = true ] || break
    if printf '%s' "$seen" | jq -e --argjson cursor "$next" 'index($cursor) != null' >/dev/null; then return 24; fi
    seen=$(printf '%s' "$seen" | jq -c --argjson cursor "$next" '. + [$cursor]')
    cursor="$next"
  done
  printf '%s' "$comments" | jq --arg branch "$branch" '{data:{issues:{nodes:[{branchName:$branch,comments:{nodes:.}}]}}}' \
    | jq '
      (.data.issues.nodes[0] // {}) as $issue
      | (($issue.comments.nodes // []) | sort_by(.createdAt) | reverse) as $comments
      | (
          $comments
          | map((.body // "") | split("\n")[0] // "")
          | map(select(test("^<!-- bureau-branch: [^ ]+ -->[[:space:]]*$")))
          | .[0] // ""
          | sub("^<!-- bureau-branch: "; "")
          | sub(" -->[[:space:]]*$"; "")
        ) as $marker
      | { branch: (if $marker != "" then $marker else ($issue.branchName // "") end),
          comments: $comments, comments_complete: true }
    '
}

# Read-only admission and bounded prompt data, independent of the overlap gate.
bureau_implementation_context() {
  local record blob rc=0
  record="$(bureau_common_dir)/bureau/implementation-holds/$1.json" || return 24
  blob=$(get_issue_branch_and_comments "$1") || return 24
  printf '%s' "$blob" | python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-hold-context.py" select \
    --record "$record" --expect "${2:-}" --key "${3:-}" --max-bytes "${BUREAU_COMMENT_MAX_BYTES:-60000}" || rc=$?
  # This launch-scoped outcome survives nested shell/runtime boundaries. Other
  # exits with 25 never acquire it, even if their prose mentions a decision.
  if [ "$rc" = 25 ] && [ "${BUREAU_DISPATCH_LANE:-0}" = 1 ] && [ -n "${BUREAU_DISPATCH_READY_FILE:-}" ]; then
    : > "${BUREAU_DISPATCH_READY_FILE}.decision-wait" || return 24
  fi
  return "$rc"
}

# Only this path publishes reserved hold syntax. Project before reserving the
# envelope so app summaries also lose private metadata without losing the ID
# or copyable instructions. Save before posting so a
# rejected/uncertain create is retried with identical ID, questions and window.
post_implementation_hold() {
  case $- in
    (*x*) set +x; local _bpub_trace=1 ;;
    (*) local _bpub_trace=0 ;;
  esac
  local issue="$1" branch="$2" body="$3" key="${4:-${BUREAU_STAGE_ATTEMPT_ID:-${BUREAU_RUN_ID:-}}}" record prepared parts notice
  if [ "${BUREAU_DRY_RUN:-0}" = 1 ]; then echo "[DRY_RUN] publish implementation hold for $issue" >&2; { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 0; }; fi
  body=$(bureau_comment_projection "$body" && printf x) || { echo 'Implementation hold: comment projection failed (exit 24).' >&2; if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 24; }
  body=${body%x}
  parts=$(printf '%s' "$body" | bureau_redact --parts && printf x) || { echo 'Implementation hold: redaction failed (exit 24).' >&2; if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 24; }
  parts=${parts%x}
  parts=${parts#*$'\n'}
  notice=${parts%%$'\n'*}
  body=${parts#*$'\n'}
  record="$(bureau_common_dir)/bureau/implementation-holds/$issue.json" || { echo 'Implementation hold: record location unavailable (exit 24).' >&2; if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 24; }
  prepared=$(printf '%s' "$body" | python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-hold-context.py" reserve \
    --record "$record" --branch "$branch" --key "$key" --notice "$notice" --max-bytes "${BUREAU_COMMENT_MAX_BYTES:-60000}" && printf x) || { echo 'Implementation hold: reservation failed (exit 24).' >&2; if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 24; }
  prepared=${prepared%x}
  _bureau_post_comment "$issue" "$prepared" || { echo 'Implementation hold: publication failed (exit 24).' >&2; if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 24; }
  if [ "${BUREAU_DRY_RUN:-0}" != 1 ]; then
    python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-hold-context.py" posted --record "$record" || { echo 'Implementation hold: publication record update failed (exit 24).' >&2; if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 24; }
  fi
  printf '%s' "$prepared"
  local _bpub_rc=$?
  if [ "$_bpub_trace" = 1 ]; then set -x; fi
  return "$_bpub_rc"
}

# Return issue comments newest-first as a JSON array of objects {body, createdAt}.
get_issue_comments() {
  local data
  data=$(get_issue_branch_and_comments "$1" preserve-transport) || return $?
  printf '%s' "$data" | jq '.comments'
}

# Return full issue detail as JSON: {identifier, title, description, project:{name,description}, labels:[names]}.
get_issue_detail() {
  local ref="$1"
  local team_key="${ref%%-*}"
  local number="${ref##*-}"
  local answer
  answer=$(linear_issue_query "{ issues(filter: { team: { key: { eq: \\\"$team_key\\\" } }, number: { eq: $number } }) { nodes { identifier title description project { name description } labels { nodes { name } } } } }" "$_BUREAU_SHAPE_ISSUE_LABELS") || return $?
  printf '%s' "$answer" \
    | jq '(.data.issues.nodes[0] // {}) | {identifier, title, description, project: (.project // {name: null, description: null}), labels: ((.labels.nodes // []) | map(.name))}'
}

# Raw identity/state snapshot for optimistic stage completion checks.
bureau_issue_snapshot() {
  local ref="$1" team_key="${1%%-*}" number="${1##*-}"
  local answer
  answer=$(linear_issue_query "{ issues(filter: { team: { key: { eq: \\\"$team_key\\\" } }, number: { eq: $number } }) { nodes { id identifier title description state { id name } labels { nodes { name } } } } }" "$_BUREAU_SHAPE_ISSUE_STATE") || return $?
  local snapshot
  snapshot=$(printf '%s' "$answer" | jq '.data.issues.nodes[0] // {}') || return $?
  bureau_observe_waits "$ref" "$snapshot" || true
  printf '%s\n' "$snapshot"
}

# Minimal observation for the bounded wait sweep: no ticket prose and no
# recursive observation. Completion times are authoritative only when present.
bureau_wait_snapshot() {
  local ref="$1" team_key="${1%%-*}" number="${1##*-}" answer
  answer=$(linear_issue_query "{ issues(filter: { team: { key: { eq: \\\"$team_key\\\" } }, number: { eq: $number } }) { nodes { id identifier completedAt canceledAt state { id name } labels { nodes { name } } } } }" "$_BUREAU_SHAPE_ISSUE_STATE") || return $?
  printf '%s' "$answer" | jq '.data.issues.nodes[0] // {}'
}

# Canonical names for existing stage guards, resolved from configured UUIDs.
# In a background run the mandatory read is also a withdrawal observation.
# Classify this successful snapshot without another refresh. Capturing callers
# must consume the shared latch before routing, including Done's exit 0.
get_issue_state() {
  local snapshot id key
  snapshot=$(bureau_issue_snapshot "$1") || return $?
  id=$(printf '%s' "$snapshot" | jq -r '.state.id // empty')
  [ -n "$id" ] || return 0
  key=$(jq -r --arg id "$id" '.linear.teams[0].states | to_entries[] | select(.value == $id and $id != "") | .key' "$BUREAU_CONFIG" | sed -n 1p)
  case "$key" in
    triage) echo Triage ;; spec) echo Spec ;; spec_review) echo 'Spec Review' ;;
    design) echo Design ;; copy) echo Copy ;; build) echo Build ;; qa) echo QA ;;
    build_review) echo 'Build Review' ;; merge) echo Merge ;; done) echo Done ;;
    cancelled|canceled) echo Cancelled ;; duplicate) echo Duplicate ;;
    *) printf 'State ID %s\n' "$id" ;;
  esac
  if [ -n "${BUREAU_TICKET_CONTROL_DIR:-}" ]; then
    bureau_ticket_checkpoint "$1" strict "$snapshot"
  fi
}

# _resolve_label_id <label-name> <issue-ref> — the UUID of the label <name> that
# applies to the issue's team. stdout: the UUID, or empty for a well-formed
# "no such label". Exit: 0; $BUREAU_EXIT_LINEAR_UNUSABLE when Linear stayed
# unusable; 2 when the answer was usable but a matching label could not be
# classified.
#
# Carried over from an installation. The name-only lookup with
# `first: 1` returned whichever label of that name the server listed first. In
# a workspace where two teams both have `needs-human` (or `shepherd-focused`),
# that was deterministically the other team's label, which cannot attach to
# this team's issue — every attach failed, and remove_issue_label reported an
# idempotent success while the label stayed on. So the name is queried across
# the workspace, each candidate carrying its team, and chosen in strict order:
#   1. the label owned by the issue's own team
#   2. else a workspace-level label (team == null, valid for every team)
#   3. else nothing
# No server-side team filter on purpose: it would drop the workspace-level
# labels of tier 2 before they reach the choice.
#
# A matching node without classifiable team metadata or without a usable id is
# never skipped into "not found": that is exit 2, unless a usable winner exists
# anyway. Empty output with exit 0 is reserved for a clean no-match.
#
# The team comes from an identifier like TEAM-123; for a UUID reference the
# configured team key applies.
_resolve_label_id() {
  local name="$1" ref="$2" team_key answer selection
  case "$ref" in
    [A-Z]*-[0-9]*) team_key="${ref%%-*}" ;;
    *) team_key="$BUREAU_TEAM_KEY" ;;
  esac
  answer=$(linear_query "{ issueLabels(filter: { name: { eq: \\\"$name\\\" } }, first: 20) { nodes { id team { key } } } }") || return $?
  selection=$(printf '%s' "$answer" | jq -r --arg tk "$team_key" '
    def usable_node:
      ( has("team")
        and ( (.team == null)
              or ( ((.team | type) == "object")
                   and (.team | has("key"))
                   and ((.team.key | type) == "string")
                   and ((.team.key | length) > 0) ) ) )
      and ((.id | type) == "string") and ((.id | length) > 0);
    if (.data.issueLabels.nodes | type) != "array" then "malformed"
    else
      .data.issueLabels.nodes as $nodes
      | ($nodes | map(select(usable_node)))    as $good
      | (($good | length) < ($nodes | length)) as $malformed
      | ( ([ $good[] | select(.team.key == $tk) ] | .[0])
          // ([ $good[] | select(.team == null) ] | .[0]) ) as $win
      | if $win != null then "id " + $win.id
        elif $malformed then "malformed"
        else "none" end
    end') || selection="malformed"
  case "$selection" in
    "id "*) printf '%s' "${selection#id }" ;;
    none) : ;;
    *)
      echo "_resolve_label_id: a label named '$name' could not be classified for team '$team_key'" >&2
      return 2 ;;
  esac
}

# Add a label (by name) to an issue.
# Usage: add_issue_label <issue-id-or-key> <label-name>
add_issue_label() {
  local ref="$1" name="$2"
  if [ "${BUREAU_DRY_RUN:-0}" = "1" ]; then
    echo "[DRY_RUN] add_issue_label $ref += '$name'" >&2
    return 0
  fi
  local uuid
  uuid=$(_resolve_issue_uuid "$ref") || return $?
  if [ -z "$uuid" ]; then
    echo "add_issue_label: could not resolve $ref" >&2
    return 1
  fi
  local label_id status=0
  label_id=$(_resolve_label_id "$name" "$ref") || status=$?
  if [ "$status" = "$BUREAU_EXIT_LINEAR_UNUSABLE" ]; then
    return "$status"
  elif [ "$status" != 0 ]; then
    echo "add_issue_label: label lookup failed for '$name'" >&2
    return 1
  fi
  if [ -z "$label_id" ]; then
    echo "add_issue_label: no label named '$name' for this team or the workspace" >&2
    return 1
  fi
  local payload
  payload=$(jq -n --arg id "$uuid" --arg lid "$label_id" \
    '{query: "mutation($id: String!, $lid: String!) { issueAddLabel(id: $id, labelId: $lid) { success } }",
      variables: {id: $id, lid: $lid}}')
  local ok
  local label_result
  label_result=$(linear_raw "$payload") || return $?
  ok=$(printf '%s' "$label_result" | jq -r '.data.issueAddLabel.success // false')
  [ "$ok" = "true" ]
}

# Remove a label (by name) from an issue. Mirrors add_issue_label.
# Idempotent on both ends — Linear's issueRemoveLabel no-ops if the label
# isn't currently applied; we also return success (without calling Linear) if
# no label of that name exists for the issue's team or the workspace, because
# the caller wants the label absent and it definitionally is.
# Usage: remove_issue_label <issue-id-or-key> <label-name>
remove_issue_label() {
  local ref="$1" name="$2"
  if [ "${BUREAU_DRY_RUN:-0}" = "1" ]; then
    echo "[DRY_RUN] remove_issue_label $ref -= '$name'" >&2
    return 0
  fi
  local uuid
  uuid=$(_resolve_issue_uuid "$ref") || return $?
  if [ -z "$uuid" ]; then
    echo "remove_issue_label: could not resolve $ref" >&2
    return 1
  fi
  local label_id status=0
  label_id=$(_resolve_label_id "$name" "$ref") || status=$?
  # A lookup failure is never an idempotent success: that would acknowledge a
  # release while the label may still be attached. Only a clean "no such label
  # for this team or the workspace" stays idempotent.
  if [ "$status" = "$BUREAU_EXIT_LINEAR_UNUSABLE" ]; then
    return "$status"
  elif [ "$status" != 0 ]; then
    echo "remove_issue_label: label lookup failed for '$name'" >&2
    return 1
  fi
  [ -z "$label_id" ] && return 0
  local payload
  payload=$(jq -n --arg id "$uuid" --arg lid "$label_id" \
    '{query: "mutation($id: String!, $lid: String!) { issueRemoveLabel(id: $id, labelId: $lid) { success } }",
      variables: {id: $id, lid: $lid}}')
  local ok
  local label_result
  label_result=$(linear_raw "$payload") || return $?
  ok=$(printf '%s' "$label_result" | jq -r '.data.issueRemoveLabel.success // false')
  [ "$ok" = "true" ]
}

# ── needs-human hold ─────────────────────────────────────────
# A stage that hands a ticket to a human adds the needs-human label, and the
# picker excludes that label: that is what keeps the paid stage from running the
# same ticket again. When the label write fails, the escalation must not live
# only in a comment. mark_needs_human then records the ticket in a local hold
# under the shared git directory ($(git rev-parse --git-common-dir)/bureau/
# needs-human-held/<ISSUE>, one file per ticket, visible from every worktree).
# pipeline_pick_next skips held tickets and tries the label again on every
# pick; once the label is on the ticket the hold ends, the label keeps the
# ticket out from there, and a human releases it the usual way, by removing the
# label. To release a held ticket without the label, delete its file.
# shepherd.sh, which runs a named ticket past the picker, reads the same holds
# through bureau_human_hold and refuses a held ticket before its claim.
#
# mark_needs_human <issue> <stage> [<stage exit>]
#   0  the label is on the ticket (any hold for it is cleared)
#   27 Linear stayed unusable: the ticket is held, the stage ends with 27 here
#   1  any other failure: the ticket is held, an alert goes out, and the caller
#      still posts its comment but must not end with 0 (it ends with 25 where it
#      would have ended with 0), so a driver halts instead of reading success.
#      <stage exit> is the code the caller will end with (default 25); the
#      alert names it.
#
# The directory comes from the repository that holds .bureau.json, not from the
# current directory, so every stage and picker of one repo sees the same holds
# wherever it runs from (bureau_common_dir).
bureau_common_dir() {
  local base="." common
  [ -n "${BUREAU_CONFIG:-}" ] && base=$(dirname "$BUREAU_CONFIG")
  if ! common=$(git -C "$base" rev-parse --git-common-dir 2>/dev/null); then
    [ "$base" != . ] || return 1
    # An explicit BUREAU_CONFIG outside any git repository: fall back to the
    # current directory's repository, as before, and say so.
    echo "bureau: $BUREAU_CONFIG is not inside a git repository — holds and the pause marker use the current directory's repository" >&2
    base=.
    common=$(git rev-parse --git-common-dir 2>/dev/null) || return 1
  fi
  [ -n "$common" ] || return 1
  case "$common" in /*) ;; *) common="$(cd "$base" && pwd)/$common" ;; esac
  printf '%s' "$common"
}

_needs_human_hold_dir() {
  local common
  common=$(bureau_common_dir) || return 1
  printf '%s/bureau/needs-human-held' "$common"
}

# bureau_human_hold <issue> — whether a human holds <issue>, for a driver that
# runs a named ticket past the picker (shepherd.sh). Prints nothing when nobody
# does, else one line: "hold <file>" when the ticket is held locally (checked
# first; it needs no Linear), or "label <name>" for the first of needs-human,
# the configured linear.labels.needs_human.name, blocked and wip on the ticket.
# Exit: 0, or the label read's own code (27 = Linear stayed unusable); an answer
# without a readable label list fails instead of counting as "no label".
bureau_human_hold() {
  local issue="$1" dir detail human
  if [[ "$issue" =~ ^[A-Z][A-Z0-9_]*-[0-9]+$ ]] && dir=$(_needs_human_hold_dir 2>/dev/null) \
     && [ -f "$dir/$issue" ]; then
    printf 'hold %s\n' "$dir/$issue"
    return 0
  fi
  detail=$(get_issue_detail "$issue") || return $?
  human=$(bureau_get '.linear.labels.needs_human.name // "needs-human"') || return $?
  printf '%s' "$detail" | jq -rn --arg human "$human" '
    input | .labels as $on
    | [ "needs-human", $human, "blocked", "wip" | select(. as $l | $on | any(.[]; . == $l)) ]
    | if length > 0 then "label " + .[0] else empty end'
}

mark_needs_human() {
  local issue="$1" stage="$2" stage_exit="${3:-25}" rc=0 dir="" held_at=""
  bureau_evidence wait-open "$issue" --key "needs-human:$stage" --stage "$stage" --exit-code "$stage_exit" \
    --kind "${4:-decision}" --reason "${5:-$stage requires human attention}" --actor "${6:-maintainer}" || true
  add_issue_label "$issue" "needs-human" || rc=$?
  if [ "$rc" = 0 ]; then
    if [ "${BUREAU_DRY_RUN:-0}" != 1 ] && dir=$(_needs_human_hold_dir); then
      rm -f "$dir/$issue"
    fi
    return 0
  fi
  # Only a ticket identifier becomes a file name: nothing else can escape the directory.
  if [[ "$issue" =~ ^[A-Z][A-Z0-9_]*-[0-9]+$ ]] && dir=$(_needs_human_hold_dir) \
     && mkdir -p "$dir" \
     && printf 'stage=%s\texit=%s\tat=%s\n' "$stage" "$rc" "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" > "$dir/.$issue.$$" \
     && mv -f "$dir/.$issue.$$" "$dir/$issue"; then
    held_at="$dir/$issue"
  fi
  if [ "$rc" = "$BUREAU_EXIT_LINEAR_UNUSABLE" ]; then
    if [ -n "$held_at" ]; then
      echo "  needs-human: Linear is unusable — $issue is held in $held_at; the queue skips it and sets the label once Linear answers" >&2
    fi
    halt_if_linear_unusable "$rc"
  fi
  if [ -n "$held_at" ]; then
    echo "  ✗ could not add 'needs-human' to $issue (exit $rc) — held in $held_at: the queue skips the ticket and tries the label again on every pick; delete that file to release it without the label" >&2
  else
    echo "  ✗ could not add 'needs-human' to $issue (exit $rc), and it could not be held locally — the queue may pick it again" >&2
  fi
  alert_telegram "$issue" "$stage" "$stage_exit" "needs-human could not be set (exit $rc)${held_at:+; the ticket is held in $held_at}" || true
  return 1
}

# needs_human_holds_flush: try the label again for every held ticket. Prints the
# tickets still held, comma-separated, on stdout; a ticket that now carries the
# label is released. A label that still cannot be written keeps its ticket held
# and never fails the pick: one ticket must not stop a queue. Each retry is a
# single attempt without waits (the next pick tries again), and after a 27 the
# remaining holds are not tried in this pick; if Linear is unusable for the pick
# as well, the pick's own read ends with 27. A dry run only reads the holds.
needs_human_holds_flush() {
  local dir f id rc held="" tried=1
  dir=$(_needs_human_hold_dir) || return 0
  [ -d "$dir" ] || return 0
  for f in "$dir"/*; do
    [ -f "$f" ] || continue
    id=${f##*/}
    [[ "$id" =~ ^[A-Z][A-Z0-9_]*-[0-9]+$ ]] || continue
    if [ "${BUREAU_DRY_RUN:-0}" != 1 ] && [ "$tried" = 1 ]; then
      rc=0
      _BUREAU_LINEAR_SINGLE_ATTEMPT=1 add_issue_label "$id" "needs-human" >&2 || rc=$?
      if [ "$rc" = 0 ]; then
        rm -f "$f"
        echo "needs-human: $id now carries the label — its local hold is released" >&2
        continue
      fi
      if [ "$rc" = "$BUREAU_EXIT_LINEAR_UNUSABLE" ]; then
        echo "needs-human: Linear gave up on the label for $id — every held ticket stays held and skipped in this pick" >&2
        tried=0
      fi
    fi
    held="${held:+$held,}$id"
  done
  printf '%s' "$held"
}
# ── End of needs-human hold ─────────────────────────────────────────────

# branch_is_bureau_only: returns 0 if every commit in
# `origin/main..origin/<branch>` is bureau-generated, 1 if even one
# human-authored commit is in the divergence. Used by rebase-pipeline
# (refuse-to-rebase guard) and merge-pipeline (decide whether to label
# `rebase-needed` on DIRTY PRs).
#
# A commit counts as bureau-generated if ANY of these hold:
#   1. Carries a `Co-authored-by: …Claude…` trailer (implementation commits).
#   2. Is a merge commit (2+ parents) — merge_origin_main_or_abort produces
#      these and they integrate content rather than author it.
#   3. Subject matches `^[A-Z]+-[0-9]+: spec artifacts$` — spec-pipeline.sh
#      autonomous commit (legacy; newer spec commits also carry the trailer).
#
# Caller is responsible for `git fetch origin` beforehand — keeping the fetch
# out lets callers batch it with their own fetches.
#
# Optional tip/base arguments inspect actual pinned local divergence too.
# Usage: if branch_is_bureau_only "$BRANCH" ["$TIP" "$BASE"]; then …; fi
branch_is_bureau_only() {
  local branch="$1"
  local human_commits
  human_commits=$(_bureau_human_commits "$branch" "${2:-origin/$branch}" "${3:-origin/main}") || return 1
  [ -z "$human_commits" ]
}

# Shared helper: prints SHAs of every commit in origin/main..origin/<branch>
# that does NOT match any of the three bureau-safe categories above. Used by
# branch_is_bureau_only (existence check) and rebase-pipeline.sh (diagnostic
# print when the predicate fails). Keeping the awk in one place ensures the
# refusal message lists exactly the commits the predicate considered human.
_bureau_human_commits() {
  local branch="$1" tip="${2:-origin/$1}" base="${3:-origin/main}"
  # tolower() rather than gawk-only IGNORECASE so the helper works under BSD
  # awk (macOS) and gawk (Linux CI) alike.
  local commits
  commits=$(git log "$base..$tip" \
    --format='%H|%P|%s|%(trailers:key=Co-authored-by,valueonly,separator=,)|%(trailers:key=Bureau-Generated,valueonly,separator=,)' 2>/dev/null) || return 1
  printf '%s\n' "$commits" | awk -F'|' '
        {
          n = split($2, parents, " ")
          is_merge   = (n > 1)
          is_spec    = (tolower($3) ~ /^[a-z]+-[0-9]+: spec artifacts$/)
          has_claude = (tolower($4) ~ /claude/)
          has_bureau = ($5 == "true")
          if (!is_merge && !is_spec && !has_claude && !has_bureau) print $1
        }'
}

# ── Pre-merge correctness gates (Not-Rocket-Science Rule) ─────────
# `mergeStateStatus == CLEAN` is GitHub's heuristic — async-cached and lax
# when branch protection isn't configured. CLEAN passes when no required
# checks have *completed*, including the case where CI hasn't started yet.
# Bureau enforces green-CI and up-to-date-base independently of GitHub's
# status, so the merge gate doesn't depend on per-repo branch protection.

# Cache the gh-resolved owner/repo for the script lifetime (multiple helpers
# below call it; the underlying `gh` call hits the network).
_bureau_gh_owner_repo() {
  if [ -z "${_BUREAU_OWNER_REPO_CACHE:-}" ]; then
    _BUREAU_OWNER_REPO_CACHE=$(gh repo view --json nameWithOwner --jq .nameWithOwner 2>/dev/null || echo "")
  fi
  printf '%s' "$_BUREAU_OWNER_REPO_CACHE"
}

# pr_ci_is_green <pr-number>
# Returns 0 if the newest check runs and legacy status contexts on the PR's
# CURRENT head SHA have finished without failure and meet the success minimum.
# Check runs are grouped by name and app.id across all pages. Within each group,
# the latest started_at wins, with the highest id breaking ties. Readable times
# use YYYY-MM-DDTHH:MM:SS[.digits] with Z or a numeric ±HH:MM offset; fractional
# digits are compared exactly. If any started_at in a group is unreadable, ids
# alone order that group. Legacy statuses already carry GitHub's latest result
# per context and are handled separately.
# Returns 1 with a stderr diagnostic for pending, in-progress, or failing checks.
#
# Independent of `mergeStateStatus`. Only newest check runs with conclusion
# success and legacy statuses in state success count toward
# .agents.merge_min_required_checks (default 1). Skipped and neutral check runs
# never fail the head and never count toward that minimum. An all-skipped or
# all-neutral head passes when the minimum is 0. Repos without CI can opt out via
# .agents.merge_require_green_ci=false.
#
# Too few successful checks is "not yet" to the merge stage. A head that carries
# nothing at all in the raw lists — no check run, not even a queued one, and no
# status — when its commit is older than
# .agents.merge_ci_start_grace_seconds (default 1800) will not get CI any more
# (no workflow, a trigger that does not match): that is reported as its own
# line, "ci: no check run and no status on …", which the merge stage reads as
# blocked. Without the grace the gate stayed "not yet" forever, without an alert.
#
# A check run that a runner never takes stays "queued" (an offline self-hosted
# runner, a runner label nothing serves). Once one has been
# queued longer than .agents.merge_ci_queued_grace_seconds (default 3600) it is
# reported as its own line, "ci: check <name> queued for N s on … — runner
# offline?", which the merge stage reads as blocked (v3.2). The time is the check
# run's started_at, which GitHub sets when it queues the run (for an Actions job:
# the job's created_at); a run without a readable time stays pending. Only the
# status "queued" counts: "waiting" (a deployment approval), "pending" and
# "requested" stay pending, as does a pending commit status.
pr_ci_is_green() {
  # <head-sha>, when given, is the commit to judge (the merge stage pins its merge to it);
  # without it the PR's current head is read here.
  local pr="$1"
  local owner_repo head_sha="${2:-}"
  owner_repo=$(_bureau_gh_owner_repo)
  [ -z "$owner_repo" ] && { echo "ci: cannot resolve owner/repo" >&2; return 1; }
  [ -n "$head_sha" ] || head_sha=$(gh pr view "$pr" --json headRefOid --jq .headRefOid 2>/dev/null || echo "")
  [ -z "$head_sha" ] && { echo "ci: cannot resolve head SHA for #$pr" >&2; return 1; }

  # check-runs: paginate-and-slurp; `--paginate --jq` returns per-page
  # filtered output which loses the aggregation. The `-s` jq slurps all
  # response bodies into one array, then we concat their check_runs.
  local checks raw_check_count
  checks=$(gh api "repos/$owner_repo/commits/$head_sha/check-runs" --paginate 2>/dev/null \
            | jq -s 'map(.check_runs // []) | add // []') || {
    echo "ci: gh check-runs query failed for $head_sha" >&2
    return 1
  }
  raw_check_count=$(printf '%s' "$checks" | jq 'length')
  checks=$(printf '%s' "$checks" | jq '
    def started_at_key:
      if type != "string" then null
      else try (
        (capture("\\A(?<second>[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})(?:\\.(?<fraction>[0-9]+))?(?<zone>Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])\\z") // {})
        | (.second + "Z" | fromdateiso8601) as $second
        | if ($second | todateiso8601) != (.second + "Z") then null
          else
            (if .zone == "Z" then 0
             else ((.zone[1:3] | tonumber) * 3600 + (.zone[4:6] | tonumber) * 60)
               * (if .zone[0:1] == "+" then 1 else -1 end)
             end) as $offset
            # Keep fractions as digit strings: epoch floats lose small differences.
            # Removing trailing zeros makes equivalent fractions tie for id ordering.
            | [($second - $offset), (.fraction // "" | sub("0+\\z"; ""))]
          end
      ) catch null end;
    group_by([.name, .app.id])
    | map(map({run: ., at: (.started_at | started_at_key)})
      | if any(.at == null) then max_by(.run.id)
        else max_by([.at, .run.id]) end
      | .run)') || {
    echo "ci: gh check-runs query failed for $head_sha" >&2
    return 1
  }

  # Legacy commit status (for status contexts not registered as check-runs,
  # e.g. some third-party CI integrations). The endpoint returns a flat
  # `statuses` array per-context with state ∈ {success,pending,failure,error}.
  local statuses statuses_read=ok raw_status_count
  statuses=$(python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-merge-review.py" statuses "$owner_repo" "$head_sha" 2>/dev/null) \
    || { statuses='[]'; statuses_read=failed; }
  raw_status_count=$(printf '%s' "$statuses" | jq 'length')

  local pending failed completed pending_legacy failed_legacy
  pending=$(echo "$checks"   | jq '[.[] | select(.status != "completed")] | length')
  completed=$(echo "$checks" | jq '[.[] | select(.status == "completed" and .conclusion == "success")] | length')
  failed=$(echo "$checks"    | jq '[.[]
    | select(.status == "completed")
    | select((.conclusion // "") as $c
        | $c != "success" and $c != "skipped" and $c != "neutral")
    ] | length')
  pending_legacy=$(echo "$statuses" | jq '[.[] | select(.state == "pending")] | length')
  failed_legacy=$(echo "$statuses"  | jq '[.[] | select(.state == "failure" or .state == "error")] | length')
  pending=$(bureau_number ci.pending "$pending" 1 0 9999999999)
  completed=$(bureau_number ci.completed "$completed" 0 0 9999999999)
  failed=$(bureau_number ci.failed "$failed" 1 0 9999999999)
  pending_legacy=$(bureau_number ci.pending_legacy "$pending_legacy" 1 0 9999999999)
  failed_legacy=$(bureau_number ci.failed_legacy "$failed_legacy" 1 0 9999999999)

  if [ "$pending" -gt 0 ] || [ "$pending_legacy" -gt 0 ]; then
    # The longest-queued check run past the queue grace, as "<age>\t<count>\t<name>".
    # A time that cannot be read (null, not GitHub's ISO form) leaves that run pending.
    local queued_grace queued queued_age queued_count queued_name
    queued_grace=$(_merge_gate_number merge_ci_queued_grace_seconds 3600) || true
    queued=$(printf '%s' "$checks" | jq -r --argjson now "$(date +%s)" --argjson grace "$queued_grace" '
        [ .[] | select(.status == "queued")
          | {name: (.name // "?" | tostring | gsub("[\\t\\n\\r]"; " ")),
             at: (.started_at | if type == "string" then (try fromdateiso8601 catch null) else null end)}
          | select(.at != null) | .age = (($now - .at) | floor) | select(.age >= $grace) ]
        | sort_by(-.age)
        | if length == 0 then empty else "\(.[0].age)\t\(length)\t\(.[0].name)" end' 2>/dev/null) || queued=""
    if [ -n "$queued" ]; then
      IFS=$'\t' read -r queued_age queued_count queued_name <<< "$queued"
      queued_count=$(bureau_number ci.queued_count "$queued_count" 1 1 9999999999)
      # The age changes from poll to poll; merge_gate_key (merge-pipeline.sh) leaves it
      # out of the comparison, so a PR gets one comment for it, not one per poll.
      if [ "$queued_count" -gt 1 ]; then queued_count=", $((queued_count - 1)) more check(s) as well"; else queued_count=""; fi
      echo "ci: check $queued_name queued for $queued_age s on $head_sha, past the CI queue grace (agents.merge_ci_queued_grace_seconds: $queued_grace)$queued_count — runner offline?" >&2
      return 1
    fi
    if [ "$statuses_read" = failed ]; then
      echo "ci: gh commit-status query failed for $head_sha" >&2
    else
      echo "ci: $((pending + pending_legacy)) check(s) still pending on $head_sha" >&2
    fi
    return 1
  fi
  if [ "$failed" -gt 0 ] || [ "$failed_legacy" -gt 0 ]; then
    local fail_names legacy_names
    fail_names=$(echo "$checks"      | jq -r '[.[]
      | select(.status == "completed")
      | select((.conclusion // "") as $c
          | $c != "success" and $c != "skipped" and $c != "neutral")
      | .name] | join(", ")')
    legacy_names=$(echo "$statuses"  | jq -r '[.[] | select(.state == "failure" or .state == "error") | .context] | join(", ")')
    local all=""
    [ -n "$fail_names"   ] && all="$fail_names"
    [ -n "$legacy_names" ] && all="${all:+$all, }$legacy_names"
    echo "ci: failing check(s) on $head_sha: $all" >&2
    return 1
  fi
  # An unreadable status list cannot establish green CI, even at minimum 0.
  # Keep the decided check-run blockers above ahead of this unknown result.
  if [ "$statuses_read" = failed ]; then
    echo "ci: gh commit-status query failed for $head_sha" >&2
    return 1
  fi
  # A value the test below cannot compare ("abc", 1.5) used to make the test fail and
  # the function fall through to "green" with no check at all; it counts as 1 now.
  local min_required
  min_required=$(_merge_gate_number merge_min_required_checks 1) || true
  local total_completed="$completed" completed_legacy
  # Legacy statuses keep their own pending/failure handling; only success counts.
  completed_legacy=$(echo "$statuses" | jq '[.[] | select(.state == "success")] | length')
  completed_legacy=$(bureau_number ci.completed_legacy "$completed_legacy" 0 0 9999999999)
  total_completed=$((total_completed + completed_legacy))
  if [ "$total_completed" -lt "$min_required" ]; then
    # Only empty raw lists mean no CI started. Skipped/neutral runs still prove
    # CI appeared. Both lists must have been read; an unreadable head commit time
    # keeps the "only 0 completed" line (not yet).
    local grace age
    if [ "$raw_check_count" = 0 ] && [ "$statuses_read" = ok ] && [ "$raw_status_count" = 0 ]; then
      grace=$(_merge_gate_number merge_ci_start_grace_seconds 1800) || true
      if age=$(_pr_head_commit_age "$owner_repo" "$head_sha") && [ "$age" -ge "$grace" ]; then
        # No age in the line: the merge stage posts a new PR comment when a line changes.
        echo "ci: no check run and no status on $head_sha, and its commit is older than the CI start grace (agents.merge_ci_start_grace_seconds: $grace) — no CI started for this head" >&2
        return 1
      fi
    fi
    echo "ci: only $total_completed completed check(s) on $head_sha (require >= $min_required)" >&2
    return 1
  fi
  return 0
}

# _merge_gate_number <agents key> <default>: prints the whole number the merge gate uses
# for .agents.<key>, and returns 1 when the value was not a plain whole number, so a
# caller can warn. One rule, which bureau-doctor.py (gate_number) applies the same way:
#   absent or null                  → <default>
#   a whole number from 0           → itself
#   a string that reads as a number → that number (warn): ASCII blanks around it and one
#                                     leading "+" are dropped, then it must be digits
#                                     with an optional fraction and exponent (" 2",
#                                     "+2", "2.0", "1e3")
#   a fraction (1.5)                → rounded up, never below what was written (warn)
#   above 9999999                   → 9999999, still never below a count (warn)
#   negative, any other string, a boolean, an array or an object → <default> (warn)
# Before, a string made the gate's count test fail and let the CI check pass with no
# check at all, and a negative number counted as "no check needed". pr_ci_is_green
# cannot warn itself: its stderr is its gate line (merge-pipeline.sh warns before it
# runs the gate). The cap keeps the number inside shell arithmetic.
# The keys read by this rule: merge_min_required_checks, merge_ci_start_grace_seconds,
# merge_ci_queued_grace_seconds (pr_ci_is_green) and merge_gate_recheck_seconds
# (merge_gate_waits, the pickers' hold on a ticket waiting on its gate).
_merge_gate_number() {
  local filter out value flag
  filter='.agents.KEY as $v
    | ($v | if type == "number" then .
            elif type == "string" then
              (sub("\\A[ \\t\\n\\r\\f\\x0b]+"; "") | sub("[ \\t\\n\\r\\f\\x0b]+\\z"; "") | ltrimstr("+")
               | if test("\\A[0-9]+(\\.[0-9]+)?([eE][+-]?[0-9]+)?\\z") then tonumber else null end)
            else null end) as $n
    | if $v == null then "default ok"
      elif $n == null or $n < 0 then "default warn"
      else ([($n | ceil), 9999999] | min | if . == 0 then 0 else . end | tostring)
           + (if ($v | type) == "string" or $n != ($n | floor) or $n > 9999999 then " warn" else " ok" end)
      end'
  out=$(bureau_get "${filter//KEY/$1}" 2>/dev/null) || out="default warn"
  value=${out% *}; flag=${out##* }
  case "$value" in
    default) value="$2" ;;
    ''|*[!0-9]*) value="$2"; flag=warn ;;
  esac
  printf '%s' "$((10#$value))"
  [ "$flag" = ok ]
}

# _pr_head_commit_age <owner/repo> <sha>: seconds since the commit's committer
# time on GitHub (negative for a time in the future). Fails (prints nothing) when
# the time cannot be read.
_pr_head_commit_age() {
  local when
  when=$(gh api "repos/$1/git/commits/$2" --jq '.committer.date' 2>/dev/null) || return 1
  when=$(printf '%s' "$when" | jq -Rr 'fromdateiso8601 | floor' 2>/dev/null) || return 1
  case "$when" in ''|*[!0-9]*) return 1 ;; esac
  local now
  now=$(bureau_number clock.epoch "$(date +%s)" 0 0 9999999999)
  printf '%s' "$(( now - when ))"
}

# pr_base_is_current <pr-number> <base-ref> <base-oid>
# Returns 0 iff the PR's base ref OID equals the current HEAD of its base
# branch on origin. Returns 1 with a stderr diagnostic and the "behind by N"
# count if not. Catches the stale-base race that mergeStateStatus's async
# cache misses. Use the same PR snapshot as the approval binding check.
pr_base_is_current() {
  local pr="$1" base_ref="$2" base_pr_sha="$3"
  local owner_repo base_head_sha behind
  owner_repo=$(_bureau_gh_owner_repo)
  [ -z "$owner_repo" ] && { echo "base: cannot resolve owner/repo" >&2; return 1; }
  if [ -z "$base_ref" ] || [ -z "$base_pr_sha" ]; then
    echo "base: cannot resolve baseRefName/baseRefOid for #$pr" >&2
    return 1
  fi
  if ! base_head_sha=$(gh api "repos/$owner_repo/branches/$base_ref" --jq .commit.sha 2>/dev/null) \
     || [ -z "$base_head_sha" ] || [ "$base_head_sha" = null ]; then
    echo "base: cannot resolve $base_ref HEAD on origin" >&2
    return 1
  fi
  if [ "$base_pr_sha" = "$base_head_sha" ]; then
    return 0
  fi
  behind=$(gh api "repos/$owner_repo/compare/$base_pr_sha...$base_head_sha" --jq .ahead_by 2>/dev/null || echo "?")
  echo "base: PR #$pr is $behind commit(s) behind $base_ref (PR base=$base_pr_sha, $base_ref=$base_head_sha)" >&2
  return 1
}

# ── Observability helpers ────────────────────────────────
# Shared throttle: returns 0 if the event for $key fired within the last
# $window_sec seconds (caller should suppress), 1 if not seen recently
# (caller should fire AND will record). On the "fire" path, the caller calls
# _throttle_record. Two-step so callers can decide what to log on suppression.
#
# Used by alert_telegram and merge_origin_main_or_abort to keep retry loops
# from spamming Telegram or Linear.
#
# The log belongs to one repository: <git common dir>/bureau/alert-throttle.log
# of the repository that holds .bureau.json (bureau_common_dir, as for the
# needs-human holds), shared by its worktrees. One /tmp/bureau-alerts.log for
# every installation on the host let the same key (an issue, a pipeline and a
# code, or `none` for a failed pick) in one repository silence the alert of
# another for an hour. BUREAU_ALERT_THROTTLE_FILE names another file (tests).
# Only when no git directory resolves does the log stay in /tmp, and the key
# then starts with the repository's path.
#
# _throttle_where — sets _throttle_file and _throttle_prefix, which the caller
# declares local.
_throttle_where() {
  local common base
  _throttle_prefix=""
  if [ -n "${BUREAU_ALERT_THROTTLE_FILE:-}" ]; then
    _throttle_file="$BUREAU_ALERT_THROTTLE_FILE"
  elif common=$(bureau_common_dir 2>/dev/null); then
    _throttle_file="$common/bureau/alert-throttle.log"
  else
    _throttle_file="/tmp/bureau-alerts.log"
    base="$PWD"
    [ -n "${BUREAU_CONFIG:-}" ] && base=$(dirname "$BUREAU_CONFIG")
    _throttle_prefix="$(cd "$base" 2>/dev/null && pwd || printf '%s' "$base")|"
  fi
}

_throttle_should_suppress() {
  local key="$1" window_sec="${2:-3600}" _throttle_file _throttle_prefix
  _throttle_where
  key="$_throttle_prefix$key"
  [ ! -f "$_throttle_file" ] && return 1
  local last now delta
  # The key goes in through the environment: awk -v would expand backslashes.
  last=$(_THROTTLE_KEY="$key" awk -F'\t' '$1==ENVIRON["_THROTTLE_KEY"]{print $2}' "$_throttle_file" | tail -1)
  [ -z "$last" ] && return 1
  # A corrupt record must never suppress an alert or reach shell arithmetic.
  last=$(bureau_number alert.last_epoch "$last" 0 1 9999999999)
  [ "$last" != 0 ] || return 1
  now=$(bureau_number clock.epoch "$(date +%s)" 0 0 9999999999)
  window_sec=$(bureau_number alert.window_seconds "$window_sec" 3600 0 604800)
  delta=$((now - last))
  [ "$delta" -lt "$window_sec" ]
}

_throttle_record() {
  local key="$1" _throttle_file _throttle_prefix
  _throttle_where
  key="$_throttle_prefix$key"
  local now
  now=$(date +%s)
  # Best effort: when the log cannot be written the next event fires again and
  # the caller carries on (under set -e a failed append would end the stage).
  mkdir -p "$(dirname "$_throttle_file")" 2>/dev/null || true
  printf '%s\t%s\n' "$key" "$now" 2>/dev/null >> "$_throttle_file" || return 0
  # Cap log at 1000 lines so a long-running session doesn't leave an unbounded
  # file behind. Trim is cheap and runs at most once per fired event.
  local lines
  lines=$(wc -l < "$_throttle_file" 2>/dev/null | tr -d ' ' || echo 0)
  lines=$(bureau_number alert.log_lines "$lines" 0 0 9999999999)
  if [ "${lines:-0}" -gt 1000 ]; then
    tail -n 500 "$_throttle_file" > "${_throttle_file}.tmp" 2>/dev/null \
      && mv "${_throttle_file}.tmp" "$_throttle_file"
  fi
}

# _bureau_repo_name — the directory name of the main checkout of the repository
# that holds .bureau.json, so an alert says which installation sent it.
_bureau_repo_name() {
  local common
  if common=$(bureau_common_dir 2>/dev/null) && [ "${common##*/}" = .git ]; then
    common="${common%/.git}"
    printf '%s' "${common##*/}"
  elif [ -n "${BUREAU_CONFIG:-}" ]; then
    basename "$(dirname "$BUREAU_CONFIG")"
  else
    basename "$PWD"
  fi
}

# ── Session-usage throttling ──────────────────────────────
# Pause before a work unit when session usage is near the limit, so unattended
# executor/shepherd runs don't exhaust quota mid-build. GRACEFULLY NO-OPS when no
# usage signal is available — never block work just because the signal is missing
# (adapt to the host project's signals, don't hard-depend on ClaudeWatch).
#
# Signal file contract (JSON): { "pct": <0-100>, "reset_epoch": <unix>,
# "updated_epoch": <unix> }. Read from $BUREAU_USAGE_FILE
# (default ~/.bureau/session-usage.json), then ClaudeWatch
# (~/.claude/claudewatch-usage.json) parsed leniently as a fallback. The
# legacy $BRAINHUGGERS_USAGE_FILE env name is still honoured as a third
# fallback for existing operators. Wire a producer (ClaudeWatch, or a host
# UsageTracker → the usage file) to make it live.
#
# Config (.bureau.json): session.usage_threshold_pct (default 80),
# session.pause_on_stale_data (default false). Staleness window: 5 min.

# Portable "HH:MM for an epoch" (BSD `date -r` / GNU `date -d @`).
_epoch_hm() {
  date -r "$1" +%H:%M 2>/dev/null || date -d "@$1" +%H:%M 2>/dev/null || echo "?"
}

# Echo "pct|reset_epoch|updated_epoch" from the first available signal, else
# nothing. Lenient field aliases cover our file + ClaudeWatch-ish shapes.
bureau_is_paused() {
  local common
  common=$(bureau_common_dir) || return 1
  [ -f "$common/bureau/paused" ]
}

_session_usage_signal() {
  command -v jq >/dev/null 2>&1 || return 0
  local provider="${1:-claude}" f
  local files=()
  if [ "$provider" = codex ]; then
    files=("${BUREAU_CODEX_USAGE_FILE:-}" "${BUREAU_USAGE_FILE:-}")
  else
    files=("${BUREAU_USAGE_FILE:-$HOME/.bureau/session-usage.json}"
           "$HOME/.claude/claudewatch-usage.json"
           "${BRAINHUGGERS_USAGE_FILE:-$HOME/.brainhuggers/session-usage.json}")
  fi
  for f in "${files[@]}"; do
    [ -f "$f" ] || continue
    if [ "$provider" = codex ] && [ "$f" != "${BUREAU_CODEX_USAGE_FILE:-}" ]; then
      jq -e '.provider == "codex"' "$f" >/dev/null 2>&1 || continue
    elif [ "$provider" = claude ]; then
      jq -e '(.provider // "claude") == "claude"' "$f" >/dev/null 2>&1 || continue
    fi
    local out
    out=$(jq -r '
      ( .pct // .usage_pct // .percent // .used_pct // empty ) as $p
      | ( .reset_epoch // .reset_at_epoch // .resets_at_epoch // 0 ) as $r
      | ( .updated_epoch // .timestamp // .updated_at_epoch // 0 ) as $u
      | if $p == null then empty else "\($p)|\($r)|\($u)" end
    ' "$f" 2>/dev/null)
    [ -n "$out" ] && { echo "$out"; return 0; }
  done
  return 0
}

# Pure decision (no sleep, no I/O) — testable in isolation. Echoes one of:
#   "proceed"      below threshold, or stale-and-not-configured-to-pause
#   "pause <sec>"  over threshold; <sec> until reset (bounded to 1h per sleep)
# Args: pct reset_epoch updated_epoch threshold stale_pause now
_throttle_decide() {
  local pct="$1" reset="$2" upd="$3" threshold="$4" stale_pause="$5" now="$6"
  threshold=$(bureau_number session.usage_threshold_pct "$threshold" 80 0 100)
  # Usage files are external numeric inputs too. Preserve fractional percentages
  # (the comparison has always used their integer part), but never evaluate a
  # timestamp or percentage as shell code. Ten decimal digits cover epoch seconds.
  reset=$(bureau_number usage.reset_epoch "$reset" 0 0 9999999999)
  upd=$(bureau_number usage.updated_epoch "$upd" 0 0 9999999999)
  pct=$(bureau_number usage.pct "${pct%%.*}" 0 0 100)
  now=$(bureau_number clock.epoch "$now" 0 0 9999999999)
  if [ "${upd:-0}" -gt 0 ] && [ "$((now - upd))" -gt 300 ] && [ "$stale_pause" != "true" ]; then
    echo "proceed"; return 0
  fi
  if ! [ "${pct%%.*}" -ge "$threshold" ] 2>/dev/null; then
    echo "proceed"; return 0
  fi
  local sec=300
  [ "${reset:-0}" -gt "$now" ] && sec=$((reset - now + 5))
  [ "$sec" -gt 3600 ] && sec=3600
  echo "pause $sec"
}

# The guard wired before each work unit. Loops decide→sleep until under
# threshold (bounded so a never-clearing signal can't hang the pipeline forever).
session_throttle_guard() {
  [ "${BUREAU_DISABLE_THROTTLE:-0}" = "1" ] && return 0
  command -v jq >/dev/null 2>&1 || return 0
  local cfg="${BUREAU_CONFIG:-.bureau.json}"
  local threshold stale_pause
  threshold=$(_bureau_config_number .session.usage_threshold_pct 80 0 100)
  stale_pause=$(jq -r '.session.pause_on_stale_data // false' "$cfg" 2>/dev/null || echo false)

  local provider
  provider=$(resolve_runner_for_stage "${1:-implement}") || return $?
  local iters=0
  while :; do
    local sig
    sig=$(_session_usage_signal "$provider")
    if [ -z "$sig" ]; then
      if [ -z "${_THROTTLE_NOSIGNAL_LOGGED:-}" ]; then
        echo "[throttle] no usage signal — proceeding (configure a usage file for this provider to enable pausing)" >&2
        _THROTTLE_NOSIGNAL_LOGGED=1
      fi
      return 0
    fi
    local pct rest reset upd now decision
    pct="${sig%%|*}"; rest="${sig#*|}"; reset="${rest%%|*}"; upd="${rest##*|}"
    now=$(bureau_number clock.epoch "$(date +%s)" 0 0 9999999999)
    decision=$(_throttle_decide "$pct" "$reset" "$upd" "$threshold" "$stale_pause" "$now")
    case "$decision" in
      proceed) return 0 ;;
      pause\ *)
        [ "${BUREAU_THROTTLE_ONCE:-0}" != 1 ] || return 23
        local sec="${decision#pause }"
        sec=$(bureau_number usage.pause_seconds "$sec" 300 0 3600)
        echo "[throttle] usage ${pct}% ≥ ${threshold}% — pausing ${sec}s until ~$(_epoch_hm "$((now + sec))")" >&2
        sleep "$sec"
        ;;
    esac
    iters=$((iters + 1))
    if [ "$iters" -ge 24 ]; then
      echo "[throttle] WARN paused 24× without clearing — proceeding to avoid a stuck pipeline" >&2
      return 0
    fi
  done
}

# alert_telegram: best-effort push to a Telegram chat for failure signals.
# Throttled per (issue, pipeline, exit_code) and repository via
# _throttle_should_suppress; the message names the repository (its main
# checkout's directory name, as code so an underscore cannot break Telegram's
# Markdown and drop the alert).
# Requires TELEGRAM_BOT_TOKEN and TELEGRAM_ALERT_CHAT_ID in .env. Silently
# no-ops if either is missing (so dev environments don't break).
#
# Usage: alert_telegram <issue> <pipeline> <exit_code> <message> [log_tail]
alert_telegram() {
  case $- in
    (*x*) set +x; local _bpub_trace=1 ;;
    (*) local _bpub_trace=0 ;;
  esac
  local issue="$1" pipeline="$2" exit_code="$3" message="$4" log_tail="${5:-}"
  [ "$exit_code" != 29 ] || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 0; }
  if [ "${BUREAU_DRY_RUN:-0}" = "1" ]; then
    echo "[DRY_RUN] alert_telegram $issue $pipeline exit=$exit_code: $message" >&2
    if [ "$_bpub_trace" = 1 ]; then set -x; fi
    return 0
  fi
  # The token and the chat id are looked at with a running `set -x` off and read only inside the
  # traceless subshell below (v3.2): a local copy assigned here would print them in the trace.
  bureau_secret_set TELEGRAM_BOT_TOKEN || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 0; }
  bureau_secret_set TELEGRAM_ALERT_CHAT_ID || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 0; }

  local throttle_key="alert|$issue|$pipeline|$exit_code"
  _throttle_should_suppress "$throttle_key" 3600 && { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 0; }
  _throttle_record "$throttle_key"

  local body
  body=$(printf '🚨 Bureau pipeline alert\n\nRepo: `%s`\nIssue: %s\nPipeline: %s\nExit: %s\n\n%s' \
    "$(_bureau_repo_name)" "$issue" "$pipeline" "$exit_code" "$message")
  if [ -n "$log_tail" ]; then
    body=$(printf '%s\n\nLog tail:\n```\n%s\n```' "$body" "$log_tail")
  fi
  body=$(printf '%s' "$body" | bureau_redact --text && printf x) || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 0; }
  body=${body%x}
  # The token (it is in the URL), the chat id and the text (its log tail can
  # hold whatever a failing tool printed) reach curl on stdin (-K -), never in
  # its argument list, which `ps` shows; curl starts without the secrets in its
  # environment, and a running `set -x` is off in the subshell.
  ( { set +x; } 2>/dev/null
    config=$(_bureau_curl_config url "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage"
             _bureau_curl_config data-urlencode "chat_id=${TELEGRAM_ALERT_CHAT_ID}"
             _bureau_curl_config data-urlencode "text=${body}")
    _bureau_drop_secrets
    curl -s -X POST -K - --data-urlencode "parse_mode=Markdown" <<< "$config"
  ) >/dev/null 2>&1 || true
  local _bpub_rc=$?
  if [ "$_bpub_trace" = 1 ]; then set -x; fi
  return "$_bpub_rc"
}

# emit_event: append one structured JSONL line to logs/events.jsonl. Auto-
# injects an ISO-8601 UTC "ts" field. Callers pass any number of key=value
# pairs; empty values are dropped so callers can pass "branch=$maybe_branch"
# unconditionally. Values matching /^-?[0-9]+$/ are stored as JSON numbers so
# exit_code / duration_s can be range-queried by /bureau-learnings.
#
# Silent-on-failure contract: any error (jq missing, disk full, perms) logs to
# stderr and returns 0. Event logging is observability, not correctness — it
# must never wedge a cron-driven pipeline.
#
# Usage:
#   emit_event "event=stage_start" "mode=$MODE" "stage=$script" "issue=$picked"
#   emit_event "event=stage_end"   "mode=$MODE" "stage=$script" "issue=$picked" \
#              "branch=$branch" "exit_code=$ec" "class=$klass" "duration_s=$dur"
emit_event() {
  local repo_dir
  if [ -n "${BUREAU_CONFIG:-}" ] && [ "${BUREAU_CONFIG:0:1}" = "/" ]; then
    repo_dir=$(dirname "$BUREAU_CONFIG")
  else
    repo_dir="$(pwd)"
  fi
  local events_log="$repo_dir/logs/events.jsonl"
  mkdir -p "$(dirname "$events_log")" 2>/dev/null || {
    echo "emit_event: cannot create $(dirname "$events_log")" >&2
    return 0
  }

  local ts
  ts=$(date -u '+%Y-%m-%dT%H:%M:%SZ')

  local args=("--arg" "ts" "$ts")
  local jq_expr='{ts:$ts'
  local pair key val
  for pair in "$@"; do
    key="${pair%%=*}"
    val="${pair#*=}"
    [ -z "$val" ] && continue
    if [[ "$val" =~ ^-?[0-9]+$ ]]; then
      args+=("--argjson" "$key" "$val")
    else
      args+=("--arg" "$key" "$val")
    fi
    jq_expr+=", ${key}:\$${key}"
  done
  jq_expr+='}'

  local json
  json=$(jq -nc "${args[@]}" "$jq_expr" 2>/dev/null) || {
    echo "emit_event: jq construct failed (args: $*)" >&2
    return 0
  }
  printf '%s\n' "$json" >> "$events_log" 2>/dev/null || {
    echo "emit_event: append failed to $events_log" >&2
    return 0
  }
  return 0
}

# log_escalation: append one tab-separated line to logs/escalations.log AND
# emit a matching JSON event via emit_event. Two sinks: the TSV file is
# regex-friendly for operator monitors (tail | grep), the JSONL firehose is
# queryable by /bureau-learnings.
#
# Line format (verbatim, tab-separated):
#   <ts>\tESCALATED\t<issue>\t<pipeline>\tcycle=<n>\treason="<text>"\tpr=<n>\tbranch=<name>
#
# Required acceptance regex:
#   ^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\s+ESCALATED\s+([A-Z]+-\d+)\s+(\S+)\s+cycle=(\d+)\s+reason="([^"]+)"\s+pr=(\d+)\s+branch=(\S+)$
#
# Append-only, silent-on-failure, returns 0 — observability never wedges a
# cron pipeline. Callers should invoke ONLY after the Linear mutation
# (add_issue_label, comment) succeeded, so a phantom escalation isn't logged
# when the API errored.
#
# Usage: log_escalation <issue> <pipeline> <cycle> <reason> <pr> <branch>
#   cycle:  integer (0 if N/A)
#   reason: free text; embedded double quotes are collapsed to single quotes
#           so the line stays regex-matchable
#   pr:     PR number (0 if no PR)
#   branch: branch name (or "-" if N/A)
#
# A dry run (BUREAU_DRY_RUN=1) writes neither record: add_issue_label only
# logs there and returns 0, so a caller that logs after a "successful" label
# would otherwise record an escalation that never happened. It prints the
# intent on stderr instead, as alert_telegram does.
log_escalation() {
  local issue="$1" pipeline="$2" cycle="$3" reason="$4" pr="$5" branch="$6"
  if [ "${BUREAU_DRY_RUN:-0}" = "1" ]; then
    echo "[DRY_RUN] log_escalation $issue $pipeline cycle=$cycle pr=${pr:-0} branch=${branch:--}: $reason" >&2
    return 0
  fi
  local repo_dir
  if [ -n "${BUREAU_CONFIG:-}" ] && [ "${BUREAU_CONFIG:0:1}" = "/" ]; then
    repo_dir=$(dirname "$BUREAU_CONFIG")
  else
    repo_dir="$(pwd)"
  fi
  local log_file="$repo_dir/logs/escalations.log"
  mkdir -p "$(dirname "$log_file")" 2>/dev/null || return 0

  local ts
  ts=$(date -u '+%Y-%m-%dT%H:%M:%SZ')
  # Scrub embedded double quotes so they don't break the regex contract.
  # bash 3.2 (macOS default) mangles ${var//\"/\'}; tr is portable.
  local reason_clean
  reason_clean=$(printf '%s' "$reason" | tr '"' "'")

  printf '%s\tESCALATED\t%s\t%s\tcycle=%s\treason="%s"\tpr=%s\tbranch=%s\n' \
    "$ts" "$issue" "$pipeline" "$cycle" "$reason_clean" "${pr:-0}" "${branch:--}" \
    >> "$log_file" 2>/dev/null || true

  emit_event "event=escalation" "stage=$pipeline" "issue=$issue" \
    "cycle=$cycle" "reason=$reason_clean" "pr=${pr:-0}" "branch=${branch:--}"
  bureau_evidence wait-open "$issue" --key "needs-human:$pipeline" --stage "$pipeline" --kind decision \
    --reason "$reason" --actor maintainer || true
  return 0
}

# Merge origin/main into HEAD so the current pipeline tests against current
# main, not whatever main looked like when the branch was cut. Without this,
# branches cut before recent merges produce phantom-revert diffs in the GitHub
# PR view (the diff shows reverts of commits that landed on main after the
# branch was cut) and may compile/test against a stale base — false-failing
# real fixes. The merge stays local to the pipeline's worktree; pushing it is
# benign (and harmless if the pipeline pushes later) — the PR author still
# rebases before final merge.
#
# Returns 0 if the branch is already up to date with origin/main, or the merge
# succeeded. Returns 17 on conflict — the merge is aborted, held and a comment is
# posted to the issue. The ticket stays held in its current state; control
# outcomes (withdrawal, silence, ownership and authentication) remain distinct.
# Wrapper/environment failures retain 24 (environment-blocked), without a
# conflict comment or conflict-specific needs-human hold.
#
# Caller must already be checked out on the branch. By default the helper fetches origin
# itself so its contract is self-contained — earlier callers relied on
# queue-loop having pre-fetched, which masked silent staleness when the
# pre-fetch failed (`|| true` in reset_worktree).
# Code review may pass a third argument containing an already fetched commit
# SHA for the PR's actual base. That immutable input is never refetched here.
#
# Usage:
#   merge_rc=0
#   merge_origin_main_or_abort "$ISSUE" "QA" || merge_rc=$?
#   [ "$merge_rc" = 0 ] || exit "$merge_rc"
merge_origin_main_or_abort() {
  local issue="$1" stage_label="$2" base_ref="${3:-origin/main}"
  bureau_untrusted_env --check || return 24
  BUREAU_CONFLICT_REPAIRED_HEAD=""
  if [ "$#" -ge 3 ]; then
    [[ "$base_ref" =~ ^[0-9a-f]{40,64}$ ]] && git cat-file -e "$base_ref^{commit}" || return 18
  else
    export BUREAU_BOUNDARY_OPERATION_BASE_REF=main
    git fetch origin --quiet || return 18
  fi
  bureau_ticket_checkpoint "$issue"
  if git merge-base --is-ancestor "$base_ref" HEAD 2>/dev/null; then
    echo "  Branch is up to date with $base_ref."
    return 0
  fi
  # Admission belongs to a reconciliation that will actually write. A no-op
  # refresh neither starts an agent nor grants publication permission.
  bureau_publication_prepare || return $?
  echo "  Branch is behind $base_ref — merging $base_ref..."
  # bureau-conflicts.py owns merge, legacy rules, configured repair and rollback.
  # Configured repair restores dependencies from the merged manifests before
  # generators/checks, using restore_worktree_deps from this runtime copy.
  # This executor transaction grants neither review approval nor a reusable gate.
  local merge_rc=0 result_file reconciliation_before
  reconciliation_before=$(git rev-parse HEAD) || return 24
  result_file=$(mktemp) || return 24
  ( bureau_wrapper_coordinator bureau_exec_runtime python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-conflicts.py" \
      --repo "$PWD" --config "$BUREAU_CONFIG" --base "$base_ref" --issue "$issue" --result-file "$result_file" ) || merge_rc=$?
  local transaction_rc="$merge_rc"
  # A confirmed stop rolls back; uncertain termination preserves the checkout
  # and its durable hold. Consume withdrawal (including Done's 0) in THIS shell;
  # a failed command also needs a fresh read even when the comment is throttled.
  if [ "$merge_rc" = 0 ] && [ "$(jq -r '.semantic // false' "$result_file" 2>/dev/null)" = true ]; then
    BUREAU_CONFLICT_REPAIRED_HEAD=$(git rev-parse HEAD) || merge_rc=18
  fi
  bureau_conflict_failure_signal "$transaction_rc" "$result_file"
  rm -f "$result_file"
  if [ "$merge_rc" = 0 ]; then
    bureau_boundary_command reconciled --from-head "$reconciliation_before" || merge_rc=$?
    [ "$merge_rc" != 25 ] || bureau_boundary_hold "${BUREAU_STAGE:-reconciliation}"
  fi
  bureau_ticket_checkpoint "$issue"
  case "$merge_rc" in
    0) return 0 ;;
    10|16|18|20|21|24|25|26|27|124|130) return "$merge_rc" ;;
  esac
  echo "  ERROR: merge of $base_ref has conflicts. Aborting $stage_label."
  # Throttle the conflict comment to once per hour per issue. Without this,
  # an issue parked at needs-human (implement) re-runs the helper every tick
  # and Linear gets a comment-storm. The merge still aborts and returns 17
  # either way — only the user-facing comment is suppressed.
  local throttle_key="merge-conflict|$issue"
  if _throttle_should_suppress "$throttle_key" 3600; then
    echo "  (conflict comment suppressed — already posted within the last hour)"
  else
    _throttle_record "$throttle_key"
    post_comment "$issue" "❌ $stage_label pipeline cannot proceed: branch has conflicts with \`$base_ref\`. Resolve them and re-run." || true
  fi
  bureau_ticket_checkpoint "$issue"
  ( mark_needs_human "$issue" conflict_resolver 17 ) || true
  return 17
}

# Carry only a terminal failure from the trusted transaction into THIS stage.
# A successful repair must never explain a later review/gate/publication stop.
bureau_conflict_failure_signal() {
  [ "$1" != 0 ] || return 0
  local cause
  cause=$(jq -r '.failure_cause // "human_hold"' "$2" 2>/dev/null) || cause=human_hold
  case "$cause" in
    human_hold|gate_red|provider_error|timeout) bureau_outcome_signal "$cause" || true ;;
  esac
  return 0
}

# count issues currently in-flight between Spec (inclusive) and Done
# (exclusive). Used by spec-pipeline as a gate before picking new Triage work
# when BUREAU_MAX_CONCURRENT_ISSUES is non-zero. Issues with parking labels
# (needs-human, the configured linear.labels.needs_human.name as in
# pipeline_pick_next, blocked, wip) are excluded from the count — they're
# already stalled, holding up the cap on them too would deadlock the loop.
#
# What counts is work, not tickets (carried over from an installation):
# only issues of the configured projects (.linear.projects, as in
# pick_issue), and only issues without children — an epic is a bracket, not
# work, and one on Spec used to hold every new run. Sub-issues count: the old
# `parent: { null: true }` filter counted epics and skipped the work under
# them, and without the project filter the cap counted other projects'
# tickets (16 foreign ones held every spec stage in installation A).
#
# Snapshot: {issues: [{identifier, state}], count}; count_in_flight_issues
# keeps the integer-only interface. A Linear answer that stays unusable returns
# $BUREAU_EXIT_LINEAR_UNUSABLE instead of "0": the count used to fail open, so
# the cap let new work in exactly while Linear was failing. (installation A keeps
# it fail-open; the retry ladder bridges short outages here.)
# One snapshot supplies both the count and the blocker report; never query twice
# for a single admission decision. Merge follows the repository's merge policy.
spec_admission_snapshot() {
  # Build a comma-separated list of in-flight state UUIDs. Optional states
  # (qa, copy, merge) are only included when configured.
  local state_ids="" include_merge
  include_merge=$(bureau_get '.agents.max_concurrent_include_merge | if . == null then "default" elif type == "boolean" then tostring else "invalid" end') || return $?
  if [ "$include_merge" = invalid ]; then
    echo 'WARN: agents.max_concurrent_include_merge is not a JSON boolean; using the merge_mode default' >&2
    include_merge=default
  fi
  if [ "$include_merge" = default ]; then
    if bureau_merge_is_manual; then include_merge=false; else include_merge=true; fi
  fi
  for sid in "$BUREAU_STATE_SPEC" "$BUREAU_STATE_SPEC_REVIEW" \
             "$BUREAU_STATE_DESIGN" "$BUREAU_STATE_BUILD" \
             "$BUREAU_STATE_BUILD_REVIEW" \
             "${BUREAU_STATE_QA:-}" "${BUREAU_STATE_COPY:-}"; do
    [ -n "$sid" ] && state_ids+="\"$sid\","
  done
  if [ "$include_merge" = true ] && [ -n "${BUREAU_STATE_MERGE:-}" ]; then
    state_ids+="\"$BUREAU_STATE_MERGE\","
  fi
  state_ids="${state_ids%,}"  # strip trailing comma
  [ -z "$state_ids" ] && { echo '{"issues":[],"count":0}'; return 0; }

  local project_clause="" projects_gql
  if [ -n "${BUREAU_PROJECTS:-}" ]; then
    projects_gql=$(printf '%s' "$BUREAU_PROJECTS" | awk -F',' '
      BEGIN{printf "["}
      {for(i=1;i<=NF;i++) if($i!="") printf "%s\"%s\"", (i>1?",":""), $i}
      END{printf "]"}
    ')
    [ "$projects_gql" != "[]" ] && project_clause=$(printf ', project: { id: { in: %s } }' "$projects_gql")
  fi

  # `children(first: 1)`: the rule only asks WHETHER an issue has children.
  local query
  query=$(printf '{ issues(filter: { team: { key: { eq: "%s" } }, state: { id: { in: [%s] } }%s }, first: 250) { nodes { identifier state { name } labels { nodes { name } } children(first: 1) { nodes { id } } } } }' \
    "$BUREAU_TEAM_KEY" "$state_ids" "$project_clause")

  local payload
  payload=$(jq -n --arg q "$query" '{query: $q}')

  # Through linear_raw, and no fallback to 0: a count read from an unusable
  # answer used to come out as "0 in flight", which let the spec stage take a
  # new ticket past the cap exactly while Linear was failing.
  # The answer has to carry every list the count reads (the issues, and each
  # node's labels and children): read as `[]`, a missing list counted a parked
  # ticket as work, a missing issue list as "0 in flight". Such an answer is
  # unusable like any other: retried, then 27.
  local answer human
  answer=$(linear_raw "$payload" "$_BUREAU_SHAPE_ISSUE_LABELS"' and all(.data.issues.nodes[]; (.children.nodes | type) == "array" and (.identifier | type) == "string" and (.identifier | length) > 0 and (.state.name | type) == "string" and (.state.name | length) > 0)') || return $?
  # Missing blocker identities/states are unusable too, rather than an empty
  # report. Keep this check in linear_raw so the usual retry ladder applies.
  human=$(bureau_get '.linear.labels.needs_human.name // "needs-human"') || return $?
  printf '%s' "$answer" \
  | jq --arg human "$human" '
    [.data.issues.nodes[]
     | select(
         ([.labels.nodes[].name]
          | map(select(. == "needs-human" or . == $human or . == "blocked" or . == "wip"))
          | length) == 0
       )
     | select((.children.nodes | length) == 0)
     | {identifier, state: .state.name}]
    | {issues: ., count: length}
  '
}

count_in_flight_issues() {
  local snapshot
  snapshot=$(spec_admission_snapshot) || return $?
  printf '%s' "$snapshot" | jq '.count'
}

# Returns the wait protocol before any pick, state mutation or model call.
spec_admission_gate() {
  [ "${BUREAU_MAX_CONCURRENT_ISSUES:-0}" -gt 0 ] || return 0
  local snapshot in_flight
  snapshot=$(spec_admission_snapshot) || return $?
  in_flight=$(printf '%s' "$snapshot" | jq '.count') || return $?
  in_flight=$(bureau_number spec.in_flight "$in_flight" 1000 0 9999999999)
  if [ "$in_flight" -ge "$BUREAU_MAX_CONCURRENT_ISSUES" ]; then
    echo "Spec gate: $in_flight in-flight issue(s), cap is $BUREAU_MAX_CONCURRENT_ISSUES. Waiting for capacity."
    printf '%s' "$snapshot" | jq -r '.issues[] | "  \(.identifier) — \(.state)"'
    return 28
  fi
}

# Why the last reset_worktree refused its worktree over ownership (v3.1.0-rc.2):
# BUREAU_RESET_REFUSAL is unregistered, identity, held-branch or not-owner;
# BUREAU_RESET_REFUSAL_WORKTREE is the worktree the reset was for, and for a held
# branch BUREAU_RESET_REFUSAL_HOLDER / _BRANCH name the checkout that holds it.
# Empty after a reset that went through and after a failure that is no ownership
# refusal (a git command that failed, a signal). bureau-worker.sh reads them to
# leave the halt on the ticket (bureau_reset_refusal_trace below).
BUREAU_RESET_REFUSAL=""
BUREAU_RESET_REFUSAL_WORKTREE=""
BUREAU_RESET_REFUSAL_HOLDER=""
BUREAU_RESET_REFUSAL_BRANCH=""

# A held branch is an ownership conflict. Never detach another checkout.
free_branch_from_other_worktrees() {
  local branch="$1" keep_wt="$2" other
  [ -z "$branch" ] && return 0
  # Git lists physical paths; callers can use a symlinked checkout (including
  # macOS /tmp). Resolve even a not-yet-created worker before comparing owners.
  keep_wt=$(python3 -I -B -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve())' "$keep_wt") || return 21
  other=$(git worktree list --porcelain | awk -v b="refs/heads/$branch" -v keep="$keep_wt" '
    /^worktree / { wt=substr($0, 10); next }
    /^branch / { if (substr($0, 8) == b && wt != keep) print wt }')
  if [ -n "$other" ]; then
    BUREAU_RESET_REFUSAL="held-branch"; BUREAU_RESET_REFUSAL_HOLDER="$other"; BUREAU_RESET_REFUSAL_BRANCH="$branch"
    echo "ERROR: branch $branch is held by $other; release or hand off that checkout explicitly." >&2
    return 21
  fi
}

# Check the target branch and its attached/detached HEAD before a reset.
# A new worker has no HEAD yet; never substitute the driver's unrelated HEAD.
bureau_guard_branch_reset() {
  local branch="$1" wt="${2:-$PWD}" stage="${3:-$(basename "$0")}" repo="${REPO_DIR:-$PWD}"
  local origin commits sha subject shas current issue="${BUREAU_CURRENT_ISSUE:-${ISSUE:-}}" rc owned
  local refs=()
  if [ -d "$wt" ]; then
    repo="$wt"
    current=$(git -C "$repo" branch --show-current) || return 24
    if [ -z "$current" ] || [ "$current" = "$branch" ]; then refs+=(HEAD); fi
  fi
  origin=$(git -C "$repo" rev-parse --verify "refs/remotes/origin/$branch^{commit}") || return 24
  if git -C "$repo" show-ref --verify --quiet "refs/heads/$branch"; then
    refs+=("refs/heads/$branch")
  else
    rc=$?; [ "$rc" = 1 ] || return 24
  fi
  [ "${#refs[@]}" != 0 ] || return 0
  # --branches matches exclusions against short names, without refs/heads/.
  commits=$(git -C "$repo" log --no-show-signature --format='%H %s' "${refs[@]}" \
    --not "$origin" --remotes --exclude="$branch" --branches --) || return 24
  [ -n "$commits" ] || return 0
  # Completed workers may leave unpublished stage commits or a detached review
  # checkpoint. Exclude only their recorded heads, never later operator commits.
  owned=$(bureau_without_secrets python3 -I -B - "$repo" "$branch" "$issue" "$origin" "$commits" <<'PY'
import hashlib, json, re, subprocess, sys
from pathlib import Path

repo, branch, issue, origin, commits = sys.argv[1:]
wanted = {line.split(' ', 1)[0] for line in commits.splitlines()}

def git(workspace, *args):
    return subprocess.check_output(['git', '-C', str(workspace), *args], text=True,
                                   stderr=subprocess.DEVNULL, timeout=10).strip()

def read(path):
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}

common = (Path(repo) / git(repo, 'rev-parse', '--git-common-dir')).resolve()
root = common / 'bureau'

def retained(workspace, head, gitdir=None):
    workspace = Path(workspace).resolve()
    key = hashlib.sha256(str(workspace).encode()).hexdigest()
    actual = git(workspace, 'rev-parse', '--absolute-git-dir')
    if gitdir is None:
        gitdir = (root / 'workers' / key).read_text().strip()
    return (actual == gitdir and Path(actual).resolve() != common
            and (workspace / git(workspace, 'rev-parse', '--git-common-dir')).resolve() == common
            and git(workspace, 'rev-parse', 'HEAD') == head
            and not git(workspace, 'branch', '--show-current'))

owned = set()
for path in (root / 'preserved').glob('*.json'):
    note = read(path)
    checkpoint = read(root / 'review-checkpoints' / path.name)
    head = checkpoint.get('head')
    if (head not in wanted or note.get('issue') != issue or note.get('branch') != branch
            or note.get('reason') != 'review-checkpoint' or not checkpoint.get('git_dir')):
        continue
    try:
        workspace = note['workspace']
        key = hashlib.sha256(str(Path(workspace).resolve()).encode()).hexdigest()
        if (path.stem == key and retained(workspace, head, checkpoint['git_dir'])
                and not git(workspace, 'status', '--porcelain')):
            owned.add(head)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        continue

for path in (root / 'evidence/v1/runs').glob('*/manifest.json'):
    record = read(path)
    if record.get('issue') != issue or record.get('run_id') != path.parent.name:
        continue
    attempts = record.get('attempts')
    if not isinstance(attempts, list) or any(not isinstance(a, dict) for a in attempts):
        continue
    workers = {a.get('attempt_id'): a for a in attempts if a.get('phase') == 'worker'
               and a.get('normalized_exit') == 0 and a.get('ended_at') is not None}
    for stage in attempts:
        worker = workers.get(stage.get('parent_attempt_id'))
        head, start = stage.get('final_head'), stage.get('start_head')
        if (not worker or stage.get('phase') != 'stage' or stage.get('normalized_exit') != 0
                or stage.get('ended_at') is None or head not in wanted
                or worker.get('final_head') != head or worker.get('stage') != stage.get('stage')
                or worker.get('workspace') != stage.get('workspace')
                or not isinstance(start, str) or not re.fullmatch(r'[0-9a-f]{40,64}', start)):
            continue
        try:
            if (retained(stage['workspace'], head)
                    and not subprocess.run(['git', '-C', repo, 'merge-base', '--is-ancestor', start, origin],
                                           stderr=subprocess.DEVNULL, timeout=10).returncode
                    and not subprocess.run(['git', '-C', repo, 'merge-base', '--is-ancestor', start, head],
                                           stderr=subprocess.DEVNULL, timeout=10).returncode):
                owned.add(head)
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
            continue
print('\n'.join(sorted(owned)))
PY
  ) || owned=""
  if [ -n "$owned" ]; then
    local excluded=("$origin")
    for sha in $owned; do excluded+=("$sha"); done
    commits=$(git -C "$repo" log --no-show-signature --format='%H %s' "${refs[@]}" \
      --not "${excluded[@]}" --remotes --exclude="$branch" --branches --) || return 24
    [ -n "$commits" ] || return 0
  fi
  if [ "${BUREAU_DROP_LOCAL_COMMITS:-0}" = 1 ]; then
    echo "Dropping local-only commits before reset to origin/$branch (BUREAU_DROP_LOCAL_COMMITS=1):" >&2
    printf '%s\n' "$commits" >&2
    shas=$(printf '%s\n' "$commits" | cut -d' ' -f1 | paste -sd, -)
    emit_event "event=local_commits_dropped" "stage=$stage" "issue=$issue" \
      "branch=$branch" "workspace=$wt" "commits=$shas" || true
    return 0
  fi
  echo "HOLD: local-only commits would be lost resetting to origin/$branch (exit 30):" >&2
  while read -r sha subject; do printf '  %.12s %s\n' "$sha" "$subject" >&2; done <<< "$commits"
  echo "Push these commits to origin/$branch, or explicitly drop them with BUREAU_DROP_LOCAL_COMMITS=1 for one run. Branch and worktree were left untouched." >&2
  printf 'Recovery report: python3 -I -B %q recovery-report --repo %q --ticket %q\n' \
    "${BUREAU_RUNTIME:-scripts/bureau-runtime.py}" "$repo" "${issue:-<ticket>}" >&2
  if [ -n "$issue" ]; then
    ( mark_needs_human "$issue" "${stage%-pipeline.sh}" 30 decision "local-only commits require push or explicit drop" ) || true
  fi
  return 30
}

# Resolve the merge-only base after fetching. A syntactically valid configured
# branch wins; otherwise use origin's symbolic default, then main. A chosen
# but missing ref fails closed at resolution, never silently changes the base.
_bureau_reuse_base_ref() {
  local wt="$1" configured valid default_ref
  configured=$(bureau_get '.repo.base_branch | select(type == "string") | select(test("[[:space:]]") | not)') || return 1
  valid=$(git -C "$wt" check-ref-format --branch "$configured" 2>/dev/null) || valid=""
  if [ -n "$configured" ] && [ "$valid" = "$configured" ]; then
    printf 'refs/remotes/origin/%s\n' "$configured"
  elif default_ref=$(git -C "$wt" symbolic-ref --quiet refs/remotes/origin/HEAD 2>/dev/null); then
    case "$default_ref" in refs/remotes/origin/*) ;; *) return 1 ;; esac
    git check-ref-format "$default_ref" >/dev/null 2>&1 || return 1
    printf '%s\n' "$default_ref"
  else
    [ "$?" = 1 ] || return 1
    printf 'refs/remotes/origin/main\n'
  fi
}

# _bureau_worktree_reuse_state <wt> <branch> <common> [expected-head]
# Read-only worktree predicate for re-acceptance. Fetch remote refs; only
# merge-only reuse needs a resolved base. Fetch/merge-tree may
# write Git metadata/objects, never HEAD, the index or worktree files.
# Sets BUREAU_REUSE_KIND/HEAD/ISSUE_HEAD/BASE_HEAD/BASE_REF on success. Unknown evidence
# fails closed, including Git without merge-tree --write-tree (Git 2.38+).
_bureau_worktree_reuse_state() {
  local wt="$1" branch="$2" common="$3" expected="${4:-}" top wt_common gitdir
  local head issue_head base_head="" base_ref="" commits commit parents merged tree kind key reason
  BUREAU_REUSE_KIND=""; BUREAU_REUSE_HEAD=""
  BUREAU_REUSE_ISSUE_HEAD=""; BUREAU_REUSE_BASE_HEAD=""; BUREAU_REUSE_BASE_REF=""
  [ -n "$branch" ] && [ -d "$wt" ] || return 1
  top=$(_bureau_physical "$(git -C "$wt" rev-parse --show-toplevel 2>/dev/null)")
  [ -n "$top" ] && [ "$top" = "$(_bureau_physical "$wt")" ] || return 1
  # Only a former worker with an explicit failure note may be reaccepted.
  # App adoption removes this note along with disposable registration.
  key=$(printf '%s' "$top" | shasum -a 256 | cut -d' ' -f1)
  reason=$(jq -er '.reason' "$common/bureau/preserved/$key.json" 2>/dev/null) || return 1
  case "$reason" in unfinished|interrupted|review-checkpoint) ;; *) return 1 ;; esac
  wt_common=$(git -C "$wt" rev-parse --git-common-dir 2>/dev/null) || return 1
  case "$wt_common" in /*) ;; *) wt_common="$wt/$wt_common" ;; esac
  [ "$(_bureau_physical "$wt_common")" = "$(_bureau_physical "$common")" ] || return 1
  gitdir=$(git -C "$wt" rev-parse --absolute-git-dir 2>/dev/null) || return 1
  [ "$(_bureau_physical "$gitdir")" != "$(_bureau_physical "$common")" ] || return 1
  # Exit-30 recovery needs the same identity proof when only the branch ref is ahead.
  if [ "${BUREAU_DROP_LOCAL_COMMITS:-0}" = 1 ] ||
    jq -e '.exit_code == 30' "$common/bureau/preserved/$key.json" >/dev/null 2>&1; then
    jq -e --arg ws "$wt" --arg branch "$branch" --arg issue "${BUREAU_CURRENT_ISSUE:-}" --arg gitdir "$gitdir" \
      '.workspace == $ws and .reset_branch == $branch and .issue == $issue and .git_dir == $gitdir and .reason == "unfinished" and .exit_code == 30' \
      "$common/bureau/preserved/$key.json" >/dev/null 2>&1 || return 1
  fi
  [ -z "$(git -C "$wt" status --porcelain --untracked-files=all 2>/dev/null || echo unreadable)" ] || return 1
  head=$(git -C "$wt" rev-parse --verify --quiet HEAD) || return 1
  [ -z "$expected" ] || [ "$head" = "$expected" ] || return 1
  git -C "$REPO_DIR" fetch origin --prune --quiet 2>/dev/null || return 1
  issue_head=$(git -C "$wt" rev-parse --verify --quiet "refs/remotes/origin/$branch^{commit}") || return 1
  if git -C "$wt" merge-base --is-ancestor "$head" "$issue_head" 2>/dev/null; then
    kind=on-origin
  elif [ "${BUREAU_DROP_LOCAL_COMMITS:-0}" = 1 ]; then
    kind="drop-local-commits"
  else
    kind="base-merges"
    base_ref=$(_bureau_reuse_base_ref "$wt") || return 1
    base_head=$(git -C "$wt" rev-parse --verify --quiet "$base_ref^{commit}") || return 1
    [ "$(git -C "$wt" branch --show-current)" = "$branch" ] || return 1
    git -C "$wt" rev-parse --verify --quiet MERGE_HEAD >/dev/null && return 1
    git -C "$wt" merge-base --is-ancestor "$issue_head" "$head" 2>/dev/null || return 1
    # The base's ordinary (including squash) commits are not our own changes.
    commits=$(git -C "$wt" rev-list "$issue_head..$head" --not "$base_head") || return 1
    [ -n "$commits" ] || return 1
    for commit in $commits; do
      parents=$(git -C "$wt" rev-list --parents -n 1 "$commit") || return 1
      # Exactly two parents, with the first-parent chain anchored at origin's
      # issue tip and every second parent on the pinned base. No octopus,
      # reversed-parent merge, unrelated merge or ordinary local commit.
      local parent_row=()
      read -r -a parent_row <<< "$parents"
      [ "${#parent_row[@]}" = 3 ] || return 1
      if [ "${parent_row[1]}" != "$issue_head" ]; then
        case $'\n'"$commits"$'\n' in *$'\n'"${parent_row[1]}"$'\n'*) ;; *) return 1 ;; esac
      fi
      git -C "$wt" merge-base --is-ancestor "${parent_row[2]}" "$base_head" 2>/dev/null || return 1
      merged=$(git -C "$wt" merge-tree --write-tree "${parent_row[1]}" "${parent_row[2]}" 2>/dev/null) || return 1
      tree=$(git -C "$wt" rev-parse --verify "$commit^{tree}") || return 1
      [ "$merged" = "$tree" ] || return 1
    done
  fi
  _bureau_reuse_unchanged "$wt" "$branch" "$head" "$issue_head" "$base_head" "$base_ref" || return 1
  BUREAU_REUSE_KIND="$kind"; BUREAU_REUSE_HEAD="$head"
  BUREAU_REUSE_ISSUE_HEAD="$issue_head"; BUREAU_REUSE_BASE_HEAD="$base_head"
  BUREAU_REUSE_BASE_REF="$base_ref"
}

# Recheck the pinned evidence after classification, without ever rolling back
# a writer's new commit. Callers that retain HEAD must fail rather than reset.
_bureau_reuse_unchanged() {
  local wt="$1" branch="$2" head="$3" issue_head="$4" base_head="$5" base_ref="${6:-}" expected observed
  local refs=(HEAD "refs/remotes/origin/$branch")
  expected=$(printf '%s\n' "$head" "$issue_head")
  if [ -n "$base_head" ]; then
    [ -n "$base_ref" ] || return 1
    refs+=("$base_ref")
    expected="$expected"$'\n'"$base_head"
  fi
  # One ref snapshot on either side of status, including HEAD. This also
  # leaves the established on-origin case independent of any base ref.
  observed=$(git -C "$wt" rev-parse "${refs[@]}" 2>/dev/null) || return 1
  [ "$observed" = "$expected" ] || return 1
  [ -z "$(git -C "$wt" status --porcelain --untracked-files=all 2>/dev/null || echo unreadable)" ] || return 1
  observed=$(git -C "$wt" rev-parse "${refs[@]}" 2>/dev/null) || return 1
  [ "$observed" = "$expected" ]
}

# The established on-origin case can reset without loss. The new merge-only
# case is an implement retry after an ordinary failure (22/23), and must retain
# HEAD through both worker preparation and the stage's checkout. Interruptions
# and unknown/legacy failure records require explicit recovery for this case.
_bureau_reaccept_clean_worktree() {
  local wt="$1" branch="$2" common="$3" stage="${4:-implement-pipeline.sh}" key
  _bureau_worktree_reuse_state "$wt" "$branch" "$common" || return 1
  if [ "$BUREAU_REUSE_KIND" = base-merges ]; then
    [ "$stage" = implement-pipeline.sh ] || return 1
    key=$(printf '%s' "$wt" | shasum -a 256 | cut -d' ' -f1)
    jq -e --arg ws "$wt" --arg branch "$branch" --arg issue "${BUREAU_CURRENT_ISSUE:-}" \
      '.workspace == $ws and .branch == $branch and .issue == $issue and .reason == "unfinished" and (.exit_code == 22 or .exit_code == 23)' \
      "$common/bureau/preserved/$key.json" >/dev/null 2>&1 || return 1
    echo "Re-accepted the clean preserved worktree $wt: HEAD ${BUREAU_REUSE_HEAD:0:12} is ahead only by verified clean merges of ${BUREAU_REUSE_BASE_REF#refs/remotes/}; retaining HEAD without reset or clean." >&2
  elif [ "$BUREAU_REUSE_KIND" = drop-local-commits ]; then
    echo "Re-accepted the clean preserved worktree $wt: BUREAU_DROP_LOCAL_COMMITS=1 authorizes the guarded reset of its exit-30 local commits." >&2
  else
    echo "Re-accepted the clean preserved worktree $wt: no uncommitted or untracked changes and HEAD ${BUREAU_REUSE_HEAD:0:12} is on origin/$branch, so the reset loses nothing; registered it as a disposable worker again." >&2
  fi
}

# Only a worker created and registered by Bureau may be reset. Merely residing
# under .worktrees is not ownership; pre-existing directories are rejected.
# A clean preserved non-spec worker can be reaccepted without loss.
reset_worktree() {
  local wt="$1" target_script="$2" target_branch="${3:-}" common registry key ref checkpoint retain_head="" reset_rc
  export BUREAU_RETAINED_MERGE_HEAD=""
  BUREAU_RESET_REFUSAL=""; BUREAU_RESET_REFUSAL_HOLDER=""; BUREAU_RESET_REFUSAL_BRANCH=""
  [ "${BUREAU_WORKSPACE_MODE:-current}" = disposable ] || { echo "ERROR: reset requires disposable worker mode" >&2; return 21; }
  [ -n "${BUREAU_RUN_ID:-}" ] || { echo "ERROR: reset requires an ownership claim" >&2; return 21; }
  wt=$(python3 -I -B -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve())' "$wt")
  BUREAU_RESET_REFUSAL_WORKTREE="$wt"
  # A check that a signal ended is no refusal: it leaves no trace on the ticket.
  python3 -I -B "$BUREAU_RUNTIME" --repo "$REPO_DIR" assert-owner --issue "${BUREAU_CURRENT_ISSUE:?missing issue claim}" --workspace "$wt" --run "$BUREAU_RUN_ID" \
    || { [ "$?" -gt 128 ] || BUREAU_RESET_REFUSAL=not-owner; return 21; }
  common=$(git -C "$REPO_DIR" rev-parse --git-common-dir)
  case "$common" in /*) ;; *) common="$REPO_DIR/$common" ;; esac
  registry="$common/bureau/workers"
  key=$(printf '%s' "$wt" | shasum -a 256 | cut -d' ' -f1)
  if [ -d "$wt" ] && [ -f "$registry/$key" ]; then
    [ "$(git -C "$wt" rev-parse --absolute-git-dir)" = "$(cat "$registry/$key")" ] || { BUREAU_RESET_REFUSAL=identity; echo "ERROR: worker identity changed" >&2; return 21; }
  fi
  # A retained worker stays subject to re-acceptance even if preparation died
  # after restoring registration but before the worker installed its cleanup.
  # Registered spec workers always reset to their committed phase checkpoint;
  # failure notes never authorize retaining their unfinished working tree.
  if [ -e "$wt" ] && { [ ! -f "$registry/$key" ] || { [ "$target_script" != spec-pipeline.sh ] && [ -f "$common/bureau/preserved/$key.json" ]; }; }; then
    if [ "$target_script" != spec-pipeline.sh ] && _bureau_reaccept_clean_worktree "$wt" "$target_branch" "$common" "$target_script"; then
      [ "$BUREAU_REUSE_KIND" != base-merges ] || retain_head="$BUREAU_REUSE_HEAD"
      mkdir -p "$registry"
      git -C "$wt" rev-parse --absolute-git-dir > "$registry/$key" || return 21
    else
      BUREAU_RESET_REFUSAL=unregistered
      echo "ERROR: refusing to reset unregistered worktree $wt" >&2
      printf 'Recovery report: python3 -I -B %q recovery-report --repo %q --ticket %q\n' \
        "${BUREAU_RUNTIME:-scripts/bureau-runtime.py}" "$REPO_DIR" "${BUREAU_CURRENT_ISSUE:-<ticket>}" >&2
      return 21
    fi
  fi
  if [ -n "$retain_head" ]; then
    free_branch_from_other_worktrees "$target_branch" "$wt" || return $?
    if ! _bureau_reuse_unchanged "$wt" "$target_branch" "$retain_head" "$BUREAU_REUSE_ISSUE_HEAD" "$BUREAU_REUSE_BASE_HEAD" "$BUREAU_REUSE_BASE_REF"; then
      rm -f "$registry/$key"
      BUREAU_RESET_REFUSAL=unregistered
      echo "ERROR: preserved worktree changed during re-acceptance; leaving it untouched" >&2
      return 21
    fi
    export BUREAU_RETAINED_MERGE_HEAD="$retain_head"
    # Keep the failure proof until normal completion/reset settles it. Mere
    # registration must never authorize resetting this retained HEAD later.
    rm -f "$common/bureau/ownership-halts/"*".$key" 2>/dev/null || true
    bureau_link_worktree_paths "$wt"
    return 0
  fi
  git -C "$REPO_DIR" fetch origin --prune --quiet || return 18
  ref=origin/main
  if [ "$target_script" = spec-pipeline.sh ]; then
    target_branch=""
    ref="origin/$(bureau_get '.repo.base_branch // "main"')"
    checkpoint=null
    if [ "${BUREAU_SPEC_CHECKPOINTS_DISABLED:-0}" != 1 ]; then
      if ! checkpoint=$(bureau_without_secrets python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-spec.py" --repo "$REPO_DIR" reset-target "$BUREAU_CURRENT_ISSUE" --specs-dir "$BUREAU_SPECS_DIR"); then
        echo 'WARN: spec checkpoint unavailable; using a fresh reset.' >&2
        export BUREAU_SPEC_FORCE_FRESH=1 BUREAU_SPEC_CHECKPOINTS_DISABLED=1
        checkpoint=null
      fi
    fi
    if [ "$checkpoint" != null ]; then
      target_branch=$(printf '%s' "$checkpoint" | jq -er '.branch') || return 21
      ref=$(printf '%s' "$checkpoint" | jq -er '.commit') || return 21
      free_branch_from_other_worktrees "$target_branch" "$wt" || return $?
      echo "Resetting spec worker to committed checkpoint $ref ($target_branch)"
    else
      export BUREAU_SPEC_FORCE_FRESH=1
    fi
  else
    [ -n "$target_branch" ] || return 12
    ref="origin/$target_branch"
    git -C "$REPO_DIR" rev-parse --verify "$ref" >/dev/null || return 12
    free_branch_from_other_worktrees "$target_branch" "$wt" || return $?
    bureau_guard_branch_reset "$target_branch" "$wt" "$target_script" || {
      reset_rc=$?
      if [ "$reset_rc" = 30 ] && [ -d "$wt" ]; then
        rm -f "$registry/$key"
        bureau_preserve_note "$wt" "$BUREAU_CURRENT_ISSUE" unfinished "$reset_rc" "$target_branch" || return 21
      fi
      return "$reset_rc"
    }
  fi
  if [ ! -d "$wt" ]; then
    git -C "$REPO_DIR" worktree add --detach "$wt" "$ref" --quiet || return 21
    mkdir -p "$registry"
    git -C "$wt" rev-parse --absolute-git-dir > "$registry/$key"
  fi
  git -C "$wt" checkout --detach --force "$ref" --quiet || return 21
  git -C "$wt" reset --hard "$ref" --quiet || return 21
  git -C "$wt" clean -fdx --quiet || return 21
  if [ -n "$target_branch" ]; then
    git -C "$wt" checkout -B "$target_branch" "$ref" --quiet || return 21
  fi
  # A registered, reset worker: whatever preserved it before and any halt left
  # for it are settled (bureau_preserve_note, bureau_ownership_trace).
  rm -f "$common/bureau/preserved/$key.json" "$common/bureau/ownership-halts/"*".$key" 2>/dev/null || true
  # `clean -fdx` above removed every ignored path; put the configured links back.
  bureau_link_worktree_paths "$wt"
}

# ── Ownership halts leave a trace (v3.1.0-rc.2) ─────────────────────────
# An exit 21 over ownership used to end the run with a line on stderr and
# nothing on the ticket: the ticket stayed in its state with lane-2, and a queue
# picked it again on every tick (an interrupted run's worktree,
# released but not dropped). The halt now sets needs-human (mark_needs_human,
# with its local hold when the label cannot be written) and posts one comment
# that names the worktree and the way back. A cancelled run writes nothing.

# bureau_preserve_note <worktree> <issue> <reason> [exit-code] [reset-branch] — record why <worktree> lost
# its disposable-worker registration (reason: interrupted, unfinished,
# review-checkpoint): the run, the ticket, its branch. reset_worktree's refusal
# reads it to name the owner. An ordinary reset removes it; retained merge-only
# preparation keeps it so registration alone cannot authorize a later reset.
# bureau-runtime.py writes the same record for an interrupted run.
bureau_preserve_note() {
  local wt="$1" issue="$2" reason="$3" code="${4:-null}" common key dir branch gitdir=""
  wt=$(python3 -I -B -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve())' "$wt") || return 1
  common=$(bureau_common_dir) || return 1
  key=$(printf '%s' "$wt" | shasum -a 256 | cut -d' ' -f1)
  dir="$common/bureau/preserved"
  branch=$(git -C "$wt" branch --show-current 2>/dev/null || true)
  if [ "$code" = 30 ]; then gitdir=$(git -C "$wt" rev-parse --absolute-git-dir) || return 1; fi
  mkdir -p "$dir" || return 1
  jq -n --arg run "${BUREAU_RUN_ID:-}" --arg issue "$issue" --arg ws "$wt" --arg branch "$branch" --arg reason "$reason" --argjson code "$code" \
    --arg gitdir "$gitdir" --arg reset_branch "${5:-$branch}" \
    '{run_id: $run, issue: $issue, workspace: $ws, branch: $branch, reason: $reason, exit_code: $code}
     + (if $code == 30 then {git_dir: $gitdir, reset_branch: $reset_branch} else {} end)' > "$dir/.$key.$$" \
    && mv -f "$dir/.$key.$$" "$dir/$key.json"
}

# _bureau_physical <dir> — <dir> with symlinks resolved; empty when it is empty or gone.
_bureau_physical() {
  [ -n "${1:-}" ] || return 0
  (cd "$1" 2>/dev/null && pwd -P) || true
}

# _bureau_shq <word> — <word> quoted for a shell command line in a comment.
_bureau_shq() {
  case "$1" in
    *"'"*) printf '%q' "$1" ;;
    *[!A-Za-z0-9_./:@%+=-]*|'') printf "'%s'" "$1" ;;
    *) printf '%s' "$1" ;;
  esac
}

# bureau_ownership_trace <issue> <stage> <worktree> <body> — needs-human on
# <issue> (mark_needs_human: the label, or a local hold and an alert when it
# cannot be written) and <body> as one comment. The comment goes out once per
# ticket and worktree ($common/bureau/ownership-halts/<issue>.<key>, removed
# when reset_worktree registers that worktree again): a label a human removed
# without the fix is set again on the next pick, the comment is not repeated.
# Writes nothing for a run the runtime marked interrupted. Returns 0 unless the
# ticket identifier is invalid or the git directory cannot be found.
bureau_ownership_trace() {
  local issue="$1" stage="$2" wt="$3" body="$4" common key dir label_rc=0
  [[ "$issue" =~ ^[A-Z][A-Z0-9_]*-[0-9]+$ ]] || { echo "bureau: not a ticket identifier: $issue" >&2; return 1; }
  common=$(bureau_common_dir) || return 1
  if [ -n "${BUREAU_RUN_ID:-}" ] \
     && jq -e '.interrupted == true' "$common/bureau/processes/$BUREAU_RUN_ID.json" >/dev/null 2>&1; then
    echo "  run $BUREAU_RUN_ID was cancelled — nothing written to $issue" >&2
    return 0
  fi
  key=$(printf '%s' "$wt" | shasum -a 256 | cut -d' ' -f1)
  dir="$common/bureau/ownership-halts"
  # A subshell: a Linear that stayed unusable ends mark_needs_human with 27
  # (the hold is on disk by then), and the halt keeps its own 21.
  ( mark_needs_human "$issue" "$stage" 21 ) || label_rc=$?
  if [ -f "$dir/$issue.$key" ]; then
    echo "  the halt comment for $wt is already on $issue — not posted again" >&2
    return 0
  fi
  if ( [ "$label_rc" != "$BUREAU_EXIT_LINEAR_UNUSABLE" ] || export _BUREAU_LINEAR_SINGLE_ATTEMPT=1
       post_comment "$issue" "<!-- bureau-ownership-halt: $key -->
$body" ); then
    [ "${BUREAU_DRY_RUN:-0}" = 1 ] || { mkdir -p "$dir" && : > "$dir/$issue.$key"; } || true
  else
    echo "  could not post the halt comment on $issue — the next halt tries again" >&2
  fi
  return 0
}

# bureau_reset_refusal_trace <issue> <stage> — after reset_worktree refused its
# worktree over ownership (BUREAU_RESET_REFUSAL): print why and the way back,
# and leave both on a ticket (bureau_ownership_trace). The ticket is the one
# whose run preserved the worktree when bureau_preserve_note recorded it, else
# <issue>. Without a record the trace goes to one ticket per worktree: a queue
# that shares its worktree between tickets labels the first ticket it hit it
# with, not every ticket it picks after.
bureau_reset_refusal_trace() {
  local issue="$1" stage="$2" wt="$BUREAU_RESET_REFUSAL_WORKTREE" repo="${REPO_DIR:-$PWD}" \
        common key note="" owner="" run="" reason="" branch="" target why steps drop marker traced \
        kind wt_common wt_gitdir own_common own text cmds alt hint
  [ -n "$BUREAU_RESET_REFUSAL" ] && [ -n "$wt" ] || return 0
  common=$(bureau_common_dir) || return 1
  key=$(printf '%s' "$wt" | shasum -a 256 | cut -d' ' -f1)
  [ ! -f "$common/bureau/preserved/$key.json" ] || note="$common/bureau/preserved/$key.json"
  if [ -n "$note" ] && [ "$BUREAU_RESET_REFUSAL" = unregistered ]; then
    owner=$(jq -r '.issue // empty' "$note" 2>/dev/null || true)
    run=$(jq -r '.run_id // empty' "$note" 2>/dev/null || true)
    reason=$(jq -r '.reason // empty' "$note" 2>/dev/null || true)
    [[ "$owner" =~ ^[A-Z][A-Z0-9_]*-[0-9]+$ ]] || owner=""
  fi
  target="${owner:-$issue}"
  steps="To resume, from \`$repo\`:"
  case "$BUREAU_RESET_REFUSAL" in
    unregistered|identity)
      # Where the worktree stands: a linked worktree of this repository (dropped
      # with git), the main checkout (never reset, never dropped), or anything
      # else (a plain directory, another repository). A plain directory under
      # .worktrees/ answers for the main checkout around it, hence the toplevel.
      kind=other
      if [ "$(_bureau_physical "$(git -C "$wt" rev-parse --show-toplevel 2>/dev/null)")" = "$(_bureau_physical "$wt")" ]; then
        wt_common=$(_bureau_physical "$(git -C "$wt" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)")
        wt_gitdir=$(_bureau_physical "$(git -C "$wt" rev-parse --absolute-git-dir 2>/dev/null)")
        own_common=$(_bureau_physical "$(git -C "$repo" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)")
        if [ -n "$wt_common" ] && [ "$wt_common" = "$own_common" ]; then
          if [ "$wt_gitdir" = "$wt_common" ]; then kind=main; else kind=linked; fi
        fi
      fi
      if [ "$kind" = main ]; then
        why="the worktree \`$wt\` is the repository's main checkout, which Bureau never resets or drops."
      elif [ "$BUREAU_RESET_REFUSAL" = unregistered ]; then
        why="the worktree \`$wt\` is not registered as a disposable Bureau worker, so Bureau will not reset it: it may hold work nobody saved."
        case "$reason" in
          interrupted) why="$why It was preserved when run \`$run\` of ${owner:-its ticket} was interrupted." ;;
          unfinished) why="$why It was preserved with the unfinished work of run \`$run\` of ${owner:-its ticket}." ;;
          review-checkpoint) why="$why It holds the checkpoint of a review of ${owner:-its ticket} that stopped before merge (run \`$run\`)." ;;
        esac
      else
        why="the worktree \`$wt\` is registered as a Bureau worker, but it now belongs to another Git checkout, so Bureau will not reset it."
      fi
      alt="Or keep the worktree and rerun with a new one instead (\`shepherd.sh --worktree DIR\`): a rerun on this worktree stops with exit 21 until it is dropped."
      case "$kind" in
        main)
          steps="$steps
1. Rerun with a worktree of its own (\`shepherd.sh --worktree DIR\` with DIR under \`.worktrees/\`, or no \`--worktree\` at all)." ;;
        other)
          steps="$steps
1. It is no worktree of this repository: save anything you want from it, then move it away, or delete it once nothing in it is needed.
   $alt" ;;
        linked)
          # The branch: `git branch -D` only for one that was never pushed and
          # has no commits of its own (the spec stage's fresh branch, whose name
          # a rerun needs again). Commits on no remote are pushed, never deleted
          # (an implement stage whose final push failed leaves finished work);
          # a branch origin has needs no deletion (the rerun's checkout -B).
          branch=$(git -C "$wt" branch --show-current 2>/dev/null || true)
          drop="git worktree remove --force $(_bureau_shq "$wt")"
          text="Save anything you want from the worktree, then drop it:"; cmds="$drop"; hint="$alt"
          if [ -z "$branch" ] || [ "$branch" = main ] || [ "$branch" = master ]; then
            :
          elif git -C "$wt" rev-parse --verify --quiet "refs/remotes/origin/$branch" >/dev/null 2>&1; then
            own=$(git -C "$wt" rev-list --count "refs/remotes/origin/$branch..HEAD" 2>/dev/null || echo 1)
            if [ "$own" = 0 ]; then
              hint="Its branch \`$branch\` is on origin; deleting it is not needed: the rerun's \`git checkout -B\` resets it. $alt"
            else
              text="Its branch \`$branch\` has $own commit(s) that are not on origin/$branch: push them (or keep them on another branch), then save anything else you want from the worktree and drop it:"
              cmds="git push origin $(_bureau_shq "$branch")
$drop"
              hint="Deleting \`$branch\` is not needed: the rerun's \`git checkout -B\` resets it to origin/$branch. $alt"
            fi
          else
            own=$(git -C "$wt" rev-list --count HEAD --not --remotes 2>/dev/null || echo 1)
            if [ "$own" = 0 ]; then
              text="Save anything you want from the worktree, then drop it and its local branch \`$branch\`, which was never pushed and has no commits of its own:"
              cmds="$drop
git branch -D $(_bureau_shq "$branch")"
            else
              # The rerun creates a branch of this name again: kept, renamed.
              text="Its local branch \`$branch\` has $own commit(s) that are on no remote: push them, save anything else you want from the worktree and drop it, then keep the branch as \`$branch-saved\`, since the rerun creates \`$branch\` again:"
              cmds="git push -u origin $(_bureau_shq "$branch")
$drop
git branch -m $(_bureau_shq "$branch") $(_bureau_shq "$branch-saved")"
            fi
          fi
          steps="$steps
1. $text
   \`\`\`sh
$(printf '%s\n' "$cmds" | sed 's/^/   /')
   \`\`\`
   $hint" ;;
      esac
      ;;
    held-branch)
      why="branch \`$BUREAU_RESET_REFUSAL_BRANCH\` is checked out in another worktree, \`$BUREAU_RESET_REFUSAL_HOLDER\`, so Bureau will not take it for \`$wt\`."
      steps="$steps
1. Finish or save the work in \`$BUREAU_RESET_REFUSAL_HOLDER\`, then free the branch there (or drop that checkout once nothing in it is needed):
   \`\`\`sh
   git -C $(_bureau_shq "$BUREAU_RESET_REFUSAL_HOLDER") switch --detach
   \`\`\`"
      ;;
    not-owner)
      why="this run (\`${BUREAU_RUN_ID:-}\`) no longer owns $issue and the worktree \`$wt\`, so it stopped before touching the worktree."
      steps="$steps
1. Find the run that holds them (\`python3 scripts/bureau-runtime.py status\`); release it only once it has stopped."
      ;;
    *) return 0 ;;
  esac
  steps="$steps
2. Remove \`needs-human\` from $target and rerun."
  printf '%s\n%s\n' "$why" "$steps" | sed 's/^/  /' >&2
  # Without a record, one ticket per worktree carries the halt.
  if [ -z "$owner" ] && [ "$BUREAU_RESET_REFUSAL" != held-branch ]; then
    for marker in "$common/bureau/ownership-halts/"*".$key"; do
      [ -f "$marker" ] || continue
      traced=${marker##*/}; traced=${traced%".$key"}
      if [ "$traced" != "$target" ]; then
        echo "  the halt for this worktree is on $traced — nothing written to $target" >&2
        return 0
      fi
    done
  fi
  bureau_ownership_trace "$target" "$stage" "$wt" "🛑 Bureau halt (exit 21, ownership-conflict) in \`$stage\`: $why

$steps"
}
# ── End of ownership halts ──────────────────────────────────────────────

# restore_worktree_deps <worktree> — put node_modules back after reset_worktree's
# `clean -fdx`, for a Node project. Returns 0 when there is nothing to do or the
# dependencies are in place, 24 (environment-blocked) when they could not be
# restored. The stages call it after their own checkout and merge of
# origin/main (both can change the manifests) as `|| exit 24`.
#
# Carried over from an installation. `clean -fdx` removes ignored files,
# node_modules included, and nothing installed them again: the review stage's
# build check ran without dependencies every time, the build was red, and the
# red build turned four unanimous APPROVEs into REQUEST_CHANGES. npm retains
# its clone/staged-install path below. pnpm and Yarn Classic use the sibling
# helper: offline, frozen, without lifecycle scripts, in the actual worktree
# so relative workspace links resolve correctly. Neither clones node_modules.
#
# Security, each point a review finding in installation B:
#   - `npm ci --ignore-scripts`, never without: otherwise the lifecycle scripts
#     of the packages a PR lists run before anyone has reviewed the PR, on a
#     machine with .env access.
#   - A node_modules the branch tracks, or one that is a symlink, is discarded:
#     `clean -fdx` does not remove tracked files, and a symlink could point the
#     build at PR-supplied binaries. The `! -L` in the stamp check is the guard
#     that carries; the removals are depth.
#   - The stamp (SHA-256 of package.json + package-lock.json) lives in the
#     shared .git, where no PR content can write, and so does the npm log.
#
# Correctness:
#   - Fresh, not just present: the stamp is compared on every call, so a call
#     after the final checkout picks up a lock file the branch changed.
#   - Clone only on identical manifests (from the main checkout, copy-on-write
#     where APFS allows); otherwise npm ci. Never a symlink to the main
#     checkout's node_modules (Turbopack rejects it).
#   - Mounted atomically: built next to the target, then renamed. A half-filled
#     node_modules made builds fail with internal errors instead of a clear one.
#   - Never in the main checkout itself: there node_modules is the clone source.
#   - Paths come from `git rev-parse --git-common-dir`, not $REPO_DIR: a stage
#     sets REPO_DIR to its own worktree.
#   - Why 24 and not 0: with 0 the stage ran on, built red, and a registry
#     outage became a REQUEST_CHANGES on code that was never the problem.
restore_worktree_deps() {
  local wt="$1"
  local common main_repo stampdir stamp tmp want have src_want tracked log attempt reason

  [ -f "$wt/package.json" ] || return 0
  if [ -f "$wt/pnpm-lock.yaml" ] || [ -f "$wt/yarn.lock" ]; then
    # Filter before Python starts: its Git and package-manager children must
    # inherit the same default/clean boundary as other branch-controlled code.
    bureau_untrusted_env python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-worktree-deps.py" "$wt"
    return $?
  fi
  [ -f "$wt/package-lock.json" ] || return 0
  command -v shasum >/dev/null 2>&1 || return 0

  common=$(git -C "$wt" rev-parse --git-common-dir 2>/dev/null) || return 0
  case "$common" in
    /*) : ;;
    *)  common=$(cd "$wt" && cd "$common" 2>/dev/null && pwd) || return 0 ;;
  esac
  [ -d "$common" ] || return 0
  main_repo=$(dirname "$common")
  [ "$main_repo" = "$wt" ] && return 0
  stampdir="$common/bureau-deps"
  stamp="$stampdir/$(printf "%s" "$wt" | shasum -a 256 | cut -d" " -f1)"
  tmp="$wt/.nm.tmp"

  # Both manifests: package.json carries overrides and resolutions the lock
  # file does not show.
  want=$(cat "$wt/package.json" "$wt/package-lock.json" 2>/dev/null | shasum -a 256 | cut -d" " -f1)
  [ -n "$want" ] || return 0

  # `grep -c`, not `grep -q`: -q closes the pipe early, `git ls-files` gets
  # SIGPIPE, and under pipefail the condition is always false. `$` is needed
  # for a tracked symlink, which ls-files lists without a slash. Case-insensitive
  # because macOS folds NODE_MODULES onto the same path.
  tracked=$(git -C "$wt" ls-files 2>/dev/null | grep -ciE '^node_modules(/|$)' || true)
  tracked=$(bureau_number worktree.tracked_node_modules "$tracked" 1 0 9999999999)
  if [ "${tracked:-0}" -gt 0 ]; then
    echo "  WARNING: node_modules is tracked in the branch — discarded (not trusted)."
    rm -rf "$wt/node_modules"
  fi
  mkdir -p "$stampdir" 2>/dev/null
  if [ -L "$wt/node_modules" ]; then
    echo "  WARNING: node_modules is a symlink — discarded (not trusted)."
    rm -f "$wt/node_modules"
  fi

  if [ -d "$wt/node_modules" ] && [ ! -L "$wt/node_modules" ] && [ -f "$stamp" ]; then
    have=$(cat "$stamp" 2>/dev/null)
    if [ "$have" = "$want" ]; then
      echo "  Dependencies: unchanged, skipped"
      return 0
    fi
  fi

  rm -rf "$tmp"

  if [ -d "$main_repo/node_modules" ] && [ -f "$main_repo/package.json" ] && [ -f "$main_repo/package-lock.json" ]; then
    src_want=$(cat "$main_repo/package.json" "$main_repo/package-lock.json" 2>/dev/null | shasum -a 256 | cut -d" " -f1)
    if [ "$src_want" = "$want" ]; then
      if cp -Rc "$main_repo/node_modules" "$tmp" 2>/dev/null || cp -R "$main_repo/node_modules" "$tmp" 2>/dev/null; then
        rm -rf "$wt/node_modules"
        if mv "$tmp" "$wt/node_modules" 2>/dev/null; then
          printf "%s" "$want" > "$stamp" 2>/dev/null
          echo "  Dependencies: cloned from the main checkout"
          return 0
        fi
      fi
      rm -rf "$tmp"
    fi
  fi

  if command -v npm >/dev/null 2>&1; then
    # `npm ci` reads package.json from its working directory; a --prefix alone
    # does not do that.
    mkdir -p "$tmp"
    cp "$wt/package.json" "$wt/package-lock.json" "$tmp/" 2>/dev/null
    log="$stamp.npm-ci.log"
    attempt=1
    while [ "$attempt" -le 2 ]; do
      # Reset per attempt, so message and log describe the same, last attempt.
      reason="npm ci"
      if ( cd "$tmp" && npm ci --ignore-scripts --no-audit --no-fund ) >"$log" 2>&1 \
         && [ -d "$tmp/node_modules" ]; then
        rm -rf "$wt/node_modules"
        if mv "$tmp/node_modules" "$wt/node_modules" 2>>"$log"; then
          printf "%s" "$want" > "$stamp" 2>/dev/null
          rm -rf "$tmp"
          echo "  Dependencies: installed with npm ci --ignore-scripts"
          return 0
        fi
        reason="mounting node_modules"
      fi
      # One retry: the usual cause is a registry hiccup, gone the second time.
      attempt=$((attempt + 1))
    done
    echo "  $reason failed ($((attempt - 1)) attempts) — last lines:"
    tail -n 20 "$log" 2>/dev/null | sed "s/^/    | /"
    rm -rf "$tmp"
  fi

  # A node_modules left here is stale by the stamp: remove it rather than build
  # green on the wrong dependencies.
  rm -rf "$wt/node_modules"
  echo "  Dependencies: COULD NOT be restored — stopping (environment-blocked)"
  return 24
}

# ── Worktree links (repo.worktree_links) ──────────────────────────────
# bureau_link_worktree_paths <worktree> — after reset_worktree's `clean -fdx`,
# symlink each path listed in `repo.worktree_links` (for example `[".venv"]`)
# from the main checkout into the stage worktree. `clean -fdx` removes every
# ignored path, a Python virtualenv included, and the agents' own commands
# (`.venv/bin/python -m pytest` from a spec) then fail in every stage. This is
# the Python counterpart of restore_worktree_deps, carried over from
# installation A, which linked `.venv` by hand after the reset.
# Nothing is configured by default, and then nothing happens.
#
# A link is only made when it cannot hurt; otherwise the path is skipped with
# one warning line, and the stage runs on as it would without the link:
#   - the entry is a plain relative path: not absolute, no `.`, `..` or empty
#     component, not inside `.git`;
#   - it is not a .env file: no component starts with `.env` (any case), of the
#     entry or of its resolved path in the main checkout (the doctor's
#     env_path), and, for a directory, no name anywhere below it does — a search
#     that fails refuses the link (the doctor's env_inside runs the same search);
#   - the branch tracks nothing at that path (a tracked path is the PR's own);
#   - its parent directory exists in the worktree and resolves inside it (a
#     tracked symlink as parent would put the link outside the worktree);
#   - the path exists in the main checkout;
#   - the worktree's gitignore ignores it AS A SYMLINK: an untracked link makes
#     the worktree dirty, the worker then preserves it and the next reset stops
#     with 21. A directory-only pattern (`.venv/`) does not match a symlink;
#     list `.venv` without the slash. Asked before the link exists, git answers
#     for a non-directory, which is what the link will be;
#   - nothing but an older link sits at that path: a link is replaced, a real
#     file or directory is never touched.
# The next `clean -fdx` removes the link, never its target. The link points at
# the main checkout's own copy, so what an agent installs into it changes the
# main checkout too. Never in the main checkout itself. Always returns 0.
bureau_link_worktree_paths() {
  local wt="$1" cfg="${BUREAU_CONFIG:-}" list line common main wt_phys
  [ -n "$cfg" ] && [ -f "$cfg" ] || return 0
  # One line per entry: "=path" for a usable string, "!…" for anything else.
  list=$(jq -r '
    (.repo.worktree_links // []) as $l
    | if ($l | type) != "array" then "!type"
      else $l[] | if type != "string" then "!entry"
                  elif test("\n") then "!entry"
                  else "=" + . end
      end' "$cfg" 2>/dev/null) || {
    echo "  WARNING: repo.worktree_links could not be read — no links made."
    return 0
  }
  [ -n "$list" ] || return 0
  wt_phys=$(cd "$wt" 2>/dev/null && pwd -P) || return 0
  common=$(git -C "$wt" rev-parse --git-common-dir 2>/dev/null) || return 0
  case "$common" in /*) ;; *) common="$wt/$common" ;; esac
  # A bare repository has no main checkout; its parent directory is not one.
  if [ "$(git --git-dir="$common" rev-parse --is-bare-repository 2>/dev/null)" = true ]; then
    echo "  WARNING: repo.worktree_links: the repository is bare, so there is no main checkout to link from — no links made."
    return 0
  fi
  main=$(cd "$common/.." 2>/dev/null && pwd -P) || return 0
  # A git directory kept elsewhere (--separate-git-dir): its parent is not the main checkout.
  if [ "$(cd "$common" 2>/dev/null && pwd -P)" != "$main/.git" ]; then
    echo "  WARNING: repo.worktree_links: the git directory is not inside the main checkout (--separate-git-dir), so there is no main checkout to link from — no links made."
    return 0
  fi
  [ "$main" = "$wt_phys" ] && return 0
  while IFS= read -r line; do
    case "$line" in
      '!type')  echo "  WARNING: repo.worktree_links must be a list of paths — no links made."; return 0 ;;
      '!entry') echo "  WARNING: repo.worktree_links: an entry is not a one-line string — skipped." ;;
      =*)       _bureau_link_worktree_path "$wt_phys" "$main" "${line#=}" ;;
    esac
  done <<EOF
$list
EOF
  return 0
}

_bureau_link_worktree_path() {
  local wt="$1" main="$2" p="$3" parent parent_phys tracked target envfile
  while :; do case "$p" in */) p="${p%/}" ;; *) break ;; esac; done
  case "$p" in
    ''|/*) echo "  WARNING: worktree link '$3' skipped: not a relative path."; return 0 ;;
  esac
  case "/$(printf '%s' "$p" | tr '[:upper:]' '[:lower:]')/" in
    */../*|*/./*|*//*|*/.git/*)
      echo "  WARNING: worktree link '$3' skipped: '.', '..', '.git' and empty components are not allowed."; return 0 ;;
  esac
  # Never a .env file: any component starting with `.env` in any case (.env,
  # .env.local, .envrc) — of the entry, or of its fully resolved path in the
  # main checkout (`alias/key` with `alias -> .envdir` resolves through one).
  # The link would put the main checkout's secrets into every stage worktree,
  # where code from the branch runs; the reset keeps them out otherwise, and the
  # stages read .env from the main checkout. Same rule as env_path in
  # bureau-doctor.py, which reports such an entry as an error.
  case "/$(printf '%s' "$p" | tr '[:upper:]' '[:lower:]')" in
    */.env*) echo "  WARNING: worktree link '$p' skipped: a .env file holds the main checkout's secrets and must not reach a stage worktree."; return 0 ;;
  esac
  # The resolved path, relative to the main checkout (a target outside it keeps
  # the components after the common part); prints its first .env* component.
  target=$(python3 -I -B -c '
import os, sys
main = os.path.realpath(sys.argv[1])
rel = os.path.relpath(os.path.realpath(os.path.join(sys.argv[1], sys.argv[2])), main)
print(next((c for c in rel.split(os.sep) if c not in ("", ".", "..") and c.lower().startswith(".env")), ""))' "$main" "$p" 2>/dev/null) || {
    echo "  WARNING: worktree link '$p' skipped: its target in the main checkout could not be resolved."; return 0
  }
  if [ -n "$target" ]; then
    echo "  WARNING: worktree link '$p' skipped: it resolves through a .env file or directory ($target) in the main checkout, whose secrets must not reach a stage worktree."; return 0
  fi
  # Nor a directory that holds one anywhere below it: a .env* name (any case),
  # links followed; the search stops at the first hit. A search that fails (an
  # unreadable subdirectory; with GNU find also a link loop, which the BSD find
  # of macOS skips) refuses the link: what it did not see can hold a .env. The
  # search matches names: a link under another name that points at a .env file
  # is not found. env_inside in bureau-doctor.py runs the same find and
  # reports both cases as errors.
  if [ -d "$main/$p" ]; then
    if ! envfile=$(find -L "$main/$p" -mindepth 1 -iname '.env*' -print -quit 2>/dev/null); then
      echo "  WARNING: worktree link '$p' skipped: the directory could not be searched completely for .env files."; return 0
    fi
    if [ -n "$envfile" ]; then
      echo "  WARNING: worktree link '$p' skipped: the directory holds a .env file (${envfile#"$main/"}) whose secrets must not reach a stage worktree."; return 0
    fi
  fi
  # `grep -c`, not `grep -q`: -q closes the pipe early and pipefail turns the
  # SIGPIPE of ls-files into a false "not tracked".
  tracked=$(git -C "$wt" --literal-pathspecs ls-files -- "$p" 2>/dev/null | grep -c . || true)
  tracked=$(bureau_number worktree.tracked_link_paths "$tracked" 1 0 9999999999)
  if [ "${tracked:-0}" -gt 0 ]; then
    echo "  WARNING: worktree link '$p' skipped: the branch tracks that path."; return 0
  fi
  # The parent by string slicing, not `dirname`: an entry may start with `-`,
  # which `dirname` reads as an option (and then fails the worker under set -e).
  case "$p" in */*) parent="${p%/*}" ;; *) parent=. ;; esac
  parent_phys=$(cd "$wt/$parent" 2>/dev/null && pwd -P) || {
    echo "  WARNING: worktree link '$p' skipped: '$parent' does not exist in the worktree."; return 0
  }
  case "$parent_phys/" in
    "$wt"/*) ;;
    *) echo "  WARNING: worktree link '$p' skipped: '$parent' leads outside the worktree."; return 0 ;;
  esac
  # Inside the worktree but through a symlink: git refuses to look beyond it.
  if [ "$parent" != . ] && [ "$parent_phys" != "$wt/$parent" ]; then
    echo "  WARNING: worktree link '$p' skipped: '$parent' runs through a symlink in the worktree."; return 0
  fi
  if [ ! -e "$main/$p" ]; then
    echo "  WARNING: worktree link '$p' skipped: it does not exist in the main checkout."; return 0
  fi
  # --no-index: tracking is checked above with a literal path; without it,
  # check-ignore reads the argument as a pathspec against the index, and `[ab]`
  # would count as tracked because the branch tracks `a`.
  if ! git -C "$wt" check-ignore -q --no-index -- "$p" 2>/dev/null; then
    echo "  WARNING: worktree link '$p' skipped: not ignored as a symlink (it would leave the worktree dirty). A pattern with a trailing slash matches directories only; add '$p' without it to .gitignore."
    return 0
  fi
  if [ -e "$wt/$p" ] && [ ! -L "$wt/$p" ]; then
    echo "  WARNING: worktree link '$p' skipped: a real file or directory is in the way; it is left alone."; return 0
  fi
  if ln -sfn -- "$main/$p" "$wt/$p" 2>/dev/null && [ "$(readlink "$wt/$p")" = "$main/$p" ]; then
    echo "  Linked $p from the main checkout"
  else
    echo "  WARNING: worktree link '$p' could not be made."
  fi
  return 0
}
# ── End of worktree links ─────────────────────────────────────────────

# A red build pulls the verdict down — but it NEVER softens a BLOCK.
#
# The review stage used to fold the build result in with one unconditional line:
# `[ "$BUILD_OK" = false ] && VERDICT="REQUEST_CHANGES"`. A build is also red for
# reasons that have nothing to do with the code — missing dependencies in the
# worktree, no network, a broken stub — and in that case a BLOCK lost its
# escalation: the finding stayed in the review text while the ticket went into
# ordinary rework without `needs-human`. That happened in a live installation
# and was logged there as CRITICAL.
#
# The table is fail-closed: what it does not know becomes BLOCK. An unknown verdict
# is a fault in the caller, and a fault in the caller must not reach a merge.
apply_build_failure() {
  case "${1:-}" in
    BLOCK)                   echo "BLOCK" ;;
    APPROVE|REQUEST_CHANGES) echo "REQUEST_CHANGES" ;;
    *)                       echo "BLOCK" ;;
  esac
}

# review_convergence <merger result> <BUG|MINOR> [reason]: validated verdict or reason.
# A consistent deferred findings list can discharge REQUEST_CHANGES only when
# every required fix exactly matches a nonblank deferred finding message. An empty
# list cannot explain it. BLOCK, CRITICAL, security and acceptance always survive.
# The original provider object is never rewritten (including its receipt digest).
review_convergence() {
  local result verdict
  result=$(parse_claude_json "$1" '.')
  verdict=$(printf '%s' "$result" | jq -r --arg floor "$2" --arg mode "${3:-}" --argjson adr_index "${BUREAU_REVIEW_ADR_REFS:-null}" '
    def decision($verdict; $reason): if $mode == "reason" then $reason else $verdict end;
    def counted($n; $one; $many): "\($n) \(if $n == 1 then $one else $many end)";
    def count: type == "number" and . >= 0 and . <= 999999999 and . == floor;
    def strings: type == "array" and all(.[]; type == "string");
    def adr_refs_valid:
      $adr_index == null or (has("adr_refs") | not) or
      (.adr_refs | type == "array" and all(.[]; type == "string" and (. as $ref | $adr_index | index($ref) != null)));
    # Configuration annotations belong to the human merge. Exclude them before
    # validation/counting so even the empty-findings rules stay unchanged.
    (if type == "object" and (.findings | type == "array") then
       .findings |= map(select(type != "object" or .class != "AGENT_CONFIG"))
     else . end)
    | if type != "object" then decision("BLOCK"; "invalid merger result")
    elif .verdict == "BLOCK" then decision("BLOCK"; "provider BLOCK verdict")
    elif ((.verdict == "APPROVE" or .verdict == "REQUEST_CHANGES")
          and (.bugs | count) and (.security_issues | count)
          and (.missing_acceptance | strings) and (.fixes_needed | strings)
          and (.summary | type == "string") and (.comment | type == "string")
          and (.findings | type == "array" and all(.[];
            type == "object" and (.file | type == "string") and (.line | count)
            and (.msg | type == "string") and adr_refs_valid and
            (.class == "CRITICAL" or .class == "BUG" or .class == "MINOR" or .class == "SKIP")))) | not
      then decision("BLOCK"; "invalid merger result")
    elif any(.findings[]; .class == "CRITICAL") then decision("BLOCK"; "CRITICAL findings")
    elif .bugs != ([.findings[] | select(.class == "BUG")] | length) then decision("BLOCK"; "bug-count mismatch")
    elif (.findings | length) == 0 and (.fixes_needed | length) > 0 then decision("BLOCK"; "required fixes without findings")
    elif .security_issues > 0 or (.missing_acceptance | length) > 0 then decision("REQUEST_CHANGES";
      ([if .security_issues > 0 then counted(.security_issues; "security issue"; "security issues") else empty end,
        if (.missing_acceptance | length) > 0 then counted((.missing_acceptance | length); "unresolved acceptance gap"; "unresolved acceptance gaps") else empty end] | join(" and ")))
    elif any(.findings[]; .class == "BUG" or (.class == "MINOR" and $floor == "MINOR")) then decision("REQUEST_CHANGES"; "validated findings at floor \($floor)")
    elif $floor != "BUG" and $floor != "MINOR" then decision("BLOCK"; "invalid severity floor")
    elif ([.findings[] | select(.class == "SKIP" or (.class == "MINOR" and $floor == "BUG")) | .msg]) as $deferred
      | any(.fixes_needed[]; . as $fix | (test("\\S") and any($deferred[]; . == $fix)) | not)
      then decision("REQUEST_CHANGES"; "unmatched required fixes")
    elif .verdict == "REQUEST_CHANGES" and (.findings | length) == 0 then decision("REQUEST_CHANGES"; "provider REQUEST_CHANGES with no findings")
    else "APPROVE" end' 2>/dev/null) || verdict=BLOCK
  if [ "${3:-}" = reason ]; then
    # Approval is the unchanged final branch; parse failures use its BLOCK fallback.
    case "$verdict" in
      APPROVE) verdict="validated findings at floor $2" ;;
      BLOCK|"") verdict="invalid merger result" ;;
    esac
  fi
  printf '%s\n' "${verdict:-BLOCK}"
}

# review_counts reads the structured round markers first. Unmarked historical
# Changes Requested comments retain their old meaning. Never rename that header:
# implement also uses it to fetch feedback. Repeated markers (approval/gate reuse)
# count once. Only Bureau review headers with a terminal, unquoted metadata line
# qualify; prose examples and fenced/quoted markers are ignored. Run-binding
# footers are ignored entirely. Malformed Bureau
# metadata still fails closed through the caller's exit 27.
review_counts() {
  jq -ce '
    # Track Markdown fences (including longer/nested-looking fence examples).
    # Quoted and indented markers never match the column-zero metadata line.
    def prose_lines:
      reduce .[] as $line ({fence: "", width: 0, lines: []};
        ($line | [capture("^ {0,3}(?<fence>`{3,}|~{3,})(?<tail>.*)$")]) as $m
        | if .fence != "" then
            if ($m | length) > 0 and ($m[0].fence[0:1] == .fence)
                and ($m[0].fence | length) >= .width and ($m[0].tail | test("^ *$"))
            then .fence = "" | .width = 0 else . end
          elif ($m | length) > 0 then .fence = $m[0].fence[0:1] | .width = ($m[0].fence | length)
          else .lines += [$line] end) | .lines;
    if type != "array" or any(.[]; (.body | type) != "string") then error("comments") else . end
    | [ .[] | .body as $body
        | ($body | split("\n")) as $lines
        | ($lines[0] | test("^(🔄 |## )?Code Review.*Changes Requested")) as $legacy
        | ($legacy or ($lines[0] | test("^(Code review round [1-9][0-9]* started\\.$|[✅⏳🛑🚫] Code review \\*\\*(APPROVED|BLOCKED)\\*\\*)"))) as $owned
        | ($lines | prose_lines | map(select(startswith("<!-- bureau-review-run:") | not))
            | map(select(test("\\S"))) | last // "") as $last
        # Text after a closed comment makes it an inline example, even below a
        # Bureau header. An incomplete standalone metadata line still fails closed.
        | if $owned and ($last | startswith("<!-- bureau-review-round:") and (test("-->\\s*\\S") | not)) then
            ($last
              | [capture("^<!-- bureau-review-round: round=(?<round>[1-9][0-9]{0,5})(?: verdict=(?<verdict>APPROVE|REQUEST_CHANGES|BLOCK))? -->$")]) as $m
            | if ($m | length) != 1 then error("round marker") else $m[0] | .round |= tonumber end
          elif $legacy then {legacy: true}
          else empty end ]
    | ([.[] | select(.legacy)] | length) as $legacy
    | {cycles: ($legacy + ([.[] | select(.verdict == "REQUEST_CHANGES") | .round] | unique | length)),
       rounds: ([ $legacy, (.[] | select(.round) | .round) ] | max)}'
}

# Optional metadata only; a failed sink cannot change a verdict or stage exit.
bureau_review_evidence() {
  [ "${BUREAU_DRY_RUN:-0}" != 1 ] || return 0
  if [ -f "${REVIEW_TMP:-}/merge-metadata.json" ]; then
    set -- --merge-metadata "$REVIEW_TMP/merge-metadata.json" "$@"
    [ ! -f "$REVIEW_TMP/merged.json" ] || set -- --merge-result "$REVIEW_TMP/merged.json" "$@"
  fi
  ( bureau_without_secrets python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-evidence.py" --repo "$PWD" \
      --round "$REVIEW_ROUND" --min-severity "$BUREAU_REVIEW_MIN_SEVERITY" "$@" ) || true
  return 0
}

# A trusted shell rule, never model prose, marks a cap or a red shell gate.
bureau_outcome_signal() {
  [ "${BUREAU_DRY_RUN:-0}" != 1 ] || return 0
  if [ "$1" = review_capped ]; then bureau_ticket_reason "${BUREAU_CURRENT_ISSUE:-${ISSUE:-}}" review_capped 25; fi
  ( bureau_without_secrets python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-evidence.py" --repo "$PWD" --signal "$1" ) || true
  return 0
}

# decide_review_verdict <verdict> <security_issues> <security_critical> <build_ok> <cycles> <max_cycles> [round max_rounds]
#   → the final verdict on the first line, then one line per rule that changed or
#     qualified it. At most one line carries a reason: the rule that turned the verdict
#     into BLOCK (every escalating rule runs only while the verdict is not BLOCK yet), so a
#     BLOCK the merger gave itself keeps its own reason. Line format: "<rule><US><reason for the escalation log><US><text for the review>", fields
#     split by the ASCII unit separator (\037): a tab is whitespace to `read`, and two
#     tabs around an empty reason would collapse into one.
#
# The review stage's verdict rules as one ordered decision. The order is the behaviour:
#   1. verdict   anything but APPROVE, REQUEST_CHANGES or BLOCK is BLOCK.
#   2. security  the merged review's security_issues must be a count (a non-negative
#                integer). Missing, negative or anything else is BLOCK: an unreadable
#                count is not "none" (it used to read as 0,
#                so the floor did nothing exactly when the review was unreliable).
#   3. critical  the security specialist's own count of CRITICAL findings above 0 is BLOCK,
#                whatever verdict the merger chose. The merger's rules already say "any
#                CRITICAL security finding → BLOCK", and a merger once gave a CRITICAL
#                option injection a REQUEST_CHANGES header; this holds the rule without
#                trusting the merger. The specialist's JSON is unvalidated free text, so an
#                unreadable count is noted in the review, not escalated.
#   4. floor     any security finding means never APPROVE: APPROVE → REQUEST_CHANGES. A
#                non-critical security bug goes into rework like any other bug.
#   5. build     a build that is not green folds through apply_build_failure (BLOCK stays
#                BLOCK). The review text says the pipeline cannot tell a red build caused by
#                the code from one caused by the environment.
#   6. semgrep   an enabled blocking receipt lowers APPROVE to REQUEST_CHANGES.
#                Unavailable/not-measured holds too; BLOCK stays BLOCK.
#   7. secrets   added branch secrets or a not-measured scan prevent APPROVE,
#                independently of optional scanners. Existing BLOCK stays BLOCK.
#   8. cap       last, so it also sees a REQUEST_CHANGES the build fold produced: at or past
#                max_review_cycles it escalates to BLOCK. It used to run before the fold, so
#                "reviewers approve, build red" never met the cap and went round forever
#                in an installation. A cycle count or cap that is not a count
#                escalates too.
decide_review_verdict() {
  local verdict="${1:-}" sec="${2:-}" crit="${3:-}" build_ok="${4:-}" cycles="${5:-}" max="${6:-}"
  local notes="" sep=$'\037' before sec_count="" crit_count cycles_count max_count reason
  local round="${7:-}" max_rounds="${8:-}" round_count rounds_limit

  case "$verdict" in
    APPROVE|REQUEST_CHANGES|BLOCK) ;;
    *) notes+="verdict${sep}review verdict unreadable${sep}VERDICT UNREADABLE: the review gave '$(_review_shown "$verdict")', not APPROVE, REQUEST_CHANGES or BLOCK. Treated as BLOCK."$'\n'
       verdict="BLOCK" ;;
  esac

  if sec_count=$(_review_count "$sec"); then :; else
    sec_count=""
    # The reason names the escalation only when this rule caused it: a BLOCK the merger
    # gave itself stays the logged reason.
    reason="security_issues unreadable"; [ "$verdict" != "BLOCK" ] || reason=""
    notes+="security-unreadable${sep}${reason}${sep}SECURITY COUNT UNREADABLE: the merged review reported security_issues as '$(_review_shown "${sec:-missing}")', not a count. Treated as BLOCK: an unreadable count is not \"none\"."$'\n'
    verdict="BLOCK"
  fi

  if crit_count=$(_review_count "$crit"); then
    if [ "$crit_count" -gt 0 ] && [ "$verdict" != "BLOCK" ]; then
      notes+="security-critical${sep}security specialist reported ${crit_count} CRITICAL finding(s)${sep}SECURITY: the security specialist reported ${crit_count} CRITICAL finding(s); a CRITICAL security finding always needs a human, whatever the merged verdict said. Raised from ${verdict} to BLOCK."$'\n'
      verdict="BLOCK"
    fi
  elif [[ "$crit" =~ ^[0-9]+$ ]]; then
    # Digits only but too long to be a real count: it is still a positive CRITICAL count.
    if [ "$verdict" != "BLOCK" ]; then
      notes+="security-critical${sep}security specialist reported an implausible CRITICAL count${sep}SECURITY: the security specialist reported '$(_review_shown "$crit")' CRITICAL findings, not a plausible count but above 0. Raised from ${verdict} to BLOCK."$'\n'
      verdict="BLOCK"
    fi
  else
    notes+="security-critical-unknown${sep}${sep}Note: the security specialist's own count of CRITICAL findings could not be read; only the merged security_issues count was checked."$'\n'
  fi

  if [ -n "$sec_count" ] && [ "$sec_count" -gt 0 ] && [ "$verdict" = "APPROVE" ]; then
    notes+="security-floor${sep}${sep}SECURITY FLOOR: ${sec_count} security finding(s) reported, so this cannot be approved. Downgraded APPROVE to REQUEST_CHANGES."$'\n'
    verdict="REQUEST_CHANGES"
  fi

  before="$verdict"
  if [ "$build_ok" != "true" ]; then
    verdict=$(apply_build_failure "$verdict")
    if [ "$before" = "APPROVE" ]; then
      notes+="build${sep}${sep}BUILD FAILURE: Must be fixed. The reviewers approved the code and only the build check failed; the pipeline cannot tell a failure caused by the code from one caused by the environment (dependencies, network, services)."$'\n'
    else
      notes+="build${sep}${sep}BUILD FAILURE: Must be fixed. The pipeline cannot tell a failure caused by the code from one caused by the environment (dependencies, network, services)."$'\n'
    fi
  fi

  if [ "${SEMGREP_BLOCKED:-0}" = 1 ] && [ "$verdict" = APPROVE ]; then
    notes+="semgrep${sep}${sep}SEMGREP FLOOR: new findings at the configured severity or an unavailable measurement require changes. Downgraded APPROVE to REQUEST_CHANGES."$'\n'
    verdict=REQUEST_CHANGES
  fi
  if [ "${SECRETS_BLOCKED:-0}" = 1 ] && [ "$verdict" = APPROVE ]; then
    notes+="secrets${sep}${sep}SECRET FLOOR: added branch secrets or a not-measured scan require changes. Downgraded APPROVE to REQUEST_CHANGES."$'\n'
    verdict=REQUEST_CHANGES
  fi
  # The build-only cap explanation is inaccurate when the scanner also holds.
  if { [ "${SEMGREP_BLOCKED:-0}" = 1 ] || [ "${SECRETS_BLOCKED:-0}" = 1 ]; } && [ "$verdict" = REQUEST_CHANGES ]; then before=REQUEST_CHANGES; fi

  if [ "$verdict" = "REQUEST_CHANGES" ]; then
    if ! cycles_count=$(_review_count "$cycles") || ! max_count=$(_review_count "$max"); then
      notes+="cycle-cap${sep}review cycle count unreadable${sep}**ESCALATED:** the review cycle count ('$(_review_shown "$cycles")') or max_review_cycles ('$(_review_shown "$max")') is not a count, so the loop cannot be bounded. Needs human intervention."$'\n'
      verdict="BLOCK"
    elif [ "$cycles_count" -ge "$max_count" ]; then
      if [ "$before" = "APPROVE" ]; then
        notes+="cycle-cap${sep}REQUEST_CHANGES exceeded max_review_cycles=${max_count} (reviewers approved, build red)${sep}**ESCALATED:** ${cycles_count} review cycles (max ${max_count}). The reviewers approved and only the build check stayed red, so rework alone does not end this loop. Needs human intervention."$'\n'
      else
        notes+="cycle-cap${sep}REQUEST_CHANGES exceeded max_review_cycles=${max_count}${sep}**ESCALATED:** ${cycles_count} review cycles (max ${max_count}). Needs human intervention."$'\n'
      fi
      verdict="BLOCK"
    fi
  fi

  if [ "$verdict" = REQUEST_CHANGES ] && [ "$#" -ge 7 ]; then
    if ! round_count=$(_review_count "$round") || ! rounds_limit=$(_review_count "$max_rounds") \
       || [ "$round_count" -lt 1 ] || [ "$rounds_limit" -lt 1 ]; then
      notes+="round-cap${sep}review round count unreadable${sep}**ESCALATED:** total review rounds could not be bounded. Needs human intervention."$'\n'
      verdict=BLOCK
    elif [ "$round_count" -ge "$rounds_limit" ]; then
      notes+="round-cap${sep}unresolved work at max_review_rounds=${rounds_limit}${sep}**ESCALATED:** review round ${round_count} (max ${rounds_limit}) still has unresolved work. Needs human intervention."$'\n'
      verdict=BLOCK
    fi
  fi

  printf '%s\n' "$verdict"
  printf '%s' "$notes"
}

# _review_count <value> → the value as a plain decimal count, or exit 1. Only digits,
# leading zeros dropped, at most nine digits: a longer number (2^63 and up) would make
# `[ … -gt … ]` fail with an error, and an error in an `if` reads as false.
_review_count() {
  local v="${1:-}"
  [[ "$v" =~ ^[0-9]+$ ]] || return 1
  v="${v#"${v%%[!0]*}"}"
  [ -n "$v" ] || v=0
  [ "${#v}" -le 9 ] || return 1
  printf '%s\n' "$v"
}

# _review_shown <value> → model output echoed into the review only as short, printable text.
_review_shown() {
  printf '%s' "${1:-}" | tr -cd '[:alnum:]_ .-' | cut -c1-40
}

# review_verdict_from_text <review> → APPROVE | REQUEST_CHANGES | BLOCK, or nothing.
#
# The legacy text form of the verdict, for a merger that dropped its json verdict:
# `REVIEW_VERDICT: X` or a `## REVIEW_VERDICT` heading with X on the next non-empty
# line. X must be exactly one verdict word (bold, backticks and a trailing period
# stripped); anything else gives nothing, which the stage reads as BLOCK. The old form
# took the first verdict word anywhere on those lines, so "NOT_APPROVED — BLOCK" read
# as APPROVE (in an installation).
review_verdict_from_text() {
  local line
  line=$(printf '%s\n' "${1:-}" | sed 's/\*\*//g' | awk '
    grab && NF { print; exit }
    /^#+[[:space:]]*REVIEW_VERDICT[[:space:]]*$/ { grab = 1; next }
    /^REVIEW_VERDICT:/ { sub(/^REVIEW_VERDICT:[[:space:]]*/, ""); if (NF) { print; exit } grab = 1 }
  ')
  line=$(printf '%s' "$line" | sed -E 's/^[[:space:]]+//; s/[[:space:]]+$//; s/\.$//; s/^`(.*)`$/\1/')
  case "$line" in
    APPROVE|REQUEST_CHANGES|BLOCK) printf '%s\n' "$line" ;;
  esac
}

# Map pipeline exit code → human-readable error class (for alerts, logs,
# and shepherd's halt-classifier). Originally in queue-loop.sh; relocated
# so single-shot drivers can reuse the same exit-code protocol.
# resolve_verdict_exit <verdict> → 0 | 25 — the review stage's exit code,
# taken from the verdict alone. APPROVE and REQUEST_CHANGES end the stage
# cleanly (their routing is done); BLOCK and anything unknown end with 25
# (needs-human-or-paused), the same fail-closed direction as the stage's
# `VERDICT="${VERDICT:-BLOCK}"`.
#
# Carried over from an installation, with this template's code: that installation
# ends a BLOCK with 20, which here means stopped-before-merge. A BLOCK used to
# label, comment and exit 0, indistinguishable from an approved review. The
# queue picker skips the needs-human ticket, but a shepherd saw 0, found the
# ticket still in Build Review and ran the review again on the same commit —
# in installation B such a second run flipped BLOCK to APPROVE with no code change and
# merged. With 25 the shepherd halts (shepherd_rc_action below).
resolve_verdict_exit() {
  case "${1:-}" in
    APPROVE|REQUEST_CHANGES) echo 0 ;;
    *)                       echo 25 ;;
  esac
}

# shepherd_rc_action <exit-code> → ok | wait | retry | halt — how shepherd.sh answers a
# stage's exit code, as a pure table.
#
# Carried over from an installation. The shepherd used to list its halt codes one
# by one and send everything else to an "unexpected exit" that stopped without
# an alert — so every code added later (22 to 26 here) halted silently. Now
# halt is the default and only the exceptions are listed:
#   ok    0 success · 2 queue-empty
#   wait  28 spec-capacity-wait · 29 file-overlap-wait (quiet and cancellable)
#   retry 10 linear-down · 16 provider-unauth (transient, throttled retry)
# Everything else halts with an alert, unknown codes included.
# Exits 30 (local-commits-held) and 31 (open-pr-required) require a human;
# neither may retry.
shepherd_rc_action() {
  case "${1:-}" in
    0|2)   echo "ok" ;;
    28|29) echo "wait" ;;
    10|16) echo "retry" ;;
    *)     echo "halt" ;;
  esac
}

exit_class() {
  case "$1" in
    0)   echo "ok" ;;
    2)   echo "queue-empty" ;;
    10)  echo "linear-down" ;;
    11)  echo "worktree-dirty" ;;
    12)  echo "no-branch" ;;
    13)  echo "no-tasks" ;;
    14)  echo "build-failed" ;;
    15)  echo "no-pr" ;;
    16)  echo "provider-unauth" ;;
    17)  echo "rebase-needed" ;;
    18)  echo "gh-failed" ;;
    19)  echo "rebase-rejected" ;;
    20)  echo "stopped-before-merge" ;;
    21)  echo "ownership-conflict" ;;
    22)  echo "provider-or-result-error" ;;
    23)  echo "quota-wait" ;;
    24)  echo "environment-blocked" ;;
    25)  echo "needs-human-or-paused" ;;
    26)  echo "cancelled-ticket" ;;
    27)  echo "linear-unusable" ;;
    28)  echo "spec-capacity-wait" ;;
    29)  echo "file-overlap-wait" ;;
    30)  echo "local-commits-held" ;;
    31)  echo "open-pr-required" ;;
    124) echo "timeout" ;;
    130) echo "cancelled-run" ;;
    *)   echo "error-$1" ;;
  esac
}

# Precondition: verify LINEAR_API_KEY works. Exit 10 on failure.
precondition_linear() {
  local out
  # No `2>/dev/null`: the retry lines of the fetch belong in the stage log.
  # Exit 10 stays — it is the contract with shepherd and queue-loop.
  out=$(linear_query "{ viewer { id } }" || true)
  local id
  id=$(printf '%s' "$out" | jq -r '.data.viewer.id // empty' 2>/dev/null || true)
  if [ -z "$id" ]; then
    echo "ERROR: LINEAR_API_KEY is missing or invalid (viewer query returned no id)" >&2
    exit 10
  fi
}

# Precondition: claude CLI is authenticated. Exit 16 on failure.
# Probes claude -p with a trivial prompt to detect "Not logged in" before any
# state mutation — prevents stranding issues in Spec with zero work done.
precondition_claude_auth() {
  precondition_runner "${1:-spec}"
}

# Precondition: worktree is clean (no uncommitted changes). Exit 11 on failure.
precondition_clean_worktree() {
  local dirty
  dirty=$(git status --porcelain 2>/dev/null || true)
  if [ -n "$dirty" ]; then
    echo "ERROR: worktree has uncommitted changes — pipeline refuses to run" >&2
    echo "$dirty" >&2
    exit 11
  fi
}

# Helper: pick next issue from a queue via direct Linear GraphQL.
#
# Replaces the old "spawn claude -p and ask it to pick" picker, which was
# unreliable because headless claude subprocesses can't re-auth remote MCPs
# and Linear's MCP OAuth tokens expire after ~1h.
#
# Usage:
#   pick_issue <state-uuid> <required-label-names-csv> [exclude-label-names-csv] [skip-issue-ids-csv] [last-issue-ids-csv]
#
# Filters: team=$BUREAU_TEAM_KEY, state by UUID, at least one required label,
#          project ∈ $BUREAU_PROJECTS — all listed projects (if set), parent is null.
# Exclude: drops issues that carry any excluded label (filtered client-side in jq).
# Sort:    priority ASC (1=Urgent first; 0=None treated as last), then createdAt ASC;
#          the tickets in [last-issue-ids-csv] (merge gate waits, v3.2) after all others.
# Output:  issue identifier on stdout, empty string if queue empty or every
#          candidate has an open blocker.
#
# Dependency awareness: each candidate's Linear inverseRelations are
# inspected. A candidate is skipped when any relation of type "blocks" points
# from an issue whose state.type is neither "completed" nor "canceled". The
# picker walks the sorted list and returns the first unblocked candidate. Deep
# chains fall out naturally — A blocked by B blocked by C only unlocks B once
# C is Done, then unlocks A once B is Done. Skipped candidates are logged to
# stderr with the blocker identifier(s) so stuck queues are diagnosable.
#
# Requires LINEAR_API_KEY in .env (picked up as $API_KEY by calling scripts).
pick_issue() {
  local state_id="$1"
  local required_csv="$2"
  local exclude_csv="${3:-}"
  local skip_csv="${4:-}"
  local last_csv="${5:-}"

  local required_gql
  required_gql=$(printf '%s' "$required_csv" | awk -F',' '
    BEGIN{printf "["}
    {for(i=1;i<=NF;i++) if($i!="") printf "%s\"%s\"", (i>1?",":""), $i}
    END{printf "]"}
  ')

  # Project filter: every UUID in $BUREAU_PROJECTS (comma-separated) →
  # GraphQL `project: { id: { in: [...] } }`. Empty $BUREAU_PROJECTS = no
  # clause = all team projects. Same CSV→JSON-array pattern as required_gql
  # and exclude_json. Previously this used `cut -d',' -f1` which silently
  # dropped projects[1:] when an operator selected >1 project in Phase 1b.
  local project_clause=""
  if [ -n "${BUREAU_PROJECTS:-}" ]; then
    local projects_gql
    projects_gql=$(printf '%s' "$BUREAU_PROJECTS" | awk -F',' '
      BEGIN{printf "["}
      {for(i=1;i<=NF;i++) if($i!="") printf "%s\"%s\"", (i>1?",":""), $i}
      END{printf "]"}
    ')
    [ "$projects_gql" != "[]" ] && project_clause=$(printf ', project: { id: { in: %s } }' "$projects_gql")
  fi

  local query
  # first: 200 (issues) — was 50; under heavy load with many same-state issues
  # the urgent oldest ones could fall off the page before the client-side
  # priority sort ran. Bumping to 200 covers practical queue depths without
  # paginating. inverseRelations stays at 50 — practical blocker chains are short.
  query=$(printf '{ issues(filter: { team: { key: { eq: "%s" } }, state: { id: { eq: "%s" } }, labels: { some: { name: { in: %s } } }%s, parent: { null: true } }, orderBy: updatedAt, first: 200) { nodes { identifier priority createdAt labels { nodes { name } } inverseRelations(first: 50) { nodes { type issue { identifier state { type } } } } } } }' \
    "$BUREAU_TEAM_KEY" "$state_id" "$required_gql" "$project_clause")

  local payload
  payload=$(jq -n --arg q "$query" '{query: $q}')

  local exclude_json
  exclude_json=$(printf '%s' "$exclude_csv" | awk -F',' '
    BEGIN{printf "["}
    {for(i=1;i<=NF;i++) if($i!="") printf "%s\"%s\"", (i>1?",":""), $i}
    END{printf "]"}
  ')

  # Sorted candidate list, one per line: <identifier>\t<open-blockers-csv>
  # The blockers column is empty when nothing blocks the candidate.
  # Through linear_raw, so an unusable answer is retried and then ends the
  # stage with $BUREAU_EXIT_LINEAR_UNUSABLE instead of reading as "queue
  # empty" (exit 2). The answer has to carry every list the pick reads (the
  # issues, and each node's labels and blockers): read as `[]`, a node without
  # its labels passed the needs-human exclusion and one without its relations
  # passed as unblocked.
  local answer
  answer=$(linear_raw "$payload" "$_BUREAU_SHAPE_ISSUE_LABELS"' and all(.data.issues.nodes[]; (.inverseRelations.nodes | type) == "array")') || return $?
  local candidates
  candidates=$(printf '%s' "$answer" \
  | jq -r --argjson excl "$exclude_json" --arg skip "$skip_csv" --arg last "$last_csv" '
    .data.issues.nodes
    | map(select(.identifier as $id | ($skip | split(",") | index($id)) == null))
    | map(select(
        ([.labels.nodes[].name] | map(select(. as $n | $excl | index($n))) | length) == 0
      ))
    | map(. + {_pri: (if .priority == 0 then 5 else .priority end),
               _last: (if (.identifier as $id | ($last | split(",") | index($id))) == null then 0 else 1 end)})
    | sort_by(._last, ._pri, .createdAt)
    | .[]
    | [ .identifier,
        ([.inverseRelations.nodes[]
          | select(.type == "blocks")
          | .issue
          | select(.state.type != "completed" and .state.type != "canceled")
          | .identifier
         ] | join(","))
      ]
    | @tsv
  ')

  # Walk in priority order; log every blocked skip and emit the first that is unblocked.
  while IFS=$'\t' read -r ident blockers; do
    [ -z "$ident" ] && continue
    if [ -n "$blockers" ]; then
      echo "pick_issue: skip $ident (open blockers: $blockers)" >&2
      continue
    fi
    printf '%s' "$ident"
    return 0
  done <<<"$candidates"
}

# ── Pipeline picker registry ───────────────────────────────────────
# Single source of truth for "which Linear queue does each pipeline drain?".
# Both queue-loop.sh's preselect (so it can resolve the spec branch and reset
# the worktree before invoking the pipeline) AND each pipeline's own picker
# call read from here. Adding a new pipeline → one row added below; the two
# call sites stay in sync automatically.
#
# Output format on stdout: <state-uuid>|<required-label-csv>|<exclude-label-csv>
#   Empty stdout = pipeline is opt-in and not configured for this repo (the
#   underlying state UUID is missing from .bureau.json). Both consumers treat
#   that as "queue empty".
#
# Per-pipeline config has lived inline at the call sites (qa/copy/merge gated
# on optional state UUIDs). Centralising it eliminates the "forgot to update
# both places" failure mode that bit the merge agent during initial wiring.
pipeline_picker_args() {
  case "$1" in
    spec-pipeline.sh)
      echo "$BUREAU_STATE_TRIAGE|$BUREAU_LABEL_LANE2_NAME|"
      ;;
    spec-review-pipeline.sh)
      echo "$BUREAU_STATE_SPEC_REVIEW|$BUREAU_LABEL_LANE2_NAME|"
      ;;
    ux-pipeline.sh)
      echo "$BUREAU_STATE_DESIGN|needs-ux,$BUREAU_LABEL_LANE2_NAME|"
      ;;
    copy-pipeline.sh)
      [ -n "${BUREAU_STATE_COPY:-}" ] && [ -n "${BUREAU_LABEL_NEEDS_COPY_NAME:-}" ] \
        && echo "$BUREAU_STATE_COPY|$BUREAU_LABEL_NEEDS_COPY_NAME,$BUREAU_LABEL_LANE2_NAME|needs-human"
      ;;
    implement-pipeline.sh)
      echo "$BUREAU_STATE_BUILD|$BUREAU_LABEL_LANE2_NAME,ai-implementable|needs-human"
      ;;
    qa-pipeline.sh)
      [ -n "${BUREAU_STATE_QA:-}" ] \
        && echo "$BUREAU_STATE_QA|$BUREAU_LABEL_LANE2_NAME,ai-implementable|needs-human"
      ;;
    code-review-pipeline.sh)
      echo "$BUREAU_STATE_BUILD_REVIEW|$BUREAU_LABEL_LANE2_NAME,ai-implementable|needs-human"
      ;;
    merge-pipeline.sh|rebase-pipeline.sh)
      [ -n "${BUREAU_STATE_MERGE:-}" ] \
        && echo "$BUREAU_STATE_MERGE|$BUREAU_LABEL_LANE2_NAME,ai-implementable|needs-human,blocked,wip"
      ;;
  esac
}

# ── Merge gate waits (v3.2) ────────────────────────────────────────
# A merge gate that is not yet decided (checks still running or queued, GitHub still
# computing), or blocked without needs-human at the merge stage, used to keep its ticket
# at the head of its queue: the picker handed it out on every poll, and the other
# tickets of that state waited behind it for as long as the gate stayed so. Two
# records say that a ticket waits on its gate:
#   review  the review stage's APPROVE kept after its inline merge found the gate not
#           yet decided (review-stops.json, `bureau-supervision.py stop --merge-gate-wait`)
#   merge   the merge stage's mark after a gate that was not yet decided or blocked
#           (merge-gate-waits.json, `bureau-supervision.py merge-wait`, merge-pipeline.sh)
#
# merge_gate_waits <review|merge> prints, comma-separated, the tickets the picker of
# that stage puts after every other candidate for now: a record younger than its hold
# whose branch on origin is still at the recorded head. pipeline_pick_next then hands
# out such a ticket only when no other ticket of the state can be picked, so a hold
# never delays a merge while nothing else waits. The hold doubles with each "not yet"
# or "blocked" in a row at the same head, starting at two poll intervals (at least
# 300 s), and never exceeds .agents.merge_gate_recheck_seconds (default 3600, read by
# _merge_gate_number; 0 switches the holds off, as before v3.2). Two poll intervals,
# because the queue loop sleeps a whole interval after its poll: a hold of one interval
# has always run out when the next poll picks. The poll interval is the queue loop's
# own (BUREAU_QUEUE_POLL_SECONDS, exported by queue-loop.sh), else
# .agents.poll_interval_minutes (default 30).
#
# A push to the branch, a branch gone from origin, and a record time in the future (a
# clock that stepped back) end the hold at once. A record or an origin that cannot be
# read holds nothing back, with one line on stderr: this never fails a pick. The rebase
# stage shares the Merge picker but is never held (it is what resolves a conflicted
# gate). The shepherd names its ticket and never asks the picker, so its own waiting
# is unchanged.
merge_gate_waits() {
  local stage="$1" cap poll first common out
  cap=$(_merge_gate_number merge_gate_recheck_seconds 3600) \
    || echo "pick: WARN: agents.merge_gate_recheck_seconds should be a whole number of at least 0; using $cap" >&2
  [ "$cap" -gt 0 ] || return 0
  # Without a record file (no review recorded a stop, no merge stage waited) no Python starts.
  common=$(bureau_common_dir 2>/dev/null) || return 0
  case "$stage" in
    review) [ -f "$common/bureau/review-stops.json" ] || return 0 ;;
    merge)  [ -f "$common/bureau/merge-gate-waits.json" ] || return 0 ;;
    *) return 0 ;;
  esac
  if [ "${BUREAU_QUEUE_POLL_SECONDS+x}" = x ]; then
    poll=$(bureau_number BUREAU_QUEUE_POLL_SECONDS "$BUREAU_QUEUE_POLL_SECONDS" 1800 1 604800)
  else
    poll=$(_bureau_config_number .agents.poll_interval_minutes 30 1 10080)
    poll=$((poll * 60))
  fi
  first=$(( 2 * poll )); [ "$first" -ge 300 ] || first=300
  if ! out=$(python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-supervision.py" --repo "$(dirname "${BUREAU_CONFIG:-./x}")" \
      gate-waits --stage "$stage" --first "$first" --cap "$cap" 2>&1); then
    echo "pick: WARN: the merge gate waits could not be read (${out##*$'\n'}); no ticket is held back" >&2
    return 0
  fi
  printf '%s' "$out" | jq -r '.waiting[]
    | "pick: \(.issue) waits on its merge gate (\(.outcome)) at the unchanged head \(.head[0:12]) — after every other ticket for \(.due_in) s more (\(.waits) time(s) in a row)"' >&2 2>/dev/null || true
  printf '%s' "$out" | jq -r '[.waiting[].issue] | join(",")' 2>/dev/null || true
}

# pipeline_pick_next <script-name> [skip-issue-ids-csv] [mark-held]
#   Reads the registry above, dispatches to pick_issue with the right args.
#   Returns the picked issue identifier on stdout, empty on queue-empty or
#   when an opt-in pipeline isn't configured for this repo. With mark-held (the
#   bounded tick, bureau-tick.sh) a pick that waits on its merge gate, taken only
#   because nothing else of the stage can be picked, is printed as "<id> held":
#   the tick tries its other stages first. Every other caller gets the bare id.
#
# Usage in pipelines:
#   ISSUE=$(pipeline_pick_next "$(basename "$0")")
# Usage in queue-loop.sh's preselect:
#   pipeline_pick_next "$script_name"
pipeline_pick_next() {
  local args
  args=$(pipeline_picker_args "$1")
  [ -z "$args" ] && return 0
  local state required exclude
  IFS='|' read -r state required exclude <<<"$args"
  # Universal: never pick a ticket currently being driven by shepherd.sh.
  # Shepherd applies `shepherd-focused` on entry and removes it on EXIT/INT/
  # TERM — while it's set, the cron queue stays out of the way.
  if [ -n "$exclude" ]; then
    exclude="${exclude},shepherd-focused"
  else
    exclude="shepherd-focused"
  fi
  # App blocked results use the configured human gate in every stage.
  local human_label
  human_label=$(bureau_get '.linear.labels.needs_human.name // "needs-human"')
  exclude="${exclude},needs-human,${human_label}"
  # A ticket whose needs-human label could not be written is held locally
  # (mark_needs_human): skip it like a labelled one, and try the label again.
  local held skip="${2:-}"
  held=$(needs_human_holds_flush)
  if [ -n "$held" ]; then
    echo "pick: skipping ticket(s) held for a human whose needs-human label is not written yet: $held" >&2
    skip="${skip:+$skip,}$held"
  fi
  # A ticket waiting on its merge gate at an unchanged head goes after every other
  # candidate of the review or the merge stage while its hold lasts (merge_gate_waits).
  local wait_stage="" waiting picked pick_rc=0
  case "$1" in code-review-pipeline.sh) wait_stage=review ;; merge-pipeline.sh) wait_stage=merge ;; esac
  if [ -n "$wait_stage" ]; then
    waiting=$(merge_gate_waits "$wait_stage")
    if [ -n "$waiting" ]; then
      picked=$(pick_issue "$state" "$required" "$exclude" "$skip" "$waiting") || pick_rc=$?
      [ "$pick_rc" = 0 ] || return "$pick_rc"
      case ",$waiting," in
        *",$picked,"*)
          if [ -n "$picked" ] && [ "${3:-}" = mark-held ]; then printf '%s held' "$picked"; return 0; fi
          [ -z "$picked" ] || echo "pick: $picked taken although it waits on its merge gate — no other ticket of the stage can be picked" >&2 ;;
      esac
      printf '%s' "$picked"
      return 0
    fi
  fi
  if [ -n "$skip" ]; then
    pick_issue "$state" "$required" "$exclude" "$skip"
  else
    pick_issue "$state" "$required" "$exclude"
  fi
}

# ── Spec directory of a branch ─────────────────────────────────────────
# bureau_spec_dir_for_branch <branch>: print the spec directory that belongs to
# <branch> as "$BUREAU_SPECS_DIR/<name>/", or nothing when no directory can be
# told apart. Every stage that needs the ticket's spec asks here, so they all
# agree on one directory. bureau_spec_dir_candidates <branch> prints the
# directories that fit equally, as "`a`, `b`", when that is why there is none.
#
# Spec dirs and branches share the form `NNN-<slug>`, but the number is not
# unique: some installs mint `001-<slug>` for every ticket, others repeat a
# number now and then, and hand-made branches reuse the number of an unrelated
# spec. Matching on the number handed such a branch another ticket's tasks.md;
# matching the slug as a loose substring did the same for `001-refund-rate`
# next to `001-refund`. The branch is normalised first: everything up to its
# last `/` goes (`codex/`, `exp/`, `user/`), then a leading issue key such as
# `team-123-` (letters, `-`, digits, `-`, any case). Then, highest first:
#   1. a directory named exactly like the branch or its last segment;
#   2. the one directory whose slug (name without `NNN-`) fits the branch
#      slug: equal; or the branch slug is its start up to a `-` (a truncated
#      branch: `091-wire-mcp-tool` for `091-wire-mcp-tool-metadata`); or it is
#      a run of whole `-`-separated words inside the branch slug (a branch with
#      extra words: `t1-automated-tests-unit` for `001-automated-tests`). When
#      several fit, the branch's number decides first: the fits that carry it,
#      if any, are the only ones left. Among those left, the one whose slug
#      equals the branch slug (`128-report-builder-wireup` over `117-report-builder`
#      for a branch `…-report-builder-wireup`). Two or more left is a tie.
# Nothing else: a number alone never selects a directory, and a single slug
# fit wins even when another directory carries the branch's number. Anything
# ambiguous prints nothing, and the stage works without a spec directory or
# stops instead of guessing. Slugs compare case-insensitively. bash 3.2 safe.
bureau_spec_dir_for_branch() {
  _bureau_spec_scan "${1:-}"
  if [ -n "$_bsd_result" ]; then printf '%s\n' "$_bsd_result"; fi
  return 0
}
bureau_spec_dir_candidates() {
  _bureau_spec_scan "${1:-}"
  if [ -n "$_bsd_candidates" ]; then printf '%s\n' "$_bsd_candidates"; fi
  return 0
}
# _bureau_spec_scan <branch>: sets $_bsd_result (the directory, or empty) and
# $_bsd_candidates (the tied directories as "`a`, `b`", or empty).
_bureau_spec_scan() {
  local branch="${1:-}" specs="${BUREAU_SPECS_DIR:-specs}"
  local last b_num b_slug d name num slug hit
  local slug_n=0 slug_hit="" slug_all="" slugnum_n=0 slugnum_hit=""
  local eq_n=0 eq_hit="" numeq_n=0 numeq_hit=""
  _bsd_result=""; _bsd_candidates=""
  [ -n "$branch" ] || return 0
  last="${branch##*/}"
  _bureau_spec_split "$(_bureau_spec_unkey "$last")"; b_num="$_bsd_num"; b_slug="$_bsd_slug"
  for d in "$specs"/*/; do
    [ -d "$d" ] || continue
    name="${d%/}"; name="${name##*/}"
    if [ "$name" = "$branch" ] || [ "$name" = "$last" ]; then
      _bsd_result="$d"
      return 0
    fi
    _bureau_spec_split "$name"; num="$_bsd_num"; slug="$_bsd_slug"
    hit=""
    if [ -n "$slug" ] && [ -n "$b_slug" ]; then
      case "$slug" in "$b_slug"|"$b_slug"-*) hit=1 ;; esac
      case "-$b_slug-" in *"-$slug-"*) hit=1 ;; esac
    fi
    if [ -n "$hit" ]; then
      slug_n=$((slug_n + 1)); slug_hit="$d"
      slug_all="${slug_all:+$slug_all, }\`$name\`"
      if [ -n "$num" ] && [ "$num" = "$b_num" ]; then
        slugnum_n=$((slugnum_n + 1)); slugnum_hit="$d"
      fi
      if [ "$slug" = "$b_slug" ]; then
        eq_n=$((eq_n + 1)); eq_hit="$d"
        if [ -n "$num" ] && [ "$num" = "$b_num" ]; then
          numeq_n=$((numeq_n + 1)); numeq_hit="$d"
        fi
      fi
    fi
  done
  # Several fits: the branch's number narrows them first; among what is left, a
  # slug equal to the branch slug decides; anything else is a tie.
  if [ "$slug_n" -eq 1 ]; then
    _bsd_result="$slug_hit"
  elif [ "$slug_n" -gt 1 ]; then
    if [ "$slugnum_n" -eq 1 ]; then _bsd_result="$slugnum_hit"
    elif [ "$slugnum_n" -gt 1 ] && [ "$numeq_n" -eq 1 ]; then _bsd_result="$numeq_hit"
    elif [ "$slugnum_n" -eq 0 ] && [ "$eq_n" -eq 1 ]; then _bsd_result="$eq_hit"
    else _bsd_candidates="$slug_all"; fi
  fi
  return 0
}
# _bureau_spec_unkey <segment>: the segment without a leading issue key
# (`team-123-provider-routing` → `provider-routing`).
_bureau_spec_unkey() {
  local n="${1:-}" key rest digits
  key="${n%%-*}"; rest="${n#*-}"
  case "$n" in *-*-*) ;; *) printf '%s' "$n"; return 0 ;; esac
  digits="${rest%%-*}"
  case "$key" in ''|*[!A-Za-z]*) printf '%s' "$n"; return 0 ;; esac
  case "$digits" in ''|*[!0-9]*) printf '%s' "$n"; return 0 ;; esac
  printf '%s' "${rest#*-}"
}
# _bureau_spec_split <name>: split `NNN-<slug>` into $_bsd_num (digits before
# the first dash, empty when there are none) and $_bsd_slug (the rest, lower
# case). A name without a leading `NNN-` is all slug.
_bureau_spec_split() {
  local n="${1:-}" head
  _bsd_num=""; _bsd_slug="$n"
  case "$n" in
    *-*)
      head="${n%%-*}"
      case "$head" in
        *[!0-9]*) ;;
        *) _bsd_num="$head"; _bsd_slug="${n#*-}" ;;
      esac ;;
  esac
  _bsd_slug=$(printf '%s' "$_bsd_slug" | tr '[:upper:]' '[:lower:]')
}
# ── End of spec directory of a branch ──────────────────────────────────

# ── Shared prompt helpers ──────────────────────────────────────────
# build_spec_context: assemble the "pinned decisions win" grounding that every
# stage prompt should carry. Previously only code-review-pipeline.sh built this
# inline (see EXP notes on SKIP classification). Exposed here so spec-review,
# ux, implement, qa, copy can reuse it — the discipline applies everywhere.
#
# Usage: ctx=$(build_spec_context "$SPEC_DIR")
#   $SPEC_DIR may be empty. Files that don't exist are silently omitted.
build_spec_context() {
  local spec_dir="${1:-}"
  local ctx="SCOPE DISCIPLINE — READ BEFORE ACTING:"
  ctx+=$'\n- scripts/bureau-stage.md — shared stage boundaries and evidence contract.'
  [ -f "AGENTS.md" ] && ctx+=$'\n- AGENTS.md (repo root) — project instructions.'
  [ -f "SPEC.md" ]   && ctx+=$'\n- SPEC.md (repo root) — project source of truth.'
  [ -f "CLAUDE.md" ] && ctx+=$'\n- CLAUDE.md (repo root) — conventions and non-goals.'
  if [ -n "$spec_dir" ]; then
    local f
    for f in spec.md plan.md research.md tasks.md design.md; do
      [ -f "${spec_dir}${f}" ] && ctx+=$'\n- '"${spec_dir}${f}"
    done
  fi
  ctx+=$'\n\nA proposal that contradicts a pinned decision is NOT an improvement — it is out of scope. When declining, cite the pin ("skipped: plan.md pins Go 1.22"). Do NOT resurface findings that a prior review cycle on this issue already deferred.'
  printf '%s' "$ctx"
}

# build_lessons_context <stage> [spec-directory] [local-diff-range]: bounded,
# path-relevant advisory LESSONS.md; no writes or remote Git. An omitted range
# uses origin/<repo.base_branch, default main>...HEAD. Review pins its PR range.
# Default: 8192 UTF-8 bytes INCLUDING the unchanged wrapper/truncation marker;
# agents.lessons_budget_bytes.<stage> overrides it (0 disables). Optional
# context failures must never replace a ticket checkpoint or stage exit.
build_lessons_context() {
  [ -f LESSONS.md ] || return 0
  local args=(--stage "${1:-spec}" --spec-dir "${2:-}" --config "$BUREAU_CONFIG")
  [ "$#" -lt 3 ] || args+=(--diff "$3")
  bureau_without_secrets python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-lessons.py" "${args[@]}" || {
    ( echo 'bureau lessons: WARN: optional lesson helper unavailable; continuing without lessons' >&2 ) || true
  }
  return 0
}

# build_review_adr_context <pinned-base> <pinned-head>: context, included IDs and a
# reuse-policy digest. Read only local Git objects, never live checkout files.
# Explicit opt-in failures stop review with 24 instead of inventing context.
build_review_adr_context() {
  bureau_without_secrets python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-adr.py" --config "$BUREAU_CONFIG" --base "$1" --head "$2"
}

# build_negative_constraints: shared "Do NOT" block injected into prompts that
# write code (implement, ux, copy, qa). Centralising avoids drift — adding a
# new constraint only touches one place. Each prompt may add its own role-
# specific constraints below this block.
build_negative_constraints() {
  cat <<'EOF'
NEGATIVE CONSTRAINTS — DO NOT:
- Edit package.json versions, lockfiles, CI config files, or .env.
- Refactor code outside the task's explicit scope.
- Delete or suppress failing tests to make the build pass.
- Re-introduce patterns that a prior review cycle on this issue declined.
- Create new top-level directories without an explicit task saying so.
EOF
}

# parse_claude_json: extract the LAST fenced ```json ... ``` block from Claude's
# stdout and pass it to jq. Every stage whose output the shell parses should
# emit such a block so the shell side is regex-free.
#
# Usage: value=$(parse_claude_json "$OUTPUT" '.verdict')
#   Returns empty string on parse failure — caller decides the fallback.
parse_claude_json() {
  local raw="$1" filter="$2" text block
  # Parsed fields also feed comment fallbacks. Strip nested insight fields in
  # jq, keeping status/verdict parsing independent of the text projector.
  filter="walk(if type == \"object\" then del(.insights, .review_dispositions) else . end) | ($filter)"
  text=$(printf '%s' "$raw" | jq -r 'if type=="object" and (.result | type)=="string" then .result else empty end' 2>/dev/null || true)
  [ -n "$text" ] || text="$raw"
  if printf '%s' "$text" | jq -e 'type == "object"' >/dev/null 2>&1; then
    printf '%s' "$text" | jq -r "$filter" 2>/dev/null || true
    return 0
  fi
  block=$(printf '%s' "$text" | awk 'BEGIN{b=""; in_block=0}
    /^```json[[:space:]]*$/ {in_block=1; b=""; next}
    /^```[[:space:]]*$/ {if(in_block){saved=b; in_block=0}; next}
    {if(in_block)b=b $0 "\n"} END{print saved}')
  [ -n "$block" ] && printf '%s' "$block" | jq -r "$filter" 2>/dev/null || true
}

# bureau_comment_projection: provider insights belong only in local evidence.
# Project before formatting/capping, including legacy JSON, cost envelopes and
# fenced output. An unreadable structured result or failed projector must never
# fall back to the raw result. Plain legacy prose keeps its existing contract.
bureau_comment_projection() {
  local projected
  projected=$(printf '%s' "$1" | python3 -I -B -c '
import json, re, sys
omitted = "[Structured result omitted: comment projection unavailable.]"
insight_key = re.compile(r"(?i)\b[\x22\x27]?(?:insights|review_dispositions)[\x22\x27]?\s*[:=]")
fences = re.compile(r"(?ms)^```json[^\S\n]*\n(.*?)^```[^\S\n]*$")

def scrub(value):
    if isinstance(value, dict):
        return {k: project(v) if k == "result" and isinstance(v, str) else scrub(v)
                for k, v in value.items() if k not in ("insights", "review_dispositions")}
    if isinstance(value, list):
        return [scrub(v) for v in value]
    if isinstance(value, str) and insight_key.search(value):
        return project(value)
    return value

def project(text):
    try:
        return json.dumps(scrub(json.loads(text)), ensure_ascii=True)
    except (ValueError, TypeError):
        pass
    def fence(match):
        try:
            return "```json\n" + json.dumps(scrub(json.loads(match[1])), ensure_ascii=True) + "\n```"
        except (ValueError, TypeError):
            return omitted
    projected = fences.sub(fence, text)
    # Includes malformed/unclosed JSON and insight assignments outside fences.
    remainder = fences.sub("", projected)
    if (insight_key.search(remainder) or remainder.lstrip().startswith(("{", "["))
            or re.search(r"(?im)^\s*```json\b", remainder)):
        return omitted
    return projected

sys.stdout.write(project(sys.stdin.read()))
' 2>/dev/null) || projected='[Structured result omitted: comment projection unavailable.]'
  printf '%s' "$projected"
}

# codex_sandbox_gate_only RESULT: a non-empty needs-human array, every entry
# an object with a string reason beginning with SANDBOX_GATE:. The provider
# schema-validates and re-serialises Codex results, so the shell needs only one
# JSON object or the cost envelope holding that object as a result string.
# No fenced-block fallback: slurp the whole input, require one value and keep
# jq's failure status so a partial jq output must not count as a safe gate.
# Keep it below parse_claude_json: tests/lib/harness.sh copies this file from
# parse_claude_json to the end for the stage tests.
codex_sandbox_gate_only() {
  local parsed
  parsed=$(printf '%s' "$1" | jq -ers '
    if length != 1 or (.[0] | type) != "object" then false
    else
      .[0] | if has("result") then
        if (.result | type) == "string" then .result | fromjson else null end
      else . end
      | if type != "object" then false
        elif (.notes | type) != "object" then false
        else .notes.needs_human
          | if type != "array" or length == 0 then false
            else all(.[]; if type != "object" then false
              elif has("kind") or has("command") then false
              elif (.reason | type) != "string" then false
              else .reason | startswith("SANDBOX_GATE:") end)
            end
        end
    end' 2>/dev/null) || return 1
  [ "$parsed" = true ]
}

# Both compatibility prefixes and machine-linked blockers use the same planner,
# reservation and runner. JSON travels on stdin, never in shell command text.
codex_gate_plan() {
  printf '%s' "$2" | bureau_wrapper_coordinator bureau_without_secrets python3 -I -B "$(dirname "$BUREAU_RUNTIME")/bureau-provider.py" \
    --stage "$1" --repo "$PWD" --config "$BUREAU_CONFIG" --gate-action plan --gate-context "$3"
}

codex_gate_run() {
  local rc=0
  bureau_wrapper_begin || exit 24
  bureau_ticket_checkpoint "${BUREAU_CURRENT_ISSUE:-${ISSUE:-}}"
  printf '%s' "$2" | bureau_wrapper_coordinator bureau_without_secrets python3 -I -B "$(dirname "$BUREAU_RUNTIME")/bureau-provider.py" \
    --stage "$1" --repo "$PWD" --config "$BUREAU_CONFIG" --gate-action run || rc=$?
  if bureau_wrapper_stopped; then return "$_BUREAU_WRAPPER_STOP_CODE"; fi
  return "$rc"
}

codex_gate_outside_enabled() {
  [ "$(resolve_runner_for_stage "$1")" = codex ] && [ "$(bureau_get '.agents.providers.codex.gate_outside_sandbox // false')" = true ]
}

codex_gate_check() {
  local rc=0
  bureau_wrapper_begin || exit 24
  bureau_ticket_checkpoint "${BUREAU_CURRENT_ISSUE:-${ISSUE:-}}"
  printf '%s' "$2" | bureau_wrapper_coordinator bureau_without_secrets python3 -I -B "$(dirname "$BUREAU_RUNTIME")/bureau-provider.py" \
    --stage "$1" --repo "$PWD" --config "$BUREAU_CONFIG" --gate-action check --gate-context "$3" --gate-source-head "${4:-}" || rc=$?
  if bureau_wrapper_stopped; then return "$_BUREAU_WRAPPER_STOP_CODE"; fi
  return "$rc"
}
