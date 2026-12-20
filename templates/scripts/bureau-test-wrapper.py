#!/usr/bin/env python3
"""Shared test wrapper executor and trusted stage routing.

A foreground prefix must wait for the private envelope. Only the envelope's
successful native Popen proves start; prefix exit alone proves no child result.
Coordination belongs outside checkout content, including in .git. Records are protocol data,
not evidence-v1 receipts, and are not an isolation boundary against the same UID.
"""
from __future__ import annotations

import hashlib
import atexit
import hmac
import ctypes
import fcntl
import importlib.util
import json
import math
import os
from pathlib import Path
import signal
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass
from dataclasses import asdict
from functools import lru_cache

sys.dont_write_bytecode = True
SCRIPTS = Path(__file__).resolve().parent
ENVELOPE_SOURCE = Path(__file__).read_bytes()
INTERPRETER = str(Path(sys.executable).resolve())
SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
CONTEXT_ENV = 'BUREAU_TEST_WRAPPER_CONTEXT'
DIGEST_ENV = 'BUREAU_TEST_WRAPPER_DIGEST'
KEY_ENV = 'BUREAU_TEST_WRAPPER_KEY'
KEY_FD_ENV = 'BUREAU_TEST_WRAPPER_KEY_FD'
STOP_ENV = 'BUREAU_TEST_WRAPPER_STOP'
LAUNCH_RETENTION_SECONDS = 7 * 86400
WAITING_CLOCKS = {}
STOP_HANDOFF = None
LAUNCH_KINDS = ('qa.initial', 'qa.whole-suite-retry', 'qa.final', 'qa.assertion-rerun',
                'review.build', 'review.build-fallback', 'provider.outside-gate',
                'implement.completion-test', 'app.test', 'changed-tests.head',
                'changed-tests.base', 'conflict.validation', 'conflict.generator',
                'implement.post-hook', 'upstream.build', 'upstream.test')


@lru_cache(None)
def module(name):
    spec = importlib.util.spec_from_file_location('wrapper_' + name.replace('-', '_'), SCRIPTS / ('bureau-' + name + '.py'))
    value = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = value
    spec.loader.exec_module(value)
    return value


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def validate_policy(config):
    """Shared shape validation, including explicitly disabled configurations."""
    if not isinstance(config, dict) or not isinstance(config.get('repo', {}), dict):
        raise ValueError('repo must be an object')
    repo = config.get('repo', {})
    argv = repo.get('test_wrapper', [])
    if (not isinstance(argv, list) or any(not isinstance(arg, str) or
            any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in arg) for arg in argv)
            or (argv and not os.path.isabs(argv[0]))):
        raise ValueError('repo.test_wrapper must be a literal argv array with an absolute executable and no control characters')
    timeout = repo.get('test_wrapper_start_timeout_seconds', 21600)
    if not finite(timeout) or not 0 < timeout <= 86400:
        raise ValueError('repo.test_wrapper_start_timeout_seconds must be finite and within (0, 86400]')
    return tuple(argv), float(timeout)


@dataclass(frozen=True)
class Policy:
    argv: tuple
    start_timeout: float
    source: str
    executable: str | None
    identity: str
    env_mode: str
    git_credentials: str

    @property
    def enabled(self):
        return bool(self.argv)


def within(path, root):
    return path == root or root in path.parents


class PolicyUnavailable(ValueError):
    """The authoritative configuration could not be obtained."""


def physical_policy_path(selected, roots):
    """Inspect every physical component before normalizing away parent steps."""
    current = Path(selected.anchor)
    pending = list(selected.parts[1:])
    direct = '..' not in selected.parts
    links = 0
    while pending:
        part = pending.pop(0)
        if part == '..':
            current = current.parent
            continue
        current = current / part
        if current.is_symlink():
            # Only a direct path that stays lexically in that checkout is safe: it is read pinned.
            if any(within(current, root) and not (direct and within(selected, root)) for root in roots):
                raise ValueError('configuration path traverses a tested checkout symlink')
            links += 1
            if links > 40:
                raise ValueError('configuration path contains too many symlinks')
            target = Path(os.readlink(current))
            current = Path(target.anchor) if target.is_absolute() else current.parent
            pending = list(target.parts[1:] if target.is_absolute() else target.parts) + pending
    return current


def routing_timeout(fixed, deadline):
    """Use a caller's shared budget, retaining fixed limits for other callers."""
    remaining = fixed if deadline is None else deadline - time.monotonic()
    if remaining <= 0: raise TimeoutError('budget exhausted')
    return remaining


def git_metadata_dir(checkout, env, *, deadline=None):
    """The checkout's genuine git directory; a symlink or look-alike directory is not one."""
    path = checkout / '.git'
    if path.is_symlink() or not path.is_dir():
        return None
    # Only PATH and HOME: any inherited Git variable could answer for another repository.
    env = {key: env[key] for key in ('PATH', 'HOME') if key in env}
    try:
        found = subprocess.run(['git', '-C', str(checkout), 'rev-parse', '--absolute-git-dir'],
                               capture_output=True, text=True, timeout=routing_timeout(15, deadline), env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        if deadline is not None and isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)): raise
        return None
    if found.returncode != 0 or Path(found.stdout.strip()).resolve() != path.resolve():
        return None
    return path.resolve()


