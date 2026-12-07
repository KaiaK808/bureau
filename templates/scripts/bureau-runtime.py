#!/usr/bin/env python3
"""Local Bureau ownership and resumable stage protocol (no model subprocesses)."""
import argparse
from datetime import datetime
from contextlib import contextmanager
import fcntl
import hashlib
import importlib.util
import json
import os
import re
from pathlib import Path
import shlex
import signal
import stat
import subprocess
import sys
import time
import uuid

SCRIPTS = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
_evidence_spec = importlib.util.spec_from_file_location('bureau_evidence', SCRIPTS / 'bureau-evidence.py')
e = importlib.util.module_from_spec(_evidence_spec)
_evidence_spec.loader.exec_module(e)
_spec_spec = importlib.util.spec_from_file_location('bureau_spec', SCRIPTS / 'bureau-spec.py')
s = importlib.util.module_from_spec(_spec_spec)
_spec_spec.loader.exec_module(s)
_ticket_spec = importlib.util.spec_from_file_location('bureau_ticket', SCRIPTS / 'bureau-ticket.py')
t = importlib.util.module_from_spec(_ticket_spec)
_ticket_spec.loader.exec_module(t)
_process_spec = importlib.util.spec_from_file_location('bureau_process', SCRIPTS / 'bureau-process.py')
pg = importlib.util.module_from_spec(_process_spec)
_process_spec.loader.exec_module(pg)
signal_group = pg.signal_group
# Keep equal to bureau-provider.py and bureau-env.sh (standalone script).
UNTRUSTED_HOST_PREFIXES = ('HERDR_',)
STAGES = {
    'spec': ('triage', 'spec_review'), 'spec_review': ('spec_review', 'build'),
    'ux': ('design', 'build'), 'copy': ('copy', 'build'),
    'implement': ('build', 'build_review'), 'qa': ('qa', 'build_review'),
    'code_review': ('build_review', None),
}


class Conflict(Exception):
    pass


class AdmissionStop(Exception):
    def __init__(self, code):
        self.code = code


def note(message):
    """Diagnostics cannot replace an outcome, even when stderr cannot flush."""
    if sys.stderr is None:
        return
    try:
        print(message, file=sys.stderr, flush=True)
    except (OSError, ValueError):
        # A closed terminal/pipe or stream can fail during write or flush.
        # Disable Python's final retry too: a failed exit flush changes 130 to
        # 120. This fallback needs no working file descriptor or /dev/null.
        sys.stderr = None


def overlap(repo, action, issue, branch, *args, run=None):
    config = read(config_for(repo))
    if config.get('agents', {}).get('file_overlap_gate', False) is False:
        return
    environ = None
    if run:
        environ = {**os.environ, 'BUREAU_RUN_ID': run,
                   'BUREAU_TICKET_CONTROL_DIR': str(common_for(repo) / 'bureau' / 'ticket-control' / run)}
    try:
        shell(repo, 'bureau_overlap', action, issue, branch, *args,
              environ=environ)
        if action == 'admit':
            ticket_checkpoint(repo, issue, environ=environ)
    except subprocess.CalledProcessError as exc:
        raise AdmissionStop(exc.returncode) from exc


def ticket_checkpoint(repo, issue, snapshot=None, environ=None):
    """Use PR 9's strict checkpoint/latch, preserving Done's cooperative exit 0."""
    authorized = shell(repo, 'bureau_ticket_authorize', issue, 'strict',
                       json.dumps(snapshot) if snapshot is not None else '', environ=environ)
    if authorized != 'authorized':
        raise AdmissionStop(0)


def process_env(command, environ=None):
    # Bureau's own git and gh calls run without the Bureau secrets: hooks,
    # filters, an fsmonitor or a credential helper they start can come from the
    # branch. The same rule as process_env in bureau-provider.py and the git()
    # and gh() functions in bureau-env.sh (tests/test_untrusted_env_bureau.sh
    # compares them): never the three .env keys, their copies (6 characters or
    # more anywhere inside a value, a shorter one as the whole value), BASH_ENV
    # or ENV, nor host pane variables; the GitHub token variables only for gh
    # and for git commands that talk to a remote. Kept here so this script
    # needs no other file.
    environ = os.environ if environ is None else environ
    names = ['LINEAR_API_KEY', 'TELEGRAM_BOT_TOKEN', 'TELEGRAM_ALERT_CHAT_ID']
    sub, skip = '', False
    for arg in command[1:]:
        if skip: skip = False
        elif arg in ('-C', '-c', '--git-dir', '--work-tree', '--namespace', '--super-prefix', '--config-env', '--attr-source', '--shallow-file'): skip = True
        elif not arg.startswith('-'): sub = arg; break
    if os.path.basename(command[0]) != 'gh' and sub not in ('push', 'fetch', 'pull', 'ls-remote', 'clone', 'remote', 'submodule'):
        names += ['GH_TOKEN', 'GITHUB_TOKEN', 'GH_ENTERPRISE_TOKEN', 'GITHUB_ENTERPRISE_TOKEN']
    values = [environ.get(name, '') for name in names]
    long_secrets = [value for value in values if len(value) >= 6]
    short_secrets = {value for value in values if 0 < len(value) < 6}
    return {key: value for key, value in environ.items()
            if key not in names and key not in ('BASH_ENV', 'ENV')
            and not key.startswith(UNTRUSTED_HOST_PREFIXES) and value not in short_secrets
            and not any(secret in value for secret in long_secrets)}


def git(repo, *args):
    command = ['git', '-C', str(repo), *args]
    return subprocess.check_output(command, text=True, env=process_env(command)).strip()


def root_for(repo):
    return Path(git(repo, 'rev-parse', '--show-toplevel')).resolve()


def common_for(repo):
    return (repo / git(repo, 'rev-parse', '--git-common-dir')).resolve()


def config_for(repo):
    explicit = os.environ.get('BUREAU_CONFIG')
    if explicit:
        path = Path(explicit).resolve()
        if not path.is_file():
            raise ValueError('BUREAU_CONFIG does not exist: ' + str(path))
        return path
    for path in (repo / '.bureau.json', common_for(repo).parent / '.bureau.json'):
        if path.is_file():
            return path
    raise ValueError('No .bureau.json; run bureau-init or workspace setup')


def read(path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex)
    try:
        temp.write_text(json.dumps(value, indent=2) + '\n')
        os.chmod(temp, 0o600)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class Store:
    def __init__(self, repo):
        self.root = common_for(repo) / 'bureau'
        self.leases = self.root / 'leases.json'

    @contextmanager
    def guard(self):
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / 'guard').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def claim(self, issue, workspace, run, owner, pid=None):
        resources = ['issue:' + issue, 'workspace:' + str(workspace.resolve())]
        with self.guard():
            leases = read(self.leases, {})
            for resource in resources:
                prior = leases.get(resource)
                if prior and prior['run_id'] != run:
                    # App leases deliberately have no TTL: a quiet task is not dead.
                    raise Conflict(json.dumps({'resource': resource, 'owner': prior}))
            added = []
            for resource in resources:
                if resource not in leases:
                    leases[resource] = dict(run_id=run, owner=owner, pid=pid, started=time.time())
                    added.append(resource)
            save(self.leases, leases)
            return added

    def release(self, run, resources=None):
        with self.guard():
            if pg.process_holds(self.root, run=run):
                raise Conflict('human_hold: inspect and explicitly clear unfinished process holds before releasing ownership')
            leases = read(self.leases, {})
            leases = {k: v for k, v in leases.items()
                      if v['run_id'] != run or (resources is not None and k not in resources)}
            save(self.leases, leases)
            if not any(lease['run_id'] == run for lease in leases.values()):
                self.process_path(run).unlink(missing_ok=True)

    def process_path(self, run):
        return self.root / 'processes' / (run + '.json')

    def spawn(self, run, command, repo, env):
        # Registration and launch share the lock with cancellation. A nested
        # wrapper cannot launch an unrecorded group after its owner is stopped.
        with self.guard():
            path = self.process_path(run)
            record = read(path, {'groups': [], 'interrupted': False})
            if record['interrupted']:
                raise Conflict('Run was interrupted; inspect and release it before continuing')
            # An unregistered child may survive a failed post-spawn write. Keep
            # a durable interrupted record until registration has completed.
            save(path, dict(record, interrupted=True))
            child = subprocess.Popen(command, cwd=repo, start_new_session=True, env=env)
            record['groups'].append(child.pid)
            try:
                save(path, record)
            except BaseException:
                # A writer can raise before or after publishing registration.
                # Only uncertain cleanup may retain ownership on either side.
                try:
                    try: signal_group(child, signal.SIGKILL)
                    finally: child.wait(timeout=1)
                    self.assert_groups_stopped({child.pid})
                except (OSError, Conflict, subprocess.TimeoutExpired) as exc:
                    self.failed_registration = run
                    note('bureau: registration cleanup failed: ' + str(exc))
                else:
                    # Confirmation survives a failed write-ahead recovery save.
                    self.stopped_registration = run
                    save(path, record)
                raise
            return child

    def finish_execution(self, run, resources, interrupted, repo=None, report=True):
        with self.guard():
            interrupted = interrupted or getattr(self, 'failed_registration', None) == run
            if pg.process_holds(self.root, run):
                # Uncertain gate ownership/worktree state stays exactly as it is.
                note('bureau: human_hold: unfinished process hold; ownership retained')
                return
            path = self.process_path(run)
            record = read(path, {'groups': [], 'interrupted': False})
            if interrupted or (record['interrupted'] and getattr(self, 'stopped_registration', None) != run):
                record['interrupted'] = True
                save(path, record)
                leases = read(self.leases, {})
                issue = held_issue(leases, run)
                workspaces = []
                for key, lease in leases.items():
                    if lease['run_id'] == run:
                        lease['interrupted'] = True
                        if key.startswith('workspace:'):
                            workspace = key[len('workspace:'):]
                            workspaces.append(workspace)
                            worker = hashlib.sha256(workspace.encode()).hexdigest()
                            registration = self.root / 'workers' / worker
                            if registration.exists():
                                registration.unlink(missing_ok=True)
                                self.preserve(worker, run, issue, workspace, 'interrupted')
                save(self.leases, leases)
            else:
                record = None
        if record is None:
            self.release(run, resources)
            return
        # Nested wrappers of one run (shepherd → worker → stage) share it; only
        # the one that claimed it prints the steps, once, after the others.
        if report:
            workspace = workspaces[0] if workspaces else None
            try:
                message = interrupted_message(self, repo or self.root.parent.parent, run, issue, workspace)
            except Exception:  # the exit code is the protocol; the steps are help
                message = ('Interrupted Bureau run ' + run + ': work preserved; release it (bureau-runtime.py release '
                           + run + '), then drop or replace its worktree before a rerun.')
            note(message)

    def preserve(self, key, run, issue, workspace, reason):
        # The record reset_worktree reads when it refuses the unregistered
        # worktree: whose run left it, on which branch, and why.
        branch = branch_state(workspace)[0]
        save(self.root / 'preserved' / (key + '.json'),
             dict(run_id=run, issue=issue, workspace=workspace, branch=branch or '', reason=reason, at=time.time()))

    def assert_stopped(self, run):
        # Reused live group IDs conservatively prevent release. Never signal
        # a stored ID here: it may now belong to an unrelated process.
        groups = set(read(self.process_path(run), {}).get('groups', []))
        self.assert_groups_stopped(groups)

    def assert_groups_stopped(self, groups):
        try: pg.assert_groups_stopped(groups)
        except pg.TerminationUncertain as exc: raise Conflict(str(exc)) from exc

    def assert_owner(self, issue, workspace, run):
        leases = read(self.leases, {})
        for key in ('issue:' + issue, 'workspace:' + str(workspace.resolve())):
            if leases.get(key, {}).get('run_id') != run:
                raise Conflict('Run no longer owns ' + key)


