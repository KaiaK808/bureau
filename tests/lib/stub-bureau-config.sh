#!/bin/bash
# Test-only replacement for templates/scripts/bureau-config.sh.
#
# It sources the REAL templates/scripts/bureau-env.sh, exactly as the real config does,
# because every pipeline reads its .env through `bureau_load_env` instead of sourcing it.
# Stubbing that reader would hide the one thing it exists for — a value that runs as a
# command — so the tests exercise the production reader against the sandbox .env.
#
# The real bureau-config.sh reads .bureau.json, talks to Linear over GraphQL,
# and provides the helpers every pipeline calls (post_comment, move_issue,
# add_issue_label, …). The pipeline does `source "$(dirname "$0")/bureau-config.sh"`
# at startup, so tests can substitute behaviour by placing this stub at that path
# inside a sandbox.
#
# Contract:
#   - Every Linear/git/gh helper records its call into $SANDBOX/calls.log
#     (tab-separated: helper_name<TAB>arg1<TAB>arg2<TAB>…) and returns 0.
#   - parse_claude_json is the REAL implementation — copied verbatim from
#     bureau-config.sh — so tests exercise the JSON-parsing path used in
#     production.
#   - claude_cmd_for_stage returns $FAKE_CLAUDE_BIN so the pipeline invokes
#     a fixture-driven stub instead of real Claude.
#   - All BUREAU_* env vars used by the implement pipeline are pre-set.
#   - Per-call behaviour can be tuned via env vars:
#       BUREAU_STUB_ADD_LABEL_RC=<n>   → add_issue_label returns <n> instead of 0
#       BUREAU_STUB_ISSUE_STATE=<name> → get_issue_state returns this (default Build)
#       BUREAU_STUB_TITLE / BUREAU_STUB_DESCRIPTION → ticket text (defaults unchanged)
#       BUREAU_STUB_BRANCH=<name>      → branch returned by get_issue_branch_and_comments
#       BUREAU_STUB_REVIEW_COMMENT=<text> → one comment with this body returned by
#                                        get_issue_branch_and_comments (a rework's
#                                        "Code Review … Changes Requested"); default none
#       BUREAU_STUB_LABELS=<json>      → JSON array put into get_issue_detail.labels
#                                        (default '[]'). Used by tests that need
#                                        a label-driven branch to fire.
#       BUREAU_STUB_AGENT_ENABLED=<csv> → colon-separated list of stage names
#                                        for which agent_enabled returns 0
#                                        (true). Default: empty → always 1 (false).
# shellcheck source=templates/scripts/bureau-env.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/bureau-env.sh"

set -uo pipefail

# Exercise the production stop capture and predicate, including .env overrides.
source "$(dirname "${BASH_SOURCE[0]}")/stop-boundary.sh"

_calls_log="${SANDBOX:?SANDBOX must be set by harness}/calls.log"
if [ "$0" != bureau-acceptance-delivery ]; then : > "$_calls_log"; fi

_record() {
  local IFS=$'\t'
  printf '%s\n' "$*" >> "$_calls_log"
}

# ── Constants ────────────────────────────────────────────────────────────
BUREAU_TEAM_KEY="EXP"
BUREAU_TEAM_NAME="Experimental"

BUREAU_STATE_TRIAGE="state-triage"
BUREAU_STATE_SPEC="state-spec"
BUREAU_STATE_SPEC_REVIEW="state-spec-review"
BUREAU_STATE_DESIGN="state-design"
BUREAU_STATE_BUILD="state-build"
BUREAU_STATE_BUILD_REVIEW="state-build-review"
BUREAU_STATE_DONE="state-done"
BUREAU_STATE_QA="${BUREAU_STUB_STATE_QA:-}"        # empty by default → Build Review
BUREAU_STATE_COPY="${BUREAU_STUB_STATE_COPY:-}"
BUREAU_STATE_MERGE="${BUREAU_STUB_STATE_MERGE:-}"  # set to "state-merge" to enable merge/rebase pipelines

