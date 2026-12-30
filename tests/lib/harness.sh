#!/bin/bash
# Test harness for bureau-init pipeline scripts.
#
# Exports:
#   sandbox_init <issue-id> <branch-name> [parent-dir]
#                                        — set up an isolated sandbox dir,
#                                            git-init it, write fixture spec
#                                            files, copy the pipeline + stub
#                                            bureau-config into it, prep PATH.
#   run_implement_pipeline <args...>       — invoke the pipeline under test
#                                            and capture stdout/stderr/rc.
#   assert_eq <expected> <actual> <label>
#   assert_match <pattern> <text> <label>
#   assert_file_contains <pattern> <file> <label>
#   assert_calls_include <pattern>         — grep the recorded calls.log
#   assert_calls_exclude <pattern>
#   teardown                               — remove the sandbox.
#
# Tests source this file and then call sandbox_init + run_implement_pipeline
# + assert_* in their own scope. The harness leaves $SANDBOX, $SCRIPTS_DIR,
# $LAST_STDOUT, $LAST_STDERR, $LAST_RC populated for assertions.

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && cd .. && pwd)"
TESTS_DIR="$REPO_ROOT/tests"
FIXTURES_DIR="$TESTS_DIR/fixtures"
LIB_DIR="$TESTS_DIR/lib"


copy_runtime_scripts() {
  local f
  local files=()
  for f in "$REPO_ROOT/templates/scripts/"*; do
    [ ! -f "$f" ] || files+=("$f")
  done
  [ "${#files[@]}" -eq 0 ] || cp "${files[@]}" "$SCRIPTS_DIR/"
}

private_git_homes() {
  # Git reads its default ignore file even with GIT_CONFIG_GLOBAL disabled.
  mkdir "$1/home" "$1/xdg" || return
  export HOME="$1/home" XDG_CONFIG_HOME="$1/xdg"
}

sandbox_init() {
  local issue="${1:-EXP-1}"
  local branch="${2:-test-branch}"
  local parent="${3:-${TMPDIR:-}}"

  [ -n "$parent" ] || parent=$(python3 -c 'import tempfile; print(tempfile.gettempdir())') || return
  parent=$(cd "$parent" && pwd -P) || return
  export GIT_CEILING_DIRECTORIES="$parent"
  SANDBOX=$(mktemp -d "${parent%/}/bureau-test.XXXXXXXX") || return
  export SANDBOX
  private_git_homes "$SANDBOX" || return

  # Real git repo + a bare origin so `git fetch origin` and `git push origin`
  # in the pipeline succeed. The pipeline does `git rev-parse --verify
  # origin/$BRANCH` and `git checkout -B "$BRANCH" "origin/$BRANCH"` — both
  # require the branch to exist on origin.
  local fake_origin="$SANDBOX/.fake-origin.git"
  git -C "$SANDBOX" init -q -b main || return
  [ "$(git -C "$SANDBOX" rev-parse --show-toplevel)" = "$SANDBOX" ] || return 1
  git init -q --bare "$fake_origin" || return
  [ "$(git -C "$fake_origin" rev-parse --absolute-git-dir)" = "$fake_origin" ] || return 1
  git -C "$SANDBOX" remote add origin "$fake_origin" || return
  [ "$(git -C "$SANDBOX" remote get-url origin)" = "$fake_origin" ] || return 1
  [ "$(git -C "$SANDBOX" remote get-url --push origin)" = "$fake_origin" ] || return 1
  git -C "$SANDBOX" config maintenance.auto false || return
  git -C "$SANDBOX" config receive.autogc false || return
  git -C "$fake_origin" config maintenance.auto false || return
  git -C "$fake_origin" config receive.autogc false || return
  git -C "$SANDBOX" config user.email "test@bureau" || return
  git -C "$SANDBOX" config user.name  "Bureau Test" || return
  git -C "$SANDBOX" commit -q --allow-empty -m "init" || return
  git -C "$SANDBOX" checkout -q -b "$branch" || return
  git -C "$SANDBOX" commit -q --allow-empty -m "branch start on $branch" || return
  git -C "$SANDBOX" push -q origin main || return
  git -C "$SANDBOX" push -q origin "$branch" || return

  # Spec dir with a tasks.md for the branch. The stages find it with the real
  # bureau_spec_dir_for_branch (exact name > unique slug > unique number), so
  # the directory is named like the branch, with 001- added when the branch has
  # no number: "test-branch" → "001-test-branch", "001-foo" → "001-foo".
  local spec_fixture="001-$branch"
  case "$branch" in [0-9][0-9][0-9]-*) spec_fixture="$branch" ;; esac
  mkdir -p "$SANDBOX/specs/$spec_fixture" || return
  cat > "$SANDBOX/specs/$spec_fixture/tasks.md" <<EOF || return
