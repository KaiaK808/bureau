"""Local full-suite barrier, bounded serial file reruns and file-level flake ledger."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_test_files import expected_seconds, read_weights, runner_os, timeout_override

ROOT = Path(__file__).resolve().parents[1]
OBJECT_ID = re.compile(r'[0-9a-fA-F]{40}')
RUN_KEY = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]*')
TEST_NAME = re.compile(r'test_[A-Za-z0-9_.-]+\.sh')
RECOVERY = 'failed_in_parallel_passed_serially'
MAX_RERUNS = 5
MAX_SUBMODULE_DEPTH = 32
DIRTY = 'HEAD changed or worktree is dirty'
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
CANCEL_SIGNALS = {signal.SIGINT, signal.SIGTERM, signal.SIGHUP}


def atomic_json(path, value, *, before_replace=None):
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as output:
            name = output.name
            json.dump(value, output, indent=2, allow_nan=False)
            output.write('\n')
            output.flush()
            os.fsync(output.fileno())
        if before_replace is not None:
            before_replace()
        os.replace(name, path)
        name = None  # The replace is the commit; do no fallible cleanup after it.
    finally:
        if name and os.path.exists(name):
            os.unlink(name)


def utc(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def read_proposal(path):
    proposal = json.loads(path.read_text())
    if (not isinstance(proposal, dict) or not isinstance(proposal.get('id'), str)
            or re.fullmatch(r'[a-f0-9]{32}', proposal['id']) is None
            or proposal['id'] != path.stem or not isinstance(proposal.get('file'), str)
            or proposal.get('status') not in ('open', 'resolved')
            or any(not isinstance(proposal.get(key), list) or not proposal[key]
                   or not all(isinstance(value, str) for value in proposal[key])
                   for key in ('shas', 'run_tags'))
            or (proposal['status'] == 'open' and 'resolved_at' in proposal)):
        raise ValueError(f'malformed proposal: {path.name}')
    try:
        datetime.fromisoformat(proposal['created_at']).timestamp()
        if proposal['status'] == 'resolved':
            datetime.fromisoformat(proposal['resolved_at']).timestamp()
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise ValueError(f'malformed proposal timestamp: {path.name}') from error
    return proposal


def ledger(state, result=None, *, resolve=None, now=None):
    """Serialize append/replay/reconciliation and explicit proposal resolution."""
    now = time.time() if now is None else now
    state.mkdir(parents=True, exist_ok=True)
    with (state / 'flakes.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = state / 'flakes.jsonl'
        data = path.read_bytes() if path.exists() else b''
        if data and not data.endswith(b'\n'):
            raise ValueError('malformed flake ledger: missing trailing newline')
        rows = [json.loads(line) for line in data.decode().splitlines()]
        for row in rows:
            if (row['identity_scope'] != 'file' or row['test_name'] != row['file']
                    or not all(isinstance(row[k], str) for k in ('file', 'sha', 'run_tag'))):
                raise ValueError('malformed flake ledger')
            datetime.fromisoformat(row['timestamp']).timestamp()
        proposals_dir = state / 'proposals'
        proposals = [read_proposal(p) for p in proposals_dir.glob('*.json')]
        proposals_dir.mkdir(exist_ok=True)
        if resolve is not None:
            proposal = next((p for p in proposals if p['id'] == resolve), None)
            if proposal is None:
                raise ValueError('unknown proposal')
            if proposal['status'] == 'open':
                proposal.update(status='resolved', resolved_at=utc(now))
                atomic_json(proposals_dir / (resolve + '.json'), proposal)
            return []
        ids = []
        for name in result['recovered']:
            if not any((r['file'], r['sha'], r['run_tag']) == (name, result['sha'], result['tag']) for r in rows):
                row = dict(file=name, test_name=name, identity_scope='file', sha=result['sha'],
                           timestamp=utc(now), run_tag=result['tag'])
                with path.open('a') as output:
                    output.write(json.dumps(row) + '\n')
                    output.flush()
                    os.fsync(output.fileno())
                rows.append(row)
            previous = [p for p in proposals if p['file'] == name]
            opened = next((p for p in previous if p['status'] == 'open'), None)
            if opened:
                ids.append(opened['id'])
                continue
            resolved = max((datetime.fromisoformat(p['resolved_at']).timestamp() for p in previous), default=-math.inf)
            earliest = {}
            for row in rows:
                stamp = datetime.fromisoformat(row['timestamp']).timestamp()
                if row['file'] == name and resolved < stamp <= now:
                    earliest[row['sha']] = min(stamp, earliest.get(row['sha'], stamp))
            shas = sorted(sha for sha, stamp in earliest.items() if now - 604800 <= stamp)
            if len(shas) >= 3:
                proposal = dict(id=uuid.uuid4().hex, status='open', file=name, shas=shas,
                                run_tags=sorted({r['run_tag'] for r in rows if r['file'] == name
                                    and r['sha'] in shas and resolved < datetime.fromisoformat(r['timestamp']).timestamp() <= now}),
                                created_at=utc(now))
                atomic_json(proposals_dir / (proposal['id'] + '.json'), proposal)
                proposals.append(proposal)
                ids.append(proposal['id'])
        return ids


def check_git_environment():
    for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY',
                'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_COMMON_DIR', 'GIT_NAMESPACE',
                'GIT_IMPLICIT_WORK_TREE', 'GIT_SHALLOW_FILE'):
        if key in os.environ:
            raise ValueError(f'{key} must be unset')


def git_result(*args, root=ROOT):
    # Bypass stale change notifications without stripping caches from the index.
    return subprocess.run(['git', '-C', str(root.resolve()), '--no-replace-objects', '--no-optional-locks',
                           '-c', 'core.fsmonitor=false', '-c', 'core.untrackedCache=false', *args],
                          env={**os.environ, 'GIT_NO_LAZY_FETCH': '1', 'LC_ALL': 'C'},
                          capture_output=True, timeout=15)


def git(*args, root=ROOT):
    result = git_result(*args, root=root)
    result.check_returncode()
    return os.fsdecode(result.stdout).removesuffix('\n')


def tracked_tests(sha):
    paths = git('ls-tree', '-r', '--name-only', '-z', sha, '--', 'tests').split('\0')
    return sorted(p.removeprefix('tests/') for p in paths if re.fullmatch(r'tests/test_[^/]*\.sh', p))


class Submodules:
    """Gitlink paths relative to the main checkout at one integrity checkpoint."""
    def __init__(self):
        self.initialized = set()
        self.uninitialized = set()
        self.listings = {}


def directory_names(directory, listings, *, refresh=False):
    """Cache exact names by the identity of the pinned directory for this checkpoint."""
    info = os.fstat(directory)
    key = info.st_dev, info.st_ino
    if refresh or key not in listings:
        listings[key] = {os.fsencode(name) for name in os.listdir(directory)}
    return listings[key]


def check_entry(root, name, mode, oid, algorithm, listings=None):
    """Compare raw Git blobs and return the on-disk mode for gitlinks."""
    if listings is None:
        listings = {}
    *parents, leaf = name.split('/')
    directory = os.open(root, DIRECTORY_FLAGS)
    try:
        # Pin every ancestor so a symlink cannot redirect a later read.
        for part in parents:
            names = directory_names(directory, listings)
            child = os.open(part, DIRECTORY_FLAGS, dir_fd=directory)
            os.close(directory)
            directory = child
            if os.fsencode(part) not in names:
                raise ValueError(DIRTY)
        # A missing gitlink can be absent, but a differently spelled lookup must fail.
        names = directory_names(directory, listings)
        info = os.lstat(leaf, dir_fd=directory)
        if os.fsencode(leaf) not in names:
            raise ValueError(DIRTY)
        if mode == '160000':
            return info.st_mode
        if stat.S_ISLNK(info.st_mode):
            if mode != '120000':
                raise ValueError(DIRTY)
            target = os.readlink(os.fsencode(leaf), dir_fd=directory)
            after = os.lstat(leaf, dir_fd=directory)
            if not stat.S_ISLNK(after.st_mode) or not os.path.samestat(info, after):
                raise ValueError(DIRTY)
            digest = hashlib.new(algorithm, f'blob {len(target)}\0'.encode())
            digest.update(target)
        else:
            if not stat.S_ISREG(info.st_mode) or mode not in ('100644', '100755'):
                raise ValueError(DIRTY)
            if bool(info.st_mode & stat.S_IXUSR) != (mode == '100755'):
                raise ValueError(DIRTY)
            fd = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            try:
                opened = os.fstat(fd)
                if (not stat.S_ISREG(opened.st_mode) or not os.path.samestat(info, opened)
                        or opened.st_size != info.st_size
                        or (opened.st_mode ^ info.st_mode) & stat.S_IXUSR):
                    raise ValueError(DIRTY)
                remaining = opened.st_size
                digest = hashlib.new(algorithm, f'blob {remaining}\0'.encode())
                while remaining:
                    chunk = os.read(fd, min(remaining, 1024 * 1024))
                    if not chunk:
                        raise ValueError(DIRTY)
                    digest.update(chunk)
                    remaining -= len(chunk)
                if os.read(fd, 1):
                    raise ValueError(DIRTY)
            finally:
                os.close(fd)
        if digest.hexdigest() != oid:
            raise ValueError(DIRTY)
    except OSError as error:
        if mode == '160000' and isinstance(error, FileNotFoundError):
            return None
        raise ValueError(DIRTY) from error
    finally:
        os.close(directory)


def check_tree(root, head, algorithm, relative, depth, submodules):
    """Return only the status entries caused by absent uninitialized submodules."""
    allowed = set()
    for entry in git('ls-tree', '-r', '-z', '--full-tree', head, root=root).split('\0'):
        if not entry:
            continue
        metadata, name = entry.split('\t', 1)
        mode, _, oid = metadata.split()
        actual = check_entry(root, name, mode, oid, algorithm, submodules.listings)
        if mode != '160000':
            continue
        module = root / name
        path = relative / name
        reason = f'submodule {str(path)!r}: populated directory without usable Git metadata'
        try:
            if actual is None:
                submodules.uninitialized.add(str(path))
                allowed.add(' D ' + name)
                continue
            if not stat.S_ISDIR(actual):
                raise ValueError(f'submodule {str(path)!r}: not a directory')
            directory = os.open(module, DIRECTORY_FLAGS)
            try:
                # A directory moved from another gitlink can keep its inode but gain files.
                names = directory_names(directory, submodules.listings, refresh=True)
            finally:
                os.close(directory)
            if not names:
                submodules.uninitialized.add(str(path))
                continue
            if not (module / '.git').exists():
                raise ValueError(reason)
            submodules.initialized.add(str(path))
            # A missing nested gitlink marks its parent modified even at the pinned HEAD.
            if check_checkout(module, oid, relative=path, depth=depth + 1,
                              submodules=submodules):
                allowed.add(' M ' + name)
        except (OSError, subprocess.SubprocessError) as error:
            raise ValueError(reason) from error
    return allowed


def check_checkout(root, sha=None, *, relative=Path(), depth=0, submodules=None):
    """Return whether Git reports changes due solely to absent gitlinks."""
    prefix = f'submodule {str(relative)!r}: ' if relative.parts else ''
    if depth > MAX_SUBMODULE_DEPTH:
        raise ValueError(prefix + f'submodule nesting exceeds {MAX_SUBMODULE_DEPTH} levels')
    root = root.resolve()
    algorithm, head, top = git('rev-parse', '--show-object-format', 'HEAD', '--show-toplevel',
                                root=root).split('\n', 2)
    if Path(top).resolve() != root:
        raise ValueError(prefix + 'Git top level differs from checkout root (check core.worktree)')
    if git('config', '--type=bool', '--default=false', 'core.sparseCheckout', root=root) != 'false':
        raise ValueError(prefix + 'sparse checkout is enabled')
    for entry in git('ls-files', '-v', '-z', root=root).split('\0'):
        if entry.startswith('S '):
            raise ValueError(prefix + 'index contains skip-worktree entries')
        if entry[:1].islower():
            raise ValueError(prefix + 'index contains assume-unchanged entries')
    allowed = check_tree(root, head, algorithm, relative, depth, submodules or Submodules())
    status = git('-c', 'status.showUntrackedFiles=all', 'status', '--porcelain', '-z',
                 '--untracked-files=all', '--ignore-submodules=none', root=root)
    if ((sha is not None and head != sha) or git('rev-parse', 'HEAD', root=root) != head
            or any(row and row not in allowed for row in status.split('\0'))):
        raise ValueError(DIRTY)
    return bool(status)


def valid_record(row):
    return (row['outcome'] in ('PASS', 'FAIL', 'TIMEOUT') and row['cleanup_ok'] is True
            and type(row['deadline']) is int and row['deadline'] > 0
            and type(row['elapsed_seconds']) in (int, float)
            and math.isfinite(row['elapsed_seconds']) and row['elapsed_seconds'] >= 0)


def read_records(path, names, deadlines, code):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    if len(rows) != len(names) or sorted(r['file'] for r in rows) != sorted(names):
        raise ValueError('incomplete, duplicate or unexpected file records')
    for row in rows:
        if not valid_record(row) or row['deadline'] != deadlines[row['file']]:
            raise ValueError('invalid outcome, deadline or cleanup evidence')
    if code not in (0, 1) or (code == 0) != all(r['outcome'] == 'PASS' for r in rows):
        raise ValueError('shard crashed, interrupted or exit disagrees with file records')
    return rows


def is_green(receipt, files):
    """Require complete, consistent evidence for every test in the recorded commit."""
    try:
        if (type(receipt['schema_version']) is not int or receipt['schema_version'] != 1
                or not all(OBJECT_ID.fullmatch(receipt[k]) for k in ('sha', 'tree'))
                or not all(RUN_KEY.fullmatch(receipt[k]) for k in ('tag', 'project'))
                or 'reason' in receipt or receipt['not_attempted'] != []):
            return False
        shards, attempts, reruns = receipt['shards'], receipt['attempts'], receipt['rerun_logs']
        if (not files or not isinstance(shards, list) or not isinstance(attempts, dict)
                or not isinstance(reruns, dict) or sorted(attempts) != sorted(files)):
            return False
        logs = [shard['log'] for shard in shards] + list(reruns.values())
        if not all(isinstance(log, str) and log for log in logs) or len(set(logs)) != len(logs):
            return False

        # A file either passed once or failed in parallel and passed exactly once in serial.
        failures = set()
        for name, rows in attempts.items():
            if (not TEST_NAME.fullmatch(name) or not isinstance(rows, list) or len(rows) not in (1, 2)
                    or any(not valid_record(row) or row['file'] != name for row in rows)
                    or rows[0]['phase'] != 'parallel'):
                return False
            if rows[0]['outcome'] == 'PASS':
                if len(rows) != 1:
                    return False
            else:
                failures.add(name)
                if (len(rows) != 2 or rows[1]['phase'] != 'serial' or rows[1]['outcome'] != 'PASS'
                        or rows[1]['deadline'] != rows[0]['deadline'] or rows[1]['log'] != reruns[name]):
                    return False

        selected = []
        for shard in shards:
            names = shard['files']
            if not isinstance(names, list) or not names:
                return False
            selected.extend(names)
            expected_exit = int(any(name in failures for name in names))
            if (type(shard['exit_code']) is not int or shard['exit_code'] != expected_exit
                    or any(attempts[name][0]['log'] != shard['log'] for name in names)):
                return False
        if (sorted(selected) != sorted(files) or len(failures) > MAX_RERUNS
                or receipt['first_pass_failures'] != sorted(failures) or set(reruns) != failures
                or receipt['recovered'] != {name: RECOVERY for name in failures}):
            return False
        if not failures:
            return receipt['state'] == 'passed' and 'proposal_ids' not in receipt
        ids = receipt['proposal_ids']
        return (receipt['state'] == 'passed_after_serial_rerun' and isinstance(ids, list)
                and len(set(ids)) == len(ids) <= len(failures)
                and all(re.fullmatch(r'[a-f0-9]{32}', value) for value in ids))
    except (KeyError, TypeError, OverflowError):
        return False


class Suite:
    def __init__(self, args):
        self.args = args
        self.cancelled = False
        self.active = []
        self.files = []
        self.initialized = set()
        self.result = dict(schema_version=1, state='invalid', sha=None, tree=None, tag=args.tag,
                           submodules=dict(complete=False, uninitialized=[]),
                           project=args.project, shards=[], attempts={}, first_pass_failures=[],
                           rerun_logs={}, not_attempted=[], recovered={})

    def integrity(self):
        current = Submodules()
        report = self.result['submodules']
        report['complete'] = False
        try:
            check_checkout(ROOT, self.result['sha'], submodules=current)
        finally:
            # Restoring a module cannot certify tests that ran without it.
            report['uninitialized'] = sorted(current.uninitialized.union(report['uninitialized']))
        lost = self.initialized & current.uninitialized
        if lost:
            raise ValueError(f'previously initialized submodules unavailable: {sorted(lost)!r}')
        self.initialized.update(current.initialized)
        report['complete'] = not report['uninitialized']

    def signal(self, signum, frame):
        self.cancelled = True

    def check_cancelled(self):
        if self.cancelled:
            raise KeyboardInterrupt

    def cancellation_pending(self):
        return self.cancelled or bool(signal.sigpending() & CANCEL_SIGNALS)

    def check_publication_cancelled(self):
        if self.cancellation_pending():
            raise KeyboardInterrupt

    def stop(self):
        # Signal runners, not their sessions: test groups belong to the runners.
        for child in self.active:
            if child.poll() is None:
                child.terminate()
        # stop_group's 1s/3s grace periods plus up to 20s inspection overrun
        # each total 44s; allow its masked cleanup to finish before killing it.
        end = time.monotonic() + 50
        for child in self.active:
            try:
                child.wait(timeout=max(.01, end - time.monotonic()))
            except subprocess.TimeoutExpired:
                child.kill()
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.result.update(state='cancelled' if self.cancelled else 'invalid',
                                       reason='runner did not terminate after kill')

    def launch(self, command, log, env, cwd):
        self.check_cancelled()
        with log.open('x') as output:
            child = subprocess.Popen(command, cwd=cwd, env=env, stdout=output,
                                     stderr=subprocess.STDOUT, start_new_session=True)
        self.active.append(child)
        return child

    def wait(self):
        while any(child.poll() is None for child in self.active):
            self.check_cancelled()
            time.sleep(.02)
        self.check_cancelled()

    def execute(self, scratch):
        result, args = self.result, self.args
        check_git_environment()
        result['sha'] = git('rev-parse', '--verify', 'HEAD^{commit}')
        result['tree'] = git('rev-parse', result['sha'] + '^{tree}')
        self.integrity()
        env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}
        env.pop('BUREAU_TEST_RESULTS', None)
        env.pop('BUREAU_TEST_TIMINGS', None)

        def listing(extra):
            self.check_cancelled()
            return subprocess.check_output(['bash', 'tests/run.sh', '--list'], cwd=ROOT,
                                           env={**env, **extra}, text=True, timeout=30).splitlines()

        full = listing({})
        self.files = tracked_tests(result['sha'])
        if sorted(full) != self.files:
            raise ValueError('discovered tests differ from the recorded commit')
        shards = [listing(dict(BUREAU_TEST_SHARD=f'{i}/{args.shards}')) for i in range(1, args.shards + 1)]
        flat = [name for names in shards for name in names]
        if (not full or not all(shards) or len(flat) != len(set(flat)) or sorted(flat) != sorted(full)
                or any(not TEST_NAME.fullmatch(n) for n in full)):
            raise ValueError('shards are not a disjoint non-empty exhaustive partition')
        weights, os_name, override = read_weights(ROOT / 'tests/shard-weights.tsv'), runner_os(), timeout_override()
        estimates = {n: expected_seconds(n, weights, os_name) for n in full}
        deadlines = {n: override if override is not None else max(600, 3 * estimates[n]) for n in full}
        runners = []
        for i, names in enumerate(shards, 1):
            manifest, records = scratch / f's{i}.txt', scratch / f's{i}.jsonl'
            manifest.write_text('\n'.join(names) + '\n')
            log = args.out / f'suite-{args.tag}-s{i}.log'
            result['shards'].append(dict(files=names, log=str(log)))
            child = self.launch(['bash', 'tests/run.sh'], log,
                                {**env, 'BUREAU_TEST_MANIFEST': str(manifest), 'BUREAU_TEST_RESULTS': str(records)}, ROOT)
            runners.append((child, records, names))
        self.wait()  # Every shard has ended before validation or any serial rerun.
        self.integrity()
        for info, (child, records, names) in zip(result['shards'], runners):
            info['exit_code'] = child.returncode
            for row in read_records(records, names, deadlines, child.returncode):
                result['attempts'][row['file']] = [{**row, 'log': info['log'], 'phase': 'parallel'}]
        failures = sorted(n for n, attempts in result['attempts'].items() if attempts[0]['outcome'] != 'PASS')
        result['first_pass_failures'] = failures
        result['not_attempted'] = failures.copy()
        if len(failures) > MAX_RERUNS or sum(estimates[n] for n in failures) > 3600:
            result.update(state='failed', reason='serial rerun budget exceeded (5 files / 3600 expected seconds)')
            return
        for index, name in enumerate(failures):
            self.check_cancelled()
            self.integrity()
            records = scratch / f'rerun-{index}.jsonl'
            log = args.out / f'suite-{args.tag}-rerun-{name}.log'
            result['rerun_logs'][name] = str(log)
            child = self.launch([sys.executable, '-I', 'run_test_files.py', name], log,
                                {**env, 'BUREAU_TEST_RESULTS': str(records)}, ROOT / 'tests')
            result['not_attempted'].remove(name)
            self.wait()
            self.integrity()
            row, = read_records(records, [name], deadlines, child.returncode)
            result['attempts'][name].append({**row, 'log': str(log), 'phase': 'serial'})
            if row['outcome'] != 'PASS':
                result.update(state='failed', reason='serial rerun did not pass')
                return
            result['recovered'][name] = RECOVERY
        self.check_cancelled()
        self.integrity()
        result['state'] = 'passed_after_serial_rerun' if failures else 'passed'

    def run(self):
        handlers = {s: signal.signal(s, self.signal) for s in CANCEL_SIGNALS}
        try:
            with tempfile.TemporaryDirectory(prefix=f'suite-{self.args.tag}-', dir=self.args.out) as directory:
                self.execute(Path(directory))
                self.check_cancelled()
                if self.result['recovered']:
                    self.integrity()
                    self.result['proposal_ids'] = ledger(self.args.state_dir, self.result)
        except KeyboardInterrupt:
            self.result.update(state='cancelled', reason='signal received')
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
            self.result.update(state='invalid', reason=str(error))
        finally:
            self.stop()
        mask = signal.pthread_sigmask(signal.SIG_BLOCK, CANCEL_SIGNALS)
        path = self.args.out / f'suite-{self.args.tag}-result.json'
        try:
            try:
                self.check_publication_cancelled()
                code = {'failed': 1, 'invalid': 2, 'cancelled': 130}.get(self.result['state'])
                if code is None:
                    self.integrity()
                    if not is_green(self.result, self.files):
                        raise ValueError('inconsistent suite receipt')
                    code = 0
                atomic_json(path, self.result, before_replace=self.check_publication_cancelled)
            except (KeyboardInterrupt, OSError, ValueError, TypeError, subprocess.SubprocessError) as error:
                cancelled = isinstance(error, KeyboardInterrupt) or self.cancellation_pending()
                code = 130 if cancelled else 2
                self.result.update(state='cancelled' if cancelled else 'invalid',
                                   reason='signal received' if cancelled else str(error))
                try:
                    path.unlink(missing_ok=True)  # No stale green may survive a failed publication.
                    atomic_json(path, self.result)
                except (OSError, ValueError, TypeError) as failure:
                    try:
                        path.unlink(missing_ok=True)
                    except OSError as removal_error:
                        print(f'Cannot remove failed result: {removal_error}', file=sys.stderr)
                    print(f'Cannot publish suite result: {failure}', file=sys.stderr)
            # Successful replacement is final, including when unmasking delivers
            # a signal held across that commit. Exit only from the published state.
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, mask)
            for signum, handler in handlers.items():
                signal.signal(signum, handler)
        return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--tag')
    parser.add_argument('--project', required=True)
    parser.add_argument('--shards', type=int, default=2)
    parser.add_argument('--state-dir', type=Path)
    parser.add_argument('--resolve-proposal')
    args = parser.parse_args()
    if any(k in os.environ for k in ('CI', 'GITHUB_ACTIONS', 'BUREAU_TEST_SHARD', 'BUREAU_TEST_MANIFEST')):
        parser.error('local full suite only: CI, GITHUB_ACTIONS, shard and manifest must be unset')
    if not RUN_KEY.fullmatch(args.project):
        parser.error('project must be a plain key')
    base = Path(os.environ.get('XDG_STATE_HOME', str(Path.home() / '.local/state')))
    args.state_dir = (args.state_dir or base / 'bureau/suites' / args.project).resolve()
    if args.state_dir == ROOT or ROOT in args.state_dir.parents:
        parser.error('state directory must be outside the worktree')
    if args.resolve_proposal:
        check_git_environment()
        if re.fullmatch(r'[a-f0-9]{32}', args.resolve_proposal) is None:
            parser.error('invalid proposal id')
        ledger(args.state_dir, resolve=args.resolve_proposal)
        return 0
    if args.out is None or not args.tag or args.shards < 1:
        parser.error('--out, --tag and positive --shards are required')
    if not RUN_KEY.fullmatch(args.tag):
        parser.error('tag must be a plain name')
    args.out = args.out.resolve()
    if args.out == ROOT or ROOT in args.out.parents:
        parser.error('--out must be outside the worktree')
    args.out.mkdir(parents=True, exist_ok=True)
    if list(args.out.glob(f'suite-{args.tag}-*')):
        parser.error('tag already used in this output directory')
    return Suite(args).run()


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(error, file=sys.stderr)
        sys.exit(2)
