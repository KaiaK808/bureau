#!/bin/bash
# Exercise actual concurrent batch lanes with absent and explicit configuration.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHONDONTWRITEBYTECODE=1 python3 - "$ROOT" <<'PY'
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(sys.argv[1]) / 'tests'))
from process_helpers import process_group_running, running_processes

scripts = Path(sys.argv[1]) / 'templates/scripts'


def invoke(command, env, *, cwd=None, pass_fds=()):
    child = subprocess.Popen(command, env=env, cwd=cwd or env['ORCHESTRATE_TEST_RUN'], pass_fds=pass_fds,
                             text=True, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, start_new_session=True)
    try:
        output, _ = child.communicate(timeout=10)
        return child.returncode, output
    finally:
        if child.returncode is None:
            try: os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError: pass
            child.wait(timeout=5)


def check_startup(run, env, command):
    chain = command[:2] + ['--execute', '--chain', 'FIX-' + str(2)]
    for option in ('--schedule', '--chain', '--max-concurrent'):
        rc, output = invoke(command + [option], env)
        assert rc == 2 and option in output, ('missing operand', option, rc, output)
        for boundary in ('--dry-run', '--no-merge'):
            rc, output = invoke(chain + [option, boundary], env)
            assert rc == 2 and f'{option} requires a value' in output, ('option as operand', option, boundary, rc, output)
            assert not list(run.glob('*.pid')), ('worker started after missing operand', option, boundary)

    other = run.parent / 'other repo'
    subprocess.run(['git', 'init', '-q', str(other)], env=env, check=True, timeout=10)
    rc, output = invoke(command, env, cwd=other)
    assert rc == 24 and str(run) in output and str(other) in output, ('repository mismatch', rc, output)
    for repo in (run, other):
        assert not (repo / '.git/bureau/dispatch.lock').exists(), ('opened lock before root check', repo)
        assert not list(repo.glob('*.pid')), ('worker started in mismatched repository', repo)

    for name in ('bureau-env.sh', 'bureau-config.sh', 'bureau-dispatch.py', 'bureau-runtime.py'):
        helper = run / 'scripts' / name
        saved = helper.rename(helper.with_suffix('.hidden'))
        try:
            rc, output = invoke(command, env)
            expected = 2 if name == 'bureau-dispatch.py' else 24
            assert rc == expected and name in output, ('missing helper', name, rc, output)
            assert not list(run.glob('*.pid')), ('worker started without', name)
        finally:
            saved.rename(helper)

    library = run / 'scripts/bureau-env.sh'
    original = library.read_text()
    try:
        for status in (17, 0):
            library.write_text(original + f'\nbureau_exec_runtime() {{ return {status}; }}\n')
            rc, output = invoke(command, env)
            assert rc == 24 and f'hand-off returned unexpectedly (status {status})' in output, ('hand-off', rc, output)
            assert not list(run.glob('*.pid')), 'worker started after failed hand-off'
    finally:
        library.write_text(original)
    print('PASS missing operands, mismatched repositories, missing helpers and returning hand-offs refused')

    lock = run / '.git/bureau/dispatch.lock'
    lock.parent.mkdir(exist_ok=True)
    with lock.open('a') as owner:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Acquire a genuine proof in the other repository, then switch to this one.
        dispatch = [sys.executable, '-I', '-B', str(scripts / 'bureau-dispatch.py'), 'batch', '--']
        switch = ['/bin/bash', '-c', 'cd "$1" && shift && exec "$@"', 'switch', str(run)]
        rc, output = invoke(dispatch + switch + chain, env, cwd=other)
        assert rc == 21 and 'owns this common Git directory' in output, ('cross-repository proof', rc, output)
        assert not list(run.glob('*.pid')), 'worker started with a lock from another repository'
    print('PASS batch proof from another repository refused')

    check_shared_holders(run, env, chain, lock)
    for redirect in ('0<&-', '1>&-'):
        markers = run / ('closed-' + redirect[0])
        markers.mkdir()
        close = ['/bin/bash', '-c', 'exec ' + redirect + '\nexec "$@"', 'close']
        rc, output = invoke(close + chain, dict(env, ORCHESTRATE_TEST_RUN=str(markers)), cwd=run)
        assert rc == 0 and (markers / (chain[-1] + '.pid')).exists(), ('closed standard descriptor', redirect, rc, output)
    print('PASS batch lanes started with stdin or stdout closed')


