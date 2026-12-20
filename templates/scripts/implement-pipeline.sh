#!/bin/bash
# Implement pipeline: Pick Build issue → checkout branch → execute tasks via a
# bounded retry loop → push → PR. Each tick attempts up to MAX_ITER passes
# through Claude, parsing the JSON status block emitted at the end of each
# iteration to decide whether to continue. A timeout with confirmed cleanup is
# counted and followed by another while one is left; when none is left, the stage
# ends with 124. Terminal states:
#   COMPLETE                  → push + mark PR ready + move to QA / Build Review
#   NEEDS_HUMAN/STUCK/        → push + draft PR + needs-human label + summary
#   CAP_TIME/PARTIAL            comment + no state move (issue stays in Build)
set -euo pipefail

unset CLAUDECODE 2>/dev/null || true

REPO_DIR="$(pwd)"
SCRIPT_REPO="$(cd "$(dirname "$0")/.." && pwd)"
source "$(dirname "$0")/bureau-config.sh"
bureau_test_wrapper_init || exit 24
source "$(dirname "$0")/bureau-impeccable.sh"

BUREAU_ENV_FILE="${BUREAU_ENV_FILE:-$SCRIPT_REPO/.env}"
# BUREAU_ENV_FILE only, never ./.env: in a stage worktree that is a file the branch controls.
if [ -f "$BUREAU_ENV_FILE" ]; then bureau_load_env --export "$BUREAU_ENV_FILE"
else bureau_secret_set LINEAR_API_KEY || { echo "ERROR: Set LINEAR_API_KEY"; exit 1; }; fi

CLAUDE=(run_stage_for implement)
bureau_secret_copy API_KEY LINEAR_API_KEY

# Retry-loop bounds. MAX_ITER caps the number of Claude passes per tick.
# ITER_TIMEOUT caps charged time per pass; TOTAL_TIMEOUT caps cumulative charged time
# so a single tick can't burn unbounded compute even if every iteration is
# productive. Defaults give ≤90 min worst case before the issue is parked for
# human review. A pass that times out is one of the MAX_ITER passes (v3.2), so
# TOTAL_TIMEOUT, not ITER_TIMEOUT, bounds a stage whose passes time out.
MAX_ITER=$(bureau_number BUREAU_IMPL_MAX_ITER "${BUREAU_IMPL_MAX_ITER-3}" 3 1 1000)
ITER_TIMEOUT=$(bureau_number BUREAU_IMPL_ITER_TIMEOUT "${BUREAU_IMPL_ITER_TIMEOUT-1800}" 1800 1 86400)
TOTAL_TIMEOUT=$(bureau_number BUREAU_IMPL_TOTAL_TIMEOUT "${BUREAU_IMPL_TOTAL_TIMEOUT-5400}" 5400 1 604800)

# The provider adapter enforces per-pass timeouts on both macOS and Linux.

# A held writer must stop retries and every publication path, including EXIT.
_implement_process_checkpoint() {
  local code="${1:-25}" common rc
  common=$(git rev-parse --git-common-dir) || return $?
  if python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-process.py" --root "$common/bureau" --run "${BUREAU_RUN_ID:-}" --exit-code "$code"; then
    return 0
  else
    rc=$?
  fi
  EXIT_PUSH_ARMED=0
  bureau_outcome_signal human_hold || true
  # The shared helper normalizes uncertain work to a hold. Keep a determined
  # shell TERM status while retaining that same hold and refusal to publish.
  [ "$code:$rc" != 143:25 ] || rc=143
  exit "$rc"
}

# refresh_review_context: pull the newest comment for $1 that asks implement
# for fixes and emit the prompt block the implement loop interpolates. Such a
# comment is any of:
#   - a code review's "Code Review: **Changes Requested**" (code-review-pipeline.sh)
#   - a build review BLOCK, "🚫 Code review **BLOCKED** — needs human review."
#   - QA RED, "🔄 QA: tests failing — routing back to Build." (qa-pipeline.sh)
#   - QA NEEDS_HUMAN, "🚫 QA flagged for human review." (qa-pipeline.sh)
#   - the app runtime's review, a `VERDICT: REQUEST_CHANGES` or `VERDICT: BLOCK`
#     line (finish in bureau-runtime.py)
#   - a person's FIXES_NEEDED note
# The three headings with an emoji are matched at the start of the comment,
# byte for byte as every release since v3.0.0 posts them, so comments already
# on tickets count after an upgrade; a comment that only quotes one further
# down is not one. Before v3.2 only Changes Requested, FIXES_NEEDED and
# `VERDICT: REQUEST_CHANGES` counted: a QA RED rework, and a restart from build
# after a BLOCK or a QA NEEDS_HUMAN, ran without the findings. Comments come
# newest first (get_issue_branch_and_comments) and the first match wins,
# whichever stage or person wrote it. The block's label names no stage; the
# comment's own heading says where it comes from.
# Returns empty if there's nothing relevant. Called once per iteration so a
# human comment posted mid-run is seen by the next pass.
refresh_review_context() {
  local issue="$1"
  local blob feedback pattern context=""
  # No fallback to '{}': a failed read would drop the reviewer's requested
  # fixes from the prompt without a word. The caller's `$(…)` ends the stage.
  blob=$(get_issue_branch_and_comments "$issue") || return $?
  pattern='Code Review.*Changes Requested|FIXES_NEEDED'
  pattern+='|\A🚫 Code review \*\*BLOCKED\*\* — needs human review\.'
  pattern+='|\A🔄 QA: tests failing — routing back to Build\.'
  pattern+='|\A🚫 QA flagged for human review\.'
  pattern+='|(?m)^VERDICT: (REQUEST_CHANGES|BLOCK)[[:space:]]*$'
  feedback=$(printf '%s' "$blob" \
    | jq -r --arg re "$pattern" '[.comments[] | select(.body | startswith("Answer: ") or startswith("<!-- bureau-implement-hold:") | not) | select(.body | test($re))][0].body // empty' 2>/dev/null || echo "")
  if [ -n "$feedback" ] && [ "${#feedback}" -gt 20 ]; then
    # Only the selected review comment may be expanded. A human/QA note wins
    # alone, with ordinary feedback keeping the historical bytes and no warning.
    case "${feedback%%$'\n'*}" in
      '🔄 Code Review'*'Changes Requested'*|'## Code Review'*'Changes Requested'*|'Code Review'*'Changes Requested'*|'🚫 Code review **BLOCKED** — needs human review.'*)
        if ! context=$(printf '%s' "$feedback" | ( bureau_without_secrets python3 -I -B "$SCRIPT_REPO/scripts/bureau-review-context.py" \
          --repo "$PWD" --issue "$issue" )); then
          context=""
          # Contain SIGPIPE too: a closed stderr must not abort this shell.
          ( echo 'implement review context: fallback=linear-comment reason=reader-unavailable' >&2 ) || true
        fi
        ;;
    esac
    printf '\n--- Feedback to address (PRIORITY) ---\n%s\nAddress ALL fixes before remaining tasks.\n' "$feedback"
    case "$feedback" in
      '🔄 QA: tests failing — routing back to Build.'*$'\nFlaky: passed on one rerun; failed tests: '*)
        printf '\nIf inspection finds no product or harness defect and the unchanged configured gate passes, report COMPLETE without edits and note "no change needed, QA red looks flaky". A still-red gate or an independent blocker keeps its normal hold; never skip tests or invent a change to clear QA.\n'
        ;;
    esac
    printf '%s\n' '--- End feedback ---'
    [ -z "$context" ] || printf '\n%s\n' "$context"
  fi
}

# open_or_update_pr_draft: ensure a draft PR exists for $BRANCH; emit its URL.
# Used during intermediate iterations and on non-COMPLETE terminal states so
# reviewers can see in-flight work without QA/code-review picking it up.
# push_branch_loud <label> [status] [rev]: push $BRANCH to origin; on failure
# say so loudly, and carry on — or, with `status`, return git's exit code so
# the caller can decide. Only the end-of-run push uses it: after it the ticket
# is handed on, and a hand-off of work that is not on origin must not happen.
# rev (default HEAD) is what gets pushed; push_if_ahead passes the commit a
# hook started from when the hook moved HEAD.
#
# Carried over from an installation. Every push here used to end
# in `|| true`, so a failed push left no trace: whether the branch was out
# could only be learned by diffing origin against the worktree. Now a failure
# names branch, exit code and git's own output on stderr, distinct from
# progress noise. It stays non-fatal on purpose — a flaky network must not end
# a ticket mid-flight; the end-of-run push retries.
#
# The trap: this script runs under `set -euo pipefail`, and
#     push_out=$(git push …); rc=$?          # WRONG
# aborts the run the moment the push fails. Only a command in an `if`
# condition is exempt from `set -e`, and only in the else-branch of the
# un-negated form is `$?` git's own code (`if ! …` has already turned it to 0).
#
# The target is HEAD:refs/heads/$BRANCH. Plain HEAD has no target when HEAD is
# detached (an installation swallowed two such pushes while
# the run walked on to QA). Installation A's HEAD:"$BRANCH" fixes that only while
# the branch already exists on origin: for a new one git cannot tell that the
# name is meant as a branch and refuses ("not a full refname").
# Ordinary callers checkpoint before publication. This low-level helper also
# serves failure/EXIT preservation pushes, which must send already made commits
# even after withdrawal or a signal, without another authorization read.
push_branch_loud() {
  local label="$1" mode="${2:-}" rev="${3:-HEAD}" push_out rc
  if [ "${BUREAU_DRY_RUN:-0}" = "1" ]; then
    echo "  [DRY_RUN] would: git push -u origin $rev:refs/heads/$BRANCH ($label)"
    return 0
  fi
  if push_out=$(bureau_publish_stage "$rev" 2>&1); then
    :
  else
    rc=$?
    # The report comes from a subshell: on a way out after a hang-up stderr can
    # be a terminal or a pipe that is gone, and a failed write (under set -e, or
    # by SIGPIPE in bash 3.2) would end the stage with 141 instead of its own code.
    if [ "$mode" = status ]; then
      # The caller compares HEAD with origin/$BRANCH and says what is missing.
      ( echo "  ✗✗ PUSH FAILED ($label): branch '$BRANCH' — git exit $rc" >&2
        printf '%s\n' "$push_out" | sed 's/^/       git: /' >&2 ) || true
      return "$rc"
    fi
    ( echo "  ✗✗ PUSH FAILED ($label): branch '$BRANCH' is NOT on origin — git exit $rc" >&2
      printf '%s\n' "$push_out" | sed 's/^/       git: /' >&2
      echo "  ✗✗ the work is only in this worktree until a later push succeeds" >&2 ) || true
    # Boundary holds and stale preparation cannot be softened into a
    # best-effort iteration success. Ordinary push failures retain retries.
    case "$rc" in 17|20|24|25) return "$rc" ;; esac
  fi
  return 0
}

# push_confirmed <label> <count> [rev]: one line once a push went through —
# the branch, how many commits origin lacked before it (an empty count: the
# comparison could not be read) and the head it pushed (rev, HEAD by default).
# push_branch_loud speaks only on failure, so a log used to announce a push and
# never confirm it. The write cannot end the stage (a terminal that went away).
push_confirmed() {
  [ "${BUREAU_DRY_RUN:-0}" != 1 ] || return 0
  local count="$2" head
  head=$(git rev-parse --short "${3:-HEAD}" 2>/dev/null) || head="unreadable"
  if [ -n "$count" ]; then count="$count commit(s) origin lacked"
  else count="origin/$BRANCH could not be compared before the push"; fi
  ( echo "  pushed $BRANCH ($1): $count, head $head" ) || true
}

# push_if_ahead <why> [rev]: the push on every way out that does not reach the
# end-of-run push: a provider pass that failed — any exit but 0 and 124 — or
# timed out with no pass left (end_timed_out), the EXIT trap (_push_on_exit:
# a signal, a crash, an unusable Linear, a failed /goal run), and the commit a
# post-implement hook started from when the hook moved HEAD. It pushes rev
# (HEAD by default) whenever origin/$BRANCH lacks commits of it, whatever
# agents.implement.push_each_iteration says and whether or not a pass has
# completed yet: push_iteration runs only after a pass that returned, so the
# commits of a first pass that died used to stay in the worktree. An unreadable
# comparison counts as ahead, as for the end-of-run push. Best effort and loud
# on failure like every push here; the caller keeps its exit code. It disarms
# the EXIT trap first (EXIT_PUSH_ARMED), so nothing is pushed twice. Its writes
# to stderr come from a subshell: after a hang-up stderr is a terminal or a
# pipe that is gone, and a failed write (under set -e, or by SIGPIPE in bash
# 3.2 even without it) would end the stage before the push it announces.
#
# The bound on an interrupt: the push runs in the stage's own process group —
# nothing here starts a session or group of its own — which is the group
# bureau-runtime.py sends the stop signal to and kills with SIGKILL when its
# grace ends (stop_grace). A push in flight ends with the rest of the stage,
# and one that hangs on a remote cannot hold a stop past that grace.
push_if_ahead() {
  local why="$1" rev="${2:-HEAD}" ahead
  EXIT_PUSH_ARMED=0
  ahead=$(git rev-list --count "origin/$BRANCH..$rev" 2>/dev/null) || ahead=""
  [ "$ahead" != 0 ] || return 0
  ( echo "  pushing ${ahead:-the} commit(s) of $BRANCH that origin lacks before the stage ends ($why)" >&2 ) || true
  if push_branch_loud "$why" status "$rev"; then
    push_confirmed "$why" "$ahead" "$rev"
  else
    ( echo "  ✗✗ the work is only in this worktree until a later push succeeds" >&2 ) || true
  fi
  return 0
}