def held_issue(leases, run):
    return next((key[len('issue:'):] for key, lease in leases.items()
                 if lease.get('run_id') == run and key.startswith('issue:')), None)


def held_workspace(leases, run):
    return next((key[len('workspace:'):] for key, lease in leases.items()
                 if lease.get('run_id') == run and key.startswith('workspace:')), None)


def quiet_git(repo, *args):
    # For the steps after an interrupt: a checkout that is gone or no checkout
    # at all is an answer here, not an error for the operator's terminal.
    command = ['git', '-C', str(repo), *args]
    return subprocess.check_output(command, text=True, env=process_env(command), stderr=subprocess.DEVNULL).strip()


def evidence_head(repo):
    return e.observe(quiet_git, repo, 'rev-parse', '--verify', 'HEAD')


def branch_state(workspace):
    """(branch, pushed, own) of a checkout: whether origin has the branch, and
    how many of its commits are not there (not on origin/<branch> when pushed,
    on no remote at all when not). ('', False, 0) when detached or unreadable."""
    try:
        branch = quiet_git(workspace, 'branch', '--show-current')
    except (OSError, subprocess.CalledProcessError):
        return '', False, 0
    if not branch:
        return '', False, 0
    try:
        quiet_git(workspace, 'rev-parse', '--verify', '--quiet', 'refs/remotes/origin/' + branch)
        pushed, count = True, ['rev-list', '--count', 'refs/remotes/origin/' + branch + '..HEAD']
    except (OSError, subprocess.CalledProcessError):
        pushed, count = False, ['rev-list', '--count', 'HEAD', '--not', '--remotes']
    try:
        return branch, pushed, int(quiet_git(workspace, *count))
    except (OSError, subprocess.CalledProcessError, ValueError):
        return branch, pushed, 1


def branch_step(path, alternative):
    """The step that drops a preserved worktree, and what it says about its
    branch. `git branch -D` only for a branch that was never pushed and has no
    commits of its own (the spec stage's fresh branch, whose name a rerun needs
    again). Commits that are on no remote are pushed first, never deleted: an
    implement stage whose final push failed leaves finished work there. A branch
    origin has needs no deletion: the rerun's `git checkout -B` resets it."""
    branch, pushed, own = branch_state(path)
    remove = 'git worktree remove --force ' + shlex.quote(str(path))
    if not branch or branch in ('main', 'master'):
        return ('Save anything you want from the worktree, then drop it:', [remove], alternative)
    quoted = shlex.quote(branch)
    if not pushed and not own:
        return ('Save anything you want from the worktree, then drop it and its local branch ' + branch
                + ', which was never pushed and has no commits of its own:', [remove, 'git branch -D ' + quoted], alternative)
    if not pushed:
        # The rerun creates a branch of this name again: the pushed one is kept
        # under another name, not deleted.
        return ('Its local branch ' + branch + ' has ' + str(own) + ' commit(s) that are on no remote: push them, save anything else '
                'you want from the worktree and drop it, then keep the branch as ' + branch + '-saved, since the rerun creates '
                + branch + ' again:', ['git push -u origin ' + quoted, remove, 'git branch -m ' + quoted + ' ' + shlex.quote(branch + '-saved')],
                alternative)
    if own:
        return ('Its branch ' + branch + ' has ' + str(own) + ' commit(s) that are not on origin/' + branch + ': push them (or keep them '
                'on another branch), then save anything else you want from the worktree and drop it:', ['git push origin ' + quoted, remove],
                'Deleting ' + branch + ' is not needed: the rerun\'s `git checkout -B` resets it to origin/' + branch + '. ' + alternative)
    return ('Save anything you want from the worktree, then drop it:', [remove],
            'Its branch ' + branch + ' is on origin; deleting it is not needed: the rerun\'s `git checkout -B` resets it. ' + alternative)


def linked_worktree(store, path):
    """Whether <path> is a linked worktree of this repository, the only kind the
    steps drop with `git worktree remove`: never the main checkout, nothing
    where nothing exists, and no directory Git does not know as a worktree."""
    if not path or not path.is_dir():
        return False
    try:
        top = Path(quiet_git(path, 'rev-parse', '--show-toplevel')).resolve()
        common = (path / quiet_git(path, 'rev-parse', '--git-common-dir')).resolve()
        own = Path(quiet_git(path, 'rev-parse', '--absolute-git-dir')).resolve()
    except (OSError, subprocess.CalledProcessError):
        return False
    # A plain directory under .worktrees/ answers for the main checkout around it.
    return top == path.resolve() and common == store.root.parent.resolve() and own != common


def recovery_pointer(repo, issue):
    return ('Recovery report: python3 ' + shlex.quote(str(SCRIPTS / 'bureau-runtime.py'))
            + ' recovery-report --repo ' + shlex.quote(str(repo)) + ' --ticket ' + shlex.quote(issue or '<ticket>'))


def recovery_git(repo, *args):
    """Inventory without inherited Git config, hooks, monitors or optional locks.

    Status can still run repository-local filter drivers configured by operators.
    """
    command = ['git', '--no-optional-locks', '-c', 'core.hooksPath=/dev/null',
               '-c', 'core.fsmonitor=false', '-C', str(repo), *args]
    env = {k: v for k, v in process_env(command).items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_SYSTEM='/dev/null', GIT_CONFIG_NOSYSTEM='1', LC_ALL='C')
    return subprocess.check_output(command, text=True, env=env, stderr=subprocess.PIPE, timeout=5).strip()