def forged_proof(run, env, fd, lock):
    return dict(env, BUREAU_BATCH_LOCKED='1', BUREAU_BATCH_LOCK_FD=str(fd), BUREAU_BATCH_LOCK_PATH=str(lock),
                BUREAU_BATCH_LOCK_REPO=str(run), BUREAU_BATCH_LOCK_CWD=str(run))


def check_shared_holders(run, env, chain, lock):
    for two_holders in (False, True):
        with lock.open('a') as poller:
            fcntl.flock(poller, fcntl.LOCK_SH | fcntl.LOCK_NB)
            fd = poller.fileno()
            # Even a matching file offset must not turn a shared holder into a batch.
            os.lseek(fd, 1, os.SEEK_END)
            with lock.open('a') as peer:
                if two_holders:
                    fcntl.flock(peer, fcntl.LOCK_SH | fcntl.LOCK_NB)
                rc, output = invoke(chain, forged_proof(run, env, fd, lock), pass_fds=(fd,))
                assert rc == 21 and 'owns this common Git directory' in output, ('shared proof', two_holders, rc, output)
                assert not list(run.glob('*.pid')), 'worker started with a shared lock'
            # After the peer leaves the inherited holder must still exclude a writer.
            with lock.open('a') as probe:
                try:
                    fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    pass
                else:
                    raise AssertionError(('lost shared lock', two_holders))
                fcntl.flock(probe, fcntl.LOCK_SH | fcntl.LOCK_NB)
    print('PASS shared descriptors refused and poller locks retained')


def check_contention(run, env, orchestrate):
    other = run / 'other schedule.json'
    other.write_text(json.dumps(dict(serialChains=[], parallelSafe=['TST-' + str(n) for n in (5, 6)])))
    blocked = run / 'blocked.json'
    blocked.write_text(json.dumps(dict(serialChains=[], parallelSafe=[], blocked=['missing prediction'])))
    command = orchestrate + ['--execute', '--schedule', str(other)]
    held = set(run.glob('*.pid'))
    link = run / 'bin with spaces/orchestrate.sh'
    link.parent.mkdir()
    link.symlink_to('../scripts/orchestrate.sh')
    marker = dict(env, BUREAU_BATCH_LOCKED='1')
    lock = run / '.git/bureau/dispatch.lock'
    with other.open() as unrelated, lock.open('a') as separate:
        os.lseek(unrelated.fileno(), 1, os.SEEK_END)
        for label, script, environ, fds in (
            ('second batch', command[1], env, ()),
            ('file symlink', str(link), env, ()),
            ('preset marker', command[1], marker, ()),
            ('unrelated descriptor', command[1], marker, (unrelated.fileno(),)),
            ('separate lock descriptor', command[1], marker, (separate.fileno(),)),
        ):
            if fds:
                environ = forged_proof(run, env, fds[0], lock)
            rc, output = invoke([command[0], script, *command[2:]], environ, pass_fds=fds)
            assert rc == 21 and 'dispatch: another dispatcher, batch run or stage poller owns this common Git directory' in output, (label, rc, output)
            assert set(run.glob('*.pid')) == held, (label, 'started a worker')
    rc, output = invoke(command + ['--dry-run'], env)
    assert rc == 0 and 'cap 2' in output and 'DRY-RUN' in output, ('dry run while locked', rc, output)
    invalid = invoke(orchestrate + ['--execute', '--schedule', str(blocked)], env)
    zero = invoke(command + ['--max-concurrent', '0'], env)
    assert (invalid[0], zero[0]) == (25, 2), ('validation before lock', invalid, zero)
    assert set(run.glob('*.pid')) == held, 'preview or invalid input started a worker'
    serial = run / 'serial'
    serial.mkdir()
    rc, output = invoke(orchestrate + ['--chain', 'TST-' + str(7)], dict(env, ORCHESTRATE_TEST_RUN=str(serial)))
    assert rc == 0 and len(list(serial.glob('*.pid'))) == 1, ('serial run while locked', rc, output)
    pids = {int(file.read_text()) for file in held}
    assert running_processes(pids) == pids, 'batch lost a held worker'