# run_post_implement_command: the optional repo.post_implement_command hook
# (.bureau.json), for a repo that has to derive files from an implementation
# run — regenerate generated docs or contracts — before anyone sees the branch.
#
# Runs wherever the stage releases the work for review: when the terminal
# status is COMPLETE (hand-off to QA or Build Review), and when it is PARTIAL
# with commits (the PR is marked ready so CI runs). COMPLETE already
# implies commits beyond origin/main — both paths turn a COMPLETE on an empty
# branch into STUCK before this point. A failing hook turns either
# into the POST_IMPLEMENT_FAILED halt, whose PR stays a draft.
# It does not depend on whether THIS run committed: after a
# halt on the hook, a human fixes it and removes needs-human, and the next run
# typically finds the tasks done and commits nothing — the hook must still run
# before that run hands the ticket on. So the command must be idempotent and
# exit 0 when there is nothing to commit (a bare `git commit` exits 1 then).
# Never runs in a dry run. It runs after the loop and before the squash-range
# check and the final push, in the implement worktree via `bash -o pipefail -c`
# (the review build check's convention), with no stdin, with BUREAU_ISSUE and
# BUREAU_BRANCH set, without the Bureau secrets (bureau_untrusted_env,
# repo.untrusted_env), and bounded by BUREAU_POST_IMPLEMENT_TIMEOUT (default
# 900 s, never above the stage's TOTAL_TIMEOUT). On a timeout the runner sends
# SIGTERM to the hook's whole process group and, after a 5 s grace, SIGKILL to
# whatever is left of it. The hook commits its own output: its commits go
# through the squash-range check (a CI suppressor in its message halts like any
# other) and are pushed with the rest (AHEAD_OF_ORIGIN is read after the hook).
#
# It fails — POST_IMPLEMENT_FAILED=1, and the stage halts with 14 after the
# usual halt bookkeeping — when it exits non-zero or times out, when it leaves
# changes it did not commit (new entries in `git status` compared with before
# it ran, or new content in a path that was already uncommitted before it ran
# and still is; nothing is deleted, so the worker keeps the worktree for a
# human to look at), or when HEAD is no longer a descendant of the commit it
# started from (then the final push is skipped: pushing would publish
# rewritten history).
# Uncertain cleanup instead keeps a durable hold and stops before publication,
# retaining a determined timeout/cancellation exit (124/130), otherwise 25.
POST_IMPLEMENT_FAILED=0
POST_IMPLEMENT_EXIT_CODE=14
POST_IMPLEMENT_HEAD_REWRITTEN=0
POST_IMPLEMENT_REPORT=""
POST_IMPLEMENT_RUNNER_PID=""
POST_IMPLEMENT_CANCEL_FILE=""
POST_IMPLEMENT_LAUNCH_MARKER=""
POST_IMPLEMENT_HOLD_FILE=""
POST_IMPLEMENT_SIGNAL_TRAPS=""
POST_IMPLEMENT_BOUNDARY_SNAPSHOT=""
_close_post_implement_hold() {
  [ -n "$POST_IMPLEMENT_HOLD_FILE" ] || return 0
  # Called only after wait (or when no job was launched). An adopted hold
  # without a stopped receipt stays on disk for the existing checkpoint.
  python3 -I -B -c '
import runpy, sys
pg = runpy.run_path(sys.argv[1])
if not pg["ProcessHold"].complete_join(sys.argv[2]):
    print("post-implement termination uncertain: unfinished runner hold", file=sys.stderr)
' "$_BUREAU_SCRIPTS_DIR/bureau-process.py" "$POST_IMPLEMENT_HOLD_FILE" || true
  POST_IMPLEMENT_HOLD_FILE=""
}
_stop_post_implement_runner() {
  # EXIT must finish the join even if a second stop signal reaches the stage.
  trap '' HUP INT TERM
  local pid="${POST_IMPLEMENT_RUNNER_PID:-}" last saved_traps="$POST_IMPLEMENT_SIGNAL_TRAPS" deadline job alive code="${1:-25}"
  if [ -z "${POST_IMPLEMENT_CANCEL_FILE:-}" ]; then
    trap - HUP INT TERM
    eval "$saved_traps"
    return 0
  fi
  if [ -z "$pid" ] && [ -n "$POST_IMPLEMENT_LAUNCH_MARKER" ]; then
    # TERM can arrive after the fork but before PID registration. $! already
    # names that child; the pre-fork value distinguishes a job never launched.
    # Bash 3.2's nounset also rejects ${!:-}, so read it with nounset off locally.
    last=$(set +u; printf 'previous:%s' "$!")
    [ "$last" = "$POST_IMPLEMENT_LAUNCH_MARKER" ] || pid=$!
  fi
  # The job is the environment wrapper, not necessarily the Python runner.
  # Let the runner signal/reap its own group and close (or retain) its hold.
  : > "$POST_IMPLEMENT_CANCEL_FILE"
  if [ -n "$pid" ]; then
    deadline=$((SECONDS + 15))
    while :; do
      # Consult Bash's own jobs, including stopped jobs, without a PID probe
      # whose permission error could be mistaken for completion.
      alive=0
      for job in $(jobs -pr; jobs -ps); do
        if [ "$job" = "$pid" ]; then alive=1; break; fi
      done
      [ "$alive" = 1 ] || break
      if [ "$SECONDS" -ge "$deadline" ]; then
        # Keep the pre-fork hold and cancel file; neither ownership nor
        # publication may proceed without a completed join.
        EXIT_PUSH_ARMED=0
        bureau_outcome_signal human_hold || true
        trap - HUP INT TERM
        eval "$saved_traps"
        case "$code" in 124|130|143) ;; *) code=25 ;; esac
        exit "$code"
      fi
      sleep 0.1
    done
    wait "$pid" 2>/dev/null || true
  fi
  _close_post_implement_hold
  POST_IMPLEMENT_RUNNER_PID=""
  POST_IMPLEMENT_LAUNCH_MARKER=""
  rm -f "$POST_IMPLEMENT_CANCEL_FILE"
  POST_IMPLEMENT_CANCEL_FILE=""
  trap - HUP INT TERM
  eval "$saved_traps"
}
_POST_IMPLEMENT_RUNNER='
import importlib.util, os, signal, subprocess, sys, time
from pathlib import Path
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("bureau_process", Path(sys.argv[4]) / "bureau-process.py")
pg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pg)
limit, cmd, status_file = int(sys.argv[1]), sys.argv[2], sys.argv[3]
hold = pg.ProcessHold.adopt(sys.argv[5])
if Path(status_file + ".cancel").exists():
    hold.close(stopped=True)
    sys.exit(143)
child = None
outcome = None
def signal_group(signum):
    try:
        hold.signal(child, signum)
    except OSError as exc:
        print("post-implement termination uncertain: " + str(exc), file=sys.stderr)
def stop(code, why):
    global outcome
    outcome = code
    try:
        with open(status_file, "w") as f:
            f.write(why)
    finally:
        signal_group(signal.SIGTERM)
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        try:
            hold.cleanup(child)
        except pg.TerminationUncertain as exc:
            print("post-implement termination uncertain: " + str(exc), file=sys.stderr)
        sys.exit(code)
try:
    if Path(status_file + ".cancel").exists():
        outcome = 143
        sys.exit(outcome)
    if len(sys.argv) > 6 and sys.argv[6]:
        try:
            spec = importlib.util.spec_from_file_location("hook_wrapper", Path(sys.argv[4]) / "bureau-test-wrapper.py")
            wrapper = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = wrapper
            spec.loader.exec_module(wrapper)
            route = wrapper.load_context(sys.argv[6], Path.cwd(), sys.argv[7], wrapper.read_clock_key(int(sys.argv[8])))
            result = route.stream(["bash", "--noprofile", "--norc", "-o", "pipefail", "-c", cmd],
                                  repo=Path.cwd(), timeout=limit, environ=os.environ,
                                  cancel_check=lambda: Path(status_file + ".cancel").exists())
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
            print("Test wrapper: " + str(exc), file=sys.stderr)
            outcome = 24
            wrapper.write_stop_marker(outcome, str(exc))
            sys.exit(outcome)
        outcome = wrapper.status(result.code)
        if result.kind != "child-result":
            print("Test wrapper: " + result.reason, file=sys.stderr)
            Path(status_file).write_text(result.reason)
            wrapper.write_stop_marker(outcome, result.reason)
        if result.kind == "cleanup-uncertain": hold.uncertain = True
        sys.exit(outcome)
    child = subprocess.Popen(["bash", "--noprofile", "--norc", "-o", "pipefail", "-c", cmd], stdin=subprocess.DEVNULL, start_new_session=True)
    for sig, code in ((signal.SIGINT, 130), (signal.SIGTERM, 143), (signal.SIGHUP, 129)):
        signal.signal(sig, lambda *_, c=code: stop(c, "signal"))
    deadline = time.monotonic() + limit
    while True:
        if Path(status_file + ".cancel").exists():
            stop(143, "signal")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            stop(124, "timeout")
        try:
            rc = child.wait(timeout=min(remaining, 0.1))
            break
        except subprocess.TimeoutExpired:
            pass
    outcome = 128 - rc if rc < 0 else rc
    sys.exit(outcome)
finally:
    try:
        if child and child.poll() is None:
            hold.cleanup(child)
    except pg.TerminationUncertain as exc:
        print("post-implement termination uncertain: " + str(exc), file=sys.stderr)
    finally:
        hold.close(stopped=not hold.uncertain)
    if hold.uncertain:
        sys.exit(pg.uncertain_exit(outcome))
