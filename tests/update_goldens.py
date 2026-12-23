"""Refresh selected current prompt fixtures using the same offline captures as their tests."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import time

from process_helpers import process_group_running, scaled_seconds


ROOT = Path(__file__).resolve().parents[1]
IMPECCABLE = 'tests/fixtures/impeccable/disabled-prompts.json'
SEMGREP = 'tests/fixtures/semgrep-disabled-review.json'
TRIVY = 'tests/fixtures/trivy-disabled-qa.json'
BRIEF = 'tests/fixtures/qa-changed-tests/disabled-brief.md'
ADR = 'tests/fixtures/review-adr-normalization.txt'
LESSONS = 'tests/fixtures/absent-lessons.json'


@contextmanager
def fixture(case):
    try:
        case.setUp()
        yield case
    finally:
        if not case.doCleanups():
            raise RuntimeError('fixture cleanup failed')


def impeccable():
    from impeccable_test import StageTests
    with fixture(StageTests()) as case:
        prompts = {}
        for stage in ('ux', 'implement', 'review'):
            result = case.run_stage(stage, False)
            case.assertEqual(result['calls'], [])
            prompts[stage] = case.disabled_prompts(result)
        return prompts


def semgrep():
    from semgrep_pipeline_test import ReviewPipelineTests
    # This method name selects the scanner-free setup used by the comparison.
    with fixture(ReviewPipelineTests('test_off_prompts_comment_verdict_and_reuse_identity_match_golden')) as case:
        return case.off_snapshot()


def trivy():
    from trivy_pipeline_test import QATests
    case = QATests()
    return {'normal': case.disabled_snapshot('off'), 'no-harness': case.disabled_snapshot('no-harness-off')}


def brief():
    from qa_changed_tests_test import ChangedTests
    with fixture(ChangedTests()) as case:
        return case.disabled_brief()


def adr():
    from review_adr_test import PipelineTests
    with fixture(PipelineTests()) as case:
        case.config['agents']['review_adr_context'] = False
        prompt = case.review()['verdict'].decode('utf-8')
    # Only these two additions to the released merger are normalized in the ADR test.
    # Keep both boundaries explicit so a new exception needs review.
    rules = prompt.partition('\nVerdict rules:\n')[2]
    questions = re.search(r'^- BLOCK: .*\n([^\n]+\n[^\n]+\n)\nDefer MINOR ', rules, re.M)
    checks = re.search(r'^Report bugs .*\n([^\n]+\n)Each fixes_needed ', rules, re.M)
    if not questions or not checks:
        raise ValueError('review merger normalization boundaries changed')
    return questions[1] + checks[1]


def lessons():
    from bounded_lessons_test import LessonsTests
    with fixture(LessonsTests()) as case:
        return case.absent_prompts()


# Exact repository-relative paths only. Never discover outputs by walking fixtures.
GENERATORS = {IMPECCABLE: impeccable, SEMGREP: semgrep, TRIVY: trivy,
              BRIEF: brief, ADR: adr, LESSONS: lessons}


def serialize(name, value):
    if name.endswith('.json'):
        return json.dumps(value, indent=2, sort_keys=name == SEMGREP) + '\n'
    return value


def is_prompt(name, path):
    return (name in (BRIEF, ADR, LESSONS)
            or name == SEMGREP and len(path) == 2 and path[0] == 'prompts'
            or name == TRIVY and path in (('normal', 'prompt'), ('no-harness', 'prompt'))
            or name == IMPECCABLE and len(path) == 3 and path[-1] == 'prompt')


def prompt_update(name, captured):
    """Keep the original layout and replace only existing prompt strings."""
    if name not in (SEMGREP, TRIVY, IMPECCABLE):
        return serialize(name, captured).encode('utf-8')
    raw = destination(name).read_bytes()
    original = json.loads(raw)

    def merge(old, new, path=()):
        if isinstance(old, dict) and isinstance(new, dict):
            changed = old.keys() ^ new.keys()
            if changed:
                raise ValueError(f'{name}: changed fields at {path}: {sorted(changed)}')
            return {key: merge(old[key], new[key], (*path, key)) for key in old}
        if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
            return [merge(a, b, (*path, i)) for i, (a, b) in enumerate(zip(old, new))]
        if is_prompt(name, path) and isinstance(old, str) and isinstance(new, str):
            return new
        if old != new or type(old) is not type(new):
            raise ValueError(f'{name}: frozen field {path} changed, review it by hand')
        return old

    updated = merge(original, captured)
    # Re-encoding must preserve every byte outside the selected string values.
    if serialize(name, original).encode('utf-8') != raw:
        raise ValueError(f'{name}: noncanonical baseline, review frozen fields before updating')
    return serialize(name, updated).encode('utf-8')


def destination(name):
    path = ROOT / name
    if name not in GENERATORS or path.resolve() != path or path.is_symlink():
        raise ValueError(f'not an allowlisted golden: {name}')
    return path


def targets(args):
    if 'CI' in os.environ or 'GITHUB_ACTIONS' in os.environ:
        raise ValueError('refusing to update goldens under CI or GITHUB_ACTIONS')
    if os.environ.get('BUREAU_UPDATE_GOLDENS') != '1':
        raise ValueError('set BUREAU_UPDATE_GOLDENS=1 to update goldens')
    names = list(dict.fromkeys(args or GENERATORS))
    for name in names:
        destination(name)
    return names


def write_golden(name, data):
    path = destination(name)
    # hollow-ok: Missing text outputs are created below. Only byte-identical files skip replacement.
    if path.is_file() and path.read_bytes() == data:
        print('unchanged', name)
        return
    # Pin both operations to the same directory, even if a parent is exchanged
    # between validation and the syscall. Replace the entry to preserve hard links.
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        def validate_parent():
            if not os.path.samestat(destination(name).parent.stat(), os.fstat(directory)):
                raise ValueError(f'golden directory changed: {name}')

        staged = '.golden-' + secrets.token_hex(12)
        validate_parent()
        fd = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644, dir_fd=directory)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(data)
            validate_parent()
            os.replace(staged, path.name, src_dir_fd=directory, dst_dir_fd=directory)
        except BaseException:
            os.unlink(staged, dir_fd=directory)
            raise
    finally:
        os.close(directory)
    print('updated', name)


def capture_directory(checkout, parent=None):
    parent = Path(parent or tempfile.gettempdir()).resolve()
    if parent.is_relative_to(checkout.resolve()):
        parent = Path('/tmp').resolve()
        if parent.is_relative_to(checkout.resolve()):
            raise ValueError('capture needs a temporary directory outside the checkout')
    return tempfile.TemporaryDirectory(prefix='bureau-golden-', dir=parent)


def capture_environment(scratch):
    env = {k: os.environ[k] for k in ('PATH', 'HOME', 'LANG', 'BUREAU_TEST_WAIT_SCALE') if k in os.environ}
    return dict(env, TMPDIR=scratch, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1',
                GIT_ALLOW_PROTOCOL='file', PYTHONDONTWRITEBYTECODE='1')


def worker(name):
    # Unwind the fixture handlers that own nested stage process groups.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    json.dump(GENERATORS[name](), sys.stdout)


def group_gone(group):
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


def stop_capture(process):
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            process.wait()
            return
        except PermissionError:
            # macOS reports EPERM for a group that holds only zombies; the last one can be reaped while we look.
            if process_group_running(process.pid) and not group_gone(process.pid):
                raise
            process.wait()
            return
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            if process.poll() is not None and not process_group_running(process.pid):
                return
            time.sleep(.02)
    raise RuntimeError(f'capture process group {process.pid} did not exit')


def capture_one(directory, name, parent=None):
    # Import the selected checkout's harness only after clearing stage inputs.
    command = ('import sys; sys.path.insert(0, "tests"); import update_goldens as g; '
               'g.worker(sys.argv[1])')
    # Direct callers can exceed the runner's maximum wait scale of three.
    timeout = 240
    if name == ADR and scaled_seconds(60) >= timeout:
        timeout = scaled_seconds(timeout)
    with capture_directory(directory, parent) as scratch, tempfile.TemporaryFile(dir=scratch) as output:
        # A surviving descendant can hold a pipe open after a failed worker exits.
        with subprocess.Popen([sys.executable, '-B', '-c', command, name], cwd=directory,
                              env=capture_environment(scratch), stdout=output, start_new_session=True) as process:
            try:
                process.communicate(timeout=timeout)
            finally:
                # End the whole group after a clean exit too, before the scratch root is removed.
                stop_capture(process)
            if process.returncode:
                raise subprocess.CalledProcessError(process.returncode, process.args)
            output.seek(0)
            return json.load(output)


def main(args):
    names = targets(args)
    outputs = {}
    for name in names:
        print('capturing', name, flush=True)
        outputs[name] = prompt_update(name, capture_one(ROOT, name))
    for name, data in outputs.items():
        write_golden(name, data)


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except (OSError, ValueError) as error:
        sys.exit(str(error))