def recovery_report(repo, issue):
    """Read independent evidence without locks; never authorize recovery."""
    def resolve(value):
        try:
            if '\0' in str(value):
                raise ValueError('NUL in path')
            return Path(value).resolve(strict=True)
        except (OSError, ValueError, RuntimeError) as exc:
            raise ValueError('unsafe or unresolvable path') from exc

    repo = resolve(recovery_git(repo, 'rev-parse', '--show-toplevel'))
    common = resolve(repo / recovery_git(repo, 'rev-parse', '--git-common-dir'))
    root = common / 'bureau'
    steps = dict(hold=[], lease=[], commit=[], worktree=[])
    failures = []
    runs, workspaces = set(), {}

    def display(value):
        # Preserve ordinary labels, escape every terminal control and line break.
        return ''.join(c if c.isprintable() else ascii(c)[1:-1] for c in str(value))

    def quote(value):
        value = str(value)
        if all(c.isprintable() for c in value):
            return shlex.quote(value)
        # Bash ANSI-C quoting keeps even newline-bearing commands on one line.
        return "$'" + ''.join(c.replace('\\', '\\\\').replace("'", "\\'") if c.isprintable()
                              else ''.join('\\%03o' % b for b in os.fsencode(c)) for c in value) + "'"

    def inspect(path, reason):
        failures.append('Inspect: ' + display(path) + ' (' + display(reason) + ')')

    @contextmanager
    def unit(path, reason='unreadable record; inspect before clearing ownership'):
        lengths = {kind: len(lines) for kind, lines in steps.items()}
        try:
            yield
        except Exception:
            # A corrupt unit cannot discard independent evidence or leave partial
            # command guidance behind. Deliberately exclude BaseException.
            for kind, length in lengths.items():
                del steps[kind][length:]
            inspect(path, reason)

    def read_regular(path):
        limit = 1024 * 1024
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError('record must be a regular file of at most 1 MiB')
        # Nonblocking and fstat also cover replacement by a FIFO after lstat.
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, 'O_NOFOLLOW', 0))
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
                raise ValueError('record must be a regular file of at most 1 MiB')
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise ValueError('record exceeds 1 MiB')
        return data.decode('utf-8')

    def record(path, missing=None):
        try:
            value = json.loads(read_regular(path))
            if not isinstance(value, dict):
                raise ValueError('expected an object')
            return value
        except FileNotFoundError:
            if path.is_symlink():
                inspect(path, 'unreadable record symlink; inspect before clearing ownership')
                return None
            return missing
        except Exception:
            # Includes decoder RecursionError and bounded-read size failures.
            inspect(path, 'malformed, unreadable, non-regular or oversized record; repair before clearing ownership')
            return None

    def records(directory):
        try:
            return sorted(p for p in directory.iterdir() if p.name.endswith('.json'))
        except FileNotFoundError:
            return []
        except Exception:
            inspect(directory, 'unreadable record directory')
            return []

    try:
        worktree_paths = {resolve(field[len('worktree '):])
                          for field in recovery_git(repo, 'worktree', 'list', '--porcelain', '-z').split('\0')
                          if field.startswith('worktree ')}
    except Exception:
        worktree_paths = None
        inspect(common / 'worktrees', 'Git worktree inventory unavailable; do not move directories')

    def valid_run(run):
        return isinstance(run, str) and re.fullmatch(r'[a-f0-9]{32}', run)

    def absent(pid, group=False):
        if type(pid) is not int or pid <= 0:
            return False
        try:
            (os.killpg if group else os.kill)(pid, 0)
        except ProcessLookupError:
            return True
        except (OverflowError, ValueError):
            inspect(root / ('processes' if group else 'leases.json'), 'process identity out of range; liveness uncertain')
        except OSError:
            pass
        except Exception:
            inspect(root / ('processes' if group else 'leases.json'), 'process liveness unavailable; inspect before clearing ownership')
        return False

    leases = record(root / 'leases.json', {})
    leases_ok = leases is not None
    leases = leases or {}
    valid_leases = {}
    for resource, owner in leases.items():
        try:
            if (not resource.startswith(('issue:', 'workspace:')) or not isinstance(owner, dict)
                    or not valid_run(owner.get('run_id')) or type(owner.get('pid')) is not int or owner['pid'] <= 0):
                raise ValueError('invalid lease identity')
            if resource.startswith('workspace:'):
                workspace = resource[len('workspace:'):]
                if not Path(workspace).is_absolute():
                    raise ValueError('relative workspace')
                resolve(workspace)
            valid_leases[resource] = owner
        except Exception:
            inspect(root / 'leases.json', 'invalid lease entry ' + resource)
            leases_ok = False
    owner = valid_leases.get('issue:' + issue)
    if owner:
        runs.add(owner['run_id'])
    holds = []
    notes = []
    for kind in ('process-holds', 'preserved'):
        for path in records(root / kind):
            with unit(path):
                value = record(path)
                if value is None:
                    continue
                ticket = value.get('issue')
                if isinstance(ticket, str) and ticket != issue:
                    continue
                run, workspace = value.get('run_id'), value.get('workspace')
                if (ticket != issue or not valid_run(run) or not isinstance(workspace, str)
                        or not Path(workspace).is_absolute()):
                    inspect(path, 'ticket, run or workspace identity unavailable')
                    continue
                workspace = resolve(workspace)
                runs.add(run)
                workspaces.setdefault(workspace, []).append(value)
                (holds if kind == 'process-holds' else notes).append((path, value))
    foreign_runs = {owner['run_id'] for resource, owner in valid_leases.items()
                    if resource.startswith('issue:') and resource != 'issue:' + issue}
    conflicting_runs = runs & foreign_runs
    if conflicting_runs:
        inspect(root / 'leases.json', 'ticket identity conflicts with preservation or hold records; do not release')
    runs -= conflicting_runs
    for resource, owner in valid_leases.items():
        if resource.startswith('workspace:') and owner['run_id'] in runs:
            with unit(root / 'leases.json'):
                workspace = Path(resource[len('workspace:'):])
                if workspace.is_absolute():
                    workspaces.setdefault(resolve(workspace), [])
                else:
                    inspect(root / 'leases.json', 'workspace identity is relative')

    # Current workspace ownership wins over historical preservation notes.
    live_runs = {v['run_id'] for v in valid_leases.values() if not absent(v['pid'])}
    process_ok = {}
    for run in sorted(runs):
        path = root / 'processes' / (run + '.json')
        process_ok[run] = False
        with unit(path):
            value = record(path, {})
            groups = value.get('groups', []) if value is not None else None
            if not isinstance(groups, list) or any(type(g) is not int or g <= 0 for g in groups):
                if value is not None:
                    inspect(path, 'invalid process groups; release prerequisite unavailable')
                process_ok[run] = False
            else:
                process_ok[run] = all(absent(g, group=True) for g in groups)
                if not process_ok[run]:
                    live_runs.add(run)
    for path, hold in holds:
        with unit(path):
            run = hold['run_id']
            if run in conflicting_runs:
                inspect(path, 'ticket identity conflicts with current lease; do not clear')
                continue
            current = valid_leases.get('workspace:' + str(resolve(hold['workspace'])))
            if run in live_runs or (current and current['run_id'] in live_runs):
                continue
            if current and current['run_id'] != run:
                inspect(Path(hold['workspace']), 'current workspace ownership differs; inspect in place')
                continue
            owners = [v for v in valid_leases.values() if v['run_id'] == run]
            steps['hold'].append('Process hold: ' + display(path))
            if leases_ok and owners and all(absent(v['pid']) for v in owners) and process_ok.get(run):
                steps['hold'].append('  After inspecting and stopping every writer: rm -- ' + quote(str(path)))
            else:
                steps['hold'].append('  Inspect: ' + display(path) + ' (writer ownership cannot be proven stopped)')
    for run in sorted(runs - live_runs):
        owners = [v for v in valid_leases.values() if v['run_id'] == run]
        if not owners:
            continue
        steps['lease'].append('Run lease: ' + display(root / 'leases.json') + ' (run ' + run + ')')
        if leases_ok and process_ok.get(run):
            steps['lease'].append('  After clearing holds and confirming all writers stopped: python3 '
                                  + quote(str(SCRIPTS / 'bureau-runtime.py')) + ' --repo ' + quote(str(repo))
                                  + ' release ' + quote(run))
        else:
            steps['lease'].append('  Inspect: ' + display(root / 'processes' / (run + '.json'))
                                  + ' and ' + display(root / 'leases.json') + ' before release')

    for path, evidence in sorted(workspaces.items()):
        with unit(path, 'workspace evidence unavailable; do not move'):
            if any(v['run_id'] in conflicting_runs for v in evidence):
                continue
            current = valid_leases.get('workspace:' + str(path))
            if current and current['run_id'] in live_runs:
                continue
            if current and current['run_id'] not in runs:
                inspect(path, 'current workspace ownership differs; inspect in place')
                continue
            if any(v['run_id'] in live_runs for v in evidence):
                continue
            key = hashlib.sha256(str(path).encode()).hexdigest()
            marker = root / 'workers' / key
            command = 'git -C ' + quote(str(path))
            destination = str(path) + '.saved-' + key[:12]
            if not path.is_dir():
                if path.exists(): inspect(path, 'workspace is not a directory')
                continue
            plain = False
            try:
                top = resolve(recovery_git(path, 'rev-parse', '--show-toplevel'))
                own_common = resolve(path / recovery_git(path, 'rev-parse', '--git-common-dir'))
                gitdir = resolve(recovery_git(path, 'rev-parse', '--absolute-git-dir'))
                if top != path:
                    # Enclosed directories need both proofs. A ValueError never
                    # establishes that a directory is safe to move.
                    relative = str(path.relative_to(top))
                    tracked = recovery_git(top, 'ls-files', '--cached', '-z', '--', ':(literal)' + relative)
                    recovery_git(top, 'check-ignore', '--quiet', '--', relative)
                    plain = not tracked
            except subprocess.CalledProcessError as exc:
                plain = 'not a git repository' in (exc.stderr or '')
                top = None
            if plain or top != path:
                protected = {repo, common, resolve(Path.home()), Path('/')}
                if worktree_paths is not None:
                    protected.update(worktree_paths)
                safe = not any(path == anchor or path in anchor.parents for anchor in protected)
                if (plain and safe and leases_ok and worktree_paths is not None
                        and not os.path.lexists(path / '.git') and not marker.exists() and not marker.is_symlink()):
                    steps['worktree'] += ['Unregistered worktree directory (non-Git): ' + display(path),
                                          '  After inspecting and saving files, use an unused destination: test ! -e '
                                          + quote(destination) + ' && test ! -L ' + quote(destination)
                                          + ' && mv -- ' + quote(path) + ' ' + quote(destination)]
                else:
                    inspect(path, 'workspace Git identity unavailable or directory is protected; do not move')
                continue
            if own_common != common:
                steps['worktree'].append('Foreign checkout: ' + display(path) + '; inspect in place; do not move')
                continue
            primary = gitdir == common
            if primary:
                steps['worktree'].append('Primary checkout: ' + display(path) + '; inspect in place; do not move')
            try:
                head = recovery_git(path, 'rev-parse', '--verify', 'HEAD')
                branch = recovery_git(path, 'branch', '--show-current')
                dirty = recovery_git(path, 'status', '--porcelain', '--untracked-files=all')
                # Mirror the existing review-checkpoint identity/cleanliness proof.
                checkpoint = record(root / 'review-checkpoints' / (key + '.json'), {})
                clean_checkpoint = (not branch and not dirty and checkpoint and checkpoint.get('head') == head
                                    and checkpoint.get('git_dir') == str(gitdir) and any(
                                        n.get('reason') == 'review-checkpoint' and n.get('issue') == issue
                                        and n.get('branch') and note_path == root / 'preserved' / (key + '.json')
                                        and resolve(n['workspace']) == path
                                        for note_path, n in notes))
                related_hold = any(resolve(h['workspace']) == path for _, h in holds)
                if clean_checkpoint and not current and not related_hold:
                    continue
                refs = ['HEAD']
                for note_record in evidence:
                    saved_branch = note_record.get('reset_branch') or note_record.get('branch')
                    if isinstance(saved_branch, str) and saved_branch:
                        try:
                            refs.append(recovery_git(path, 'rev-parse', '--verify', 'refs/heads/' + saved_branch))
                        except (OSError, subprocess.SubprocessError):
                            inspect(path, 'preserved branch unavailable: ' + display(saved_branch))
                merges = recovery_git(path, 'log', '--merges', '--no-show-signature', '-z', '--format=%H%x00%s',
                                      *refs, '--not', '--remotes', '--')
                if merges:
                    # NUL framing keeps decoded CR/newline characters inside a
                    # subject. Validate every SHA before adding any guidance.
                    fields = merges.split('\0')
                    if fields[-1] != '' or len(fields) % 2 != 1:
                        raise ValueError('invalid merge inventory')
                    entries = list(zip(fields[0:-1:2], fields[1:-1:2]))
                    if any(not re.fullmatch(r'[0-9a-f]{40,64}', sha) for sha, _ in entries):
                        raise ValueError('invalid merge object ID')
                    steps['commit'].append('Unpublished local merge commit: ' + display(path))
                    steps['commit'].extend('  ' + sha + ' ' + display(subject) for sha, subject in entries)
                    for sha in dict.fromkeys(sha for sha, _ in entries):
                        saved = 'bureau-recovered-' + sha
                        steps['commit'] += ['  Save merge history: ' + command + ' branch ' + saved + ' ' + sha,
                                            '  After inspection, publish: ' + command + ' push origin refs/heads/'
                                            + saved + ':refs/heads/' + saved]
                if marker.exists() or marker.is_symlink():
                    try:
                        if read_regular(marker).strip() != str(gitdir):
                            raise ValueError('worker identity mismatch')
                    except (OSError, ValueError):
                        inspect(marker, 'worker registration unavailable or mismatched; do not move')
                    continue
                if not primary and not leases_ok:
                    steps['worktree'] += ['Unregistered worktree: ' + display(path),
                                          '  Inspect: ' + display(root / 'leases.json') + ' before moving; ownership is uncertain']
                    continue
                if not primary:
                    steps['worktree'] += ['Unregistered worktree: ' + display(path),
                                          '  Inspect and save partial files, including ignored files: ' + command + ' status --short --ignored',
                                          '  Save tracked and untracked files: ' + command + ' stash push --include-untracked --message bureau-recovered',
                                          '  After saving files and commits, use an unused destination: git -C ' + quote(str(repo))
                                          + ' worktree move ' + quote(str(path)) + ' ' + quote(destination),
                                          '  Release its branch after moving: git -C ' + quote(destination) + ' checkout --detach']
            except (OSError, ValueError, subprocess.SubprocessError):
                inspect(path, 'workspace evidence unavailable; do not move')
    print('Save partial work first, including untracked and ignored files.')
    print('Inspect and stop all writers manually. Clear in order: hold, lease, merge commit, worktree. This report takes no lock and may race with writers; recheck every command before use.')
    lines = [line for kind in ('hold', 'lease', 'commit', 'worktree') for line in steps[kind]]
    print('\n'.join(lines + failures) if lines or failures else 'No leftovers found for ticket ' + issue + '.')


