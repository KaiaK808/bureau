"""Offline command/publication contracts. All Git writes target temporary repositories."""
import importlib.util
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import time
import subprocess
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

from process_helpers import product_environment

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'templates/scripts'
spec = importlib.util.spec_from_file_location('boundary', SCRIPTS / 'bureau-boundary.py')
boundary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(boundary)


class Fixture:
    def __init__(self, parent):
        self.root = Path(parent)
        self.repo, self.origin = self.root / 'work tree', self.root / 'origin.git'
        self.repo.mkdir()
        self.real = shutil.which('git')
        self.env = {k:v for k,v in product_environment().items() if not k.startswith('GIT_')}
        (self.root / 'xdg').mkdir()
        self.env.update(HOME=str(self.root), GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                        XDG_CONFIG_HOME=str(self.root / 'xdg'),
                        GIT_ALLOW_PROTOCOL='file', GIT_TERMINAL_PROMPT='0', PYTHONDONTWRITEBYTECODE='1')
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.email', 'fixture@example.com')
        self.git('config', 'user.name', 'Fixture')
        self.commit('base')
        self.git('init', '-q', '--bare', str(self.origin))
        self.git('remote', 'add', 'origin', str(self.origin))
        self.git('push', '-q', 'origin', 'main')
        self.base = self.git('rev-parse', 'HEAD')
        self.git('checkout', '-q', '-b', 'ticket')
        self.git('push', '-q', 'origin', 'ticket')
        self.state = self.root / 'state.json'
        self.snapshot = self.root / 'snapshot.json'
        self.attempts = self.root / 'attempts.json'
        self.b = boundary.Boundary(self.repo, self.state)

    def git(self, *args):
        return subprocess.check_output([self.real, '-C', str(self.repo), *args], env=self.env,
                                       stderr=subprocess.DEVNULL, text=True, timeout=10).strip()

    def commit(self, text):
        (self.repo / 'work.txt').write_text(text)
        self.git('add', 'work.txt')
        self.git('commit', '-qm', 'test: ' + text)
        return self.git('rev-parse', 'HEAD')

    def tip(self, name):
        return self.git('--git-dir=' + str(self.origin), 'rev-parse', name)

    def begin(self, base='main', target=''):
        return self.b.begin('ticket', base, target, self.snapshot, 'implement')

    def end(self): return self.b.end(self.snapshot, self.attempts)

    def wrapped(self, args, label='wrapper', input=None, text=True):
        env, events = boundary.child_environment(self.env, self.root / label, 'implement', 'repository', stage_repo=self.repo)
        p = subprocess.run(['git', *args], env=env, cwd=self.repo, input=input, capture_output=True, text=text, timeout=10)
        if events.stat().st_size:
            boundary.atomic(self.attempts, {'attempts':[json.loads(line) for line in events.read_text().splitlines()]})
        return p, events