def read_policy_config(repo, *, primary_config, trusted_base=None, operator_config=None, tested_checkouts=(), deadline=None):
    """Read trusted content. BUREAU_CONFIG is deliberately never consulted.

    operator_config is an explicit coordinator argument, never an auto-exported
    environment value. Any chosen config in a tested tree requires a pinned blob.
    The caller pins trusted_base before allowing a provider to change the tree.
    """
    repo = Path(repo).resolve()
    roots = tuple(dict.fromkeys((repo, *(Path(p).resolve() for p in tested_checkouts))))
    selected = Path(operator_config if operator_config is not None else primary_config).absolute()
    resolved = physical_policy_path(selected, roots)
    selected = Path(os.path.abspath(selected))
    # Check lexical and resolved paths: a checkout symlink cannot select authority.
    controlled = next((root for root in roots if within(selected, root) or within(resolved, root)), None)
    if controlled is not None:
        if not within(selected, controlled):
            raise ValueError('configuration symlink enters a tested checkout')
        if trusted_base is None:
            raise PolicyUnavailable('a pinned base commit is required')
        try:
            text = module('review-config').Blobs(trusted_base, controlled, deadline=deadline).read(selected.relative_to(controlled).as_posix())
        except (OSError, subprocess.SubprocessError) as exc:
            if deadline is not None and isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)): raise
            raise PolicyUnavailable(str(exc)) from exc
        config = json.loads(text) if text is not None else {}
        source = 'pinned-base:' + str(trusted_base) + ':' + selected.relative_to(controlled).as_posix()
    else:
        try:
            text = resolved.read_text()
        except OSError as exc:
            raise PolicyUnavailable(str(exc)) from exc
        config = json.loads(text)
        source = ('operator:' if operator_config is not None else 'primary:') + str(resolved)
    return config, source


def resolve_policy(repo, *, primary_config, trusted_base=None, operator_config=None, tested_checkouts=()):
    """Freeze policy only from the authoritative configuration."""
    config, source = read_policy_config(repo, primary_config=primary_config, trusted_base=trusted_base,
                                      operator_config=operator_config, tested_checkouts=tested_checkouts)
    return policy_from_config(repo, config, source, tested_checkouts=tested_checkouts)


def policy_from_config(repo, config, source, *, tested_checkouts=()):
    """Resolve a policy from content already read at the trusted boundary."""
    roots = tuple(dict.fromkeys((Path(repo).resolve(), *(Path(p).resolve() for p in tested_checkouts))))
    argv, timeout = validate_policy(config)
    executable = None
    if argv:
        target = Path(argv[0]).resolve(strict=True)
        if any(within(target, root) for root in roots):
            raise ValueError('wrapper executable resolves inside a tested checkout')
        if not target.is_file() or not os.access(target, os.X_OK):
            raise ValueError('wrapper executable is not an executable regular file')
        executable = str(target)
        argv = (executable, *argv[1:])
    provider = module('provider')
    try:
        mode = provider.untrusted_env_mode(config) if argv else 'default'
        credentials = provider.untrusted_git_credentials_mode(config) if argv else 'off'
    except provider.UntrustedEnvError as exc:
        # The provider loaded here and the calling adapter have distinct
        # exception classes. Expose policy errors consistently to both.
        raise ValueError(str(exc)) from exc
    return Policy(argv, timeout, source, executable,
                  digest([argv, timeout, source, config]), mode, credentials)


def diagnose_policy(repo, *, primary_config, trusted_base=None, operator_config=None):
    """Read and resolve only; never run the prefix, including for --help."""
    report = dict(source=None, enabled=None, executable=None, routing_installed=True,
                  routing='Configured project tests and gates use the shared executor.',
                  launches={kind: dict(active=None, prefix=None) for kind in LAUNCH_KINDS})
    selected = Path(operator_config if operator_config is not None else primary_config).absolute()
    controlled = within(Path(os.path.abspath(selected)), Path(repo).resolve()) or within(selected.resolve(), Path(repo).resolve())
    report['source'] = ('pinned-base:' + str(trusted_base) + ':' + selected.name if controlled
                        else ('operator:' if operator_config is not None else 'primary:') + str(selected))
    try:
        policy = resolve_policy(repo, primary_config=primary_config, trusted_base=trusted_base,
                                operator_config=operator_config)
        report.update(source=policy.source, enabled=policy.enabled, executable=policy.executable,
                      prefix=list(policy.argv), start_timeout_seconds=policy.start_timeout,
                      policy_digest=policy.identity,
                      launches={kind: dict(active=policy.enabled, prefix=list(policy.argv)) for kind in LAUNCH_KINDS})
    except PolicyUnavailable as exc:
        report.update(error=str(exc), authority_unavailable=True)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        report['error'] = str(exc)
    return report


def signature(key, record):
    return hmac.new(bytes.fromhex(key), json.dumps(record, sort_keys=True, separators=(',', ':')).encode(),
                    hashlib.sha256).hexdigest()


@lru_cache(None)
def read_clock_key(descriptor=None):
    """Consume the key and optional stop capability before any project spawn."""
    global STOP_HANDOFF
    if descriptor is None:
        descriptor = os.environ.pop(KEY_FD_ENV, None)
    if descriptor is not None:
        with os.fdopen(int(descriptor)) as source: lines = source.read(512).splitlines()
        key = lines[0] if lines else ''
        if len(lines) >= 3 and lines[1] and lines[2]:
            nonce, fd = lines[1], int(lines[2])
            if len(nonce) != 64 or any(c not in '0123456789abcdef' for c in nonce):
                raise ValueError('invalid stop report nonce')
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 0:
                raise ValueError('stop report must be an unlinked regular file')
            os.set_inheritable(fd, False)
            STOP_HANDOFF = (key, nonce, fd)
        return key
    return os.environ.get(KEY_ENV, '')