def resume_steps(store, repo, run, workspace, rerun):
    """The operator's way back after an interrupted run, as (text, [commands],
    note) steps: release the run, drop or replace its preserved worktree, rerun.
    Releasing alone is not enough: the worktree lost its disposable-worker
    registration, and reset_worktree refuses it with exit 21."""
    runtime = os.path.relpath(SCRIPTS / 'bureau-runtime.py', repo)
    if runtime.startswith('..'):
        runtime = str(SCRIPTS / 'bureau-runtime.py')
    runtime = 'python3 ' + shlex.quote(runtime)
    steps = []
    if run:
        steps.append(('Check that no process of run ' + run + ' is left (`' + runtime + ' status`), then release its ownership:',
                      [runtime + ' release ' + run], ''))
    path = Path(workspace) if workspace else None
    if linked_worktree(store, path):
        steps.append(branch_step(path, 'Or keep the worktree and rerun with a new one instead (`shepherd.sh --worktree DIR`): '
                                 'a rerun on this worktree stops with exit 21 until it is dropped.'))
    steps.append((rerun, [], ''))
    return steps


def render_steps(steps, markdown=False):
    lines = []
    for number, (text, commands, note) in enumerate(steps, 1):
        lines.append(('' if markdown else '    ') + str(number) + '. ' + text)
        if commands and markdown:
            lines += ['   ```sh'] + ['   ' + command for command in commands] + ['   ```']
        elif commands:
            lines += ['         ' + command for command in commands]
        if note:
            lines.append(('   ' if markdown else '       ') + note)
    return '\n'.join(lines)


def interrupted_message(store, repo, run, issue, workspace):
    head = 'Interrupted Bureau run ' + run + (' (' + issue + ')' if issue else '') + ': work preserved, nothing was reset or deleted.'
    if workspace and linked_worktree(store, Path(workspace)):
        head += ('\n  Worktree: ' + workspace + ' (its disposable-worker registration was removed, so no rerun resets it)')
    steps = resume_steps(store, repo, run, workspace, 'Rerun the shepherd or the stage.')
    return head + '\n  To resume, from ' + str(repo) + ':\n' + render_steps(steps)


def report_conflict(repo, store, args, exc):
    """A claim that another run holds. A live holder is working: say who and
    write nothing. A holder that is gone (interrupted, or its process no longer
    runs) leaves the ticket stuck until a human releases it: print the steps and
    leave them on the holder's ticket with needs-human, once (the queue skips a
    labelled ticket instead of hitting the same conflict on every pick)."""
    try:
        detail = json.loads(str(exc))
    except ValueError:
        return
    prior, resource = detail.get('owner') or {}, detail.get('resource', '')
    holder = prior.get('run_id')
    if not holder:
        return
    gone = None
    if prior.get('interrupted'):
        gone = 'was interrupted'
    elif prior.get('pid'):
        try: os.kill(prior['pid'], 0)
        except ProcessLookupError: gone = 'lost its process (pid ' + str(prior['pid']) + ')'
        except PermissionError: pass
    if not gone:
        note(resource + ' is held by run ' + holder + ' (' + str(prior.get('owner')) + '), which is still active: '
             'wait for it or stop it; nothing was written.')
        return
    leases = read(store.leases, {})
    issue, workspace = held_issue(leases, holder), held_workspace(leases, holder)
    rerun = 'Remove `needs-human` from ' + (issue or 'the ticket') + ' and rerun.'
    steps = resume_steps(store, repo, holder, workspace, rerun)
    why = resource + ' is held by run ' + holder + ', which ' + gone + '; no new run can start until it is released.'
    note(why + '\n  To resume, from ' + str(repo) + ':\n' + render_steps(steps) + '\n' + recovery_pointer(repo, issue))
    if not issue:
        return
    stage = Path(args.entry or 'exec').name
    stage = stage[:-len('-pipeline.sh')] if stage.endswith('-pipeline.sh') else stage[:-3] if stage.endswith('.sh') else stage
    body = ('🛑 Bureau halt (exit 21, ownership-conflict) in `' + stage + '`: ' + why.replace(resource, '`' + resource + '`', 1)
            + ('\n\nWorktree: `' + workspace + '`' if workspace else '')
            + '\n\nTo resume, from `' + str(repo) + '`:\n\n' + render_steps(steps, markdown=True))
    try:
        shell(repo, 'bureau_ownership_trace', issue, stage, workspace or '', body)
    except (OSError, subprocess.CalledProcessError) as error:
        note('bureau: could not leave the halt on ' + issue + ' (' + str(error) + ')')


def shell(repo, function, *args, timeout=None, environ=None):
    # Fixed helper names and positional arguments; never interpolate issue prose into shell code.
    # .env is read like every stage reads it (bureau_load_env in bureau-env.sh): parsed, never run
    # as shell code, the three secrets kept as unexported shell variables for the helper's own
    # Linear request (curl gets the key on stdin), so the processes this bash starts lack them.
    script = '''source "$1/bureau-config.sh"
if [ -f "${BUREAU_ENV_FILE:-}" ]; then bureau_load_env --export "$BUREAU_ENV_FILE"; fi
shift
"$@"
'''
    helper = ['bash', '-e', '-c', script, 'bureau', str(SCRIPTS), function, *args]
    if timeout is None:
        return subprocess.check_output(helper, cwd=repo, text=True, env=environ).strip()
    child = subprocess.Popen(helper, cwd=repo, text=True, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, start_new_session=True, env=environ)
    try:
        output, _ = child.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            signal_group(child, signal.SIGKILL)
            child.communicate(timeout=1)
        except (OSError, subprocess.TimeoutExpired) as exc:
            note('bureau: timed-out helper termination uncertain: ' + str(exc))
        finally:
            if child.stdout is not None: child.stdout.close()
        raise
    if child.returncode: raise subprocess.CalledProcessError(child.returncode, helper)
    return output.strip()


def issue_snapshot(repo, issue):
    value = json.loads(shell(repo, 'bureau_issue_snapshot', issue))
    if not value.get('id') or not value.get('state', {}).get('id'):
        raise ValueError('Linear issue snapshot is missing identity/state')
    return value


def enabled(config, stage):
    value = config.get('agents', {}).get(stage, False)
    if isinstance(value, str): return value not in ('false', 'null')
    return value.get('enabled', True) if isinstance(value, dict) else bool(value)


