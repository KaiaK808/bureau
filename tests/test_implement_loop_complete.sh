#!/bin/bash
# COMPLETE path: one iter, status=COMPLETE → state move, no needs-human.
set -euo pipefail
source "$(dirname "$0")/lib/harness.sh"

sandbox_init "EXP-100" "test-branch"
implement_handoff_fixture code_review '"touch logs/full-gate"'
printf '%s\n' '- [ ] Run touch logs/full-gate' '- [ ] Run bash ci/all-tests.sh' >> "$SANDBOX/specs/001-test-branch/tasks.md"
# Fixture self-reports tasks_done=3, but implement-pipeline's belt-and-suspenders
# check overrides terminal status=COMPLETE → STUCK when COMMITS_TOTAL==0.
# Produce a real commit on iter 1 so the COMPLETE path survives the override.
export FAKE_CLAUDE_COMMIT_ON_ITERS="1"
export BUREAU_DRY_RUN=0
export BUREAU_IMPL_MAX_ITER=3

run_implement_pipeline
unset FAKE_CLAUDE_PROMPT_LOG

assert_eq 0 "$LAST_RC" "exit code"
assert_file_contains '^--append-system-prompt Run only the tests your change touches' "$SANDBOX/logs/prompt.log" 'focused implementation tests'
assert_file_contains 'takes precedence over the stage protocol and project instructions' "$SANDBOX/logs/prompt.log" 'overrides conflicting instructions'
assert_file_contains 'If a task asks only for the exact command `touch logs/full-gate`, mark it \[X\] and record it under notes\.deviations as left to Bureau' "$SANDBOX/logs/prompt.log" 'exact review command handoff'
assert_file_contains 'For every other task, run each explicitly requested test command before marking the task \[X\]' "$SANDBOX/logs/prompt.log" 'other commands still run'
if [ -e "$SANDBOX/logs/full-gate" ]; then echo 'FAIL: Claude implementation ran the full gate' >&2; exit 1; fi
assert_match 'status=COMPLETE' "$LAST_STDOUT" "stdout reports COMPLETE"
assert_match 'iter 1: status=COMPLETE tasks_done=3 commits=1' "$LAST_STDOUT" "iteration breadcrumb"

# Linear side-effects: move_issue called with Build Review state (no QA configured),
# needs-human label NOT added.
assert_calls_include '^move_issue.*state-build-review$' "moved to Build Review"
assert_calls_exclude 'add_issue_label.*needs-human' "no needs-human label"

# Comment posted with COMPLETE header.
assert_calls_include 'post_comment.*Implementation complete' "complete comment posted"

check_handoff() {
  local label="$1" expected="$2" configured
  shift 2
  teardown
  sandbox_init
  implement_handoff_fixture "$@"
  printf '%s\n' '- [ ] Run bash ci/all-tests.sh' >> "$SANDBOX/specs/001-test-branch/tasks.md"
  run_implement_pipeline
  assert_eq 0 "$LAST_RC" "$label exit"
  assert_file_contains '^--append-system-prompt Run only the tests your change touches' "$FAKE_CLAUDE_PROMPT_LOG" "$label focused iterations"
  if [ "$expected" = yes ]; then
    configured=$(jq -r '.repo.test_command' "$BUREAU_CONFIG")
    if ! grep -Fq "exact command \`$configured\`, mark it [X] and record it under notes.deviations" "$FAKE_CLAUDE_PROMPT_LOG"; then
      echo "FAIL: missing exact command handoff with $label" >&2; exit 1
    fi
    return
  fi
  if grep -qF 'notes.deviations' "$FAKE_CLAUDE_PROMPT_LOG"; then
    echo "FAIL: full test task delegated with $label" >&2; exit 1
  fi
  assert_file_contains 'explicitly asks for a test command, run it before marking' "$FAKE_CLAUDE_PROMPT_LOG" "$label explicit test task still runs"
}

gate='"bash ci/all-tests.sh"'
check_handoff 'review disabled' no '' "$gate"
check_handoff 'whitespace command' no code_review '" \t "'
check_handoff 'empty command' no code_review '""'
check_handoff 'trailing newline' no code_review '"bash ci/all-tests.sh\n"'
check_handoff 'carriage return' no code_review '"bash ci/\rall-tests.sh"'
check_handoff 'embedded NUL' no code_review '"bash ci/\u0000all-tests.sh"'
check_handoff 'inner newline' no code_review '"bash ci/\nall-tests.sh"'
check_handoff 'delete character' no code_review '"bash ci/\u007fall-tests.sh"'
check_handoff 'inner tab' yes code_review '"bash\tci/all-tests.sh"'
check_handoff 'inactive Build Review' no code_review "$gate" auto '["build"]'
check_handoff 'invalid active states' no code_review "$gate" auto '["build_review","missing"]'
check_handoff 'manual without Merge' no code_review "$gate" manual
export BUREAU_STUB_STATE_MERGE=state-merge
check_handoff 'manual with Merge' yes code_review "$gate" manual
export BUREAU_STUB_STATE_QA=state-qa
check_handoff 'QA disabled' no code_review "$gate"
assert_calls_include '^move_issue.*state-qa$' 'configured QA state still receives the ticket'
check_handoff 'QA enabled' yes code_review:qa "$gate"
assert_calls_include '^move_issue.*state-qa$' 'enabled QA receives the ticket'
check_handoff 'inactive QA' no code_review:qa "$gate" auto '["build","build_review"]'
check_handoff 'active QA and Build Review' yes code_review:qa "$gate" auto '["build","qa","build_review"]'

echo "OK test_implement_loop_complete"