def lock_offset(execution_id):
    # A launch-specific byte prevents a replay from borrowing a later launch's
    # lock in the same long-lived coordinator, even after an inode is recycled.
    return int(execution_id[-15:], 16)


def lock_owner(handle, execution_id):
    """Ask the kernel who owns the waiting lock, never trust a recorded PID alone."""
    class Flock(ctypes.Structure):
        _fields_ = ([('start', ctypes.c_longlong), ('length', ctypes.c_longlong),
                     ('pid', ctypes.c_int), ('type', ctypes.c_short), ('whence', ctypes.c_short)]
                    if sys.platform == 'darwin' else
                    [('type', ctypes.c_short), ('whence', ctypes.c_short),
                     ('start', ctypes.c_longlong), ('length', ctypes.c_longlong), ('pid', ctypes.c_int)])
    query = Flock()
    query.type, query.whence = fcntl.F_WRLCK, os.SEEK_SET
    query.start, query.length = lock_offset(execution_id), 1
    found = Flock.from_buffer_copy(fcntl.fcntl(handle.fileno(), fcntl.F_GETLK, bytes(query)))
    return found.pid if found.type != fcntl.F_UNLCK else None


class BudgetClock:
    """Monotonic elapsed minus the union of owned, validated queue intervals.

    Open intervals are authenticated launch records with a live coordinator
    lock on a launch-specific byte; closed signed bounds preserve history.
    Consumers share this clock for command, stage/provider and silence budgets;
    they keep their own starting charged() readings, preserving earlier work.
    Failed proof revokes its interval rather than granting retrospective credit.
    """
    def __init__(self, run_id, attempt_id, monotonic=time.monotonic, directory=None, origin=None, key=None):
        if not run_id or not attempt_id:
            raise ValueError('run and stage attempt identities are required')
        self.owner = (run_id, attempt_id)
        self.monotonic = monotonic
        self.origin = monotonic() if origin is None else origin
        self.intervals = {}
        self.directory = Path(directory) if directory is not None else None
        self.key = key
        self.launches = {}

    def save_interval(self, execution_id):
        if execution_id in self.launches:
            directory, handle = self.launches[execution_id]
            info = os.fstat(handle.fileno())
            record = dict(owner=list(self.owner), execution_id=execution_id, directory=directory.name,
                          coordinator=os.getpid(), lock_identity=[info.st_dev, info.st_ino],
                          interval=self.intervals.get(execution_id))
            publish(directory / 'queue.json', dict(record=record, mac=signature(self.key, record)), replace=True)
            interval = record['interval']
            if interval is None or interval[1] is not None:
                self.close_wait(execution_id)

    def close_wait(self, execution_id):
        entry = self.launches.pop(execution_id, None)
        if entry is not None: entry[1].close()
        WAITING_CLOCKS.pop((self.key, self.owner, execution_id), None)

    def register(self, execution_id, directory):
        if self.directory is None: return
        handle = (directory / 'waiting.lock').open('xb')
        os.fchmod(handle.fileno(), 0o600)
        try: fcntl.lockf(handle, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, lock_offset(execution_id), os.SEEK_SET)
        except OSError:
            handle.close()
            raise
        self.launches[execution_id] = (directory, handle)
        WAITING_CLOCKS[(self.key, self.owner, execution_id)] = self

    def shared_intervals(self):
        if self.directory is None: return self.intervals
        intervals = dict(self.intervals)
        for (key, owner, execution), clock in tuple(WAITING_CLOCKS.items()):
            if key == self.key and owner == self.owner and execution in clock.intervals:
                intervals[execution] = clock.intervals[execution]
        # Only executor launch records participate. Arbitrary clock/*.json files
        # have no authority. A MAC binds the stage, launch, PID, lock inode and exact bounds.
        for directory in self.directory.parent.parent.glob('test-wrapper-*'):
            try:
                signed = read_record(directory / 'queue.json')
                if signed is None: continue
                record = signed['record']
                if not hmac.compare_digest(signed['mac'], signature(self.key, record)): continue
                execution = record['execution_id']
                if (record['owner'] != list(self.owner) or record['directory'] != directory.name
                        or execution in intervals): continue
                interval = record['interval']
                if interval is None: continue
                if (not isinstance(interval, list) or len(interval) != 2 or not finite(interval[0])
                        or interval[1] is not None and (not finite(interval[1]) or interval[1] < interval[0])):
                    continue
                if interval[1] is None:
                    # F_GETLK returns the actual owning process, which must be
                    # this authenticated coordinator, still waiting for start.
                    fd = os.open(directory / 'waiting.lock', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                    with os.fdopen(fd, 'rb') as handle:
                        info = os.fstat(handle.fileno())
                        if (not stat.S_ISREG(info.st_mode)
                                or [info.st_dev, info.st_ino] != record['lock_identity']): continue
                        if lock_owner(handle, execution) != record['coordinator']: continue
                    os.kill(record['coordinator'], 0)
                intervals[execution] = interval
            except (OSError, ValueError, TypeError, KeyError):
                continue  # Untrusted files cannot grant time or disable later clocks.
        return intervals

    def queue(self, owner, execution_id):
        if tuple(owner) != self.owner or execution_id in self.intervals:
            raise ValueError('queue interval owner or execution mismatch')
        self.intervals[execution_id] = [self.monotonic(), None]
        self.save_interval(execution_id)
        return self.intervals[execution_id][0]

    def started(self, execution_id, at):
        start, end = self.intervals[execution_id]
        if end is not None or not finite(at) or not start <= at <= self.monotonic():
            raise ValueError('invalid queue end')
        self.intervals[execution_id][1] = at
        self.save_interval(execution_id)

    def revoke(self, execution_id):
        self.intervals.pop(execution_id, None)
        self.save_interval(execution_id)

    def charged(self, at=None):
        now = self.monotonic() if at is None else at
        intervals = self.shared_intervals()
        merged = []
        for start, end in sorted((max(self.origin, a), min(now, b if b is not None else now))
                                 for a, b in intervals.values() if a <= now):
            if merged and start <= merged[-1][1]:
                merged[-1][1] = max(end, merged[-1][1])
            else:
                merged.append([start, end])
        return now - self.origin - sum(max(0, b - a) for a, b in merged)

    def waiting(self):
        return any(end is None for _, end in self.shared_intervals().values())


@dataclass(frozen=True)
class Result:
    code: int
    kind: str
    reason: str
    state: str
    execution_id: str
    records: str | None = None
    child_status: int | None = None
    wrapper_status: int | None = None


def command_argv(command):
    if isinstance(command, str):
        return ['/bin/bash', '--noprofile', '--norc', '-o', 'pipefail', '-c', command]
    if not isinstance(command, (list, tuple)) or not command or any(not isinstance(a, str) or '\0' in a for a in command):
        raise ValueError('command must be shell text or nonempty native argv')
    return list(command)


def compose(policy, directory, command):
    return [*policy.argv, INTERPRETER, '-I', '-B', str(directory / 'envelope.py'),
            '--envelope', str(directory), '--', *command_argv(command)]


def publish(path, record, *, replace=False):
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.pending')
    try:
        with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as out:
            json.dump(record, out, allow_nan=False)
            out.flush()
            os.fsync(out.fileno())
        if replace:
            os.replace(temporary, path)
        else:
            os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def read_record(path, max_bytes=16384):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd) as source:
        info = os.fstat(source.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077
                or max_bytes is not None and info.st_size > max_bytes):
            raise ValueError('unsafe protocol record')
        value = json.load(source)
    if not isinstance(value, dict):
        raise ValueError('protocol record must be an object')
    return value