'
# A path that is already uncommitted when the hook starts (` M a.txt`, an
# untracked file) keeps the same `git status` line however much the hook adds
# to it, so the line comparison alone cannot see the hook change it. The
# helpers below record the content of every such path before the hook and
# name the ones that are still uncommitted afterwards with other content.
# Paths come from `git status -z` (any byte in a name is safe), with renames
# split into a deletion and an addition.
#
# _post_implement_hash_paths <path>...: one line per path, in order: the
# content hash of a regular file, "link:" and the hash of the target text for
# a symlink (what git stores for it; the file it points to may change and be
# committed while the link stays as it was), "absent" for anything else
# (deleted, a directory). All regular files go through one `git hash-object`
# call (xargs splits a long list); one call per path only when that fails (a
# file vanished).
_post_implement_hash_paths() {
  local p out h i=0 n=0
  local -a hashes
  for p in "$@"; do
    if [ -f "$p" ] && [ ! -L "$p" ]; then n=$((n + 1)); fi
  done
  out=""
  if [ "$n" -gt 0 ]; then
    out=$(for p in "$@"; do if [ -f "$p" ] && [ ! -L "$p" ]; then printf '%s\0' "$p"; fi; done \
      | bureau_without_secrets xargs -0 git hash-object --no-filters -- 2>/dev/null) || out=""
  fi
  hashes=()
  if [ -n "$out" ]; then
    while IFS= read -r h; do hashes+=("$h"); done <<< "$out"
  fi
  for p in "$@"; do
    if [ -L "$p" ]; then
      echo "link:$(readlink "./$p" | git hash-object --stdin 2>/dev/null)"
    elif [ ! -f "$p" ]; then
      echo absent
    elif [ "${#hashes[@]}" -eq "$n" ]; then
      echo "${hashes[$i]}"
      i=$((i + 1))
    else
      git hash-object --no-filters -- "$p" 2>/dev/null || echo absent
    fi
  done
}
# _post_implement_dirty_snapshot <file>: write "<hash><TAB><path>\0" for
# every path `git status` lists now.
_post_implement_dirty_snapshot() {
  local entry h i=0
  local -a paths
  paths=()
  while IFS= read -r -d '' entry; do
    paths+=("${entry:3}")
  done < <(git status --porcelain -z --no-renames --untracked-files=all)
  : > "$1"
  [ "${#paths[@]}" -gt 0 ] || return 0
  while IFS= read -r h; do
    printf '%s\t%s\0' "$h" "${paths[$i]}" >> "$1"
    i=$((i + 1))
  done < <(_post_implement_hash_paths "${paths[@]}")
}
# _post_implement_changed_dirty <file>: print, one per line, each path of the
# snapshot whose content changed and that `git status` still lists, unless it
# changes again within _POST_IMPLEMENT_SETTLE seconds after the command has
# ended. Such a path is being written by something that is still running,
# typically a process the agent left behind (the provider stops its process
# group only on a timeout or an interrupt, not after a normal turn); it is
# named on stderr and not counted. A writer slower than that can still be
# counted against the command. The wait happens only when there is a path to
# blame.
_POST_IMPLEMENT_SETTLE=2
_post_implement_changed_dirty() {
  local record now again i=0 j=0
  local -a paths hashes blamed blamed_now
  paths=()
  hashes=()
  blamed=()
  blamed_now=()
  while IFS= read -r -d '' record; do
    hashes+=("${record%%$'\t'*}")
    paths+=("${record#*$'\t'}")
  done < "$1"
  [ "${#paths[@]}" -gt 0 ] || return 0
  while IFS= read -r now; do
    if [ "$now" != "${hashes[$i]}" ] \
      && [ -n "$(git --literal-pathspecs status --porcelain --untracked-files=all -- "${paths[$i]}")" ]; then
      blamed+=("${paths[$i]}")
      blamed_now+=("$now")
    fi
    i=$((i + 1))
  done < <(_post_implement_hash_paths "${paths[@]}")
  [ "${#blamed[@]}" -gt 0 ] || return 0
  sleep "$_POST_IMPLEMENT_SETTLE"
  while IFS= read -r again; do
    if [ "$again" = "${blamed_now[$j]}" ]; then
      printf '%s\n' "${blamed[$j]}"
    else
      echo "  repo.post_implement_command: not counted, still changing after the command ended: ${blamed[$j]}" >&2
    fi
    j=$((j + 1))
  done < <(_post_implement_hash_paths "${blamed[@]}")
}
run_post_implement_command() {
  local cmd limit before before_status after_status new_dirty changed_dirty dirty_snapshot rc log status_file why reason hook_commits common boundary_snapshot boundary_rc=0
  local routing_args=()
  cmd=$(bureau_get '.repo.post_implement_command // empty')
  [ -n "$cmd" ] || return 0
  if [ "$STATUS" != COMPLETE ] && ! { [ "$STATUS" = PARTIAL ] && [ "$COMMITS_TOTAL" -gt 0 ]; }; then
    echo "  repo.post_implement_command: skipped (status $STATUS does not release the work for review)"
    return 0
  fi
  if [ "${BUREAU_DRY_RUN:-0}" = "1" ]; then
    echo "  [DRY_RUN] would run repo.post_implement_command: $cmd"
    return 0
  fi
  # Branch code: it runs without the Bureau secrets (bureau_untrusted_env,
  # bureau-env.sh). When that environment cannot be built the hook is not run
  # and counts as failed — the halt below still pushes this run's commits,
  # where an exit 24 here would leave them unpushed.
  if ! bureau_untrusted_env --check; then
    POST_IMPLEMENT_FAILED=1
    POST_IMPLEMENT_REPORT="repo.post_implement_command was not run: repo.untrusted_env is not absent, \"default\" or \"clean\", so the environment without the Bureau secrets could not be built.
command: ${cmd}"
    echo "  ✗✗ repo.post_implement_command not run: repo.untrusted_env is invalid" >&2
    return 0
  fi
  limit=$(bureau_number BUREAU_POST_IMPLEMENT_TIMEOUT "${BUREAU_POST_IMPLEMENT_TIMEOUT-900}" 900 1 604800)
  [ "$limit" -le "$TOTAL_TIMEOUT" ] || limit="$TOTAL_TIMEOUT"
  before=$(git rev-parse HEAD)
  log=$(mktemp "${TMPDIR:-/tmp}/bureau-post-implement.XXXXXX")
  status_file="$log.why"
  if ! bureau_wrapper_begin; then
    POST_IMPLEMENT_FAILED=1
    POST_IMPLEMENT_EXIT_CODE=24
    POST_IMPLEMENT_REPORT="repo.post_implement_command was not run: wrapper stop report setup failed.
command: ${cmd}"
    rm -f "$log"
    return 0
  fi
  if [ -n "${BUREAU_TEST_WRAPPER_CONTEXT:-}" ]; then
    routing_args=("$BUREAU_TEST_WRAPPER_CONTEXT" "$BUREAU_TEST_WRAPPER_DIGEST" 9)
  fi
  common=$(git rev-parse --git-common-dir)
  boundary_snapshot=$(mktemp) || return 24
  POST_IMPLEMENT_BOUNDARY_SNAPSHOT="$boundary_snapshot"
  bureau_agent_boundary_begin post_implement "$boundary_snapshot" || boundary_rc=$?
  if [ "$boundary_rc" != 0 ]; then
    POST_IMPLEMENT_BOUNDARY_SNAPSHOT=""
    rm -f "$boundary_snapshot" "$log"
    [ "$boundary_rc" != 25 ] || bureau_boundary_hold implement
    exit "$boundary_rc"
  fi
  # Observe the command, excluding boundary transport bookkeeping.
  before_status=$(git status --porcelain --untracked-files=all | LC_ALL=C sort)
  dirty_snapshot=$(mktemp "${TMPDIR:-/tmp}/bureau-post-implement-dirty.XXXXXX")
  _post_implement_dirty_snapshot "$dirty_snapshot"
  echo "  Running repo.post_implement_command (limit ${limit}s): $cmd"
  # The durable record precedes the fork, environment setup and Python startup.
  # Unlock the creator's handle; the runner adopts this same record, never a
  # second hold. Only a completed wrapper join may remove it.
  if ! POST_IMPLEMENT_HOLD_FILE=$(python3 -I -B -c '
import runpy, sys
from pathlib import Path
pg = runpy.run_path(sys.argv[1])
hold = pg["ProcessHold"](sys.argv[2], "post_implement", Path.cwd(), run_id=sys.argv[3], issue=sys.argv[4])
print(hold.path.resolve())
hold.close()
' "$_BUREAU_SCRIPTS_DIR/bureau-process.py" "$common/bureau" "${BUREAU_RUN_ID:-}" "$ISSUE"); then
    POST_IMPLEMENT_FAILED=1
    POST_IMPLEMENT_REPORT="repo.post_implement_command was not run: its process hold could not be created.
command: ${cmd}"
    echo "  ✗✗ repo.post_implement_command not run: process hold creation failed" >&2
    rm -f "$dirty_snapshot" "$log"
    _implement_process_checkpoint 14
    # Nothing was launched. Complete the same validation before allowing
    # preservation of the already validated pre-hook work.
    bureau_agent_boundary_end "$boundary_snapshot" "$boundary_snapshot.attempts" || boundary_rc=$?
    POST_IMPLEMENT_BOUNDARY_SNAPSHOT=""
    rm -f "$boundary_snapshot" "$boundary_snapshot.attempts"
    if [ "$boundary_rc" != 0 ]; then
      [ "$boundary_rc" != 25 ] || bureau_boundary_hold implement
      exit "$boundary_rc"
    fi
    return 0
  fi
  POST_IMPLEMENT_CANCEL_FILE="$status_file.cancel"
  POST_IMPLEMENT_LAUNCH_MARKER=$(set +u; printf 'previous:%s' "$!")
  (
    # A signal to the stage group must not kill this wrapper before it joins
    # the runner. Python installs its own handlers; EXIT also requests a stop.
    trap ':' HUP INT TERM
    [ ! -e "$POST_IMPLEMENT_CANCEL_FILE" ] || exit 143
    # The runner checks again after the environment wrapper finishes setup.
    bureau_wrapper_coordinator bureau_untrusted_env BUREAU_ISSUE="$ISSUE" BUREAU_BRANCH="$BRANCH" python3 -I -B -c "$_POST_IMPLEMENT_RUNNER" "$limit" "$cmd" "$status_file" "$_BUREAU_SCRIPTS_DIR" "$POST_IMPLEMENT_HOLD_FILE" ${routing_args[@]+"${routing_args[@]}"}
  ) >"$log" 2>&1 &
  POST_IMPLEMENT_RUNNER_PID=$!
  POST_IMPLEMENT_LAUNCH_MARKER=""
  if wait "$POST_IMPLEMENT_RUNNER_PID"; then
    rc=0
  else
    rc=$?
  fi
  POST_IMPLEMENT_RUNNER_PID=""
  _close_post_implement_hold
  rm -f "$POST_IMPLEMENT_CANCEL_FILE"
  POST_IMPLEMENT_CANCEL_FILE=""
  _implement_process_checkpoint "$rc"
  if bureau_wrapper_stopped; then POST_IMPLEMENT_EXIT_CODE="$rc"; fi
  why=$(cat "$status_file" 2>/dev/null || true)
  rm -f "$status_file"
  tail -20 "$log" | sed 's/^/    /'
  reason=""
  if [ "$why" = timeout ]; then
    reason="timed out after ${limit}s"
  elif [ "$why" = signal ]; then
    reason="was interrupted by a signal (exit $rc)"
  elif [ "$rc" != 0 ]; then
    reason="exited $rc"
  fi
  if git merge-base --is-ancestor "$before" HEAD 2>/dev/null; then
    hook_commits=$(git rev-list --count "$before..HEAD")
  else
    hook_commits=0
    POST_IMPLEMENT_HEAD_REWRITTEN=1
    reason="${reason:+$reason; }moved HEAD off the commit it started from (${before:0:12})"
  fi
  after_status=$(git status --porcelain --untracked-files=all | LC_ALL=C sort)
  new_dirty=$(LC_ALL=C comm -13 <(printf '%s\n' "$before_status") <(printf '%s\n' "$after_status") | sed '/^$/d')
  changed_dirty=$(_post_implement_changed_dirty "$dirty_snapshot")
  rm -f "$dirty_snapshot"
  bureau_agent_boundary_end "$boundary_snapshot" "$boundary_snapshot.attempts" || boundary_rc=$?
  POST_IMPLEMENT_BOUNDARY_SNAPSHOT=""
  rm -f "$boundary_snapshot" "$boundary_snapshot.attempts"
  if [ "$boundary_rc" != 0 ]; then
    [ "$boundary_rc" != 25 ] || bureau_boundary_hold implement
    exit "$boundary_rc"
  fi
  if [ -n "$new_dirty" ] || [ -n "$changed_dirty" ]; then
    reason="${reason:+$reason; }left changes it did not commit"
  fi
  if [ -z "$reason" ]; then
    echo "  repo.post_implement_command: ok, ${hook_commits} commit(s)"
    rm -f "$log"
    return 0
  fi
  POST_IMPLEMENT_FAILED=1
  POST_IMPLEMENT_REPORT="repo.post_implement_command ${reason}.
command: ${cmd}
last lines of its output:
$(tail -20 "$log")"
  if [ -n "$new_dirty" ]; then
    POST_IMPLEMENT_REPORT="${POST_IMPLEMENT_REPORT}
uncommitted changes it left (kept in the worktree):
${new_dirty}"
  fi
  if [ -n "$changed_dirty" ]; then
    POST_IMPLEMENT_REPORT="${POST_IMPLEMENT_REPORT}
files that were uncommitted before it ran and that it changed further (kept in the worktree):
${changed_dirty}"
  fi
  rm -f "$log"
  echo "  ✗✗ repo.post_implement_command ${reason}" >&2
  return 0
}

open_or_update_pr_draft() {
  case $- in
    (*x*) set +x; local _bpub_trace=1 ;;
    (*) local _bpub_trace=0 ;;
  esac
  local issue="$1" title="$2"
  if [ "${BUREAU_DRY_RUN:-0}" = "1" ]; then
    echo "<dry-run: would create/update draft PR>"
    if [ "$_bpub_trace" = 1 ]; then set -x; fi
    return 0
  fi
  local existing
  existing=$(bureau_gh_pr_retry "$BRANCH" list --head "$BRANCH" --json number --jq '.[0].number') || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 18; }
  if [ -n "$existing" ] && [ "$existing" != null ]; then
    bureau_gh_pr_retry "$BRANCH" view "$existing" --json url --jq '.url'
  else
    bureau_ticket_checkpoint "$ISSUE"
    local publish_title publish_body body
    publish_title=$(printf '%s' "$issue: $title" | bureau_redact --text && printf x) || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 18; }
    publish_title=${publish_title%x}
    body="## Summary
Implementation of $issue: $title (in progress).

Draft PR — see Linear issue for status.

Generated with [Claude Code](https://claude.com/claude-code)"
    publish_body=$(printf '%s' "$body" | bureau_redact --text && printf x) || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 18; }
    publish_body=${publish_body%x}
    bureau_gh_pr_retry "$BRANCH" create --draft \
      --title "$publish_title" \
      --body "$publish_body"
  fi
  local _bpub_rc=$?
  if [ "$_bpub_trace" = 1 ]; then set -x; fi
  return "$_bpub_rc"
}

# open_or_update_pr_ready: ensure a ready-for-review PR exists for $BRANCH;
# if it was previously draft, mark it ready. Used on COMPLETE.
open_or_update_pr_ready() {
  case $- in
    (*x*) set +x; local _bpub_trace=1 ;;
    (*) local _bpub_trace=0 ;;
  esac
  local issue="$1" title="$2"
  if [ "${BUREAU_DRY_RUN:-0}" = "1" ]; then
    echo "<dry-run: would create or mark-ready PR>"
    if [ "$_bpub_trace" = 1 ]; then set -x; fi
    return 0
  fi
  local existing
  existing=$(bureau_gh_pr_retry "$BRANCH" list --head "$BRANCH" --json number --jq '.[0].number') || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 18; }
  if [ -n "$existing" ] && [ "$existing" != null ]; then
    # Complete the ready step before handing the pushed branch on.
    bureau_ticket_checkpoint "$ISSUE"
    bureau_gh_pr_retry "$BRANCH" ready "$existing" >/dev/null || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 18; }
    bureau_gh_pr_retry "$BRANCH" view "$existing" --json url --jq '.url'
  else
    bureau_ticket_checkpoint "$ISSUE"
    local publish_title publish_body body
    publish_title=$(printf '%s' "$issue: $title" | bureau_redact --text && printf x) || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 18; }
    publish_title=${publish_title%x}
    body="## Summary
Implementation of $issue: $title

Implemented from tasks.md spec.
See Linear issue for full context.

Generated with [Claude Code](https://claude.com/claude-code)"
    publish_body=$(printf '%s' "$body" | bureau_redact --text && printf x) || { if [ "$_bpub_trace" = 1 ]; then set -x; fi; return 18; }
    publish_body=${publish_body%x}
    bureau_gh_pr_retry "$BRANCH" create \
      --title "$publish_title" \
      --body "$publish_body"
  fi
  local _bpub_rc=$?
  if [ "$_bpub_trace" = 1 ]; then set -x; fi
  return "$_bpub_rc"
}

# build_summary_comment: format the consolidated Linear comment posted at the
# end of the pipeline, regardless of terminal status. Takes status, total
# tasks done across iterations, per-iteration log, and PR URL.
# Provider fields enter this summary through parse_claude_json; the final body
# also receives comment-only projection without changing status or routing.
build_summary_comment() {
  local status="$1" total_tasks="$2" iter_log="$3" pr_url="$4"
  local header
  case "$status" in
    COMPLETE)    header="🛠️ Implementation complete." ;;
    NEEDS_HUMAN) header="🚧 Implementation halted: NEEDS_HUMAN — Claude flagged tasks requiring human judgment." ;;
    STUCK)       header="🚧 Implementation stuck — no progress in last iteration (no commits, no [X] marks, no review fixes)." ;;
    CAP_TIME)    header="🚧 Implementation hit total time cap (${TOTAL_TIMEOUT}s) before completing." ;;
    PARTIAL)     header="🚧 Implementation made partial progress but exhausted iteration cap (${MAX_ITER}) without COMPLETE." ;;
    CI_MARKER)   header="🚧 Halted before hand-off: a commit in the squash range carries an entry of scripts/ci-skip-markers.txt, or the range could not be checked. Nothing went to QA or Build Review. Reword the message(s) named below, then remove needs-human." ;;
    POST_IMPLEMENT_FAILED) header="🚧 Halted before the work was released for review: repo.post_implement_command failed. Nothing went to QA or Build Review, and the PR stays a draft. Fix the command or the files it derives from, then remove needs-human: the next run executes the command again before it releases the work, even when it has nothing else to commit, so the command must be idempotent and exit 0 when there is nothing to commit." ;;
    *)           header="🚧 Implementation ended with status=$status." ;;
  esac
  printf '%s\n\n**Total tasks done across iterations:** %s\n**Branch:** `%s`\n**PR:** %s\n\nIteration log:\n```\n%s```\n' \
    "$header" "$total_tasks" "$BRANCH" "$pr_url" "$iter_log"
  if [ "$status" = "CI_MARKER" ]; then
    printf '\nSquash-range check:\n```\n%s\n```\n' "$SQUASH_REPORT"
  fi
  if [ "$POST_IMPLEMENT_FAILED" = 1 ]; then
    printf '\nPost-implement command:\n```\n%s\n```\n' "$POST_IMPLEMENT_REPORT"
  fi
}