def canonical_branch(comments):
    for comment in comments:
        first = comment.get('body', '').split('\n')[0]
        match = re.fullmatch(r'<!-- bureau-branch: ([^ ]+) -->\s*', first)
        if match: return match.group(1)
    return None


def implementation_context(repo, issue, expected='', retry=''):
    try:
        value = json.loads(shell(repo, 'bureau_implementation_context', issue, expected, retry))
        if not isinstance(value['branch'], str) or not isinstance(value['text'], str) or 'hold_id' not in value:
            raise ValueError('invalid implementation context')
        return value
    except subprocess.CalledProcessError as exc:
        raise AdmissionStop(25 if exc.returncode == 25 else 24) from exc
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise AdmissionStop(24) from exc


def stage_context(repo, stage, issue, run, config):
    paths = ['AGENTS.md', 'CLAUDE.md', 'SPEC.md', '.specify/memory/constitution.md', 'LESSONS.md']
    return dict(version=1, run_id=run, issue=issue['identifier'], stage=stage,
                workspace=str(repo), head=git(repo, 'rev-parse', 'HEAD'),
                branch=git(repo, 'branch', '--show-current'), state=issue['state'],
                issue_detail=issue, config=str(config_for(repo)),
                context=[p for p in paths if (repo / p).is_file()],
                specs_dir=config.get('repo', {}).get('specs_dir', 'specs'),
                protocol=str(SCRIPTS / 'bureau-stage.md'))


def feature_directory(repo, record):
    """Bind spec results to the prepared ticket, never a supplied artifact."""
    specs = repo / record['specs_dir']
    if specs.is_symlink() or repo not in specs.resolve().parents:
        raise ValueError('specs_dir must be inside the prepared workspace')
    branch = record.get('canonical_branch')
    if branch:
        prepared = record.get('feature_directory')
        if prepared:
            path = Path(prepared)
        else:
            relative = shell(repo, 'bureau_spec_dir_for_branch', branch).strip()
            if not relative: raise ValueError('prepared issue canonical feature directory is missing or ambiguous')
            path = repo / relative
    else:
        branch = record['branch']
        if not re.fullmatch(r'[0-9]+-' + re.escape(record['issue'].lower()), branch or ''):
            branch = git(repo, 'branch', '--show-current')
        if not re.fullmatch(r'[0-9]+-' + re.escape(record['issue'].lower()), branch or ''):
            raise ValueError('spec completion requires the prepared issue canonical feature branch')
        # A newly created app feature must also honor an existing reservation.
        numbers = read(common_for(repo) / 'bureau/spec-numbers.json', {})
        if record['issue'] in numbers and int(branch.split('-', 1)[0]) != numbers[record['issue']]:
            raise ValueError('spec branch differs from the prepared issue reservation')
        path = specs / branch
    if path.is_symlink() or path.resolve().parent != specs.resolve():
        raise ValueError('canonical feature directory must be an unlinked direct child of specs_dir')
    prepared = record.get('feature_directory')
    if prepared and path.resolve() != Path(prepared):
        raise Conflict('Canonical feature directory changed since prepare')
    return path.resolve()


def prepare(repo, args, store):
    config = read(config_for(repo))
    snapshot = issue_snapshot(repo, args.issue)
    states = config['linear']['teams'][0]['states']
    expected = states.get(STAGES[args.stage][0])
    if not expected or snapshot['state']['id'] != expected:
        raise Conflict('Issue is not in the configured entry state for ' + args.stage)
    decision = implementation_context(repo, args.issue) if args.stage == 'implement' else None
    branch = git(repo, 'branch', '--show-current')
    canonical = (decision['branch'] or None) if decision is not None else canonical_branch(json.loads(shell(repo, 'get_issue_comments', args.issue)))
    if canonical and branch != canonical:
        raise Conflict('Attach the canonical issue branch before preparing: ' + canonical)
    if args.stage != 'spec' and (not branch or branch in ('main', 'master')):
        raise Conflict('Attach the issue branch before preparing this stage')
    if args.stage in ('implement', 'copy', 'qa'):
        overlap(repo, 'admit', args.issue, branch, '--local')
    run = uuid.uuid4().hex
    store.claim(args.issue, repo, run, args.owner)
    try:
        # A checkout adopted by an app task ceases to be a disposable worker.
        key = hashlib.sha256(str(repo).encode()).hexdigest()
        with store.guard():
            (store.root / 'workers' / key).unlink(missing_ok=True)
            (store.root / 'preserved' / (key + '.json')).unlink(missing_ok=True)
        context = stage_context(repo, args.stage, snapshot, run, config)
        if decision is not None:
            context['implementation_answers'] = decision
        context.update(canonical_branch=canonical, status='prepared', allow_merge=args.allow_merge, owner=args.owner,
                       config_hash=hashlib.sha256(config_for(repo).read_bytes()).hexdigest())
        if args.stage in ('spec', 'spec_review') and (canonical or re.fullmatch(r'[0-9]+-' + re.escape(args.issue.lower()), branch)):
            context['feature_directory'] = str(feature_directory(repo, context))
        save(store.root / 'runs' / (run + '.json'), context)
    except BaseException:
        store.release(run)
        raise
    print(json.dumps(context, indent=2))


def validate_result(repo, record, result):
    for key in ('run_id', 'stage'):
        if result.get(key) != record[key]:
            raise ValueError('result ' + key + ' does not match the prepared stage')
    if result.get('outcome') not in ('complete', 'partial', 'blocked') or not isinstance(result.get('summary'), str):
        raise ValueError('result requires outcome complete|partial|blocked and summary')
    if result.get('head') != git(repo, 'rev-parse', 'HEAD'):
        raise Conflict('Result head is stale')
    if record['stage'] == 'code_review' and result['head'] != record['head']:
        raise Conflict('Review head changed after prepare; prepare a fresh review')
    if result['outcome'] != 'complete':
        return
    artifacts = result.get('artifacts', [])
    if not isinstance(artifacts, list):
        raise ValueError('artifacts must be paths')
    for relative in artifacts:
        path = (repo / relative).resolve()
        if repo not in path.parents or not path.is_file():
            raise ValueError('artifact must exist inside the workspace: ' + relative)
    if record['stage'] == 'spec':
        if not {'spec.md', 'plan.md', 'tasks.md'} <= {Path(p).name for p in artifacts}:
            raise ValueError('spec completion requires spec.md, plan.md, tasks.md')
        specs = (repo / record['specs_dir']).resolve()
        folders = {(repo / p).resolve().parent for p in artifacts if Path(p).name in ('spec.md','plan.md','tasks.md')}
        if len(folders) != 1 or specs not in next(iter(folders)).parents:
            raise ValueError('spec artifacts must share one feature folder inside specs_dir')
    if record['stage'] in ('spec', 'spec_review'):
        spec_files = [repo / p for p in artifacts if Path(p).name == 'spec.md']
        if len(spec_files) != 1:
            raise ValueError('spec/spec_review completion requires one spec.md artifact')
        expected = feature_directory(repo, record)
        if spec_files[0].is_symlink() or spec_files[0].resolve() != expected / 'spec.md':
            raise ValueError('spec.md must belong to the prepared issue canonical feature directory: ' + str(expected))
        error = s.governance_error(spec_files[0])
        if error: raise ValueError(error)
    if record['stage'] in ('implement', 'qa'):
        tests = result.get('tests')
        if not isinstance(tests, list) or not tests or any(
                not isinstance(t, dict) or not t.get('command') or type(t.get('exit_code')) is not int or t['exit_code'] != 0 for t in tests):
            raise ValueError('completion requires successful test evidence')
    if record['stage'] == 'code_review' and result.get('verdict') not in ('APPROVE', 'REQUEST_CHANGES', 'BLOCK'):
        raise ValueError('review requires a recognized verdict')


