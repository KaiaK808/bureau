#!/bin/bash
# Copy pipeline: Pick a needs-copy issue from the Copy state → polish
# user-facing strings against a voice guide → commit → move to Build.
#
# Opt-in: no-op if .bureau.json lacks states.copy or labels.needs_copy. Slots
# between Design and Build (or between Spec Review and Build if no Design
# stage). Typically gated on repos with significant user-facing surfaces.
set -euo pipefail

unset CLAUDECODE 2>/dev/null || true

REPO_DIR="$(pwd)"
SCRIPT_REPO="$(cd "$(dirname "$0")/.." && pwd)"
source "$(dirname "$0")/bureau-config.sh"

BUREAU_ENV_FILE="${BUREAU_ENV_FILE:-$SCRIPT_REPO/.env}"
# BUREAU_ENV_FILE only, never ./.env: in a stage worktree that is a file the branch controls.
if [ -f "$BUREAU_ENV_FILE" ]; then bureau_load_env --export "$BUREAU_ENV_FILE"
else bureau_secret_set LINEAR_API_KEY || { echo "ERROR: Set LINEAR_API_KEY"; exit 1; }; fi

CLAUDE=(run_stage_for copy)
bureau_secret_copy API_KEY LINEAR_API_KEY

precondition_linear
precondition_runner copy

# Opt-in gate — no configured Copy state or label ⇒ nothing to do.
if [ -z "${BUREAU_STATE_COPY:-}" ] || [ -z "${BUREAU_LABEL_NEEDS_COPY_NAME:-}" ]; then
  echo "Copy pipeline: not configured (.linear.teams[0].states.copy and .linear.labels.needs_copy.name both required). Exiting as queue-empty."
  exit 2
fi

if [ -n "${1:-}" ]; then
  ISSUE="$1"
  echo "Using specified issue: $ISSUE"
else
  echo "Picking next Copy issue..."
  ISSUE=$(pipeline_pick_next "$(basename "$0")")

  if [ -z "$ISSUE" ] || [[ ! "$ISSUE" =~ ^[A-Z]+-[0-9]+$ ]]; then
    echo "No qualifying issues found. Queue empty."
    exit 2
  fi
  echo "Picked: $ISSUE"
fi

# State guard runs unconditionally — see implement-pipeline.sh for rationale.
bureau_stage_enter "$ISSUE" "$@"

ACTUAL_STATE=$(get_issue_state "$ISSUE")
bureau_ticket_checkpoint "$ISSUE" latched
if [ "$ACTUAL_STATE" != "Copy" ]; then
  echo "  WARNING: $ISSUE is in '$ACTUAL_STATE', not 'Copy'. Skipping."
  exit 2
fi

echo ""
echo "═══════════════════════════════════════"
echo "  Copy Pipeline: $ISSUE"
echo "═══════════════════════════════════════"
echo ""

ISSUE_DETAIL=$(get_issue_detail "$ISSUE")
ISSUE_TITLE=$(echo "$ISSUE_DETAIL" | jq -r '.title // empty')
echo "  $ISSUE: $ISSUE_TITLE"

echo "→ Finding branch..."
BRANCH=$(get_issue_branch "$ISSUE")
if [ -z "$BRANCH" ] || [[ "$BRANCH" == *" "* ]]; then
  echo "  ERROR: no bureau-branch marker found for $ISSUE."
  post_comment "$ISSUE" "❌ Copy pipeline cannot start — no bureau-branch marker. Moving back to Spec Review."
  move_issue "$ISSUE" "$BUREAU_STATE_SPEC_REVIEW"
  exit 12
fi
echo "  Branch: $BRANCH"

git fetch origin
free_branch_from_other_worktrees "$BRANCH" "$(pwd)"
if git rev-parse --verify "origin/$BRANCH" >/dev/null 2>&1; then
  bureau_guard_branch_reset "$BRANCH" || exit $?
  git checkout -B "$BRANCH" "origin/$BRANCH"
elif git rev-parse --verify "$BRANCH" >/dev/null 2>&1; then
  git checkout "$BRANCH"
else
  echo "  ERROR: branch '$BRANCH' not found locally or on origin."
  post_comment "$ISSUE" "❌ Copy pipeline cannot start — branch \`$BRANCH\` does not exist."
  move_issue "$ISSUE" "$BUREAU_STATE_SPEC_REVIEW"
  exit 12