# Test tasks
- [ ] T001 Do the first thing
- [ ] T002 Do the second thing
- [ ] T003 Do the third thing
EOF
  mkdir -p "$SANDBOX/logs" || return

  # Installed fixture tooling is not provider-authored work. In real adopters
  # these assets are installed/ignored before a stage begins (4e54ee0:1311).
  printf '/scripts/\n/.specify/scripts/\n' >> "$SANDBOX/.git/info/exclude"

  # Scripts dir with EVERY real pipeline + STUB bureau-config.sh on top.
  # Copy all so tests can target any pipeline without per-test wiring; the
  # stub bureau-config.sh wins because it's copied last under the same name.
  SCRIPTS_DIR="$SANDBOX/scripts"
  mkdir -p "$SCRIPTS_DIR" || return
  copy_runtime_scripts || return
  python3 -I -B "$TESTS_DIR/runtime_fixture.py" "$SCRIPTS_DIR" || return
  cp "$LIB_DIR/stub-bureau-config.sh" "$SCRIPTS_DIR/bureau-config.sh" || return
  # Exercise the pinned upstream feature helper offline; providers remain faked.
  python3 - "$REPO_ROOT/tests/fixtures/speckit-1.2.2.zip" "$SANDBOX/.specify" <<'PY' || return
import sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as archive:
    for name in ('scripts/bash/common.sh', 'scripts/bash/create-new-feature.sh'):
        archive.extract(name, sys.argv[2])