def finish(repo, args, store):
    path = store.root / 'runs' / (args.run + '.json')
    record = read(path)
    if not record or record['workspace'] != str(repo):
        raise ValueError('unknown run or wrong workspace')
    result = read(Path(args.result))
    if not isinstance(result, dict):
        raise ValueError('result must be a JSON object')
    digest = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    if record['status'] == 'finished':
        if record['result_hash'] != digest:
            raise Conflict('Run already finished with a different result')
        store.release(args.run)
        print(json.dumps(record, indent=2)); return
    if record.get('pending_hash') and record['pending_hash'] != digest:
        raise Conflict('Run already has a pending finish with a different result')
    store.assert_owner(record['issue'], repo, args.run)
    validate_result(repo, record, result)
    config = read(config_for(repo))
    if record['config_hash'] != hashlib.sha256(config_for(repo).read_bytes()).hexdigest():
        raise Conflict('Configuration changed since prepare; preserve the work, run '
                       f'`python3 scripts/bureau-runtime.py release {args.run}`, then '
                       f'`python3 scripts/bureau-runtime.py prepare {record["issue"]} {record["stage"]}` '
                       'again and regenerate the result with the new run_id')
    states = config['linear']['teams'][0]['states']
    current = issue_snapshot(repo, record['issue'])
    target = STAGES[record['stage']][1]
    if record['stage'] == 'spec_review':
        labels = {item['name'] for item in current.get('labels', {}).get('nodes', [])}
        configured_labels = config['linear'].get('labels', {})
        ux_label = configured_labels.get('needs_ux', {}).get('name', 'needs-ux')
        copy_label = configured_labels.get('needs_copy', {}).get('name', 'needs-copy')
        if ux_label in labels and enabled(config, 'ux') and states.get('design'):
            target = 'design'
        elif copy_label in labels and enabled(config, 'copy') and states.get('copy'):
            target = 'copy'
    if record['stage'] == 'implement' and enabled(config, 'qa') and states.get('qa'):
        target = 'qa'
    if record['stage'] == 'code_review':
        target = 'build' if result.get('verdict') == 'REQUEST_CHANGES' else None
        if result.get('verdict') == 'APPROVE' and record['allow_merge'] and states.get('merge'):
            target = 'merge'
    if result['outcome'] != 'complete':
        target = None
    target_id = record.get('target_state') if record.get('pending_hash') else (states.get(target) if target else record['state']['id'])
    if not target_id:
        raise ValueError('Missing configured target state: ' + str(target))
    if current['state']['id'] != record['state']['id']:
        if record.get('pending_hash') != digest or current['state']['id'] != target_id:
            raise Conflict('Issue state changed since prepare; result cannot advance it')
    branch = git(repo, 'branch', '--show-current')
    comments = json.loads(shell(repo, 'get_issue_comments', record['issue']))
    canonical = canonical_branch(comments)
    if record['stage'] == 'implement':
        decision = record.get('implementation_answers')
        if decision is None: raise AdmissionStop(24)  # drain drivers prepared before the upgrade
        current_decision = implementation_context(repo, record['issue'], json.dumps([decision['branch'], decision['hold_id']]),
                                                  args.run if result['outcome'] == 'blocked' else '')
        canonical = current_decision['branch'] or None
    if canonical and canonical != branch:
        raise Conflict('Canonical issue branch changed or does not match this checkout')
    if record.get('canonical_branch') and canonical != record.get('canonical_branch'):
        raise Conflict('Canonical issue branch changed since prepare')
    if record['stage'] != 'spec' and branch != record['branch']:
        raise Conflict('Checkout branch changed since prepare')
    if result['outcome'] == 'complete' and (not branch or branch in ('main', 'master')):
        raise Conflict('Create or resume the issue branch before finishing a stage')
    if result['outcome'] == 'complete' and record['stage'] == 'spec':
        overlap(repo, 'record', record['issue'], branch, str(feature_directory(repo, record) / 'tasks.md'), run=args.run)
    if target in ('build', 'copy', 'qa') and target_id != current['state']['id']:
        overlap(repo, 'admit', record['issue'], branch, '--local', run=args.run)
    record.update(pending_hash=digest, target_state=target_id)
    save(path, record)
    marker = '<!-- bureau-run: ' + args.run + ' -->'
    if result['outcome'] == 'blocked' or (record['stage'] == 'code_review' and result.get('verdict') == 'BLOCK'):
        label = config['linear'].get('labels', {}).get('needs_human', {}).get('name', 'needs-human')
        if label not in {item['name'] for item in current.get('labels', {}).get('nodes', [])}:
            shell(repo, 'add_issue_label', record['issue'], label)
    decision_hold = record['stage'] == 'implement' and result['outcome'] == 'blocked'
    if decision_hold or not any(marker in c.get('body', '') for c in comments):
        body = (('<!-- bureau-branch: ' + branch + ' -->\n') if branch and branch not in ('main','master') else '') + marker + '\n' + result['summary']
        if result.get('verdict'):
            body += '\nVERDICT: ' + result['verdict']
        if decision_hold:
            try:
                shell(repo, 'post_implementation_hold', record['issue'], branch, body, args.run)
            except subprocess.CalledProcessError as exc:
                raise AdmissionStop(24) from exc
        else:
            shell(repo, 'post_comment', record['issue'], body)
    if target_id != current['state']['id']:
        if config.get('agents', {}).get('file_overlap_gate', False) is not False:
            try:
                shell(repo, 'move_issue', record['issue'], target_id,
                      environ={**os.environ, 'BUREAU_RUN_ID': args.run})
            except subprocess.CalledProcessError as exc:
                raise AdmissionStop(exc.returncode) from exc
        else:
            shell(repo, 'move_issue', record['issue'], target_id)
    record.update(status='finished', result_hash=digest, result=result)
    save(path, record)
    store.release(args.run)
    print(json.dumps(record, indent=2))


def stop_grace(depth):
    """Seconds a runtime waits for its child after forwarding a signal, before
    it kills the child's process group. The wrappers of one run nest (shepherd
    → worker → stage), and an outer kill of the inner wrapper's group also takes
    the inner runtime with it, before that one killed its own child: a stage
    that ignored the signal then ran on. So each level waits one step (5 s,
    BUREAU_STOP_GRACE_SECONDS) longer than the level inside it: 20 s at the
    top, 15, 10, then 5 s from the fourth level on."""
    unit = os.environ.get('BUREAU_STOP_GRACE_SECONDS', '')
    unit = int(unit) if unit.isdigit() and 1 <= int(unit) <= 600 else 5
    return unit * (4 - min(depth, 3))


