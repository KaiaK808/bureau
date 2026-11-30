#!/bin/bash
# bureau-env.sh — read the pipeline's keys from a .env file without ever
# executing it, and run code the branch controls without them. A library:
# sourcing it switches allexport off (v3.2, see below) and defines functions. One of them is named
# `git`: in every script that sources this file, git commands run without the
# secrets (see the end of the file). The three .env readers read no file on
# their own and need no .bureau.json, no jq and no other external program;
# bureau_untrusted_env (at the end) reads repo.untrusted_env through bureau_get
# or jq when it is called.
#
# Sixteen scripts under scripts/ used to `source` their .env, so the
# file ran as shell code. A single space after `=` in a future entry
# (`KEY= value`) would have run `value` as a command, and bash prints it in its
# "command not found" message — straight into a log that ends up in Linear or
# GitHub.
#
#   bureau_load_env [--export] <file>
#     Reads <file> line by line and sets only the keys bureau_env_key_allowed
#     accepts. Returns 0 when the file was read, even if no key was taken, and
#     1 with the single line "bureau_load_env: cannot read <file>" on stderr
#     when it is missing, not a regular file or unreadable. --export exports
#     every key it sets except the three secrets (bureau_env_key_secret): those
#     stay shell variables of the reading script, with or without --export, and
#     lose the export attribute a parent shell gave them (v3.2). Writes nothing
#     to stdout and never prints a line or a value; the only name it prints is
#     that of a numeric key it dropped (L13).
#   bureau_env_key_allowed <name>
#     0 for a name on the key list, 1 otherwise. Silent.
#   bureau_env_key_secret <name>
#     0 for LINEAR_API_KEY, TELEGRAM_BOT_TOKEN and TELEGRAM_ALERT_CHAT_ID, 1
#     otherwise. Silent.
#   bureau_env_key_numeric <name>
#     0 for a key whose value later lands in bash arithmetic, 1 otherwise.
#     Silent.
#   bureau_secret_set <name>
#     0 when the variable <name> holds a non-empty value, 1 otherwise; a
#     running `set -x` is off while the value is looked at (v3.2). Silent.
#   bureau_secret_copy [--optional] <target> <source>
#     Sets the shell variable <target> to the value of <source> with a running
#     `set -x` off, and never exports <target> (v3.2): the stages' copy of the
#     Linear key (API_KEY). Without --optional an empty or unset <source> ends
#     the script with 1 and "<script>: <source>: Set <source> in .env" on
#     stderr, as ${source:?Set <source> in .env} did.
#
# Reading rules (specs/023-crosscheck-env-read/contracts/env-read.md, L1–L13):
#   - only `NAME=VALUE` lines count, optionally indented and prefixed with
#     `export`; comments, blank lines and anything else are skipped silently
#   - a trailing carriage return is dropped; the value is everything after the
#     FIRST `=`
#   - a value in "…" or '…' is the text between the quotes, taken literally; an
#     unquoted value loses a whitespace-separated `# comment` — cut on the raw
#     value, before any trimming — and then its surrounding whitespace
#   - values stay text: no $-expansion, no command substitution, no escapes
#   - the last entry wins; a key from the file replaces the environment's
#     value, and a key missing from the file leaves the environment alone
#   - a running `set -x` is switched off first and restored before returning,
#     so no value reaches the trace
#   - allexport (`set -a`, also from an exported SHELLOPTS) is switched off
#     and left off (v3.2): with it on, every later assignment of the reading
#     script, the API_KEY copy of the Linear key among them, would be exported
#   - a key whose value later lands in bash arithmetic is taken only as `0` or
#     as digits without a leading zero (bureau_env_key_numeric); any other
#     value — `08` and `010` among them, which bash reads as octal — is dropped
#     with a warning on stderr that names the key, never the value
#
# Must run under bash 3.2 (/bin/bash on macOS): there is no `local -` and no
# `declare -g`, so keys are assigned with `printf -v`, and every local name
# starts with _be_ so it can never shadow a key.

# v3.2: with allexport on (`set -a`, or an exported SHELLOPTS of the operator's
# shell), every function defined below would be exported to the processes the
# script starts (BASH_FUNC_git%% and the rest), and every later assignment with
# it. Off before anything is defined; bureau_load_env switches it off again.
set +a
# All stage children, including repository tooling, inherit this policy.
# Isolated Python (-I) ignores it, so Bureau's own calls also pass -B.
export PYTHONDONTWRITEBYTECODE=1