PY
  sed -n '/^parse_claude_json() {/,${p;}' "$REPO_ROOT/templates/scripts/bureau-config.sh" > "$SCRIPTS_DIR/parse-result.sh" || return
  # Helpers that decide, not fetch, run for real: the Linear halt, the squash-range guard
  # the dependency restore (a no-op without package.json) and the review's verdict floor and exit come from the real config, and the script and marker list the guard reads were
  # copied above with every other file.
  sed -n -e '/^BUREAU_EXIT_LINEAR_UNUSABLE=/p' -e '/^halt_if_linear_unusable() {/,/^}/p' \
    -e '/^commit_stage_changes() {/,/^}/p' \
    -e '/^_bureau_redact_python() {/,/^}/p' -e '/^_bureau_redact_snapshot() {/,/^}/p' -e '/^bureau_redact() {/,/^}/p' \
    -e '/^bureau_gh_pr_retry() {/,/^}/p' \
    -e '/^_bureau_gh_pr_retry() {/,/^}/p' -e '/^bureau_open_pr_number() {/,/^}/p' \
    -e '/^bureau_guard_branch_reset() {/,/^}/p' \
    -e '/^bureau_ticket_state_class() {/,/^}/p' \
    -e '/^check_squash_range() {/,/^}/p' -e '/^comment_on_branch_pr() {/,/^}/p' \
    -e '/^bureau_implementation_context() {/,/^}/p' \
    -e '/^restore_worktree_deps() {/,/^}/p' \
    -e '/^apply_build_failure() {/,/^}/p' -e '/^decide_review_verdict() {/,/^}/p' \
    -e '/^review_convergence() {/,/^}/p' -e '/^review_counts() {/,/^}/p' -e '/^bureau_review_evidence() {/,/^}/p' \
    -e '/^_review_count() {/,/^}/p' -e '/^_review_shown() {/,/^}/p' -e '/^review_verdict_from_text() {/,/^}/p' \
    -e '/^resolve_verdict_exit() {/,/^}/p' \
    -e '/^spec_admission_gate() {/,/^}/p' \
    -e '/^# ── Spec directory of a branch/,/^# ── End of spec directory of a branch/p' \
    "$REPO_ROOT/templates/scripts/bureau-config.sh" > "$SCRIPTS_DIR/real-helpers.sh" || return
  sed -n '/^# Publication state outlives/,/^# Execute a creative pass/{ /^# Execute a creative pass/d; p; }' \
    "$REPO_ROOT/templates/scripts/bureau-config.sh" >> "$SCRIPTS_DIR/real-helpers.sh" || return
  # Keep the real hold publisher; the lightweight stage stub supplies its key
  # without inventing an evidence attempt that the real provider never began.
  sed -n '/^post_implementation_hold() {/,/^}/p' "$REPO_ROOT/templates/scripts/bureau-config.sh" \
    | sed 's/^post_implementation_hold() {/_harness_post_implementation_hold() {/' >> "$SCRIPTS_DIR/real-helpers.sh" || return
  grep -q '^bureau_spec_dir_for_branch() {' "$SCRIPTS_DIR/real-helpers.sh" || { echo "harness: spec-dir matcher not found in bureau-config.sh" >&2; return 1; }
  sed -n '/^# File overlap admission\./,/^# Evidence is observational/{ /^# Evidence is observational/d; p; }' \
    "$REPO_ROOT/templates/scripts/bureau-config.sh" >> "$SCRIPTS_DIR/real-helpers.sh" || return
  grep -q '^bureau_overlap_admit() {' "$SCRIPTS_DIR/real-helpers.sh" || { echo "harness: file-overlap helper block not found in bureau-config.sh" >&2; return 1; }
  # A needs-human label that cannot be written is held locally; the hold helpers run for real
  # on top of the stub's add_issue_label and alert_telegram.
  sed -n '/^# ── needs-human hold/,/^# ── End of needs-human hold/p' "$REPO_ROOT/templates/scripts/bureau-config.sh" >> "$SCRIPTS_DIR/real-helpers.sh" || return
  sed -n -e '/^bureau_ticket_reason() {/,/^}/p' -e '/^bureau_outcome_signal() {/,/^}/p' -e '/^bureau_evidence() {/,/^}/p' -e '/^bureau_record_gate() {/,/^}/p' \
    -e '/^bureau_run_gate() {/,/^}/p' -e '/^bureau_ticket_policy() {/,/^}/p' \
    -e '/^bureau_archive_evidence() {/,/^}/p' -e '/^bureau_observe_waits() {/,/^}/p' -e '/^bureau_record_pr_url() {/,/^}/p' \
    -e '/^bureau_record_branch_pr() {/,/^}/p' -e '/^bureau_acceptance_brief() {/,/^}/p' \
    "$REPO_ROOT/templates/scripts/bureau-config.sh" >> "$SCRIPTS_DIR/real-helpers.sh" || return
  grep -q '^mark_needs_human() {' "$SCRIPTS_DIR/real-helpers.sh" || { echo "harness: needs-human hold block not found in bureau-config.sh" >&2; return 1; }
  sed -n '/^# Capture the caller boundary/,/^BUREAU_RUNTIME=/{ /^BUREAU_RUNTIME=/d; p; }' "$REPO_ROOT/templates/scripts/bureau-config.sh" > "$SCRIPTS_DIR/stop-boundary.sh" || return
  # The merge policy (agents.merge_mode and the predicates built on it) runs for real
  # against the sandbox .bureau.json (none = {} = auto); tests set the mode there with jq.
  sed -n 's/^      BUREAU_MERGE_MODE: \(.*\),$/BUREAU_MERGE_MODE=$(bureau_get '\''\1'\'')/p' "$REPO_ROOT/templates/scripts/bureau-config.sh" > "$SCRIPTS_DIR/merge-policy.sh" || return
  sed -n '/^# ── Merge policy (agents.merge_mode)/,/^# ── End of merge policy/p' "$REPO_ROOT/templates/scripts/bureau-config.sh" >> "$SCRIPTS_DIR/merge-policy.sh" || return
  grep -q '^bureau_merge_is_manual() {' "$SCRIPTS_DIR/merge-policy.sh" || { echo "harness: merge policy block not found in bureau-config.sh" >&2; return 1; }
  # Review posts through the production comment cap on top of the stub transport.
  sed -n -e '/^BUREAU_COMMENT_MAX_BYTES=/p' -e '/^bureau_cap_comment() {/,/^}/p' \
    "$REPO_ROOT/templates/scripts/bureau-config.sh" >> "$SCRIPTS_DIR/real-helpers.sh" || return
  grep -q '^bureau_cap_comment() {' "$SCRIPTS_DIR/real-helpers.sh" \
    || { echo "harness: bureau_cap_comment not found in bureau-config.sh" >&2; return 1; }

  # Minimal .env in the sandbox cwd so the pipeline's `source .env` succeeds.
  cat > "$SANDBOX/.env" <<'EOF' || return
