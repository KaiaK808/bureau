"""Offline command/publication contracts. All Git writes target temporary repositories."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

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
        self.env = {k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
        self.env.update(HOME=str(self.root), GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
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

    def wrapped(self, args, label='wrapper'):
        env, events = boundary.child_environment(self.env, self.root / label, 'implement', 'repository')
        p = subprocess.run(['git', *args], env=env, cwd=self.repo, capture_output=True, text=True, timeout=10)
        if events.stat().st_size:
            boundary.atomic(self.attempts, {'attempts':[json.loads(line) for line in events.read_text().splitlines()]})
        return p, events


class BoundaryTests(unittest.TestCase):
    def fixture(self, function):
        with tempfile.TemporaryDirectory(prefix='agent-boundary-') as scratch:
            f = Fixture(scratch)
            with patch.dict(os.environ, f.env, clear=True): function(f)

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

    def test_absolute_bypass_remote_effect_and_detection_control(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            head = f.commit('bypass')
            f.git('push', '-q', 'origin', 'HEAD:refs/heads/main')
            self.assertEqual(f.tip('main'), head)  # Detection cannot undo publication.
            # Agent moves local tracking refs to conceal the remote write.
            f.git('update-ref', 'refs/remotes/origin/main', f.base)
            self.assertEqual(f.end(), 25)
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 25)
            events = f.state.with_suffix('.events.jsonl').read_text()
            self.assertIn('remote_changed', events)
            self.assertIn(f.base, events); self.assertIn(head, events)
            # Negative control: omitting the after-read leaves the pre-pass pin
            # unheld despite the already changed remote.
            pin = json.loads(f.state.read_text()); pin['blocked'] = 0
            boundary.atomic(f.state, pin)
            with patch.object(f.b, 'compare', return_value=0):
                self.assertEqual(f.end(), 0)
                with self.assertRaises(AssertionError): self.assertEqual(f.end(), 25)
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
            # Control is the bypass test above: base containing stage work is 25.
        self.fixture(check)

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
                    # Negative control: the parent still has ordinary PATH.
                    f.git('push', '-q', 'origin', 'ticket')
                    self.assertEqual(f.tip('ticket'), f.base)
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
            self.assertEqual(fresh.publish('ticket', 'main', '', head, None), 0)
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
                    self.assertEqual(b.publish('ticket', 'main', '', head, None), 0)
                    self.assertEqual(marker.exists(), mode is not False)
                self.fixture(check)

    def test_shell_helpers_keep_pins_across_command_substitution(self):
        def check(f):
            config = f.repo / '.bureau.json'; config.write_text('{}')
            decoy = f.root / 'decoy.git'; f.git('init', '-q', '--bare', str(decoy))
            head = f.commit('shell helper work')
            script = ('set -euo pipefail; source "$1"; BRANCH=ticket; '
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


if __name__ == '__main__': unittest.main()