IDENTITY = ('version', 'execution_id', 'run_id', 'attempt_id', 'command_digest', 'policy_digest', 'queued_at')


def status(code):
    return 128 - code if code < 0 else code


def proof(record, expected, now, start=None):
    if not isinstance(record, dict): raise ValueError('malformed wrapper proof')
    keys = ('version', 'execution_id', 'run_id', 'attempt_id', 'command_digest', 'policy_digest', 'queued_at')
    if any(type(record.get(k)) is not type(expected[k]) or record[k] != expected[k] for k in keys):
        raise ValueError('stale or mismatched wrapper proof')
    if type(record.get('pgid')) is not int or record['pgid'] != expected['pgid']:
        raise ValueError('wrapper group mismatch')
    if record.get('wrapper_status') is not None: raise ValueError('premature wrapper status')
    ended = 'ended_at' in record
    if ended:
        if not finite(record['ended_at']) or not expected['queued_at'] <= record['ended_at'] <= now:
            raise ValueError('invalid end time')
        error = record.get('launch_error')
        if error is not None:
            if start is not None or not isinstance(error, str) or not error or record.get('child_status') is not None:
                raise ValueError('invalid launch-error proof')
            return
        if start is None: raise ValueError('end without start proof')
        if any(record.get(k) != start[k] for k in ('started_at', 'pid', 'pgid')):
            raise ValueError('start/end proof disagreement')
        if record['ended_at'] < start['started_at'] or type(record.get('child_status')) is not int:
            raise ValueError('invalid child result')
    if (not finite(record.get('started_at')) or not expected['queued_at'] <= record['started_at'] <= now
            or type(record.get('pid')) is not int or record['pid'] <= 0):
        raise ValueError('invalid child-start proof')


def envelope(directory, command):
    """Remain in the prefix's group; close-fds wrappers need no inherited pipe."""
    request = read_record(directory / 'request.json')
    cancelled = False
    child = None
    def stop(signum, frame):
        nonlocal cancelled
        cancelled = True
        if child is not None:
            try: child.send_signal(signum)
            except ProcessLookupError: pass
    for sig in SIGNALS:
        signal.signal(sig, stop)
    base = {key: request[key] for key in IDENTITY}
    base.update(pgid=os.getpgrp(), wrapper_status=None)
    def failed(error, code):
        publish(directory / 'end.json', dict(base, started_at=None, ended_at=time.monotonic(),
                                           pid=None, child_status=None, launch_error=error))
        return code
    if digest(command) != request['command_digest']:
        return failed('command-mismatch', 24)
    try:
        with open(request['stdout'], 'ab', buffering=0) as out:
            if request['stderr'] == request['stdout']:
                err = out
            else:
                err = open(request['stderr'], 'ab', buffering=0)
            try:
                # The pre-Popen timestamp is published only after exec succeeded.
                at = time.monotonic()
                if cancelled or (directory / 'cancelled.json').exists():
                    return failed('cancelled', 130)
                child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
                if cancelled:
                    child.kill()
                start = dict(base, started_at=at, pid=child.pid, launch_error=None)
                publish(directory / 'start.json', start)
                code = child.wait()
                publish(directory / 'end.json', dict(start, ended_at=time.monotonic(), child_status=code))
                return status(code)
            finally:
                if err is not out: err.close()
    except OSError as exc:
        return failed(type(exc).__name__, 24)
    finally:
        if child is not None and child.poll() is None:
            child.kill()
            child.wait()