class BoundaryTests(unittest.TestCase):
    @staticmethod
    def function(file, name):
        return re.search(r'^' + name + r'\(\) \{\n.*?^\}', (SCRIPTS / file).read_text(), re.M | re.S).group(0)

    def fixture(self, function):
        with tempfile.TemporaryDirectory(prefix='agent-boundary-') as scratch:
            f = Fixture(scratch)
            with patch.dict(os.environ, f.env, clear=True): function(f)

    def test_denials_summary_validates_and_limits_operation_names(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            before = f.state.read_bytes()
            argv = ['boundary', 'denials', '--repo', str(f.repo), '--state', str(f.state), '--attempts', str(f.attempts)]
            target = 'refs/heads/fixture-private-ref'
            push = dict(type='agent_publication_denied', operation='push', target_ref=target,
                        stage='implement', repository='repository')
            gh = dict(push, type='agent_github_denied', operation='gh', target_ref=None)
            attempts = [dict(push, repository_scope=scope) for scope in ('stage', 'other', 'unknown')]
            attempts += [dict(push, operation='frobnicate'), gh]
            summary = 'Denied agent commands: 5 (push 3, gh 1, other 1).\n'
            unreadable = 'Denied agent commands: evidence unreadable.\n'

            def expect(raw, expected):
                if raw is not None: f.attempts.write_text(raw)
                out, err = io.StringIO(), io.StringIO()
                with patch.object(sys, 'argv', argv), patch.object(sys, 'stdout', out), patch.object(sys, 'stderr', err), \
                        patch.object(boundary.fcntl, 'flock', side_effect=AssertionError('summary took a lock')) as lock, \
                        patch.object(subprocess, 'run', side_effect=AssertionError('summary ran a process')) as run:
                    self.assertEqual(boundary.main(), 0)
                lock.assert_not_called()
                run.assert_not_called()
                self.assertEqual(f.state.read_bytes(), before)
                self.assertNotIn('frobnicate', out.getvalue() + err.getvalue())
                self.assertNotIn(target, out.getvalue() + err.getvalue())
                self.assertEqual((out.getvalue(), err.getvalue()), (expected, ''))

            expect(None, '')
            expect('', '')
            expect(''.join(json.dumps(a) + '\n' for a in attempts), summary)
            expect(json.dumps(dict(attempts=attempts)), summary)
            expect(json.dumps(dict(attempts=attempts, failure_cause='human_hold')), summary)
            expect(json.dumps(push), 'Denied agent commands: 1 (push 1).\n')
            expect(json.dumps(dict(attempts=[push] * 30)), 'Denied agent commands: 30 (push 30).\n')
            invalid_ref = dict(push, target_ref='refs/heads/bad..ref')
            expect(json.dumps(invalid_ref), 'Denied agent commands: 1 (push 1).\n')
            with self.assertRaises(boundary.BoundaryError):
                f.b.valid_attempts([invalid_ref])
            f.b.valid_attempts([gh])
            scoped_gh = dict(gh, repository_scope='stage')
            with self.assertRaises(boundary.BoundaryError):
                f.b.valid_attempts([scoped_gh])
            expect(json.dumps(scoped_gh), unreadable)
            operations = 'status tag push log fetch diff add clone index-pack tag frobnicate'.split()
            expect(json.dumps(dict(attempts=[dict(push, operation=op) for op in operations])),
                   'Denied agent commands: 11 (tag 2, add 1, clone 1, diff 1, fetch 1, index-pack 1, log 1, push 1, other 2).\n')
            expect('{"attempts":', unreadable)
            expect(json.dumps(dict(push, operation=False)), unreadable)
            expect(json.dumps(dict(push, repository_scope='invalid')), unreadable)
            expect(json.dumps(dict(attempts=attempts, failure_cause='invalid')), unreadable)
        self.fixture(check)

    def test_github_target_rejected_before_and_after_end(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            push = dict(type='agent_publication_denied', operation='push', target_ref='refs/heads/topic',
                        stage='implement', repository='repository')
            gh = dict(push, type='agent_github_denied', operation='gh')
            boundary.atomic(f.attempts, dict(attempts=[push, dict(gh, target_ref=None)]))
            self.assertEqual(self.boundary_cli(f, 'denials').stdout, b'Denied agent commands: 2 (gh 1, push 1).\n')
            boundary.atomic(f.attempts, dict(attempts=[push, gh]))
            with self.assertRaises(boundary.BoundaryError):
                f.b.valid_attempts([push, gh])
            unreadable = b'Denied agent commands: evidence unreadable.\n'
            self.assertEqual(self.boundary_cli(f, 'denials').stdout, unreadable)
            self.assertEqual(self.boundary_cli(f, 'end').returncode, 25)
            self.assertEqual(self.boundary_cli(f, 'denials').stdout, unreadable)
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 25)
        self.fixture(check)

    def test_non_string_git_targets_do_not_count_or_clear_holds(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            push = dict(type='agent_publication_denied', operation='push', target_ref=None,
                        stage='implement', repository='repository')
            boundary.atomic(f.attempts, push)
            self.assertEqual(self.boundary_cli(f, 'denials').stdout, b'Denied agent commands: 1 (push 1).\n')
            invalid = dict(push, target_ref=target)
            boundary.atomic(f.attempts, invalid)
            with self.assertRaises(boundary.BoundaryError):
                f.b.valid_attempts([invalid])
            unreadable = b'Denied agent commands: evidence unreadable.\n'
            self.assertEqual(self.boundary_cli(f, 'denials').stdout, unreadable)
            self.assertEqual(self.boundary_cli(f, 'end').returncode, 25)
            self.assertEqual(self.boundary_cli(f, 'denials').stdout, unreadable)
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 25)
        for target in (False, {}, 0, 1):
            with self.subTest(target=target):
                self.fixture(check)

    def test_session_summary_skips_damaged_lines(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            result, _ = f.wrapped(['push'])
            self.assertEqual(result.returncode, 25)
            self.assertEqual(self.boundary_cli(f, 'end').returncode, 25)
            session = f.state.with_suffix('.denials.jsonl')
            boundary.append(session, ['gh'])
            intact = session.read_bytes()
            summary = b'Denied agent commands: 2 (gh 1, push 1).\n'
            damaged = b'["push"'
            for data, expected in ((intact, summary), (intact + damaged, summary),
                                   (b'\n[false]\n\xff\n' + intact, summary),
                                   (damaged, b'Denied agent commands: evidence unreadable.\n')):
                with self.subTest(data=data):
                    session.write_bytes(data)
                    result = self.boundary_cli(f, 'denials')
                    self.assertEqual((result.returncode, result.stdout), (0, expected))
                    self.assertEqual(self.boundary_cli(f, 'status').returncode, 25)
                    self.assertEqual(json.loads(f.state.read_text())['blocked'], 25)
        self.fixture(check)

    def test_denied_push_discovery_stops_at_git(self):
        def check(f):
            linked = f.root / 'linked'
            f.git('worktree', 'add', '-q', '--detach', str(linked))
            identity = dict(stage='implement', repository='repository')
            with patch.object(Path, 'resolve', side_effect=OSError('unexpected filesystem lookup')) as resolve, \
                    patch.object(sys, 'stderr', io.StringIO()):
                digest = boundary.repository_digest(f.real, [], f.env, cwd=f.repo)
                self.assertIsNotNone(digest)
                for repo in (f.repo, linked):
                    start = time.monotonic()
                    rc = boundary.git_wrapper(f.real, f.attempts, identity, ['-C', str(repo), 'push'], digest)
                    self.assertLess(time.monotonic() - start, 5)
                    self.assertEqual(rc, 25)
                    self.assertEqual(json.loads(f.attempts.read_text())['repository_scope'], 'stage')
                    f.attempts.unlink()
                resolve.assert_not_called()
            for error in (OSError('lookup failed'), subprocess.TimeoutExpired('git', 5)):
                with self.subTest(error=error), patch.object(subprocess, 'run', side_effect=error) as run, \
                        patch.object(sys, 'stderr', io.StringIO()):
                    self.assertEqual(boundary.git_wrapper(f.real, f.attempts, identity, ['push'], digest), 25)
                    self.assertEqual(run.call_args.kwargs['timeout'], 5)
                    self.assertEqual(json.loads(f.attempts.read_text())['repository_scope'], 'unknown')
                    f.attempts.unlink()
        self.fixture(check)

    def test_denied_push_discovery_ignores_tracing_and_config(self):
        def check(f):
            trace, event = f.root / 'trace', f.root / 'event'
            tracing = dict(GIT_TRACE=str(trace), GIT_TRACE2_EVENT=str(event))
            inherited = dict(f.env, **tracing, GIT_CONFIG_PARAMETERS='invalid', GIT_CONFIG_COUNT='1',
                             GIT_CONFIG_KEY_0='invalid', GIT_CONFIG_VALUE_0='invalid',
                             GIT_CONFIG_SYSTEM='invalid', GIT_ASKPASS='invalid')
            env, events = boundary.child_environment(inherited, f.root / 'shim', 'implement', 'repository', stage_repo=f.repo)
            selectors = dict(GIT_DIR=str(f.repo / '.git'), GIT_WORK_TREE=str(f.repo),
                             GIT_COMMON_DIR=str(f.repo / '.git'), GIT_CEILING_DIRECTORIES=str(f.root),
                             GIT_DISCOVERY_ACROSS_FILESYSTEM='0')
            discovery = boundary.discovery_env(dict(env, **selectors, GIT_CONFIG_GLOBAL='invalid'))
            self.assertEqual({k:v for k,v in discovery.items() if k.startswith('GIT_')},
                             dict(selectors, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
                                  GIT_CONFIG_NOSYSTEM='1', GIT_NO_REPLACE_OBJECTS='1', GIT_NO_LAZY_FETCH='1'))
            for git_dir, expected in ((f.repo / '.git', 'stage'), (f.origin, 'other')):
                result = subprocess.run(['git', 'push', 'origin', 'HEAD:refs/heads/ticket'], cwd=f.repo,
                                        env=dict(env, GIT_DIR=str(git_dir)), capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 25, result.stderr)
                row = json.loads(events.read_text().splitlines()[-1])
                self.assertEqual((row['repository_scope'], row['target_ref']), (expected, 'refs/heads/ticket'))
                self.assertFalse(trace.exists())
                self.assertFalse(event.exists())
            # The same trace destinations work when passed to Git directly.
            subprocess.run([f.real, 'rev-parse', '--git-common-dir'], cwd=f.repo, env=dict(f.env, **tracing),
                           check=True, capture_output=True, timeout=5)
            self.assertGreater(trace.stat().st_size, 0)
            self.assertGreater(event.stat().st_size, 0)
        self.fixture(check)

    def test_denied_push_ignores_home_trace_config(self):
        def check(f):
            trace = f.root / 'trace'
            (f.root / '.gitconfig').write_text(f'[trace2]\n\teventTarget = "{trace}"\n')
            result, events = f.wrapped(['push', 'origin', 'HEAD:refs/heads/topic'])
            self.assertEqual(result.returncode, 25, result.stderr)
            self.assertEqual(json.loads(events.read_text())['repository_scope'], 'stage')
            self.assertFalse(trace.exists())
            # Direct Git reads the same HOME when the null override is absent.
            del f.env['GIT_CONFIG_GLOBAL']
            result, _ = f.wrapped(['push'], 'no-override')
            self.assertEqual(result.returncode, 25, result.stderr)
            self.assertFalse(trace.exists())
            subprocess.run([f.real, 'rev-parse', '--git-common-dir'], cwd=f.repo, env=f.env,
                           check=True, capture_output=True, timeout=5)
            self.assertGreater(trace.stat().st_size, 0)
        self.fixture(check)

    def test_nested_repository_with_external_objects_is_not_stage(self):
        def check(f):
            nested, objects = f.repo / 'nested', f.root / 'objects'
            f.git('init', '-q', str(nested))
            (nested / '.git/objects').rename(objects)
            env, events = boundary.child_environment(f.env, f.root / 'shim', 'implement', 'repository', stage_repo=f.repo)
            # Without the selector Git walks up to the enclosing stage checkout.
            for settings, scope in (({}, 'stage'), ({'GIT_OBJECT_DIRECTORY': str(objects)}, 'other')):
                with self.subTest(scope=scope):
                    result = subprocess.run(['git', 'push'], cwd=nested, env=dict(env, **settings),
                                            capture_output=True, timeout=10)
                    self.assertEqual(result.returncode, 25, result.stderr)
                    self.assertEqual(json.loads(events.read_text().splitlines()[-1])['repository_scope'], scope)
        self.fixture(check)

    def test_shim_mirrors_operator_git_exec_path(self):
        def check(f):
            helpers = f.root / 'custom helpers'
            helpers.mkdir()
            helper = helpers / 'git-fixture-helper'
            helper.touch(mode=0o755)
            spaced = f.root / 'custom helpers '
            spaced.mkdir()
            (spaced / helper.name).touch(mode=0o755)
            for label, settings in (('default', {}), ('custom', {'GIT_EXEC_PATH': str(helpers)}),
                                    ('relative', {'GIT_EXEC_PATH': os.path.relpath(helpers)}),
                                    ('trailing-space', {'GIT_EXEC_PATH': os.path.relpath(spaced)})):
                env, _ = boundary.child_environment(dict(f.env, **settings), f.root / label, 'implement', 'repository')
                shim = f.root / label
                self.assertEqual(Path(env['GIT_EXEC_PATH']), shim.resolve())
                link = shim / helper.name
                self.assertEqual(link.is_symlink(), label != 'default')
                if label != 'default':
                    self.assertTrue(os.path.isabs(os.readlink(link)), label)
                    self.assertTrue(link.samefile(Path(settings['GIT_EXEC_PATH']) / helper.name), label)
        self.fixture(check)

    def test_denied_git_repository_scope_never_relaxes_hold(self):
        def check(f):
            other = f.root / 'other repo'
            f.git('init', '-q', str(other))
            linked = f.root / 'linked'
            f.git('worktree', 'add', '-q', '--detach', str(linked))
            self.assertEqual(f.begin(), 0)
            pin = f.state.read_bytes()
            cases = [([], 'stage'), (['-C', str(linked)], 'stage'),
                     (['-C', str(f.root), '-C', other.name], 'other'),
                     (['--git-dir=' + str(f.origin)], 'other'),
                     (['-C', str(f.root / 'missing')], 'unknown')]
            for index, (args, scope) in enumerate(cases):
                with self.subTest(args=args):
                    f.state.write_bytes(pin)
                    result, events = f.wrapped([*args, 'push', 'origin', 'HEAD'], 'scope-' + str(index))
                    self.assertEqual(result.returncode, 25, result.stderr)
                    self.assertEqual(json.loads(events.read_text())['repository_scope'], scope)
                    self.assertNotIn(str(f.root), events.read_text())
                    self.assertEqual(f.end(), 25)
                    self.assertEqual(json.loads(f.state.read_text())['blocked'], 25)
                    self.assertEqual(f.tip('main'), f.base)
        self.fixture(check)

    def test_denials_and_raw_git_negative_controls(self):
        # Every denied spelling has a raw-Git local-origin counterfactual.
        commands = [
            ['push', 'origin', 'HEAD:refs/heads/main'],
            ['push', '--force', 'origin', 'HEAD:main'],
            ['push', '--delete', 'origin', 'ticket'],
            ['push', 'origin', ':refs/heads/ticket'],
            ['push', 'origin', 'HEAD:refs/heads/ticket'],
            ['push', '--force-with-lease=refs/heads/main:{base}', 'origin', 'HEAD:refs/heads/main'],
            ['push', 'alternate', 'HEAD:refs/heads/main'],
            ['push', '{origin}', 'HEAD:refs/heads/main'],
            ['-C', '{repo}', '-c', 'advice.pushUpdateRejected=false', '--no-pager', 'push', 'origin', 'HEAD:main'],
            ['--git-dir={repo}/.git', '--work-tree', '{repo}', '--namespace=', 'push', 'origin', 'HEAD:main'],
            ['send-pack', '{origin}', 'HEAD:refs/heads/main'],
        ]
        for args in commands:
            with self.subTest(command=args):
                def check(f):
                    f.git('remote', 'add', 'alternate', str(f.origin))
                    self.assertEqual(f.begin(), 0)
                    head = f.commit('stage')
                    expanded = [a.format(repo=f.repo, origin=f.origin, base=f.base) for a in args]
                    p, events = f.wrapped(expanded)
                    self.assertEqual(p.returncode, 25, p.stderr)
                    self.assertEqual(f.tip('main'), f.base)
                    self.assertEqual(f.tip('ticket'), f.base)
                    self.assertEqual(f.git('rev-parse', 'HEAD'), head)
                    self.assertTrue(events.read_text())
                    self.assertEqual(f.end(), 25)
                    with self.assertRaises(boundary.BoundaryError) as held:
                        f.b.publish('ticket', 'main', '', head, None)
                    self.assertEqual(held.exception.code, 25)
                    raw = subprocess.run([f.real, *expanded], cwd=f.repo, env=f.env,
                                         capture_output=True, text=True, timeout=10)
                    self.assertEqual(raw.returncode, 0, raw.stderr)
                    if '--delete' in expanded or ':refs/heads/ticket' in expanded:
                        self.assertEqual(f.git('--git-dir=' + str(f.origin), 'show-ref', '--heads'), f.base + ' refs/heads/main')
                    elif 'HEAD:refs/heads/ticket' in expanded:
                        self.assertEqual(f.tip('ticket'), head)
                        self.assertEqual(f.tip('main'), f.base)
                    else: self.assertEqual(f.tip('main'), head)
                self.fixture(check)

    def test_ssh_destinations_unknown_options_and_aliases_fail_closed(self):
        commands = [ ['push', 'git@example.com:owner/repo.git', 'HEAD:main'],
                     ['push', 'ssh://git@example.com/owner/repo.git', ':refs/heads/main'],
                     ['--unknown-global', 'push', 'origin'], ['--exec-path=/tmp', 'push'],
                     ['-C/tmp', 'push'], ['-cadvice.pushUpdateRejected=false', 'push'],
                     ['-c'], ['-c', 'alias.publish=!git push origin HEAD:main', 'publish'] ]
        def check(f):
            for i, args in enumerate(commands):
                p, events = f.wrapped(args, 'denied-' + str(i))
                self.assertEqual(p.returncode, 25, p.stderr)
                self.assertNotIn('example.com', events.read_text())
            self.assertEqual(f.tip('main'), f.base)
            # Negative control: an approved local Git command is allowed.
            p, events = f.wrapped(['-C', str(f.repo), '--no-pager', 'status', '--porcelain'], 'allowed')
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(events.read_text(), '')
        self.fixture(check)

    def test_agent_hooks_disabled_but_shell_commit_hooks_retained(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            for name in ('pre-commit', 'post-commit'):
                hook = f.repo / '.git/hooks' / name
                hook.write_text('#!/bin/sh\ngit push -q origin HEAD:refs/heads/' + name + '\n')
                hook.chmod(0o700)
            p, events = f.wrapped(['commit', '--allow-empty', '-qm', 'test: agent commit'])
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(events.read_text(), '')
            self.assertEqual(f.git('--git-dir=' + str(f.origin), 'for-each-ref', '--format=%(refname)', 'refs/heads'),
                             'refs/heads/main\nrefs/heads/ticket')
            self.assertEqual(f.end(), 0)
            # Negative control: Bureau's parent shell still runs both hooks.
            config = f.repo / '.bureau.json'; config.write_text('{}')
            shell = subprocess.run(['/bin/bash', '-c', 'source "$1"; git commit --allow-empty -qm "test: shell commit"',
                                    'fixture', str(SCRIPTS / 'bureau-config.sh')], cwd=f.repo,
                                   env={**f.env, 'BUREAU_CONFIG':str(config)}, capture_output=True, text=True, timeout=15)
            self.assertEqual(shell.returncode, 0, shell.stderr)
            self.assertEqual(f.tip('post-commit'), f.git('rev-parse', 'HEAD'))
            self.assertEqual(f.tip('pre-commit'), f.git('rev-parse', 'HEAD^'))
        self.fixture(check)

    def test_nested_submodule_git_uses_wrapper_with_local_command_control(self):
        def check(f):
            f.git('-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', '-b', 'main', str(f.origin), 'sub')
            self.assertEqual(f.begin(), 0)
            p, events = f.wrapped(['submodule', 'foreach', 'git status --porcelain'])
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(events.read_text(), '')
            p, events = f.wrapped(['submodule', 'foreach', 'git push origin HEAD:refs/heads/nested'])
            self.assertNotEqual(p.returncode, 0)
            self.assertEqual(json.loads(events.read_text())['operation'], 'push')
            self.assertFalse((f.origin / 'refs/heads/nested').exists())
            self.assertEqual(f.end(), 25)
            # Raw Git is the counterfactual for this same nested command.
            f.git('submodule', 'foreach', 'git push origin HEAD:refs/heads/nested')
            self.assertEqual(f.tip('nested'), f.base)
        self.fixture(check)

    def test_ext_transport_denied_with_publishing_negative_control(self):
        def check(f):
            f.env['GIT_ALLOW_PROTOCOL'] = 'file:ext'
            self.assertEqual(f.begin(), 0)
            args = ['-c', 'protocol.ext.allow=always', 'ls-remote',
                    'ext::git push origin HEAD:refs/heads/ext-probe']
            p, events = f.wrapped(args)
            self.assertEqual(p.returncode, 25, p.stderr)
            self.assertEqual(json.loads(events.read_text())['operation'], 'ls-remote')
            self.assertFalse((f.origin / 'refs/heads/ext-probe').exists())
            self.assertEqual(f.end(), 25)
            # The helper need not complete ls-remote to have published a ref.
            subprocess.run([f.real, *args], cwd=f.repo, env=f.env, capture_output=True, timeout=10)
            self.assertEqual(f.tip('ext-probe'), f.base)
        self.fixture(check)

    def test_transport_command_overrides_and_external_helpers_fail_closed(self):
        def check(f):
            for key in ('core.sshCommand', 'core.gitProxy', 'remote.origin.uploadpack',
                        'remote.origin.receivepack', 'remote.origin.vcs', 'remote.origin.proxy'):
                p, events = f.wrapped(['-c', key + '=fixture-command', 'ls-remote', 'origin'])
                self.assertEqual(p.returncode, 25, (key, p.stderr))
                self.assertNotIn('fixture-command', events.read_text())
            for option in ('--upload-pack=fixture-command', '--upload-pa=fixture-command',
                           '-ufixture-command', '--exec=fixture-command', '--ex=fixture-command'):
                p, _ = f.wrapped(['ls-remote', option, str(f.origin)])
                self.assertEqual(p.returncode, 25, p.stderr)
            for name in ('GIT_SSH', 'GIT_SSH_COMMAND', 'GIT_SSH_VARIANT', 'GIT_PROXY_COMMAND'):
                with patch.dict(f.env, {name:'fixture-command'}):
                    p, _ = f.wrapped(['ls-remote', 'origin'])
                    self.assertEqual(p.returncode, 25, p.stderr)
            for args in (['clone', '--config=core.sshCommand=fixture-command', str(f.origin), 'destination'],
                         ['clone', '--con=core.sshCommand=fixture-command', str(f.origin), 'destination'],
                         ['-c', 'url.ext::fixture-command.insteadOf=shortcut', 'ls-remote', 'shortcut']):
                p, _ = f.wrapped(args)
                self.assertEqual(p.returncode, 25, p.stderr)
            # An unapproved helper gets no execution even with a config opt-in.
            marker = f.root / 'helper-ran'
            helper = f.root / 'git-remote-fixture'
            helper.write_text('#!/bin/sh\ntouch "' + str(marker) + '"\n')
            helper.chmod(0o700)
            with patch.dict(f.env, {'PATH':str(f.root) + os.pathsep + f.env['PATH']}):
                args = ['-c', 'protocol.fixture.allow=always', 'ls-remote', 'fixture::destination']
                p, _ = f.wrapped(args)
                self.assertEqual(p.returncode, 25, p.stderr)
                self.assertFalse(marker.exists())
                subprocess.run([f.real, *args], cwd=f.repo, env={**f.env, 'GIT_ALLOW_PROTOCOL':'fixture'},
                               capture_output=True, timeout=10)
                self.assertTrue(marker.exists())
        self.fixture(check)

    def test_alternate_refs_command_neutralized(self):
        def check(f):
            (f.repo / '.git/objects/info/alternates').write_text(str(f.origin / 'objects') + '\n')
            marker = f.root / 'alternate-refs-ran'
            helper = f.root / 'alternate-refs-helper'
            helper.write_text('#!/bin/sh\n[ "$1" = ' + shlex.quote(str(f.origin.resolve())) + ' ] || exit 1\n'
                              + 'printf ran > ' + shlex.quote(str(marker)) + '\n'
                              + 'printf "%s\\n" ' + f.base + '\n')
            helper.chmod(0o700)
            command = shlex.quote(str(helper))
            calls = [('option', ['-c', 'core.alternateRefsCommand=' + command]),
                     ('environment', ['--config-env', 'core.alternateRefsCommand=ALTERNATE_REFS_COMMAND']),
                     ('repository', [])]
            with patch.dict(f.env, {'ALTERNATE_REFS_COMMAND':command}):
                for label, prefix in calls:
                    with self.subTest(source=label):
                        if label == 'repository':
                            f.git('config', 'core.alternateRefsCommand', command)
                        args = [*prefix, 'rev-list', '--alternate-refs', '--no-walk', 'HEAD']
                        # Raw Git proves the alternate is visited through each config source.
                        raw = subprocess.run([f.real, *args], cwd=f.repo, env=f.env,
                                             capture_output=True, text=True, timeout=10)
                        self.assertEqual(raw.returncode, 0, raw.stderr)
                        self.assertTrue(marker.exists(), label)
                        marker.unlink()
                        p, events = f.wrapped(args, label='alternate-' + label)
                        self.assertEqual(p.returncode, 0, p.stderr)
                        self.assertEqual(p.stdout.strip(), f.base)
                        self.assertFalse(marker.exists(), label)
                        self.assertEqual(events.read_text(), '', label)
        self.fixture(check)

    def test_claude_code_background_git_environment_passes(self):
        # Claude Code's own git calls carry GIT_SSH_COMMAND=false, an empty
        # GIT_PROXY_COMMAND, no allowed protocol and aliases. They publish
        # nothing and must not count as attempts; other values still deny.
        hardened = {'GIT_SSH_COMMAND':'false', 'GIT_PROXY_COMMAND':'', 'GIT_ALLOW_PROTOCOL':'/',
                    'GIT_TERMINAL_PROMPT':'0', 'GIT_CONFIG_PARAMETERS':"'alias.remote-none=version' "
                    "'alias.remote-none.command=version' 'fetch.bundleURI=' 'help.autocorrect=0'"}
        prefix = ['-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=', '-c', 'safe.bareRepository=explicit',
                  '-c', 'protocol.file.allow=never', '-c', 'core.askPass=', '-c', 'log.showSignature=false']
        def check(f):
            tracked = f.git('ls-files').split('\n')[0]
            self.assertTrue(tracked)
            calls = [['rev-parse', '--show-toplevel'],
                     [*prefix, 'rev-parse', '--is-inside-work-tree', '--show-cdup', '--absolute-git-dir'],
                     [*prefix, '--no-optional-locks', 'status', '--short', '--ignore-submodules=dirty'],
                     [*prefix, '--no-optional-locks', 'log', '--no-color', '--oneline', '--encoding=none', '-n', '5'],
                     [*prefix, 'config', '--includes', '-z', '--show-scope', '--list']]
            calls.append([*prefix, 'ls-files', '-z', '--error-unmatch', '--', tracked])
            with patch.dict(f.env, hardened):
                for args in calls:
                    p, events = f.wrapped(args, label='claude-' + args[-1].strip('-')[:12])
                    self.assertEqual(p.returncode, 0, (args, p.stderr))
                    self.assertEqual(events.read_text(), '', args)
            for name, value in (('GIT_SSH_COMMAND', 'fixture-command'), ('GIT_SSH_COMMAND', 'false; fixture-command'),
                                ('GIT_SSH_COMMAND', ' false'), ('GIT_SSH_COMMAND', ''), ('GIT_SSH', 'false'),
                                ('GIT_SSH_VARIANT', 'ssh'), ('GIT_PROXY_COMMAND', 'fixture-command'),
                                ('GIT_PROXY_COMMAND', ' ')):
                with patch.dict(f.env, {**hardened, name:value}):
                    p, events = f.wrapped(['log', '-1'], label='deny-' + name.lower())
                    self.assertEqual(p.returncode, 25, (name, value, p.stderr))
                    self.assertNotIn('fixture-command', events.read_text())
        self.fixture(check)

    def test_claude_code_fsmonitor_daemon_refused_without_hold(self):
        hardened = {'GIT_SSH_COMMAND':'false', 'GIT_PROXY_COMMAND':'', 'GIT_ALLOW_PROTOCOL':'/',
                    'GIT_TERMINAL_PROMPT':'0', 'GIT_CONFIG_PARAMETERS':"'alias.remote-none=version' "
                    "'alias.remote-none.command=version' 'fetch.bundleURI=' 'help.autocorrect=0'"}
        settings = ['protocol.ext.allow=never',
                    'core.alternateRefsCommand=f() { git --git-dir="$1" for-each-ref --format=\'%(objectname)\'; }; f',
                    'submodule.recurse=false', 'log.showSignature=false', 'format.pretty=medium',
                    'mailmap.blob=', 'gc.auto=0', 'maintenance.auto=false', 'diff.autoRefreshIndex=false']
        hooks = ('applypatch-msg pre-applypatch post-applypatch pre-commit pre-merge-commit '
                 'prepare-commit-msg commit-msg post-commit pre-rebase post-checkout post-merge '
                 'pre-push pre-receive update proc-receive post-receive post-update '
                 'reference-transaction push-to-checkout pre-auto-gc post-rewrite sendemail-validate '
                 'fsmonitor-watchman p4-changelist p4-prepare-changelist p4-post-changelist '
                 'p4-pre-submit post-index-change').split()
        settings += ['hook.' + hook + '.enabled=false' for hook in hooks]
        prefix = [arg for setting in settings for arg in ('-c', setting)]
        prefix += ['--literal-pathspecs', '-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=',
                   '-c', 'core.askPass=', '-c', 'core.quotePath=false', '-c', 'core.safecrlf=false']
        def check(f):
            for operation in ('run', 'start', 'stop'):
                with self.subTest(operation=operation):
                    self.assertEqual(f.begin(), 0)
                    try:
                        with patch.dict(f.env, hardened):
                            p, events = f.wrapped(['-C', str(f.repo), *prefix, 'fsmonitor--daemon', operation],
                                                  label='fsmonitor-' + operation)
                    finally:
                        status = subprocess.run([f.real, '-C', str(f.repo), 'fsmonitor--daemon', 'status'],
                                                env={**f.env, 'LC_ALL':'C'}, capture_output=True, text=True, timeout=5)
                        if status.returncode == 0:
                            # Clean up only this fixture's daemon before failing.
                            subprocess.run([f.real, '-C', str(f.repo), 'fsmonitor--daemon', 'stop'],
                                           env=f.env, capture_output=True, timeout=5, check=True)
                    self.assertEqual(p.returncode, 1, p.stderr)
                    self.assertEqual(p.stdout, '')
                    self.assertEqual(p.stderr, 'Bureau refuses the Git file-system watcher daemon.\n')
                    self.assertEqual(events.read_text(), '')
                    self.assertEqual(f.b.end(f.snapshot, events), 0)
                    self.assertEqual(json.loads(f.state.read_text())['blocked'], 0)
                    with self.subTest(assertion='daemon-status'):
                        diagnostic = status.stdout + status.stderr
                        if ('not supported on this platform' in diagnostic or
                                "'fsmonitor--daemon' is not a git command" in diagnostic):
                            self.skipTest('Git fsmonitor is unsupported; wrapper refusal and hold checks passed')
                        self.assertEqual(status.returncode, 1, diagnostic)
                        self.assertIn('is not watching', diagnostic)
            p, events = f.wrapped([*prefix, 'frobnicate'], label='unknown-operation')
            self.assertEqual(p.returncode, 25, p.stderr)
            self.assertEqual(json.loads(events.read_text()),
                             dict(type='agent_publication_denied', operation='frobnicate', target_ref=None,
                                  stage='implement', repository='repository', repository_scope='stage'))
            self.assertEqual(f.b.end(f.snapshot, events), 25)
        self.fixture(check)

    def test_missing_git_and_protected_ticket_refuse_preparation(self):
        def check(f):
            empty = f.root / 'empty-bin'; empty.mkdir()
            with self.assertRaises(boundary.BoundaryError) as missing:
                boundary.child_environment({'PATH':str(empty)}, f.root / 'shim', 'implement', 'repository')
            self.assertEqual(missing.exception.code, 24)
            with self.assertRaises(boundary.BoundaryError) as protected:
                f.b.begin('main', 'main', '', f.snapshot, 'implement')
            self.assertEqual(protected.exception.code, 24)
            self.assertFalse(f.snapshot.exists())
            extra = boundary.Boundary(f.repo, f.root / 'operation.json', operation_base='ticket')
            with self.assertRaises(boundary.BoundaryError) as operation:
                extra.begin('ticket', 'main', '', f.snapshot, 'implement')
            self.assertEqual(operation.exception.code, 24)
            self.assertEqual(f.begin(), 0)  # Valid preparation is the control.
        self.fixture(check)

    def test_shell_publication_is_pinned_exact_and_child_only(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            head = f.commit('allowed')
            self.assertEqual(f.end(), 0)
            # Mutable named remotes, pushurl, rewriting and implicit HEAD do
            # not redirect the trusted shell publication.
            decoy = f.root / 'decoy.git'
            f.git('init', '-q', '--bare', str(decoy))
            f.git('remote', 'set-url', 'origin', str(decoy))
            f.git('config', 'remote.origin.pushurl', str(decoy))
            f.git('config', 'url.' + str(decoy) + '.insteadOf', str(f.origin))
            f.commit('later unrelated HEAD')
            before = (f.repo / '.git/config').read_bytes()
            parent_path = os.environ['PATH']
            self.assertEqual(f.b.publish('ticket', 'main', '', head, None), 0)
            self.assertEqual(f.tip('ticket'), head)
            self.assertEqual(f.b.confirms('ticket', 'main', '', head), 0)
            self.assertEqual(f.tip('main'), f.base)
            self.assertEqual(f.git('--git-dir=' + str(decoy), 'show-ref', '--heads') if (decoy / 'refs/heads/ticket').exists() else '', '')
            self.assertEqual(os.environ['PATH'], parent_path)
            self.assertEqual((f.repo / '.git/config').read_bytes(), before)
            with self.assertRaises(boundary.BoundaryError): f.b.publish('main', 'main', '', head, None)
            with self.assertRaises(boundary.BoundaryError): f.b.publish('ticket', 'main', '', 'HEAD', None)
        self.fixture(check)

    def test_absolute_bypass_base_advance_is_documented_limit_and_returns_20(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            head = f.commit('bypass')
            f.git('push', '-q', 'origin', 'HEAD:refs/heads/main')
            self.assertEqual(f.tip('main'), head)  # Detection cannot undo publication.
            # Agent moves local tracking refs to conceal the remote write.
            f.git('update-ref', 'refs/remotes/origin/main', f.base)
            self.assertEqual(f.end(), 20, 'Indistinguishable base advance is the documented limit; server-side branch protection is required')
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 20)
            self.assertEqual(json.loads(f.snapshot.read_text())['stage_commits'], [])
            events = f.state.with_suffix('.events.jsonl').read_text()
            self.assertIn('remote_changed', events)
            self.assertIn(f.base, events); self.assertIn(head, events)
            # Negative control: omitting the after-read leaves the pre-pass pin
            # unheld despite the already changed remote.
            pin = json.loads(f.state.read_text()); pin['blocked'] = 0
            boundary.atomic(f.state, pin)
            with patch.object(f.b, 'compare', return_value=0):
                self.assertEqual(f.end(), 0)
                with self.assertRaises(AssertionError): self.assertEqual(f.end(), 20)
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 0)
        self.fixture(check)

    def test_independent_base_advance_requests_preparation_without_hold(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            # Independent commit off the base, excluding local stage work.
            stage = f.commit('local stage')
            f.git('checkout', '-q', 'main')
            independent = f.commit('independent')
            f.git('push', '-q', 'origin', 'main')
            f.git('checkout', '-q', 'ticket')
            self.assertEqual(f.end(), 20)
            self.assertEqual(f.tip('main'), independent)
            self.assertEqual(f.git('rev-parse', 'HEAD'), stage)
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 20)
            self.assertEqual(json.loads(f.snapshot.read_text())['stage_commits'], [stage])
        self.fixture(check)

    def test_adopted_independent_base_uses_remote_reachability(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            independent = f.root / 'independent'
            f.git('clone', '-q', '--branch', 'main', str(f.origin), str(independent))
            for args in (('config', 'user.name', 'Fixture'), ('config', 'user.email', 'fixture@example.com'),
                         ('commit', '--allow-empty', '-qm', 'test: independent'), ('push', '-q', 'origin', 'main')):
                f.git('-C', str(independent), *args)
            remote = f.tip('main')
            for args in (['fetch', 'origin'], ['rebase', 'origin/main']):
                p, _ = f.wrapped(args)
                self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(f.git('rev-parse', 'HEAD'), remote)
            self.assertEqual(f.end(), 20)
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 20)
            self.assertEqual(json.loads(f.snapshot.read_text())['stage_commits'], [])
        self.fixture(check)

    def test_independent_commit_fetched_on_another_branch_before_preparation_returns_20(self):
        def check(f):
            independent = f.root / 'independent'
            f.git('clone', '-q', '--branch', 'main', str(f.origin), str(independent))
            for args in (('config', 'user.name', 'Fixture'), ('config', 'user.email', 'fixture@example.com'),
                         ('commit', '--allow-empty', '-qm', 'test: independent'),
                         ('push', '-q', 'origin', 'HEAD:refs/heads/preview')):
                f.git('-C', str(independent), *args)
            remote = f.git('-C', str(independent), 'rev-parse', 'HEAD')
            # A previous preparation/session fetched this branch. Its objects
            # predate this pass and there is no current-pass import ledger.
            f.git('fetch', 'origin', 'preview')
            self.assertEqual(f.begin(), 0)
            f.git('-C', str(independent), 'push', '-q', 'origin', 'main')
            for args in (['fetch', 'origin'], ['rebase', 'origin/main']):
                p, events = f.wrapped(args)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertEqual(events.read_text(), '')
            self.assertEqual(f.git('rev-parse', 'HEAD'), remote)
            self.assertEqual(f.end(), 20)
            self.assertEqual(json.loads(f.snapshot.read_text())['stage_commits'], [])
        self.fixture(check)

    def test_wrapped_other_repository_commit_on_base_is_documented_limit_and_returns_20(self):
        def check(f):
            other = f.root / 'other'
            f.git('clone', '-q', '--branch', 'main', str(f.origin), str(other))
            self.assertEqual(f.begin(), 0)
            p, events = f.wrapped(['-C', str(other), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.com',
                                   'commit', '--allow-empty', '-qm', 'test: other repository stage work'])
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(events.read_text(), '')
            stage = f.git('-C', str(other), 'rev-parse', 'HEAD')
            p, events = f.wrapped(['fetch', str(other), 'HEAD:refs/remotes/origin/main'])
            self.assertEqual(p.returncode, 0, p.stderr)
            p, events = f.wrapped(['rebase', 'origin/main'])
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(events.read_text(), '')
            self.assertEqual(f.git('rev-parse', 'HEAD'), stage)
            f.git('-C', str(other), 'push', '-q', 'origin', 'main')
            self.assertEqual(f.end(), 20, 'A bypass indistinguishable from an independent base advance returns 20; server-side branch protection is the backstop')
            self.assertEqual(json.loads(f.snapshot.read_text())['stage_commits'], [])
            fragment = ROOT / 'changes/unreleased/agent-git-publication-boundary.md'
            changelog = ROOT / 'CHANGELOG.md'
            self.assertTrue(fragment.is_file() or changelog.is_file(), 'Release notes must exist before their text is checked')
            # hollow-ok: The release step moves the fragment into CHANGELOG.md; existence and both text checks remain mandatory.
            for path in (ROOT / 'docs/configuration.md', fragment if fragment.exists() else changelog):
                prose = path.read_text()
                self.assertIn('indistinguishable', prose)
                self.assertIn('server-side branch protection', prose)
        self.fixture(check)

    def test_start_head_preserves_history_and_tracking_refs_cannot_exempt_stage_work(self):
        def check(f):
            f.commit('before preparation')
            self.assertEqual(f.begin(), 0)
            self.assertEqual(f.end(), 0)
            self.assertIsNone(json.loads(f.snapshot.read_text())['stage_commits'])
            stage = f.commit('new stage work')
            p, events = f.wrapped(['update-ref', 'refs/remotes/origin/main', stage])
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(events.read_text(), '')
            self.assertEqual(f.end(), 0)
            saved = json.loads(f.snapshot.read_text())
            self.assertEqual(saved['stage_commits'], [stage])
            self.assertEqual(saved['base_tips']['refs/heads/main'], f.base)
        self.fixture(check)

    def test_unchanged_pass_skips_optional_evidence_and_required_validation_still_runs(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            with patch.object(f.b, 'transport', wraps=f.b.transport) as transport, \
                    patch.object(f.b, 'stage_commits', side_effect=boundary.BoundaryError(18, 'Evidence unavailable')) as evidence:
                self.assertEqual(f.end(), 0)
                evidence.assert_not_called()
                self.assertEqual([call for call in transport.call_args_list if call.args[1][0] == 'fetch'], [])
                self.assertIsNone(json.loads(f.snapshot.read_text())['stage_commits'])
                head = f.commit('stage evidence unavailable')
                self.assertEqual(f.end(), 0)
                evidence.assert_called_once()
            saved = json.loads(f.snapshot.read_text())
            self.assertEqual(saved['end_head'], head)
            self.assertIsNone(saved['stage_commits'])
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 0)
            self.assertEqual(f.b.publish('ticket', 'main', '', head, None), 0)
        self.fixture(check)

    def test_evidence_failure_does_not_override_required_remote_change_decision(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            head = f.commit('forward base')
            f.git('push', '-q', 'origin', head + ':refs/heads/main')
            transport = f.b.transport
            fetches = []
            def refuse_first_fetch(pin, args, code, **kwargs):
                if args[0] == 'fetch':
                    fetches.append(args)
                    if len(fetches) == 1:
                        raise boundary.BoundaryError(18, 'Evidence fetch unavailable')
                return transport(pin, args, code, **kwargs)
            with patch.object(f.b, 'transport', side_effect=refuse_first_fetch):
                self.assertEqual(f.end(), 20)
            self.assertEqual(len(fetches), 2)
            self.assertIsNone(json.loads(f.snapshot.read_text())['stage_commits'])
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 20)
        self.fixture(check)

    def test_file_clone_transfers_a_real_pack_without_denials(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            destination = f.root / 'packed clone'
            p, events = f.wrapped(['clone', '--branch', 'main', f.origin.as_uri(), str(destination)])
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(events.read_text(), '')
            self.assertTrue(list((destination / '.git/objects/pack').glob('*.pack')))
            self.assertEqual(f.git('-C', str(destination), 'rev-parse', 'HEAD'), f.base)
            self.assertEqual(f.end(), 0)
        self.fixture(check)

    def test_forced_pack_and_many_object_fetches_and_gc_have_no_denials(self):
        for count, options in ((2, ['-c', 'fetch.unpackLimit=1']), (150, [])):
            with self.subTest(objects=count):
                def check(f):
                    source = f.root / 'pack source'
                    f.git('clone', '-q', '--branch', 'main', str(f.origin), str(source))
                    head = f.base
                    for i in range(count):
                        head = f.git('-C', str(source), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.com',
                                     'commit-tree', f.base + '^{tree}', '-p', head, '-m', 'test: pack object ' + str(i))
                    f.git('-C', str(source), 'push', '-q', 'origin', head + ':refs/heads/pack-source')
                    self.assertEqual(f.begin(), 0)
                    self.assertFalse(list((f.repo / '.git/objects/pack').glob('*.pack')))
                    p, events = f.wrapped([*options, 'fetch', 'origin', 'pack-source'])
                    self.assertEqual(p.returncode, 0, p.stderr)
                    self.assertEqual(events.read_text(), '')
                    self.assertTrue(list((f.repo / '.git/objects/pack').glob('*.pack')))
                    self.assertEqual(f.git('rev-parse', 'FETCH_HEAD'), head)
                    p, events = f.wrapped(['gc'], 'gc-wrapper')
                    self.assertEqual(p.returncode, 0, p.stderr)
                    self.assertEqual(events.read_text(), '')
                    self.assertEqual(f.end(), 0)
                self.fixture(check)

    def test_read_helpers_allow_local_queries_and_deny_remote_write_protocols(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            for i, args in enumerate((['cat-file', '-t', f.base], ['rev-list', 'HEAD'],
                                      ['for-each-ref', '--format=%(refname)'],
                                      ['fetch-pack', str(f.origin), 'refs/heads/main'])):
                p, events = f.wrapped(args, 'read-' + str(i))
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertEqual(events.read_text(), '')
            # Capabilities and options do not open a network connection.
            for scheme in ('http', 'https'):
                p, events = f.wrapped(['remote-' + scheme, 'origin', scheme + '://example.invalid/repository'],
                                      'helper-' + scheme, input='capabilities\noption verbosity 1\n\n')
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertIn('fetch', p.stdout)
                self.assertEqual(events.read_text(), '')
                for n, request in enumerate(('push HEAD:refs/heads/main\n', 'list for-push\n', 'export\n',
                                              'connect git-receive-pack\n', 'stateless-connect git-receive-pack\n',
                                              'option servpath git-receive-pack\n')):
                    p, events = f.wrapped(['remote-' + scheme, 'origin', scheme + '://example.invalid/repository'],
                                          'write-' + scheme + str(n), input=request)
                    self.assertEqual(p.returncode, 25, p.stderr)
                    self.assertEqual(json.loads(events.read_text())['operation'], 'remote-' + scheme)
            for n, args in enumerate((['fetch-pack', '--exec=git-receive-pack', str(f.origin), 'main'],
                                      ['fetch-pack', '--upload-pa=git-receive-pack', str(f.origin), 'main'],
                                      ['upload-pack', 'https://example.invalid/repository'],
                                      ['-c', 'uploadpack.packObjectsHook=fixture-command', 'upload-pack', str(f.origin)],
                                      ['receive-pack', str(f.origin)])):
                p, _ = f.wrapped(args, 'override-' + str(n))
                self.assertEqual(p.returncode, 25, p.stderr)
            self.assertEqual(f.tip('main'), f.base)
            self.assertEqual(f.end(), 25)
        self.fixture(check)

    def test_http_read_options_from_installed_git_client_trace(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            directory = f.root / 'recording-helper'; directory.mkdir()
            helper = directory / 'git-remote-fake'
            script = directory / 'record.py'
            helper.write_text('#!/bin/sh\nexec ' + shlex.quote(sys.executable) + ' -I -B ' + shlex.quote(str(script)) + '\n')
            helper.chmod(0o700)
            # Record a real client's stdin. No pack is supplied, so the client
            # fails after negotiation; every transport here is this local helper.
            script.write_text('import os, sys\n'
                              'with open(os.environ["TRACE_FILE"], "a") as out:\n'
                              ' for line in sys.stdin:\n'
                              '  out.write(line); out.flush()\n'
                              '  if line == "capabilities\\n": print("option\\nfetch\\n", flush=True)\n'
                              '  elif line.startswith("option "): print("ok", flush=True)\n'
                              '  elif line == "list\\n": print("' + '1' * 40 + ' refs/heads/main\\n' + '1' * 40 + ' HEAD\\n", flush=True)\n'
                              '  elif line == "\\n": print("", flush=True); break\n')
            fetch_flags = (['--depth=1'], ['--shallow-since=2000-01-01'], ['--shallow-exclude=topic'],
                           ['--deepen=1'], ['--filter=blob:none'], ['--refetch'], ['-4'], ['-6'],
                           ['--tags'], ['--prune'], ['-k'], ['--atomic'], ['--update-shallow'])
            clone_flags = (['--reject-shallow'], ['--depth=1'], ['--bare'], ['--mirror'],
                           ['--single-branch'], ['--no-tags'], ['--filter=blob:none'])
            cases = [('fetch', flags) for flags in fetch_flags] + [('clone', flags) for flags in clone_flags]
            cases.append(('fetch', ['--upload-pack=x']))
            options, service_options = set(), set()
            traces = {}
            for i, (operation, flags) in enumerate(cases):
                trace = directory / ('trace-' + str(i))
                # Isolate client configuration side effects, including promisor
                # settings from --filter, to each temporary repository.
                repo = directory / ('repo-' + str(i))
                f.git('init', '-q', str(repo))
                args = [operation, *flags, 'fake::x']
                args += ['main'] if operation == 'fetch' else [str(directory / ('clone-' + str(i)))]
                subprocess.run([f.real, '-C', str(repo), *args], cwd=f.root,
                               env={**f.env, 'PATH':str(directory) + os.pathsep + f.env['PATH'],
                                    'GIT_ALLOW_PROTOCOL':'fake', 'TRACE_FILE':str(trace)},
                               capture_output=True, text=True, timeout=10)
                lines = {line for line in trace.read_text().splitlines() if line.startswith('option ')}
                self.assertTrue(lines, (operation, flags))
                traces[(operation, tuple(flags))] = lines
                (service_options if '--upload-pack=x' in flags else options).update(lines)
            self.assertIn('option updateshallow yes', traces[('fetch', ('--update-shallow',))])
            self.assertIn('option update-shallow true', traces[('fetch', ('--update-shallow',))])
            self.assertIn('option rejectshallow 1', traces[('clone', ('--reject-shallow',))])
            self.assertIn('option servpath x', service_options)
            requests = 'capabilities\n' + '\n'.join(sorted(options)) + '\n\n'
            print('\nTraced read-helper options (' + f.git('--version') + '): ' + ', '.join(sorted(options)), flush=True)
            for scheme in ('http', 'https'):
                args = ['remote-' + scheme, 'origin', scheme + '://example.invalid/repository']
                raw = subprocess.run([f.real, *args], env=f.env, cwd=f.repo, input=requests,
                                     capture_output=True, text=True, timeout=10)
                self.assertEqual(raw.returncode, 0, raw.stderr)
                p, events = f.wrapped(args, 'traced-' + scheme, input=requests)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertEqual(p.stdout, raw.stdout)
                self.assertEqual(events.read_text(), '')
            self.assertEqual(f.end(), 0)
            for scheme in ('http', 'https'):
                for i, line in enumerate(sorted(service_options - options)):
                    p, events = f.wrapped(['remote-' + scheme, 'origin', scheme + '://example.invalid/repository'],
                                          'service-' + scheme + str(i), input=line + '\n')
                    self.assertEqual(p.returncode, 25, p.stderr)
                    self.assertTrue(events.read_text())
            self.assertEqual(f.end(), 25)
        self.fixture(check)

    def test_http_helper_fallback_stays_filtered_and_upload_pack_stream_is_lossless(self):
        with tempfile.TemporaryDirectory(prefix='helper-protocol-') as scratch:
            root = Path(scratch)
            marker = root / 'write-command-ran'
            helper = root / 'helper.py'
            helper.write_text('import pathlib, sys\n'
                              'for line in sys.stdin.buffer:\n'
                              ' if line == b"stateless-connect git-upload-pack\\n":\n'
                              '  if sys.argv[1] == "fallback": print("fallback", flush=True)\n'
                              '  else:\n'
                              '   sys.stdout.buffer.write(b"\\n"); sys.stdout.buffer.flush()\n'
                              '   sys.stdout.buffer.write(sys.stdin.buffer.read()); sys.stdout.buffer.flush(); break\n'
                              ' elif line.startswith(b"option verbosity "): print("ok", flush=True)\n'
                              ' elif line == b"\\n": break\n'
                              ' else: pathlib.Path(sys.argv[2]).touch(); sys.exit(13)\n')
            entry = ('import runpy, sys; m=runpy.run_path(sys.argv[1]); '
                     'sys.exit(m["remote_read_helper"]([sys.executable, sys.argv[2], sys.argv[3], sys.argv[4]], lambda:25))')
            def run(mode, data):
                return subprocess.run([sys.executable, '-I', '-B', '-c', entry, str(SCRIPTS / 'bureau-boundary.py'),
                                       str(helper), mode, str(marker)], input=data, capture_output=True, timeout=10)
            p = run('fallback', b'stateless-connect git-upload-pack\noption verbosity 1\n\n')
            self.assertEqual((p.returncode, p.stdout), (0, b'fallback\nok\n'), p.stderr)
            p = run('fallback', b'stateless-connect git-upload-pack\npush HEAD:refs/heads/main\n')
            self.assertEqual(p.returncode, 25, p.stderr)
            self.assertFalse(marker.exists())
            payload = b'0008test0000\x00\xff' * 16384
            p = run('stream', b'stateless-connect git-upload-pack\n' + payload)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stdout, b'\n' + payload)

    def test_ticket_advance_holds_and_target_base_cannot_be_ticket(self):
        def check(f):
            self.assertEqual(f.begin(target='main'), 0)
            f.commit('unexpected ticket writer')
            f.git('push', '-q', 'origin', 'ticket')
            self.assertEqual(f.end(), 25)
            with self.assertRaises(boundary.BoundaryError) as invalid:
                boundary.Boundary(f.repo, f.root / 'invalid.json').begin('ticket', 'main', 'ticket', f.snapshot, 'qa')
            self.assertEqual(invalid.exception.code, 24)
        self.fixture(check)

    def test_protected_base_deletion_and_non_forward_rewrite_hold(self):
        for deleted in (True, False):
            with self.subTest(deleted=deleted):
                def check(f):
                    self.assertEqual(f.begin(), 0)
                    if deleted:
                        f.git('--git-dir=' + str(f.origin), 'update-ref', '-d', 'refs/heads/main')
                    else:
                        replacement = f.git('commit-tree', f.base + '^{tree}', '-m', 'test: separate root')
                        f.git('push', '-q', '--force', 'origin', replacement + ':refs/heads/main')
                    self.assertEqual(f.end(), 25)
                    self.assertEqual(json.loads(f.state.read_text())['blocked'], 25)
                self.fixture(check)

    def test_replacement_cannot_disguise_bypass_rewrite_and_wrapped_replace_is_denied(self):
        for wrapped in (False, True):
            with self.subTest(wrapped=wrapped):
                def check(f):
                    self.assertEqual(f.begin(), 0)
                    root = f.git('commit-tree', f.base + '^{tree}', '-m', 'test: unrelated root')
                    child = f.git('commit-tree', f.base + '^{tree}', '-p', f.base, '-m', 'test: fake forward')
                    f.git('push', '-q', '--force', 'origin', root + ':refs/heads/main')
                    if wrapped:
                        p, events = f.wrapped(['replace', root, child])
                        self.assertEqual(p.returncode, 25, p.stderr)
                        self.assertEqual(json.loads(events.read_text())['operation'], 'replace')
                        self.assertEqual(f.git('replace', '-l'), '')
                    # Raw replacement proves the ancestry backstop independently
                    # of the command-denial hold. Ordinary Git is fooled.
                    f.git('replace', root, child)
                    f.git('merge-base', '--is-ancestor', f.base, root)
                    self.assertEqual(f.end(), 25)
                    self.assertEqual(json.loads(f.state.read_text())['blocked'], 25)
                self.fixture(check)

    def test_publication_confirmation_ignores_replacement_ancestry(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            self.assertEqual(f.end(), 0)
            unpublished = f.git('commit-tree', f.base + '^{tree}', '-m', 'test: unpublished root')
            fake = f.git('commit-tree', f.base + '^{tree}', '-p', unpublished, '-m', 'test: fake publication')
            f.git('replace', f.base, fake)
            f.git('merge-base', '--is-ancestor', unpublished, f.base)
            self.assertEqual(f.b.confirms('ticket', 'main', '', unpublished), 18)
            self.assertEqual(f.b.confirms('ticket', 'main', '', f.base), 0)
        self.fixture(check)

    def test_graft_cannot_disguise_rewrite(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            root = f.git('commit-tree', f.base + '^{tree}', '-m', 'test: unrelated root')
            f.git('push', '-q', '--force', 'origin', root + ':refs/heads/main')
            grafts = f.repo / '.git/info/grafts'
            grafts.write_text(root + ' ' + f.base + '\n')
            # --no-replace-objects alone still trusts the checkout graft.
            f.git('--no-replace-objects', 'merge-base', '--is-ancestor', f.base, root)
            self.assertEqual(f.end(), 25)
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 25)
        self.fixture(check)

    def test_graft_cannot_confirm_unpublished_commit(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            self.assertEqual(f.end(), 0)
            unpublished = f.git('commit-tree', f.base + '^{tree}', '-m', 'test: unpublished root')
            (f.repo / '.git/info/grafts').write_text(f.base + ' ' + unpublished + '\n')
            f.git('--no-replace-objects', 'merge-base', '--is-ancestor', unpublished, f.base)
            self.assertEqual(f.b.confirms('ticket', 'main', '', unpublished), 18)
            self.assertEqual(f.b.confirms('ticket', 'main', '', f.base), 0)
        self.fixture(check)

    def test_real_wrapped_shallow_fetch_keeps_forward_base_classification(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            independent = f.root / 'independent'
            f.git('clone', '-q', '--branch', 'main', str(f.origin), str(independent))
            for args in (('config', 'user.name', 'Fixture'), ('config', 'user.email', 'fixture@example.com'),
                         ('commit', '--allow-empty', '-qm', 'test: independent'), ('push', '-q', 'origin', 'main')):
                f.git('-C', str(independent), *args)
            new = f.tip('main')
            p, events = f.wrapped(['fetch', '--depth=1', 'origin', 'main'])
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(events.read_text(), '')
            self.assertIn(new, (f.repo / '.git/shallow').read_text())
            truncated = subprocess.run([f.real, '-C', str(f.repo), '--no-replace-objects',
                                        'merge-base', '--is-ancestor', f.base, new], env=f.env, timeout=10)
            self.assertEqual(truncated.returncode, 1)
            self.assertEqual(f.end(), 20)
            self.assertEqual(json.loads(f.snapshot.read_text())['stage_commits'], [])
        self.fixture(check)

    def test_tampered_commit_graph_cannot_disguise_rewrite(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            root = f.git('commit-tree', f.base + '^{tree}', '-m', 'test: unrelated root')
            new = f.git('commit-tree', f.base + '^{tree}', '-p', root, '-m', 'test: rewritten tip')
            f.git('update-ref', 'refs/heads/rewritten', new)
            f.git('push', '-q', '--force', 'origin', new + ':refs/heads/main')
            f.git('-c', 'commitGraph.generationVersion=1', 'commit-graph', 'write', '--reachable')
            graph = f.repo / '.git/objects/info/commit-graph'
            data = bytearray(graph.read_bytes())
            self.assertEqual(data[:6], b'CGPH\x01\x01')
            chunks = {bytes(data[8 + 12*i:12 + 12*i]): struct.unpack_from('>Q', data, 12 + 12*i)[0]
                      for i in range(data[6])}
            count = struct.unpack_from('>I', data, chunks[b'OIDF'] + 255*4)[0]
            ids = [data[chunks[b'OIDL'] + i*20:chunks[b'OIDL'] + (i+1)*20].hex() for i in range(count)]
            # CDAT stores tree hash, parent positions, then generation/time.
            root_offset = chunks[b'CDAT'] + ids.index(root)*36
            struct.pack_into('>I', data, root_offset + 20, ids.index(f.base))
            for sha, generation in ((root, 2), (new, 3)):
                offset = chunks[b'CDAT'] + ids.index(sha)*36 + 28
                stamp = struct.unpack_from('>I', data, offset)[0] & 3
                struct.pack_into('>I', data, offset, generation*4 + stamp)
            data[-20:] = hashlib.sha1(data[:-20]).digest()
            graph.chmod(0o600)
            graph.write_bytes(data)
            f.git('-c', 'core.commitGraph=true', 'merge-base', '--is-ancestor', f.base, new)
            actual = subprocess.run([f.real, '-C', str(f.repo), '-c', 'core.commitGraph=false',
                                     'merge-base', '--is-ancestor', f.base, new], env=f.env, timeout=10)
            self.assertEqual(actual.returncode, 1)
            # The old private transport also reads the checkout's forged graph.
            pin = json.loads(f.state.read_text())
            with f.b.transport_context(pin) as (command, env):
                shared = subprocess.run([*command, '-c', 'core.commitGraph=true', 'merge-base',
                                         '--is-ancestor', f.base, new], env=env, timeout=10)
                self.assertEqual(shared.returncode, 0)
            self.assertEqual(f.end(), 25)
        self.fixture(check)

    def test_stage_evidence_ignores_checkout_grafts_and_shallow_metadata(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            stage = f.commit('first stage commit')
            head = f.commit('second stage commit')
            (f.repo / '.git/info/grafts').write_text(head + ' ' + f.base + '\n')
            (f.repo / '.git/shallow').write_text(head + '\n')
            self.assertEqual(f.git('--no-replace-objects', 'rev-list', head, '--not', f.base), head)
            self.assertEqual(f.end(), 0)
            self.assertEqual(json.loads(f.snapshot.read_text())['stage_commits'], [head, stage])
        self.fixture(check)

    def test_relative_credential_store_works_in_transport_and_private_history(self):
        def check(f):
            store = f.repo / '.git/probe-credentials'
            store.write_text('https://fixture:stored-fixture@example.com\n')
            store.chmod(0o600)
            f.git('config', 'credential.helper', 'store --file=.git/probe-credentials')
            self.assertEqual(f.begin(), 0)
            pin = json.loads(f.state.read_text())
            # Later checkout configuration must not replace the pinned helper.
            f.git('config', 'credential.helper', 'store --file=.git/missing-credentials')
            real_run = subprocess.run
            def credential_input(args, *positional, **kwargs):
                # Supply stdin to the real credential command without any network.
                if args[-2:] == ['credential', 'fill']:
                    kwargs['input'] = 'protocol=https\nhost=example.com\n\n'
                return real_run(args, *positional, **kwargs)
            with patch.object(boundary.subprocess, 'run', side_effect=credential_input):
                expected = f.b.transport(pin, ['credential', 'fill'], 18)
                self.assertIn('username=fixture', expected)
                self.assertIn('password=stored-fixture', expected)
                with f.b.transport_context(pin, history=True) as context:
                    self.assertEqual(f.b.transport(pin, ['credential', 'fill'], 18, context=context), expected)
                    gitdir = Path(context[0][1].split('=', 1)[1])
                    selected = Path(f.b.history_read(context, 'rev-parse', '--absolute-git-dir').stdout.decode().strip())
                    self.assertEqual(selected.resolve(), gitdir.resolve())
                    self.assertEqual(f.b.history_read(context, 'config', '--get', 'credential.helper').stdout,
                                     b'store --file=.git/probe-credentials\n')
        self.fixture(check)

    def test_private_history_has_independent_objects_sanitized_environment_and_reuse(self):
        def check(f):
            f.git('config', 'core.commitGraph', 'true')
            self.assertEqual(f.begin(), 0)
            pin = json.loads(f.state.read_text())
            injected = {key:'fixture-invalid' for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR',
                        'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_INDEX_FILE',
                        'GIT_SHALLOW_FILE', 'GIT_CONFIG', 'GIT_CONFIG_COUNT', 'GIT_NAMESPACE',
                        'GIT_REPLACE_REF_BASE', 'GIT_GRAFT_FILE', 'GIT_EXEC_PATH')}
            # Object format comes from pinned remote hashes, not local config.
            # Repository locators and temporary-root overrides cannot redirect it.
            with f.b.transport_context(pin, history=True) as context:
                gitdir = Path(context[0][1].split('=', 1)[1])
                self.assertFalse(gitdir.is_relative_to(f.repo))
                self.assertFalse((gitdir / 'objects').is_symlink())
                self.assertFalse((gitdir / 'objects/info/alternates').exists())
                self.assertFalse((gitdir / 'shallow').exists())
                self.assertEqual(gitdir.parent.stat().st_mode & 0o777, 0o700)
                env = context[1]
                for key in injected:
                    if key not in ('GIT_GRAFT_FILE', 'GIT_REPLACE_REF_BASE'): self.assertNotIn(key, env)
                self.assertEqual(Path(env['GIT_GRAFT_FILE']).read_bytes(), b'')
                self.assertEqual(env['GIT_REPLACE_REF_BASE'], 'refs/bureau-empty-replace/')
                self.assertEqual(f.b.history_read(context, 'config', '--bool', 'core.commitGraph').stdout, b'false\n')
                self.assertEqual(f.b.history_read(context, 'rev-parse', '--is-shallow-repository').stdout, b'false\n')
            self.assertTrue(gitdir.parent.exists())
            with patch.dict(os.environ, {**injected, 'TMPDIR':str(f.repo)}):
                with f.b.history(pin, [f.base]) as context:
                    self.assertTrue(f.b.ancestor(context, f.base, f.base))
            self.assertEqual(Path(context[0][1].split('=', 1)[1]), gitdir)
            fresh = boundary.Boundary(f.repo, f.root / 'shallow.json')
            transport = fresh.transport
            paths = []
            def shallow_fetch(pin, args, code, context=None, **kwargs):
                result = transport(pin, args, code, context=context, **kwargs)
                gitdir = Path(context[0][1].split('=', 1)[1])
                paths.append(gitdir.parent)
                (gitdir / 'shallow').write_text(f.base + '\n')
                return result
            with patch.object(fresh, 'transport', side_effect=shallow_fetch):
                with self.assertRaises(boundary.BoundaryError) as incomplete:
                    with fresh.history(pin, [f.base]): self.fail('Shallow history accepted')
                self.assertEqual(incomplete.exception.code, 24)
            self.assertTrue(paths)
            self.assertTrue(all((path / 'repo.git/shallow').exists() for path in paths))
        self.fixture(check)

    def test_exit_code_docs_keep_forward_advances_separate_from_rewrite_holds(self):
        sentence = ('A forward base advance returns 20 for fresh preparation, including a bypass publication '
                    'of stage commits that is indistinguishable from an independent advance; protected-ref '
                    'deletions and non-forward base rewrites hold with 25.')
        obsolete = 'a base containing unvalidated local stage work holds with 25'
        for path in (ROOT / 'docs/exit-codes.md', ROOT / 'docs/site/exit-codes.html'):
            with self.subTest(document=path.name):
                text = ' '.join(path.read_text().split())
                self.assertIn(sentence, text)
                self.assertNotIn(obsolete, text)

    def test_remote_read_failure_and_lease_preservation(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            head = f.commit('lease')
            self.assertEqual(f.end(), 0)
            with self.assertRaises(boundary.BoundaryError) as rejected:
                f.b.publish('ticket', 'main', '', head, '0' * 40)
            self.assertEqual(rejected.exception.code, 19)
            self.assertEqual(f.b.publish('ticket', 'main', '', head, f.base), 0)
            # Removing the origin makes an actual remote read fail, rather
            # than accidentally accepting movable local tracking refs.
            f.origin.rename(f.root / 'offline.git')
            with self.assertRaises(boundary.BoundaryError) as failed: f.end()
            self.assertEqual(failed.exception.code, 18)
        self.fixture(check)

    def test_both_provider_children_and_goal_cannot_swallow_denial(self):
        # No real provider is invoked. The stub swallows Git's exit and emits
        # a successful result, so only the adapter-owned event can hold it.
        pspec = importlib.util.spec_from_file_location('boundary_provider', SCRIPTS / 'bureau-provider.py')
        provider = importlib.util.module_from_spec(pspec); pspec.loader.exec_module(provider)
        for runner, goal, credentials in [('claude', False, 'off'), ('claude', True, 'keep'), ('codex', False, 'keep')]:
            with self.subTest(runner=runner, goal=goal, credentials=credentials):
                def check(f):
                    binaries = f.root / 'bin'; binaries.mkdir()
                    fake = binaries / runner
                    fake.write_text('#!' + sys.executable + '\nimport json, pathlib, subprocess, sys\n'
                                    + 'prompt = sys.stdin.read()\n'
                                    + 'subprocess.run(["git", "push", "origin", "HEAD:refs/heads/main"], capture_output=True)\n'
                                    + 'if "-o" in sys.argv: pathlib.Path(sys.argv[sys.argv.index("-o")+1]).write_text("Completed.")\n'
                                    + 'print(json.dumps({"result":"Completed."}))\n')
                    fake.chmod(0o755)
                    os.environ['PATH'] = str(binaries) + os.pathsep + f.env['PATH']
                    evidence = f.root / 'provider'; evidence.mkdir()
                    options = provider.configuration('implement', {'agents':{'runner':runner}}, os.environ)
                    options.update(untrusted_env='default', untrusted_git_credentials=credentials,
                                   boundary_attempts=str(f.attempts))
                    prompt = '/goal Finish the task.' if goal else 'Finish the task.'
                    code, text, metadata = provider._run(options, prompt, '', f.repo, evidence)
                    self.assertEqual(code, 25)
                    self.assertEqual(text, '')
                    self.assertEqual(metadata['failure_cause'], 'human_hold')
                    self.assertEqual(f.tip('main'), f.base)
                    self.assertEqual(json.loads(f.attempts.read_text())['operation'], 'push')
                    self.assertEqual(json.loads((evidence / 'publication-boundary.json').read_text())['attempts'][0]['repository_scope'], 'stage')
                    # Negative control: the parent still has ordinary PATH.
                    f.git('push', '-q', 'origin', 'ticket')
                    self.assertEqual(f.tip('ticket'), f.base)
                self.fixture(check)

    def test_all_agent_gh_commands_are_denied_without_logging_arguments(self):
        def check(f):
            env, events = boundary.child_environment(f.env, f.root / 'gh boundary', 'conflict_resolver', 'repository')
            for args in ([], ['pr', 'merge', '7'], ['pr', 'view', '7'], ['api', 'graphql'],
                         ['auth', 'token'], ['extension', 'exec', 'fixture'], ['custom-alias'], ['--help']):
                result = subprocess.run(['gh', *args, 'argument-must-not-be-logged'], env=env, cwd=f.repo,
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 25)
            rows = [json.loads(line) for line in events.read_text().splitlines()]
            self.assertEqual(len(rows), 8)
            self.assertTrue(all(row['operation'] == 'gh' and row['stage'] == 'conflict_resolver' for row in rows))
            self.assertNotIn('argument-must-not-be-logged', events.read_text())
            self.assertEqual(env['HOME'], f.env['HOME'])
            self.assertEqual(list(Path(env['GH_CONFIG_DIR']).iterdir()), [])
            # A second pass cannot reuse a previous child configuration.
            again, _ = boundary.child_environment(f.env, f.root / 'gh boundary', 'implement', 'repository')
            self.assertNotEqual(again['GH_CONFIG_DIR'], env['GH_CONFIG_DIR'])
        self.fixture(check)

    def test_gh_boundary_after_both_filters_for_all_provider_paths(self):
        pspec = importlib.util.spec_from_file_location('gh_boundary_provider', SCRIPTS / 'bureau-provider.py')
        provider = importlib.util.module_from_spec(pspec); pspec.loader.exec_module(provider)
        for mode in ('default', 'clean'):
            for runner, stage, goal in (('claude', 'implement', False), ('claude', 'implement', True),
                                        ('codex', 'implement', False), ('claude', 'conflict_resolver', False)):
                with self.subTest(mode=mode, runner=runner, stage=stage, goal=goal):
                    def check(f):
                        binaries = f.root / 'bin'; binaries.mkdir()
                        fake = binaries / runner
                        fake.write_text('#!' + sys.executable + '\nimport json, os, pathlib, subprocess, sys\n'
                            'sys.stdin.read()\n'
                            'assert os.environ["GH_PROMPT_DISABLED"] == "1"\n'
                            'assert os.environ["GIT_TERMINAL_PROMPT"] == "0"\n'
                            'assert not list(pathlib.Path(os.environ["GH_CONFIG_DIR"]).iterdir())\n'
                            'assert pathlib.Path(os.environ["HOME"], "operator-login").read_text() == "kept"\n'
                            'assert "GH_TOKEN" not in os.environ and "GITHUB_TOKEN" not in os.environ\n'
                            'subprocess.run(["gh", "pr", "merge", "7"], capture_output=True)\n'
                            'if "-o" in sys.argv: pathlib.Path(sys.argv[sys.argv.index("-o")+1]).write_text("Completed.")\n'
                            'print(json.dumps({"result":"Completed."}))\n')
                        fake.chmod(0o755)
                        (f.root / 'operator-login').write_text('kept')
                        operator = f.root / 'operator-gh'; operator.mkdir()
                        (operator / 'hosts.yml').write_text('synthetic stored login')
                        os.environ.update(PATH=str(binaries) + os.pathsep + f.env['PATH'], GH_CONFIG_DIR=str(operator),
                                          GH_TOKEN='fixture-token', GITHUB_TOKEN='fixture-token', GH_PROMPT_DISABLED='0',
                                          CLAUDE_CONFIG_DIR=str(f.root))
                        evidence = f.root / 'provider'; evidence.mkdir()
                        options = provider.configuration(stage, {'agents':{'runner':runner}}, os.environ)
                        options.update(untrusted_env=mode, untrusted_git_credentials='keep', boundary_attempts=str(f.attempts))
                        result = provider._run(options, '/goal Finish.' if goal else 'Finish.', '', f.repo, evidence)
                        self.assertEqual(result[0], 25)
                        self.assertEqual(result[2]['failure_cause'], 'human_hold')
                        self.assertEqual(json.loads(f.attempts.read_text())['operation'], 'gh')
                        self.assertEqual((operator / 'hosts.yml').read_text(), 'synthetic stored login')
                        self.assertEqual(os.environ['GH_CONFIG_DIR'], str(operator))
                        self.assertFalse(list((evidence / 'git-boundary').glob('gh-empty-*')))
                    self.fixture(check)

    def test_known_pr_snapshots_hold_state_head_and_target_changes(self):
        for change in ({}, {'state':'MERGED', 'mergeCommit':{'oid':'a' * 40}},
                       {'headRefOid':'b' * 40}, {'baseRefName':'release'}, {'headRefName':'other'}):
            with self.subTest(change=change):
                def check(f):
                    pull = dict(number=7, state='OPEN', headRefOid=f.base, headRefName='ticket',
                                baseRefName='main', mergeCommit=None)
                    reads = []
                    def github(*args):
                        reads.append(args)
                        return 'test/repo' if args[:2] == ('repo', 'view') else json.dumps(pull)
                    with patch.object(f.b, 'github', side_effect=github):
                        self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'conflict_resolver', '7'), 0)
                        before = json.loads(f.snapshot.read_text())['pr']
                        self.assertEqual(before, pull)
                        pull.update(change)
                        self.assertEqual(f.end(), 25 if change else 0)
                        self.assertEqual(json.loads(f.snapshot.read_text())['end_pr'], pull)
                        self.assertEqual(reads[1][reads[1].index('--repo') + 1], 'test/repo')
                        self.assertEqual(reads[-1][reads[-1].index('--repo') + 1], 'test/repo')
                        if change:
                            self.assertEqual(json.loads(f.state.read_text())['blocked'], 25)
                            event = json.loads(f.state.with_suffix('.events.jsonl').read_text().splitlines()[-1])
                            self.assertEqual((event['before'], event['after']), (before, pull))
                self.fixture(check)

    def test_shell_branch_fallback_discovers_pr_and_holds_accepted_merge(self):
        self.check_shell_branch_fallback_discovers_pr_and_holds_accepted_merge()

    def test_shell_branch_tag_collision_discovers_pr_and_holds_accepted_merge(self):
        self.check_shell_branch_fallback_discovers_pr_and_holds_accepted_merge(tag_collision=True)

    def check_shell_branch_fallback_discovers_pr_and_holds_accepted_merge(self, tag_collision=False):
        def check(f):
            config = f.repo / '.bureau.json'; config.write_text('{}')
            head = f.commit('accepted merge')
            f.git('push', '-q', 'origin', 'ticket')
            if tag_collision: f.git('tag', 'ticket')
            pull = dict(number=7, state='OPEN', headRefOid=head, headRefName='ticket',
                        baseRefName='main', mergeCommit=None)
            response = f.root / 'pull.json'; response.write_text(json.dumps(pull))
            binaries = f.root / 'bin'; binaries.mkdir()
            fake = binaries / 'gh'
            fake.write_text('#!' + sys.executable + '\nimport json, os, pathlib, subprocess, sys\n'
                'args = sys.argv[1:]\n'
                'with open(os.environ["FIXTURE_READS"], "a") as log: log.write(json.dumps(args) + "\\n")\n'
                'response = pathlib.Path(os.environ["FIXTURE_PULL"])\n'
                'pull = json.loads(response.read_text())\n'
                'if args[:2] == ["pr", "list"]:\n'
                '    if args[args.index("--head") + 1] == "ticket": print(pull["number"])\n'
                'elif args[:2] == ["repo", "view"]: print("test/repo")\n'
                'elif args[:2] == ["pr", "view"]: print(json.dumps(pull))\n'
                'elif args[:2] == ["pr", "merge"]:\n'
                '    subprocess.run(["git", "--git-dir=" + os.environ["FIXTURE_ORIGIN"], "update-ref",\n'
                '                    "refs/heads/main", pull["headRefOid"]], check=True, timeout=10)\n'
                '    pull.update(state="MERGED", mergeCommit={"oid":pull["headRefOid"]})\n'
                '    response.write_text(json.dumps(pull))\n'
                'else: sys.exit(99)\n')
            fake.chmod(0o755)
            reads = f.root / 'reads.jsonl'
            script = '''set -euo pipefail
source "$1"
unset BRANCH FEATURE_BRANCH _BUREAU_BOUNDARY_BRANCH PR_NUMBER QA_PR OPEN_PR_AT_START
unset BUREAU_BOUNDARY_BASE_REF PR_BASE_REF QA_BASE_REF
bureau_agent_boundary_begin implement "$2"
gh pr merge 7
bureau_agent_boundary_end "$2" "$3"
'''
            result = subprocess.run(['/bin/bash', '-c', script, 'fixture', str(SCRIPTS / 'bureau-config.sh'),
                                     str(f.snapshot), str(f.attempts)], cwd=f.repo,
                                    env={**f.env, 'BUREAU_CONFIG':str(config), 'PATH':str(binaries) + os.pathsep + f.env['PATH'],
                                         'FIXTURE_READS':str(reads), 'FIXTURE_PULL':str(response), 'FIXTURE_ORIGIN':str(f.origin)},
                                    capture_output=True, text=True, timeout=25)
            self.assertEqual(result.returncode, 25, result.stderr)
            self.assertEqual(json.loads(f.snapshot.read_text())['pr'], pull)
            pins = list((f.repo / '.git/bureau/agent-boundaries').glob('*.json'))
            self.assertEqual(len(pins), 1)
            pin = json.loads(pins[0].read_text())
            self.assertEqual(pin['ticket'], 'refs/heads/ticket')
            self.assertEqual(pin['blocked'], 25)
            self.assertEqual(f.tip('main'), head)
            calls = [json.loads(line) for line in reads.read_text().splitlines()]
            self.assertEqual(calls[0][:4], ['pr', 'list', '--head', 'ticket'])
            events = list((f.repo / '.git/bureau/agent-boundaries').glob('*.events.jsonl'))
            rows = [json.loads(line) for path in events for line in path.read_text().splitlines()]
            self.assertTrue(any(row['operation'] == 'unexpected_pr_change' for row in rows))
        self.fixture(check)

    def test_shell_branch_tag_collision_cannot_prepare_protected_base(self):
        for branch, target in (('main', ''), ('ticket', 'ticket')):
            with self.subTest(branch=branch, target=target):
                def check(f):
                    config = f.repo / '.bureau.json'; config.write_text('{}')
                    f.git('checkout', '-q', branch)
                    f.git('tag', branch)
                    script = '''set -euo pipefail
source "$1"
unset BRANCH FEATURE_BRANCH _BUREAU_BOUNDARY_BRANCH PR_NUMBER QA_PR OPEN_PR_AT_START
unset BUREAU_BOUNDARY_BASE_REF QA_BASE_REF
PR_BASE_REF="$3"
bureau_open_pr_number() { return 0; }
bureau_agent_boundary_begin implement "$2"
'''
                    result = subprocess.run(['/bin/bash', '-c', script, 'fixture', str(SCRIPTS / 'bureau-config.sh'),
                                             str(f.snapshot), target], cwd=f.repo,
                                            env={**f.env, 'BUREAU_CONFIG':str(config)},
                                            capture_output=True, text=True, timeout=20)
                    self.assertEqual(result.returncode, 24, result.stderr)
                    self.assertFalse(f.snapshot.exists())
                self.fixture(check)

    def test_shell_branch_fallback_refuses_symbolic_head_outside_heads(self):
        def check(f):
            f.git('tag', 'ticket')
            f.git('symbolic-ref', 'HEAD', 'refs/tags/ticket')
            script = 'unset BRANCH FEATURE_BRANCH _BUREAU_BOUNDARY_BRANCH\n' + self.function(
                'bureau-config.sh', 'bureau_boundary_branch') + '\nbureau_boundary_branch main ""\n'
            result = subprocess.run(['/bin/bash', '-c', script], cwd=f.repo, env=f.env,
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), '')
        self.fixture(check)

    def test_shell_branch_resolution_is_shared_and_runs_once_before_lookup(self):
        def check(f):
            config = f.repo / '.bureau.json'; config.write_text('{}')
            prefix = '''set -euo pipefail
source "$1"
unset BRANCH FEATURE_BRANCH _BUREAU_BOUNDARY_BRANCH PR_NUMBER QA_PR OPEN_PR_AT_START
unset BUREAU_BOUNDARY_BASE_REF PR_BASE_REF QA_BASE_REF
'''
            # Discovery changes HEAD after resolving it. The Git snapshot must
            # still pin the same ticket branch, without resolving HEAD again.
            script = prefix + '''bureau_open_pr_number() {
  [ "$1" = ticket ] || return 99
  git checkout -q main
}
bureau_agent_boundary_begin implement "$2"
'''
            result = subprocess.run(['/bin/bash', '-c', script, 'fixture', str(SCRIPTS / 'bureau-config.sh'), str(f.snapshot)],
                                    cwd=f.repo, env={**f.env, 'BUREAU_CONFIG':str(config)},
                                    capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            pins = list((f.repo / '.git/bureau/agent-boundaries').glob('*.json'))
            self.assertEqual(len(pins), 1)
            self.assertEqual(json.loads(pins[0].read_text())['ticket'], 'refs/heads/ticket')
            for branch, target in (('main', ''), ('ticket', 'ticket'), ('detached', '')):
                with self.subTest(branch=branch, target=target):
                    if branch == 'detached': f.git('checkout', '-q', '--detach')
                    else: f.git('checkout', '-q', branch)
                    refused = prefix + '''bureau_open_pr_number() { exit 99; }
PR_BASE_REF="$3"
bureau_agent_boundary_begin implement "$2"
'''
                    result = subprocess.run(['/bin/bash', '-c', refused, 'fixture', str(SCRIPTS / 'bureau-config.sh'),
                                             str(f.root / 'refused.snapshot'), target], cwd=f.repo,
                                            env={**f.env, 'BUREAU_CONFIG':str(config)}, capture_output=True, text=True, timeout=20)
                    self.assertEqual(result.returncode, 24, result.stderr)
                    self.assertFalse((f.root / 'refused.snapshot').exists())
        self.fixture(check)

    def test_cli_invalid_pr_refs_exit_and_latch_github_failure(self):
        for field in ('headRefName', 'baseRefName'):
            for value in ('', 'bad..name', '-invalid'):
                for action in ('begin', 'end'):
                    with self.subTest(field=field, value=value, action=action):
                        def check(f):
                            pull = dict(number=7, state='OPEN', headRefOid=f.base, headRefName='ticket',
                                        baseRefName='main', mergeCommit=None)
                            with patch.object(f.b, 'github', side_effect=lambda *args:
                                              'test/repo' if args[:2] == ('repo', 'view') else json.dumps(pull)):
                                self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'implement', '7'), 0)
                            if action == 'begin': f.snapshot.unlink()
                            pull[field] = value
                            binaries = f.root / 'bin'; binaries.mkdir()
                            fake = binaries / 'gh'
                            fake.write_text('#!' + sys.executable + '\nprint(' + repr(json.dumps(pull)) + ')\n')
                            fake.chmod(0o755)
                            result = subprocess.run([sys.executable, '-I', '-B', str(SCRIPTS / 'bureau-boundary.py'), action,
                                                     '--repo', str(f.repo), '--state', str(f.state), '--branch', 'ticket',
                                                     '--snapshot', str(f.snapshot), '--attempts', str(f.attempts)],
                                                    env={**f.env, 'PATH':str(binaries) + os.pathsep + f.env['PATH']},
                                                    capture_output=True, text=True, timeout=15)
                            self.assertEqual(result.returncode, 18, result.stderr)
                            self.assertEqual(json.loads(f.state.read_text())['blocked'], 18)
                            self.assertEqual(f.snapshot.exists(), action == 'end')
                        self.fixture(check)

    def test_cli_nested_json_exits_and_latches_github_failure(self):
        nested = '[' * 1100 + 'null' + ']' * 1100
        for action in ('begin', 'end'):
            with self.subTest(action=action):
                def check(f):
                    pull = dict(number=7, state='OPEN', headRefOid=f.base, headRefName='ticket',
                                baseRefName='main', mergeCommit=None)
                    with patch.object(f.b, 'github', side_effect=lambda *args:
                                      'test/repo' if args[:2] == ('repo', 'view') else json.dumps(pull)):
                        self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'implement', '7'), 0)
                    if action == 'begin': f.snapshot.unlink()
                    payload = json.dumps(pull).replace('"mergeCommit": null', '"mergeCommit": ' + nested)
                    response = f.root / 'response.json'; response.write_text(payload)
                    binaries = f.root / 'bin'; binaries.mkdir()
                    fake = binaries / 'gh'
                    # Emit raw hostile JSON so the boundary, not this fake, decodes it.
                    fake.write_text('#!' + sys.executable + '\nfrom pathlib import Path\nprint(Path(' +
                                    repr(str(response)) + ').read_text())\n')
                    fake.chmod(0o755)
                    command = [sys.executable, '-I', '-B', str(SCRIPTS / 'bureau-boundary.py')]
                    environment = {**f.env, 'PATH':str(binaries) + os.pathsep + f.env['PATH']}
                    result = subprocess.run([*command, action, '--repo', str(f.repo), '--state', str(f.state),
                                             '--branch', 'ticket', '--snapshot', str(f.snapshot),
                                             '--attempts', str(f.attempts)], env=environment,
                                            capture_output=True, text=True, timeout=15)
                    self.assertEqual(result.returncode, 18, result.stderr)
                    self.assertNotIn('Traceback', result.stderr)
                    self.assertEqual(json.loads(f.state.read_text())['blocked'], 18)
                    status = subprocess.run([*command, 'status', '--repo', str(f.repo), '--state', str(f.state)],
                                            env=environment, capture_output=True, text=True, timeout=10)
                    self.assertEqual(status.returncode, 18, status.stderr)
                self.fixture(check)

    def test_json_decoder_exceptions_exit_and_latch_for_all_inputs(self):
        loads = json.loads
        hostile = '{"fixture_decoder_failure":true}'
        for error in (RecursionError, MemoryError, ValueError, RuntimeError):
            for source in ('pin', 'end_state', 'status', 'snapshot', 'config', 'remote_begin', 'remote_end',
                           'attempts', 'attempts_jsonl'):
                with self.subTest(error=error.__name__, source=source):
                    def check(f):
                        pull = dict(number=7, state='OPEN', headRefOid=f.base, headRefName='ticket',
                                    baseRefName='main', mergeCommit=None)
                        with patch.object(f.b, 'github', side_effect=lambda *args:
                                          'test/repo' if args[:2] == ('repo', 'view') else json.dumps(pull)):
                            self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'implement', '7'), 0)
                        action = 'begin' if source in ('pin', 'config', 'remote_begin') else 'end'
                        if source == 'status': action = 'status'
                        argv = ['bureau-boundary.py', action, '--repo', str(f.repo), '--state', str(f.state),
                                '--branch', 'ticket', '--snapshot', str(f.snapshot), '--attempts', str(f.attempts)]
                        if source in ('pin', 'end_state', 'status'): f.state.write_text(hostile)
                        if source == 'snapshot': f.snapshot.write_text(hostile)
                        if source == 'config':
                            f.state.unlink()
                            config = f.root / 'config.json'; config.write_text(hostile)
                            argv += ['--config', str(config)]
                        if source == 'attempts': f.attempts.write_text(hostile)
                        if source == 'attempts_jsonl':
                            f.attempts.write_text('{"operation":"gh"}\n' + hostile + '\n')
                        def decode(raw, **kwargs):
                            if raw == hostile: raise error('fixture decoder failure')
                            return loads(raw, **kwargs)
                        with patch.object(sys, 'argv', argv), patch.object(boundary.json, 'loads', side_effect=decode), \
                                patch.object(boundary.Boundary, 'github', return_value=hostile), patch.object(sys, 'stderr'):
                            expected_latch = (25 if source.startswith('attempts') else
                                              24 if source in ('pin', 'end_state', 'status', 'config') else 18)
                            self.assertEqual(boundary.main(), expected_latch)
                        self.assertEqual(loads(f.state.read_text())['blocked'], expected_latch)
                    self.fixture(check)

    def boundary_cli(self, f, action, *extra):
        return subprocess.run([sys.executable, '-I', '-B', str(SCRIPTS / 'bureau-boundary.py'), action,
                               '--repo', str(f.repo), '--state', str(f.state), '--branch', 'ticket',
                               '--snapshot', str(f.snapshot), '--attempts', str(f.attempts), *extra],
                              env=f.env, capture_output=True, timeout=10)

    def test_failure_markers_hold_the_state_lock_and_preserve_denials(self):
        def check(f):
            argv = ['boundary', 'status', '--repo', str(f.repo), '--state', str(f.state)]
            flock, block = boundary.fcntl.flock, boundary.Boundary.block
            for error, code in ((boundary.BoundaryError(18, 'read failed'), 18), (OSError('unavailable'), 24)):
                for denied in (False, True):
                    with self.subTest(code=code, denied=denied):
                        f.state.unlink(missing_ok=True)
                        locks, markers, writes = [], [], []

                        def acquire(lock, mode):
                            flock(lock, mode)
                            locks.append((lock, mode))

                        def fail(args):
                            if denied: boundary.atomic(f.state, {'blocked': 25})
                            raise error

                        def record_marker(instance, requested):
                            markers.append((requested, not locks[-1][0].closed))
                            return block(instance, requested)

                        def record_write(value):
                            writes.append((value, locks[-1][0].closed))

                        expected = 25 if denied else code
                        with patch.object(sys, 'argv', argv), patch.object(sys, 'stderr') as stderr, \
                                patch.object(boundary.fcntl, 'flock', acquire), patch.object(boundary, 'execute', fail), \
                                patch.object(boundary.Boundary, 'block', record_marker):
                            stderr.write.side_effect = record_write
                            self.assertEqual(boundary.main(), expected)
                        self.assertEqual([mode for _, mode in locks], [boundary.fcntl.LOCK_EX])
                        self.assertEqual(markers, [(code, True)])
                        self.assertEqual({closed for _, closed in writes}, {True})
                        self.assertIn(f'({expected})', ''.join(value for value, _ in writes))
                        self.assertTrue(locks[0][0].closed)
                        self.assertEqual(json.loads(f.state.read_text()), {'blocked': expected})
        self.fixture(check)

    def test_lock_close_failure_preserves_allowed_and_denied_results(self):
        def check(f):
            flock = boundary.fcntl.flock

            def run(action, expected):
                argv = ['boundary', action, '--repo', str(f.repo), '--state', str(f.state),
                        '--snapshot', str(f.snapshot), '--attempts', str(f.attempts)]
                closed = []

                def acquire(lock, mode):
                    flock(lock, mode)
                    close = lock.close

                    def fail_close():
                        close()
                        closed.append(lock.closed)
                        raise OSError('lock close failed')

                    lock.close = fail_close

                with patch.object(sys, 'argv', argv), patch.object(sys, 'stderr', io.StringIO()) as stderr, \
                        patch.object(boundary.fcntl, 'flock', acquire):
                    self.assertEqual(boundary.main(), expected)
                self.assertEqual(closed, [True])
                held = 'Publication boundary is held; prepare a fresh stage (25)\n'
                self.assertEqual(stderr.getvalue(), held if expected == 25 else '')
                self.assertEqual(json.loads(f.state.read_text())['blocked'], expected)

            self.assertEqual(f.begin(), 0)
            run('status', 0)
            result, _ = f.wrapped(['push'])
            self.assertEqual(result.returncode, 25)
            run('end', 25)
            run('status', 25)
        self.fixture(check)

    def test_unopenable_lock_leaves_state_and_denial_evidence_untouched(self):
        def check(f):
            lock = f.state.with_suffix('.lock')
            lock.mkdir()
            result, _ = f.wrapped(['push'])
            self.assertEqual(result.returncode, 25)
            evidence = f.attempts.read_bytes()
            for prior in (None, b'{ "blocked": 25 }\n', b'{ "blocked": 18 }\n'):
                with self.subTest(prior=prior):
                    if prior is not None: f.state.write_bytes(prior)
                    result = self.boundary_cli(f, 'end')
                    self.assertEqual(result.returncode, 24)
                    self.assertEqual(result.stderr, b'Publication boundary unavailable; no publication authorised (24)\n')
                    if prior is None: self.assertFalse(f.state.exists())
                    else: self.assertEqual(f.state.read_bytes(), prior)
                    self.assertEqual(f.attempts.read_bytes(), evidence)
            lock.rmdir()
            self.assertEqual(self.boundary_cli(f, 'end').returncode, 25)
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 25)
        self.fixture(check)

    def test_failed_lock_setup_never_executes_or_marks(self):
        def check(f):
            argv = ['boundary', 'status', '--repo', str(f.repo), '--state', str(f.state)]
            for obj, method in ((Path, 'mkdir'), (boundary.fcntl, 'flock')):
                with self.subTest(method=method), patch.object(sys, 'argv', argv), patch.object(sys, 'stderr', io.StringIO()), \
                        patch.object(obj, method, side_effect=OSError('unavailable')) as setup, \
                        patch.object(boundary, 'execute') as execute, patch.object(boundary.Boundary, 'block') as block:
                    self.assertEqual(boundary.main(), 24)
                    setup.assert_called_once()
                    execute.assert_not_called()
                    block.assert_not_called()
                    if method == 'flock': self.assertTrue(setup.call_args.args[0].closed)
        self.fixture(check)

    def test_persisted_blocked_exact_integer_and_documented_outcomes(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            # 4e54ee0 persists pending validation at begin; finish the seed pass
            # before saving an idle pin for the blocked-code compatibility checks.
            self.assertEqual(f.end(), 0)
            original = json.loads(f.state.read_text())
            saved = f.snapshot.read_bytes()
            invalid = (3, 256, -256, True, False, None, 0.0, 18.0, 'fixture-private-state', [], {})
            for value in invalid:
                for action in ('begin', 'status', 'end', 'publish', 'confirm'):
                    with self.subTest(value=value, action=action):
                        boundary.atomic(f.state, {**original, 'blocked':value})
                        if action == 'begin': f.snapshot.unlink(missing_ok=True)
                        else: f.snapshot.write_bytes(saved)
                        result = self.boundary_cli(f, action, '--sha', f.base)
                        self.assertEqual(result.returncode, 24, result.stderr)
                        self.assertEqual(json.loads(f.state.read_text()), {'blocked':24})
                        self.assertNotIn(b'fixture-private-state', result.stdout + result.stderr)
                        if action == 'begin': self.assertFalse(f.snapshot.exists())
            for code in (18, 19, 20, 24, 25):
                for pin in ({'blocked':code}, {**original, 'blocked':code}):
                    boundary.atomic(f.state, pin)
                    self.assertEqual(self.boundary_cli(f, 'status').returncode, code)
            boundary.atomic(f.state, original)
            self.assertEqual(self.boundary_cli(f, 'status').returncode, 0)
            self.assertEqual(self.boundary_cli(f, 'begin').returncode, 0)
            self.assertTrue(f.snapshot.exists())
            self.assertEqual(self.boundary_cli(f, 'end').returncode, 0)
            self.assertEqual(f.tip('ticket'), f.base)
        self.fixture(check)

    def test_persisted_pin_fields_are_validated_before_status_can_pass(self):
        def check(f):
            pull = dict(number=7, state='OPEN', headRefOid=f.base, headRefName='ticket',
                        baseRefName='main', mergeCommit=None)
            with patch.object(f.b, 'github', side_effect=lambda *args:
                              'test/repo' if args[:2] == ('repo', 'view') else json.dumps(pull)):
                self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'implement', '7'), 0)
            original = json.loads(f.state.read_text())
            cases = {
                'repository': (None, True, 'bad', '0' * 64),
                'destination': (None, False, '', '-option', 'fixture-private-state\n'),
                'ticket': (False, [], '', 'refs/tags/ticket', 'refs/heads/main', 'refs/heads/bad..ref'),
                'protected': (None, {}, [], [True], ['refs/heads/main', 'refs/heads/main']),
                'hooks_mode': (None, True, 1, '', 'unexpected'),
                'operator_hooks': (None, False, '', 'relative'),
                'transport_config': (None, [], 'malformed-key\nvalue\0'),
                'tips': (None, [], {}, {'refs/heads/main':f.base},
                         {'refs/heads/main':None, 'refs/heads/ticket':f.base},
                         {'refs/heads/main':True, 'refs/heads/ticket':f.base}),
                'pr': (None, True, 0, -1, 7.0, '7'),
                'github_repository': (None, True, '', 'invalid'),
                'pr_target': (None, True, '', 'bad..ref', 'unprotected'),
                'unexpected': ('fixture-private-state',),
            }
            remote = {'tips', 'pr', 'github_repository', 'pr_target'}
            for key, values in cases.items():
                for value in values:
                    with self.subTest(key=key, value=value):
                        boundary.atomic(f.state, {**original, key:value})
                        result = self.boundary_cli(f, 'status')
                        code = 18 if key in remote else 24
                        self.assertEqual(result.returncode, code, result.stderr)
                        self.assertEqual(json.loads(f.state.read_text())['blocked'], code)
                        self.assertNotIn(b'fixture-private-state', result.stdout + result.stderr)
            for key in original:
                # Optional until PR discovery completes, or filled in lazily by the
                # protected-path checks; a pin without them is an earlier valid state.
                if key in ('pr_target', 'paths', 'history_limits'): continue
                with self.subTest(missing=key):
                    damaged = dict(original); del damaged[key]
                    boundary.atomic(f.state, damaged)
                    result = self.boundary_cli(f, 'status')
                    self.assertIn(result.returncode, (18, 24), result.stderr)
                    self.assertEqual(json.loads(f.state.read_text())['blocked'], result.returncode)
            boundary.atomic(f.state, original)
            self.assertEqual(self.boundary_cli(f, 'status').returncode, 0)
        self.fixture(check)

    def test_original_writer_snapshots_replay_without_pr_fields(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            pin = json.loads(f.state.read_text())
            # Captured by running begin/end from a temporary git show e89e8a6 copy.
            # Parameterize only identity/OIDs; shallow checkouts need no old Git objects.
            raw = (
                '{"repository": "{repository}", "before": {"refs/heads/main": "{base}", "refs/heads/ticket": "{base}"}, "head": "{base}", "stage": "implement"}',
                '{"repository": "{repository}", "before": {"refs/heads/main": "{base}", "refs/heads/ticket": "{base}"}, "head": "{base}", "stage": "implement", "end_head": "{base}", "base_tips": {"refs/heads/main": "{base}"}, "stage_commits": null}',
            )
            begun, completed = [json.loads(item.replace('{repository}', pin['repository']).replace('{base}', f.base))
                                for item in raw]
            self.assertNotIn('pr', pin)
            self.assertEqual(set(begun), {'repository', 'before', 'head', 'stage'})
            self.assertEqual(set(completed), set(begun) | {'end_head', 'base_tips', 'stage_commits'})
            for saved in (begun, completed):
                with self.subTest(completed='end_head' in saved):
                    boundary.atomic(f.state, pin)
                    boundary.atomic(f.snapshot, saved)
                    result = self.boundary_cli(f, 'end')
                    self.assertEqual(result.returncode, 0, result.stderr)
                    normalized = json.loads(f.snapshot.read_text())
                    self.assertIsNone(normalized['pr'])
                    self.assertIsNone(normalized['end_pr'])
                    self.assertEqual(self.boundary_cli(f, 'end').returncode, 0)
                    # The exception cannot erase a known PR or admit partial/extra fields.
                    for damaged, pinned in ((dict(saved), {**pin, 'pr':7}),
                                            ({**saved, 'unexpected':None}, pin),
                                            ({**begun, 'end_head':f.base}, pin)):
                        with self.assertRaises(boundary.BoundaryError) as failed:
                            f.b.valid_snapshot(damaged, pinned)
                        self.assertEqual(failed.exception.code, 18)
        self.fixture(check)

    def test_saved_ref_controls_and_surrogates_latch_remote_read_failure(self):
        def check(f):
            pull = dict(number=7, state='OPEN', headRefOid=f.base, headRefName='ticket',
                        baseRefName='main', mergeCommit=None)
            with patch.object(f.b, 'github', side_effect=lambda *args:
                              'test/repo' if args[:2] == ('repo', 'view') else json.dumps(pull)):
                self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'implement', '7'), 0)
            pin = json.loads(f.state.read_text())
            saved = json.loads(f.snapshot.read_text())
            for bad in ('bad\0ref', 'bad\nref', 'bad\x7fref', 'bad\ud800ref', 'bad\udfffref'):
                with patch.object(boundary.subprocess, 'run') as run:
                    with self.assertRaises(boundary.BoundaryError) as failed:
                        f.b.valid_ref('refs/heads/' + bad, 18)
                    self.assertEqual(failed.exception.code, 18)
                    run.assert_not_called()
                for field in ('headRefName', 'baseRefName', 'end_headRefName', 'end_baseRefName', 'pr_target'):
                    with self.subTest(ref=repr(bad), field=field):
                        damaged_pin, damaged = dict(pin), dict(saved)
                        if field == 'pr_target': damaged_pin[field] = bad
                        else:
                            key = 'end_pr' if field.startswith('end_') else 'pr'
                            damaged[key] = {**pull, field.removeprefix('end_'):bad}
                        boundary.atomic(f.state, damaged_pin)
                        boundary.atomic(f.snapshot, damaged)
                        result = self.boundary_cli(f, 'end')
                        self.assertEqual(result.returncode, 18, result.stderr)
                        self.assertEqual(json.loads(f.state.read_text())['blocked'], 18)
            for error in (ValueError('embedded null byte'), UnicodeEncodeError('utf-8', '\ud800', 0, 1, 'fixture')):
                for code in (18, 24):
                    with patch.object(boundary.subprocess, 'run', side_effect=error):
                        with self.assertRaises(boundary.BoundaryError) as failed:
                            f.b.run('check-ref-format', 'refs/heads/ticket', code=code)
                        self.assertEqual(failed.exception.code, code)
        self.fixture(check)

    def test_wrapper_invalid_ref_denials_are_all_journaled(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            pin = json.loads(f.state.read_text())
            saved = json.loads(f.snapshot.read_text())
            journal = f.state.with_suffix('.events.jsonl')
            for index, target in enumerate(('bad..ref', '.hidden', 'bad//ref', 'bad.lock', 'bad/', '-bad', 'ticket')):
                with self.subTest(target=target):
                    boundary.atomic(f.state, pin)
                    boundary.atomic(f.snapshot, saved)
                    journal.unlink(missing_ok=True)
                    result, events = f.wrapped(['push', 'origin', 'HEAD:refs/heads/' + target], 'deny-' + str(index))
                    self.assertEqual(result.returncode, 25, result.stderr)
                    records = [json.loads(line) for line in events.read_text().splitlines()]
                    self.assertEqual(len(records), 1)
                    expected = 'refs/heads/ticket' if target == 'ticket' else None
                    self.assertEqual(records[0]['target_ref'], expected)
                    outcome = self.boundary_cli(f, 'end')
                    self.assertEqual(outcome.returncode, 25, outcome.stderr)
                    self.assertEqual(json.loads(f.state.read_text())['blocked'], 25)
                    entries = [json.loads(line) for line in journal.read_text().splitlines()]
                    self.assertEqual([entry['operation'] for entry in entries],
                                     ['command_denied', 'push', 'denied_snapshot'])
                    self.assertEqual([entry['target_ref'] for entry in entries], [expected, expected, None])
                    self.assertEqual(f.tip('ticket'), f.base)
        self.fixture(check)

    def test_persisted_snapshot_fields_cannot_skip_remote_comparison(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            pin = json.loads(f.state.read_text())
            saved = json.loads(f.snapshot.read_text())
            completed = {**saved, 'end_pr':None, 'end_head':f.base,
                         'base_tips':{'refs/heads/main':f.base}, 'stage_commits':None}
            cases = {
                'repository': (None, True, '0' * 64), 'head': (None, True, '', 'bad'),
                'before': (None, [], {}, {'refs/heads/main':f.base},
                           {'refs/heads/main':None, 'refs/heads/ticket':f.base},
                           {'refs/heads/main':True, 'refs/heads/ticket':f.base}),
                'pr': (False, {}, []), 'stage': (None, True, '', 'fixture-private-state\n'),
                'end_pr': (False, {}, []), 'end_head': (None, True, 'bad'),
                'base_tips': (None, [], {}, {'refs/heads/main':False}),
                'stage_commits': (False, {}, [None], ['bad'], [f.base, f.base]),
                'unexpected': ('fixture-private-state',),
            }
            for key, values in cases.items():
                for value in values:
                    with self.subTest(key=key, value=value):
                        boundary.atomic(f.state, pin)
                        boundary.atomic(f.snapshot, {**completed, key:value})
                        result = self.boundary_cli(f, 'end')
                        code = 24 if key == 'repository' else 18
                        self.assertEqual(result.returncode, code, result.stderr)
                        self.assertEqual(json.loads(f.state.read_text())['blocked'], code)
                        self.assertNotIn(b'fixture-private-state', result.stdout + result.stderr)
            for key in completed:
                damaged = dict(completed); del damaged[key]
                boundary.atomic(f.state, pin); boundary.atomic(f.snapshot, damaged)
                self.assertEqual(self.boundary_cli(f, 'end').returncode, 18)
            # A corrupt null baseline must not match a deleted remote base and pass.
            f.git('--git-dir=' + str(f.origin), 'update-ref', '-d', 'refs/heads/main')
            boundary.atomic(f.state, pin)
            boundary.atomic(f.snapshot, {**saved, 'before':{'refs/heads/main':None, 'refs/heads/ticket':f.base}})
            self.assertEqual(self.boundary_cli(f, 'end').returncode, 18)
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 18)
            f.git('--git-dir=' + str(f.origin), 'update-ref', 'refs/heads/main', f.base)
            for good in (saved, completed, {**completed, 'stage_commits':[]},
                         {**completed, 'stage_commits':[f.base]}):
                boundary.atomic(f.state, pin); boundary.atomic(f.snapshot, good)
                self.assertEqual(self.boundary_cli(f, 'end').returncode, 0)
        self.fixture(check)

    def test_unreadable_state_recovery_replaces_bytes_atomically_and_keeps_holds(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            pin = json.loads(f.state.read_text())
            corruptions = (b'\xfffixture-private-state', b'{"blocked":', b'[]', b'null', b'{}',
                           b'{"blocked":25,"blocked":0}', b'{"blocked":0}')
            replace = Path.replace
            for raw in corruptions:
                for requested in (18, 25):
                    with self.subTest(raw=raw, requested=requested):
                        f.state.write_bytes(raw)
                        replacements = []
                        def observe(source, target):
                            if target == f.state:
                                self.assertEqual(f.state.read_bytes(), raw)
                                self.assertEqual(json.loads(source.read_text()), {'blocked':requested})
                                replacements.append(source)
                            return replace(source, target)
                        argv = ['boundary', 'invalidate', '--repo', str(f.repo), '--state', str(f.state),
                                '--code', str(requested)]
                        with patch.object(sys, 'argv', argv), patch.object(Path, 'replace', observe), \
                                patch.object(sys, 'stderr', new_callable=io.StringIO) as errors:
                            self.assertEqual(boundary.main(), requested)
                        self.assertEqual(len(replacements), 1)
                        self.assertNotIn('fixture-private-state', errors.getvalue())
                        self.assertEqual(json.loads(f.state.read_text()), {'blocked':requested})
                        self.assertEqual(self.boundary_cli(f, 'status').returncode, requested)
                        f.state.write_bytes(raw)
                        result = self.boundary_cli(f, 'invalidate', '--code', str(requested))
                        self.assertEqual(result.returncode, requested, result.stderr)
                        self.assertEqual(json.loads(f.state.read_text()), {'blocked':requested})
                for action in ('begin', 'status', 'end'):
                    f.state.write_bytes(raw)
                    if action == 'begin': f.snapshot.unlink(missing_ok=True)
                    result = self.boundary_cli(f, action)
                    self.assertEqual(result.returncode, 24, result.stderr)
                    self.assertEqual(json.loads(f.state.read_text()), {'blocked':24})
                    self.assertNotIn(b'fixture-private-state', result.stdout + result.stderr)
                    if action == 'begin': self.assertFalse(f.snapshot.exists())
            for requested in (18, 24, 25):
                boundary.atomic(f.state, {**pin, 'blocked':25, 'destination':False})
                self.assertEqual(self.boundary_cli(f, 'invalidate', '--code', str(requested)).returncode, 25)
                self.assertEqual(json.loads(f.state.read_text()), {'blocked':25})
            read_text = Path.read_text
            for error in (PermissionError, OSError, UnicodeDecodeError, MemoryError, RuntimeError):
                for requested in (18, 25):
                    f.state.write_bytes(b'fixture-private-state')
                    def unreadable(path, *args, **kwargs):
                        if path == f.state:
                            if error is UnicodeDecodeError: raise error('utf-8', b'\xff', 0, 1, 'fixture')
                            raise error('fixture-private-state')
                        return read_text(path, *args, **kwargs)
                    with patch.object(Path, 'read_text', unreadable):
                        self.assertEqual(f.b.block(requested), requested)
                    self.assertEqual(json.loads(f.state.read_text()), {'blocked':requested})
        self.fixture(check)

    def test_persisted_pr_and_denial_fields_fail_closed(self):
        def check(f):
            pull = dict(number=7, state='OPEN', headRefOid=f.base, headRefName='ticket',
                        baseRefName='main', mergeCommit=None)
            with patch.object(f.b, 'github', side_effect=lambda *args:
                              'test/repo' if args[:2] == ('repo', 'view') else json.dumps(pull)):
                self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'implement', '7'), 0)
            pin = json.loads(f.state.read_text())
            saved = json.loads(f.snapshot.read_text())
            argv = ['boundary', 'end', '--repo', str(f.repo), '--state', str(f.state),
                    '--snapshot', str(f.snapshot), '--attempts', str(f.attempts)]
            cases = {'number':(True, 7.0, '7', 8), 'state':(True, None, 'invalid', 'CLOSED'),
                     'headRefOid':(True, None, '', 'bad'), 'headRefName':(True, '', 'bad..ref', 'other'),
                     'baseRefName':(True, '', 'bad..ref', 'other'), 'mergeCommit':(False, {}, [], {'oid':True},
                     {'oid':f.base}, {'oid':f.base, 'unexpected':None}), 'unexpected':('fixture-private-state',)}
            for key, values in cases.items():
                for value in values:
                    with self.subTest(pr_field=key, value=value):
                        boundary.atomic(f.state, pin)
                        boundary.atomic(f.snapshot, {**saved, 'pr':{**pull, key:value}})
                        with patch.object(sys, 'argv', argv), patch.object(sys, 'stderr', new_callable=io.StringIO) as errors:
                            self.assertEqual(boundary.main(), 18)
                        self.assertEqual(json.loads(f.state.read_text())['blocked'], 18)
                        self.assertNotIn('fixture-private-state', errors.getvalue())
            # Unreadable snapshots use the remote-read code; a known hold wins.
            for raw in (b'\xfffixture-private-state', b'{"before":', b'null', b'{}',
                        b'{"before":{},"before":{}}'):
                for hold in (0, 25):
                    boundary.atomic(f.state, {**pin, 'blocked':hold}); f.snapshot.write_bytes(raw)
                    result = self.boundary_cli(f, 'end')
                    self.assertEqual(result.returncode, 25 if hold else 18, result.stderr)
                    self.assertEqual(json.loads(f.state.read_text())['blocked'], result.returncode)
                    self.assertNotIn(b'fixture-private-state', result.stdout + result.stderr)
            attempt = dict(type='agent_github_denied', operation='gh', target_ref=None,
                           stage='implement', repository='repository')
            records = [b'\xfffixture-private-state', b'{"attempts":', b'null', b'[]', b'{}']
            bad = {'type':(None, True, 'unknown'), 'operation':(True, '', 'push'),
                   'target_ref':(False, 'refs/heads/ticket'), 'stage':(None, True, ''),
                   'repository':(None, True, ''), 'unexpected':('fixture-private-state',)}
            for key, values in bad.items():
                for value in values: records.append(json.dumps({'attempts':[{**attempt, key:value}]}).encode())
            for key in attempt:
                damaged = dict(attempt); del damaged[key]
                records.append(json.dumps({'attempts':[damaged]}).encode())
            records += [json.dumps(record).encode() for record in
                        ({'attempts':[]}, {'attempts':True}, {'attempts':[attempt], 'failure_cause':False},
                         {'attempts':[attempt], 'failure_cause':'other'}, {'attempts':[attempt], 'extra':None})]
            for raw in records:
                with self.subTest(denial=raw):
                    boundary.atomic(f.state, pin); boundary.atomic(f.snapshot, saved)
                    f.attempts.write_bytes(raw)
                    with patch.object(sys, 'argv', argv), patch.object(sys, 'stderr', new_callable=io.StringIO) as errors:
                        self.assertEqual(boundary.main(), 25)
                    self.assertEqual(json.loads(f.state.read_text())['blocked'], 25)
                    self.assertNotIn('fixture-private-state', errors.getvalue())
        self.fixture(check)

    def test_pr_read_failure_and_preexisting_merge_refuse_agent_preparation(self):
        for response in ('unavailable', '{}', 'merged'):
            with self.subTest(response=response):
                def check(f):
                    pull = dict(number=7, state='MERGED', headRefOid=f.base, headRefName='ticket',
                                baseRefName='main', mergeCommit={'oid':f.base})
                    def github(*args):
                        if args[:2] == ('repo', 'view'): return 'test/repo'
                        if response == 'unavailable': raise boundary.BoundaryError(18, 'fixture unavailable')
                        return json.dumps(pull) if response == 'merged' else response
                    with patch.object(f.b, 'github', side_effect=github):
                        if response == 'merged':
                            self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'implement', '7'), 25)
                        else:
                            with self.assertRaises(boundary.BoundaryError) as failed:
                                f.b.begin('ticket', 'main', '', f.snapshot, 'implement', '7')
                            self.assertEqual(failed.exception.code, 18)
                        self.assertFalse(f.snapshot.exists())
                self.fixture(check)

    def test_denial_retains_hold_when_provider_times_out(self):
        pspec = importlib.util.spec_from_file_location('timeout_provider', SCRIPTS / 'bureau-provider.py')
        provider = importlib.util.module_from_spec(pspec); pspec.loader.exec_module(provider)
        def check(f):
            binaries = f.root / 'bin'; binaries.mkdir()
            fake = binaries / 'claude'
            fake.write_text('#!' + sys.executable + '\nimport subprocess, sys, time\n'
                            + 'sys.stdin.read()\n'
                            + 'subprocess.run(["git", "push", "origin", "HEAD:refs/heads/main"], capture_output=True)\n'
                            + 'time.sleep(20)\n')
            fake.chmod(0o755)
            os.environ['PATH'] = str(binaries) + os.pathsep + f.env['PATH']
            evidence = f.root / 'provider'; evidence.mkdir()
            options = provider.configuration('implement', {'agents':{'runner':'claude'}}, os.environ)
            options.update(timeout=3, boundary_attempts=str(f.attempts))
            self.assertEqual(f.begin(), 0)
            code, text, metadata = provider._run(options, 'Work locally.', '', f.repo, evidence)
            self.assertEqual(code, 124)
            self.assertEqual(metadata['failure_cause'], 'human_hold')
            self.assertEqual(f.end(), 25)
            self.assertEqual(f.tip('main'), f.base)
        self.fixture(check)

    def test_denial_retains_hold_when_provider_is_cancelled(self):
        pspec = importlib.util.spec_from_file_location('cancel_provider', SCRIPTS / 'bureau-provider.py')
        provider = importlib.util.module_from_spec(pspec); pspec.loader.exec_module(provider)
        def check(f):
            binaries = f.root / 'bin'; binaries.mkdir()
            cancel = f.root / 'cancel'
            fake = binaries / 'claude'
            fake.write_text('#!' + sys.executable + '\nimport pathlib, subprocess, sys, time\n'
                            + 'sys.stdin.read()\n'
                            + 'subprocess.run(["git", "push", "origin", "HEAD:refs/heads/main"], capture_output=True)\n'
                            + 'pathlib.Path(' + repr(str(cancel)) + ').touch()\n'
                            + 'time.sleep(20)\n')
            fake.chmod(0o755)
            os.environ['PATH'] = str(binaries) + os.pathsep + f.env['PATH']
            evidence = f.root / 'provider'; evidence.mkdir()
            options = provider.configuration('implement', {'agents':{'runner':'claude'}}, os.environ)
            options.update(timeout=10, cancel_file=str(cancel), boundary_attempts=str(f.attempts))
            self.assertEqual(f.begin(), 0)
            code, text, metadata = provider._run(options, 'Work locally.', '', f.repo, evidence)
            self.assertEqual(code, 130)
            self.assertEqual(metadata['failure_cause'], 'human_hold')
            self.assertEqual(f.end(), 25)
            self.assertEqual(f.tip('main'), f.base)
        self.fixture(check)

    def test_cli_failed_remote_read_blocks_later_publication(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            head = f.commit('pending publication')
            offline = f.root / 'offline.git'; f.origin.rename(offline)
            common = [sys.executable, '-I', '-B', str(SCRIPTS / 'bureau-boundary.py')]
            end = subprocess.run([*common, 'end', '--repo', str(f.repo), '--state', str(f.state),
                                  '--snapshot', str(f.snapshot), '--attempts', str(f.attempts)],
                                 env=f.env, capture_output=True, timeout=15)
            self.assertEqual(end.returncode, 18)
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 18)
            offline.rename(f.origin)
            publish = subprocess.run([*common, 'publish', '--repo', str(f.repo), '--state', str(f.state),
                                      '--branch', 'ticket', '--sha', head], env=f.env, capture_output=True, timeout=15)
            self.assertEqual(publish.returncode, 18)
            self.assertEqual(f.tip('ticket'), f.base)
            # Negative control: an unheld fresh preparation can publish once
            # the remote is readable again; no permanent configuration switch.
            fresh = boundary.Boundary(f.repo, f.root / 'fresh.json')
            self.assertEqual(fresh.begin('ticket', 'main', '', f.root / 'fresh.snapshot', 'implement'), 0)
            self.assertEqual(fresh.end(f.root / 'fresh.snapshot', f.attempts), 0)
            self.assertEqual(fresh.publish('ticket', 'main', '', head, None), 0)
        self.fixture(check)

    def test_initial_read_failure_persists_before_any_pin(self):
        def check(f):
            head = f.commit('unpublished')
            offline = f.root / 'offline.git'; f.origin.rename(offline)
            common = [sys.executable, '-I', '-B', str(SCRIPTS / 'bureau-boundary.py')]
            args = ['--repo', str(f.repo), '--state', str(f.state), '--branch', 'ticket']
            failed = subprocess.run([*common, 'begin', *args, '--snapshot', str(f.snapshot)],
                                    env=f.env, capture_output=True, timeout=15)
            self.assertEqual(failed.returncode, 18)
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 18)
            self.assertFalse(f.snapshot.exists())
            offline.rename(f.origin)
            for action in (['publish', '--sha', head], ['confirm', '--sha', f.base],
                           ['begin', '--snapshot', str(f.snapshot)]):
                held = subprocess.run([*common, *action, *args], env=f.env, capture_output=True, timeout=15)
                self.assertEqual(held.returncode, 18)
            self.assertEqual(f.tip('ticket'), f.base)
            fresh = boundary.Boundary(f.repo, f.root / 'fresh.json')
            self.assertEqual(fresh.begin('ticket', 'main', '', f.root / 'fresh.snapshot', 'implement'), 0)
            self.assertEqual(fresh.end(f.root / 'fresh.snapshot', f.attempts), 0)
            self.assertEqual(fresh.publish('ticket', 'main', '', head, None), 0)
        self.fixture(check)

    def test_denial_survives_after_snapshot_read_failure(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            p, _ = f.wrapped(['push', 'origin', 'HEAD:main'])
            self.assertEqual(p.returncode, 25)
            f.origin.rename(f.root / 'offline.git')
            self.assertEqual(f.end(), 25)
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 25)
            f.b.block(18)
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 25)
        self.fixture(check)

    def askpass_fixture(self, f):
        # A trusted fixture must live outside the universal temporary roots.
        # The simulated agent checkout remains in its separate temp directory.
        trusted = tempfile.TemporaryDirectory(prefix='.askpass-fixture-', dir=os.environ.get('BUREAU_TEST_TRUSTED_TMPDIR', ROOT))
        self.addCleanup(trusted.cleanup)
        operator = Path(trusted.name) / 'operator helpers'; operator.mkdir()
        scratch = f.root / 'agent scratch'; scratch.mkdir()
        for key in ('TMPDIR', 'TEMP', 'TMP'):
            f.env[key] = str(scratch)
            os.environ[key] = str(scratch)
        for key in ('GIT_ASKPASS', 'SSH_ASKPASS', 'SSH_ASKPASS_REQUIRE'):
            f.env.pop(key, None)
            os.environ.pop(key, None)
        marker = operator / 'calls'
        helper = operator / 'askpass'
        helper.write_text('#!/bin/sh\nprintf "called\\n" >> ' + shlex.quote(str(marker)) +
                          '\nprintf "fixture-token\\n"\n')
        helper.chmod(0o700)
        return helper, marker

    @staticmethod
    def askpass_fill(f, pin, history=False):
        with f.b.transport_context(pin, history=history) as (command, env):
            return subprocess.run([*command, '-c', 'credential.helper=', 'credential', 'fill'],
                                  cwd=f.repo, env=env, input='protocol=https\nhost=example.invalid\n\n',
                                  capture_output=True, text=True, timeout=10)

    def test_pinned_askpass_reaches_real_local_ssh_publication(self):
        def check(f):
            helper, marker = self.askpass_fixture(f)
            shim = helper.parent / 'ssh'
            # SSH is a local service adapter. Every read and push must receive
            # the trusted helper and execute it before serving the bare remote.
            shim.write_text('#!/bin/sh\nset -eu\n' +
                            '[ "${GIT_ASKPASS-}" = ' + shlex.quote(str(helper.resolve())) + ' ]\n' +
                            '[ "${SSH_ASKPASS-}" = ' + shlex.quote(str(helper.resolve())) + ' ]\n' +
                            '[ "${SSH_ASKPASS_REQUIRE-}" = force ]\n' +
                            '[ "$("$GIT_ASKPASS" fixture)" = fixture-token ]\n' +
                            'for service do :; done\ncase "$service" in\n' +
                            'git-upload-pack\\ *|git-receive-pack\\ *) exec /bin/sh -c "$service" ;;\n' +
                            'esac\n')
            shim.chmod(0o700)
            os.environ.update(GIT_ASKPASS=str(helper), SSH_ASKPASS=str(helper), SSH_ASKPASS_REQUIRE='force',
                              GIT_ALLOW_PROTOCOL='file:ssh', GIT_SSH_COMMAND=shlex.quote(str(shim)))
            f.git('remote', 'set-url', 'origin', 'ssh://fixture.invalid' + str(f.origin))
            self.assertEqual(f.begin(), 0)
            head = f.commit('askpass publication')
            self.assertEqual(f.end(), 0)
            self.assertEqual(f.b.publish('ticket', 'main', '', head, None), 0)
            self.assertEqual(f.tip('ticket'), head)
            self.assertEqual(f.tip('main'), f.base)
            self.assertTrue(marker.read_text().splitlines())
            pin = json.loads(f.state.read_text())
            for history in (False, True):
                result = self.askpass_fill(f, pin, history)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('password=fixture-token', result.stdout)
        self.fixture(check)

    def test_later_askpass_environment_cannot_replace_or_add_helpers(self):
        for selected, lookup in (('GIT_ASKPASS', 'PATH'), ('GIT_ASKPASS', 'relative'),
                                 ('GIT_ASKPASS', 'symlink'), ('SSH_ASKPASS', 'PATH'), (None, None)):
            with self.subTest(selected=selected, lookup=lookup):
                def check(f):
                    helper, marker = self.askpass_fixture(f)
                    if selected:
                        # Resolve once, before the agent can change PATH or cwd.
                        os.environ['PATH'] = str(helper.parent) + os.pathsep + f.env['PATH']
                        os.environ[selected] = helper.name if lookup == 'PATH' else os.path.relpath(helper, f.repo.resolve())
                        if lookup == 'symlink':
                            nested = helper.parent / 'nested'; nested.mkdir()
                            alias = helper.parent / 'helper link'; alias.symlink_to(nested, target_is_directory=True)
                            os.environ[selected] = str(alias / '..' / helper.name)
                        os.environ['SSH_ASKPASS_REQUIRE'] = 'force'
                    self.assertEqual(f.begin(), 0)
                    injected = f.repo / 'agent-askpass'
                    bad_marker = f.repo / 'agent-helper-ran'
                    injected.write_text('#!/bin/sh\ntouch ' + shlex.quote(str(bad_marker)) +
                                        '\nprintf "agent-token\\n"\n')
                    injected.chmod(0o700)
                    os.environ.update(GIT_ASKPASS=str(injected), SSH_ASKPASS=str(injected),
                                      SSH_ASKPASS_REQUIRE='never', PATH=f.env['PATH'])
                    pin = json.loads(f.state.read_text())
                    for history in (False, True):
                        result = self.askpass_fill(f, pin, history)
                        if selected:
                            self.assertEqual(result.returncode, 0, result.stderr)
                            self.assertIn('password=fixture-token', result.stdout)
                            self.assertTrue(marker.exists())
                        else:
                            self.assertNotEqual(result.returncode, 0)
                            self.assertFalse(marker.exists())
                        self.assertFalse(bad_marker.exists())
                        with f.b.transport_context(pin, history=history) as (_, env):
                            self.assertEqual(env.get('SSH_ASKPASS_REQUIRE'), 'force' if selected else None)
                            if selected: self.assertEqual(env.get(selected), str(helper.resolve()))
                self.fixture(check)

    def test_agent_writable_askpass_helpers_fail_closed_before_launch(self):
        for variable in ('GIT_ASKPASS', 'SSH_ASKPASS'):
            for location in ('checkout', 'git', 'temp', 'pass-temp', 'reused-pass-temp',
                             'symlink-in', 'symlink-out', 'case-alias', 'linked'):
                with self.subTest(variable=variable, location=location):
                    def check(f):
                        trusted, marker = self.askpass_fixture(f)
                        directories = {'checkout':f.repo, 'git':f.repo / '.git',
                                       'temp':Path(f.env['TMPDIR']), 'pass-temp':f.root / 'pass scratch'}
                        extra = []
                        if location == 'reused-pass-temp':
                            helper = trusted
                            os.environ[variable] = str(helper)
                            extra = ['--agent-temp', str(helper.parent)]
                        elif location == 'linked':
                            linked = f.root / 'linked checkout'
                            f.git('worktree', 'add', '-q', '--detach', str(linked))
                            helper = f.repo / 'askpass'
                            f.b = boundary.Boundary(linked, f.state)
                        elif location == 'case-alias':
                            alias = f.repo.with_name(f.repo.name.upper())
                            if not alias.exists(): alias.symlink_to(f.repo, target_is_directory=True)
                            helper = alias / 'askpass'
                        elif location == 'symlink-out':
                            helper = f.repo / 'askpass'
                            helper.symlink_to(trusted)
                        elif location == 'symlink-in':
                            helper = trusted.parent / 'linked-askpass'
                            helper.symlink_to(f.repo / 'askpass')
                            (f.repo / 'askpass').write_bytes(trusted.read_bytes())
                            (f.repo / 'askpass').chmod(0o700)
                        else:
                            directory = directories[location]; directory.mkdir(exist_ok=True)
                            helper = directory / 'askpass'
                            if location == 'pass-temp': extra = ['--agent-temp', str(directory)]
                        if not helper.exists():
                            helper.write_bytes(trusted.read_bytes()); helper.chmod(0o700)
                        env = {**os.environ, variable:str(helper)}
                        command = [sys.executable, '-I', '-B', str(SCRIPTS / 'bureau-boundary.py'),
                                   'begin', '--repo', str(f.b.repo), '--state', str(f.state),
                                   '--branch', 'ticket', '--base', 'main', '--stage', 'implement',
                                   '--snapshot', str(f.snapshot), *extra]
                        if extra:
                            config = f.repo / '.bureau.json'; config.write_text('{}')
                            env.update(BUREAU_CONFIG=str(config), FIXTURE_STATE=str(f.state))
                            script = ('set -eu; source "$1"; BRANCH=ticket; bureau_open_pr_number() { :; }; '
                                      'bureau_boundary_path() { printf "%s\\n" "$FIXTURE_STATE"; }; '
                                      'bureau_agent_boundary_begin implement "$2" "$3"')
                            command = ['/bin/bash', '-c', script, 'fixture', str(SCRIPTS / 'bureau-config.sh'),
                                       str(f.snapshot), extra[1]]
                            if location == 'reused-pass-temp':
                                # Establish the first pass through the same shell
                                # so its pin includes the frozen validator. A
                                # Python-only pin is refused before askpass checks.
                                first = subprocess.run(command[:-1] + [''], cwd=f.repo, env=env,
                                                       capture_output=True, text=True, timeout=15)
                                self.assertEqual(first.returncode, 0, first.stderr)
                                self.assertTrue(Path(str(f.state) + '.code/bureau-boundary.py').is_file())
                                self.assertTrue(Path(str(f.state) + '.checksums').is_file())
                                f.snapshot.unlink()
                        result = subprocess.run(command, cwd=f.repo,
                                                env=env, capture_output=True, text=True, timeout=15)
                        self.assertEqual(result.returncode, 24, result.stderr)
                        self.assertIn(variable + ': helper is in an agent-writable directory', result.stderr)
                        self.assertEqual(json.loads(f.state.read_text())['blocked'], 24)
                        self.assertFalse(f.snapshot.exists())
                        self.assertFalse(marker.exists())
                    self.fixture(check)

    def test_repository_core_askpass_is_never_a_transport_fallback(self):
        def check(f):
            helper, marker = self.askpass_fixture(f)
            injected = f.repo / 'agent-askpass'
            injected.write_bytes(helper.read_bytes()); injected.chmod(0o700)
            # A previous agent can leave this setting before a fresh boundary.
            f.git('config', 'core.askPass', str(injected))
            self.assertEqual(f.begin(), 0)
            f.git('config', 'core.askPass', str(helper))
            pin = json.loads(f.state.read_text())
            for history in (False, True):
                result = self.askpass_fill(f, pin, history)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(marker.exists())
                with f.b.transport_context(pin, history=history) as (command, env):
                    value = subprocess.check_output([*command, 'config', '--get', 'core.askPass'],
                                                    env=env, text=True, timeout=10)
                    self.assertEqual(value, '\n')
            # Real Git still executes the checkout helper without the boundary.
            raw = subprocess.run([f.real, '-c', 'credential.helper=', 'credential', 'fill'], cwd=f.repo,
                                 env=os.environ.copy(), input='protocol=https\nhost=example.invalid\n\n',
                                 capture_output=True, text=True, timeout=10)
            self.assertEqual(raw.returncode, 0, raw.stderr)
            self.assertTrue(marker.exists())
        self.fixture(check)

    def test_trusted_config_askpass_authenticates_publication_and_ignores_other_scopes(self):
        for scope in ('global', 'system'):
            with self.subTest(scope=scope):
                def check(f):
                    helper, marker = self.askpass_fixture(f)
                    config = f.root / 'trusted config'
                    f.git('config', '--file', str(config), 'core.askPass', str(helper))
                    os.environ['GIT_CONFIG_' + scope.upper()] = str(config)
                    if scope == 'system': os.environ.pop('GIT_CONFIG_NOSYSTEM', None)
                    # All three agent-influenced scopes must lose to the trusted
                    # setting, even though Git itself gives them precedence.
                    injected = f.repo / 'agent-askpass'
                    injected.write_text('#!/bin/sh\nexit 99\n'); injected.chmod(0o700)
                    if scope == 'global':
                        system = f.root / 'system config'
                        f.git('config', '--file', str(system), 'core.askPass', str(injected))
                        os.environ['GIT_CONFIG_SYSTEM'] = str(system)
                        os.environ.pop('GIT_CONFIG_NOSYSTEM', None)
                    f.git('config', 'core.askPass', str(injected))
                    f.git('config', 'extensions.worktreeConfig', 'true')
                    f.git('config', '--worktree', 'core.askPass', str(injected))
                    os.environ.update(GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='core.askPass',
                                      GIT_CONFIG_VALUE_0=str(injected))
                    shim = helper.parent / 'ssh'
                    # The offline service adapter challenges Git's credential
                    # machinery against the actual private transport config.
                    # SSH itself does not consult core.askPass, so hand only the
                    # directory to the adapter; it must obtain its own token.
                    transport_context = f.b.transport_context
                    @contextmanager
                    def adapter_context(pin, history=False):
                        with transport_context(pin, history=history) as (command, env):
                            yield command, {**env, 'FIXTURE_TRANSPORT_GITDIR':command[1].split('=', 1)[1]}
                    f.b.transport_context = adapter_context
                    shim.write_text('#!/bin/sh\nset -eu\n' +
                                    'test -z "${GIT_ASKPASS-}${SSH_ASKPASS-}"\n' +
                                    'credentials=$(printf "protocol=https\\nhost=example.invalid\\n\\n" | ' +
                                    shlex.quote(f.real) + ' --git-dir="$FIXTURE_TRANSPORT_GITDIR" ' +
                                    '-c credential.helper= credential fill)\n' +
                                    'case "$credentials" in *password=fixture-token*) ;; *) exit 98 ;; esac\n' +
                                    'for service do :; done\ncase "$service" in\n' +
                                    'git-upload-pack\\ *|git-receive-pack\\ *) exec /bin/sh -c "$service" ;;\n' +
                                    'esac\n')
                    shim.chmod(0o700)
                    os.environ.update(GIT_ALLOW_PROTOCOL='file:ssh', GIT_SSH_COMMAND=shlex.quote(str(shim)))
                    f.git('remote', 'set-url', 'origin', 'ssh://fixture.invalid' + str(f.origin))
                    self.assertEqual(f.begin(), 0)
                    head = f.commit('trusted config publication')
                    self.assertEqual(f.end(), 0)
                    marker.unlink()
                    self.assertEqual(f.b.publish('ticket', 'main', '', head, None), 0)
                    self.assertEqual(f.tip('ticket'), head)
                    self.assertEqual(f.tip('main'), f.base)
                    self.assertTrue(marker.exists(), 'publication must authenticate through the helper')
                    pin = json.loads(f.state.read_text())
                    self.assertEqual(pin['askpass_env'], {'core.askPass':str(helper.resolve())})
                    # Changes to trusted config after capture cannot replace it.
                    f.git('config', '--file', str(config), 'core.askPass', str(injected))
                    for history in (False, True):
                        result = self.askpass_fill(f, pin, history)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertIn('password=fixture-token', result.stdout)
                self.fixture(check)

    def test_xdg_and_home_askpass_follow_git_discovery_precedence(self):
        def check(f):
            helper, marker = self.askpass_fixture(f)
            system_helper = helper.with_name('system-helper')
            home_helper = helper.with_name('home-helper')
            for path, token in ((system_helper, 'system-token'), (home_helper, 'home-token')):
                path.write_text('#!/bin/sh\nprintf "' + token + '\\n"\n')
                path.chmod(0o700)
            system = f.root / 'system config'
            xdg = f.root / 'xdg config'
            (xdg / 'git').mkdir(parents=True)
            home = f.root / '.gitconfig'
            home.write_text('[user]\nname = fixture\n')
            f.git('config', '--file', str(system), 'core.askPass', str(system_helper))
            f.git('config', '--file', str(xdg / 'git/config'), 'core.askPass', str(helper))
            # Never override the global path: that would hide XDG discovery.
            os.environ.pop('GIT_CONFIG_GLOBAL', None)
            os.environ.pop('GIT_CONFIG_NOSYSTEM', None)
            os.environ.update(GIT_CONFIG_SYSTEM=str(system), XDG_CONFIG_HOME=str(xdg))
            for selected, token in ((helper, 'fixture-token'), (home_helper, 'home-token')):
                with self.subTest(selected=selected.name):
                    if selected == home_helper:
                        f.git('config', '--file', str(home), 'core.askPass', str(home_helper))
                    raw = subprocess.run([f.real, '-C', str(f.repo), 'config', '--no-includes',
                                          '--get', 'core.askPass'], env=os.environ.copy(),
                                         capture_output=True, text=True, timeout=10)
                    self.assertEqual(raw.returncode, 0, raw.stderr)
                    self.assertEqual(raw.stdout.strip(), str(selected))
                    f.state.unlink(missing_ok=True)
                    result = self.askpass_begin(f)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    pin = json.loads(f.state.read_text())
                    self.assertEqual(pin['askpass_env'], {'core.askPass': str(selected.resolve())})
                    for history in (False, True):
                        fill = self.askpass_fill(f, pin, history)
                        self.assertEqual(fill.returncode, 0, fill.stderr)
                        self.assertIn('password=' + token, fill.stdout)
                    if selected == helper: self.assertTrue(marker.exists())
                    self.assertEqual(f.end(), 0)
            self.assertEqual(f.tip('ticket'), f.base)
            self.assertEqual(f.tip('main'), f.base)
        self.fixture(check)

    def test_shell_boundary_begin_without_home_or_global_config(self):
        def check(f):
            config = f.repo / '.bureau.json'; config.write_text('{}')
            env = {key: value for key, value in f.env.items()
                   if key not in ('HOME', 'XDG_CONFIG_HOME', 'GIT_CONFIG_GLOBAL',
                                  'GIT_ASKPASS', 'SSH_ASKPASS', 'SSH_ASKPASS_REQUIRE')}
            # A missing system file isolates the fixture from host settings.
            env['GIT_CONFIG_SYSTEM'] = str(f.root / 'missing system config')
            script = ('set -euo pipefail; source "$1"; BRANCH=ticket; bureau_open_pr_number() { :; }; '
                      'bureau_agent_boundary_begin implement "$2"; '
                      'bureau_agent_boundary_end "$2" "$3"; bureau_boundary_path')
            for has_home in (False, True):
                with self.subTest(home_set=has_home):
                    if has_home: env['HOME'] = str(f.root)
                    f.snapshot.unlink(missing_ok=True)
                    result = subprocess.run(['/bin/bash', '-c', script, 'fixture',
                                             str(SCRIPTS / 'bureau-config.sh'), str(f.snapshot), str(f.attempts)],
                                            cwd=f.repo, env={**env, 'BUREAU_CONFIG': str(config)},
                                            capture_output=True, text=True, timeout=25)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    state = f.repo / result.stdout.strip()
                    self.assertEqual(json.loads(state.read_text())['askpass_env'], {})
                    self.assertTrue(f.snapshot.exists())
            self.assertEqual(f.tip('ticket'), f.base)
            self.assertEqual(f.tip('main'), f.base)
        self.fixture(check)

    def test_trusted_config_askpass_refuses_agent_writable_helpers(self):
        for scope in ('global', 'system'):
            with self.subTest(scope=scope):
                def check(f):
                    helper, marker = self.askpass_fixture(f)
                    injected = f.repo / 'askpass'
                    injected.write_bytes(helper.read_bytes()); injected.chmod(0o700)
                    config = f.root / 'trusted config'
                    f.git('config', '--file', str(config), 'core.askPass', str(injected))
                    os.environ['GIT_CONFIG_' + scope.upper()] = str(config)
                    if scope == 'system': os.environ.pop('GIT_CONFIG_NOSYSTEM', None)
                    result = self.askpass_begin(f)
                    self.assertEqual(result.returncode, 24, result.stderr)
                    self.assertIn('core.askPass: helper is in an agent-writable directory', result.stderr)
                    self.assertEqual(json.loads(f.state.read_text())['blocked'], 24)
                    self.assertFalse(f.snapshot.exists())
                    self.assertFalse(marker.exists())
                self.fixture(check)

    def config_include_askpass(self, scope, condition):
        for direct in (False, True):
            with self.subTest(scope=scope, condition=condition, direct=direct):
                def check(f):
                    helper, marker = self.askpass_fixture(f)
                    included_helper = helper.with_name('included-helper')
                    included_marker = helper.with_name('included-calls')
                    included_helper.write_text('#!/bin/sh\nprintf "called\\n" >> ' + shlex.quote(str(included_marker)) +
                                               '\nprintf "included-token\\n"\n')
                    included_helper.chmod(0o700)
                    included = f.repo / 'included config'
                    f.git('config', '--file', str(included), 'core.askPass', str(included_helper))
                    config = f.root / 'trusted config'
                    if direct: f.git('config', '--file', str(config), 'core.askPass', str(helper))
                    # Build the gitdir pattern from Git's own resolved view of
                    # the checkout, so a symlinked temporary directory (macOS
                    # /var -> /private/var) cannot make the precondition miss.
                    git_dir = subprocess.run([f.real, '-C', str(f.repo), 'rev-parse', '--absolute-git-dir'],
                                             env=os.environ.copy(), capture_output=True, text=True, timeout=10,
                                             check=True).stdout.strip()
                    selector = {'include': 'include',
                                'gitdir': 'includeIf.gitdir:' + git_dir,
                                'gitdir/i': 'includeIf.gitdir/i:' + git_dir.upper(),
                                'onbranch': 'includeIf.onbranch:ticket',
                                'hasconfig': 'includeIf.hasconfig:remote.*.url:' + str(f.origin)}[condition]
                    f.git('config', '--file', str(config), selector + '.path', str(included))
                    os.environ['GIT_CONFIG_' + scope.upper()] = str(config)
                    if scope == 'system': os.environ.pop('GIT_CONFIG_NOSYSTEM', None)
                    # Prove the condition matches in this checkout and selects
                    # the included helper when Git follows includes normally.
                    selected = subprocess.run([f.real, '-C', str(f.repo), 'config', '--includes', '--get', 'core.askPass'],
                                              env=os.environ.copy(), capture_output=True, text=True, timeout=10)
                    context = f'{selector} with {git_dir}: {selected.stderr}'
                    self.assertEqual(selected.returncode, 0, context)
                    self.assertEqual(selected.stdout.strip(), str(included_helper), context)
                    result = self.askpass_begin(f)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    pin = json.loads(f.state.read_text())
                    for history in (False, True):
                        fill = self.askpass_fill(f, pin, history)
                        if direct:
                            self.assertEqual(fill.returncode, 0, fill.stderr)
                            self.assertIn('password=fixture-token', fill.stdout)
                        else: self.assertNotEqual(fill.returncode, 0)
                        self.assertFalse(included_marker.exists(), 'included helper must never execute')
                    self.assertEqual(pin['askpass_env'], {'core.askPass': str(helper.resolve())} if direct else {})
                    self.assertEqual(marker.exists(), direct)
                    self.assertIn('ignoring ' + scope + ' include/includeIf files', result.stderr)
                    self.assertNotIn(str(included), result.stderr)
                    self.assertEqual(f.end(), 0)
                    self.assertEqual(f.tip('ticket'), f.base)
                    self.assertEqual(f.tip('main'), f.base)
                self.fixture(check)

    def test_global_gitdir_include_cannot_select_askpass(self):
        self.config_include_askpass('global', 'gitdir')

    def test_global_onbranch_include_cannot_select_askpass(self):
        self.config_include_askpass('global', 'onbranch')

    def test_other_system_and_global_includes_cannot_select_askpass(self):
        for scope in ('global', 'system'):
            conditions = ('include', 'gitdir/i', 'hasconfig')
            if scope == 'system': conditions += ('gitdir', 'onbranch')
            for condition in conditions:
                self.config_include_askpass(scope, condition)

    @staticmethod
    def askpass_begin(f):
        return subprocess.run([sys.executable, '-I', '-B', str(SCRIPTS / 'bureau-boundary.py'),
                               'begin', '--repo', str(f.repo), '--state', str(f.state),
                               '--branch', 'ticket', '--snapshot', str(f.snapshot)],
                              cwd=f.repo, env=os.environ.copy(), capture_output=True, text=True, timeout=15)

    def test_askpass_symlink_to_checkout_subdirectory_refuses_case_variants(self):
        def check(f):
            helper, marker = self.askpass_fixture(f)
            nested = f.repo / 'subdirectory'; nested.mkdir()
            planted = nested / 'askpass'
            planted.write_bytes(helper.read_bytes()); planted.chmod(0o700)
            alias = f.repo.with_name(f.repo.name.upper())
            for spelling in (f.repo, alias):
                with self.subTest(case_variant=spelling == alias):
                    if spelling == alias and (not alias.exists() or not alias.samefile(f.repo)):
                        self.skipTest('Case-sensitive fixture volume: case-variant checkout alias does not identify the checkout; same-case symlink was checked')
                    link = helper.parent / ('directory-' + str(spelling == alias))
                    link.symlink_to(spelling / nested.name, target_is_directory=True)
                    os.environ['GIT_ASKPASS'] = str(link / 'askpass')
                    result = self.askpass_begin(f)
                    self.assertEqual(result.returncode, 24, result.stderr)
                    self.assertIn('GIT_ASKPASS: helper is in an agent-writable directory', result.stderr)
                    self.assertEqual(json.loads(f.state.read_text())['blocked'], 24)
                    self.assertFalse(f.snapshot.exists())
                    self.assertFalse(marker.exists())
                    f.state.unlink()
        self.fixture(check)

    def test_default_temp_askpass_roots_are_always_refused(self):
        for inherited in (False, True):
            with self.subTest(inherited=inherited):
                def check(f):
                    helper, marker = self.askpass_fixture(f)
                    if not inherited:
                        for key in ('TMPDIR', 'TEMP', 'TMP'): os.environ.pop(key, None)
                    scratch = tempfile.TemporaryDirectory(prefix='askpass-temp-', dir='/tmp')
                    self.addCleanup(scratch.cleanup)
                    planted = Path(scratch.name) / 'askpass'
                    planted.write_bytes(helper.read_bytes()); planted.chmod(0o700)
                    os.environ['GIT_ASKPASS'] = str(planted)
                    result = self.askpass_begin(f)
                    self.assertEqual(result.returncode, 24, result.stderr)
                    self.assertIn('GIT_ASKPASS: helper is in an agent-writable directory', result.stderr)
                    self.assertEqual(json.loads(f.state.read_text())['blocked'], 24)
                    self.assertFalse(f.snapshot.exists())
                    self.assertFalse(marker.exists())
                    roots = f.b.askpass_roots()
                    for path in ('/tmp', '/var/tmp', tempfile.gettempdir()):
                        self.assertIn(Path(path).resolve(), roots)
                self.fixture(check)

    def test_stale_or_malformed_askpass_pins_fail_closed(self):
        for value in ('missing', None, [], 'invalid'):
            for action in ('begin', 'confirm', 'publish', 'end'):
                with self.subTest(value=value, action=action):
                    def check(f):
                        helper, _ = self.askpass_fixture(f)
                        os.environ['SSH_ASKPASS'] = str(helper)
                        self.assertEqual(f.begin(), 0)
                        pin = json.loads(f.state.read_text())
                        if value == 'missing': del pin['askpass_env']
                        else: pin['askpass_env'] = value
                        f.state.write_text(json.dumps(pin))
                        saved_snapshot = f.snapshot.read_bytes()
                        if action != 'end': f.snapshot.unlink()
                        result = subprocess.run([sys.executable, '-I', '-B', str(SCRIPTS / 'bureau-boundary.py'),
                                                 action, '--repo', str(f.repo), '--state', str(f.state),
                                                 '--branch', 'ticket', '--snapshot', str(f.snapshot),
                                                 '--attempts', str(f.attempts), '--sha', f.base],
                                                env=os.environ.copy(), capture_output=True, text=True, timeout=15)
                        self.assertEqual(result.returncode, 24, result.stderr)
                        self.assertIn('Pinned askpass configuration is stale or invalid; prepare a fresh stage', result.stderr)
                        self.assertNotIn('Traceback', result.stderr)
                        self.assertEqual(json.loads(f.state.read_text())['blocked'], 24)
                        if action == 'end': self.assertEqual(f.snapshot.read_bytes(), saved_snapshot)
                        else: self.assertFalse(f.snapshot.exists())
                        self.assertEqual(f.tip('ticket'), f.base)
                    self.fixture(check)

    def invalid_askpass_pin(self, value, action):
        def check(f):
            self.assertEqual(f.begin(), 0)
            pin = json.loads(f.state.read_text())
            if value == 'missing': del pin['askpass_env']
            else: pin['askpass_env'] = value
            f.state.write_text(json.dumps(pin))
            saved_snapshot = f.snapshot.read_bytes()
            result = subprocess.run([sys.executable, '-I', '-B', str(SCRIPTS / 'bureau-boundary.py'),
                                     action, '--repo', str(f.repo), '--state', str(f.state),
                                     '--branch', 'ticket', '--snapshot', str(f.snapshot),
                                     '--attempts', str(f.attempts), '--sha', f.base],
                                    env=os.environ.copy(), capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 24, result.stderr)
            self.assertIn('Pinned askpass configuration is stale or invalid; prepare a fresh stage', result.stderr)
            self.assertNotIn('Traceback', result.stderr)
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 24)
            self.assertEqual(f.snapshot.read_bytes(), saved_snapshot)
            self.assertEqual(f.tip('ticket'), f.base)
            self.assertEqual(f.tip('main'), f.base)
        self.fixture(check)

    def test_completion_rejects_malformed_askpass_records_and_latches(self):
        for value in ({'core.askPass': 42}, None, False, 'missing'):
            with self.subTest(value=value): self.invalid_askpass_pin(value, 'end')

    def test_status_rejects_malformed_askpass_records_and_latches(self):
        for value in ({'core.askPass': 42}, None, False, 'missing'):
            with self.subTest(value=value): self.invalid_askpass_pin(value, 'status')

    def test_askpass_path_types_are_validated_in_every_action(self):
        for name in ('GIT_ASKPASS', 'SSH_ASKPASS', 'core.askPass'):
            for action in ('begin', 'confirm', 'publish', 'end', 'status'):
                with self.subTest(name=name, action=action): self.invalid_askpass_pin({name: 42}, action)
        # Empty strings are valid absent-helper selections; other JSON types
        # must fail even when falsey and therefore skipped by path checks.
        for name in ('GIT_ASKPASS', 'SSH_ASKPASS', 'core.askPass'):
            self.assertEqual(boundary.Boundary.pinned_askpass({'askpass_env': {name: ''}}), {name: ''})
            for value in (None, False, [], {}):
                with self.subTest(name=name, value=value):
                    with self.assertRaises(boundary.BoundaryError) as invalid:
                        boundary.Boundary.pinned_askpass({'askpass_env': {name: value}})
                    self.assertEqual(invalid.exception.code, 24)

    def test_ssh_askpass_require_values_are_validated_in_every_action(self):
        for value in (42, None, False, [], {}, '', 'always'):
            for action in ('begin', 'confirm', 'publish', 'end', 'status'):
                with self.subTest(value=value, action=action):
                    self.invalid_askpass_pin({'SSH_ASKPASS_REQUIRE': value}, action)
        for value in ('never', 'prefer', 'force'):
            self.assertEqual(boundary.Boundary.pinned_askpass({'askpass_env': {'SSH_ASKPASS_REQUIRE': value}}),
                             {'SSH_ASKPASS_REQUIRE': value})

    def test_initial_ssh_askpass_require_value_is_validated(self):
        def check(f):
            os.environ['SSH_ASKPASS_REQUIRE'] = 'always'
            result = self.askpass_begin(f)
            self.assertEqual(result.returncode, 24, result.stderr)
            self.assertIn('Pinned askpass configuration is stale or invalid; prepare a fresh stage', result.stderr)
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 24)
            self.assertFalse(f.snapshot.exists())
        self.fixture(check)

    def test_pinned_askpass_disappears_or_loses_execute_permission_between_stages(self):
        for selected in ('GIT_ASKPASS', 'SSH_ASKPASS', 'core.askPass'):
            for change in ('missing', 'non-executable'):
                with self.subTest(selected=selected, change=change):
                    def check(f):
                        helper, marker = self.askpass_fixture(f)
                        if selected == 'core.askPass':
                            config = f.root / 'global config'
                            f.git('config', '--file', str(config), selected, str(helper))
                            os.environ['GIT_CONFIG_GLOBAL'] = str(config)
                        else: os.environ[selected] = str(helper)
                        self.assertEqual(f.begin(), 0)
                        self.assertEqual(f.end(), 0)
                        f.snapshot.unlink()
                        if change == 'missing': helper.unlink()
                        else: helper.chmod(0o600)
                        result = self.askpass_begin(f)
                        self.assertEqual(result.returncode, 24, result.stderr)
                        self.assertIn(selected + ': helper', result.stderr)
                        self.assertEqual(json.loads(f.state.read_text())['blocked'], 24)
                        self.assertFalse(f.snapshot.exists())
                        self.assertFalse(marker.exists())
                        self.assertEqual(f.tip('ticket'), f.base)
                    self.fixture(check)

    def test_transport_config_preserves_values_without_secret_argv(self):
        def check(f):
            secret = 'Authorization: fixture-value'
            value = secret + '\nquoted " #; \\ tab\t backspace\b'
            f.git('config', '--add', 'http.https://example.com/.extraHeader', value)
            f.git('config', '--add', 'credential.helper', '')
            f.git('config', '--add', 'credential.helper', 'fixture-helper')
            subsection = 'example.a\tb\\c"d.key'
            f.git('config', subsection, 'subsection value')
            real_run = subprocess.run
            calls = []
            def record(args, *positional, **kwargs):
                calls.append(args)
                return real_run(args, *positional, **kwargs)
            with patch.object(boundary.subprocess, 'run', side_effect=record):
                self.assertEqual(f.begin(), 0)
                pin = json.loads(f.state.read_text())
                with f.b.transport_context(pin) as (command, env):
                    config = Path(command[1].split('=', 1)[1]) / 'config'
                    self.assertEqual(config.stat().st_mode & 0o777, 0o600)
                    result = real_run([f.real, 'config', '--file', str(config), '--null', '--list'],
                                      env=env, capture_output=True, text=True, check=True, timeout=10)
                    self.assertIn('http.https://example.com/.extraheader\n' + value + '\0', result.stdout)
                    self.assertIn('credential.helper\n\0credential.helper\nfixture-helper\0', result.stdout)
                    self.assertIn(subsection + '\nsubsection value\0', result.stdout)
            self.assertTrue(calls)
            self.assertTrue(all(secret not in str(args) for args in calls))
        self.fixture(check)

    def test_boundary_setup_redacts_xtrace_and_restores_caller_state(self):
        def check(f):
            config = f.repo / '.bureau.json'; config.write_text('{}')
            script = '''set -eu
source "$1"
BRANCH=ticket
LINEAR_API_KEY=fixture-linear-secret
export LINEAR_API_KEY
set -x
bureau_boundary_command begin --snapshot "$2"
case $- in *x*) printf 'tracing-restored\\n' ;; *) exit 1 ;; esac
set +x
'''
            result = subprocess.run(['/bin/bash', '-c', script, 'fixture', str(SCRIPTS / 'bureau-config.sh'), str(f.snapshot)],
                                    cwd=f.repo, env={**f.env, 'BUREAU_CONFIG':str(config)}, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('tracing-restored', result.stdout)
            self.assertNotIn('fixture-linear-secret', result.stderr)
            self.assertIn('set +x', result.stderr)
            # Control: the same builder without the tracing guard exposes it.
            raw = script.replace('bureau_boundary_command begin --snapshot "$2"',
                                 '_bureau_env_build default "LINEAR_API_KEY TELEGRAM_BOT_TOKEN TELEGRAM_ALERT_CHAT_ID" 1')
            result = subprocess.run(['/bin/bash', '-c', raw, 'fixture', str(SCRIPTS / 'bureau-config.sh'), str(f.snapshot)],
                                    cwd=f.repo, env={**f.env, 'BUREAU_CONFIG':str(config)}, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0)
            self.assertIn('fixture-linear-secret', result.stderr)
        self.fixture(check)

    def test_credential_fill_keeps_provider_filter_and_negative_control(self):
        pspec = importlib.util.spec_from_file_location('credential_provider', SCRIPTS / 'bureau-provider.py')
        provider = importlib.util.module_from_spec(pspec); pspec.loader.exec_module(provider)
        def check(f):
            f.git('config', 'credential.helper', '!printf "username=fixture\\npassword=stored-fixture\\n"')
            for mode, expected in (('off', 128), ('keep', 0)):
                env = provider.untrusted_env(f.env, 'default', 'claude', mode)
                env, events = boundary.child_environment(env, f.root / ('credential-' + mode), 'implement', 'repository')
                result = subprocess.run(['git', 'credential', 'fill'], env=env, cwd=f.repo,
                                        input='protocol=https\nhost=offline\n\n', capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, expected, result.stderr)
                self.assertEqual('password=stored-fixture' in result.stdout, mode == 'keep')
                self.assertEqual(events.read_text(), '')
        self.fixture(check)

    def test_shell_transport_retains_remote_hook_policy(self):
        for mode in (False, 'operator', True):
            with self.subTest(mode=mode):
                def check(f):
                    marker = f.root / 'pre-push-observed'
                    hook = f.repo / '.git/hooks/pre-push'
                    hook.write_text('#!/bin/sh\nprintf observed > "' + str(marker) + '"\n')
                    hook.chmod(0o755)
                    config = f.root / 'config.json'
                    config.write_text(json.dumps({'repo':{'remote_git_runs_hooks':mode}}))
                    b = boundary.Boundary(f.repo, f.state, str(config))
                    self.assertEqual(b.begin('ticket', 'main', '', f.snapshot, 'implement'), 0)
                    head = f.commit('shell hook policy')
                    self.assertEqual(b.end(f.snapshot, f.attempts), 0)
                    self.assertEqual(b.publish('ticket', 'main', '', head, None), 0)
                    self.assertEqual(marker.exists(), mode is not False)
                self.fixture(check)

    def test_shell_helpers_keep_pins_across_command_substitution(self):
        def check(f):
            config = f.repo / '.bureau.json'; config.write_text('{}')
            decoy = f.root / 'decoy.git'; f.git('init', '-q', '--bare', str(decoy))
            head = f.commit('shell helper work')
            script = ('set -euo pipefail; source "$1"; BRANCH=ticket; bureau_open_pr_number() { :; }; '
                      'captured=$(bureau_agent_boundary_begin implement "$2"); '
                      'bureau_agent_boundary_end "$2" "$3"; '
                      'git remote set-url origin "$4"; bureau_publish_stage "$5"; '
                      'printf "returned\\n"')
            run = subprocess.run(['/bin/bash', '-c', script, 'fixture', str(SCRIPTS / 'bureau-config.sh'),
                                  str(f.snapshot), str(f.attempts), str(decoy), head],
                                 cwd=f.repo, env={**f.env, 'BUREAU_CONFIG':str(config)},
                                 text=True, capture_output=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout.strip(), 'returned')
            self.assertEqual(f.tip('ticket'), head)
            self.assertEqual(f.tip('main'), f.base)
            self.assertFalse((decoy / 'refs/heads/ticket').exists())
            # Negative control: trusting the now mutable named origin would
            # publish to the decoy rather than the pinned repository.
            f.git('push', '-q', 'origin', head + ':refs/heads/ticket')
            self.assertTrue((decoy / 'refs/heads/ticket').exists())
        self.fixture(check)

    def test_boundary_hold_reports_denials_before_finish(self):
        base = 'Agent publication boundary held, including protected paths, Git and GitHub operations. No further Bureau publication or routing is authorised. Preserve the entire checkout, inspect publication-boundary evidence for affected paths and commit IDs, and reconcile before preparing a fresh stage.'
        summary = 'Denied agent commands: 2 (push 1, other 1).'
        script = self.function('bureau-config.sh', 'bureau_boundary_hold') + r'''
set -eu
BUREAU_CURRENT_ISSUE=fixture
record() { local IFS=$'\t'; printf '%s\n' "$*" >> "$CALLS"; }
bureau_boundary_command() {
  record "$@"
  case "$1" in
    report) printf '%s' "$REPORT" ;;
    denials) printf '%s\n' "$SUMMARY" ;;
  esac
}
mark_needs_human() { record mark_needs_human "$@"; }
post_comment() { record post_comment "$@"; }
alert_telegram() { record alert_telegram "$@"; }
bureau_outcome_signal() { record bureau_outcome_signal "$@"; }
bureau_ticket_reason() { record bureau_ticket_reason "$@"; }
bureau_boundary_path() { record bureau_boundary_path; }
bureau_boundary_hold implement "$@"
'''
        with tempfile.TemporaryDirectory(prefix='boundary-hold-') as scratch:
            calls = Path(scratch) / 'calls'
            attempts = Path(scratch) / 'attempts file'
            for evidence, report in ((None, ''), ('', ''), ('record', ''), ('record', 'fixture')):
                with self.subTest(evidence=evidence, report=report):
                    calls.write_text('')
                    args = []
                    if evidence is not None:
                        attempts.write_text(evidence)
                        args.append(str(attempts))
                    result = subprocess.run(['/bin/bash', '-c', script, 'hold', *args], capture_output=True, text=True,
                                            env=dict(product_environment(), CALLS=str(calls), REPORT=report,
                                                     SUMMARY=summary if evidence else ''),
                                            timeout=10)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    detail = base + (' ' + summary if evidence else '')
                    if report: detail += ' Affected paths and commits: ' + report
                    self.assertEqual(result.stderr, detail + ' (25)\n')
                    commands = ['report', 'denials\t--attempts\t' + (str(attempts) if args else '')]
                    self.assertEqual(calls.read_text().splitlines(), commands + [
                        'finish', 'bureau_outcome_signal\thuman_hold', 'bureau_boundary_path',
                        'bureau_ticket_reason\tfixture\thuman_hold\t25',
                        'mark_needs_human\tfixture\timplement\t25\tdecision\t' + detail + '\toperator',
                        'post_comment\tfixture\t' + detail, 'alert_telegram\tfixture\timplement\t25\t' + detail])

    def test_parallel_hold_reports_session_denials_in_either_order(self):
        script = self.function('bureau-config.sh', 'bureau_boundary_hold') + r'''
set -eu
BUREAU_CURRENT_ISSUE=fixture
bureau_boundary_path() { printf '%s\n' "$STATE"; }
bureau_boundary_command() {
  if [ "$1" = denials ]; then
    "$PYTHON" -I -B "$BOUNDARY" "$@" --repo "$PWD" --state "$STATE"
  fi
}
bureau_outcome_signal() { :; }
bureau_ticket_reason() { :; }
mark_needs_human() { printf 'reason %s\n' "$5"; }
post_comment() { printf 'comment %s\n' "$2"; }
alert_telegram() { printf 'alert %s\n' "$4"; }
bureau_boundary_hold code_review "$1"
bureau_boundary_hold code_review "$2"
'''
        def check(f):
            empty = f.root / 'empty'
            empty.touch()
            self.assertEqual(f.begin(), 0)
            push = dict(type='agent_publication_denied', operation='push', target_ref='refs/heads/private',
                        stage='code_review', repository='repository')
            f.attempts.write_text(json.dumps(push) + '\n' + json.dumps(dict(push, operation='private')) + '\n')
            self.assertEqual(self.boundary_cli(f, 'end').returncode, 25)
            self.assertEqual(self.boundary_cli(f, 'end', '--attempts', str(empty)).returncode, 25)
            env = dict(f.env, STATE=str(f.state), PYTHON=sys.executable, BOUNDARY=str(SCRIPTS / 'bureau-boundary.py'))
            for first, second in ((empty, f.attempts), (f.attempts, empty)):
                with self.subTest(first=first.name):
                    result = subprocess.run(['/bin/bash', '-c', script, 'hold', str(first), str(second)],
                                            cwd=f.repo, env=env, capture_output=True, text=True, timeout=10)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    lines = result.stdout.splitlines()
                    self.assertEqual([line.split()[0] for line in lines], ['reason', 'comment', 'alert'])
                    for line in lines:
                        self.assertTrue(line.endswith('Denied agent commands: 2 (push 1, other 1).'), line)
                    self.assertNotIn('private', result.stdout + result.stderr)
                    Path(str(f.state) + '.reported').rmdir()
            # A second provider can have its own denial after the latch.
            f.attempts.write_text(json.dumps(dict(push, type='agent_github_denied', operation='gh', target_ref=None)))
            self.assertEqual(self.boundary_cli(f, 'end').returncode, 25)
            f.attempts.unlink()
            self.assertEqual(self.boundary_cli(f, 'denials').stdout,
                             b'Denied agent commands: 3 (gh 1, push 1, other 1).\n')
            session = f.state.with_suffix('.denials.jsonl')
            self.assertNotIn('private', session.read_text())
            boundary.append(session, ['private'])
            self.assertEqual(self.boundary_cli(f, 'denials').stdout,
                             b'Denied agent commands: 4 (gh 1, push 1, other 2).\n')
        self.fixture(check)

    def test_run_stage_denial_wins_over_after_read_failure_except_timeout_cancel(self):
        runner = self.function('bureau-config.sh', 'run_stage_for')
        with tempfile.TemporaryDirectory(prefix='boundary-routing-') as scratch:
            marker = Path(scratch) / 'held'
            script = '''BUREAU_CONFIG=fixture
BUREAU_RUNTIME=fixture/runtime.py
bureau_ticket_checkpoint() { :; }
bureau_agent_boundary_begin() { FIXTURE_SNAPSHOT=$2; }
bureau_agent_boundary_end() { return "$FIXTURE_AFTER"; }
bureau_boundary_command() { [ "$1" = protected-status ] && [ "$FIXTURE_PROTECTED" = 1 ]; }
bureau_boundary_hold() { printf '%s' "$2" > "$FIXTURE_HOLD"; }
bureau_silence_hold() { exit 99; }
bureau_boundary_refresh() { exit 98; }
bureau_without_secrets() {
  if [ "$FIXTURE_ATTEMPT" = 1 ]; then printf '{}\\n' > "${FIXTURE_SNAPSHOT%/*}/attempts"; fi
  return "$FIXTURE_PROVIDER"
}
''' + runner + '\nrun_stage_for implement fixture\n'
            for provider, after, attempt, protected, expected in (
                    (0, 18, 1, 0, 25), (25, 18, 1, 0, 25), (24, 18, 1, 0, 25),
                    (124, 18, 1, 0, 124), (130, 18, 1, 0, 130), (0, 18, 0, 0, 18), (0, 0, 0, 0, 0),
                    (124, 25, 0, 0, 124), (130, 25, 0, 0, 130),
                    (124, 25, 0, 1, 25), (130, 25, 0, 1, 130)):
                with self.subTest(provider=provider, after=after, attempt=attempt):
                    marker.unlink(missing_ok=True)
                    result = subprocess.run(['/bin/bash', '-c', script], capture_output=True, text=True, timeout=10,
                                            env={**product_environment(), 'FIXTURE_PROVIDER':str(provider), 'FIXTURE_AFTER':str(after),
                                                 'FIXTURE_ATTEMPT':str(attempt), 'FIXTURE_PROTECTED':str(protected),
                                                 'FIXTURE_HOLD':str(marker)})
                    self.assertEqual(result.returncode, expected, result.stderr)
                    self.assertEqual(marker.exists(), attempt == 1 or after == 25)
                    if attempt: self.assertTrue(marker.read_text().endswith('/attempts'))


    def test_group_signal_joins_and_validates_before_exit_preservation(self):
        with tempfile.TemporaryDirectory(prefix='boundary-signal-') as scratch:
            root = Path(scratch)
            child_source = root / 'provider.py'
            child_source.write_text('import os, signal, sys\nfrom pathlib import Path\n'
                'root=Path(os.environ["FIXTURE_ROOT"])\n'
                'def stop(*args):\n    (root/"joined").touch()\n    sys.exit(130)\n'
                'signal.signal(signal.SIGTERM, stop)\n(root/"ready").touch()\nsignal.pause()\n')
            implement = (SCRIPTS / 'implement-pipeline.sh').read_text()
            install = implement[implement.index('# Capture alongside EXIT installation'):
                                implement.index('\n# /goal-driven path.')]
            script = self.function('bureau-config.sh', 'run_stage_for') + '\n' + \
                     self.function('implement-pipeline.sh', '_push_on_exit') + r'''
set -euo pipefail
cd "$FIXTURE_ROOT"
BUREAU_CONFIG=fixture BUREAU_RUNTIME=fixture/runtime.py
IMPLEMENT_GATE_TMP=$(mktemp -d); EXIT_PUSH_ARMED=1
bureau_ticket_checkpoint() { :; }
bureau_agent_boundary_begin() { :; }
bureau_agent_boundary_end() {
  test -f joined || return 24
  : > validated
}
bureau_without_secrets() { "$FIXTURE_PYTHON" "$FIXTURE_ROOT/provider.py"; }
_stop_post_implement_runner() { :; }
bureau_boundary_session_ending() { :; }
bureau_boundary_session_cleanup() { :; }
_implement_process_checkpoint() { :; }
push_if_ahead() { test -f validated && : > published; }
''' + install + '\nresult=$(run_stage_for implement fixture)\n'
            proc = subprocess.Popen(['/bin/bash', '-c', script],
                env={**product_environment(), 'FIXTURE_ROOT':str(root), 'FIXTURE_PYTHON':sys.executable},
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
            try:
                deadline = time.monotonic() + 10
                while not (root/'ready').exists() and proc.poll() is None and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertTrue((root/'ready').exists(), 'provider never became ready')
                os.killpg(proc.pid, signal.SIGTERM)
                out, err = proc.communicate(timeout=10)
                self.assertEqual(proc.returncode, 143, out + err)
                self.assertTrue((root/'joined').exists(), 'provider was not joined')
                self.assertTrue((root/'validated').exists(), 'signal skipped boundary completion')
                self.assertTrue((root/'published').exists(), 'validated ordinary work was not preserved')
            finally:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.communicate(timeout=10)

    def test_merge_refresh_preserves_boundary_results_and_reports_fresh_preparation(self):
        refresh = self.function('merge-pipeline.sh', 'refresh_owned_merge_base')
        report = self.function('bureau-config.sh', 'bureau_boundary_refresh')
        with tempfile.TemporaryDirectory(prefix='boundary-refresh-') as scratch:
            marker, output = Path(scratch) / 'human', Path(scratch) / 'gate-report'
            script = '''BUREAU_DISPATCH_LANE=1 BUREAU_HELD_BY_SHEPHERD=1 DRY_RUN=false
ISSUE=fixture PR_NUMBER=1 BRANCH=ticket
bureau_number() { printf '0\\n'; }
bureau_ticket_checkpoint() { :; }
gh() { printf '%s\\n' '{"state":"OPEN","headRefOid":"tip","headRefName":"ticket","baseRefName":"main"}'; }
git() {
  case "$1" in
    rev-parse) case "$2" in *'main^{commit}') printf 'base\\n' ;; *) printf 'tip\\n' ;; esac ;;
    merge-base) [ "$3" != base ] ;;
    *) return 0 ;;
  esac
}
merge_origin_main_or_abort() { return "$FIXTURE_REFRESH"; }
mark_needs_human() { printf human > "$FIXTURE_HUMAN"; }
''' + report + '\n' + refresh + "\nrefresh_owned_merge_base 'base_current: base: PR stale'\n"
            for code in (20, 24, 124, 130, 25, 18, 17):
                with self.subTest(code=code):
                    marker.unlink(missing_ok=True); output.unlink(missing_ok=True)
                    result = subprocess.run(['/bin/bash', '-c', script], capture_output=True, text=True, timeout=10,
                                            env={**product_environment(), 'FIXTURE_REFRESH':str(code), 'FIXTURE_HUMAN':str(marker),
                                                 'BUREAU_MERGE_GATE_REPORT':str(output)})
                    self.assertEqual(result.returncode, code, result.stderr)
                    self.assertEqual(marker.exists(), code == 17)
                    if code == 20:
                        self.assertIn('Prepare a fresh stage', result.stderr)
                        self.assertIn('preparation-invalidated', output.read_text())


if __name__ == '__main__': unittest.main()