BUREAU_LABEL_LANE2="label-lane2"
BUREAU_LABEL_LANE2_NAME="lane-2"
BUREAU_LABEL_NEEDS_COPY_NAME=""

BUREAU_COPY_VOICE_FILE=""
BUREAU_POLL_INTERVAL=30
BUREAU_WORKBENCH_PANES=2
BUREAU_MAX_REVIEW_CYCLES=3
BUREAU_MAX_REVIEW_ROUNDS=4
BUREAU_REVIEW_MIN_SEVERITY=BUG
BUREAU_CODE_REVIEW_SAMPLING_THRESHOLD=500
BUREAU_MAX_CONCURRENT_ISSUES=0
BUREAU_MERGE_STRATEGY="squash"

BUREAU_BRANCH_PREFIX="feat"
BUREAU_SPECS_DIR="${SANDBOX}/specs"

BUREAU_PROJECTS=""

BUREAU_MODEL_DEFAULT=""
BUREAU_MODEL_IMPLEMENT=""

# ── Helpers ──────────────────────────────────────────────────────────────
BUREAU_RUNTIME="$(dirname "${BASH_SOURCE[0]}")/bureau-runtime.py"

claude_cmd_for_stage() {
  echo "${FAKE_CLAUDE_BIN:?FAKE_CLAUDE_BIN must be set by harness}"
}

# the pipeline calls this after each claude invocation; no-op in the
# stub (the real one records token usage only when cost tracking is enabled).
record_stage_cost() { return 0; }

# Token-efficiency flag helpers. Defaults match the real bureau-config.sh:
# read BUREAU_* env first, otherwise off. Tests opt into the /goal path by
# exporting BUREAU_USE_GOAL_LOOP=1 before invoking the pipeline.
use_goal_loop_enabled() { [ "${BUREAU_STUB_RUNNER:-claude}" = claude ] && [ "${BUREAU_USE_GOAL_LOOP:-}" = "1" ]; }
headroom_wrap_enabled() { [ "${BUREAU_HEADROOM_WRAP:-}" = "1" ]; }
caveman_level() { printf '%s' "${BUREAU_CAVEMAN_LEVEL:-off}"; }

agent_enabled() {
  local stage="$1"
  local enabled="${BUREAU_STUB_AGENT_ENABLED:-}"
  case ":$enabled:" in
    *":$stage:"*) return 0 ;;
    *) return 1 ;;
  esac
}

precondition_linear() { _record "precondition_linear"; return 0; }
precondition_claude_auth() { _record "precondition_claude_auth"; return 0; }

pipeline_pick_next() {
  _record "pipeline_pick_next" "$1"
  echo "${BUREAU_STUB_PICKED_ISSUE:-EXP-1}"
}

pick_issue() { pipeline_pick_next "$@"; }

get_issue_state() {
  _record "get_issue_state" "$1"
  echo "${BUREAU_STUB_ISSUE_STATE:-Build}"
}

# BUREAU_STUB_DETAIL_RC / BUREAU_STUB_COMMENTS_RC make the read fail with that code
# and no output, the way the real helper does when Linear stays unusable.
# BUREAU_STUB_COMMENTS_RC_FROM=<n> lets the first n-1 comment reads succeed (the count
# lives in a file: the helper runs inside $(…) subshells).
get_issue_detail() {
  _record "get_issue_detail" "$1"
  [ "${BUREAU_STUB_DETAIL_RC:-0}" = 0 ] || return "$BUREAU_STUB_DETAIL_RC"
  local labels_json="${BUREAU_STUB_LABELS:-[]}"
  jq -n --arg id "$1" --argjson labels "$labels_json" \
    --arg title "${BUREAU_STUB_TITLE-Test issue}" --arg description "${BUREAU_STUB_DESCRIPTION-A test issue.}" \
    '{identifier:$id, title:$title, description:$description,
      project:{name:"Test project", description:""}, labels:$labels}'
}