def execute(policy, command, *, repo, stdout, stderr=None, timeout=None, clock=None,
            run_id, attempt_id, coordination_root=None, environ=None, sleep=time.sleep,
            poll_seconds=.02, grace_seconds=5, filtered_environ=None, cancel_check=None,
            on_cancel=None, hold_run_id=None):
    """Execute once with proven-start timeout; return a typed, fail-closed result.

    Resolve policy at the trusted boundary first. Output paths must be fresh and
    trusted. stderr=None combines canonical streams; prefix diagnostics remain in
    the private launch directory. A coordinator may supply its existing filtered
    environment explicitly; otherwise the primitive applies the policy filter.
    Signal handlers require the coordinator's main thread, as in outside_gate.
    """
    execution = uuid.uuid4().hex
    state = 'QUEUED'
    directory = None
    child = hold = None
    previous = {}
    cancelled = None
    cancellation_notified = False
    stopped = False
    start = end = None
    result = Result(24, 'launch-error', 'launch-error', state, execution)
    clock = clock or BudgetClock(run_id, attempt_id)
    provider = module('provider')
    pg = module('process')
    def stop(signum, frame):
        nonlocal cancelled
        # No signalling in the handler: latch even during Popen/hold publication.
        if cancelled is None: cancelled = signum
    def notify_cancel():
        nonlocal cancellation_notified
        if not cancellation_notified and on_cancel is not None:
            cancellation_notified = True
            on_cancel()
    try:
        if not isinstance(policy, Policy): raise ValueError('resolved policy required')
        argv = command_argv(command)
        if timeout is not None and (not finite(timeout) or timeout <= 0):
            raise ValueError('execution timeout must be positive or None')
        env = (dict(filtered_environ) if filtered_environ is not None else
               provider.untrusted_env(os.environ if environ is None else environ, policy.env_mode,
                                      git_credentials=policy.git_credentials))
        env.pop(CONTEXT_ENV, None)
        for name in (DIGEST_ENV, KEY_ENV, KEY_FD_ENV, STOP_ENV): env.pop(name, None)
        root = Path(coordination_root) if coordination_root is not None else pg.hold_root(repo, provider.process_env(['git']))
        root = root.resolve()
        checkout = Path(repo).resolve()
        if within(root, checkout):
            metadata = git_metadata_dir(checkout, provider.process_env(['git']))
            if metadata is None or not within(root, metadata):
                raise ValueError('coordination directory is inside a tested checkout')
        root.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix='test-wrapper-', dir=root))
        os.chmod(directory, 0o700)
        coordinator = dict(pid=os.getpid(), hold=None,
                           stage=str(clock.directory.parent) if clock.directory is not None else None)
        publish(directory / 'coordinator.json', coordinator)
        with os.fdopen(os.open(directory / 'envelope.py', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as out:
            out.write(ENVELOPE_SOURCE)
        out_path = Path(stdout).absolute()
        err_path = Path(stderr).absolute() if stderr is not None else out_path
        for path in dict.fromkeys((out_path, err_path)):
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb'): pass
        for sig in SIGNALS:
            previous[sig] = signal.signal(sig, stop)
        hold = pg.ProcessHold(root, 'test-wrapper', repo, run_id=run_id if hold_run_id is None else hold_run_id)
        publish(directory / 'coordinator.json', dict(coordinator, hold=str(hold.path)), replace=True)
        clock.register(execution, directory)
        queued = clock.queue((run_id, attempt_id), execution)
        request = dict(version=1, execution_id=execution, run_id=run_id, attempt_id=attempt_id,
                       command_digest=digest(argv), policy_digest=policy.identity, queued_at=queued,
                       stdout=str(out_path), stderr=str(err_path))
        publish(directory / 'request.json', request)
        if cancelled is not None:
            result = Result(130, 'cancelled', 'cancelled', state, execution)
        else:
            with (directory / 'prefix.stdout').open('xb') as diag_out, (directory / 'prefix.stderr').open('xb') as diag_err:
                os.chmod(diag_out.name, 0o600); os.chmod(diag_err.name, 0o600)
                child = subprocess.Popen(compose(policy, directory, command), cwd=repo, env=env,
                                         stdin=subprocess.DEVNULL, stdout=diag_out, stderr=diag_err, start_new_session=True)
                request['pgid'] = child.pid
                teardown_at = None
                while True:
                    if cancel_check is not None and cancel_check(): cancelled = signal.SIGTERM
                    if cancelled is not None:
                        notify_cancel()
                        result = Result(130, 'cancelled', 'cancelled', state, execution)
                        break
                    candidate = read_record(directory / 'start.json') if start is None else None
                    end = read_record(directory / 'end.json')
                    if end is not None and start is None and candidate is None:
                        candidate = read_record(directory / 'start.json')
                    now = clock.monotonic()
                    if start is None:
                        if candidate is not None:
                            proof(candidate, request, now)
                            clock.started(execution, candidate['started_at'])
                            start = candidate
                            state = 'RUNNING'
                    if end is not None:
                        proof(end, request, now, start)
                        if end.get('launch_error'):
                            if end['launch_error'] == 'cancelled':
                                result = Result(130, 'cancelled', 'cancelled', state, execution)
                            else:
                                result = Result(24, 'launch-error', 'exec-failed', state, execution)
                            break
                        if start is None: raise ValueError('end without start proof')
                        if teardown_at is None: teardown_at = now + 5
                    if start is not None and start['started_at'] - queued >= policy.start_timeout:
                        result = Result(124, 'timeout', 'wrapper-start-timeout', state, execution)
                        break
                    execution_end = end['ended_at'] if end is not None else now
                    if (start is not None and timeout is not None
                            and clock.charged(execution_end) - clock.charged(start['started_at']) > timeout):
                        result = Result(124, 'timeout', 'execution-timeout', state, execution)
                        break
                    rc = child.poll()
                    if rc is not None:
                        # Poll again: end/start publication may race this iteration.
                        if start is None and (directory / 'start.json').exists(): continue
                        if end is None and (directory / 'end.json').exists(): continue
                        if start is None:
                            result = Result(24, 'refused', 'wrapper-refused-before-start', state, execution)
                        elif end is None:
                            raise ValueError('wrapper ended without child result')
                        elif rc != status(end['child_status']):
                            raise ValueError('wrapper/child status disagreement')
                        else:
                            state = 'FINISHED'
                            result = Result(end['child_status'], 'child-result', 'child-result', state, execution,
                                            child_status=end['child_status'], wrapper_status=rc)
                            publish(directory / 'end.json', dict(end, wrapper_status=rc), replace=True)
                        break
                    if start is None and now - queued >= policy.start_timeout:
                        result = Result(124, 'timeout', 'wrapper-start-timeout', state, execution)
                        break
                    if teardown_at is not None and now >= teardown_at:
                        raise ValueError('wrapper did not release after child completion')
                    sleep(poll_seconds)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        result = Result(24, 'protocol-error' if child else 'launch-error', str(exc), state, execution)
    finally:
        if cancelled is not None:
            try: notify_cancel()
            except Exception: pass  # Cancellation cleanup must still run if deregistration fails.
        if start is None:
            try: clock.revoke(execution)
            except OSError:
                # Clock persistence must never bypass process teardown.
                code = result.code if result.code in (124, 130) else 24
                result = Result(code, 'protocol-error', result.reason if code in (124, 130) else 'budget-clock-unavailable', state, execution)
        try:
            if child is not None:
                if cancelled is not None:
                    try: publish(directory / 'cancelled.json', dict(signal=cancelled))
                    except OSError: pass  # Termination and verification remain mandatory.
                    pg.signal_group(child, cancelled)
                    try: child.wait(timeout=grace_seconds)
                    except subprocess.TimeoutExpired: pass
                hold.cleanup(child)
            stopped = True
        except (OSError, subprocess.SubprocessError):
            result = Result(pg.uncertain_exit(result.code), 'cleanup-uncertain', result.reason, state, execution)
        finally:
            if hold is not None:
                try: hold.close(stopped=stopped)
                except OSError:
                    result = Result(pg.uncertain_exit(result.code), 'cleanup-uncertain', result.reason, state, execution)
            try: clock.close_wait(execution)
            except OSError:
                result = Result(result.code if result.code in (124, 130) else 24,
                                'protocol-error', 'budget-lock-unavailable', state, execution)
            for sig, handler in previous.items(): signal.signal(sig, handler)
    if cancelled is not None:
        result = Result(130, 'cleanup-uncertain' if result.kind == 'cleanup-uncertain' else 'cancelled', 'cancelled', state, execution)
    return Result(result.code, result.kind, result.reason, result.state, execution,
                  str(directory) if directory is not None else None, result.child_status,
                  result.wrapper_status if result.wrapper_status is not None else child.returncode if child else None)


@dataclass
class Routing:
    policy: Policy
    clock: BudgetClock
    root: Path
    context: Path
    hold_run_id: str | None = None
    context_digest: str = ''
    clock_key: str = ''

    def execute(self, command, *, repo, stdout, stderr=None, timeout=None, environ=None, **kwargs):
        try: load_context(self.context, repo, self.context_digest, self.clock_key)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            return Result(24, 'refused', str(exc), 'QUEUED', uuid.uuid4().hex)
        return execute(self.policy, command, repo=repo, stdout=stdout, stderr=stderr,
                       timeout=timeout, clock=self.clock, run_id=self.clock.owner[0],
                       attempt_id=self.clock.owner[1], coordination_root=self.root,
                       filtered_environ=environ, hold_run_id=self.hold_run_id, **kwargs)

    def stream(self, command, *, repo, timeout=None, environ=None, **kwargs):
        """Keep inherited output destinations, with prefix diagnostics private."""
        temporary = tempfile.mkdtemp(prefix='wrapper-output-', dir=self.root)
        result = None
        try:
            out, err = Path(temporary) / 'stdout', Path(temporary) / 'stderr'
            out_info, err_info = os.fstat(sys.stdout.fileno()), os.fstat(sys.stderr.fileno())
            combined = (out_info.st_dev, out_info.st_ino) == (err_info.st_dev, err_info.st_ino)
            if combined: err = out
            streams = ((out, sys.stdout.buffer),) if combined else ((out, sys.stdout.buffer), (err, sys.stderr.buffer))
            positions = [0, 0]
            def drain(delay=0):
                for index, (path, target) in enumerate(streams):
                    if path.exists():
                        with path.open('rb') as source:
                            source.seek(positions[index]); data = source.read()
                            positions[index] += len(data)
                        if data: target.write(data); target.flush()
                if delay: time.sleep(delay)
            try:
                result = self.execute(command, repo=repo, stdout=out, stderr=err, timeout=timeout,
                                      environ=environ, sleep=drain, **kwargs)
                return result
            finally: drain()
        finally:
            # Retain output alongside the mandatory hold if writers may survive.
            if result is not None and result.kind != 'cleanup-uncertain': shutil.rmtree(temporary)


def load_context(path, repo, expected_digest, clock_key, *, deadline=None):
    path = Path(path).resolve()
    checkout = Path(repo).resolve()
    if within(path, checkout):
        metadata = git_metadata_dir(checkout, module('provider').process_env(['git']), deadline=deadline)
        if metadata is None or not within(path, metadata):
            raise ValueError('wrapper context is inside tested content')
    # Prefix arguments have no extra size limit beyond the existing policy.
    record = read_record(path, max_bytes=None)
    if record is None: raise ValueError('wrapper context unavailable')
    if not expected_digest or not hmac.compare_digest(digest(record), expected_digest):
        raise ValueError('frozen wrapper context digest mismatch')
    if digest(clock_key) != record['clock_key_digest']:
        raise ValueError('frozen wrapper clock key mismatch')
    policy = Policy(**dict(record['policy'], argv=tuple(record['policy']['argv'])))
    argv, timeout = validate_policy(dict(repo=dict(test_wrapper=list(policy.argv),
                                                 test_wrapper_start_timeout_seconds=policy.start_timeout)))
    roots = tuple(Path(root).resolve() for root in record['tested_checkouts']) + (checkout,)
    target = Path(argv[0]).resolve(strict=True)
    if (str(target) != policy.executable or str(target) != argv[0]
            or any(within(target, root) for root in roots)
            or not target.is_file() or not os.access(target, os.X_OK)):
        raise ValueError('frozen wrapper executable is no longer valid')
    if executable_digest(target) != record['executable_digest']:
        raise ValueError('frozen wrapper executable content changed')
    return Routing(policy, BudgetClock(*record['owner'], directory=path.parent / 'clock',
                                      origin=record['origin'], key=clock_key), Path(record['root']), path,
                   record.get('hold_run_id', record['owner'][0]), expected_digest, clock_key)


def executable_digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''): value.update(chunk)
    return value.hexdigest()


def write_stop_marker(code, reason):
    """Only the trusted coordinator holds the unlinked report descriptor."""
    if STOP_HANDOFF is None: return
    key, nonce, fd = STOP_HANDOFF
    try:
        record = dict(version=1, nonce=nonce, code=status(code), reason=str(reason)[:2048])
        record['mac'] = signature(key, record)
        data = json.dumps(record, sort_keys=True).encode()
        if os.pwrite(fd, data, 0) != len(data): raise OSError('short stop report write')
        os.ftruncate(fd, len(data))
    except (OSError, ValueError, TypeError):
        # Keep the established stop code, including timeout and cancellation.
        print('Test wrapper: stop report write failed (' + str(status(code)) + ')', file=sys.stderr)


def stopped(*, code=False):
    if STOP_HANDOFF is None: return False
    key, nonce, fd = STOP_HANDOFF
    try:
        record = json.loads(os.pread(fd, 16384, 0))
        mac = record.pop('mac')
        valid = (record.get('version') == 1 and record.get('nonce') == nonce
                and type(record.get('code')) is int and record['code'] in (24, 25, 124, 130)
                and isinstance(record.get('reason'), str)
                and isinstance(mac, str) and hmac.compare_digest(mac, signature(key, record)))
        return record['code'] if valid and code else valid
    except (OSError, ValueError, TypeError, KeyError, AttributeError): return False


def sweep_launches(root, now=None):
    """Bound retained diagnostics; never delete records associated with a hold."""
    now = time.time() if now is None else now
    for directory in root.glob('test-wrapper-*'):
        try:
            if directory.is_symlink() or now - directory.stat().st_mtime <= LAUNCH_RETENTION_SECONDS: continue
            record = read_record(directory / 'coordinator.json')
            if record is None:
                if module('process').process_holds(root): continue
            elif record.get('hold') and Path(record['hold']).exists(): continue
            shutil.rmtree(directory)
        except (OSError, ValueError, TypeError, KeyError): continue


def cleanup_context(path, repo):
    # The path is the shell's original handle, even if context.json was removed
    # or rewritten. Do not derive cleanup authority from that file's contents.
    path = Path(path).absolute()
    root = module('process').hold_root(repo, module('provider').process_env(['git']))
    if (path.name != 'context.json' or not path.parent.name.startswith('wrapper-stage-')
            or path.parent.parent != root or path.parent.is_symlink()):
        raise ValueError('invalid wrapper cleanup directory')
    if module('process').process_holds(root, os.environ.get('BUREAU_RUN_ID') or None, inactive_only=True): return
    for directory in root.glob('test-wrapper-*'):
        try:
            record = read_record(directory / 'coordinator.json')
            if (record and record.get('stage') == str(path.parent) and record.get('hold')
                    and Path(record['hold']).exists()): return
        except (OSError, ValueError, KeyError, TypeError):
            if module('process').process_holds(root): return
    if path.parent.exists(): shutil.rmtree(path.parent)


def cleanup_owned_context(path, repo):
    if not path.parent.exists(): return
    try: cleanup_context(path, repo)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        print('Test wrapper: stage context cleanup unavailable', file=sys.stderr)


def routing(repo, *, trusted_base=None, inherit=True, cleanup=True, deadline=None):
    """Freeze once before project/provider execution; never select BUREAU_CONFIG.

    The inherited handle is coordinator state, stripped from project children.
    Disabled policy creates no state and leaves legacy launches untouched.
    """
    repo = Path(repo).resolve()
    if inherit and os.environ.get(CONTEXT_ENV):
        return load_context(os.environ[CONTEXT_ENV], repo, os.environ.get(DIGEST_ENV, ''), read_clock_key(), deadline=deadline)
    provider = module('provider')
    command = ['git', '-C', str(repo), 'rev-parse', '--show-toplevel', '--git-common-dir']
    try:
        checkout, common = subprocess.check_output(command, env=provider.process_env(command), timeout=routing_timeout(15, deadline),
                                                   stderr=subprocess.DEVNULL).decode().splitlines()
        checkout = Path(checkout).resolve()
    except (OSError, subprocess.SubprocessError) as exc:
        if deadline is not None and isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)): raise
        # No authoritative repository and no visible opt-in retains legacy API use.
        path = repo / '.bureau.json'
        visible = json.loads(path.read_text()) if path.exists() else {}
        if any(key in visible.get('repo', {}) for key in ('test_wrapper', 'test_wrapper_start_timeout_seconds')):
            raise PolicyUnavailable('wrapper authority unavailable') from exc
        return None
    primary = (repo / common).resolve().parent
    config_path = primary / '.bureau.json'
    if trusted_base is None:
        command = ['git', '-C', str(repo), 'rev-parse', '--verify', 'refs/remotes/origin/main^{commit}']
        found = subprocess.run(command, capture_output=True, text=True, env=provider.process_env(command),
                               timeout=routing_timeout(15, deadline))
        if found.returncode == 0: trusted_base = found.stdout.strip()
    try:
        config, source = read_policy_config(checkout, primary_config=config_path, trusted_base=trusted_base, deadline=deadline)
        # Determine absence from trusted content, never the caller's config or
        # the tested head. Disabled routing needs no resolved wrapper policy.
        if not validate_policy(config)[0]: return None
        policy = policy_from_config(checkout, config, source)
    except PolicyUnavailable:
        # Match doctor's narrow legacy fallback; malformed visible policy is not absence.
        visible = []
        for path in (config_path, checkout / '.bureau.json'):
            if path.exists(): visible.append(json.loads(path.read_text()))
        if any(any(k in value.get('repo', {}) for k in ('test_wrapper', 'test_wrapper_start_timeout_seconds'))
               for value in visible): raise
        return None
    if not policy.enabled: return None
    # The common directory was resolved above; do not make an unbudgeted second lookup.
    root = provider.pg.hold_root_from_common(repo, common).resolve()
    root.mkdir(parents=True, exist_ok=True)
    sweep_launches(root)
    directory = Path(tempfile.mkdtemp(prefix='wrapper-stage-', dir=root))
    try:
        os.chmod(directory, 0o700)
        (directory / 'clock').mkdir(mode=0o700)
        owner = [os.environ.get('BUREAU_RUN_ID') or uuid.uuid4().hex,
                 os.environ.get('BUREAU_STAGE_ATTEMPT_ID') or uuid.uuid4().hex]
        context = directory / 'context.json'
        clock_key = os.urandom(32).hex()
        record = dict(policy=asdict(policy), owner=owner, origin=time.monotonic(), root=str(root),
                      tested_checkouts=[str(checkout)], clock_key_digest=digest(clock_key),
                      hold_run_id=os.environ.get('BUREAU_RUN_ID') or '',
                      executable_digest=executable_digest(policy.executable))
        publish(context, record)
        route = load_context(context, repo, digest(record), clock_key, deadline=deadline)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        # No command has launched yet. Discard a failed freeze, including budget expiry.
        shutil.rmtree(directory)
        raise
    if cleanup: atexit.register(cleanup_owned_context, context, repo)
    return route