LINEAR_API_KEY=test-key
EOF

  # Stub gh binary first in PATH.
  STUB_PATH="$LIB_DIR/bin:$PATH"

  export FAKE_CLAUDE_BIN="$LIB_DIR/fake_claude.sh"
  chmod +x "$FAKE_CLAUDE_BIN" "$LIB_DIR/bin/gh" || return

  # Pre-seed the stub's "picked issue" so pipeline_pick_next returns it.
  export BUREAU_STUB_PICKED_ISSUE="$issue"
  export BUREAU_STUB_BRANCH="$branch"
  export PATH="$STUB_PATH"
}

run_implement_pipeline() {
  run_pipeline implement-pipeline.sh "$@"
}

# Both Claude implementation loops use the real classifier with the stub's state IDs.
implement_handoff_fixture() {
  export FAKE_CLAUDE_FIXTURES="$FIXTURES_DIR/claude_complete.txt"
  export FAKE_CLAUDE_PROMPT_LOG="$SANDBOX/logs/prompt.log"
  export BUREAU_STUB_AGENT_ENABLED="$1"
  export BUREAU_CONFIG="$SANDBOX/.bureau.json"
  # Let jq decode the command so an embedded NUL never passes through Bash.
  jq -n --argjson command "$2" --arg mode "${3:-auto}" --argjson active "${4:-null}" \
    --arg qa "${BUREAU_STUB_STATE_QA:-}" --arg enabled "$1" '
    {linear:{teams:[{states:{build:"state-build",build_review:"state-build-review",qa:$qa}}]},
     repo:{test_command:$command},
     agents:{merge_mode:$mode,qa:($enabled | split(":") | index("qa") != null)}}
    | if $active == null then . else .agents.ticket_active_states = $active end' > "$BUREAU_CONFIG"
}

# Valid, explicit specialist reports for build/reuse tests that need approval.
# Malformed-output/fallback tests supply their own reports instead.
review_clean_specialists() {
  python3 - "$SANDBOX" "${1:-APPROVE}" <<'PY'
import json
from pathlib import Path
import sys
for role in ('correctness', 'security', 'performance'):
    value = dict(specialist=role, counts=dict(critical=0, bug=0, minor=0, skip=0), findings=[], summary='Fixture review.',
                 holds=['Fixture requires human judgment.'] if sys.argv[2] == 'BLOCK' else [])
    (Path(sys.argv[1]) / (role + '-review.json')).write_text(json.dumps(value))
PY
  export FAKE_CLAUDE_CORRECTNESS_FIXTURE="$SANDBOX/correctness-review.json"
  export FAKE_CLAUDE_SECURITY_FIXTURE="$SANDBOX/security-review.json"
  export FAKE_CLAUDE_PERFORMANCE_FIXTURE="$SANDBOX/performance-review.json"
}

# Valid legacy fenced output exercises the real merger fallback without
# manufacturing malformed reports or lowering the uncertainty floor.
review_fallback_specialists() {
  review_clean_specialists "${1:-APPROVE}"
  python3 - "$FAKE_CLAUDE_CORRECTNESS_FIXTURE" <<'PY'
from pathlib import Path
import sys
path = Path(sys.argv[1])
path.write_text('```json\n' + path.read_text() + '\n```\n')
PY
}