precondition_linear

if [ -n "${1:-}" ]; then
  ISSUE="$1"
  echo "Using specified issue: $ISSUE"
else
  echo "Picking next Build issue..."
  ISSUE=$(pipeline_pick_next "$(basename "$0")")

  if [ -z "$ISSUE" ] || [[ ! "$ISSUE" =~ ^[A-Z]+-[0-9]+$ ]]; then
    echo "No qualifying issues found. Queue empty."
    exit 2
  fi
  echo "Picked: $ISSUE"
fi

# State guard runs unconditionally — queue-loop preselects an issue and then
# spawns the pipeline seconds later; in that window the state can change
# (parallel rebase agent, human intervention). Confirm the issue is still in
# Build before doing any work.
IMPLEMENT_CONTEXT=$(bureau_implementation_context "$ISSUE")
precondition_runner implement
bureau_stage_enter "$ISSUE" "$@"

ACTUAL_STATE=$(get_issue_state "$ISSUE")
bureau_ticket_checkpoint "$ISSUE" latched
if [ "$ACTUAL_STATE" != "Build" ]; then
  echo "  WARNING: $ISSUE is in '$ACTUAL_STATE', not 'Build'. Skipping."
  exit 2
fi

echo ""
echo "═══════════════════════════════════════"
echo "  Implement Pipeline: $ISSUE"
echo "═══════════════════════════════════════"
echo ""

echo "→ Fetching issue details..."
ISSUE_DETAIL=$(get_issue_detail "$ISSUE")
ISSUE_TITLE=$(echo "$ISSUE_DETAIL" | jq -r '.title // empty')
ISSUE_DESC=$(echo "$ISSUE_DETAIL" | jq -r '.description // empty')
PROJECT_NAME=$(echo "$ISSUE_DETAIL" | jq -r '.project.name // empty')
PROJECT_DESC=$(echo "$ISSUE_DETAIL" | jq -r '.project.description // empty')
echo "  $ISSUE: $ISSUE_TITLE"

echo "→ Finding branch and prior review feedback..."
# Single GraphQL roundtrip for both branch resolution and comment scan; the
# comment array is reused below to extract any prior 'Changes Requested' block.
ISSUE_BLOB=$(get_issue_branch_and_comments "$ISSUE")
BRANCH=$(printf '%s' "$ISSUE_BLOB" | jq -r '.branch // empty')

# fail loud — no silent fresh-from-main fallback. Spec pipeline must
# have produced a branch with artifacts before implement can run. The legacy
# behaviour silently created a new branch from main on lookup failure and
# burned Claude tokens on implementations with zero spec context.
if [ -z "$BRANCH" ] || [[ "$BRANCH" == *" "* ]] || [[ ${#BRANCH} -gt 200 ]]; then
  echo "  ERROR: no bureau-branch marker found for $ISSUE."
  post_comment "$ISSUE" "❌ Implement pipeline cannot start: no bureau-branch marker on this issue. The spec pipeline must produce a branch before implement can run. Routing back to Triage." || true
  move_issue "$ISSUE" "$BUREAU_STATE_TRIAGE"
  exit 12
fi

echo "  Found branch: $BRANCH"
bureau_implementation_context "$ISSUE" "$(printf '%s' "$IMPLEMENT_CONTEXT" | jq -c '[.branch,.hold_id]')" >/dev/null
git fetch origin

if ! git rev-parse --verify "$BRANCH" >/dev/null 2>&1 \
  && ! git rev-parse --verify "origin/$BRANCH" >/dev/null 2>&1; then
  echo "  ERROR: branch '$BRANCH' not found locally or on origin."
  post_comment "$ISSUE" "❌ Implement pipeline cannot start: bureau-branch marker points at \`$BRANCH\` but the branch does not exist. Routing back to Triage: spec pipeline must produce the branch." || true
  move_issue "$ISSUE" "$BUREAU_STATE_TRIAGE"
  exit 12
fi

# Release the branch from any other worktree before attaching here.
free_branch_from_other_worktrees "$BRANCH" "$(pwd)"
if [ -n "${BUREAU_RETAINED_MERGE_HEAD:-}" ]; then
  # Worker re-acceptance retained a clean base merge. Revalidate instead of
  # checkout -B: even if another writer moved HEAD, never fall back to a reset.
  REUSE_COMMON=$(bureau_common_dir)
  if ! _bureau_worktree_reuse_state "$REPO_DIR" "$BRANCH" "$REUSE_COMMON" "$BUREAU_RETAINED_MERGE_HEAD" ||
    { [ "$BUREAU_REUSE_KIND" != base-merges ] && [ "$BUREAU_REUSE_HEAD" != "$BUREAU_REUSE_ISSUE_HEAD" ]; }; then
    echo 'ERROR: retained implement worktree changed; leaving HEAD and files untouched.' >&2
    exit 21
  fi
  echo "  Retaining verified base-merge HEAD ${BUREAU_RETAINED_MERGE_HEAD:0:12} on $BRANCH."
elif git rev-parse --verify "origin/$BRANCH" >/dev/null 2>&1; then
  bureau_guard_branch_reset "$BRANCH" || exit $?
  git checkout -B "$BRANCH" "origin/$BRANCH"
else
  git checkout "$BRANCH"
fi

# Implement runs against possibly-stale code if the spec branch was cut before
# recent merges. Conflict here means the spec branch and main have diverged in
# overlapping files — Claude shouldn't try to resolve that. Issue is already in
# Build, so label needs-human and exit; the picker excludes needs-human, so the
# issue stays out of the queue until a human rebases.
MERGE_RC=0
merge_origin_main_or_abort "$ISSUE" "Implement" || MERGE_RC=$?
[ "$MERGE_RC" = 0 ] || exit "$MERGE_RC"

# Preflight reserved before worker ownership/reset. Recheck the merged tasks
# before implementation (also for rework); a merge may have changed scope.
bureau_overlap_admit "$ISSUE" "$BRANCH" --local

# After the checkout AND the merge of origin/main — both can change the
# manifests. Idempotent: does nothing when node_modules already matches. A
# failure here is infrastructure (registry, disk), not the PR: stop with 24
# (environment-blocked) instead of building red and judging someone's code.
restore_worktree_deps "$(pwd)" || exit 24

echo ""
echo "Phase 1/2: execute tasks (bounded retry loop, MAX_ITER=$MAX_ITER)"

# The ticket's spec directory, matched on the branch the same way every stage
# does it (bureau_spec_dir_for_branch: exact name, else the one slug that fits).
# No match, or more than one candidate, leaves TASKS_FILE empty and routes back
# to Spec below. There is deliberately no "take the only or the
# first tasks.md" fallback: it fed another ticket's tasks.md to this issue.
SPEC_DIR_MATCH=$(bureau_spec_dir_for_branch "$BRANCH")
TASKS_FILE=""
if [ -n "$SPEC_DIR_MATCH" ] && [ -f "${SPEC_DIR_MATCH}tasks.md" ]; then
  TASKS_FILE="${SPEC_DIR_MATCH}tasks.md"
fi

PROJECT_CONTEXT=""
[ -n "$PROJECT_DESC" ] && PROJECT_CONTEXT="
--- Project context: $PROJECT_NAME ---
$PROJECT_DESC
--- End project context ---
"

DESIGN_CONTEXT=""
if [ -n "$TASKS_FILE" ]; then
  DESIGN_FILE="$(dirname "$TASKS_FILE")/design.md"
  if [ -f "$DESIGN_FILE" ]; then
    echo "  Found design: $DESIGN_FILE"
    DESIGN_CONTEXT="
--- UX/UI Design Artifacts ---
Read $DESIGN_FILE before implementing UI tasks.
--- End design context ---
"
  fi
fi

# build_spec_context gets the directory matched above only when it holds the
# tasks.md; without one the stage stops below anyway.
[ -n "$TASKS_FILE" ] || SPEC_DIR_MATCH=""
SPEC_CONTEXT=$(build_spec_context "$SPEC_DIR_MATCH")

# tasks.md is guaranteed by the time Build state is reached: spec-pipeline
# produced it via /speckit-tasks and spec-review aborts if it's missing. If we
# get here without one, the state machine is broken — fail loud and route the
# issue back to Spec for re-tasks.
# Two directories that fit the branch equally are a different fault: running
# Spec again cannot resolve it (it may add a third), so a human decides.
SPEC_CANDIDATES=$(bureau_spec_dir_candidates "$BRANCH")
if [ -z "$TASKS_FILE" ] && [ -n "$SPEC_CANDIDATES" ]; then
  echo "  ERROR: branch '$BRANCH' fits more than one spec directory: $SPEC_CANDIDATES"
  post_comment "$ISSUE" "❌ Implement cannot run: branch \`$BRANCH\` fits more than one spec directory ($SPEC_CANDIDATES), and the stages do not guess. Rename or remove the stray directory so that exactly one matches the branch (troubleshooting: exit 13), then remove \`needs-human\`. Routing back to Spec." || true
  move_issue "$ISSUE" "$BUREAU_STATE_SPEC"
  mark_needs_human "$ISSUE" implement 13 || true
  exit 13
fi
# No directory matches the branch at all (as opposed to a matched directory
# without tasks.md, below): a name mismatch that re-running Spec does not repair
# by itself, so a human decides.
if [ -z "$TASKS_FILE" ] && [ -z "$(bureau_spec_dir_for_branch "$BRANCH")" ]; then
  echo "  ERROR: no spec directory under ${BUREAU_SPECS_DIR%/}/ matches branch '$BRANCH'."
  post_comment "$ISSUE" "❌ Implement cannot run: no spec directory under \`${BUREAU_SPECS_DIR%/}/\` matches branch \`$BRANCH\`, and the stages do not guess. Rename the spec directory or the branch so that they match, or send the ticket back to Triage for a fresh spec (troubleshooting: exit 13), then remove \`needs-human\`. Routing back to Spec." || true
  move_issue "$ISSUE" "$BUREAU_STATE_SPEC"
  mark_needs_human "$ISSUE" implement 13 || true
  exit 13
fi
if [ -z "$TASKS_FILE" ]; then
  echo "  ERROR: no tasks.md found on branch '$BRANCH' despite valid bureau-branch marker."
  post_comment "$ISSUE" "❌ Implement cannot run: \`tasks.md\` is missing on \`$BRANCH\` despite a valid bureau-branch marker. Routing back to Spec so /speckit-tasks can run again." || true
  move_issue "$ISSUE" "$BUREAU_STATE_SPEC"
  exit 13
fi

NEGATIVE_CONSTRAINTS=$(build_negative_constraints)
LESSONS_CONTEXT=$(build_lessons_context implement "$SPEC_DIR_MATCH")

# A Codex turn runs inside the Codex sandbox (workspace-write), where binding a
# socket and reaching the network are denied. The note tells Codex to report
# tests that fail only for that reason with the SANDBOX_GATE: prefix, so the
# shell gate after the loop can decide (codex_sandbox_gate_only). A Claude run
# gets no note: its prompt stays as it was, byte for byte.
if [ "$(resolve_runner_for_stage implement)" = codex ] && ! codex_gate_outside_enabled implement; then
  SANDBOX_NOTE="Sandbox: this stage runs inside the Codex sandbox, where binding or listening on a socket, network access and the per-user temp directory can be denied. A test that fails only for such a reason (for example PermissionError: [Errno 1] Operation not permitted on bind or listen) is not a code failure. Never change, skip or deselect a test to get around the sandbox. When such failures are the only thing keeping a task open, finish every other task, then report status NEEDS_HUMAN with one notes.needs_human entry per affected task whose reason begins with SANDBOX_GATE: and names the failing tests and the denied operation. After your turn the shell runs repo.test_command outside the sandbox: if it passes, the stage continues as COMPLETE; if it fails, the ticket halts for a human. Any other needs-human reason must not begin with SANDBOX_GATE:."
  SANDBOX_NOTE+=" For a failed or aborted configured gate, report each affected notes.needs_human entry with kind gate and command equal to the exact configured repo.test_command; reason is free text, with no required prefix. Include every independent blocker with kind product, security or human and an empty command. Only actual Codex command executions at the current HEAD qualify; a reference alone is no evidence. Do not label a product, security or decision blocker as a gate. Run the configured command unchanged from the repository root."
  NEGATIVE_CONSTRAINTS+=$'\n\n'"$SANDBOX_NOTE"
fi

echo "  Found tasks: $TASKS_FILE"

# ─── retry loop ───────────────────────────────────────────────────────────
START_CLOCK=$(bureau_test_clock) || exit 24
START_TS=$(bureau_number clock.epoch "$START_CLOCK" 0 0 9999999999)
RESULT=""
STATUS=""
IMPLEMENT_EXPECTED=""
TASKS_DONE_TOTAL=0
COMMITS_TOTAL=0
ITER_LOG=""
i=0
CLAUDE_EXIT=0
TIMED_OUT_AFTER=0
IMPL_RUNNER=$(resolve_runner_for_stage implement)
IMPLEMENT_GATE_FEEDBACK=""
IMPECCABLE_UI_ACTIVE=0
if bureau_impeccable_ui "$SPEC_DIR_MATCH"; then IMPECCABLE_UI_ACTIVE=1; fi
IMPECCABLE_GATE_BLOCKED=0
IMPECCABLE_FEEDBACK=""
IMPECCABLE_CONTEXT=""
if [ "$IMPECCABLE_UI_ACTIVE" = 1 ]; then IMPECCABLE_CONTEXT=$(bureau_impeccable_policy); fi

# agents.implement.push_each_iteration. true (the default): the branch is
# pushed after every iteration and after the /goal run, as it always was.
# false: while a PR is open for the branch when this run starts, those pushes
# wait, and the end-of-run push below carries all of them at once. Each push
# to a branch with an open PR is a `pull_request: synchronize`, so CI then runs
# once over the finished state instead of once per iteration. Without an open
# PR the pushes stay, because they cost no PR run and they keep the work on
# origin should the stage die before its end.
#
# Read from .agents.implement only when that is an object
# ({"enabled": true, "push_each_iteration": false}); `agents.implement: true`
# and an absent or null key mean the default. Any other value, and a
# configuration jq cannot read, push each iteration with a warning: a push too
# many costs one CI run, a push too few can cost the work of a whole run.
PUSH_EACH_ITERATION=$(bureau_get '.agents.implement | if type == "object" then .push_each_iteration else null end | if . == null then true elif type == "boolean" then . else tojson end' 2>/dev/null) || PUSH_EACH_ITERATION="(unreadable)"
case "$PUSH_EACH_ITERATION" in
  true|false) ;;
  *)
    echo "WARN: .agents.implement.push_each_iteration = $PUSH_EACH_ITERATION is not a JSON boolean — pushing after every iteration (the default)." >&2
    PUSH_EACH_ITERATION=true
    ;;
esac
# Asked once, here, before both paths, so the /goal run and every iteration
# see the same answer. Only `false` asks. Anything but a PR number means no
# open PR: the empty answer, the literal "null" `--jq '.[0].number'` prints
# when nothing matches, and a gh that fails.
OPEN_PR_AT_START=""
if [ "$PUSH_EACH_ITERATION" = false ]; then
  OPEN_PR_AT_START=$(gh pr list --head "$BRANCH" --state open --json number --jq '.[0].number' 2>/dev/null || echo "")
  case "$OPEN_PR_AT_START" in "null"|*[!0-9]*) OPEN_PR_AT_START="" ;; esac
  if [ -n "$OPEN_PR_AT_START" ]; then
    echo "  PR #$OPEN_PR_AT_START is open for $BRANCH and push_each_iteration is false: pushing once, at the end of the run"
  fi