fi

if bureau_overlap_resume "$ISSUE" "$BRANCH" copy; then exit 0
else OVERLAP_RC=$?; [ "$OVERLAP_RC" = 2 ] || exit "$OVERLAP_RC"; fi

# Same base-selection reasoning as implement/qa/code-review: copy commits land in
# user-facing strings and are pushed. The PR diff is computed against
# origin/main, so a stale base pollutes review.
MERGE_RC=0
merge_origin_main_or_abort "$ISSUE" "Copy" || MERGE_RC=$?
[ "$MERGE_RC" = 0 ] || exit "$MERGE_RC"

SPEC_DIR=$(bureau_spec_dir_for_branch "$BRANCH")
SPEC_CONTEXT=$(build_spec_context "$SPEC_DIR")

# Load voice guide if configured. Absence is explicitly OK — the agent falls
# back to matching existing strings in the codebase.
VOICE_BLOCK="No voice guide configured. Match tone and length of existing user-facing strings already in the codebase."
if [ -n "${BUREAU_COPY_VOICE_FILE:-}" ] && [ -f "$BUREAU_COPY_VOICE_FILE" ]; then
  VOICE_BLOCK="Voice guide: $BUREAU_COPY_VOICE_FILE (read it before editing)."
fi

echo ""
echo "Phase 1/2: polish copy"

NEGATIVE_CONSTRAINTS=$(build_negative_constraints)

"${CLAUDE[@]}" "You are the copywriter for $ISSUE ($ISSUE_TITLE) on branch $BRANCH.

$SPEC_CONTEXT

$VOICE_BLOCK

Scope — only user-facing strings added or changed on this branch:
- Button labels, links, page titles, headings.
- Empty states, loading states, success/error messages.
- Tooltips, form labels, helper text, placeholder text.
- Meta descriptions and og tags when editing pages.

For each string:
1. If a voice guide is configured, rewrite to match it. Otherwise infer tone from the 5 nearest existing user-facing strings (by file proximity in the codebase) and match. Only flag as \`open_questions\` when the existing nearby strings are themselves inconsistent and there's no voice guide.
2. Prefer the shortest form that retains the full meaning. Each rewrite must keep the original string's character length within ±25%, unless the original is unambiguously verbose (then explain in \`rationale\`).
3. Keep technical terms exact — do not 'translate' product names, API terms, CLI flags.

Role-specific NEVER edit:
- Strings in tests.
- Commit messages, changelog entries, or CHANGELOG files.
- Code comments or identifiers.
- Logs or debug output.
- Constants that downstream code depends on (tokens, enum values).

$NEGATIVE_CONSTRAINTS

Commit: '$ISSUE: copy polish'. One commit is fine for copy work.

Emit a fenced json block at the end. \`changes\` records each rewrite with before/after so reviewers don't need to read the diff:

\`\`\`json
{
  \"changes\": [{\"file\": \"\", \"line\": 0, \"before\": \"\", \"after\": \"\", \"rationale\": \"\"}],
  \"strings_changed\": 0,
  \"open_questions\": [],
  \"summary\": \"\"
}
\`\`\`" 2>&1

commit_stage_changes copy "$ISSUE"
if [ "${BUREAU_DRY_RUN:-0}" = "1" ]; then
  echo "  [DRY_RUN] would: git push origin HEAD ($BRANCH)"
else
  bureau_ticket_checkpoint "$ISSUE"
  bureau_publish_stage HEAD || exit $?
fi

echo ""
echo "Phase 2/2: route to Build"

bureau_overlap_ready "$ISSUE" "$BRANCH" copy
bureau_overlap_admit "$ISSUE" "$BRANCH" --local
post_comment "$ISSUE" "✍️ Copy pass complete on \`$BRANCH\`. Moving to Build."
move_issue "$ISSUE" "$BUREAU_STATE_BUILD"

echo "  Moved $ISSUE to Build"

echo ""
echo "═══════════════════════════════════════"
echo "  Copy pipeline complete: $ISSUE"
echo "  Branch: $BRANCH"
echo "  Next: Build"
echo "═══════════════════════════════════════"
