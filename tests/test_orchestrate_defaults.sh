#!/bin/bash
# Exercise actual concurrent batch lanes with absent and explicit configuration.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHONDONTWRITEBYTECODE=1 python3 - "$ROOT" <<'PY'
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


def invoke(command, env):
    child = subprocess.Popen(command, env=env, text=True, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, start_new_session=True)
    try:
        output, _ = child.communicate(timeout=10)
        return child.returncode, output
    finally:
        if child.returncode is None:
            try: os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError: pass
            child.wait(timeout=5)


def check_contention(run, env, orchestrate):
    other = run / 'other schedule.json'
    other.write_text(json.dumps(dict(serialChains=[], parallelSafe=['TST-' + str(n) for n in (5, 6)])))
    blocked = run / 'blocked.json'
    blocked.write_text(json.dumps(dict(serialChains=[], parallelSafe=[], blocked=['missing prediction'])))
    command = orchestrate + ['--execute', '--schedule', str(other)]
    held = set(run.glob('*.pid'))
    rc, output = invoke(command, env)
    assert rc == 21 and 'dispatch: another dispatcher, batch run or stage poller owns this common Git directory' in output, ('second batch', rc, output)
    assert set(run.glob('*.pid')) == held, 'second batch started a worker'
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
yes | head -n 1 >/dev/null
printf '%s %s\n' "${BUREAU_BATCH_LOCKED+set}" "$?" > "$file.env"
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
        with (run / 'output.log').open('w') as output:
            child = subprocess.Popen(command, env=dict(env, ORCHESTRATE_TEST_HOLD='1'), stdout=output,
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