fi

# push_iteration <label>: the push after an iteration or after the /goal run,
# held back while a PR was open at the start and the key is false: the
# end-of-run push carries it, or on an earlier way out push_if_ahead.
HEAD_BEFORE_HOOK=""
push_iteration() {
  bureau_ticket_checkpoint "$ISSUE"
  if [ -n "$OPEN_PR_AT_START" ]; then
    echo "  push deferred ($1): PR #$OPEN_PR_AT_START is open, the end-of-run push carries the work"
  else
    push_branch_loud "$1"
  fi
}

# Every way out before the end-of-run push goes through this EXIT trap, with
# either value of push_each_iteration (since v3.2; before, only while pushes
# were deferred, and only what a pass that returned had held back): an
# unusable Linear, a crash under set -e, a failed /goal run, SIGTERM, SIGINT
# or SIGHUP (bash runs the EXIT trap for those). It pushes whatever origin
# lacks (push_if_ahead): what a pass held back, and the commits of a pass that
# was still running, the first one included; the exit code stays what it was.
# A provider failure and a timeout with no pass left push before they exit, and
# from the end-of-run push on that push owns it: both disarm the trap
# (EXIT_PUSH_ARMED=0), so nothing is pushed twice. Without it the commits would
# be only in the worktree: the worker keeps that worktree, but the next run on
# the branch stops at it, and a run outside the worker checks the branch out
# again from origin. Once repo.post_implement_command is about to run, the trap
# pushes the commit the hook starts from, never HEAD: a stage ended during or
# after the hook must not publish what the hook did to HEAD. First drain the
# hook through its runner and check holds. On a stop the push runs in the
# stage's process group, bounded by the runtime's stop grace.
EXIT_PUSH_ARMED=1
IMPLEMENT_GATE_TMP=$(mktemp -d)
IMPLEMENT_GATE_CONTEXT="$IMPLEMENT_GATE_TMP/context.json"
_push_on_exit() {
  local rc=$?
  _stop_post_implement_runner "$rc"
  # Only the confirmed wrapper join permits completion of an interrupted hook
  # snapshot. An uncertain join exits above and retains its durable hold.
  if [ -n "${POST_IMPLEMENT_BOUNDARY_SNAPSHOT:-}" ]; then
    # A wrapper join with an uncertain descendant hold is not a writer join.
    _implement_process_checkpoint "$rc"
    local boundary_rc=0
    bureau_agent_boundary_end "$POST_IMPLEMENT_BOUNDARY_SNAPSHOT" "$POST_IMPLEMENT_BOUNDARY_SNAPSHOT.attempts" || boundary_rc=$?
    rm -f "$POST_IMPLEMENT_BOUNDARY_SNAPSHOT" "$POST_IMPLEMENT_BOUNDARY_SNAPSHOT.attempts"
    POST_IMPLEMENT_BOUNDARY_SNAPSHOT=""
    if [ "$boundary_rc" != 0 ]; then
      EXIT_PUSH_ARMED=0
      [ "$boundary_rc" != 25 ] || bureau_boundary_hold implement
      case "$rc" in 124|130|143) ;; *) rc="$boundary_rc" ;; esac
    fi
  fi
  bureau_boundary_session_ending
  rm -rf "$IMPLEMENT_GATE_TMP"
  if [ "$EXIT_PUSH_ARMED" = 1 ]; then
    # A checkpoint can exit. Keep cleanup in the parent after that exit and
    # after every preservation boundary, without replacing the stage status.
    local checkpoint_rc=0
    (
      _implement_process_checkpoint "$rc" || exit $?
      push_if_ahead "the stage ends before its end-of-run push" "${HEAD_BEFORE_HOOK:-HEAD}" || true
    ) || checkpoint_rc=$?
    [ "$checkpoint_rc" = 0 ] || rc="$checkpoint_rc"
  fi
  bureau_boundary_session_cleanup
  bureau_test_wrapper_cleanup
  return "$rc"
}
# Capture alongside EXIT installation, never in the interruptible cleanup path.
# Bash defers these handlers while a foreground provider joins and validates.
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
POST_IMPLEMENT_SIGNAL_TRAPS=$(trap -p HUP INT TERM)
trap _push_on_exit EXIT

# /goal-driven path. Resolves the stuck-detector lineage:
# instead of bash counting commits
# and parsing self-reported status per iter, delegate completion-evaluation
# to Haiku via Claude Code's `/goal` slash command. Haiku reads the
# transcript after every turn and decides whether the goal is met; the
# single $CLAUDE invocation only returns when Haiku says yes OR Claude
# stops after $MAX_ITER turns.
#
# The full work instructions (spec / project / design / review contexts +
# rules of engagement + JSON schema) go into --append-system-prompt-file; the
# goal condition itself stays under the documented 4000-char limit and
# describes only the verifiable end-state. parse_claude_json finds the last
# fenced JSON block in the combined transcript — same parse path the iter
# loop used, so the downstream PR / state-move / ready-flip logic
# is unchanged.
#
# Opt-in via .agents.use_goal_loop in .bureau.json (or BUREAU_USE_GOAL_LOOP=1).
# When off, the bash for-loop below runs verbatim — rollback is one flag flip.
if use_goal_loop_enabled && [ "$IMPECCABLE_UI_ACTIVE" = 0 ]; then
  echo "  /goal-driven implementation (use_goal_loop=true; iter loop disabled)"
  HEAD_BEFORE_RUN=$(git rev-parse HEAD)

  IMPLEMENT_CONTEXT=$(bureau_implementation_context "$ISSUE")
  printf '%s' "$IMPLEMENT_CONTEXT" | jq -e --arg branch "$BRANCH" '.branch == $branch' >/dev/null || exit 24
  IMPLEMENT_EXPECTED=$(printf '%s' "$IMPLEMENT_CONTEXT" | jq -c '[.branch,.hold_id]')
  IMPLEMENT_ANSWERS=$(printf '%s' "$IMPLEMENT_CONTEXT" | jq -r '.text')
  REVIEW_CONTEXT=$(refresh_review_context "$ISSUE")

  IMPL_SYSTEM="You are implementing $ISSUE on branch $BRANCH for $ISSUE_TITLE.
$SPEC_CONTEXT${LESSONS_CONTEXT:+
$LESSONS_CONTEXT}
$PROJECT_CONTEXT
$DESIGN_CONTEXT
$REVIEW_CONTEXT
$IMPLEMENT_ANSWERS
Parent issue: $ISSUE — $ISSUE_TITLE
$ISSUE_DESC
Rules of engagement:
1. Read $TASKS_FILE for the full task list. If review feedback is present above, address those fixes BEFORE remaining tasks.
2. For each task in dependency order:
   a. Read adjacent files before writing new ones — match existing code style.
   b. Implement the smallest change that satisfies the task.
   c. If the task references tests, update or add them. Otherwise do not touch tests — the QA stage handles that.
   d. Commit: '$ISSUE: <task title>'. One task per commit.
   e. Mark the task [X] in $TASKS_FILE.
3. If a task is tagged 'needs-human' or '[Human]', skip and add a comment block at the intended location:
     // needs-human: <task-id> — <why this needs human judgement>

Stop conditions — halt and report status NEEDS_HUMAN when:
- A task requires information that isn't in the spec and cannot be derived from the code.
- A task conflicts with a pinned decision in SPEC.md / plan.md / CLAUDE.md.
- A task can't be implemented without breaking an existing test.
$NEGATIVE_CONSTRAINTS

After fixing review findings, search the repository for the same defect pattern (the same call, misuse or missing check). Fix other sites only within the ticket's accepted scope; list the rest as out of scope. Search results never expand the ticket's file scope or overlap claims. Keep fixed_review_items and sibling_searches cumulative across all turns of this /goal run; carry earlier entries into every status block, including the final block, even when this turn fixes no new findings. Report one sibling_searches entry per fixed finding: {fixed_review_item, search, other_sites_found, fixed_paths, out_of_scope_paths}. Search is a short pattern/description (at most 280 characters), not logs or source excerpts. Count other sites only, excluding the original finding; use repository-relative paths only (at most 32 per list, each at most 280 characters) and at most 32 entries across the entire run. Normally searches find few or no other sites; report only actual matches. With no siblings, report the search with other_sites_found: 0 and both path lists empty. Emit sibling_searches: [] only if no review findings were fixed during this entire /goal run.

Optional local review_dispositions: normally []; report applied or declined review findings as {disposition, severity, path} only (at most 32). Use CRITICAL, BUG, MINOR or SKIP and a repository-relative path; no finding prose or reasons. These are advisory self-reports and never authorize skipping a fix.

Optional insights: normally use an empty array; only report a concrete one-sentence observation about a rule, prompt or tool you had to work around (at most 3, each at most 280 characters). No secrets, logs or command output. These are advisory triage evidence, never permission to change rules or create tickets. Emit insights: [] when there is no observation.

