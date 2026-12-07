"""Restart admission against local bare/clone Git fixtures, without providers."""
import argparse
from contextlib import redirect_stderr
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import stat
import unittest
from unittest.mock import patch

import git_maintenance

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(os.environ.get('BUREAU_TEST_RUNTIME_SCRIPT', ROOT / 'templates/scripts/bureau-runtime.py'))
spec = importlib.util.spec_from_file_location('recovery_runtime', SCRIPT)
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)


class RestartRecoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='bureau-restart-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.repo = self.root / 'clone'
        self.origin = self.root / 'origin.git'
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('BUREAU_', 'GIT_'))}
        self.env.update(git_maintenance.OFF_ENV, PYTHONDONTWRITEBYTECODE='1')
        self.command('git', 'init', '-q', '--bare', '-b', 'main', str(self.origin))
        git_maintenance.disable(self.origin)
        self.command('git', 'clone', '-q', str(self.origin), str(self.repo))
        git_maintenance.disable(self.repo)
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        (self.repo / 'seed').write_text('seed\n')
        self.git('add', 'seed')
        self.git('commit', '-qm', 'seed')
        self.git('push', '-q', 'origin', 'main')
        self.git('switch', '-qc', 'feature')
        (self.repo / 'feature').write_text('feature\n')
        self.git('add', 'feature')
        self.git('commit', '-qm', 'feature work')
        self.git('push', '-q', 'origin', 'feature')
        self.pushed = self.git('rev-parse', 'HEAD')
        self.git('switch', '-q', 'main')
        (self.repo / 'base').write_text('base\n')
        self.git('add', 'base')
        self.git('commit', '-qm', 'base update')
        self.git('push', '-q', 'origin', 'main')
        self.workspace = self.root / 'worker'
        self.git('worktree', 'add', '-q', str(self.workspace), 'feature')
        self.git('merge', '--no-ff', '-qm', 'merge main for validation', 'origin/main', repo=self.workspace)
        self.merge = self.git('rev-parse', 'HEAD', repo=self.workspace)
        (self.workspace / 'partial').write_text('unfinished work\n')
        self.store = r.Store(self.repo)
        self.issue = 'TEST' + '-1'
        self.other_issue = 'TEST' + '-2'
        self.run = 'a' * 32
        self.other_run = 'b' * 32
        self.calls = []
        r.save(self.repo / '.bureau.json', {'agents': {}, 'repo': {}})
        patcher = patch.dict(os.environ, {**self.env, 'BUREAU_CONFIG': str(self.repo / '.bureau.json')}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        # A reaped fixture child supplies an actually absent PID. No signals.
        with subprocess.Popen([sys.executable, '-B', '-c', 'pass', str(self.root)], env=self.env) as child:
            child.wait(timeout=5)
            self.dead = child.pid
        with self.assertRaises(ProcessLookupError):
            os.kill(self.dead, 0)
        # Fail closed at the real shared subprocess boundary. No provider or
        # shell can run, including through an unexpectedly imported module.
        original = subprocess.Popen
        def local_only(command, *args, **kwargs):
            self.assertIsInstance(command, (list, tuple))
            self.assertEqual(command[0], 'git', 'unexpected subprocess: ' + str(command))
            return original(command, *args, **kwargs)
        launcher = patch.object(subprocess, 'Popen', side_effect=local_only)
        launcher.start()
        self.addCleanup(launcher.stop)
        dispatch_spec = importlib.util.spec_from_file_location('recovery_dispatch', SCRIPT.with_name('bureau-dispatch.py'))
        self.dispatch = importlib.util.module_from_spec(dispatch_spec)
        dispatch_spec.loader.exec_module(self.dispatch)
        self.trace = patch.object(r, 'shell', side_effect=self.shell)
        self.trace.start()
        self.addCleanup(self.trace.stop)

    def command(self, *args):
        result = subprocess.run(args, cwd=self.root, env=self.env, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def git(self, *args, repo=None):
        return self.command('git', '-C', str(repo or self.repo), *args)

    def shell(self, repo, function, *args, **kwargs):
        self.assertEqual(function, 'bureau_ownership_trace')
        self.calls.append(args)
        return ''

    def start(self, exit_code=0):
        args = argparse.Namespace(issue=self.issue, workspace=str(self.workspace), entry='qa-pipeline.sh',
                                  command=['bash', '-c', 'exit ' + str(exit_code)])
        output = io.StringIO()
        with redirect_stderr(output):
            try: code = r.execute(self.repo, args, self.store)
            except r.AdmissionStop as exc: code = exc.code
        return code, output.getvalue()

    def stale_hold(self, pid=None):
        self.store.claim(self.issue, self.workspace, self.run, 'background', self.dead if pid is None else pid)
        r.save(self.store.process_path(self.run), dict(groups=[self.dead], interrupted=False))
        path = self.store.root / 'process-holds' / 'stale.json'
        # A killed adopted runner has no stopped/join receipt at the baseline.
        r.save(path, dict(kind='outside_gate', run_id=self.run, issue=self.issue,
                          workspace=str(self.workspace), adopted=True))
        return path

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

    def assert_inventory(self, report, hold):
        for text in ('Save partial work first', 'Process hold', str(hold), 'rm --',
                     'Run lease', str(self.store.leases), ' release ' + self.run,
                     'Local commits retained', self.merge, ' branch ', ' push origin ',
                     'Unregistered worktree', str(self.workspace), 'worktree move',
                     'checkout --detach', 'stash push --include-untracked'):
            self.assertIn(text, report)
        positions = [report.index(text) for text in ('Process hold', 'Run lease', 'Local commits retained', 'Unregistered worktree')]
        self.assertEqual(positions, sorted(positions))

    def test_combined_leftovers_are_reported_without_any_disk_change(self):
        hold = self.stale_hold()
        before = self.snapshot()
        for _ in range(2):
            code, report = self.start()
            self.assertEqual(code, 25, report)
            self.assert_inventory(report, hold)
            self.assertEqual(report.count('Bureau restart recovery:'), 1)
            self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.calls, [])

    def test_live_owner_control_and_dead_owner_report(self):
        hold = self.stale_hold(pid=os.getpid())
        before = (self.store.leases.read_bytes(), hold.read_bytes(),
                  self.git('rev-parse', 'HEAD', repo=self.workspace), (self.workspace / 'partial').read_bytes())
        code, report = self.start()
        self.assertEqual(code, 21, report)
        self.assertNotIn('restart recovery', report)
        self.assertNotIn('Local commits retained', report)
        self.assertEqual((self.store.leases.read_bytes(), hold.read_bytes(),
                          self.git('rev-parse', 'HEAD', repo=self.workspace),
                          (self.workspace / 'partial').read_bytes()), before)
        self.assertEqual(self.calls, [])
        # The same control becomes reportable only after its owner is absent.
        leases = r.read(self.store.leases)
        for value in leases.values(): value['pid'] = self.dead
        r.save(self.store.leases, leases)
        before = self.snapshot()
        code, report = self.start()
        self.assertEqual(code, 25, report)
        self.assert_inventory(report, hold)
        self.assertEqual(self.snapshot(), before)

    def test_malformed_hold_is_listed_with_all_other_leftovers(self):
        hold = self.stale_hold()
        for malformed in ('{', '[]', '{"run_id":null}', '{"issue":[],"run_id":"' + self.run + '"}'):
            with self.subTest(malformed=malformed):
                hold.write_text(malformed)
                before = self.snapshot()
                code, report = self.start()
                self.assertEqual(code, 25, report)
                self.assert_inventory(report, hold)
                self.assertEqual(self.snapshot(), before)

    def test_dispatch_dry_run_cli_and_environment_write_nothing(self):
        hold = self.stale_hold()
        for cli, environment in ((True, '0'), (False, '1')):
            with self.subTest(cli=cli, environment=environment), patch.dict(os.environ, BUREAU_DRY_RUN=environment):
                args = argparse.Namespace(dry_run=cli, poll_seconds=1, max_concurrent=1)
                dispatcher = self.dispatch.Dispatcher(self.repo, args, -1)
                before = self.snapshot()
                output = io.StringIO()
                handlers = {sig: self.dispatch.signal.getsignal(sig) for sig in
                            (self.dispatch.signal.SIGTERM, self.dispatch.signal.SIGINT, self.dispatch.signal.SIGHUP)}
                try:
                    with redirect_stderr(output), self.assertRaises(self.dispatch.Stop) as caught:
                        dispatcher.run()
                finally:
                    for sig, handler in handlers.items(): self.dispatch.signal.signal(sig, handler)
                self.assertEqual(caught.exception.code, 25)
                self.assert_inventory(output.getvalue(), hold)
                self.assertEqual(self.snapshot(), before)

    def test_dispatch_cancellation_during_report_keeps_130(self):
        hold = self.stale_hold()
        helpers = self.dispatch.Helpers(self.repo, self.store.root)
        before = self.snapshot()
        reports = []
        def cancel(message):
            reports.append(message)
            helpers.stop()
        with patch.object(self.dispatch.r, 'note', side_effect=cancel):
            with self.assertRaises(self.dispatch.Stop) as caught:
                helpers.call('exit 99')
        self.assertEqual(caught.exception.code, 130)
        self.assertTrue(helpers.stopping)
        self.assert_inventory('\n'.join(reports), hold)
        self.assertIsNone(helpers.child)
        self.assertEqual(self.snapshot(), before)

    def test_other_ticket_live_hold_and_dirty_registered_worker_stay_owned(self):
        hold = self.stale_hold()
        marker = self.store.root / 'workers' / hashlib.sha256(str(self.workspace).encode()).hexdigest()
        marker.parent.mkdir(parents=True)
        marker.write_text(self.git('rev-parse', '--absolute-git-dir', repo=self.workspace))
        live = r.pg.ProcessHold(self.store.root, 'outside_gate', self.root / 'other',
                                run_id=self.other_run, issue=self.other_issue)
        self.addCleanup(live.close)
        self.store.claim(self.other_issue, self.root / 'other', self.other_run, 'background', os.getpid())
        before = self.snapshot()
        code, report = self.start()
        self.assertEqual(code, 25, report)
        for text in (str(hold), self.merge, 'Dirty worker retained in place'):
            self.assertIn(text, report)
        self.assertNotIn(str(live.path), report)
        self.assertNotIn(self.other_issue, report)
        self.assertEqual(self.snapshot(), before)
        # Another ticket cannot acquire the dirty worker for a destructive reset.
        with self.assertRaises(r.Conflict):
            self.store.claim(self.other_issue, self.workspace, self.other_run, 'background', os.getpid())
        self.assertEqual(self.snapshot(), before)


if __name__ == '__main__':
    unittest.main()
