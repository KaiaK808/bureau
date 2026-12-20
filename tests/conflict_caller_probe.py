"""Bounded production caller branches with fake Git and transaction transport."""
import os
from pathlib import Path
import subprocess


def shell_function(source, name):
    start = source.index(name + '() {\n')
    end = source.index('\n}\n', start) + len('\n}\n')
    return source[start:end]


def probe(scripts, caller, directory, transaction_rc):
    scripts, directory = Path(scripts), Path(directory)
    source = (scripts / (caller + '-pipeline.sh')).read_text()
    helper = shell_function((scripts / 'bureau-config.sh').read_text(), 'merge_origin_main_or_abort')
    if caller == 'merge':
        branch = shell_function(source, 'refresh_owned_merge_base')
        branch += '\nrefresh_owned_merge_base "base_current: base: PR is stale"\n'
    elif caller == 'rebase':
        # Include the real executor invocation, failure reporting and conflict arm.
        start = source.index('\nREBASE_RC=0\n')
        end = source.index('\nesac\n', start) + len('\nesac\n')
        branch = source[start:end]
    else:
        start = source.index('\nMERGE_RC=0\n')
        end = source.index('\n[ "$MERGE_RC" = 0 ] || exit "$MERGE_RC"\n', start)
        end += len('\n[ "$MERGE_RC" = 0 ] || exit "$MERGE_RC"\n')
        branch = source[start:end]
    shell = r'''set -euo pipefail
ISSUE=fixture
BRANCH=fixture-branch
PR_NUMBER=1
DRY_RUN=false
BUREAU_DISPATCH_LANE=1
BUREAU_HELD_BY_SHEPHERD=1
REMOTE_HEAD=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
BASE_HEAD=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
REVIEW_BASE=$BASE_HEAD
REBASE_BASE=$BASE_HEAD
_BUREAU_SCRIPTS_DIR=$SCRIPTS
BUREAU_CONFIG=$PWD/configuration.json
bureau_untrusted_env() { :; }
bureau_ticket_checkpoint() { :; }
bureau_publication_prepare() { :; }
bureau_conflict_failure_signal() { :; }
bureau_number() { printf '%s\n' "$2"; }
bureau_wrapper_coordinator() { "$@"; }
bureau_exec_runtime() { printf 'transaction\n' >> "$EVENTS"; return "$TRANSACTION_RC"; }
post_comment() { printf 'comment:%s\n' "$2" >> "$EVENTS"; }
mark_needs_human() { printf 'hold:%s:%s\n' "$2" "$3" >> "$EVENTS"; }
_throttle_should_suppress() { return 1; }
_throttle_record() { :; }
gh() {
  printf '{"state":"OPEN","headRefName":"%s","headRefOid":"%s","baseRefName":"main"}\n' "$BRANCH" "$REMOTE_HEAD"
}
git() {
  case "$1 $2" in
    'check-ref-format refs/heads/main'|'fetch origin'|'cat-file -e'|'status --porcelain') return 0 ;;
    'merge-base --is-ancestor') [ "$3" = "$REMOTE_HEAD" ] && [ "$4" = HEAD ]; return $? ;;
    'rev-parse refs/remotes/origin/fixture-branch'|'rev-parse HEAD') printf '%s\n' "$REMOTE_HEAD" ;;
    'rev-parse refs/remotes/origin/main^{commit}') printf '%s\n' "$BASE_HEAD" ;;
    *) printf 'unexpected-git:%s\n' "$*" >> "$EVENTS"; return 99 ;;
  esac
}
'''
    events = directory / 'events'
    events.unlink(missing_ok=True)
    result = subprocess.run(['/bin/bash', '-c', shell + helper + '\n' + branch + '\nexit 99\n'],
        cwd=directory, env={'PATH': os.environ['PATH'], 'TMPDIR': str(directory),
                            'SCRIPTS': str(scripts), 'EVENTS': str(events),
                            'TRANSACTION_RC': str(transaction_rc)},
        capture_output=True, text=True, timeout=5)
    return result, events.read_text().splitlines() if events.exists() else []
