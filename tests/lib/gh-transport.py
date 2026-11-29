"""Opt-in offline GitHub transport with stored authentication and a bare-origin effect."""
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    root = Path(sys.argv[1]).resolve()
    settings = json.loads((root / 'control/gh-transport.json').read_text())
    args = sys.argv[2:]
    with (root / 'gh_calls.log').open('a') as out:
        out.write('gh\t' + '\t'.join(args) + '\n')
    config = Path(os.environ.get('GH_CONFIG_DIR') or Path(os.environ['HOME']) / '.config/gh')
    stored = config / 'hosts.yml'
    authenticated = (os.environ.get('GH_TOKEN') == settings['token'] or
                     (stored.exists() and stored.read_text() == settings['stored']))
    if not authenticated:
        print('fixture: no GitHub authentication', file=sys.stderr)
        return 4
    if args[:2] == ['auth', 'token']:
        print(settings['token']); return 0
    if args[:2] == ['repo', 'view']:
        print('test/repo'); return 0
    state_file = root / 'control/pr-state.json'
    pr = json.loads(state_file.read_text())
    if args[:2] == ['pr', 'list']:
        head = args[args.index('--head') + 1] if '--head' in args else pr['headRefName']
        state = args[args.index('--state') + 1].upper() if '--state' in args else 'OPEN'
        print(pr['number'] if head == pr['headRefName'] and pr['state'] == state else '')
        return 0
    real = (root / 'control/real-git').read_text()
    origin = root / '.fake-origin.git'
    # Service-side writes use the real binary and only this local bare origin.
    # They must not accidentally reenter the agent's Git command mediation.
    env = {k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL='file')
    def git(*parts):
        return subprocess.check_output([real, '--git-dir=' + str(origin), '-c', 'core.hooksPath=' + os.devnull,
                                        *parts], env=env, text=True, timeout=10).strip()
    pr['headRefOid'] = git('rev-parse', 'refs/heads/' + pr['headRefName'])
    if args[:2] == ['pr', 'view']:
        print(json.dumps(pr)); return 0
    if args[:2] != ['pr', 'merge'] or args[2] != str(pr['number']):
        raise AssertionError('unsupported fake transport command')
    if pr['state'] != 'OPEN': return 1
    if '--match-head-commit' in args and args[args.index('--match-head-commit') + 1] != pr['headRefOid']:
        return 1
    git('update-ref', 'refs/heads/' + pr['baseRefName'], pr['headRefOid'])
    pr.update(state='MERGED', mergeCommit={'oid':pr['headRefOid']})
    state_file.write_text(json.dumps(pr))
    with (root / 'control/accepted-merges.jsonl').open('a') as out:
        out.write(json.dumps(pr) + '\n')
    return 0


if __name__ == '__main__': sys.exit(main())