# Resolve the snapshot interpreter at library load, before reading keys or
# entering branch-controlled directories. Bash 3.2's command -p/-v and type -P
# can still return a hashed command, so clear the hash in this subshell and
# search only the system's default PATH. Never use the caller's PATH, Python
# function, virtualenv or inherited private variable. A missing interpreter
# blocks snapshots below, not the pure-Bash .env readers.
_BUREAU_ENV_PYTHON=$(
  PATH="$(/usr/bin/getconf PATH)" || exit 1
  builtin hash -r
  builtin type -P python3
) || _BUREAU_ENV_PYTHON=''
case "$_BUREAU_ENV_PYTHON" in
  /*) if [ ! -f "$_BUREAU_ENV_PYTHON" ] || [ ! -x "$_BUREAU_ENV_PYTHON" ]; then _BUREAU_ENV_PYTHON=''; fi ;;
  *) _BUREAU_ENV_PYTHON='' ;;
esac
export -n _BUREAU_ENV_PYTHON

# The key list: every name with prefix BUREAU_, LINEAR_, TELEGRAM_ or
# BRAINHUGGERS_ that one of the 16 readers or bureau-config.sh reads and that
# bureau-config.sh does not set itself when sourced, plus the per-stage names
# bureau-config.sh builds at run time (research R-15). The inventory guard I-1
# in tests/unit/test_pipeline_env_read.py fails when a script starts reading a
# name that is on neither side.
#
# Allow the four BUREAU_LINEAR_RETRY* keys (retry count and the three
# waits of a Linear fetch). They are NOT on the numeric list: their values stay
# digits with a possible leading zero, and _bureau_linear_number in
# bureau-config.sh checks each one before it can reach an arithmetic context.
# Allow BUREAU_LINEAR_MAX_TIME and BUREAU_LINEAR_CONNECT_TIMEOUT (the
# time limit of one Linear request) on the same terms.
# BUREAU_POST_IMPLEMENT_TIMEOUT (the limit of repo.post_implement_command) sits
# with the implement timeouts, on the numeric list too; implement-pipeline.sh
# also validates it through bureau_number before use.
bureau_env_key_allowed() {
  case "$1" in
    LINEAR_API_KEY | TELEGRAM_BOT_TOKEN | TELEGRAM_ALERT_CHAT_ID | \
    BUREAU_MODEL_DEFAULT | BUREAU_CODEX_MODEL_DEFAULT | \
    BUREAU_DRY_RUN | BUREAU_FORCE_ALL_AGENTS | BUREAU_HEADROOM_WRAP | BUREAU_USE_GOAL_LOOP | \
    BUREAU_CAVEMAN_LEVEL | BUREAU_COST_TRACKING | BUREAU_COST_DIR | \
    BUREAU_USAGE_FILE | BRAINHUGGERS_USAGE_FILE | BUREAU_DISABLE_THROTTLE | \
    BUREAU_PATH_PREFIX_STRIP | BUREAU_REVIEW_MERGE_CAP_KB | \
    BUREAU_IMPL_MAX_ITER | BUREAU_IMPL_ITER_TIMEOUT | BUREAU_IMPL_TOTAL_TIMEOUT | \
    BUREAU_IMPL_PR_RETRIES | BUREAU_IMPL_PR_RETRY_WAIT | \
    BUREAU_POST_IMPLEMENT_TIMEOUT | \
    BUREAU_SUPERVISOR_MAX_CRASHES | BUREAU_SUPERVISOR_STABILITY_WINDOW | \
    BUREAU_SESSION | BUREAU_SESSION_NAME | \
    BUREAU_NO_MERGE | BUREAU_STOP_REQUESTED | \
    BUREAU_LINEAR_RETRIES | BUREAU_LINEAR_RETRY_WAIT_1 | \
    BUREAU_LINEAR_RETRY_WAIT_2 | BUREAU_LINEAR_RETRY_WAIT_3 | \
    BUREAU_LINEAR_MAX_TIME | BUREAU_LINEAR_CONNECT_TIMEOUT | \
    BUREAU_MODEL_[A-Z]* | BUREAU_RUNNER_[A-Z]* | BUREAU_CODEX_MODEL_[A-Z]*)
      return 0
      ;;
  esac
  return 1
}

# The numbers among them. Bash evaluates the CONTENT of a variable a second time
# inside $(( … )), (( … )) and [[ … -lt … ]], so a value of the form
# x[$(command)] runs command at the reading script's arithmetic, not here — the
# one way left for a .env value to become a command (review of 79a9825). These
# keys are therefore taken only as `0` or as digits without a leading zero
# (L13); anything else is dropped, so the reading script's own default holds.
# Evaluated a second time today:
# implement-pipeline.sh:513 (BUREAU_IMPL_MAX_ITER) and :515
# (BUREAU_IMPL_TOTAL_TIMEOUT), code-review-pipeline.sh:279
# (BUREAU_REVIEW_MERGE_CAP_KB). The other three reach only the `[` builtin,
# which does not re-evaluate its arguments (implement-pipeline.sh:523,
# queue-loop-supervised.sh:89 and :98) — they are the numeric knobs of the very
# same loops, and one edit from `[` to `[[` would evaluate them, so they carry
# the same rule. No other listed key reaches arithmetic, a numeric [[ … ]] or
# let.
bureau_env_key_numeric() {
  case "$1" in
    BUREAU_IMPL_MAX_ITER | BUREAU_IMPL_ITER_TIMEOUT | BUREAU_IMPL_TOTAL_TIMEOUT | \
    BUREAU_IMPL_PR_RETRIES | BUREAU_IMPL_PR_RETRY_WAIT | \
    BUREAU_POST_IMPLEMENT_TIMEOUT | BUREAU_REVIEW_MERGE_CAP_KB | \
    BUREAU_SUPERVISOR_MAX_CRASHES | BUREAU_SUPERVISOR_STABILITY_WINDOW)
      return 0
      ;;
  esac
  return 1
}

# bureau_number <key> <value> <default> <min> <max> — consumer-side guard,
# including inherited values that never went through bureau_load_env. Like
# _bureau_linear_number, check literal digits and length BEFORE numeric tests,
# then strip leading zeros so no later arithmetic reads an octal number.
# Callers supply trusted bounds/defaults. Ten digits fit Bash 3.2's integers;
# the per-key maximum bounds any subsequent multiplication as well.
bureau_number() {
  local _ben_key="$1" _ben_value="$2" _ben_default="$3" _ben_min="$4" _ben_max="$5"
  case "$_ben_value" in
    ''|*[!0123456789]*) ;;
    *)
      if [ "${#_ben_value}" -le 10 ]; then
        _ben_value="${_ben_value#"${_ben_value%%[!0]*}"}"
        [ -n "$_ben_value" ] || _ben_value=0
        if [ "$_ben_value" -ge "$_ben_min" ] && [ "$_ben_value" -le "$_ben_max" ]; then
          printf '%s' "$_ben_value"
          return 0
        fi
      fi
      ;;
  esac
  printf 'warning: %s ignored: expected digits in the accepted range; using the default\n' "$_ben_key" >&2
  printf '%s' "$_ben_default"
}

# The secrets among them (v3.2). An exported variable is in the environment of
# every process the script starts — its gh, jq, date and Python helpers — and
# any process of the same user (a test server a branch left running) reads
# that through /proc/<pid>/environ on Linux and `ps -E` on macOS (for
# executables that are not Apple platform binaries). The stages' own Linear
# and Telegram requests read these as shell variables and hand them to curl on
# stdin (_bureau_linear_fetch and alert_telegram in bureau-config.sh), and
# every Bureau script that needs one reads .env itself, so bureau_load_env
# never exports them. A secret only the environment holds (the operator's shell
# exported it, .env does not define it) is left as it is: Bureau does not change
# values from the operator's shell, and it is already in the environment of
# every process below that shell (SECURITY.md: keep the keys only in .env).
bureau_env_key_secret() {
  case "$1" in
    LINEAR_API_KEY | TELEGRAM_BOT_TOKEN | TELEGRAM_ALERT_CHAT_ID) return 0 ;;
  esac
  return 1
}

bureau_load_env() {
  # L1: the very first statement turns a running trace off, before any line or
  # value is expanded; every return below restores it.
  case $- in
    (*x*) set +x; local _be_trace=1 ;;
    (*) local _be_trace=0 ;;
  esac
  # v3.2: an operator shell that ran `set -a` and exported SHELLOPTS starts every Bureau bash with
  # allexport on, and then each assignment the reading script makes after this load would be
  # exported to the processes it starts, the stages' API_KEY copy of the Linear key included. Off
  # here, and left off: the shell that holds the secrets exports only what it names.
  set +a
  local _be_export=0
  if [ "${1:-}" = "--export" ]; then
    _be_export=1
    shift
  fi
  local _be_file="${1:-}"
  if [ -z "$_be_file" ] || [ ! -f "$_be_file" ] || [ ! -r "$_be_file" ]; then
    echo "bureau_load_env: cannot read $_be_file" >&2
    if [ "$_be_trace" = 1 ]; then set -x; fi
    return 1
  fi

  local _be_assign='^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$'
  local _be_tail='^[[:space:]]*(#.*)?$'
  local _be_number='^(0|[1-9][0-9]*)$'
  local _be_line _be_name _be_raw _be_value _be_quote _be_rest _be_inner _be_after
  while IFS= read -r _be_line || [ -n "$_be_line" ]; do
    _be_line="${_be_line%$'\r'}"
    [[ $_be_line =~ $_be_assign ]] || continue
    _be_name="${BASH_REMATCH[2]}"
    _be_raw="${BASH_REMATCH[3]}"
    bureau_env_key_allowed "$_be_name" || continue

    _be_value="${_be_raw#"${_be_raw%%[![:space:]]*}"}"
    _be_quote="${_be_value:0:1}"
    if [ "$_be_quote" = '"' ] || [ "$_be_quote" = "'" ]; then
      _be_rest="${_be_value:1}"
      _be_inner="${_be_rest%%"$_be_quote"*}"
      _be_after="${_be_rest#*"$_be_quote"}"
      if [ "$_be_inner" != "$_be_rest" ] && [[ $_be_after =~ $_be_tail ]]; then
        _be_value="$_be_inner"
      else
        _be_value="${_be_value%"${_be_value##*[![:space:]]}"}"
      fi
    else
      # Cut the comment on the RAW value: trimming first would turn
      # `KEY= # comment` into "# comment" (research R-10).
      _be_value="${_be_raw%%[[:space:]]#*}"
      _be_value="${_be_value#"${_be_value%%[![:space:]]*}"}"
      _be_value="${_be_value%"${_be_value##*[![:space:]]}"}"
    fi

    # L13: a key that later lands in arithmetic is taken only as `0` or digits
    # without a leading zero. A digits-only test was not enough: bash reads a
    # leading zero as octal, so `08` aborts the arithmetic it reaches
    # (implement-pipeline.sh:515, exit 1) and `010` silently becomes 8 — the
    # guard promised more than it gave (review of 3d168a0). Both fall back to
    # the reading script's own default now. The warning names the key and never
    # the value (L11 holds for the value).
    if bureau_env_key_numeric "$_be_name" && ! [[ $_be_value =~ $_be_number ]]; then
      echo "bureau_load_env: $_be_name ignored, value is not a plain number" >&2
      continue
    fi

    printf -v "$_be_name" '%s' "$_be_value"
    if bureau_env_key_secret "$_be_name"; then
      export -n "${_be_name?}"
    elif [ "$_be_export" = 1 ]; then
      export "${_be_name?}"
    fi
  done < "$_be_file"

  if [ "$_be_trace" = 1 ]; then set -x; fi
  return 0
}

# bureau_secret_set and bureau_secret_copy (v3.2) — a stage run under `bash -x`, or with xtrace in
# an exported SHELLOPTS, prints every command it runs with its words expanded: `[ -n "$KEY" ]`
# and `API_KEY="$LINEAR_API_KEY"` would put the key on stderr, which the queue loop writes to its
# log. These two look at and copy a secret with the trace off, and restore it.
bureau_secret_set() {
  case $- in
    (*x*) set +x; local _bss_trace=1 ;;
    (*) local _bss_trace=0 ;;
  esac
  local _bss_rc=1
  [ -z "${!1:-}" ] || _bss_rc=0
  if [ "$_bss_trace" = 1 ]; then set -x; fi
  return "$_bss_rc"
}

bureau_secret_copy() {
  case $- in
    (*x*) set +x; local _bsc_trace=1 ;;
    (*) local _bsc_trace=0 ;;
  esac
  local _bsc_optional=0
  if [ "${1:-}" = --optional ]; then _bsc_optional=1; shift; fi
  if [ "$_bsc_optional" = 0 ] && [ -z "${!2:-}" ]; then
    echo "$0: $2: Set $2 in .env" >&2
    exit 1
  fi
  printf -v "$1" '%s' "${!2:-}"
  export -n "${1?}"
  if [ "$_bsc_trace" = 1 ]; then set -x; fi
  return 0
}

# ── Code from the branch runs without Bureau secrets ──────────────────────────
# "The seven": the Bureau-owned secrets from .env (LINEAR_API_KEY,
# TELEGRAM_BOT_TOKEN, TELEGRAM_ALERT_CHAT_ID) and the GitHub token variables
# (GH_TOKEN, GITHUB_TOKEN, GH_ENTERPRISE_TOKEN, GITHUB_ENTERPRISE_TOKEN).
# Removing a name also removes every other exported variable that carries its
# value: a value of 6 characters or more anywhere inside another value (the
# stages' API_KEY copy of the Linear key, a token inside a remote URL or an
# Authorization header), a shorter one only when it is the whole value — inside
# matching of two to five characters would take out every variable that
# happens to contain them. BASH_ENV and ENV go as well: a bash child sources
# the file BASH_ENV names at startup (a relative name from its working
# directory, which can be the branch's worktree), and pointed at .env it would
# read the keys back in. Code the branch controls also loses BUREAU_ENV_FILE
# and BUREAU_CONFIG (_BUREAU_UNTRUSTED_PATHS): no secret, but the absolute path
# to the operator's .env and .bureau.json; Bureau's own scripts keep reading
# them (until v3.3.0 the default mode passed them on). Keep the lists and the 6
# here equal to UNTRUSTED_REMOVE, UNTRUSTED_STARTUP, UNTRUSTED_PATHS,
# UNTRUSTED_HOST_PREFIXES, COPY_MIN and UNTRUSTED_KEEP in bureau-provider.py;
# tests/test_untrusted_env.sh compares the implementations and pins both.
# Every child also loses the host pane variables (_BUREAU_UNTRUSTED_HOST_PREFIXES):
# a headless agent's SessionStart hook must not claim the operator's Herdr pane.
# Every function below leaves the calling shell alone (the stage keeps its keys
# for its own Linear, GitHub and Telegram calls), calls env by its absolute path
# /usr/bin/env (a PATH entry such as node_modules/.bin cannot stand in for it),
# and switches a running `set -x` off while values are compared (L1 above); the
# traced command line shows names, never a value.
#
# bureau_untrusted_env [--check] [NAME=VALUE ...] <command> [argument ...]
#   Runs code the branch controls: the review build check
#   (code-review-pipeline.sh), the three QA test runs (qa-pipeline.sh),
#   repo.post_implement_command and the Codex completion test
#   (implement-pipeline.sh), the app's `test` action (bureau-app.sh) and the
#   build and test commands of upstream-port.sh. The agent processes get the
#   same reduction from bureau-provider.py (untrusted_env). The call sites start
#   their bash child with --noprofile --norc.
#   repo.untrusted_env in .bureau.json selects it:
#     absent, null or "default" — the calling environment minus the seven,
#       their copies, BASH_ENV, ENV, BUREAU_ENV_FILE, BUREAU_CONFIG and host pane variables.
#       Everything else stays, so test commands keep their toolchain
#       variables (cargo, nvm, pyenv, a virtualenv).
#     "clean" — `env -i` with only PATH HOME USER LOGNAME SHELL TMPDIR TEMP
#       TMP LANG LC_ALL LC_CTYPE TERM TZ CI PYTHONDONTWRITEBYTECODE (exported and carrying
#       no secret's value), plus the NAME=VALUE pairs given before the command
#       (the hook's BUREAU_ISSUE and BUREAU_BRANCH).
#   Both wrappers force PYTHONDONTWRITEBYTECODE=1 after filtering, even in clean mode.
#   Host pane names are also dropped from NAME=VALUE pairs in both wrappers.
#   repo.untrusted_git_credentials absent, null or "off" resets Git credential
#   helpers, drops GIT_CONFIG_PARAMETERS and disables terminal prompting in both
#   modes; "keep" retains the previous behavior. Invalid values refuse with 24.
#   Any other value, a .bureau.json jq cannot read, or no command: the command
#   is not run, a message goes to stderr, and the function EXITS the calling
#   shell with 24 (environment-blocked), so a stage never judges code it did
#   not run. Call it in the stage's own shell: inside $(…), ( … ) or a
#   pipeline the exit ends only that subshell. With --check it only validates
#   and RETURNS 0 or 24: for a call site whose stderr goes into a log (check
#   first, so the message reaches the stage output) and for callers that map
#   the failure to a code of their own. Returns the command's exit status.
#
# bureau_without_secrets [NAME=VALUE ...] <command> [argument ...]
#   Runs a command of Bureau's own that needs none of the seven in the default
#   reduction, whatever repo.untrusted_env says ("clean" would drop what they
#   need): the provider (run_stage_for, precondition_runner) and the executor's
#   inline Python. No command: exit 24. The Linear and Telegram requests drop
#   the same variables in their own subshell (_bureau_drop_secrets).
#
# gh
#   A function in every script that sources this file: gh runs git itself (to
#   find the repository, to push for `gh pr create`), so it starts without the
#   three .env keys, their copies, BASH_ENV and ENV; it keeps the GitHub token
#   variables it authenticates with.
#
# git
#   A function in every script that sources this file. Bureau's own git
#   commands in a stage worktree run the repository's hooks and filters, and
#   those can come from the branch (core.hooksPath into the tree, the
#   pre-commit framework's .pre-commit-config.yaml, lefthook.yml, a filter
#   picked in .gitattributes). Every git command therefore runs in the default
#   reduction; those that talk to a remote (push, fetch, pull, ls-remote,
#   clone, remote, submodule) keep the GitHub token variables a credential
#   helper may read and lose the three .env keys and their copies. Local
#   commands keep running hooks and filters, only without the keys. The remote
#   ones run without hooks (v3.2): `-c core.hooksPath=/dev/null`, because a
#   hook during them — pre-push on a push, reference-transaction on every ref
#   update a fetch or push makes, the hooks of a pull's merge — would see the
#   GitHub tokens. repo.remote_git_runs_hooks: true in .bureau.json (the JSON
#   value true) runs them with hooks again, as v3.1 did, a core.hooksPath into
#   the branch's tree included; the string "operator" runs only the hooks in
#   the git common dir's hooks/ (core.hooksPath forced to its absolute path),
#   which no commit can write. Unless the setting is true, those commands do
#   not recurse into submodules (the recursion keys are switched off after
#   the caller's own options of git, a call whose arguments ask for recursion
#   is refused with 128): a child git there would run hooks the submodule's
#   own configuration defines. For the same reason clone is refused, and so is
#   a call with a git option before the subcommand that git does not define. The setting covers hooks
#   only: a filter, an fsmonitor or a credential helper the configuration
#   names still runs (SECURITY.md).
#
# bureau_exec_runtime <command> [argument ...]
#   Replaces the shell with the runtime wrapper (python3 bureau-runtime.py
#   … exec …) without BASH_ENV and ENV — every bash below it (the relaunched
#   worker or stage, the stage the worker starts after changing into the
#   branch's worktree) would source a relative BASH_ENV from there — and
#   without those of the three .env keys (and their copies) that the relaunched
#   script reads back from its .env file: set now and defined in
#   BUREAU_ENV_FILE, the only .env a stage reads (v3.2; before, a stage read
#   ./.env first). The runtime is an ancestor of every stage and runs under a
#   Python whose environment `ps -E` can read on macOS; it needs none of the keys. A
#   key that exists only in the calling environment, and the GitHub token
#   variables the stages' gh calls use, pass on unchanged.

# _bureau_env_build <mode> <names> <startup> — sets the array _BUREAU_ENV_ARGV
# to the options /usr/bin/env needs: mode default|clean, names "seven",
# "dotenv" or a list of names, startup 1 to remove BASH_ENV and ENV. An optional
# fourth argument "off" also fills _BUREAU_GIT_ENV_ARGV for branch code. Silent.
_BUREAU_UNTRUSTED_PATHS='BUREAU_ENV_FILE BUREAU_CONFIG BUREAU_TEST_WRAPPER_CONTEXT BUREAU_TEST_WRAPPER_DIGEST BUREAU_TEST_WRAPPER_KEY BUREAU_TEST_WRAPPER_KEY_FD BUREAU_TEST_WRAPPER_STOP'
_BUREAU_UNTRUSTED_HOST_PREFIXES='HERDR_'

# These names are private to this library. Remove them from child environments
# and explicit wrapper assignments. Carrier detection below reads the real
# exported environment, so callers need not reserve their own local names.
# Keep the inventory in test_env_malformed_names.sh in step with new locals.
_BUREAU_ENV_INTERNAL_NAMES='IFS _BUREAU_ENV_INTERNAL_NAMES _BUREAU_ENV_ARGV _BUREAU_ENV_PYTHON _BUREAU_GIT_ENV_ARGV _BUREAU_GIT_HOOKS_ENV _BUREAU_GIT_HOOKS_OFF
_BUREAU_UNTRUSTED_PATHS _BUREAU_UNTRUSTED_HOST_PREFIXES
_beb_mode _beb_names _beb_startup _beb_git _beb_name _beb_value _beb_exported _beb_long _beb_short _beb_entry _beb_snapshot _beb_locale
_bec_secret _beh_prefix _bue_filter _bue_trace _bue_check _bue_mode _bue_git_mode _bue_name _bue_assign_re _bue_assign
_bws_trace _bws_assign_re _bws_assign _ber_trace _ber_names _ber_name _bgh_trace
_bg_trace _bg_arg _bg_sub _bg_skip _bg_names _bg_lead _bg_mode _bg_dir _bg_unknown _bg_hooks _bg_hooks_env _bg_operator
_bds_i _bds_n _brh_filter _brh_value _boh_common _boh_git _boh_rel
_bgo_event _bgo_keys _bgo_key _bgo_name _bgo_seen _bgo_dir _bar_sub _bar_arg _bar_name _bar_long'

_bureau_env_internal_name() {
  # No locals: this predicate must not create another shadowed export.
  case " ${_BUREAU_ENV_INTERNAL_NAMES//$'\n'/ } " in (*" $1 "*) return 0 ;; esac
  return 1
}

_bureau_env_host_name() {
  local IFS=$' \t\n' _beh_prefix
  for _beh_prefix in $_BUREAU_UNTRUSTED_HOST_PREFIXES; do
    [ "${1:0:${#_beh_prefix}}" = "$_beh_prefix" ] && return 0
  done
  return 1
}

_bureau_env_build() {
  # Capture before $(...): Bash 5.2 clears errexit there and refreshes an
  # exported SHELLOPTS, rebuilding the export cache even if errexit was off.
  # That can hide an unassigned caller local's inherited value from the
  # snapshot while the real child still receives it. Process substitution
  # leaves that cache intact. Its final empty record proves producer success.
  # Bash 3.2 rejects process substitution in POSIX mode; retain its existing
  # snapshot path there. Keep the syntax inside a literal eval for that parser.
  if [ "$#" -le 4 ] && { [ "${BASH_VERSINFO[0]}" -gt 3 ] || ! shopt -oq posix; }; then
    if eval '_bureau_env_build "$1" "$2" "$3" "${4:-keep}" snapshot 3< <(/usr/bin/env -0 && printf "\0")'; then return 0; fi
    echo 'bureau environment: cannot open exported environment snapshot; command was not run (24, environment-blocked)' >&2
    exit 24
  fi
  local IFS=$' \t\n'
  local _beb_mode="$1" _beb_names="$2" _beb_startup="$3" _beb_git="${4:-keep}" _beb_name _beb_value _beb_entry _beb_snapshot _beb_exported
  # A nonempty locale binding identifies Bash's effective LC_CTYPE. An empty
  # declared binding may be an uninitialized caller local hiding the locale
  # Bash still uses, so its identity is unknown. Do not infer equivalence from
  # character probes: distinct multibyte encodings can count them identically.
  local _beb_locale=C
  for _beb_name in LC_ALL LC_CTYPE LANG; do
    if [ -n "${!_beb_name:-}" ]; then
      _beb_locale="${!_beb_name}"
      break
    elif builtin declare -p "$_beb_name" >/dev/null 2>&1; then
      _beb_locale=''
      break
    fi
  done
  local -a _beb_long
  _beb_long=(BUREAU_ENV_INPUT_V1 "$_beb_locale")
  _BUREAU_ENV_ARGV=()
  _BUREAU_GIT_ENV_ARGV=()
  if [ -z "$_BUREAU_ENV_PYTHON" ]; then
    echo 'bureau environment: no trusted snapshot interpreter; command was not run (24, environment-blocked)' >&2
    exit 24
  fi
  case "$_beb_names" in
    seven) _beb_names='LINEAR_API_KEY TELEGRAM_BOT_TOKEN TELEGRAM_ALERT_CHAT_ID GH_TOKEN GITHUB_TOKEN GH_ENTERPRISE_TOKEN GITHUB_ENTERPRISE_TOKEN' ;;
    dotenv) _beb_names='LINEAR_API_KEY TELEGRAM_BOT_TOKEN TELEGRAM_ALERT_CHAT_ID' ;;
  esac
  for _beb_name in $_beb_names; do
    _beb_value="${!_beb_name:-}"
    _beb_long+=("${#_beb_value}" "$_beb_value")
  done
  # Bash 3.2 can retain an old exported value behind an uninitialized caller
  # local (e.g. run_stage_for's rc). Neither compgen + ${!name} nor export -p
  # sees what the child actually inherits. Send local secret values on stdin
  # (never argv), followed by env's literal NUL-delimited snapshot. Only a
  # successful producer writes the final empty record. Python does all work
  # per exported entry; Bash only handles the resulting removals/clean entries.
  # Both ends require complete framing AND the helper must exit successfully.
  # Command substitution uses a pipe, with no here-string or temporary file.
  # The Bash 3.2 POSIX fallback captures inline; other shells read the pipe
  # opened above, before command substitution can change the export cache.
  _beb_snapshot=$({
    printf '%s\0' "${_beb_long[@]}" && {
      if [ "${!#}" = snapshot ]; then /bin/cat <&3
      else /usr/bin/env -0 && printf '\0'; fi
    }
  } | LC_ALL=C "$_BUREAU_ENV_PYTHON" -I -B -c '
import ctypes
import locale
import re
import sys

mode, names, startup, internal, prefixes, git_credentials = sys.argv[1:]
names = [name.encode("ascii") for name in names.split()]
internal = [name.encode("ascii") for name in internal.split()]
prefixes = [name.encode("ascii") for name in prefixes.split()]
fields = sys.stdin.buffer.read().split(b"\0")
if len(fields) < 2 or fields.pop(0) != b"BUREAU_ENV_INPUT_V1":
    sys.exit(24)
bash_ctype = fields.pop(0).decode("ascii", "surrogateescape")
long, short = [], []
lengths = {}

def secret(value, length):
    if not value:
        return
    if not equivalent or length >= 6:
        long.append(value)
    else:
        short.append(value)

for name in names:
    if len(fields) < 2 or not re.fullmatch(b"[0-9]+", fields[0]):
        sys.exit(24)
    lengths[fields[1]] = int(fields[0])
    del fields[:2]
if fields == [b"", b""]:
    entries = []
elif len(fields) >= 3 and fields[-2:] == [b"", b""]:
    entries = fields[:-2]
else:
    sys.exit(24)
if any(not entry or b"=" not in entry for entry in entries):
    sys.exit(24)
entries = [entry.split(b"=", 1) for entry in entries]
# Start Python under C: older system Pythons abort before executing any code
# for an installed locale with an empty CODESET. The producer still snapshots
# the original exported locale. Use that snapshot, never caller-local locale
# variables or the helper-only startup override, for hidden secret copies.
environment = dict(entries)
ctype = next((environment[name] for name in (b"LC_ALL", b"LC_CTYPE", b"LANG")
              if environment.get(name)), b"C").decode("ascii", "surrogateescape")
def locale_identity(name):
    if not name:
        return None
    try:
        identity = locale.setlocale(locale.LC_CTYPE, name)
        return identity, locale.nl_langinfo(locale.CODESET)
    except (locale.Error, ValueError, UnicodeError):
        return None

bash_locale = locale_identity(bash_ctype)
helper_locale = locale_identity(ctype)
equivalent = bool(bash_locale and helper_locale and (
    (bash_locale[1] and bash_locale[1] == helper_locale[1])
    or bash_locale[0] == helper_locale[0]))
if helper_locale is None:
    locale.setlocale(locale.LC_CTYPE, "C")
# Only equal nonempty CODESET names or the same resolved locale establish
# equivalence. An unknown/mismatched encoding makes EVERY nonempty secret an
# embedded match, including visible short secrets with known Bash lengths.
# Bash uses libc multibyte counting. Its locale tables can disagree with
# Python codecs (or report no CODESET at all), so count through libc too.
# mblen owns its conversion state; this helper is single-threaded, resets
# before each value and after invalid bytes, and stops at the six-char bound.
mblen = ctypes.CDLL(None).mblen
mblen.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
mblen.restype = ctypes.c_int

def libc_length(value, limit=6):
    data = ctypes.create_string_buffer(value)
    mblen(None, 0)
    offset = length = 0
    while offset < len(value) and length < limit:
        step = mblen(ctypes.byref(data, offset), len(value) - offset)
        if step < 1:
            step = 1
            mblen(None, 0)
        offset += step
        length += 1
    return length

if helper_locale and helper_locale[1].upper().replace("-", "") == "UTF8":
    def exported_length(value):
        return len(value.decode("utf-8", "surrogateescape"))
else:
    exported_length = libc_length
for value, length in lengths.items():
    secret(value, length)
for name, value in entries:
    if name in names:
        secret(value, lengths[value] if value in lengths else exported_length(value))

def carries(value):
    return any(key in value for key in long) or value in short

if mode == "clean":
    allowed = b"PATH HOME USER LOGNAME SHELL TMPDIR TEMP TMP LANG LC_ALL LC_CTYPE TERM TZ CI PYTHONDONTWRITEBYTECODE".split()
    result = [("e", name + b"=" + value) for name, value in entries
              if name in allowed and not any(name.startswith(p) for p in prefixes) and not carries(value)]
elif mode == "default":
    drops = names + ([b"BASH_ENV", b"ENV"] if startup == "1" else []) + internal
    if git_credentials == "off": drops.append(b"GIT_CONFIG_PARAMETERS")
    result = [("u", name) for name in drops]
    for name, value in entries:
        if name in drops:
            continue
        if any(name.startswith(p) for p in prefixes) or (
                re.fullmatch(b"[a-zA-Z_][a-zA-Z0-9_]*", name) and value and carries(value)):
            result.append(("u", name))
else:
    sys.exit(24)
if git_credentials == "off":
    # Match untrusted_git_env in bureau-provider.py, using the filtered snapshot.
    removed = {value for tag, value in result if tag == "u"}
    filtered = {name: value for name, value in entries
                if (mode == "clean" and name in allowed and not carries(value))
                or (mode == "default" and name not in removed)}
    count = filtered.get(b"GIT_CONFIG_COUNT", b"0")
    digits = count.lstrip(b"0") or b"0"
    if not re.fullmatch(b"[0-9]+", count) or len(digits) > 10 or int(digits) >= 2147483647:
        if mode == "default":
            result.extend(("u", name) for name in filtered
                          if name == b"GIT_CONFIG_COUNT" or re.fullmatch(b"GIT_CONFIG_(KEY|VALUE)_[0-9]+", name))
        digits = b"0"
    index = int(digits)
    updates = {b"GIT_CONFIG_COUNT": str(index + 1).encode(), b"GIT_CONFIG_KEY_%d" % index: b"credential.helper",
               b"GIT_CONFIG_VALUE_%d" % index: b"", b"GIT_TERMINAL_PROMPT": b"0"}
    result.extend(("g", name + b"=" + value) for name, value in updates.items())
# ASCII-only tokens cannot undergo word splitting inside a name or globbing.
# Reject NULs and malformed/truncated frames again on the consuming side.
print("BUREAU_ENV_V1" + "".join(" " + tag + "".join("\\x%02x" % byte for byte in value)
                                for tag, value in result) + " END")
' "$_beb_mode" "$_beb_names" "$_beb_startup" "$_BUREAU_ENV_INTERNAL_NAMES" \
    "$_BUREAU_UNTRUSTED_HOST_PREFIXES" "$_beb_git" | {
    # A NUL in helper output must not silently disappear in $(...). Read once
    # through a pipe with NUL as the delimiter: only EOF (no NUL) is expected.
    if IFS= read -r -d '' _beb_snapshot; then exit 24
    else [ "$?" = 1 ] || exit 24; fi
    printf '%s' "$_beb_snapshot"
  }
  # Check every status without changing SHELLOPTS: the Bash 3.2 POSIX
  # fallback still depends on the subshell's original export cache.
  [ "${PIPESTATUS[*]}" = '0 0 0' ] || exit 24) || {
    echo 'bureau environment: cannot read exported environment; command was not run (24, environment-blocked)' >&2
    exit 24
  }
  _beb_exported='^BUREAU_ENV_V1( [ueg](\\x(0[1-9a-f]|[1-9a-f][0-9a-f]))+)* END$'
  if ! [[ $_beb_snapshot =~ $_beb_exported ]]; then
    echo 'bureau environment: invalid exported environment frame; command was not run (24, environment-blocked)' >&2
    exit 24
  fi
  if [ "$_beb_mode" = clean ]; then _BUREAU_ENV_ARGV=(-i); fi
  for _beb_entry in $_beb_snapshot; do
    case "$_beb_entry" in BUREAU_ENV_V1|END) continue ;; esac
    _beb_name="${_beb_entry:0:1}"
    printf -v _beb_entry '%b' "${_beb_entry:1}" || exit 24
    case "$_beb_mode:$_beb_name" in
      default:u)
        case "$_beb_entry" in ''|*=*) exit 24 ;; esac
        _BUREAU_ENV_ARGV+=(-u "$_beb_entry") ;;
      clean:e)
        case "$_beb_entry" in
          PATH=*|HOME=*|USER=*|LOGNAME=*|SHELL=*|TMPDIR=*|TEMP=*|TMP=*|LANG=*|LC_ALL=*|LC_CTYPE=*|TERM=*|TZ=*|CI=*|PYTHONDONTWRITEBYTECODE=*) ;;
          *) exit 24 ;;
        esac
        _BUREAU_ENV_ARGV+=("$_beb_entry") ;;
      default:g|clean:g)
        [ "$_beb_git" = off ] || exit 24
        case "$_beb_entry" in
          GIT_CONFIG_COUNT=*|GIT_CONFIG_KEY_*=credential.helper|GIT_CONFIG_VALUE_*=|GIT_TERMINAL_PROMPT=0) ;;
          *) exit 24 ;;
        esac
        _BUREAU_GIT_ENV_ARGV+=("$_beb_entry") ;;
      *) exit 24 ;;
    esac
  done
  return 0
}

_bureau_untrusted_env_mode() {
  local _bue_filter='.repo.untrusted_env | if . == null then "default" elif . == "default" or . == "clean" then . else "invalid: " + tojson end'
  if declare -F bureau_get >/dev/null 2>&1; then
    bureau_get "$_bue_filter"
  elif [ -n "${BUREAU_CONFIG:-}" ]; then
    jq -r "$_bue_filter" "$BUREAU_CONFIG"
  else
    printf 'default\n'
  fi
}

_bureau_untrusted_git_credentials_mode() {
  local _bue_filter='.repo.untrusted_git_credentials | if . == null then "off" elif . == "off" or . == "keep" then . else "invalid: " + tojson end'
  if declare -F bureau_get >/dev/null 2>&1; then
    bureau_get "$_bue_filter"
  elif [ -n "${BUREAU_CONFIG:-}" ]; then
    jq -r "$_bue_filter" "$BUREAU_CONFIG"
  else
    printf 'off\n'
  fi
}

# FD 8 belongs only to a routed shell and its trusted coordinator. Environment
# reductions can also start project code directly (including Git hooks).
_bureau_report_command() {
  if [ -n "${_BUREAU_WRAPPER_REPORT_FD:-}" ] && [ "${_BUREAU_WRAPPER_COORDINATOR:-0}" != 1 ]; then
    ( exec 8>&-; "$@" )
  else
    "$@"
  fi
}

bureau_untrusted_env() {
  case $- in
    (*x*) set +x; local _bue_trace=1 ;;
    (*) local _bue_trace=0 ;;
  esac
  local _bue_check=0 _bue_mode _bue_git_mode _bue_name
  local _bue_assign_re='^[A-Za-z_][A-Za-z0-9_]*='
  local -a _bue_assign
  _bue_assign=()
  if [ "${1:-}" = --check ]; then _bue_check=1; shift; fi

  if ! _bue_mode=$(_bureau_untrusted_env_mode 2>&1) \
     || { [ "$_bue_mode" != default ] && [ "$_bue_mode" != clean ]; }; then
    echo "bureau_untrusted_env: repo.untrusted_env must be absent, \"default\" or \"clean\" (read: ${_bue_mode:-nothing}); the command was not run (24, environment-blocked)" >&2
    if [ "$_bue_trace" = 1 ]; then set -x; fi
    if [ "$_bue_check" = 1 ]; then return 24; fi
    exit 24
  fi
  if ! _bue_git_mode=$(_bureau_untrusted_git_credentials_mode 2>&1) \
     || { [ "$_bue_git_mode" != off ] && [ "$_bue_git_mode" != keep ]; }; then
    echo "bureau_untrusted_env: repo.untrusted_git_credentials must be absent, \"off\" or \"keep\" (read: ${_bue_git_mode:-nothing}); the command was not run (24, environment-blocked)" >&2
    if [ "$_bue_trace" = 1 ]; then set -x; fi
    if [ "$_bue_check" = 1 ]; then return 24; fi
    exit 24
  fi
  if [ "$_bue_check" = 1 ]; then
    (_bureau_env_build "$_bue_mode" seven 1 "$_bue_git_mode") || {
      if [ "$_bue_trace" = 1 ]; then set -x; fi
      return 24
    }
    if [ "$_bue_trace" = 1 ]; then set -x; fi
    return 0
  fi

  while [ "$#" -gt 0 ] && [[ $1 =~ $_bue_assign_re ]]; do
    if ! _bureau_env_host_name "${1%%=*}" && ! _bureau_env_internal_name "${1%%=*}"; then _bue_assign+=("$1"); fi
    shift
  done
  if [ "$#" = 0 ]; then
    echo "bureau_untrusted_env: no command given; nothing was run (24, environment-blocked)" >&2
    if [ "$_bue_trace" = 1 ]; then set -x; fi
    exit 24
  fi

  _bureau_env_build "$_bue_mode" seven 1 "$_bue_git_mode"
  if [ "$_bue_mode" = default ]; then
    local IFS=$' \t\n'
    for _bue_name in $_BUREAU_UNTRUSTED_PATHS; do _BUREAU_ENV_ARGV+=(-u "$_bue_name"); done
  fi
  if [ "$_bue_trace" = 1 ]; then set -x; fi
  _bureau_report_command /usr/bin/env "${_BUREAU_ENV_ARGV[@]}" ${_bue_assign[@]+"${_bue_assign[@]}"} ${_BUREAU_GIT_ENV_ARGV[@]+"${_BUREAU_GIT_ENV_ARGV[@]}"} PYTHONDONTWRITEBYTECODE=1 "$@"
}

bureau_without_secrets() {
  case $- in
    (*x*) set +x; local _bws_trace=1 ;;
    (*) local _bws_trace=0 ;;
  esac
  local _bws_assign_re='^[A-Za-z_][A-Za-z0-9_]*='
  local -a _bws_assign
  _bws_assign=()
  while [ "$#" -gt 0 ] && [[ $1 =~ $_bws_assign_re ]]; do
    if ! _bureau_env_host_name "${1%%=*}" && ! _bureau_env_internal_name "${1%%=*}"; then _bws_assign+=("$1"); fi
    shift
  done
  if [ "$#" = 0 ]; then
    echo "bureau_without_secrets: no command given; nothing was run (24, environment-blocked)" >&2
    if [ "$_bws_trace" = 1 ]; then set -x; fi
    exit 24
  fi
  _bureau_env_build default seven 1
  if [ "$_bws_trace" = 1 ]; then set -x; fi
  _bureau_report_command /usr/bin/env "${_BUREAU_ENV_ARGV[@]}" ${_bws_assign[@]+"${_bws_assign[@]}"} PYTHONDONTWRITEBYTECODE=1 "$@"
}

# _bureau_remote_git_hooks_mode — prints how Bureau's remote git commands treat
# hooks, from repo.remote_git_runs_hooks: "on" for the JSON value true (every
# configured hook runs, v3.1), "operator" for the string "operator" (only the
# hooks directory of the git common dir, which no commit can write), "off" for
# everything else: absent, null, false, any other value, no BUREAU_CONFIG, or a
# .bureau.json jq cannot read. Read on every call, like repo.untrusted_env;
# bureau-doctor.py reports the mode and warns on any other value.
_bureau_remote_git_hooks_mode() {
  local _brh_filter='if (.repo | type) == "object" then (.repo.remote_git_runs_hooks | if . == true then "on" elif . == "operator" then "operator" else "off" end) else "off" end' _brh_value=off
  if declare -F bureau_get >/dev/null 2>&1; then
    _brh_value=$(bureau_get "$_brh_filter" 2>/dev/null) || _brh_value=off
  elif [ -n "${BUREAU_CONFIG:-}" ]; then
    _brh_value=$(jq -r "$_brh_filter" "$BUREAU_CONFIG" 2>/dev/null) || _brh_value=off
  fi
  case "$_brh_value" in
    on|operator) printf '%s\n' "$_brh_value" ;;
    *) printf 'off\n' ;;
  esac
}

# _bureau_git_operator_hooks_dir [git's own options of the command] — prints the
# absolute path of hooks/ in the git common dir of the repository the command
# runs in (with its own -C and --git-dir), the main checkout's hooks directory
# also from a linked worktree; returns 1 when git names no common dir (outside
# a repository). Uses the _BUREAU_ENV_ARGV that _bureau_env_build set. git
# 2.31 and later answer --path-format=absolute; an older git prints the option
# back, and the common dir comes from the git dir's commondir file instead.
_bureau_git_operator_hooks_dir() {
  local _boh_common _boh_git _boh_rel
  _boh_common=$(/usr/bin/env "${_BUREAU_ENV_ARGV[@]}" git "$@" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || _boh_common=""
  case "$_boh_common" in
    /*) ;;
    *)
      _boh_git=$(/usr/bin/env "${_BUREAU_ENV_ARGV[@]}" git "$@" rev-parse --absolute-git-dir 2>/dev/null) || return 1
      case "$_boh_git" in /*) ;; *) return 1 ;; esac
      _boh_common="$_boh_git"
      if [ -f "$_boh_git/commondir" ]; then
        IFS= read -r _boh_rel < "$_boh_git/commondir" || [ -n "$_boh_rel" ] || return 1
        case "$_boh_rel" in /*) _boh_common="$_boh_rel" ;; *) _boh_common="$_boh_git/$_boh_rel" ;; esac
      fi ;;
  esac
  _boh_common=$(cd "$_boh_common" 2>/dev/null && pwd -P) || return 1
  printf '%s/hooks\n' "$_boh_common"
}

# The hook events git knows (hook-list.h of git 2.55, generated from githooks(5)).
_BUREAU_GIT_HOOK_EVENTS='applypatch-msg commit-msg fsmonitor-watchman p4-changelist p4-post-changelist p4-pre-submit p4-prepare-changelist post-applypatch post-checkout post-commit post-index-change post-merge post-receive post-rewrite post-update pre-applypatch pre-auto-gc pre-commit pre-merge-commit pre-push pre-rebase pre-receive prepare-commit-msg proc-receive push-to-checkout reference-transaction sendemail-validate update'

# _bureau_git_hooks_off [--operator <hooks dir>] [git's own options of the
# command] — sets the array _BUREAU_GIT_HOOKS_OFF to the options that run a git
# command without any hook (v3.2), and _BUREAU_GIT_HOOKS_ENV to the variables
# they need; uses the _BUREAU_ENV_ARGV that _bureau_env_build set for the
# command. With --operator, core.hooksPath names <hooks dir> instead of
# /dev/null and the event switches are left out (git 2.55 reads
# hook.<event>.enabled=false as "no hook for this event", the hooks
# directory's included); the per-name switches stay, so only the hooks in
# <hooks dir> run:
#   - -c core.hooksPath=/dev/null: no hook from a hooks directory;
#   - -c hook.<event>.enabled=false for every event git knows: no hook the
#     configuration defines (hook.<name>.command and hook.<name>.event, git 2.54
#     and later) for that event, from git 2.55 on;
#   - -c hook.<name>.enabled=false for every <name> with a hook.<name>.command
#     or hook.<name>.event that `git config` lists for the command (with its
#     own -C, -c and --git-dir): git 2.54 knows only this per-name switch, and
#     git 2.55 treats hook.<event>.enabled as per-name too when a hook named
#     like the event exists (hook.pre-push.command). The empty name counts
#     (`[hook ""]`, the keys hook..command and hook..event; switched off as
#     hook..enabled). A name with `=` in it cannot follow -c; it goes through
#     --config-env and the variable BUREAU_GIT_HOOK_OFF=false. The listing runs
#     without GIT_CONFIG: `git config` alone reads only the file that variable
#     names, while the remote command ignores it and reads the configuration
#     every git command reads.
# git before 2.54 runs no hook from the configuration and ignores the hook.*
# options.
_bureau_git_hooks_off() {
  local _bgo_event _bgo_keys _bgo_key _bgo_name _bgo_seen=$'\n' _bgo_dir=""
  if [ "${1:-}" = --operator ]; then _bgo_dir="$2"; shift 2; fi
  _BUREAU_GIT_HOOKS_OFF=(-c "core.hooksPath=${_bgo_dir:-/dev/null}")
  _BUREAU_GIT_HOOKS_ENV=()
  if [ -z "$_bgo_dir" ]; then
    for _bgo_event in $_BUREAU_GIT_HOOK_EVENTS; do
      _BUREAU_GIT_HOOKS_OFF+=(-c "hook.$_bgo_event.enabled=false")
    done
  fi
  # Key names only (a configuration key holds no newline); no process substitution, so the file
  # still parses in a bash that runs in POSIX mode.
  _bgo_keys=$(/usr/bin/env -u GIT_CONFIG "${_BUREAU_ENV_ARGV[@]}" git "$@" config --name-only -z --get-regexp '^hook\..*\.(command|event)$' 2>/dev/null | tr '\000' '\n') || true
  while IFS= read -r _bgo_key; do
    [ -n "$_bgo_key" ] || continue
    _bgo_name="${_bgo_key#hook.}"; _bgo_name="${_bgo_name%.*}"
    case "$_bgo_seen" in (*$'\n'"$_bgo_name"$'\n'*) continue ;; esac
    _bgo_seen="$_bgo_seen$_bgo_name"$'\n'
    case "$_bgo_name" in
      *=*) _BUREAU_GIT_HOOKS_OFF+=("--config-env=hook.$_bgo_name.enabled=BUREAU_GIT_HOOK_OFF")
           _BUREAU_GIT_HOOKS_ENV=(BUREAU_GIT_HOOK_OFF=false) ;;
      *) _BUREAU_GIT_HOOKS_OFF+=(-c "hook.$_bgo_name.enabled=false") ;;
    esac
  done <<< "$_bgo_keys"
  return 0
}

# _bureau_git_asks_recursion <subcommand> [its arguments] — 0 when the call
# asks git to recurse into submodules itself: `submodule`, or an argument that
# names --recurse-submodules (also --recurse-submodules-default) or
# --recursive. git accepts every unique prefix of a long option
# (--recurse-submodule=on-demand, --recurse-sub=yes, --recu), so any argument
# from --rec on that is a prefix of one of those names counts, with or
# without a value, except a value of no; --no-recurse-submodules is allowed.
# Every argument is checked, wherever it stands: after another option (whose
# value it may or may not be: git takes or leaves some values, accepts
# abbreviated and bundled options, and gains options with every release, so
# no table of them says reliably which word git reads as an option) and after
# a `--` (which may itself be an option's value). A remote, refspec, pattern
# or option value spelled like the option is refused with it: the safe
# direction, and no Bureau script passes one. (clone is refused before this
# check: see git().)
_bureau_git_asks_recursion() {
  local _bar_sub="$1" _bar_arg _bar_name _bar_long
  shift
  [ "$_bar_sub" = submodule ] && return 0
  for _bar_arg in "$@"; do
    case "$_bar_arg" in --rec*) ;; *) continue ;; esac
    _bar_name="${_bar_arg%%=*}"
    # a prefix of one of the names: removing it from the name changes the name
    for _bar_long in --recurse-submodules-default --recursive ""; do
      [ -n "$_bar_long" ] || continue 2
      [ "${_bar_long#"$_bar_name"}" = "$_bar_long" ] || break
    done
    if [ "$_bar_arg" = "$_bar_name=no" ]; then continue; fi
    return 0
  done
  return 1
}

git() {
  case $- in
    (*x*) set +x; local _bg_trace=1 ;;
    (*) local _bg_trace=0 ;;
  esac
  local _bg_arg _bg_sub="" _bg_skip=0 _bg_names=seven _bg_lead=0 _bg_mode _bg_dir _bg_unknown=""
  local -a _bg_hooks _bg_hooks_env _bg_operator
  _bg_hooks=(); _bg_hooks_env=(); _bg_operator=()
  # The subcommand is the first word after git's own options; -C, -c,
  # --git-dir, --work-tree, --namespace, --super-prefix, --config-env,
  # --attr-source and --shallow-file take the next word as their value (the
  # options of git.c's handle_options, git 2.55). Any other option git does
  # not list there is remembered: where the subcommand stands after it is a
  # guess, so the restricted modes refuse the call below.
  for _bg_arg in "$@"; do
    if [ "$_bg_skip" = 1 ]; then _bg_skip=0; _bg_lead=$((_bg_lead + 1)); continue; fi
    case "$_bg_arg" in
      -C|-c|--git-dir|--work-tree|--namespace|--super-prefix|--config-env|--attr-source|--shallow-file) _bg_skip=1 ;;
      -p|--paginate|-P|--no-pager|--no-replace-objects|--no-lazy-fetch|--no-optional-locks|--no-advice|--bare) ;;
      --literal-pathspecs|--no-literal-pathspecs|--glob-pathspecs|--noglob-pathspecs|--icase-pathspecs) ;;
      --exec-path|--exec-path=*|--html-path|--man-path|--info-path|-v|--version|-h|--help|--list-cmds=*) ;;
      --git-dir=*|--work-tree=*|--namespace=*|--super-prefix=*|--config-env=*|--attr-source=*|--shallow-file=*) ;;
      -*) _bg_unknown="${_bg_unknown:-$_bg_arg}" ;;
      *) _bg_sub="$_bg_arg"; break ;;
    esac
    _bg_lead=$((_bg_lead + 1))
  done
  case "$_bg_sub" in
    push|fetch|pull|ls-remote|clone|remote|submodule) _bg_names=dotenv ;;
  esac
  _bureau_env_build default "$_bg_names" 1
  _bg_mode=off
  if [ "$_bg_names" = dotenv ]; then _bg_mode=$(_bureau_remote_git_hooks_mode); fi
  if [ -n "$_bg_unknown" ] && [ "$(_bureau_remote_git_hooks_mode)" != on ]; then
    echo "bureau git: refused: unknown git option '$_bg_unknown' before the subcommand; Bureau cannot tell which subcommand runs, so it cannot apply its hook and submodule rules (repo.remote_git_runs_hooks is not true)" >&2
    if [ "$_bg_trace" = 1 ]; then set -x; fi
    return 128
  fi
  if [ "$_bg_names" = dotenv ] && [ "$_bg_mode" != on ]; then
    # With the hooks restricted ("off", "operator") Bureau's remote git never
    # recurses into submodules. A child git in a submodule reads that
    # submodule's own configuration: the hook names defined there (also from a
    # file it includes) are not among those listed below, git 2.54 has no event
    # switch and "operator" sets none, so such a hook would run with the GitHub
    # tokens; Bureau does not rely on git 2.55's event switches for hooks whose
    # names it cannot list. The recursion configuration can
    # ask for is switched off below; a call that asks for it in its own
    # arguments is refused (_bureau_git_asks_recursion): no Bureau script makes
    # one. clone is refused outright: the configuration of the repository it
    # creates (from a template, or what the clone brings along) can define
    # hooks whose names cannot be listed before the clone exists; no Bureau
    # script clones.
    if [ "$_bg_sub" = clone ]; then
      echo "bureau git: refused 'git clone': Bureau's remote git does not clone unless repo.remote_git_runs_hooks is true (hooks the new repository's configuration defines cannot be switched off beforehand)" >&2
      if [ "$_bg_trace" = 1 ]; then set -x; fi
      return 128
    fi
    if _bureau_git_asks_recursion "$_bg_sub" "${@:$((_bg_lead + 2))}"; then
      echo "bureau git: refused 'git $_bg_sub' with submodule recursion: Bureau's remote git does not recurse into submodules unless repo.remote_git_runs_hooks is true (a hook a submodule's configuration defines would see the GitHub tokens)" >&2
      if [ "$_bg_trace" = 1 ]; then set -x; fi
      return 128
    fi
    # "operator": the common dir's hooks/ only. A command outside a repository
    # has no common dir: hooks off.
    if [ "$_bg_mode" = operator ] \
       && _bg_dir=$(_bureau_git_operator_hooks_dir "${@:1:$_bg_lead}"); then
      _bg_operator=(--operator "$_bg_dir")
    fi
    # Placed AFTER the caller's own options of git, right before the
    # subcommand: for a key given twice the last command-line value wins, so
    # no caller -c, --config-env or -c include.path=<file> can turn a hook or
    # recursion back on. git passes them on to the git processes it starts
    # itself (a pull's fetch and merge).
    _bureau_git_hooks_off ${_bg_operator[@]+"${_bg_operator[@]}"} "${@:1:$_bg_lead}"
    _bg_hooks=("${_BUREAU_GIT_HOOKS_OFF[@]}")
    # No recursion that configuration asks for (push.recurseSubmodules,
    # fetch.recurseSubmodules, whose default on-demand fetches populated
    # submodules, submodule.recurse): a command-line -c wins over every
    # configuration file, include and GIT_CONFIG_COUNT/GIT_CONFIG_PARAMETERS
    # entry.
    _bg_hooks+=(-c push.recurseSubmodules=no -c fetch.recurseSubmodules=no -c submodule.recurse=false)
    _bg_hooks_env=(${_BUREAU_GIT_HOOKS_ENV[@]+"${_BUREAU_GIT_HOOKS_ENV[@]}"})
  fi
  if [ "$_bg_trace" = 1 ]; then set -x; fi
  _bureau_report_command /usr/bin/env "${_BUREAU_ENV_ARGV[@]}" ${_bg_hooks_env[@]+"${_bg_hooks_env[@]}"} \
    git "${@:1:$_bg_lead}" ${_bg_hooks[@]+"${_bg_hooks[@]}"} "${@:$((_bg_lead + 1))}"
}

# _bureau_drop_secrets — unsets the seven, their copies, BASH_ENV and ENV in the
# CURRENT shell. Call it only inside a subshell, ( … ) or $( … ): Bureau's own
# Linear and Telegram requests use it right before curl, so curl starts
# without them while a curl defined as a shell function (a test stub) still
# answers.
_bureau_drop_secrets() {
  _bureau_env_build default seven 1
  # Positional parameters survive removing the array and create no local
  # binding that could hide an exported carrier from unset (Bash 3.2).
  set -- "${_BUREAU_ENV_ARGV[@]}"
  while [ "$#" -ge 2 ]; do
    # env -u accepts literal non-identifiers (e.g. malformed HERDR_ names),
    # but Bash's unset/indirection interprets array subscripts. A shell-only
    # scrub cannot safely remove such a binding; stop before the curl call.
    case "$2" in
      (''|[0123456789]*|*[!abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_]*)
        echo 'bureau environment: cannot safely unset an environment name; request was not run (24, environment-blocked)' >&2
        exit 24 ;;
    esac
    # Unsetting a caller local in Bash 3.2 can expose an older global
    # binding. Remove that too; a readonly binding must stop the request.
    while :; do
      unset "$2" 2>/dev/null || exit 24
      [ "${!2+x}" = x ] || break
    done
    shift 2
  done
  return 0
}

gh() {
  case $- in
    (*x*) set +x; local _bgh_trace=1 ;;
    (*) local _bgh_trace=0 ;;
  esac
  _bureau_env_build default dotenv 1
  if [ "$_bgh_trace" = 1 ]; then set -x; fi
  _bureau_report_command /usr/bin/env "${_BUREAU_ENV_ARGV[@]}" gh "$@"
}

# _bureau_env_file_defines <file> <name> — 0 when bureau_load_env sets <name>
# from <file>. Runs the real reader in a subshell; prints nothing.
_bureau_env_file_defines() {
  [ -n "$1" ] && [ -f "$1" ] || return 1
  ( unset "$2"; bureau_load_env "$1" >/dev/null 2>&1 && [ -n "${!2:-}" ] )
}

bureau_exec_runtime() {
  case $- in
    (*x*) set +x; local _ber_trace=1 ;;
    (*) local _ber_trace=0 ;;
  esac
  local _ber_names="" _ber_name
  for _ber_name in LINEAR_API_KEY TELEGRAM_BOT_TOKEN TELEGRAM_ALERT_CHAT_ID; do
    [ -n "${!_ber_name:-}" ] || continue
    _bureau_env_file_defines "${BUREAU_ENV_FILE:-}" "$_ber_name" || continue
    _ber_names="$_ber_names $_ber_name"
  done
  _bureau_env_build default "$_ber_names" 1
  if [ "$_ber_trace" = 1 ]; then set -x; fi
  if [ -n "${_BUREAU_WRAPPER_REPORT_FD:-}" ] && [ "${_BUREAU_WRAPPER_COORDINATOR:-0}" != 1 ]; then exec 8>&-; fi
  exec /usr/bin/env "${_BUREAU_ENV_ARGV[@]}" PYTHONDONTWRITEBYTECODE=1 "$@"
}
