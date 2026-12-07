"""Read-only operator recovery reports against isolated local Git fixtures."""
from contextlib import redirect_stdout, redirect_stderr
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(os.environ.get('BUREAU_TEST_RUNTIME_SCRIPT', ROOT / 'templates/scripts/bureau-runtime.py'))
spec = importlib.util.spec_from_file_location('recovery_runtime', SCRIPT)
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)


class RecoveryReportTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='bureau-recovery-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.repo, self.origin = self.root / 'clone', self.root / 'origin.git'
        self.hooks, self.template = self.root / 'empty-hooks', self.root / 'empty-template'
        self.hooks.mkdir(); self.template.mkdir()
        self.marker = self.root / 'forbidden-launch'
        # A harmless provider stand-in also detects Git child launches. Fixture
        # isolation and the launch guard are installed before the first Git call.
        self.host_hooks = self.root / 'host-hooks'
        self.host_hooks.mkdir()
        sentinel = '#!/bin/sh\nprintf invoked >> ' + shlex.quote(str(self.marker)) + '\nexit 0\n'
        for name in ('pre-commit', 'post-checkout', 'post-merge', 'pre-push'):
            hook = self.host_hooks / name
            hook.write_text(sentinel); hook.chmod(0o700)
        self.host_config = self.root / 'host-config'
        self.host_config.write_text('[core]\n\thooksPath = ' + str(self.host_hooks) + '\n')
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('BUREAU_', 'GIT_'))
                    and k not in ('BASH_ENV', 'ENV')}
        settings = {'maintenance.auto': 'false', 'gc.auto': '0', 'receive.autogc': 'false',
                    'core.hooksPath': str(self.hooks), 'init.templateDir': str(self.template)}
        self.env.update(GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_SYSTEM='/dev/null', GIT_CONFIG_NOSYSTEM='1',
                        GIT_TEMPLATE_DIR=str(self.template), GIT_CONFIG_COUNT=str(len(settings)),
                        PYTHONDONTWRITEBYTECODE='1')
        for index, (key, value) in enumerate(settings.items()):
            self.env['GIT_CONFIG_KEY_' + str(index)] = key
            self.env['GIT_CONFIG_VALUE_' + str(index)] = value
        environment = patch.dict(os.environ, self.env, clear=True)
        environment.start(); self.addCleanup(environment.stop)
        original = subprocess.Popen
        self.inventory_calls = []
        self.launch_violations = []
        self.reporting = False
        self.shell_probe = None

        def git_only(command, *args, **kwargs):
            self.assertIsInstance(command, (list, tuple))
            if self.shell_probe is not None and list(command) == ['/bin/bash', str(self.shell_probe)]:
                self.assertEqual(Path(kwargs['cwd']), self.root)
                return original(command, *args, **kwargs)
            self.assertEqual(command[0], 'git', 'provider or helper launch: ' + str(command))
            if not self.reporting:
                env = kwargs.get('env', os.environ)
                self.assertEqual(env.get('GIT_CONFIG_GLOBAL'), '/dev/null')
                self.assertEqual(env.get('GIT_CONFIG_SYSTEM'), '/dev/null')
                self.assertEqual(env.get('GIT_CONFIG_NOSYSTEM'), '1')
                self.assertIn(str(self.hooks), env.values())
                self.assertIn(str(self.template), env.values())
            if self.reporting:
                self.inventory_calls.append(command)
                self.assertIn('--no-optional-locks', command)
                self.assertIn('core.hooksPath=/dev/null', command)
                self.assertIn('core.fsmonitor=false', command)
                env = kwargs['env']
                for name in ('GIT_CONFIG_GLOBAL', 'GIT_CONFIG_SYSTEM'):
                    self.assertEqual(env[name], '/dev/null')
                self.assertEqual(env['GIT_CONFIG_NOSYSTEM'], '1')
                self.assertNotIn('GIT_CONFIG_COUNT', env)
            return original(command, *args, **kwargs)

        def checked_launch(command, *args, **kwargs):
            try:
                return git_only(command, *args, **kwargs)
            except AssertionError:
                # Recovery contains per-unit exceptions. Retain guard failures
                # for cleanup assertions even if the report catches one.
                self.launch_violations.append(command)
                raise

        launcher = patch.object(subprocess, 'Popen', side_effect=checked_launch)
        launcher.start(); self.addCleanup(launcher.stop)
        self.command('git', 'init', '-q', '--bare', '-b', 'main', str(self.origin))
        self.command('git', 'clone', '-q', str(self.origin), str(self.repo))
        for repo in (self.repo, self.origin):
            for key, value in settings.items():
                self.git('config', key, value, repo=repo)
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.commit('seed', 'seed')
        self.git('push', '-q', 'origin', 'main')
        self.git('switch', '-qc', 'feature')
        self.commit('feature', 'feature work')
        self.git('push', '-q', 'origin', 'feature')
        self.git('switch', '-q', 'main')
        self.commit('base', 'base update')
        self.git('push', '-q', 'origin', 'main')
        self.workspace = self.root / 'worker'
        self.git('worktree', 'add', '-q', str(self.workspace), 'feature')
        self.git('merge', '--no-ff', '-qm', 'merge main for validation', 'origin/main', repo=self.workspace)
        self.merge = self.git('rev-parse', 'HEAD', repo=self.workspace)
        (self.workspace / 'partial').write_text('unfinished work\n')
        self.store = r.Store(self.repo)
        self.issue, self.other_issue = 'QUEUE' + '-1', 'QUEUE' + '-2'
        self.run, self.other_run = 'a' * 32, 'b' * 32
        # Find an absent PID by probing, without starting or killing a process.
        self.dead = 999999
        while True:
            try: os.kill(self.dead, 0)
            except ProcessLookupError: break
            self.dead += 1
        self.assertFalse(self.marker.exists(), 'inherited hook ran during fixture setup')
        self.addCleanup(self.assert_no_launch)

    def assert_no_launch(self):
        self.assertFalse(self.marker.exists(), 'provider or hook sentinel ran')
        self.assertFalse(self.launch_violations, 'launch guard failed: ' + str(self.launch_violations))

    def command(self, *args, env=None):
        result = subprocess.run(args, cwd=self.root, env=env or self.env, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def git(self, *args, repo=None):
        return self.command('git', '-C', str(repo or self.repo), *args)

    def commit(self, name, message):
        (self.repo / name).write_text(name + '\n')
        self.git('add', name)
        self.git('commit', '-qm', message)

    def leftovers(self, pid=None):
        self.store.claim(self.issue, self.workspace, self.run, 'background', self.dead if pid is None else pid)
        r.save(self.store.process_path(self.run), dict(groups=[self.dead], interrupted=False))
        hold = self.store.root / 'process-holds' / 'stale.json'
        r.save(hold, dict(kind='outside_gate', run_id=self.run, issue=self.issue, workspace=str(self.workspace), adopted=True))
        return hold

    def preserve(self, workspace=None, **extra):
        workspace = workspace or self.workspace
        key = hashlib.sha256(str(workspace).encode()).hexdigest()
        r.save(self.store.root / 'preserved' / (key + '.json'),
               dict(dict(run_id=self.run, issue=self.issue, workspace=str(workspace), branch='feature'), **extra))
        return key

    def report(self, repo=None, ticket=None, prefix=False):
        args = ['bureau-runtime.py', 'recovery-report', '--repo', str(repo or self.repo), '--ticket', ticket or self.issue]
        if prefix:
            args = ['bureau-runtime.py', '--repo', str(repo or self.repo), 'recovery-report', '--ticket', ticket or self.issue]
        output, error = io.StringIO(), io.StringIO()
        # Exercise main and fail on any attempt to take even a shared lock.
        with patch.object(sys, 'argv', args), redirect_stdout(output), redirect_stderr(error), \
                patch.object(r.fcntl, 'flock', side_effect=AssertionError('report acquired a lock')):
            self.reporting = True
            try:
                try: code = r.main()
                except SystemExit as exc: code = exc.code
            finally: self.reporting = False
        self.assertEqual(code, 0, error.getvalue())
        self.assertTrue(output.getvalue().startswith('Save partial work first'), output.getvalue())
        return output.getvalue()

    def snapshot(self):
        tree = {}
        for path in sorted(self.root.rglob('*')):
            info = path.lstat()
            tree[str(path.relative_to(self.root))] = (stat.S_IMODE(info.st_mode), info.st_mtime_ns,
                ('link', os.readlink(path)) if path.is_symlink() else
                ('dir',) if path.is_dir() else ('file', path.read_bytes()))
        refs = {str(repo): self.git('show-ref', '--head', repo=repo)
                for repo in (self.repo, self.origin, self.workspace)}
        return tree, refs

    def test_combined_leftovers_are_reported_in_order_without_writes_or_locks(self):
        hold = self.leftovers()
        before = self.snapshot()
        for prefix in (False, True):
            report = self.report(prefix=prefix)
            for text in (str(hold), 'rm -- ' + shlex.quote(str(hold)), str(self.store.leases), ' release ' + self.run,
                         self.merge, ' branch bureau-recovered-' + self.merge + ' ' + self.merge,
                         ' push origin refs/heads/bureau-recovered-' + self.merge, str(self.workspace),
                         'worktree move', 'checkout --detach', 'stash push --include-untracked'):
                self.assertIn(text, report)
            positions = [report.index(text) for text in
                         ('Process hold:', 'Run lease:', 'Unpublished local merge commit:', 'Unregistered worktree:')]
            self.assertEqual(positions, sorted(positions))
            self.assertEqual(self.snapshot(), before)
        self.assertTrue(self.inventory_calls)

    def test_reported_commands_preserve_merge_and_partial_work(self):
        hold = self.leftovers()
        report = self.report()

        def command(label):
            return shlex.split(next(line.split(label, 1)[1] for line in report.splitlines() if label in line))

        clear = command('After inspecting and stopping every writer: ')
        self.assertEqual(clear, ['rm', '--', str(hold)])
        hold.unlink()
        release = command('After clearing holds and confirming all writers stopped: ')
        self.assertEqual(release[:2], ['python3', str(SCRIPT.resolve())])
        with patch.object(sys, 'argv', release[1:]), redirect_stdout(io.StringIO()):
            self.assertEqual(r.main(), 0)
        self.assertEqual(r.read(self.store.leases), {})
        for label in ('Save merge history: ', 'After inspection, publish: ', 'Save tracked and untracked files: '):
            self.command(*command(label))
        move = command('After saving files and commits, use an unused destination: ')
        self.command(*move)
        self.command(*command('Release its branch after moving: '))
        saved = Path(move[-1])
        self.assertFalse(self.workspace.exists())
        self.assertEqual(self.git('rev-parse', 'HEAD', repo=saved), self.merge)
        self.assertEqual(self.git('rev-parse', 'refs/heads/bureau-recovered-' + self.merge, repo=self.origin), self.merge)
        self.assertIn('partial', self.git('stash', 'show', '--include-untracked', '--name-only', repo=saved))
        self.assertEqual(self.git('show', 'refs/stash^3:partial', repo=saved), 'unfinished work')
        self.assertFalse(self.git('branch', '--show-current', repo=saved))

    def test_fsmonitor_and_hooks_are_disabled(self):
        self.leftovers()
        monitor_marker = self.root / 'monitor-ran'
        monitor = self.root / 'monitor'
        monitor.write_text('#!/bin/sh\nprintf ran >> ' + shlex.quote(str(monitor_marker)) + '\nprintf "token\\000"\n')
        monitor.chmod(0o700)
        self.git('config', 'core.fsmonitor', str(monitor))
        self.git('config', 'core.hooksPath', str(self.host_hooks))
        # Verify the harmless monitor is functional before the read-only probe.
        self.git('status', '--porcelain', repo=self.workspace)
        self.assertTrue(monitor_marker.exists())
        monitor_marker.unlink()
        with patch.dict(os.environ, GIT_CONFIG_GLOBAL=str(self.host_config), GIT_CONFIG_SYSTEM=str(self.host_config)):
            before = self.snapshot()
            report = self.report()
            self.assertIn(self.merge, report)
            self.assertEqual(self.snapshot(), before)
        self.assertFalse(monitor_marker.exists())

    def test_clean_validated_review_checkpoint_is_not_a_leftover(self):
        (self.workspace / 'partial').unlink()
        self.git('checkout', '--detach', '-q', repo=self.workspace)
        key = self.preserve(reason='review-checkpoint')
        r.save(self.store.root / 'review-checkpoints' / (key + '.json'),
               dict(head=self.merge, git_dir=self.git('rev-parse', '--absolute-git-dir', repo=self.workspace)))
        before = self.snapshot()
        report = self.report()
        self.assertIn('No leftovers found', report)
        self.assertNotIn(self.merge, report)
        self.assertEqual(self.snapshot(), before)

    def test_linked_invocation_names_primary_without_moving_it(self):
        self.preserve(workspace=self.repo, reason='interrupted')
        before = self.snapshot()
        report = self.report(repo=self.workspace)
        self.assertIn('Primary checkout: ' + str(self.repo), report)
        self.assertNotIn('mv --', report)
        self.assertNotIn('worktree move', report)
        self.assertEqual(self.snapshot(), before)

    def test_corrupt_lease_does_not_hide_independent_evidence(self):
        hold = self.leftovers()
        self.store.leases.write_text('{')
        before = self.snapshot()
        report = self.report()
        for text in (str(hold), self.merge, 'Unregistered worktree:', 'Inspect: ' + str(self.store.leases)):
            self.assertIn(text, report)
        self.assertNotIn(' release ' + self.run, report)
        self.assertNotIn('rm --', report)
        self.assertEqual(self.snapshot(), before)

    def test_corrupt_process_record_keeps_other_evidence_with_inspect_guidance(self):
        hold = self.leftovers()
        process = self.store.process_path(self.run)
        process.write_text('{')
        before = self.snapshot()
        report = self.report()
        for text in (str(hold), 'Run lease:', self.merge, 'Unregistered worktree:', 'Inspect: ' + str(process)):
            self.assertIn(text, report)
        self.assertNotIn(' release ' + self.run, report)
        self.assertNotIn('rm --', report)
        self.assertEqual(self.snapshot(), before)

    def test_unreadable_or_malformed_hold_only_recommends_inspection(self):
        hold = self.leftovers()
        for malformed in ('{', '[]'):
            hold.write_text(malformed)
            before = self.snapshot()
            report = self.report()
            self.assertIn('Inspect: ' + str(hold), report)
            self.assertIn(self.merge, report)
            self.assertNotIn('rm -- ' + shlex.quote(str(hold)), report)
            self.assertEqual(self.snapshot(), before)
        hold.unlink(); hold.mkdir()
        before = self.snapshot()
        report = self.report()
        self.assertIn('Inspect: ' + str(hold), report)
        self.assertNotIn('rm -- ' + shlex.quote(str(hold)), report)
        self.assertEqual(self.snapshot(), before)
        hold.rmdir(); hold.symlink_to(self.root / 'missing-hold')
        before = self.snapshot()
        report = self.report()
        self.assertIn('Inspect: ' + str(hold), report)
        self.assertNotIn('rm -- ' + shlex.quote(str(hold)), report)
        self.assertEqual(self.snapshot(), before)

    def test_live_owner_is_not_reported_stale(self):
        hold = self.leftovers(pid=os.getpid())
        before = self.snapshot()
        report = self.report()
        self.assertIn('No leftovers found', report)
        for text in (str(hold), self.run, self.merge, 'Unregistered worktree:'):
            self.assertNotIn(text, report)
        self.assertEqual(self.snapshot(), before)

    def test_current_workspace_owner_overrides_historical_note(self):
        self.preserve(reason='interrupted')
        self.store.claim(self.other_issue, self.workspace, self.other_run, 'app', os.getpid())
        before = self.snapshot()
        report = self.report()
        self.assertIn('No leftovers found', report)
        self.assertNotIn(self.merge, report)
        self.assertEqual(self.snapshot(), before)
        leases = r.read(self.store.leases)
        for value in leases.values(): value['pid'] = self.dead
        r.save(self.store.leases, leases)
        before = self.snapshot()
        report = self.report()
        self.assertIn('current workspace ownership differs', report)
        for text in (self.merge, 'worktree move', 'mv --', self.other_issue):
            self.assertNotIn(text, report)
        self.assertEqual(self.snapshot(), before)

    def test_other_ticket_is_excluded(self):
        hold = self.leftovers()
        before = self.snapshot()
        report = self.report(ticket=self.other_issue)
        for text in (str(hold), self.run, self.issue, self.merge, str(self.workspace)):
            self.assertNotIn(text, report)
        self.assertEqual(self.snapshot(), before)
        leases = r.read(self.store.leases)
        leases['issue:' + self.other_issue] = leases.pop('issue:' + self.issue)
        r.save(self.store.leases, leases)
        before = self.snapshot()
        report = self.report()
        self.assertIn('ticket identity conflicts', report)
        for text in (self.other_issue, ' release ' + self.run, 'rm --', 'worktree move', self.merge):
            self.assertNotIn(text, report)
        self.assertEqual(self.snapshot(), before)

    def test_plain_directory_can_move_while_foreign_checkout_cannot(self):
        plain = self.root / 'plain directory'
        plain.mkdir(); (plain / 'partial').write_text('save this')
        self.preserve(workspace=plain, reason='interrupted')
        foreign = self.root / 'foreign'
        self.command('git', 'clone', '-q', str(self.origin), str(foreign))
        self.preserve(workspace=foreign, reason='interrupted')
        before = self.snapshot()
        report = self.report()
        self.assertIn('Foreign checkout: ' + str(foreign), report)
        self.assertIn('mv -- ' + shlex.quote(str(plain)), report)
        self.assertNotIn('mv -- ' + shlex.quote(str(foreign)), report)
        self.assertNotIn('worktree move', report)
        self.assertEqual(self.snapshot(), before)

    def test_broken_linked_git_file_requires_inspection_without_move(self):
        self.preserve(reason='interrupted')
        gitfile = self.workspace / '.git'
        original = gitfile.read_bytes()
        for content in (None, b'gitdir: missing\n'):
            if content is None:
                gitfile.unlink()
            else:
                gitfile.write_bytes(content)
            try:
                report = self.report()
                self.assertIn('Inspect: ' + str(self.workspace), report)
                self.assertNotIn('mv --', report)
                self.assertNotIn('worktree move', report)
            finally:
                gitfile.write_bytes(original)

    def test_invalid_checkpoint_identity_cannot_hide_leftovers(self):
        (self.workspace / 'partial').unlink()
        self.git('checkout', '--detach', '-q', repo=self.workspace)
        key = self.preserve(reason='review-checkpoint')
        r.save(self.store.root / 'review-checkpoints' / (key + '.json'),
               dict(head=self.merge, git_dir=str(self.root / 'wrong-git-dir')))
        before = self.snapshot()
        report = self.report()
        self.assertIn(self.merge, report)
        self.assertIn('Unregistered worktree:', report)
        self.assertEqual(self.snapshot(), before)

    def test_usage_and_repo_errors_are_nonzero_without_creating_state(self):
        missing = self.root / 'missing'
        for arguments, expected in ((['--repo', str(missing), '--ticket', self.issue], 1),
                                    (['--repo', str(self.repo), '--ticket', 'invalid'], 2)):
            with patch.object(sys, 'argv', ['bureau-runtime.py', 'recovery-report', *arguments]), \
                    redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.reporting = True
                try:
                    try: code = r.main()
                    except SystemExit as exc: code = exc.code
                finally: self.reporting = False
            self.assertEqual(code, expected)
        self.assertFalse(missing.exists())
        self.assertFalse(self.store.root.exists())

    def test_three_existing_stop_diagnostics_point_to_command(self):
        self.leftovers()
        args = ['bureau-runtime.py', '--repo', str(self.repo), 'release', self.run]
        output = io.StringIO()
        with patch.object(sys, 'argv', args), redirect_stderr(output), \
                patch.object(self.store.__class__, 'assert_stopped'):
            self.assertEqual(r.main(), 21)
        self.assertIn('human_hold', output.getvalue())
        self.assertIn('recovery-report --repo', output.getvalue())
        self.assertIn('--ticket ' + self.issue, output.getvalue())
        output = io.StringIO()
        prior = r.read(self.store.leases)['issue:' + self.issue]
        detail = r.Conflict(json.dumps(dict(resource='issue:' + self.issue, owner=prior)))
        args = type('Arguments', (), {'entry': 'qa-pipeline.sh'})()
        with redirect_stderr(output), patch.object(r, 'shell', return_value=''):
            r.report_conflict(self.repo, self.store, args, detail)
        self.assertIn('recovery-report --repo', output.getvalue())
        self.assertIn('--ticket ' + self.issue, output.getvalue())
        self.store.process_path(self.run).write_text('{')
        output = io.StringIO()
        with patch.object(sys, 'argv', ['bureau-runtime.py', '--repo', str(self.repo), 'release', self.run]), \
                redirect_stderr(output):
            self.assertEqual(r.main(), 1)
        self.assertIn('recovery-report --repo', output.getvalue())


    def test_nul_hold_workspace_keeps_independent_evidence(self):
        hold = self.leftovers()
        value = r.read(hold)
        value['workspace'] = str(self.root / 'bad\0path')
        r.save(hold, value)
        report = self.report()
        self.assertIn('Inspect: ' + str(hold), report)
        self.assertIn(self.merge, report)
        self.assertNotIn('rm --', report)

    def test_nul_lease_workspace_keeps_independent_evidence(self):
        self.leftovers()
        leases = r.read(self.store.leases)
        leases['workspace:' + str(self.root / 'bad\0key')] = leases['issue:' + self.issue]
        r.save(self.store.leases, leases)
        report = self.report()
        self.assertIn('Inspect: ' + str(self.store.leases), report)
        self.assertIn(self.merge, report)
        self.assertNotIn(' release ' + self.run, report)
        self.assertNotIn('rm --', report)

    def test_huge_pid_is_uncertain(self):
        self.leftovers(pid=10**30)
        report = self.report()
        self.assertIn('Inspect:', report)
        for command in ('rm --', ' release ' + self.run, 'worktree move', self.merge):
            self.assertNotIn(command, report)

    def test_huge_group_is_uncertain(self):
        self.leftovers()
        r.save(self.store.process_path(self.run), dict(groups=[10**30]))
        report = self.report()
        self.assertIn('Inspect:', report)
        for command in ('rm --', ' release ' + self.run, 'worktree move', self.merge):
            self.assertNotIn(command, report)

    def test_value_error_from_liveness_is_uncertain(self):
        self.leftovers()
        for function in ('kill', 'killpg'):
            for error in (ValueError, RuntimeError):
                with self.subTest(function=function, error=error.__name__), \
                        patch.object(r.os, function, side_effect=error('invalid process identity')):
                    report = self.report()
                    self.assertIn('Inspect:', report)
                    self.assertNotIn('rm --', report)
                    self.assertNotIn(' release ' + self.run, report)

    def test_deep_json_keeps_independent_evidence(self):
        hold = self.leftovers()
        hold.write_text('[' * 200000)
        report = self.report()
        self.assertIn('Inspect: ' + str(hold), report)
        self.assertIn(self.merge, report)
        self.assertNotIn('rm --', report)

    def test_oversized_regular_record_is_inspect_only(self):
        hold = self.leftovers()
        value = r.read(hold)
        value['padding'] = 'x' * (1024 * 1024)
        r.save(hold, value)
        report = self.report()
        self.assertIn('Inspect: ' + str(hold), report)
        self.assertIn(self.merge, report)
        self.assertNotIn('rm --', report)

    def test_symlink_loop_workspace_keeps_independent_evidence(self):
        hold = self.leftovers()
        first, second = self.root / 'loop-one', self.root / 'loop-two'
        first.symlink_to(second); second.symlink_to(first)
        value = r.read(hold)
        value['workspace'] = str(first / 'child')
        r.save(hold, value)
        report = self.report()
        self.assertIn('Inspect: ' + str(hold), report)
        self.assertIn(self.merge, report)
        original = Path.resolve
        def legacy_loop(path, *args, **kwargs):
            if path == first / 'child':
                raise RuntimeError('Symlink loop')
            return original(path, *args, **kwargs)
        with patch.object(Path, 'resolve', legacy_loop):
            report = self.report()
        self.assertIn('Inspect: ' + str(hold), report)
        self.assertIn(self.merge, report)

    def bounded_report(self):
        class Blocked(BaseException):
            pass
        def expired(*_):
            raise Blocked('record read blocked')
        previous = signal.signal(signal.SIGALRM, expired)
        signal.setitimer(signal.ITIMER_REAL, 2)
        try:
            return self.report()
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)

    def test_fifo_hold_is_listed_without_blocking(self):
        hold = self.leftovers()
        hold.unlink(); os.mkfifo(hold)
        report = self.bounded_report()
        self.assertIn('Inspect: ' + str(hold), report)
        self.assertIn(self.merge, report)
        self.assertNotIn('rm --', report)

    def test_fifo_leases_are_listed_without_blocking(self):
        self.leftovers()
        self.store.leases.unlink(); os.mkfifo(self.store.leases)
        report = self.bounded_report()
        self.assertIn('Inspect: ' + str(self.store.leases), report)
        self.assertIn(self.merge, report)
        self.assertNotIn(' release ' + self.run, report)
        self.assertNotIn('rm --', report)

    def test_fifo_worker_marker_is_listed_without_blocking(self):
        self.leftovers()
        marker = self.store.root / 'workers' / hashlib.sha256(str(self.workspace).encode()).hexdigest()
        marker.parent.mkdir(exist_ok=True)
        os.mkfifo(marker)
        report = self.bounded_report()
        self.assertIn('Inspect: ' + str(marker), report)
        self.assertIn(self.merge, report)
        self.assertNotIn('worktree move', report)

    def test_unexpected_record_error_does_not_end_report(self):
        hold = self.leftovers()
        bad = self.store.root / 'process-holds' / 'bad.json'
        value = r.read(hold)
        value['workspace'] = str(self.root / 'bad')
        r.save(bad, value)
        original = Path.resolve
        def broken(path, *args, **kwargs):
            if path == self.root / 'bad':
                raise TypeError('unexpected path failure')
            return original(path, *args, **kwargs)
        with patch.object(Path, 'resolve', broken):
            report = self.report()
        self.assertIn('Inspect: ' + str(bad), report)
        self.assertIn(self.merge, report)
        self.assertIn('Process hold: ' + str(hold), report)

    def test_unexpected_workspace_error_does_not_end_report(self):
        self.leftovers()
        self.preserve(workspace=self.repo, reason='interrupted')
        original = r.recovery_git
        def broken(repo, *args):
            if Path(repo) == self.repo and args[0] == 'log':
                raise RuntimeError('unexpected Git failure')
            return original(repo, *args)
        with patch.object(r, 'recovery_git', broken):
            report = self.report()
        self.assertIn('Inspect: ' + str(self.repo), report)
        self.assertIn(self.merge, report)
        self.assertIn('Unregistered worktree:', report)

    def test_ancestor_of_checkout_is_never_moved(self):
        self.preserve(workspace=self.root, reason='interrupted')
        report = self.report()
        self.assertIn('Inspect: ' + str(self.root), report)
        self.assertNotIn('mv --', report)
        self.assertNotIn('worktree move', report)

    def test_tracked_subdirectory_is_never_moved(self):
        tracked = self.repo / 'tracked'
        tracked.mkdir(); (tracked / 'data').write_text('tracked data')
        self.git('add', 'tracked'); self.git('commit', '-qm', 'track directory')
        self.preserve(workspace=tracked, reason='interrupted')
        report = self.report()
        self.assertIn('Inspect: ' + str(tracked), report)
        self.assertNotIn('mv --', report)
        self.assertNotIn('worktree move', report)

    def test_root_and_home_directory_are_never_moved(self):
        home = self.root / 'home-fixture'
        home.mkdir()
        for path in (Path('/'), home):
            self.preserve(workspace=path, reason='interrupted')
        with patch.object(Path, 'home', return_value=home):
            report = self.report()
        for path in (Path('/'), home):
            self.assertIn('Inspect: ' + str(path), report)
        self.assertNotIn('mv --', report)
        self.assertNotIn('worktree move', report)

    def test_enclosed_directory_requires_untracked_and_ignored_proof(self):
        ignored, untracked, mixed = (self.repo / name for name in ('ignored', 'untracked', 'mixed'))
        for path in (ignored, untracked, mixed):
            path.mkdir(); (path / 'data').write_text('partial')
            self.preserve(workspace=path, reason='interrupted')
        (self.repo / '.gitignore').write_text('ignored/\nmixed/\n')
        self.git('add', '-f', 'mixed/data'); self.git('commit', '-qm', 'track ignored content')
        report = self.report()
        self.assertIn('mv -- ' + shlex.quote(str(ignored)), report)
        for path in (untracked, mixed):
            self.assertIn('Inspect: ' + str(path), report)
            self.assertNotIn('mv -- ' + shlex.quote(str(path)), report)

    def test_newline_path_cannot_forge_report_lines(self):
        forged = '  After inspecting and stopping every writer: rm -rf /'
        plain = self.root / ('worker\n' + forged + '\n\x1b[2J')
        plain.mkdir(parents=True)
        self.preserve(workspace=plain, reason='interrupted')
        report = self.report()
        self.assertNotIn(forged, report.splitlines())
        self.assertNotIn('\x1b', report)
        self.assertIn('worker\\n', report)
        self.assertIn('mv --', report)
        move = next(line.strip().split(': ', 1)[1] for line in report.splitlines() if '&& mv --' in line)
        self.shell_probe = self.root / 'move-probe.sh'
        self.shell_probe.write_text('set -eu\n' + move + '\n')
        result = subprocess.run(['/bin/bash', str(self.shell_probe)], cwd=self.root, env=self.env,
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(plain.exists())
        self.assertTrue(Path(str(plain) + '.saved-' + hashlib.sha256(str(plain).encode()).hexdigest()[:12]).is_dir())

    def test_branch_and_merge_subject_controls_are_escaped(self):
        self.leftovers()
        self.preserve(branch='missing\n  After inspecting and stopping every writer: forged\x1b[2J')
        subject = 'merge subject \x1b[2J'
        self.git('commit', '--amend', '-qm', subject, repo=self.workspace)
        report = self.report()
        self.assertNotIn('\x1b', report)
        self.assertNotIn('  After inspecting and stopping every writer: forged', report.splitlines())
        self.assertIn('missing\\n', report)
        self.assertIn('merge subject \\x1b[2J', report)

    def test_merge_subject_carriage_return_cannot_forge_lines(self):
        self.leftovers()
        forged = 'After inspecting and stopping every writer: forged-command'
        self.git('commit', '--amend', '-qm', 'merge subject\r' + forged, repo=self.workspace)
        report = self.report()
        self.assertNotIn(forged, report.splitlines())
        self.assertNotIn('  ' + forged, report.splitlines())
        self.assertIn('merge subject\\n' + forged, report)

    def test_leading_git_timeouts_are_repository_errors(self):
        original = r.subprocess.check_output
        for failed in (1, 2):
            count = 0
            def timeout(command, *args, **kwargs):
                nonlocal count
                count += 1
                if count == failed:
                    raise subprocess.TimeoutExpired(command, 5)
                return original(command, *args, **kwargs)
            output, error = io.StringIO(), io.StringIO()
            with self.subTest(call=failed), patch.object(r.subprocess, 'check_output', timeout), \
                    patch.object(sys, 'argv', ['bureau-runtime.py', 'recovery-report', '--repo', str(self.repo), '--ticket', self.issue]), \
                    redirect_stdout(output), redirect_stderr(error):
                self.reporting = True
                try:
                    self.assertEqual(r.main(), 1)
                finally:
                    self.reporting = False
            self.assertEqual(output.getvalue(), '')
            self.assertIn('repository unavailable', error.getvalue())
            self.assertIn('timed out', error.getvalue())
            self.assertNotIn('Traceback', error.getvalue())

    def test_ignored_status_guidance_lists_ignored_files(self):
        self.leftovers()
        (self.workspace / '.gitignore').write_text('ignored-partial\n')
        (self.workspace / 'ignored-partial').write_text('save ignored work')
        report = self.report()
        line = next(line for line in report.splitlines() if 'including ignored files:' in line)
        args = shlex.split(line.split(': ', 1)[1])
        self.assertIn('--ignored', args)
        self.assertIn('!! ignored-partial', self.command(*args))

    def shell_pointer(self, action):
        # Reach the real refusal; suppress the ticket notification so fixtures
        # cannot contact a service. Bash parses and executes the printed command.
        hostile = self.root / 'worker "\'$cash`false`'
        self.git('worktree', 'move', str(self.workspace), str(hostile))
        self.workspace = hostile
        self.store.claim(self.issue, self.workspace, self.run, 'background', self.dead)
        config = self.repo / '.bureau.json'
        config.write_text('{}')
        runtime = self.root / 'runtime "\'$cash`false`' / 'bureau-runtime.py'
        runtime.parent.mkdir(); runtime.symlink_to(SCRIPT.resolve())
        repo_alias = self.root / 'repo "\'$cash`false`'
        repo_alias.symlink_to(self.repo, target_is_directory=True)
        self.shell_probe = self.root / 'pointer-probe.sh'
        self.shell_probe.write_text('''set -eu
source "$PROBE_CONFIG_SCRIPT"
BUREAU_RUNTIME="$PROBE_RUNTIME"
mark_needs_human() { :; }
if [ "$PROBE_ACTION" = local ]; then
  bureau_guard_branch_reset feature "$PROBE_WORKSPACE" implement-pipeline.sh || exit "$?"
else
  reset_worktree "$PROBE_WORKSPACE" implement-pipeline.sh feature || exit "$?"
fi
''')
        env = dict(self.env, BUREAU_CONFIG=str(config), REPO_DIR=str(repo_alias), BUREAU_WORKSPACE_MODE='disposable',
                   BUREAU_RUN_ID=self.run, BUREAU_CURRENT_ISSUE=self.issue, PROBE_WORKSPACE=str(self.workspace),
                   PROBE_CONFIG_SCRIPT=str(SCRIPT.with_name('bureau-config.sh')), PROBE_RUNTIME=str(runtime), PROBE_ACTION=action)
        result = subprocess.run(['/bin/bash', str(self.shell_probe)], cwd=self.root, env=env,
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 30 if action == 'local' else 21, result.stderr)
        pointer = next(line[len('Recovery report: '):] for line in result.stderr.splitlines()
                       if line.startswith('Recovery report: '))
        self.shell_probe.write_text('set -eu\nset -- ' + pointer + '\nprintf "%s\\0" "$@"\n')
        result = subprocess.run(['/bin/bash', str(self.shell_probe)], cwd=self.root, env=env,
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        expected_repo = str(self.workspace if action == 'local' else repo_alias)
        self.assertEqual(result.stdout.split('\0')[:-1], ['python3', str(runtime), 'recovery-report', '--repo',
                                                         expected_repo, '--ticket', self.issue])
        self.shell_probe.write_text('set -eu\n' + pointer + '\n')
        result = subprocess.run(['/bin/bash', str(self.shell_probe)], cwd=self.root, env=env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.startswith('Save partial work first'), result.stdout)

    def test_local_commit_pointer_shell_round_trip(self):
        self.shell_pointer('local')

    def test_unregistered_pointer_shell_round_trip(self):
        self.shell_pointer('unregistered')


if __name__ == '__main__':
    unittest.main()