with tempfile.TemporaryDirectory(prefix='bureau-1749-orchestrate-') as directory:
    root = Path(directory).resolve()
    stub = root / 'shepherd.sh'
    stub.write_text(r'''#!/bin/bash
set -o pipefail
file="$ORCHESTRATE_TEST_RUN/${!#}"
bash -c 'kill -s PIPE "$$"; exit 0'
printf '%s %s\n' "${BUREAU_BATCH_LOCKED+set}${BUREAU_BATCH_LOCK_FD+set}${BUREAU_BATCH_LOCK_PATH+set}${BUREAU_BATCH_LOCK_REPO+set}${BUREAU_BATCH_LOCK_CWD+set}" "$?" > "$file.env"
echo "$$" > "$file.pid"
while [ "$ORCHESTRATE_TEST_HOLD" = 1 ] && [ ! -f "$ORCHESTRATE_TEST_RUN/release" ]; do
    [ "$SECONDS" -lt 90 ] || exit 124
    sleep .05
done
''')
    schedule = root / 'schedule.json'
    schedule.write_text(json.dumps(dict(serialChains=[], parallelSafe=['TST-1', 'TST-2', 'TST-3', 'TST-4'])))
    for label, agents, expected in [('absent', {}, 3), ('configured', {'parallel_lanes': 2}, 2), ('outside', {}, 0)]:
        run = root / label
        shutil.copytree(scripts, run / 'scripts')
        config = run / '.bureau.json'
        config.write_text(json.dumps(dict(agents=agents)))
        env = {k: v for k, v in os.environ.items() if not k.startswith('BUREAU_')}
        env.update(BUREAU_CONFIG=str(config), SHEPHERD_BIN=str(stub), TMPDIR=str(root),
                   ORCHESTRATE_TEST_RUN=str(run), ORCHESTRATE_TEST_HOLD='0', GIT_CEILING_DIRECTORIES=str(root))
        orchestrate = ['/bin/bash', str(run / 'scripts/orchestrate.sh')]
        command = orchestrate + ['--execute', '--schedule', str(schedule)]
        if label == 'outside':
            rc, output = invoke(command, env)
            assert rc == 24, ('outside Git', rc, output)
            rc, output = invoke(command + ['--dry-run'], env)
            assert rc == 0 and 'DRY-RUN' in output, ('outside Git dry run', rc, output)
            assert not list(run.glob('*.pid')), 'worker launched outside Git'
            print('PASS outside Git refused execution and allowed preview')
            continue
        subprocess.run(['git', 'init', '-q', str(run)], env=env, check=True, timeout=10)
        if label == 'configured':
            check_startup(run, env, command)
        with (run / 'output.log').open('w') as output:
            child = subprocess.Popen(command, cwd=run, env=dict(env, ORCHESTRATE_TEST_HOLD='1'), stdout=output,
                                     stderr=subprocess.STDOUT, start_new_session=True)
            try:
                deadline = time.monotonic() + 15
                while len(list(run.glob('*.pid'))) < expected and time.monotonic() < deadline:
                    assert child.poll() is None, (run / 'output.log').read_text()
                    time.sleep(.05)
                # Workers stay held while the real scheduler attempts the next lane.
                time.sleep(3)
                pids = [int(file.read_text()) for file in run.glob('*.pid')]
                assert len(pids) == expected, (label, expected, pids, (run / 'output.log').read_text())
                assert running_processes(pids) == set(pids), 'held worker exited'
                if label == 'configured':
                    check_contention(run, env, orchestrate)
            finally:
                (run / 'release').touch()
                try:
                    child.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid, signal.SIGTERM)
                    try:
                        child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        os.killpg(child.pid, signal.SIGKILL)
                        child.wait(timeout=5)
        assert child.returncode == 0, (run / 'output.log').read_text()
        assert len(list(run.glob('*.pid'))) == 4, 'all four tickets must complete'
        pids = [child.pid] + [int(file.read_text()) for file in run.glob('*.pid')]
        assert not running_processes(pids), 'owned test process survived'
        assert not process_group_running(child.pid), 'owned test process group survived: ' + str(child.pid)
        for file in run.glob('*.pid'):
            marker, pipe = file.with_suffix('.env').read_text().rstrip().split(' ')
            assert not marker, ('lane inherited BUREAU_BATCH_LOCKED', marker)
            assert pipe == '141', ('lane pipe exit', pipe)
        print('PASS actual orchestrate lanes: ' + label + ' = ' + str(expected) + '; all processes joined')
PY
