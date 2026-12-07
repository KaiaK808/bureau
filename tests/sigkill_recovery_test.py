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

    def stale_hold(self, **updates):
        self.store.claim(self.issue, self.workspace, self.run, 'background', self.dead)
        r.save(self.store.process_path(self.run), dict(groups=[self.dead], interrupted=False))
        path = self.store.root / 'process-holds' / 'stale.json'
        r.save(path, dict(kind='outside_gate', run_id=self.run, issue=self.issue,
                          workspace=str(self.workspace), owner_pid=self.dead, groups=[self.dead], **updates))
        return path

    def test_next_start_reports_all_leftovers_and_preserves_live_other_ticket(self):
        stale = self.stale_hold()
        # Hold a different ticket's file lock throughout recovery.
        live = r.pg.ProcessHold(self.store.root, 'outside_gate', self.root / 'other',
                                run_id=self.other_run, issue=self.other_issue)
        self.addCleanup(live.close)
        self.store.claim(self.other_issue, self.root / 'other', self.other_run, 'background', os.getpid())
        live_bytes = live.path.read_bytes()
        prior = r.read(self.store.leases)
        marker = self.store.root / 'workers' / hashlib.sha256(str(self.workspace).encode()).hexdigest()
        self.assertFalse(marker.exists())
        code, report = self.start()
        self.assertEqual(code, 25, report)
        self.assertIn('Local commits retained', report)
        self.assertIn(self.merge, report)
        self.assertIn('Unregistered worktree retained in place: ' + str(self.workspace), report)
        self.assertIn('Uncommitted files retained', report)
        self.assertIn('stash push --include-untracked', report)
        self.assertIn('worktree move', report)
        self.assertNotIn('stage-ran', report)
        self.assertFalse(stale.exists())
        leases = r.read(self.store.leases)
        self.assertFalse(any(v['run_id'] == self.run for v in leases.values()))
        self.assertEqual(leases['issue:' + self.other_issue], prior['issue:' + self.other_issue])
        self.assertEqual(live.path.read_bytes(), live_bytes)
        self.assertEqual((self.workspace / 'partial').read_text(), 'unfinished work\n')
        self.assertEqual(self.git('rev-parse', 'HEAD', repo=self.workspace), self.merge)
        self.assertEqual(self.git('rev-parse', 'origin/feature'), self.pushed)
        self.assertEqual(len(self.git('rev-list', '--parents', '-1', self.merge).split()), 3)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][-1], '25')
        # A journal retains the same single report after the hold/lease are gone.
        code, again = self.start()
        self.assertEqual(code, 25, again)
        self.assertIn(self.merge, again)
        self.assertEqual(len(self.calls), 1)

    def test_live_owner_is_recorded_and_nothing_is_released(self):
        hold = r.pg.ProcessHold(self.store.root, 'outside_gate', self.workspace,
                                run_id=self.run, issue=self.issue)
        # Unlocking is deliberately insufficient proof of death.
        hold.close()
        record = r.read(hold.path)
        self.assertEqual(record.get('owner_pid'), os.getpid())
        self.assertIsNone(record['groups'])
        self.store.claim(self.issue, self.workspace, self.run, 'background', os.getpid())
        before = self.store.leases.read_bytes(), hold.path.read_bytes()
        code, report = self.start()
        self.assertEqual(code, 21, report)
        self.assertEqual((self.store.leases.read_bytes(), hold.path.read_bytes()), before)
        self.assertEqual(self.calls, [])
        self.assertFalse((self.store.root / 'recovery-holds').exists())
        self.assertEqual((self.workspace / 'partial').read_text(), 'unfinished work\n')
        self.assertEqual(self.git('rev-parse', 'HEAD', repo=self.workspace), self.merge)

    def test_legacy_and_launch_gap_records_report_every_obstacle_without_release(self):
        path = self.stale_hold()
        for variant in ('legacy', 'launch-gap', 'live-group', 'live-owner', 'denied-owner', 'runtime-launch-gap', 'missing-runtime', 'corrupt-runtime'):
            with self.subTest(variant=variant):
                record = r.read(path)
                record.update(owner_pid=self.dead, groups=[self.dead])
                if variant == 'legacy': record.pop('owner_pid')
                if variant == 'launch-gap': record['groups'] = None
                if variant == 'live-group': record['groups'] = [os.getpgrp()]
                if variant in ('live-owner', 'denied-owner'): record['owner_pid'] = os.getpid()
                r.save(self.store.process_path(self.run), dict(groups=[self.dead], interrupted=False))
                if variant == 'runtime-launch-gap':
                    r.save(self.store.process_path(self.run), dict(groups=[], interrupted=True))
                if variant == 'missing-runtime': self.store.process_path(self.run).unlink()
                if variant == 'corrupt-runtime': self.store.process_path(self.run).write_text('{')
                r.save(path, record)
                before = path.read_bytes(), self.store.leases.read_bytes()
                real_probe = os.kill
                def probe(pid, signum):
                    if variant == 'denied-owner' and pid == os.getpid():
                        raise PermissionError('fixture probe denied')
                    return real_probe(pid, signum)
                with patch.object(r.pg, 'assert_groups_stopped', side_effect=(
                        r.pg.TerminationUncertain('live group') if variant == 'live-group' else None)), \
                        patch.object(r.pg.os, 'kill', side_effect=probe):
                    code, report = self.start()
                self.assertEqual(code, 25, report)
                for text in ('Process hold', 'Run lease', self.merge, 'Uncommitted files', 'Unregistered worktree'):
                    self.assertIn(text, report)
                self.assertEqual((path.read_bytes(), self.store.leases.read_bytes()), before)
                self.assertIn('rm --', report)

    def test_fully_proven_clean_registered_restart_continues(self):
        path = self.stale_hold()
        (self.workspace / 'partial').unlink()
        self.git('push', '-q', 'origin', 'feature', repo=self.workspace)
        marker = self.store.root / 'workers' / hashlib.sha256(str(self.workspace).encode()).hexdigest()
        marker.parent.mkdir(parents=True)
        marker.write_text(self.git('rev-parse', '--absolute-git-dir', repo=self.workspace))
        code, report = self.start(exit_code=18)
        self.assertEqual(code, 18, report)
        self.assertFalse(path.exists())
        self.assertFalse(any(v['run_id'] == self.run for v in r.read(self.store.leases).values()))
        self.assertEqual(self.git('rev-parse', 'HEAD', repo=self.workspace), self.merge)
        self.assertEqual(list((self.store.root / 'recovery-holds').glob('*.json')), [])
        self.assertEqual(self.calls, [])

    def test_spawn_publishes_owner_and_group_receipt(self):
        hold = r.pg.ProcessHold(self.store.root, 'outside_gate', self.workspace,
                                run_id=self.run, issue=self.issue)
        try:
            with hold.spawn([sys.executable, '-B', '-c', 'pass', str(self.root)],
                            start_new_session=True, env=self.env) as child:
                child.wait(timeout=5)
                record = r.read(hold.path)
                self.assertEqual(record['groups'], [child.pid])
                self.assertEqual(record['owner_pid'], os.getpid())
        finally:
            hold.close(stopped=True)
        self.assertFalse(hold.path.exists())


if __name__ == '__main__':
    unittest.main()