get_issue_branch_and_comments() {
  _record "get_issue_branch_and_comments" "$1"
  if [ "${BUREAU_STUB_COMMENTS_RC:-0}" != 0 ]; then
    local calls
    calls=$(( $(cat "$SANDBOX/.comment_reads" 2>/dev/null || echo 0) + 1 ))
    echo "$calls" > "$SANDBOX/.comment_reads"
    [ "$calls" -lt "${BUREAU_STUB_COMMENTS_RC_FROM:-1}" ] || return "$BUREAU_STUB_COMMENTS_RC"
  fi
  local branch="${BUREAU_STUB_BRANCH:-test-branch}"
  jq -n --arg b "$branch" --arg c "${BUREAU_STUB_REVIEW_COMMENT:-}" \
    '{branch:$b, comments_complete:true, comments:(if $c == "" then [] else [{body:$c,createdAt:"2026-10-01T00:00:00Z"}] end)}'
}

_bureau_post_comment() { post_comment "$@"; }

get_issue_branch() {
  _record "get_issue_branch" "$1"
  echo "${BUREAU_STUB_BRANCH:-test-branch}"
}

# BUREAU_STUB_REVIEW_COMMENTS (a JSON array of {body}) feeds the review stage's cycle
# count; BUREAU_STUB_REVIEW_COMMENTS_RAW replaces the answer verbatim (an answer that
# cannot be counted); BUREAU_STUB_REVIEW_COMMENTS_RC makes the read fail with that code.
get_issue_comments() {
  _record "get_issue_comments" "$1"
  [ "${BUREAU_STUB_REVIEW_COMMENTS_RC:-0}" = 0 ] || return "$BUREAU_STUB_REVIEW_COMMENTS_RC"
  echo "${BUREAU_STUB_REVIEW_COMMENTS_RAW:-${BUREAU_STUB_REVIEW_COMMENTS:-[]}}"
}

free_branch_from_other_worktrees() { _record "free_branch_from_other_worktrees" "$1" "$2"; return 0; }
merge_origin_main_or_abort() { _record "merge_origin_main_or_abort" "$1" "$2"; return 0; }

add_issue_label() {
  _record "add_issue_label" "$1" "$2"
  return "${BUREAU_STUB_ADD_LABEL_RC:-0}"
}

remove_issue_label() {
  _record "remove_issue_label" "$1" "$2"
  return "${BUREAU_STUB_REMOVE_LABEL_RC:-0}"
}

# branch_is_bureau_only: stub returns whatever BUREAU_STUB_BUREAU_ONLY_RC
# is set to (default 0 = bureau-only). Tests that want to exercise the
# "human commits in divergence" path set this to 1.
branch_is_bureau_only() {
  _record "branch_is_bureau_only" "$1"
  return "${BUREAU_STUB_BUREAU_ONLY_RC:-0}"
}

post_comment() {
  if [[ "$2" == '<!-- bureau-acceptance:'* ]]; then
    [ "${BUREAU_STUB_BRIEF_TICKET_FAIL:-0}" != 1 ] || return 1
    printf '%s\n' "$2" >> "$SANDBOX/briefs-ticket.log"
  fi
  _record "post_comment" "$1" "$2"; return 0
}
alert_telegram() { _record "alert_telegram" "$@"; return 0; }
# Real halt_if_linear_unusable (with its exit code), check_squash_range and
# comment_on_branch_pr, cut from the real config by the harness; the squash guard finds
# squash-marker-check.sh through _BUREAU_SCRIPTS_DIR like the real one. The same
# file supplies the complete production wrapper block, never routing no-ops.
_BUREAU_SCRIPTS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "$_BUREAU_SCRIPTS_DIR/real-helpers.sh"
# The real evaluation is exercised by tests/test_crosscheck.sh; here it only records the call.
crosscheck_open_prs() { _record "crosscheck_open_prs" "$1" "$2"; CROSSCHECK_RESULT=clean; return 0; }

move_issue() { _record "move_issue" "$1" "$2"; return 0; }

build_spec_context() { echo ""; }
build_lessons_context() { echo ""; }
build_negative_constraints() { echo ""; }