def execute(repo, args, store):
    inherited = bool(os.environ.get('BUREAU_RUN_ID'))
    depth = os.environ.get('BUREAU_RUN_DEPTH', '')
    depth = int(depth) if inherited and depth.isdigit() else 0
    run = os.environ.get('BUREAU_RUN_ID') or uuid.uuid4().hex
    if not re.fullmatch(r'[a-f0-9]{32}', run):
        raise ValueError('BUREAU_RUN_ID must be a 32-character run ID')
    workspace = Path(args.workspace or repo).resolve()
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not command:
        raise ValueError('exec requires a command')
    child = None
    interrupted = None
    resources = []
    code = 1
    evidence = e.Store(store.root)
    entry = Path(args.entry or command[0]).name
    pipeline = next((Path(part).name for part in command if part.endswith('-pipeline.sh')), entry)
    stage = pipeline.removesuffix('-pipeline.sh').replace('-', '_')
    phase = 'worker' if entry == 'bureau-worker.sh' else ('stage' if entry.endswith('-pipeline.sh') else 'driver')
    attempt = None
    dispatch_path = None
    dispatch_record = None
    evidence_disabled = os.environ.get('BUREAU_SPEC_CHECKPOINTS_DISABLED', '')

    def signal_child(signum):
        if child is not None:
            try: signal_group(child, signum)
            except OSError as exc:
                # The stop is already latched. Keep ownership interrupted and
                # report uncertainty rather than throwing out of the handler.
                note('bureau: run termination uncertain: ' + str(exc))

    def stop(signum, frame):
        nonlocal interrupted
        # A hang-up stops the run like SIGTERM, and the child gets SIGTERM: it
        # runs in a session of its own, without the terminal, where a hang-up
        # can be ignored or mean "reload" (a dev server, a daemon).
        if signum == signal.SIGHUP: signum = signal.SIGTERM
        # Record cancellation even if it arrives during Popen, before the child
        # handle is assigned. Raising here can orphan that just-created process.
        interrupted = signum
        signal_child(signum)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    # Closing the terminal, the ssh connection or the tmux session sends SIGHUP
    # to the wrapper in front, the only one of the run on that terminal (each
    # child starts a session of its own). Untrapped, it ended that wrapper alone
    # and the run went on without it. A run started under nohup (SIGHUP already
    # ignored) is meant to outlive its terminal and keeps ignoring it.
    if signal.getsignal(signal.SIGHUP) != signal.SIG_IGN:
        signal.signal(signal.SIGHUP, stop)
    try:
        # Only the outer dispatcher lane owns this journal. Nested workers and
        # stages share the environment but cannot publish a terminal lane result.
        launch = os.environ.get('BUREAU_DISPATCH_ATTEMPT_ID')
        if not inherited and os.environ.get('BUREAU_DISPATCH_LANE') == '1' and launch:
            if not re.fullmatch(r'[a-f0-9]{32}', launch): raise ValueError('invalid dispatch attempt')
            dispatch_path = store.root / 'dispatch-lanes' / (launch + '.json')
            record = read(dispatch_path)
            if not record or record.get('attempt') != launch or record.get('issue') != args.issue or record.get('workspace') != str(workspace):
                raise ValueError('dispatch launch identity does not match this lane')
            dispatch_record = dict(record, run_id=run)
            save(dispatch_path, dispatch_record)
        begun = e.observe(evidence.begin_run, run, args.issue, repo, evidence_head(repo))
        attempt = e.observe(evidence.begin_attempt, run, args.issue, stage, phase, workspace,
                            evidence_head(workspace), os.environ.get('BUREAU_STAGE_ATTEMPT_ID'))
        if begun is None or attempt is None:
            evidence_disabled = '1'
            if stage == 'spec' and args.issue:
                e.observe(s.disable_reuse, repo, args.issue)
        # Provider identity remains usable even when the optional manifest is unavailable.
        attempt = attempt or uuid.uuid4().hex
        # Admission precedes ownership/reset so legacy unstarted Build tickets
        # cannot manufacture mutual writer holds merely by being picked.
        implementation_route = stage == 'implement'
        # Dispatcher lanes enter here directly; the re-entered Shepherd skips
        # its shell startup gate. Ordinary Shepherd starts already checked it.
        if args.issue and entry == 'shepherd.sh' and not inherited and os.environ.get('BUREAU_DISPATCH_LANE') == '1':
            config = read(config_for(repo))
            implementation_route = issue_snapshot(repo, args.issue)['state']['id'] == config['linear']['teams'][0]['states'].get('build')
            if implementation_route and '--respect-config' in command and not enabled(config, 'implement'):
                raise AdmissionStop(20)
        decision = implementation_context(repo, args.issue) if args.issue and implementation_route else None
        overlap_enabled = read(config_for(repo)).get('agents', {}).get('file_overlap_gate', False)
        if overlap_enabled is not False and args.issue:
            preflight = stage in ('implement', 'copy', 'qa')
            if entry == 'shepherd.sh':
                preflight = issue_snapshot(repo, args.issue)['state']['id'] == read(config_for(repo))['linear']['teams'][0]['states'].get('build')
            if preflight:
                branch = decision['branch'] if decision is not None else shell(repo, 'get_issue_branch', args.issue)
                try:
                    overlap(repo, 'admit', args.issue, branch, run=run)
                except AdmissionStop as exc:
                    if entry != 'shepherd.sh' or exc.code != 29 or os.environ.get('BUREAU_DISPATCH_LANE') == '1':
                        code = exc.code
                        return code
                    # A known queued driver may poll without becoming a file
                    # holder. Its workers still gate before ownership/reset.
        try:
            resources = store.claim(args.issue, workspace, run, 'background', os.getpid())
        except Conflict as exc:
            # A cancelled run writes nothing, not even the halt of a conflict.
            if interrupted:
                code = 130; return code
            note('bureau conflict: ' + str(exc))
            try:
                report_conflict(repo, store, args, exc)
            except Exception as error:  # the exit code is the protocol; the halt is help
                note('bureau: could not report the conflict (' + repr(error) + ')')
            code = 21; return code
        if interrupted:
            code = 130; return code
        child = store.spawn(run, command, repo, env={**os.environ, 'BUREAU_RUN_ID': run, 'BUREAU_RUN_DEPTH': str(depth + 1), 'BUREAU_ACTIVE_ENTRY': args.entry or '',
                 'BUREAU_STAGE_ATTEMPT_ID': attempt or '', 'BUREAU_CURRENT_ISSUE': args.issue, 'BUREAU_CONFIG': str(config_for(repo)),
                 'BUREAU_SPEC_CHECKPOINTS_DISABLED': evidence_disabled,
                 'BUREAU_TICKET_CONTROL_DIR': str(store.root / 'ticket-control' / run)})
        if interrupted: signal_child(interrupted)
        # A continuous dispatcher waits for the first real stage to settle its
        # startup admission before taking another queue snapshot. This marker
        # belongs to this launch only; it carries no process ID or authority.
        ready = os.environ.get('BUREAU_DISPATCH_READY_FILE')
        if ready and phase == 'stage' and not interrupted:
            try: Path(ready).touch()
            except OSError:
                # This child already owns its lease. A failed observational
                # marker must never release it while the child can still write.
                try: os.write(2, b'bureau: WARN: dispatch startup marker unavailable; retaining serialized startup\n')
                except OSError: pass
        while True:
            try:
                code = child.wait(timeout=.2)
                if interrupted: code = 130
                control = store.root / 'ticket-control' / run
                withdrawn = any((control / ('stop-' + str(c))).exists() for c in (0, 25, 26))
                if phase == 'stage' and args.issue and t.completed_work_turn(code) and not withdrawn:
                    try:
                        ledger = t.Ledger(store.root, args.issue, read(config_for(repo)))
                        decision = ledger.call('end_turn', attempt, run)
                        if decision:
                            # Consume exactly the same latch as withdrawal, in
                            # time for the waiting worker's preservation trap.
                            shell(repo, 'bureau_ticket_authorize', args.issue, 'latched', environ={
                                **os.environ, 'BUREAU_RUN_ID': run, 'BUREAU_TICKET_CONTROL_DIR': str(control)})
                            code = decision['code']
                    except subprocess.CalledProcessError as exc:
                        code = exc.returncode
                    except (OSError, ValueError, TypeError, KeyError):
                        code = 24
                if interrupted: code = 130
                return code
            except subprocess.TimeoutExpired:
                if interrupted:
                    try: child.wait(timeout=stop_grace(depth))
                    except subprocess.TimeoutExpired:
                        signal_child(signal.SIGKILL)
                        try: child.wait(timeout=1)
                        except subprocess.TimeoutExpired:
                            note('bureau: run termination uncertain: leader did not exit')
                    code = 130; return code
    except AdmissionStop as exc:
        code = exc.code
        raise
    except Conflict:
        code = 21
        raise
    finally:
        # A child that ends with 130 was stopped (Ctrl-C, SIGTERM or a hang-up)
        # even when this wrapper got no signal: a stop sent to an inner process
        # group only (the shepherd's, the worker's). The run then counts as
        # interrupted here too: leases kept, steps printed. Before, the wrapper
        # in front kept them only when an inner wrapper had already recorded the
        # interrupt, and a shepherd that ended before the stage it ran (a stage
        # with a slow EXIT trap, or no stage at all during the shepherd's own
        # waits) released them while the stage still ran.
        try:
            normalized = 130 if interrupted else (128 - code if code < 0 else code)
            head = evidence_head(workspace)
            if attempt:
                e.observe(evidence.end_attempt, run, attempt, normalized, head, outer=not inherited)
            if normalized in (20, 21):
                e.observe(evidence.open_wait, args.issue, 'approval' if normalized == 20 else 'ownership',
                                   'decision' if normalized == 20 else 'resource',
                                   'Approved work awaits merge authorization' if normalized == 20 else 'Issue or workspace ownership requires reconciliation',
                                   'maintainer' if normalized == 20 else 'workspace-owner', stage, normalized, run)
            elif normalized == 0 and phase in ('stage', 'worker'):
                # Actual stage execution is an observed resume, unlike an idle tick.
                e.observe(evidence.resolve_waits, args.issue, keys=['ownership'], basis='observed-stage-resume')
        except (OSError, ValueError, KeyError, StopIteration) as exc:
            e.warn()
        finally:
            store.finish_execution(run, resources, interrupted or code == 130, repo, report=bool(resources) or not inherited)
            terminal_reason = None
            terminal_error = False
            try:
                if args.issue:
                    terminal_reason = t.Ledger(store.root, args.issue, read(config_for(repo))).call(
                        'terminal', 130 if interrupted or code < 0 else code, run)
            except (OSError, ValueError, KeyError, TypeError):
                # Reasons are part of the protocol for standalone drivers too.
                # Corrupt accounting cannot publish an unchecked lane reason.
                code = 24
                terminal_error = True
            if dispatch_record is not None:
                ready = os.environ.get('BUREAU_DISPATCH_READY_FILE')
                # Reconciliation must distinguish a read-only refusal from a
                # stage's environment failure after ownership/work began.
                dispatch_record.update(code=130 if interrupted or code < 0 else code,
                                       admission_incomplete=bool(code == 24 and not resources and child is None),
                                       paused=bool(code == 25 and ready and Path(ready + '.paused').exists()),
                                       decision_wait=bool(code == 25 and ready and Path(ready + '.decision-wait').exists()))
                dispatch_record['terminal_reason'] = terminal_reason
                # This coordination record is mandatory, outside prunable
                # evidence, and written before the inherited dispatch FD closes.
                save(dispatch_path, dispatch_record)
            if terminal_error: raise AdmissionStop(24)


def observation_time(value):
    if not value: return None
    try: return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
    except (ValueError, TypeError, AttributeError): return None


def observe_issue(repo, store, evidence, issue, snapshot, records=None):
    config = read(config_for(repo)); state = snapshot.get('state', {})
    labels = snapshot.get('labels', {}).get('nodes')
    if snapshot.get('identifier') != issue or not state.get('id') or not isinstance(labels, list) or any(not isinstance(v, dict) or not isinstance(v.get('name'), str) for v in labels):
        raise ValueError('unreadable issue observation')
    records = evidence.open_waits() if records is None else records
    ids = [v['wait_id'] for v in records if v['issue'] == issue]
    states = config.get('linear', {}).get('teams', [{}])[0].get('states', {})
    terminal = state['id'] in [states[k] for k in ('done', 'cancelled', 'canceled', 'duplicate') if states.get(k)] or state.get('name') in ('Done', 'Cancelled', 'Canceled', 'Duplicate')
    human = config.get('linear', {}).get('labels', {}).get('needs_human', {}).get('name', 'needs-human')
    held = (store.root / 'needs-human-held' / issue).exists()
    if terminal:
        exact = observation_time(snapshot.get('completedAt') or snapshot.get('canceledAt'))
        evidence.resolve_waits(issue, basis='authoritative-linear-completion' if exact is not None else 'observed-terminal-transition',
                               resolved_at=exact, terminal=True, wait_ids=ids)
    elif not held and not {human, 'needs-human', 'blocked', 'wip'}.intersection(v['name'] for v in labels):
        keys = [v['key'] for v in records if v['issue'] == issue and v['key'].startswith('needs-human:')]
        evidence.resolve_waits(issue, keys, 'observed-cleared-hold', wait_ids=ids)