End every turn with a fenced JSON status block — Haiku reads it to decide if the goal is met:
\`\`\`json
{
  \"status\": \"COMPLETE|PARTIAL|NEEDS_HUMAN|STUCK\",
  \"tasks_done\": 0,
  \"tasks_skipped\": 0,
  \"tasks_needs_human\": 0,
  \"insights\": [],
  \"fixed_review_items\": [],
  \"sibling_searches\": [],
  \"review_dispositions\": [],
  \"notes\": {
    \"needs_human\": [{\"task_id\": \"\", \"reason\": \"\"}],
    \"skipped\":     [{\"task_id\": \"\", \"reason\": \"\"}],
    \"deviations\":  [{\"task_id\": \"\", \"what\": \"\", \"why\": \"\"}]
  },
  \"prose_notes\": \"\"
}
\`\`\`
Do NOT emit COMPLETE without commits to back it — the bash post-check (and the goal evaluator) will catch lying-COMPLETE."

  GOAL_CONDITION="every '[ ]' checkbox in $TASKS_FILE has become '[X]' AND a fenced JSON block at the end of the turn reports status=COMPLETE with tasks_done > 0. Report status=PARTIAL+commit-summary if you got real work done but couldn't finish; status=NEEDS_HUMAN if a task requires info not in the spec; status=STUCK if no progress is possible. Stop after $MAX_ITER turns regardless."

  printf '%s' "$IMPL_SYSTEM" > "$IMPLEMENT_GATE_TMP/system.txt"
  set +e
  BUREAU_STAGE_TIMEOUT="$TOTAL_TIMEOUT" bureau_wrapper_capture RESULT "${CLAUDE[@]}" --append-system-prompt-file "$IMPLEMENT_GATE_TMP/system.txt" "/goal $GOAL_CONDITION"
  CLAUDE_EXIT=$?
  set -e
  _implement_process_checkpoint "$CLAUDE_EXIT"
  if bureau_wrapper_stopped; then exit "$CLAUDE_EXIT"; fi
  [ "$CLAUDE_EXIT" != 130 ] || exit 130
  bureau_ticket_checkpoint "$ISSUE" latched
  [ "$CLAUDE_EXIT" = 0 ] || exit "$CLAUDE_EXIT"

  record_stage_cost "$RESULT" "$ISSUE" "implement"

  STATUS=$(parse_claude_json "$RESULT" '.status // "PARTIAL"')
  [ -z "$STATUS" ] && STATUS="PARTIAL"
  TASKS_DONE_TOTAL=$(parse_claude_json "$RESULT" '.tasks_done // 0')
  TASKS_DONE_TOTAL=$(bureau_number tasks_done "$TASKS_DONE_TOTAL" 0 0 100000)
  HEAD_AFTER_RUN=$(git rev-parse HEAD)
  COMMITS_TOTAL=$(git rev-list --count "$HEAD_BEFORE_RUN..$HEAD_AFTER_RUN" 2>/dev/null || echo 0)
  COMMITS_TOTAL=$(bureau_number git.commits_total "$COMMITS_TOTAL" 0 0 9999999999)

  ITER_LOG="  /goal: status=$STATUS tasks_done=$TASKS_DONE_TOTAL commits=$COMMITS_TOTAL"
  [ "$CLAUDE_EXIT" = 124 ] && ITER_LOG+=" (timed out at TOTAL_TIMEOUT=${TOTAL_TIMEOUT}s)"
  ITER_LOG+=$'\n'
  echo "$ITER_LOG"

  push_iteration "/goal run"

  # Lying-COMPLETE backstop (same belt-and-suspenders the iter-loop path
  # carries via the post-loop branch check). Haiku is good but not
  # infallible; verify against the actual branch state.
  BRANCH_COMMITS_AHEAD=$(git rev-list --count "origin/main..HEAD" 2>/dev/null || echo 0)
  BRANCH_COMMITS_AHEAD=$(bureau_number git.branch_commits_ahead "$BRANCH_COMMITS_AHEAD" 0 0 9999999999)
  if [ "$STATUS" = "COMPLETE" ] && [ "$BRANCH_COMMITS_AHEAD" -eq 0 ]; then
    echo "  WARN: /goal reported COMPLETE but branch has no commits beyond origin/main — overriding to STUCK."
    STATUS="STUCK"
  fi
fi

# ─── a pass that times out (v3.2) ─────────────────────────────────────────
# A provider pass that hits its time limit (exit 124) is normal flow only after
# checking for an unfinished-process hold. A hold stops the stage immediately
# before bookkeeping or publication. Otherwise the loop counts the timed-out
# pass like every other pass — commits from Git, the
# squash-range check, the push — with the status TIMEOUT, because it reported
# none, and the loop goes on with another pass that is told so (TIMEOUT_NOTE).
# Before v3.2 the first timeout ended the stage with 124, although the agent
# had usually finished, committed and pushed everything and was only waiting
# for CI. Only when no pass is left after a timed-out one — BUREAU_IMPL_MAX_ITER
# is reached, or the total budget leaves too little for another — does the
# stage still end with 124, as it always did (end_timed_out).

# checked_task_count: how many tasks $TASKS_FILE marks done. A pass that timed
# out reported no tasks_done; the marks it set in the file are its count.
# grep -c prints 0 and exits 1 when nothing matches; a missing file prints
# nothing, so 0 too.
checked_task_count() {
  local n
  n=$(grep -cE '^[[:space:]]*[-*][[:space:]]+\[[xX]\]' "$TASKS_FILE" 2>/dev/null) || true
  bureau_number tasks.checked "${n:-0}" 0 0 100000
}

# end_timed_out <pass> <why no pass is left>: the end after a pass that timed
# out when no further pass runs — every commit origin lacks goes out first
# (push_if_ahead: the deferred ones, or one whose push after its pass failed),
# then the stage ends with 124 (timeout), as before v3.2.
end_timed_out() {
  ( echo "Provider pass failed with exit 124 (iter $1 timed out) and no pass is left: $2. Preserved any changes. See provider evidence." >&2 ) || true
  push_if_ahead "provider exit 124"
  exit 124
}

if ! use_goal_loop_enabled || [ "$IMPECCABLE_UI_ACTIVE" = 1 ]; then
for (( i=1; i<=MAX_ITER; i++ )); do
  NOW_CLOCK=$(bureau_test_clock) || exit 24
  NOW_TS=$(bureau_number clock.epoch "$NOW_CLOCK" 0 0 9999999999)
  ELAPSED=$(( NOW_TS - START_TS ))
  REMAINING=$(( TOTAL_TIMEOUT - ELAPSED ))
  if [ "$REMAINING" -le 60 ]; then
    # STATUS still holds the previous pass's: one that timed out ends the stage
    # with 124 here instead of becoming CAP_TIME.
    if [ "$STATUS" = "TIMEOUT" ]; then
      end_timed_out "$((i - 1))" "the total budget BUREAU_IMPL_TOTAL_TIMEOUT=${TOTAL_TIMEOUT}s leaves ${REMAINING}s"
    fi
    echo "  Total wall-time cap exhausted (${ELAPSED}s elapsed of ${TOTAL_TIMEOUT}s). Stopping."
    STATUS="CAP_TIME"
    break
  fi

  THIS_TIMEOUT=$ITER_TIMEOUT
  [ "$THIS_TIMEOUT" -gt "$REMAINING" ] && THIS_TIMEOUT=$REMAINING

  echo ""
  echo "  → iter $i (per-iter timeout ${THIS_TIMEOUT}s)"

  # Re-fetch review feedback so mid-run human comments are seen by the next pass.
  IMPLEMENT_CONTEXT=$(bureau_implementation_context "$ISSUE")
  printf '%s' "$IMPLEMENT_CONTEXT" | jq -e --arg branch "$BRANCH" '.branch == $branch' >/dev/null || exit 24
  IMPLEMENT_EXPECTED=$(printf '%s' "$IMPLEMENT_CONTEXT" | jq -c '[.branch,.hold_id]')
  IMPLEMENT_ANSWERS=$(printf '%s' "$IMPLEMENT_CONTEXT" | jq -r '.text')
  REVIEW_CONTEXT=$(refresh_review_context "$ISSUE")

  HEAD_BEFORE=$(git rev-parse HEAD)
  TASKS_CHECKED_BEFORE=$(checked_task_count)

  # The pass after one that timed out is told so first: it checks the task
  # list and the branch before it does anything, and reports COMPLETE when
  # nothing is left, instead of starting over or waiting for CI again. In a
  # rework every task is already [X]; "nothing is left" then also needs the
  # feedback above the note ("Feedback to address", refresh_review_context)
  # addressed. Only a
  # Claude pass commits itself; after a Codex pass the shell has committed
  # (commit_codex_changes), and Codex is told not to touch Git. A git lock the
  # stopped pass left need not be stale: the adapter ends the pass's process
  # group, but Claude starts its Bash tool shells detached, in sessions of
  # their own, so a git process of the old pass can still be running.
  TIMEOUT_NOTE=""
  if [ "$STATUS" = "TIMEOUT" ]; then
    if [ "$IMPL_RUNNER" = codex ]; then
      TIMEOUT_GIT="The Bureau shell committed the changes it left."
    else
      TIMEOUT_GIT="It may have left uncommitted changes: commit finished work that is still uncommitted. If git reports an index.lock, a process of the stopped pass may still be running: remove the lock only when no git process has this worktree as its working directory (check with lsof -a -c git -d cwd, or pgrep -l git where lsof is missing); otherwise leave it, and report status NEEDS_HUMAN naming the lock and the process."
    fi
    TIMEOUT_NOTE="
--- The previous pass timed out ---
Pass $((i - 1)) of this stage was stopped at its time limit of ${TIMED_OUT_AFTER}s before it reported a status. Its commits are kept. $TIMEOUT_GIT Before any new work, read $TASKS_FILE and the branch state (git status, git log --oneline origin/main..HEAD). If every task is marked [X], its work is in the commits on the branch and any feedback above is addressed, report status COMPLETE right away and stop: do not redo the work, and do not wait for, poll or re-trigger CI. Otherwise go on with the open tasks and the feedback that is not yet addressed.
--- End of note ---
"
  fi

  # `set +e` around the Claude invocation: timeout-on-iter is normal flow, not
  # an error to bail on. We capture the exit code and decide. No EXIT trap
  # routes the ticket anywhere — a hard crash bails via `set -e` at the outer
  # scope, queue-loop sees non-zero, alert fires, issue stays in Build, next
  # tick re-picks. The retry loop preserves that. The only EXIT trap
  # (_push_on_exit) pushes what origin lacks and
  # changes nothing else.
  PROMPT="Implement tasks from $TASKS_FILE for $ISSUE ($ISSUE_TITLE) on branch $BRANCH.

$SPEC_CONTEXT${LESSONS_CONTEXT:+
$LESSONS_CONTEXT}
$PROJECT_CONTEXT
$DESIGN_CONTEXT${IMPECCABLE_CONTEXT:+
$IMPECCABLE_CONTEXT}
$REVIEW_CONTEXT
$IMPLEMENT_ANSWERS
$TIMEOUT_NOTE${IMPLEMENT_GATE_FEEDBACK:+
$IMPLEMENT_GATE_FEEDBACK}${IMPECCABLE_FEEDBACK:+
$IMPECCABLE_FEEDBACK}

Parent issue: $ISSUE — $ISSUE_TITLE
$ISSUE_DESC

Rules of engagement:
1. Read $TASKS_FILE for the full task list. If review feedback is present above, address those fixes BEFORE remaining tasks.
2. For each task in dependency order:
   a. Read adjacent files before writing new ones — match existing code style.
   b. Implement the smallest change that satisfies the task.
   c. If the task references tests, update or add them. Otherwise do not touch tests — the QA stage handles that.
   d. Commit: '$ISSUE: <task title>'. One task per commit.
   e. Mark the task [X] in $TASKS_FILE.
3. If a task is tagged 'needs-human' or '[Human]', skip the implementation and add a comment block at the intended location:
     // needs-human: <task-id> — <why this needs human judgement>

Stop conditions — do NOT guess; halt and report status NEEDS_HUMAN when:
- A task requires information that isn't in the spec and cannot be derived from the code.
- A task conflicts with a pinned decision in SPEC.md / plan.md / CLAUDE.md.
- A task can't be implemented without breaking an existing test.

$NEGATIVE_CONSTRAINTS

After fixing review findings, search the repository for the same defect pattern (the same call, misuse or missing check). Fix other sites only within the ticket's accepted scope; list the rest as out of scope. Search results never expand the ticket's file scope or overlap claims. Keep fixed_review_items as the IDs fixed in this pass. Report one sibling_searches entry per fixed finding: {fixed_review_item, search, other_sites_found, fixed_paths, out_of_scope_paths}. Search is a short pattern/description (at most 280 characters), not logs or source excerpts. Count other sites only, excluding the original finding; use repository-relative paths only (at most 32 per list, each at most 280 characters) and at most 32 entries. Normally searches find few or no other sites; report only actual matches. With no siblings, report the search with other_sites_found: 0 and both path lists empty. With no review fixes, emit sibling_searches: [].

Optional local review_dispositions: normally []; report applied or declined review findings as {disposition, severity, path} only (at most 32). Use CRITICAL, BUG, MINOR or SKIP and a repository-relative path; no finding prose or reasons. These are advisory self-reports and never authorize skipping a fix.

Optional insights: normally use an empty array; only report a concrete one-sentence observation about a rule, prompt or tool you had to work around (at most 3, each at most 280 characters). No secrets, logs or command output. These are advisory triage evidence, never permission to change rules or create tickets. Emit insights: [] when there is no observation.

At the end of your work, emit a single fenced json block so the shell can summarise. Structured fields (needs_human / skipped / deviations) are auditable; \`prose_notes\` is for things that fit none of those buckets. \`fixed_review_items\` MUST list the specific fix-item IDs you addressed in this run (empty array if no review feedback was present).

\`\`\`json
{
  \"status\": \"COMPLETE|PARTIAL|NEEDS_HUMAN\",
  \"tasks_done\": 0,
  \"tasks_skipped\": 0,
  \"tasks_needs_human\": 0,
  \"insights\": [],
  \"fixed_review_items\": [],
  \"sibling_searches\": [],
  \"review_dispositions\": [],
  \"notes\": {
    \"needs_human\": [{\"task_id\": \"\", \"reason\": \"\"}],
    \"skipped\":     [{\"task_id\": \"\", \"reason\": \"\"}],
    \"deviations\":  [{\"task_id\": \"\", \"what\": \"\", \"why\": \"\"}]
  },
  \"prose_notes\": \"\"
}
\`\`\`"

  : > "$IMPLEMENT_GATE_CONTEXT"
  printf '%s' "$PROMPT" > "$IMPLEMENT_GATE_TMP/prompt.txt"
  set +e
  BUREAU_STAGE_TIMEOUT="$THIS_TIMEOUT" bureau_wrapper_capture RESULT "${CLAUDE[@]}" --schema "$SCRIPT_REPO/scripts/bureau-implement.schema.json" --gate-context "$IMPLEMENT_GATE_CONTEXT" --prompt-file "$IMPLEMENT_GATE_TMP/prompt.txt"
  CLAUDE_EXIT=$?
  set -e
  _implement_process_checkpoint "$CLAUDE_EXIT"
  if bureau_wrapper_stopped; then exit "$CLAUDE_EXIT"; fi
  if [ "$CLAUDE_EXIT" = 130 ]; then
    push_if_ahead "provider exit 130"
    exit 130
  fi
  bureau_ticket_checkpoint "$ISSUE" latched
  commit_codex_changes implement "$ISSUE" "$IMPLEMENT_GATE_CONTEXT"
  # 124 (the pass hit its time limit) goes on below like any pass; every other
  # non-zero exit ends the stage with its code, after pushing every commit
  # origin lacks — this pass's own included (push_if_ahead). The lines on
  # stderr come from a subshell, so a stderr that is gone cannot end the stage
  # before that push (push_if_ahead says why).
  if [ "$CLAUDE_EXIT" != 0 ] && [ "$CLAUDE_EXIT" != 124 ]; then
    ( echo "Provider pass failed with exit $CLAUDE_EXIT; preserved any changes. See provider evidence." >&2 ) || true
    push_if_ahead "provider exit $CLAUDE_EXIT"
    exit "$CLAUDE_EXIT"
  fi
  if [ "$CLAUDE_EXIT" = 124 ]; then
    ( echo "  iter $i timed out after ${THIS_TIMEOUT}s (exit 124); it counts as a pass like any other. See provider evidence." >&2 ) || true
  fi

  # record this iteration's token usage + est. $ (no-op unless cost
  # tracking is enabled and the output carries a usage envelope).
  record_stage_cost "$RESULT" "$ISSUE" "implement"

  # How much this iter produced; the stuck detector, the iter log and
  # COMMITS_TOTAL all read it.
  #
  # No commit message is touched here. This block used to amend `[skip ci]`
  # onto every iteration commit to save CI runs on an open PR — and a squash
  # merge without an explicit body carried that marker into the merge commit
  # on main, where GitHub then ran no CI at all. merge-body.sh and
  # check_squash_range are the two guards against a marker from any source.
  HEAD_AFTER=$(git rev-parse HEAD)
  COMMITS_THIS_ITER=$(git rev-list --count "$HEAD_BEFORE..$HEAD_AFTER" 2>/dev/null || echo 0)
  COMMITS_THIS_ITER=$(bureau_number git.commits_this_iteration "$COMMITS_THIS_ITER" 0 0 9999999999)

  if [ "$CLAUDE_EXIT" = 124 ]; then
    # A pass that timed out returned nothing to parse. TIMEOUT is the shell's
    # own status for it: the stuck detector and the status break below do not
    # match it, so the loop goes on. Its tasks_done are the marks it set.
    STATUS="TIMEOUT"
    TASKS_DONE=$(( $(checked_task_count) - TASKS_CHECKED_BEFORE ))
    [ "$TASKS_DONE" -ge 0 ] || TASKS_DONE=0
    TIMED_OUT_AFTER=$THIS_TIMEOUT
  else
    STATUS=$(parse_claude_json "$RESULT" '.status // "PARTIAL"')
    [ -z "$STATUS" ] && STATUS="PARTIAL"
    TASKS_DONE=$(parse_claude_json "$RESULT" '.tasks_done // 0')
  fi
  TASKS_DONE=$(bureau_number tasks_done "$TASKS_DONE" 0 0 100000)
  FIXED_REVIEW=$(parse_claude_json "$RESULT" '.fixed_review_items // [] | length')
  [[ "$FIXED_REVIEW" =~ ^[0-9]+$ ]] || FIXED_REVIEW=0
  TASKS_DONE_TOTAL=$(( TASKS_DONE_TOTAL + TASKS_DONE ))

  if [ "$CLAUDE_EXIT" = 0 ] && codex_gate_outside_enabled implement; then
    OUTSIDE_RC=0
    BUREAU_STAGE_TIMEOUT="$THIS_TIMEOUT" bureau_wrapper_capture OUTSIDE_GATE codex_gate_check implement "$RESULT" "$IMPLEMENT_GATE_CONTEXT" || OUTSIDE_RC=$?
    if bureau_wrapper_stopped; then printf '%s\n' "$OUTSIDE_GATE" >&2; exit "$OUTSIDE_RC"; fi
    case "$OUTSIDE_RC" in
      25|124|130) printf '%s\n' "$OUTSIDE_GATE" >&2; exit "$OUTSIDE_RC" ;;
    esac
    bureau_ticket_checkpoint "$ISSUE"
    [ "$OUTSIDE_RC" = 0 ] || exit 14
    IMPLEMENT_GATE_FEEDBACK="Bureau configured gate outside the Codex sandbox: $(printf '%s' "$OUTSIDE_GATE" | jq -r '.reason')."
    while IFS= read -r gate_log; do
      [ -n "$gate_log" ] || continue
      IMPLEMENT_GATE_FEEDBACK+=$'\n'"Outside gate log: $gate_log"$'\n'"$(tail -n 80 "$gate_log")"
    done < <(printf '%s' "$OUTSIDE_GATE" | jq -r '.logs[]?')
    echo "  $IMPLEMENT_GATE_FEEDBACK"
    ITER_LOG+="  $IMPLEMENT_GATE_FEEDBACK"$'\n'
  fi

  if [ "$IMPECCABLE_UI_ACTIVE" = 1 ] && [ "$CLAUDE_EXIT" = 0 ]; then
    bureau_impeccable_check mechanical
    if [ "$IMPECCABLE_GATE_BLOCKED" = 0 ] && [ "$STATUS" = COMPLETE ]; then
      bureau_impeccable_check all
    fi
    ITER_LOG+="  $IMPECCABLE_FEEDBACK"$'\n'
    if [ "$IMPECCABLE_GATE_BLOCKED" = 1 ] && [ "$STATUS" = COMPLETE ]; then STATUS=PARTIAL; fi
  fi

  LINE="iter $i: status=$STATUS tasks_done=$TASKS_DONE commits=$COMMITS_THIS_ITER"
  [ "$CLAUDE_EXIT" = 124 ] && LINE+=" (timed out after ${THIS_TIMEOUT}s)"
  echo "    $LINE"
  ITER_LOG+="  $LINE"$'\n'

  COMMITS_TOTAL=$(( COMMITS_TOTAL + COMMITS_THIS_ITER ))

  # The squash-range check after every iteration, before its push: a commit
  # message in origin/main..HEAD that carries a CI suppressor, or a range that
  # cannot be read, ends the loop after the iteration that wrote it instead of
  # paying for the remaining ones. The check before the hand-off below still
  # runs and writes the report, and the end-of-run push still carries the work.
  check_squash_range origin/main
  if [ "$SQUASH_CHECK" != "clean" ]; then
    echo "  ✗✗ squash-range check after iter $i is not clean: stopping the loop" >&2
    echo "$SQUASH_REPORT" >&2
    ITER_LOG+="  iter $i: squash-range check not clean, loop stopped:"$'\n'
    ITER_LOG+="$(printf '%s\n' "$SQUASH_REPORT" | sed 's/^/    /')"$'\n'
    STATUS="CI_MARKER"
    break
  fi

  # Push every iteration, unless push_iteration defers it to the end of the
  # run (agents.implement.push_each_iteration false, PR open). queue-loop's
  # reset_worktree hard-resets to origin between picks (CLAUDE.md invariant 5),
  # so commits that never reach origin are wiped.
  push_iteration "iter $i"

  # Single-strike stuck detector. Runs BEFORE the status-based
  # break so a model that self-reports PARTIAL with zero commits and zero
  # tasks done can't loop forever — force-park instead. Commits are the
  # load-bearing signal: self-reported tasks_done and fixed_review_items
  # are unverifiable hot air without a commit to back them up.
  #
  # COMPLETE skipped (the task list is already done). status=COMPLETE
  # means "task list is done, no further work needed" — typical when
  # qa-pipeline bounced the ticket to Build after writing tests and
  # ticking them itself, and implement re-runs to find the production
  # code already present. Flagging that as STUCK is a false positive that
  # parks a mergeable ticket. This previously inverted the stuck detector's "model
  # lies about COMPLETE" carve-out; the post-loop COMMITS_TOTAL==0 check
  # below remains as belt-and-suspenders for the lying case.
  #
  # NEEDS_HUMAN deliberately NOT in this case — an honest "I can't do this"
  # with zero work is the correct termination and we want it to flow
  # through cleanly rather than being mislabelled STUCK.
  #
  # FIXED_REVIEW also deliberately dropped from the check (was an AND in
  # the previous rule): models would self-report "I considered review
  # items" without committing anything, which let them through. The
  # commit/task floor is enough.
  if [ "$COMMITS_THIS_ITER" -eq 0 ] && [ "$TASKS_DONE" -eq 0 ] && [ "$IMPECCABLE_GATE_BLOCKED" = 0 ]; then
    case "$STATUS" in
      PARTIAL)
        # only force-park to STUCK when no iter has committed.
        # A productive-then-exhausted run (commits early, dry late) is not
        # stuck — it's done with what was achievable. Let the loop exit
        # naturally at MAX_ITER with terminal status=PARTIAL so the
        # ready-flip logic can take it from there. Promoting to STUCK
        # here would suppress that flip (it only matches PARTIAL) and
        # the PR would stay draft despite real commits landing.
        if [ "$COMMITS_TOTAL" -gt 0 ]; then
          echo "  No work this iteration, but prior iters produced ${COMMITS_TOTAL} commit(s) — letting loop continue toward MAX_ITER."
        else
          echo "  No work evidence this iteration and no prior commits — overriding status=$STATUS → STUCK."
          STATUS="STUCK"
          break
        fi
        ;;
    esac
  fi

  case "$STATUS" in
    COMPLETE|NEEDS_HUMAN) break ;;
  esac
done

# The last allowed pass timed out: no pass is left, the stage ends with 124.
if [ "$STATUS" = "TIMEOUT" ]; then
  end_timed_out "$((i - 1))" "BUREAU_IMPL_MAX_ITER=${MAX_ITER} passes have run"
fi

# If the loop ran to completion without hitting a terminal break, status is
# either COMPLETE (rare — loop would have broken) or PARTIAL with progress.
# Normalise to PARTIAL so the case below handles it.
if [ "$i" -gt "$MAX_ITER" ] && [ "$STATUS" != "COMPLETE" ] && [ "$STATUS" != "NEEDS_HUMAN" ] && [ "$STATUS" != "STUCK" ] && [ "$STATUS" != "CAP_TIME" ]; then
  STATUS="PARTIAL"
fi

# Belt-and-suspenders for the stuck detector: if the loop ended with COMPLETE but the
# branch has no commits beyond origin/main, the model is lying — override
# to STUCK so the issue is parked, not shipped.
#
# Branch-wide check, not COMMITS_TOTAL this tick. The
# legit case the per-iter exemption above admits — qa-pipeline bounced the
# ticket to Build after writing tests, implement re-runs and sees nothing
# left to do — produces COMMITS_TOTAL=0 in THIS tick but the branch
# still has the prior implement-run's commits. Trusting branch state
# instead of this-tick state lets that path through while still parking
# a truly empty branch claimed as COMPLETE.
BRANCH_COMMITS_AHEAD=$(git rev-list --count origin/main..HEAD 2>/dev/null || echo 0)
BRANCH_COMMITS_AHEAD=$(bureau_number git.branch_commits_ahead "$BRANCH_COMMITS_AHEAD" 0 0 9999999999)
if [ "$STATUS" = "COMPLETE" ] && [ "$BRANCH_COMMITS_AHEAD" -eq 0 ]; then
  echo "  WARN: terminal status=COMPLETE but branch has no commits beyond origin/main — overriding to STUCK."
  STATUS="STUCK"
fi
fi  # end of `if ! use_goal_loop_enabled` wrapper around iter-loop + post-loop overrides

# The shell gate after a Codex turn, part 1. Machine-linked gate blockers and
# the compatibility prefix enter one reconciliation. Such a run counts as COMPLETE from
# here on, so the post-implement hook and the squash-range check below treat
# it like any finished run; repo.test_command outside the sandbox decides after
# the final push (part 2). Needs a test command and commits beyond origin/main,
# the floor the COMPLETE override above keeps. A Claude run never enters here.
SANDBOX_GATE_PENDING=0
IMPLEMENT_GATE_PLAN='{}'
# A claimed COMPLETE cannot erase an explicit hold in the same result.
if [ "$STATUS" = COMPLETE ] && [ "$(resolve_runner_for_stage implement)" = codex ]; then
  DECLARED_HOLDS=$(parse_claude_json "$RESULT" '.notes.needs_human // [] | length')
  if [[ "$DECLARED_HOLDS" =~ ^[0-9]+$ ]] && [ "$DECLARED_HOLDS" -gt 0 ]; then STATUS=NEEDS_HUMAN; fi
fi
if [ "$STATUS" = "NEEDS_HUMAN" ] && [ "$(resolve_runner_for_stage implement)" = codex ] \
   && IMPLEMENT_GATE_PLAN=$(codex_gate_plan implement "$RESULT" "$IMPLEMENT_GATE_CONTEXT") \
   && [ "$(printf '%s' "$IMPLEMENT_GATE_PLAN" | jq -r '.eligible')" = true ]; then
  GATE_COMMITS_AHEAD=$(git rev-list --count origin/main..HEAD 2>/dev/null || echo 0)
  if [ -z "$(bureau_get '.repo.test_command // empty')" ]; then
    GATE_LINE="gate-only blockers, but repo.test_command is empty: NEEDS_HUMAN stays"
  elif ! [[ "$GATE_COMMITS_AHEAD" =~ ^[0-9]+$ ]] || ! [ "$GATE_COMMITS_AHEAD" -gt 0 ] 2>/dev/null; then
    GATE_LINE="gate-only blockers, but the branch has no commits beyond origin/main: NEEDS_HUMAN stays"
  else
    STATUS="COMPLETE"
    SANDBOX_GATE_PENDING=1
    GATE_LINE="verified gate-only blockers: treated as COMPLETE until the shell gate outside the Codex sandbox decides"
  fi
  echo "  $GATE_LINE"
  ITER_LOG+="  $GATE_LINE"$'\n'
elif [ "$STATUS" = "NEEDS_HUMAN" ] && [ "$(resolve_runner_for_stage implement)" = codex ] \
     && codex_sandbox_gate_only "$RESULT" && [ -z "$(bureau_get '.repo.test_command // empty')" ]; then
  GATE_LINE="gate-only blockers, but repo.test_command is empty: NEEDS_HUMAN stays"
  echo "  $GATE_LINE"
  ITER_LOG+="  $GATE_LINE"$'\n'
fi

# The squash-range check over the finished state, for both paths, before
# anything is handed on (check_squash_range in bureau-config.sh). Clean is one
# extra line. Not clean — a commit message in origin/main..HEAD carries a CI
# suppressor, or the range could not be read — overrides every status,
# COMPLETE included: the stage ends in CI_MARKER, and the halt branch below
# keeps the PR a draft, labels needs-human and puts the report on the PR.
# The optional post-implement hook runs first, so its commits are inside the
# range the check reads and inside the final push (run_post_implement_command).
HEAD_BEFORE_HOOK=$(git rev-parse HEAD)
run_post_implement_command
if [ "$POST_IMPLEMENT_FAILED" = 1 ]; then
  STATUS="POST_IMPLEMENT_FAILED"
fi

if [ "$IMPECCABLE_UI_ACTIVE" = 1 ]; then
  bureau_impeccable_check all
  ITER_LOG+="  $IMPECCABLE_FEEDBACK"$'\n'
  if [ "$IMPECCABLE_GATE_BLOCKED" = 1 ]; then
    ITER_LOG+="  FIXES_NEEDED: address the Impeccable evidence above before hand-off."$'\n'
    case "$STATUS" in COMPLETE|PARTIAL|CAP_TIME) STATUS=NEEDS_HUMAN ;; esac
  fi
fi

check_squash_range origin/main
if [ "$SQUASH_CHECK" = "clean" ]; then
  echo "  $SQUASH_REPORT"
else
  echo "$SQUASH_REPORT" >&2
  STATUS="CI_MARKER"
fi

echo ""
echo "Phase 2/2: terminal status=$STATUS (after $i iter(s))"

# One push over the finished state, before the PR is opened or marked ready
# below. The per-iter pushes above are non-fatal, so this is the retry for any
# that failed; with agents.implement.push_each_iteration false and a PR open
# at the start (push_iteration), it is the run's only push. It used to be an
# empty "CI re-trigger" commit, paired with the `[skip ci]` amend the iter loop
# no longer makes; with no suppressed pushes there is nothing to re-trigger,
# so no commit is written here.
# Pushes when the run committed or when this worktree holds anything origin
# does not (a merge of origin/main before the loop is counted by neither
# COMMITS_TOTAL nor the iter log). An unreadable comparison counts as ahead.
# A push that goes through says so (push_confirmed), with this count.
AHEAD_READ=$(git rev-list --count "origin/$BRANCH..HEAD" 2>/dev/null) || AHEAD_READ=""
AHEAD_OF_ORIGIN=$(bureau_number git.ahead_of_origin "${AHEAD_READ:-1}" 1 0 9999999999)
# A hook that moved HEAD off the commit it started from gets no push below.
# When origin then lacks the run's own commits (pushes deferred, or a
# per-iteration push that failed), push the commit the hook started from, which
# is what the per-iteration pushes would have put there (push_if_ahead, which
# confirms it). From here on the end-of-run push owns the push, and the EXIT
# trap has nothing left to do.
if [ "$POST_IMPLEMENT_HEAD_REWRITTEN" = 1 ]; then
  push_if_ahead "the run's commits, without the hook's rewrite" "$HEAD_BEFORE_HOOK"
fi
bureau_ticket_checkpoint "$ISSUE"
EXIT_PUSH_ARMED=0
# A failed push here is retried once after a short wait. If it still fails,
# the branch is fetched from origin (a rejected push does not update
# origin/$BRANCH, and someone may have rewritten it) and HEAD is compared with
# it. If HEAD holds commits origin does not, the stage ends with 18 here,
# before any PR is marked ready or the ticket moves: nothing is handed on that
# origin does not have, and the worker keeps the worktree because it is ahead
# of origin. If origin already has every commit — the usual case, the per-iter
# pushes went through and this one had nothing to send — a failed push changes
# nothing and the stage goes on. A failed fetch or an unreadable comparison
# counts as missing commits.
if [ "$COMMITS_TOTAL" -gt 0 ] || [ "$AHEAD_OF_ORIGIN" -gt 0 ]; then
  if [ "$POST_IMPLEMENT_HEAD_REWRITTEN" = 1 ]; then
    echo "  ✗✗ not pushing: repo.post_implement_command moved HEAD off the commit it started from" >&2
  elif push_branch_loud "end of run" status; then
    push_confirmed "end of run" "$AHEAD_READ"
  else
    FINAL_PUSH_RC=$?
    case "$FINAL_PUSH_RC" in 17|20|24|25) exit "$FINAL_PUSH_RC" ;; esac
    sleep 3
    if push_branch_loud "end of run, retry" status; then
      push_confirmed "end of run, retry" "$AHEAD_READ"
    else
      FINAL_PUSH_RC=$?
      case "$FINAL_PUSH_RC" in 17|20|24|25) exit "$FINAL_PUSH_RC" ;; esac
      bureau_boundary_command status || exit $?
      # Confirmation uses the pinned destination too. A mutable origin or
      # agent-moved tracking ref cannot waive a failed publication.
      if bureau_confirm_publication HEAD; then
        UNPUSHED=0
      else
        CONFIRM_RC=$?
        case "$CONFIRM_RC" in 20|24|25) exit "$CONFIRM_RC" ;; esac
        UNPUSHED=unreadable
      fi
      if [ "$UNPUSHED" = unreadable ]; then
        UNPUSHED_TEXT="the pinned origin could not confirm this head"
      else
        UNPUSHED_TEXT="${UNPUSHED} commit(s) missing on origin"
      fi
      if [ "$UNPUSHED" = 0 ]; then
        echo "  the final push failed twice, but origin/$BRANCH already has every commit of HEAD; going on" >&2
      else
        echo "  ✗✗ ${UNPUSHED_TEXT}; nothing is handed on" >&2
        PUSH_FAIL_COMMENT="❌ Implement stopped before hand-off: the final push of \`$BRANCH\` to origin failed twice (${UNPUSHED_TEXT}). Nothing went to QA or Build Review and the ticket stays in Build. The commits origin lacks are only in the implement worktree, which the worker keeps. Push the branch once origin accepts it, or re-run the stage."
        if [ "$POST_IMPLEMENT_FAILED" = 1 ]; then
          PUSH_FAIL_COMMENT="${PUSH_FAIL_COMMENT}

repo.post_implement_command had failed before the push, too:
\`\`\`
${POST_IMPLEMENT_REPORT}
\`\`\`"
        fi
        post_comment "$ISSUE" "$PUSH_FAIL_COMMENT" || true
        if [ "$POST_IMPLEMENT_FAILED" = 1 ] && [ "$POST_IMPLEMENT_EXIT_CODE" != 14 ]; then exit "$POST_IMPLEMENT_EXIT_CODE"; fi
        exit 18
      fi
    fi
  fi
fi

# The shell gate after a Codex turn, part 2 (part 1 above the post-implement
# hook). repo.test_command runs outside the sandbox, without the Bureau
# secrets, the same way as the COMPLETE check below, over the pushed state.
# Green, and the stage goes on as COMPLETE (the check below then does not run
# the suite a second time); red, and the run is NEEDS_HUMAN again, with the
# result in the summary comment. A status the hook or the squash-range check
# set in between (POST_IMPLEMENT_FAILED, CI_MARKER) halts as it would anyway.
if [ "$SANDBOX_GATE_PENDING" = 1 ] && [ "$STATUS" = "COMPLETE" ]; then
  echo "  running repo.test_command outside the Codex sandbox (verified gate-only blockers)"
  OUTSIDE_RC=0
  BUREAU_STAGE_TIMEOUT="$THIS_TIMEOUT" bureau_wrapper_capture OUTSIDE_GATE codex_gate_run implement "$IMPLEMENT_GATE_PLAN" || OUTSIDE_RC=$?
  if bureau_wrapper_stopped; then printf '%s\n' "$OUTSIDE_GATE" >&2; exit "$OUTSIDE_RC"; fi
  case "$OUTSIDE_RC" in
    25|124|130) printf '%s\n' "$OUTSIDE_GATE" >&2; exit "$OUTSIDE_RC" ;;
  esac
  bureau_ticket_checkpoint "$ISSUE"
  [ "$OUTSIDE_RC" = 0 ] || OUTSIDE_GATE='{"green":false,"logs":[]}'
  if [ "$(printf '%s' "$OUTSIDE_GATE" | jq -r '.green')" = true ]; then
    GATE_LINE="shell gate outside the Codex sandbox green: the run continues as COMPLETE"
  else
    STATUS="NEEDS_HUMAN"
    GATE_LINE="shell gate outside the Codex sandbox red: NEEDS_HUMAN stays"
  fi
  echo "  $GATE_LINE"
  ITER_LOG+="  $GATE_LINE"$'\n'
  GATE_LOGS=$(printf '%s' "$OUTSIDE_GATE" | jq -r '.logs[]?')
  ITER_LOG+="  outside gate logs: ${GATE_LOGS:-unavailable}"$'\n'
fi

if [ "$STATUS" = "COMPLETE" ] && [ "$SANDBOX_GATE_PENDING" != 1 ] && [ "$(resolve_runner_for_stage implement)" = codex ]; then
  TEST_COMMAND=$(bureau_get '.repo.test_command // empty')
  [ -n "$TEST_COMMAND" ] || { echo 'Codex completion needs repo.test_command for independent verification.' >&2; exit 24; }
  # Branch code: without the Bureau secrets (bureau_untrusted_env, bureau-env.sh).
  if codex_gate_outside_enabled implement; then
    # Authenticate the pre-hook pass; reuse its gate only at an unchanged HEAD.
    # Hook commits get a new reservation and execution over the final state.
    OUTSIDE_RC=0
    BUREAU_STAGE_TIMEOUT="$THIS_TIMEOUT" bureau_wrapper_capture OUTSIDE_GATE codex_gate_check implement "$RESULT" "$IMPLEMENT_GATE_CONTEXT" "$HEAD_BEFORE_HOOK" || OUTSIDE_RC=$?
    if bureau_wrapper_stopped; then printf '%s\n' "$OUTSIDE_GATE" >&2; exit "$OUTSIDE_RC"; fi
    case "$OUTSIDE_RC" in
      25|124|130) printf '%s\n' "$OUTSIDE_GATE" >&2; exit "$OUTSIDE_RC" ;;
    esac
    [ "$OUTSIDE_RC" = 0 ] && [ "$(printf '%s' "$OUTSIDE_GATE" | jq -r '.green // false')" = true ] || exit 14
  else
    if [ -n "${BUREAU_TEST_WRAPPER_CONTEXT:-}" ]; then
      COMPLETION_RC=0
      bureau_wrapped_test "" bash --noprofile --norc -c "$TEST_COMMAND" || COMPLETION_RC=$?
      if bureau_wrapper_stopped; then exit "$COMPLETION_RC"; fi
      [ "$COMPLETION_RC" = 0 ] || exit 14
    else
      bureau_untrusted_env bash --noprofile --norc -c "$TEST_COMMAND" || exit 14
    fi
  fi
fi

PR_URL=""
NEEDS_HUMAN_UNMARKED=0
# A pass may only hand off against the hold snapshot included in its prompt.
if [ -n "$IMPLEMENT_EXPECTED" ]; then
  bureau_implementation_context "$ISSUE" "$IMPLEMENT_EXPECTED" >/dev/null
fi
case "$STATUS" in
  COMPLETE)
    # When QA is configured (opt-in), the implement pipeline routes through QA
    # instead of going straight to code review. QA runs the test suite and
    # writes missing tests before a reviewer sees the PR.
    if [ -n "${BUREAU_STATE_QA:-}" ]; then
      NEXT_STATE_LABEL="QA"
      NEXT_STATE_ID="$BUREAU_STATE_QA"
    else
      NEXT_STATE_LABEL="Build Review"
      NEXT_STATE_ID="$BUREAU_STATE_BUILD_REVIEW"
    fi

    PR_URL=$(open_or_update_pr_ready "$ISSUE" "$ISSUE_TITLE")
    bureau_ticket_checkpoint "$ISSUE" latched
    bureau_record_pr_url "$PR_URL" || true
    post_comment "$ISSUE" "$(bureau_comment_projection "$(build_summary_comment COMPLETE "$TASKS_DONE_TOTAL" "$ITER_LOG" "$PR_URL")")"
    move_issue "$ISSUE" "$NEXT_STATE_ID"
    echo "  Moved $ISSUE to $NEXT_STATE_LABEL"
    ;;

  NEEDS_HUMAN|STUCK|CAP_TIME|PARTIAL|CI_MARKER|POST_IMPLEMENT_FAILED)
    # PARTIAL with real commits proceeds to downstream gates as ready-for-review
    # so CI fires on the ready_for_review transition (the ready-flip requirement). Every
    # other halt status — and PARTIAL with zero commits — stays draft (FR-002,
    # FR-003). The summary comment, needs-human label, escalation log, and
    # operator status report below are unchanged (FR-005).
    # CI_MARKER stays draft like every other halt status: a ready PR would be
    # exactly the hand-off the squash-range check refuses. Its report also goes
    # on the PR, once the PR is sure to exist.
    if [ "$STATUS" = "PARTIAL" ] && [ "$COMMITS_TOTAL" -gt 0 ]; then
      PR_URL=$(open_or_update_pr_ready "$ISSUE" "$ISSUE_TITLE")
      bureau_ticket_checkpoint "$ISSUE" latched
      bureau_record_pr_url "$PR_URL" || true
    else
      PR_URL=$(open_or_update_pr_draft "$ISSUE" "$ISSUE_TITLE")
      bureau_ticket_checkpoint "$ISSUE" latched
      bureau_record_pr_url "$PR_URL" || true
    fi
    if [ "$STATUS" = "CI_MARKER" ]; then
      comment_on_branch_pr "$BRANCH" "$SQUASH_REPORT"
    fi
    PR_NUMBER=$(gh pr list --head "$BRANCH" --json number --jq '.[0].number' 2>/dev/null || echo "")
    if mark_needs_human "$ISSUE" implement; then
      log_escalation "$ISSUE" "implement" "$i" \
        "$STATUS: $TASKS_DONE_TOTAL tasks done across $i iter(s)" \
        "${PR_NUMBER:-0}" "$BRANCH"
    else
      NEEDS_HUMAN_UNMARKED=1
    fi
    SUMMARY=$(bureau_comment_projection "$(build_summary_comment "$STATUS" "$TASKS_DONE_TOTAL" "$ITER_LOG" "$PR_URL")")
    if [ "$STATUS" = NEEDS_HUMAN ]; then
      QUESTIONS=$(bureau_comment_projection "$(parse_claude_json "$RESULT" '.notes.needs_human // []')")
      HOLD_COMMENT=$(post_implementation_hold "$ISSUE" "$BRANCH" "Questions for human (provider notes.needs_human):
$QUESTIONS

$SUMMARY") || exit 24
      comment_on_branch_pr "$BRANCH" "$HOLD_COMMENT" required || exit 18
    else
      post_comment "$ISSUE" "$SUMMARY"
    fi
    if [ "$STATUS" = NEEDS_HUMAN ]; then bureau_outcome_signal human_hold || true; fi
    NEXT_STATE_LABEL="Build (needs-human)"
    ;;
esac

echo ""
echo "═══════════════════════════════════════"
echo "  Implement pipeline complete: $ISSUE"
echo "  Branch: $BRANCH"
echo "  PR: ${PR_URL:-existing}"
echo "  Status: $NEXT_STATE_LABEL ($STATUS)"
echo "═══════════════════════════════════════"

# A needs-human escalation whose label could not be written must not read as
# success to the driver: the local hold keeps the queue away, the
# non-zero exit stops a shepherd.
# An out-of-band hook stop keeps its protocol code after the halt work,
# including when the needs-human label could not be written.
if [ "$POST_IMPLEMENT_FAILED" = 1 ] && [ "$POST_IMPLEMENT_EXIT_CODE" != 14 ]; then exit "$POST_IMPLEMENT_EXIT_CODE"; fi
if [ "$NEEDS_HUMAN_UNMARKED" = 1 ]; then exit 25; fi

# A failed post-implement hook has been handled like every halt above (draft
# PR, needs-human, escalation log, summary comment with its report); the stage
# still ends non-zero so the shepherd halts and the queue alerts it as
# build-failed (14) for a project failure, or the preserved wrapper stop code.
# For ordinary project failures, an unwritten needs-human label keeps exit 25.
# Wrapper stops retain their determined code after the same halt work.
if [ "$POST_IMPLEMENT_FAILED" = 1 ]; then
  exit "$POST_IMPLEMENT_EXIT_CODE"
fi