def coordinator_cli(arguments):
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('freeze', 'clock', 'run', 'cleanup', 'stopped'))
    parser.add_argument('--repo', default=os.getcwd())
    parser.add_argument('--timeout', type=float)
    parser.add_argument('--context')
    parser.add_argument('--context-digest')
    parser.add_argument('--clock-key-fd', type=int)
    boundary = arguments.index('--') if '--' in arguments else len(arguments)
    args = parser.parse_args(arguments[:boundary])
    command = arguments[boundary + 1:]
    try:
        key = read_clock_key(args.clock_key_fd) if args.action != 'freeze' else ''
        if args.action == 'stopped':
            code = stopped(code=True)
            if code: print(code)
            return 0 if code else 1
        if args.action == 'cleanup':
            if args.context: cleanup_context(args.context, args.repo)
            return 0
        route = (load_context(args.context, args.repo, args.context_digest, key)
                 if args.context else routing(args.repo, cleanup=args.action != 'freeze'))
        if args.action == 'freeze':
            if route: print(str(route.context) + '\t' + route.context_digest + '\t' + route.clock_key)
            return 0
        if args.action == 'clock':
            if route: print(int(route.clock.charged()))
            else: print(int(time.time()))
            return 0
        if route is None: raise ValueError('routed run requires an enabled frozen policy')
        # Shell callers already applied their existing environment reduction.
        result = route.stream(command, repo=args.repo, timeout=args.timeout, environ=os.environ)
        if result.kind != 'child-result':
            write_stop_marker(status(result.code), result.reason)
            print('Test wrapper: ' + result.reason, file=sys.stderr)
        return status(result.code)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, module('provider').UntrustedEnvError) as exc:
        if args.action == 'run': write_stop_marker(24, str(exc))
        print('Test wrapper: ' + str(exc), file=sys.stderr)
        return 24


if __name__ == '__main__':
    if sys.argv[1:2] in (['freeze'], ['clock'], ['run'], ['cleanup'], ['stopped']):
        sys.exit(coordinator_cli(sys.argv[1:]))
    if sys.argv[1:] in (['--help'], ['-h']):
        print('usage: bureau-test-wrapper.py --envelope DIRECTORY -- COMMAND [ARG ...]')
        sys.exit(0)
    if len(sys.argv) < 5 or sys.argv[1] != '--envelope' or sys.argv[3] != '--':
        sys.exit(24)
    sys.exit(envelope(Path(sys.argv[2]), sys.argv[4:]))