def sweep_open_waits(repo, store, evidence, limit=4, seconds=10, rotation=None):
    """Read-only service observation, bounded independently of enabled stages."""
    batch = evidence.observation_batch(limit, rotation)
    deadline = time.monotonic() + seconds
    for issue, records in batch:
        if time.monotonic() >= deadline: break
        try:
            try:
                raw = shell(repo, 'bureau_wait_snapshot', issue, timeout=max(.01, deadline - time.monotonic()))
            finally:
                # Failed/timed-out reads count as attempts. Unvisited cursors
                # stay untouched; dispatcher rotation is the write-refusal fallback.
                e.observe(evidence.observation_attempted, issue, [v['wait_id'] for v in records])
            snapshot = json.loads(raw)
            observe_issue(repo, store, evidence, issue, snapshot, records)
            # Manual Merge has no review-stop boundary. Its wait itself carries
            # the approved PR/generation; never guess a PR from a ticket title.
            record = max((v for v in records if v.get('pr')), key=lambda v: v['reached_at'], default=None)
            if record is None or time.monotonic() >= deadline: continue
            spec = importlib.util.spec_from_file_location('bureau_wait_supervision', SCRIPTS / 'bureau-supervision.py')
            supervision = importlib.util.module_from_spec(spec); spec.loader.exec_module(supervision)
            boundary = read(store.root / 'review-stops.json', {}).get(issue)
            if boundary and supervision.boundary_generation(boundary) != record.get('generation'): continue
            command = ['gh', 'pr', 'view', str(record['pr']), '--json', 'state,mergedAt']
            raw = subprocess.check_output(command, cwd=repo, text=True, timeout=max(.01, deadline - time.monotonic()), env=process_env(command))
            current = json.loads(raw)
            if current.get('state') != 'MERGED': continue
            exact = observation_time(current.get('mergedAt'))
            if boundary:
                # resume's compare-and-remove must win before any PR resolution.
                supervision.resume(store.root, issue, expected=boundary,
                                   basis='authoritative-pr-merge' if exact is not None else 'observed-pr-merge',
                                   resolved_at=exact, terminal=True, lock_timeout=.25)
            else:
                # Recheck the boundary under its lock after the remote read too.
                with supervision.locked(store.root, timeout=.25) as path:
                    if supervision.read(path).get(issue) is not None: continue
                    evidence.resolve_waits(issue, basis='authoritative-pr-merge' if exact is not None else 'observed-pr-merge',
                                           resolved_at=exact, terminal=True, generation_id=record.get('generation'),
                                           wait_ids=[record['wait_id']])
        except Exception:
            e.warn()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', default='.')
    sub = parser.add_subparsers(dest='action', required=True)
    report = sub.add_parser('recovery-report')
    report.add_argument('--repo', default=argparse.SUPPRESS)
    report.add_argument('--ticket', required=True)
    status = sub.add_parser('status')
    status.add_argument('--run')
    waits = sub.add_parser('waits'); waits.add_argument('--issue')
    opened = sub.add_parser('wait-open'); opened.add_argument('issue'); opened.add_argument('--key', required=True)
    opened.add_argument('--kind', choices=e.KINDS, required=True); opened.add_argument('--reason', required=True)
    opened.add_argument('--actor', required=True); opened.add_argument('--stage'); opened.add_argument('--exit-code', type=int)
    opened.add_argument('--generation'); opened.add_argument('--pr', type=int)
    resolved = sub.add_parser('wait-resolve'); resolved.add_argument('issue'); resolved.add_argument('--key', action='append')
    resolved.add_argument('--basis', default='observed-resume'); resolved.add_argument('--resolved-at', type=float)
    resolved.add_argument('--merged-at')
    resolved.add_argument('--terminal', action='store_true')
    observed = sub.add_parser('observe'); observed.add_argument('issue')
    sweep = sub.add_parser('observe-open')
    sweep.add_argument('--rotation', type=int)
    gate = sub.add_parser('evidence-gate'); gate.add_argument('--path', required=True)
    gate.add_argument('--head', required=True); gate.add_argument('--end-head', required=True)
    gate.add_argument('--command', required=True); gate.add_argument('--exit-code', type=int)
    gate.add_argument('--command-id', choices=sorted(e.COMMAND_IDS), default='configured-command')
    gate.add_argument('--kind', default='gate')
    pr = sub.add_parser('evidence-pr'); pr.add_argument('--number', type=int, required=True); pr.add_argument('--url')
    resume = sub.add_parser('resume'); resume.add_argument('run')
    claim = sub.add_parser('prepare')
    claim.add_argument('issue'); claim.add_argument('stage', choices=STAGES)
    claim.add_argument('--owner', default='app'); claim.add_argument('--allow-merge', action='store_true')
    done = sub.add_parser('finish'); done.add_argument('run'); done.add_argument('--result', required=True)
    release = sub.add_parser('release'); release.add_argument('run')
    runner = sub.add_parser('exec'); runner.add_argument('--issue', required=True)
    runner.add_argument('--workspace'); runner.add_argument('--entry'); runner.add_argument('command', nargs=argparse.REMAINDER)
    verify = sub.add_parser('assert-owner'); verify.add_argument('--issue', required=True)
    verify.add_argument('--workspace', required=True); verify.add_argument('--run', required=True)
    sub.add_parser('setup')
    sub.add_parser('pause'); sub.add_parser('unpause')
    args = parser.parse_args()
    if getattr(args, 'run', None) and not re.fullmatch(r'[a-f0-9]{32}', args.run):
        parser.error('run must be the 32-character ID returned by prepare/status')
    if getattr(args, 'issue', None) and not re.fullmatch(r'[A-Z][A-Z0-9]*-[0-9]+', args.issue):
        parser.error('issue must be an identifier such as TEAM-123')
    if args.action == 'recovery-report' and not re.fullmatch(r'[A-Z][A-Z0-9]*-[0-9]+', args.ticket):
        parser.error('ticket must be a ticket identifier')
    try:
        if args.action == 'recovery-report':
            try:
                recovery_report(Path(args.repo), args.ticket)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                note('bureau: recovery report repository unavailable: ' + ascii(str(exc)))
                return 1
            return 0
        repo = root_for(Path(args.repo).resolve()); store = Store(repo)
        evidence = e.Store(store.root)
        if args.action == 'waits':
            print(json.dumps(evidence.waits(args.issue), indent=2))
        elif args.action == 'wait-open':
            wait_generation = e.digest(dict(pr=args.pr, boundary=args.generation)) if args.pr and args.generation else args.generation
            e.observe(evidence.open_wait, args.issue, args.key, args.kind, args.reason, args.actor, args.stage,
                      args.exit_code, os.environ.get('BUREAU_RUN_ID'), wait_generation, args.pr)
        elif args.action == 'wait-resolve':
            if args.merged_at:
                try: args.resolved_at = datetime.fromisoformat(args.merged_at.replace('Z', '+00:00')).timestamp()
                except (ValueError, TypeError): pass
            e.observe(evidence.resolve_waits, args.issue, args.key, args.basis, args.resolved_at, args.terminal)
        elif args.action == 'observe':
            e.observe(lambda: observe_issue(repo, store, evidence, args.issue, json.load(sys.stdin)))
        elif args.action == 'observe-open':
            e.observe(sweep_open_waits, repo, store, evidence, rotation=args.rotation)
        elif args.action in ('evidence-gate', 'evidence-pr'):
            run = os.environ.get('BUREAU_RUN_ID'); attempt = os.environ.get('BUREAU_STAGE_ATTEMPT_ID')
            if run and attempt:
                if args.action == 'evidence-pr':
                    e.observe(evidence.set_pr, run, attempt, dict(number=args.number))
                else:
                    e.observe(evidence.gate, run, attempt, args.path, args.head or None, args.end_head or None,
                              args.command, args.exit_code, args.kind, command_id=args.command_id)
        elif args.action in ('pause', 'unpause'):
            with store.guard():
                marker = store.root / 'paused'
                if args.action == 'pause': marker.touch()
                else: marker.unlink(missing_ok=True)
            print(json.dumps({'paused': marker.exists()}))
        elif args.action == 'status':
            if args.run:
                record = read(store.root / 'runs' / (args.run + '.json'))
                print(json.dumps(record if record is not None else read(evidence.manifest_path(args.run)), indent=2))
            else:
                print(json.dumps({'workspace': str(repo), 'config': str(config_for(repo)),
                    'paused': (store.root / 'paused').exists(), 'leases': read(store.leases, {}),
                    'runs': [{k: v for k, v in read(p).items() if k in ('run_id','issue','stage','workspace','status')}
                             for p in sorted((store.root / 'runs').glob('*.json'))]}, indent=2))
        elif args.action == 'resume':
            record = read(store.root / 'runs' / (args.run + '.json'))
            if not record: raise ValueError('unknown run')
            snapshot = issue_snapshot(repo, record['issue'])
            print(json.dumps({'run': record, 'current_state': snapshot['state'],
                'current_head': git(repo, 'rev-parse', 'HEAD'), 'workspace_matches': record['workspace'] == str(repo),
                'leases': read(store.leases, {})}, indent=2))
        elif args.action == 'prepare': prepare(repo, args, store)
        elif args.action == 'finish':
            # Serialize retries for this run without blocking other issues.
            directory = store.root / 'runs'
            if not directory.is_dir(): raise ValueError('unknown run')
            with (directory / (args.run + '.guard')).open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                finish(repo, args, store)
        elif args.action == 'release':
            leases = read(store.leases, {})
            for lease in leases.values():
                if lease['run_id'] == args.run and lease.get('pid'):
                    try: os.kill(lease['pid'], 0)
                    except ProcessLookupError: pass
                    else: raise Conflict('Background owner still alive; stop it before releasing')
            store.assert_stopped(args.run)
            store.release(args.run)
            print(json.dumps({'released': args.run}))
        elif args.action == 'assert-owner': store.assert_owner(args.issue, Path(args.workspace), args.run)
        elif args.action == 'exec': return execute(repo, args, store)
        elif args.action == 'setup':
            source = config_for(repo).parent
            for name in ('.bureau.json', '.env'):
                target = repo / name
                if not target.exists() and (source / name).is_file():
                    with target.open('xb') as out:
                        os.chmod(target, 0o600); out.write((source / name).read_bytes())
            print(json.dumps({'workspace': str(repo), 'config': str(config_for(repo))}))
        return 0
    except AdmissionStop as exc:
        return exc.code
    except Conflict as exc:
        message = 'bureau conflict: ' + str(exc)
        if args.action == 'release':
            try: issue = held_issue(read(store.leases, {}), args.run)
            except (OSError, ValueError, TypeError, AttributeError): issue = None
            message += '\n' + recovery_pointer(repo, issue)
        note(message); return 21
    except (ValueError, OSError, subprocess.CalledProcessError, KeyError) as exc:
        if args.action in ('wait-open', 'wait-resolve', 'observe', 'observe-open', 'evidence-gate', 'evidence-pr'):
            e.warn(); return 0
        message = 'bureau: ' + str(exc)
        if args.action == 'release' and 'store' in locals():
            message += '\n' + recovery_pointer(repo, None)
        note(message); return 1


if __name__ == '__main__':
    sys.exit(main())