emit_event() { _record "emit_event" "$@"; return 0; }

# log_escalation: stub that records the call AND writes the real TSV line to
# $SANDBOX/logs/escalations.log, so tests can assert against both the call
# sequence and the file format. Mirrors the production helper.
log_escalation() {
  local issue="$1" pipeline="$2" cycle="$3" reason="$4" pr="$5" branch="$6"
  _record "log_escalation" "$issue" "$pipeline" "$cycle" "$reason" "${pr:-0}" "${branch:--}"
  local log_file="${SANDBOX}/logs/escalations.log"
  mkdir -p "$(dirname "$log_file")" 2>/dev/null || return 0
  local ts; ts=$(date -u '+%Y-%m-%dT%H:%M:%SZ')
  local reason_clean
  reason_clean=$(printf '%s' "$reason" | tr '"' "'")
  printf '%s\tESCALATED\t%s\t%s\tcycle=%s\treason="%s"\tpr=%s\tbranch=%s\n' \
    "$ts" "$issue" "$pipeline" "$cycle" "$reason_clean" "${pr:-0}" "${branch:--}" \
    >> "$log_file" 2>/dev/null || true
  return 0
}

# Use the production parser extracted by the harness; do not mirror it.
source "$_BUREAU_SCRIPTS_DIR/parse-result.sh"

# Ownership is exercised separately against the production runtime.
bureau_stage_enter() { :; }
post_implementation_hold() {
  local key="${4:-${BUREAU_STAGE_ATTEMPT_ID:-${BUREAU_RUN_ID:-}}}"
  [ -n "$key" ] || key=$(python3 -I -B -c 'import uuid; print(uuid.uuid4().hex)')
  _harness_post_implementation_hold "$1" "$2" "$3" "$key"
}

run_stage_for() {
  local stage="$1" snapshot rc=0 boundary_rc=0
  shift
  local args=()
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --prompt-file) args+=("$(cat "$2")"); shift 2 ;;
      --append-system-prompt-file) args+=(--append-system-prompt "$(cat "$2")"); shift 2 ;;
      *) args+=("$1"); shift ;;
    esac
  done
  snapshot=$(mktemp) || return 24
  PATH="${BUREAU_STUB_PR_LOOKUP_PATH:-$PATH}" bureau_agent_boundary_begin "$stage" "$snapshot" || { rc=$?; rm -f "$snapshot"; return "$rc"; }
  local provider_signal=0 provider_traps
  provider_traps=$(trap -p HUP INT TERM)
  trap 'provider_signal=1' HUP INT TERM
  "$FAKE_CLAUDE_BIN" "${args[@]}" || rc=$?
  bureau_agent_boundary_end "$snapshot" "$snapshot.attempts" || boundary_rc=$?
  trap - HUP INT TERM
  eval "$provider_traps"
  [ "$provider_signal" = 0 ] || rc=130
  rm -f "$snapshot" "$snapshot.attempts"
  [ "$boundary_rc" = 0 ] || return "$boundary_rc"
  return "$rc"
}
precondition_runner() { _record precondition_runner "$1"; }
resolve_runner_for_stage() { echo "${BUREAU_STUB_RUNNER:-claude}"; }
commit_codex_changes() { :; }

# The real config refuses to load without .bureau.json (bureau-config.sh:31), so a stage
# never reads a missing file. Most sandboxes write none: read that as an empty config.
bureau_get() {
  local config="${BUREAU_CONFIG:-.bureau.json}"
  if [ -f "$config" ]; then jq -r "$1" "$config"; else jq -rn "{} | $1"; fi
}

# The real merge policy, cut from the real config by the harness; it reads
# .agents.merge_mode through bureau_get above, so it comes last.
# shellcheck source=/dev/null
source "$_BUREAU_SCRIPTS_DIR/merge-policy.sh"

# Withdrawal is exercised with real Linear transport in test_ticket_kill_switch.sh.
bureau_ticket_checkpoint() { :; }
bureau_ticket_stopped() { return 1; }