# Generic pipeline runner. Captures stdout/stderr/rc into $LAST_*. The pipeline
# is allowed to fail (set +e); tests typically run pipelines that bail partway
# through because we only stub the early helpers and care about a specific
# stdout fragment (e.g. a header line printed before the failure point).
run_pipeline() {
  local script="$1"; shift
  pushd "$SANDBOX" >/dev/null
  set +e
  LAST_STDOUT=$(
    unset BUREAU_TEST_WAIT_SCALE
    bash "$SCRIPTS_DIR/$script" "$@" 2>"$SANDBOX/stderr.log"
  )
  LAST_RC=$?
  set -e
  LAST_STDERR=$(cat "$SANDBOX/stderr.log")
  popd >/dev/null
  export LAST_STDOUT LAST_STDERR LAST_RC
}

assert_eq() {
  local expected="$1" actual="$2" label="${3:-assertion}"
  if [ "$expected" != "$actual" ]; then
    echo "FAIL [$label]: expected '$expected', got '$actual'" >&2
    return 1
  fi
}

assert_match() {
  local pattern="$1" text="$2" label="${3:-match}"
  if ! grep -qE "$pattern" <<< "$text"; then
    echo "FAIL [$label]: pattern /$pattern/ not found in text:" >&2
    printf '%s\n' "$text" | sed 's/^/  | /' >&2
    return 1
  fi
}

assert_file_contains() {
  local pattern="$1" file="$2" label="${3:-file}"
  if ! grep -qE "$pattern" "$file" 2>/dev/null; then
    echo "FAIL [$label]: pattern /$pattern/ not found in $file:" >&2
    [ -f "$file" ] && sed 's/^/  | /' "$file" >&2 || echo "  | (file does not exist)" >&2
    return 1
  fi
}

assert_calls_include() {
  local pattern="$1" label="${2:-calls}"
  assert_file_contains "$pattern" "$SANDBOX/calls.log" "$label"
}

assert_calls_exclude() {
  local pattern="$1" label="${2:-calls}"
  if grep -qE "$pattern" "$SANDBOX/calls.log" 2>/dev/null; then
    echo "FAIL [$label]: pattern /$pattern/ should NOT appear in calls.log:" >&2
    sed 's/^/  | /' "$SANDBOX/calls.log" >&2
    return 1
  fi
}

teardown() {
  [ -n "${SANDBOX:-}" ] && [ -d "$SANDBOX" ] && rm -rf "$SANDBOX"
}

# Convenience: any test sourcing this file gets teardown on EXIT.
trap 'teardown' EXIT

# ── v3.1.0-rc.2: no process outlives its sandbox ───────────────────────────
# teardown first stops every process that still runs a command of the sandbox, and says so
# on stderr: a job a test left behind (in the background, or a stage chain in a session of
# its own) would run on against a removed directory, and a looping one for good. A process
# in the test's own process group is stopped alone, any other with its whole group.
eval "$(declare -f teardown | sed '1s/^teardown /_harness_teardown_before_leftovers /')"
teardown() {
  if [ -n "${SANDBOX:-}" ] && [ -d "$SANDBOX" ]; then
    local own pid pgid rest left
    left=$(ps -A -o pid=,pgid=,args= | grep -F "$SANDBOX/" | grep -v 'grep -F' || true)
    if [ -n "$left" ]; then
      own=$(ps -o pgid= -p $$ | tr -d ' ')
      while read -r pid pgid rest; do
        [ -n "$pid" ] || continue
        if [ "$pgid" = "$own" ]; then kill -KILL "$pid" 2>/dev/null || true
        else kill -KILL -- "-$pgid" 2>/dev/null || true; fi
      done <<< "$left"
      echo "harness: stopped $(printf '%s\n' "$left" | grep -c .) process(es) still running in $SANDBOX" >&2
    fi
  fi
  _harness_teardown_before_leftovers
}
