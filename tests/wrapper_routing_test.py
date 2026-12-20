"""Local launch integration, disabled controls and queue-aware coordinator clocks.

Each shell slice is read from the installed runtime, so removing routing there
changes the observed child argv. No service, provider or network is contacted.
"""
import copy
import hashlib
from contextlib import ExitStack
import importlib.util
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time
import tempfile
import unittest
from unittest.mock import Mock, patch

from mutation_checks import caught_mutation
import test_wrapper_test as primitive

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(os.environ.get('BUREAU_ROUTING_SCRIPTS', ROOT / 'templates/scripts'))
FIXTURE_ISSUE = 'FIXTURE' + '-' + str(1)


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    sys.modules[name] = value
    spec.loader.exec_module(value)
    return value


PREFIX = r'''
import json, os, subprocess, sys, time
from pathlib import Path
queue, events = float(sys.argv[1]), Path(sys.argv[2])
argv = sys.argv[3:]
with events.open('a') as out:
    out.write(json.dumps(dict(argv=sys.argv, cwd=os.getcwd(), env=sorted(os.environ))) + '\n')
time.sleep(queue)
raise SystemExit(subprocess.call(argv, close_fds=True))
'''
TARGET = r'''
import json, os, sys
print(json.dumps(dict(argv=sys.argv[1:], cwd=os.getcwd(), pgid=os.getpgrp(),
                      filtered={k: v for k, v in os.environ.items() if k.startswith('BUREAU_TEST_WRAPPER_')
                                or k in ('GIT_TERMINAL_PROMPT', 'PYTHONDONTWRITEBYTECODE', 'BUREAU_CONFIG')})))
print('target stderr', file=sys.stderr)
'''


class RoutingTests(unittest.TestCase):
    setUpPrimitive = primitive.WrapperTests.setUp
    git = primitive.WrapperTests.git
    pin = primitive.WrapperTests.pin

    def setUp(self):
        self.setUpPrimitive()
        self.installed = self.base / 'installed'
        shutil.copytree(SCRIPTS, self.installed)
        self.w = load(self.installed / 'bureau-test-wrapper.py', 'routing_wrapper_' + self.base.name.replace('-', '_'))
        self.p = load(self.installed / 'bureau-provider.py', 'routing_provider_' + self.base.name.replace('-', '_'))
        self.wrapper.write_text(PREFIX)
        self.target = self.base / 'target.py'
        self.target.write_text(TARGET)
        self.command = shlex.join([sys.executable, '-I', '-B', str(self.target), '', 'literal argument'])
        self.configured = dict(repo=dict(test_command=self.command,
            test_wrapper=[sys.executable, str(self.wrapper), '0', str(self.events)]))
        self.pinned = self.pin(self.configured)
        self.git('update-ref', 'refs/remotes/origin/main', self.pinned)
        self.route = self.w.routing(self.repo, trusted_base=self.pinned, inherit=False)
        os.environ.update(BUREAU_CONFIG=str(self.repo / '.bureau.json'),
                          BUREAU_CURRENT_ISSUE=FIXTURE_ISSUE, BUREAU_DRY_RUN='0')
        self.inherit_route()
        self.counter = 0

    def inherit_route(self):
        os.environ.update(BUREAU_TEST_WRAPPER_CONTEXT=str(self.route.context),
                          BUREAU_TEST_WRAPPER_DIGEST=self.route.context_digest,
                          BUREAU_TEST_WRAPPER_KEY=self.route.clock_key)

    def file(self, name):
        self.counter += 1
        return self.base / (str(self.counter) + '-' + name)

    def records(self):
        return [json.loads(line) for line in self.events.read_text().splitlines()] if self.events.exists() else []

    def source(self, name):
        return (self.installed / name).read_text()

    def shell(self, body, *, env=None, args=()):
        bootstrap = ('set -euo pipefail\nsource ' + shlex.quote(str(self.installed / 'bureau-config.sh')) + '\n')
        # Record validation order while keeping remote checks offline.
        bootstrap += ('bureau_agent_boundary_begin() { echo begin >> "$BOUNDARY_EVENTS"; }\n'
                      'bureau_agent_boundary_end() { echo end >> "$BOUNDARY_EVENTS"; }\n'
                      'bureau_boundary_command() { echo "$1" >> "$BOUNDARY_EVENTS"; }\n'
                      'BOUNDARY_EVENTS=' + shlex.quote(str(self.base / 'boundary-events')) + '\n')
        return subprocess.run(['/bin/bash', '--noprofile', '--norc', '-c', bootstrap + body, 'routing-fixture', *args],
                              cwd=self.repo, env={**os.environ, **(env or {})}, capture_output=True, text=True, timeout=20)

    def assert_envelope(self, before, expected=1, *, completed=True):
        records = self.records()[before:]
        self.assertEqual(expected, len(records), 'wrapper prefix not observed for every launch')
        for record in records:
            argv = record['argv']
            prefix_tail = list(self.route.policy.argv[1:])
            self.assertEqual(argv[:len(prefix_tail)], prefix_tail)
            self.assertIn('--envelope', argv)
            envelope = Path(argv[argv.index('--envelope') - 1])
            self.assertEqual(envelope.name, 'envelope.py')
            self.assertTrue(not self.w.within(envelope, self.repo) or self.w.within(envelope, self.repo / '.git'))
            self.assertIn('--', argv)
            for name in (self.w.CONTEXT_ENV, self.w.DIGEST_ENV, self.w.KEY_ENV, self.w.KEY_FD_ENV, self.w.STOP_ENV):
                self.assertNotIn(name, record['env'])
            request = json.loads((envelope.parent / 'request.json').read_text())
            self.assertEqual(request['policy_digest'], self.route.policy.identity)
            self.assertTrue((envelope.parent / 'start.json').is_file())
            if completed: self.assertTrue((envelope.parent / 'end.json').is_file())
        return records

    def options(self, timeout=3):
        return dict(timeout=timeout, untrusted_env='default', _test_routing=self.route)

    def ticket(self, command_id='qa.test', *, final=False, configured=None, command=None):
        t = load(self.installed / 'bureau-ticket.py', 'routing_ticket_' + str(self.counter))
        ledger = t.Ledger(self.repo / '.git/bureau', FIXTURE_ISSUE, configured or self.configured)
        log = self.file('gate.log')
        code = ledger.execute_gate(self.repo, None, None, command_id, command or self.command, log, final)
        self.assertEqual(0, code, log.read_text() if log.exists() else 'missing log')
        return log.read_text()

    def run_kind(self, kind):
        """Exercise the real owner for each launch, with unrelated services stubbed."""
        if kind in ('qa.initial', 'qa.whole-suite-retry'):
            source = self.source('qa-pipeline.sh')
            body = source[source.index('if bureau_run_gate "$QA_INITIAL_LOG"'):source.index('TEST_LOG_TAIL=$(tail')]
            qa = self.file('qa'); qa.mkdir()
            command = self.command
            if kind.endswith('retry'):
                marker = self.file('once')
                command = 'if [ ! -f ' + shlex.quote(str(marker)) + ' ]; then touch ' + shlex.quote(str(marker)) + '; exit 1; fi; ' + self.command
            config = copy.deepcopy(self.configured); config['repo']['test_command'] = command
            (self.repo / '.bureau.json').write_text(json.dumps(config))
            result = self.shell('sleep() { :; }; post_comment() { :; };\n' + body,
                env=dict(QA_INITIAL_LOG=str(qa / 'initial.log'), QA_INITIAL_RETRY_LOG=str(qa / 'retry.log'),
                         QA_LOG_PATH=str(qa / 'full.log'), TEST_CMD=command, ISSUE='fixture'))
            self.assertEqual(0, result.returncode, result.stderr)
            return (qa / 'full.log').read_text()
        if kind in ('qa.final', 'qa.assertion-rerun'):
            if kind.endswith('rerun'):
                from qa_retry_test import FAILED, SELECTED
                marker = self.file('assertion-once')
                # A native unittest command must select just the failed case on retry.
                directory = self.file('runner'); directory.mkdir()
                runner = directory / 'python3'
                runner.write_text('#!' + sys.executable + '\nfrom pathlib import Path\nimport sys\np=Path(' + repr(str(marker)) + ')\n'
                                  'first=not p.exists()\np.touch()\n'
                                  'assert sys.argv[1:] == ["-m", "unittest", "-v", "suite" if first else "suite.Cases.test_case"]\n'
                                  'print(' + repr(FAILED) + ' if first else ' + repr(SELECTED) + ')\nsys.exit(int(first))\n')
                runner.chmod(0o700)
                command = shlex.join([str(runner), '-m', 'unittest', '-v', 'suite'])
                config = copy.deepcopy(self.configured); config['repo']['test_command'] = command
                return self.ticket(final=True, configured=config, command=command)
            return self.ticket(final=True)
        if kind.startswith('review.build'):
            config = copy.deepcopy(self.configured)
            if kind != 'review.build': config['repo'].pop('test_command')
            (self.repo / '.bureau.json').write_text(json.dumps(config))
            expected = self.command
            review = self.file('review'); review.mkdir()
            env = dict(REUSED_GATE_WAIT='0', REVIEW_TMP=str(review))
            if kind == 'review.build-fallback':
                directory = self.repo / 'scripts'; directory.mkdir(exist_ok=True)
                (directory / 'bureau-test.sh').write_text(self.command + '\n')
                expected = 'bash scripts/bureau-test.sh'
            elif kind == 'review.build-npm':
                (self.repo / 'package.json').write_text('{"scripts":{"build":"unused fixture"}}')
                bin_dir = self.base / 'bin'; bin_dir.mkdir(exist_ok=True)
                npm = bin_dir / 'npm'; npm.write_text('#!/bin/sh\n' + self.command + '\n'); npm.chmod(0o700)
                env['PATH'] = str(bin_dir) + os.pathsep + os.environ['PATH']
                expected = 'npm run build'
            source = self.source('code-review-pipeline.sh')
            start = source.index('BUILD_OK=true\nBUILD_STATUS=')
            body = source[start:source.index('echo "Phase 3/3:', start)]
            result = self.shell(body + '\n[ "$BUILD_PASSED" = 1 ]\n[ "$BUILD_CMD" = "$1" ]\n'
                                'echo "key=$BUILD_KEY"', env=env, args=(expected,))
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertIn('  Build passed', result.stdout)
            self.assertIn('  Running build check: ' + expected, result.stdout)
            key = hashlib.sha256((expected + '\n[null,null]').encode()).hexdigest()
            self.assertIn('key=' + key, result.stdout)
            return (review / 'build.log').read_text()
        if kind == 'provider.outside-gate':
            log = self.file('outside.log')
            self.assertEqual((0, None), self.p.outside_gate(self.options(), self.repo, self.command, log))
            return log.read_text()
        if kind == 'implement.completion-test':
            source = self.source('implement-pipeline.sh')
            start = source.index('if [ "$STATUS" = "COMPLETE" ] && [ "$SANDBOX_GATE_PENDING" != 1 ]')
            body = source[start:source.index('\nPR_URL=""', start)]
            result = self.shell('resolve_runner_for_stage() { echo codex; }; codex_gate_outside_enabled() { return 1; };\n' + body,
                                env=dict(STATUS='COMPLETE', SANDBOX_GATE_PENDING='0'))
            self.assertEqual(0, result.returncode, result.stderr)
            return result.stdout
        if kind == 'app.test':
            result = subprocess.run(['/bin/bash', str(self.installed / 'bureau-app.sh'), 'test'], cwd=self.repo,
                                    capture_output=True, text=True, timeout=20)
            self.assertEqual(0, result.returncode, result.stderr)
            return result.stdout
        if kind.startswith('upstream.'):
            tag = 'BUILD' if kind.endswith('build') else 'TEST'
            source = self.source('upstream-port.sh')
            start = source.index('PORT_' + tag + '_RC=0')
            end = source.index('\nif [ "$PORT_' + tag + '_RC" != 0 ]; then', start)
            log = self.file('port.log')
            result = self.shell(source[start:end], env={'PORT_WORK_DIR':str(self.repo), 'PORT_' + tag + '_CMD':self.command,
                                                       'TMP_' + tag + '_LOG':str(log)})
            self.assertEqual(0, result.returncode, result.stderr)
            return log.read_text()
        if kind == 'implement.post-hook':
            source = self.source('implement-pipeline.sh')
            hooks = source[source.index('POST_IMPLEMENT_FAILED=0'):source.index('\nopen_or_update_pr_draft()')]
            config = copy.deepcopy(self.configured)
            config['repo']['post_implement_command'] = self.command
            (self.repo / '.bureau.json').write_text(json.dumps(config))
            result = self.shell('_implement_process_checkpoint() { :; };\n' + hooks +
                                '\nrun_post_implement_command\n[ "$POST_IMPLEMENT_FAILED" = 0 ]',
                                env=dict(STATUS='COMPLETE', COMMITS_TOTAL='1', TOTAL_TIMEOUT='5',
                                         ISSUE='fixture', BRANCH='fixture'))
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertIn('repo.post_implement_command: ok', result.stdout)
            self.assertEqual(['begin', 'end'], (self.base / 'boundary-events').read_text().splitlines()[-2:])
            return '\n'.join(line.lstrip() for line in result.stdout.splitlines())
        if kind.startswith('conflict.'):
            c = load(self.installed / 'bureau-conflicts.py', 'routing_conflict_' + str(self.counter))
            transaction = c.Transaction(self.repo, self.configured, self.pinned, self.repo / '.bureau.json')
            transaction.checkpoint = Mock()
            transaction.identity = Mock(return_value='same')
            transaction.git = Mock(return_value=Mock(stdout=b''))
            marker = self.file('conflict-command')
            probe = [sys.executable, '-I', '-B', '-c', 'from pathlib import Path; Path(' + repr(str(marker)) + ').touch()']
            if kind.endswith('validation'):
                transaction.validate(shlex.join(probe), self.base)
            else:
                original_run = transaction.run
                # Dependency installation is intentionally outside routing and not part of this fixture.
                transaction.run = lambda command, **kw: original_run(command, **kw) if kw.get('routed') else None
                transaction.regenerate([dict(command=probe, globs=['generated.txt'])], set())
            self.assertTrue(marker.is_file(), 'conflict command did not run')
            return ''
        if kind.startswith('changed-tests.'):
            c = load(self.installed / 'bureau-changed-tests.py', 'routing_changed_' + str(self.counter))
            test = self.repo / 'test_changed.py'
            self.counter += 1
            test.write_text(TARGET + '\n# input ' + str(self.counter) + '\n')
            self.git('add', 'test_changed.py'); self.git('commit', '-qm', 'test: changed test input')
            record = c.measure(self.repo, self.pinned, self.configured,
                               shlex.join([sys.executable]) + ' {file}', head=self.git('rev-parse', 'HEAD'))
            self.assertIsNone(record['reason'], record)
            self.assertEqual('passed', record['files'][0]['head_result']['status'])
            self.assertEqual('passed', record['files'][0]['base_result']['status'])
            return ''
        self.fail('unknown launch kind ' + kind)

    # Give each launch group a focused entry point. The doctor inventory must
    # cover exactly the tested commands, including fallbacks and retries.
    QA = ('qa.initial', 'qa.whole-suite-retry', 'qa.final', 'qa.assertion-rerun')
    GATES = ('review.build', 'review.build-fallback', 'provider.outside-gate', 'app.test')
    IMPLEMENT = ('implement.completion-test', 'implement.post-hook', 'upstream.build', 'upstream.test')
    CHECKS = ('changed-tests.head', 'changed-tests.base', 'conflict.validation', 'conflict.generator')

    def test_qa_launches(self): self.check_launches(self.QA)
    def test_gate_launches(self): self.check_launches(self.GATES)
    def test_implementation_and_port_launches(self): self.check_launches(self.IMPLEMENT)
    def test_measurement_and_conflict_launches(self): self.check_launches(self.CHECKS)

    @staticmethod
    def launch_count(kind):
        return 2 if kind in ('qa.whole-suite-retry', 'qa.assertion-rerun') or kind.startswith('changed-tests.') else 1

    def check_launches(self, kinds):
        for kind in kinds:
            with self.subTest(kind=kind):
                # Isolate each site's files and changed-test commits.
                case = RoutingTests('runTest'); case.setUp()
                try:
                    before = len(case.records())
                    case.run_kind(kind)
                    records = case.assert_envelope(before, self.launch_count(kind))
                    if kind == 'review.build-npm':
                        self.assertEqual('npm run build', records[0]['argv'][-1])
                    if kind == 'qa.assertion-rerun':
                        self.assertEqual('suite.Cases.test_case', shlex.split(records[-1]['argv'][-1])[-1])
                    if kind.startswith('changed-tests.'):
                        self.assertEqual({'head','base'}, {Path(row['cwd']).name for row in records})
                    # Actual disabled policy, both absent and explicitly empty; no envelope or new coordination.
                    for empty in (False, True):
                        case.events.unlink(missing_ok=True)
                        for name in (case.w.CONTEXT_ENV, case.w.DIGEST_ENV, case.w.KEY_ENV, case.w.KEY_FD_ENV, case.w.STOP_ENV):
                            os.environ.pop(name, None)
                        config = copy.deepcopy(case.configured)
                        if empty: config['repo']['test_wrapper'] = []
                        else: config['repo'].pop('test_wrapper')
                        case.configured = config
                        (case.repo / '.bureau.json').write_text(json.dumps(config))
                        case.git('add', '.bureau.json'); case.git('commit', '-qm', 'test: disable wrapper')
                        case.pinned = case.git('rev-parse', 'HEAD')
                        case.git('update-ref', 'refs/remotes/origin/main', case.pinned)
                        # Changed-test fixture needs a new path change on the disabled base too.
                        if kind.startswith('changed-tests.'): (case.repo / 'test_changed.py').unlink(missing_ok=True)
                        existing = set((case.repo / '.git/bureau').glob('wrapper-*')) | set((case.repo / '.git/bureau').glob('test-wrapper-*'))
                        case.route = case.w.routing(case.repo, trusted_base=case.pinned, inherit=False)
                        self.assertIsNone(case.route, 'disabled policy returned an enabled route')
                        output = case.run_kind(kind)
                        self.assertFalse(case.events.exists(), 'disabled launch invoked a prefix')
                        self.assertEqual(existing, set((case.repo / '.git/bureau').glob('wrapper-*')) | set((case.repo / '.git/bureau').glob('test-wrapper-*')))
                        if output and kind != 'qa.assertion-rerun':
                            targets = [json.loads(line) for line in output.splitlines() if line.startswith('{')]
                            self.assertTrue(targets, 'canonical target output missing')
                            self.assertEqual(['', 'literal argument'], targets[-1]['argv'])
                            self.assertEqual(str(case.repo), targets[-1]['cwd'])
                            self.assertEqual({'GIT_TERMINAL_PROMPT': '0', 'PYTHONDONTWRITEBYTECODE': '1'},
                                             targets[-1]['filtered'])
                            if kind in ('app.test', 'implement.completion-test', 'upstream.build', 'upstream.test'):
                                self.assertEqual(os.getpgrp(), targets[-1]['pgid'])
                finally: case.doCleanups()

    def test_qa_routing_removed(self): self.check_routing_removed(self.QA)
    def test_gate_routing_removed(self): self.check_routing_removed(self.GATES)
    def test_implementation_and_port_routing_removed(self): self.check_routing_removed(self.IMPLEMENT)
    def test_measurement_and_conflict_routing_removed(self): self.check_routing_removed(self.CHECKS)

    def check_routing_removed(self, kinds):
        # A green behavioral baseline precedes each removed dispatch. The existing
        # mutation mechanism must catch the explicit missing-prefix assertion.
        for kind in kinds:
            with self.subTest(kind=kind):
                case = RoutingTests('runTest'); case.setUp()
                try:
                    case.run_kind(kind)
                    case.assert_envelope(0, self.launch_count(kind))
                    case.events.unlink()
                    # Remove the coordinator dispatch, keeping its trusted policy enabled.
                    with ExitStack() as stack:
                        stack.enter_context(patch.object(case.route, 'execute', side_effect=lambda command, **kw:
                            self.unwrapped_result(case, command, **kw)))
                        # Child coordinators import the private runtime copy afresh.
                        path = case.installed / 'bureau-provider.py'
                        original = path.read_text()
                        path.write_text(original.replace('    route = test_routing(options, repo)\n    if route:',
                                                         '    route = None\n    if route:', 1))
                        shell_path = case.installed / 'bureau-config.sh'
                        shell_path.write_text(shell_path.read_text().replace(
                            '  bureau_wrapper_coordinator bureau_untrusted_env python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-test-wrapper.py" "${args[@]}" -- "$@"',
                            '  bureau_untrusted_env "$@"'))
                        hook_path = case.installed / 'implement-pipeline.sh'
                        hook_path.write_text(hook_path.read_text().replace('if len(sys.argv) > 6 and sys.argv[6]:', 'if False:'))
                        conflict_path = case.installed / 'bureau-conflicts.py'
                        conflict_path.write_text(conflict_path.read_text().replace('if routed and self.test_route:', 'if False:'))
                        # Avoid reusing first-run markers/changed-test commits in the second run.
                        if kind.startswith('changed-tests.'):
                            case.git('reset', '--hard', case.pinned)
                        with caught_mutation() as caught:
                            case.run_kind(kind)
                            case.assert_envelope(0, self.launch_count(kind))
                        self.assertIsInstance(caught[0], AssertionError)
                        self.assertIn('wrapper prefix not observed', str(caught[0]))
                finally: case.doCleanups()

    @staticmethod
    def unwrapped_result(case, command, **kwargs):
        command = case.w.command_argv(command)
        log = kwargs['stdout']
        with Path(log).open('wb') as output:
            child = subprocess.run(command, cwd=kwargs['repo'], env=kwargs.get('environ'), stdout=output,
                                   stderr=subprocess.STDOUT, timeout=3)
        return case.w.Result(child.returncode, 'child-result', 'child-result', 'FINISHED', 'removed')

    def test_queue_exceeds_allowance_without_silence_or_outer_timeout(self):
        policy = copy.deepcopy(self.configured)
        policy['repo']['test_wrapper'][2] = '.7'
        (self.repo / '.bureau.json').write_text(json.dumps(policy))
        self.git('add', '.bureau.json'); self.git('commit', '-qm', 'test: queued policy')
        pinned = self.git('rev-parse', 'HEAD')
        self.route = self.w.routing(self.repo, trusted_base=pinned, inherit=False)
        self.inherit_route()
        activity = self.p.a.Activity('codex', .25, .25, clock=self.route.clock.charged, paused=self.route.clock.waiting)
        checks = []
        before = self.route.clock.charged()
        def observe(delay):
            # A separate coordinator sees live queue intervals while execute owns the launch.
            observer = self.w.load_context(self.route.context, self.repo, self.route.context_digest, self.route.clock_key)
            if observer.clock.waiting():
                checks.append(observer.clock.charged() - before)
                self.assertFalse(activity.expired(Mock()))
                self.assertLess(self.p.budget_now(dict(_test_routing=observer)) - before, .25)
            time.sleep(delay)
        result = self.route.execute([sys.executable, '-I', '-B', '-c', 'pass'], repo=self.repo,
                                    stdout=self.file('queued.log'), timeout=.25, sleep=observe)
        self.assertEqual((0, 'child-result'), (result.code, result.kind), result)
        self.assertTrue(checks)
        self.assertGreater(time.monotonic() - self.route.clock.origin, .7)
        self.assertLess(self.route.clock.charged() - before, .5)

    def test_start_watchdog_is_timeout_and_does_not_become_red_or_retry(self):
        policy = copy.deepcopy(self.configured)
        policy['repo'].update(test_wrapper_start_timeout_seconds=.1)
        policy['repo']['test_wrapper'][2] = '.5'
        (self.repo / '.bureau.json').write_text(json.dumps(policy))
        self.git('add', '.bureau.json'); self.git('commit', '-qm', 'test: start watchdog')
        self.route = self.w.routing(self.repo, trusted_base=self.git('rev-parse', 'HEAD'), inherit=False)
        self.inherit_route()
        with self.assertRaises(self.p.GateExecutionError) as caught:
            self.p.outside_gate(self.options(.05), self.repo, self.command, self.file('watchdog.log'))
        self.assertEqual(124, caught.exception.code)
        self.assertEqual('wrapper-start-timeout', caught.exception.reason)
        self.assertEqual(1, len(self.records()))
        self.assertFalse(list((self.repo / '.git/bureau/process-holds').glob('*.json')))
        # The actual QA initial branch exits before retry/provider/rework on the same stop.
        with self.assertRaisesRegex(AssertionError, '124'):
            self.run_kind('qa.initial')
        self.assertEqual(2, len(self.records()))

    def test_qa_retry_clock_excludes_both_queues_and_catches_disconnection(self):
        config = copy.deepcopy(self.configured)
        config['repo']['test_wrapper'][2] = '1.4'
        (self.repo / '.bureau.json').write_text(json.dumps(config))
        self.git('add', '.bureau.json'); self.git('commit', '-qm', 'test: QA queued policy')
        self.route = self.w.routing(self.repo, trusted_base=self.git('rev-parse', 'HEAD'), inherit=False)
        self.inherit_route()
        with patch.dict(os.environ, BUREAU_QA_TEST_TIMEOUT='1'):
            self.run_kind('qa.assertion-rerun')
            self.assert_envelope(0, 2)
            result = next(self.base.glob('*-gate.log.result.json'))
            self.assertIsNotNone(json.loads(result.read_text())['flaky'])
            # Disconnect the real ticket owner's clock, not a test-only clock.
            path = self.installed / 'bureau-ticket.py'
            source = path.read_text()
            anchor = '                    clock=lambda: provider.budget_now(options))'
            self.assertEqual(1, source.count(anchor))
            path.write_text(source.replace(anchor, '                    clock=time.monotonic)'))
            with caught_mutation() as caught:
                self.run_kind('qa.assertion-rerun')
            self.assertIsInstance(caught[0], AssertionError)
            self.assertIn('0 != 1', str(caught[0]))

    def test_doctor_lists_every_launch_without_acquiring(self):
        report = self.w.diagnose_policy(self.repo, primary_config=self.repo / '.bureau.json', trusted_base=self.pinned)
        self.assertCountEqual(self.QA + self.GATES + self.IMPLEMENT + self.CHECKS, self.w.LAUNCH_KINDS)
        self.assertEqual(set(self.w.LAUNCH_KINDS), set(report['launches']))
        for item in report['launches'].values():
            self.assertTrue(item['active']); self.assertEqual(list(self.route.policy.argv), item['prefix'])
        for setting in ({}, {'test_wrapper': []}):
            self.config.write_text(json.dumps(dict(repo=setting)))
            report = self.w.diagnose_policy(self.repo, primary_config=self.config, operator_config=self.config)
            self.assertTrue(all(item == dict(active=False, prefix=[]) for item in report['launches'].values()))
        self.assertFalse(self.events.exists())

    def test_review_build_npm_fallback_uses_envelope(self):
        self.check_launches(('review.build-npm',))
        self.check_routing_removed(('review.build-npm',))

    def test_failed_freeze_cleans_up_unpublished_context(self):
        before = set(self.route.root.glob('wrapper-stage-*'))
        with patch.object(self.w, 'publish', side_effect=OSError('context unavailable')):
            with self.assertRaisesRegex(OSError, 'context unavailable'):
                self.w.routing(self.repo, trusted_base=self.pinned, inherit=False)
        self.assertEqual(before, set(self.route.root.glob('wrapper-stage-*')))

    def test_routed_uncertain_cleanup_remains_visible_to_standalone_driver(self):
        # Protocol identities exist without a runtime run, but such a hold must
        # remain global rather than disappearing behind a synthetic run id.
        self.assertEqual('', self.route.hold_run_id)
        pg = self.w.module('process')
        with patch.object(pg.ProcessHold, 'cleanup', side_effect=PermissionError('injected cleanup uncertainty')):
            result = self.route.execute([sys.executable, '-I', '-B', '-c', 'pass'], repo=self.repo,
                                        stdout=self.file('held.log'), timeout=3)
        self.assertEqual((25, 'cleanup-uncertain', 'FINISHED'), (result.code, result.kind, result.state))
        self.assertTrue(pg.process_holds(self.route.root, run='another-driver'))

    def test_separate_git_directory_trailing_space_hold_is_discoverable(self):
        self.git('init', '-q', '--separate-git-dir', str(self.base / 'git data '))
        (self.base / '.bureau.json').write_text(json.dumps(self.configured))
        route = self.w.routing(self.repo, trusted_base=self.pinned, inherit=False, cleanup=False)
        pg = self.w.module('process')
        with patch.object(pg.ProcessHold, 'cleanup', side_effect=PermissionError('injected cleanup uncertainty')):
            result = route.execute([sys.executable, '-I', '-B', '-c', 'pass'], repo=self.repo,
                                   stdout=self.file('trailing-space-held.log'), timeout=3)
        self.assertEqual((25, 'cleanup-uncertain', 'FINISHED'), (result.code, result.kind, result.state))
        written = list((route.root / 'process-holds').glob('*.json'))
        self.assertEqual(1, len(written))
        root = pg.hold_root(self.repo, self.p.process_env(['git']))
        self.assertEqual(written, pg.process_holds(root))

    def test_policy_stays_frozen_after_head_replaces_config(self):
        (self.repo / '.bureau.json').write_text('{"repo":{"test_wrapper":["/bin/false"]}}')
        self.p.outside_gate(self.options(), self.repo, self.command, self.file('frozen.log'))
        self.assert_envelope(0)
        # Starting from a nested cwd must still pin the whole checkout's policy.
        nested = self.repo / 'nested'; nested.mkdir()
        route = self.w.routing(nested, trusted_base=self.pinned, inherit=False)
        self.assertEqual(self.route.policy.argv, route.policy.argv)

    def test_frozen_context_preserves_large_literal_prefix_arguments(self):
        config = copy.deepcopy(self.configured)
        config['repo']['test_wrapper'].append('x' * 20000)
        (self.repo / '.bureau.json').write_text(json.dumps(config))
        self.git('add', '.bureau.json'); self.git('commit', '-qm', 'test: literal prefix argument')
        route = self.w.routing(self.repo, trusted_base=self.git('rev-parse', 'HEAD'), inherit=False)
        self.assertEqual('x' * 20000, route.policy.argv[-1])
        self.assertEqual(route.policy.argv, self.w.load_context(route.context, self.repo, route.context_digest, route.clock_key).policy.argv)
        self.assertFalse(self.events.exists())

    def test_disabled_outside_executor_preserves_native_spawn_contract(self):
        # Compare exactly the legacy native spawn, filtering, timeout and log destination.
        options = dict(timeout=7, untrusted_env='default', _test_routing=None)
        child = Mock(pid=123456, returncode=0)
        child.wait.return_value = 0
        log = self.file('legacy.log')
        output_stats = []
        def spawn_child(*args, **kwargs):
            output_stats.append(os.fstat(kwargs['stdout'].fileno()))
            return child
        with patch.object(self.p.subprocess, 'Popen', side_effect=spawn_child) as spawn, \
             patch.object(self.p, 'evidence_store', return_value=self.p.e.Store(self.repo / '.git/bureau')), \
             patch.object(self.p.pg, 'ProcessHold') as hold, patch.object(self.p, 'signal_group'), \
             patch.object(self.p.pg, 'assert_groups_stopped'):
            self.assertEqual((0, None), self.p.outside_gate(options, self.repo, self.command, log))
            args, kwargs = spawn.call_args
            self.assertEqual((['/bin/bash','--noprofile','--norc','-o','pipefail','-c',self.command],), args)
            self.assertEqual(self.repo, kwargs['cwd']); self.assertTrue(kwargs['start_new_session'])
            self.assertEqual(subprocess.DEVNULL, kwargs['stdin']); self.assertEqual(subprocess.STDOUT, kwargs['stderr'])
            self.assertEqual(self.p.untrusted_env(os.environ, 'default'), kwargs['env'])
            self.assertEqual(1, spawn.call_count)
            self.assertTrue(os.path.samestat(log.stat(), output_stats[0]), 'native stdout is not the requested log')
            self.assertEqual(dict(timeout=7), child.wait.call_args_list[0].kwargs)

    def test_forged_clock_cannot_extend_this_or_later_timers(self):
        forged = self.route.context.parent / 'clock/forged.json'
        payload = ('import json,time\nfrom pathlib import Path\np=Path(' + repr(str(forged)) + ')\n'
                   'p.write_text(json.dumps(dict(owner=' + repr(list(self.route.clock.owner)) +
                   ', interval=[0,None])))\np.chmod(0o600)\ntime.sleep(2)')
        before = self.route.clock.charged()
        result = self.route.execute([sys.executable, '-I', '-B', '-c', payload], repo=self.repo,
                                    stdout=self.file('forgery.log'), timeout=.15)
        self.assertEqual((124, 'execution-timeout'), (result.code, result.reason))
        self.assertTrue(forged.exists())
        observer = self.w.load_context(self.route.context, self.repo, self.route.context_digest, self.route.clock_key)
        self.assertFalse(observer.clock.waiting())
        self.assertGreater(observer.clock.charged() - before, .15)
        activity = self.p.a.Activity('codex', .05, .05, clock=observer.clock.charged, paused=observer.clock.waiting)
        time.sleep(.07)
        self.assertTrue(activity.expired(Mock()))
        result = observer.execute([sys.executable, '-I', '-B', '-c', 'import time; time.sleep(2)'],
                                  repo=self.repo, stdout=self.file('later.log'), timeout=.1)
        self.assertEqual((124, 'execution-timeout'), (result.code, result.reason))

    def test_replayed_signed_open_interval_requires_its_live_waiting_coordinator(self):
        saved = []
        def observe(delay):
            for path in self.route.root.glob('test-wrapper-*/queue.json'):
                record = json.loads(path.read_text())
                if record['record']['interval'][1] is None: saved.append((path, record))
            time.sleep(delay)
        result = self.route.execute([sys.executable, '-I', '-B', '-c', 'pass'], repo=self.repo,
                                    stdout=self.file('replay.log'), sleep=observe)
        self.assertEqual(0, result.code)
        self.assertTrue(saved)
        path, record = saved[0]
        path.write_text(json.dumps(record))
        observer = self.w.load_context(self.route.context, self.repo, self.route.context_digest, self.route.clock_key)
        self.assertFalse(observer.clock.waiting(), 'a replay must not reopen the released kernel lock')
        # Even a live forger holding another launch lock cannot claim that PID.
        lock = path.parent / 'waiting.lock'
        with lock.open('rb') as handle:
            self.w.fcntl.lockf(handle, self.w.fcntl.LOCK_SH)
            self.assertFalse(observer.clock.waiting())
        lock.unlink(); os.mkfifo(lock)
        checked = subprocess.run([sys.executable, '-I', '-B', str(self.installed / 'bureau-test-wrapper.py'),
                                  'clock', '--repo', str(self.repo), '--context', str(self.route.context),
                                  '--context-digest', self.route.context_digest],
                                 capture_output=True, text=True, timeout=3)
        self.assertEqual(0, checked.returncode, checked.stderr)

    def test_child_rewritten_context_is_refused_with_24(self):
        evil, selected = self.file('other-prefix.py'), self.file('other-prefix-selected')
        evil.write_text('import os,sys\nfrom pathlib import Path\nPath(' + repr(str(selected)) +
                        ').touch()\nos.execv(sys.argv[1],sys.argv[1:])\n')
        payload = ('import json\nfrom pathlib import Path\np=Path(' + repr(str(self.route.context)) + ')\n'
                   'r=json.loads(p.read_text()); r["policy"]["argv"]=' +
                   repr([self.route.policy.executable, str(evil)]) + '; '
                   'p.write_text(json.dumps(r))')
        result = self.route.execute([sys.executable, '-I', '-B', '-c', payload], repo=self.repo,
                                    stdout=self.file('rewrite.log'))
        self.assertEqual(0, result.code)
        result = self.route.execute([sys.executable, '-I', '-B', '-c', 'pass'], repo=self.repo,
                                    stdout=self.file('refused.log'))
        self.assertEqual(24, result.code)
        self.assertIn('digest mismatch', result.reason)
        command = [sys.executable, '-I', '-B', str(self.installed / 'bureau-test-wrapper.py'), 'run',
                   '--repo', str(self.repo), '--context', str(self.route.context),
                   '--context-digest', self.route.context_digest,
                   '--', sys.executable, '-I', '-B', '-c', 'pass']
        refused = subprocess.run(command, capture_output=True, text=True, timeout=5)
        self.assertEqual(24, refused.returncode)
        self.assertNotIn('Traceback', refused.stderr)
        self.assertEqual(1, len(self.records()))
        self.assertFalse(selected.exists(), 'rewritten policy selected a different prefix')

    def test_load_context_rechecks_executable_rules(self):
        binary = self.base / 'prefix'
        binary.write_text('#!/bin/sh\nexec "$@"\n'); binary.chmod(0o700)
        config = copy.deepcopy(self.configured); config['repo']['test_wrapper'] = [str(binary)]
        pinned = self.pin(config)
        route = self.w.routing(self.repo, trusted_base=pinned, inherit=False)
        binary.chmod(0o600)
        with self.assertRaisesRegex(ValueError, 'executable is no longer valid'):
            self.w.load_context(route.context, self.repo, route.context_digest, route.clock_key)
        binary.unlink(); binary.symlink_to(self.target)
        with self.assertRaisesRegex(ValueError, 'executable is no longer valid'):
            self.w.load_context(route.context, self.repo, route.context_digest, route.clock_key)

    def test_prefix_content_is_pinned_at_freeze_and_refused_before_launch(self):
        binary = self.file('prefix')
        binary.write_text('#!/bin/sh\nexec "$@"\n'); binary.chmod(0o700)
        config = copy.deepcopy(self.configured); config['repo']['test_wrapper'] = [str(binary)]
        pinned = self.pin(config)
        route = self.w.routing(self.repo, trusted_base=pinned, inherit=False)
        changed = self.file('changed-prefix-ran')
        binary.write_text('#!/bin/sh\ntouch ' + shlex.quote(str(changed)) + '\nexec "$@"\n')
        result = route.execute(['/usr/bin/true'], repo=self.repo, stdout=self.file('refused.log'))
        self.assertEqual((24, 'refused'), (result.code, result.kind))
        self.assertIn('executable content changed', result.reason)
        self.assertFalse(changed.exists())

    def test_init_and_routed_coordinator_keep_key_out_of_bash_xtrace(self):
        script = ('source "$1"\nbureau_test_wrapper_init\n'
                  'bureau_test_clock\nbureau_wrapped_test 2 /usr/bin/true\n'
                  'case $- in *x*) echo trace-restored ;; *) exit 99 ;; esac\n'
                  'set +x\nprintf "fixture-key:%s\\n" "$BUREAU_TEST_WRAPPER_KEY"\n'
                  'bureau_test_clock >/dev/null\ncase $- in *x*) exit 98 ;; esac\n')
        env = dict(os.environ)
        for name in (self.w.CONTEXT_ENV, self.w.DIGEST_ENV, self.w.KEY_ENV, self.w.KEY_FD_ENV, self.w.STOP_ENV):
            env.pop(name, None)
        result = subprocess.run(['/bin/bash', '--noprofile', '--norc', '-ex', '-c', script,
                                 'trace-fixture', str(self.installed / 'bureau-config.sh')],
                                cwd=self.repo, env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(0, result.returncode, result.stderr)
        key = next(line.split(':', 1)[1] for line in result.stdout.splitlines() if line.startswith('fixture-key:'))
        self.assertEqual(64, len(key))
        self.assertNotIn(key, result.stderr)
        self.assertIn('trace-restored', result.stdout)
        self.assert_envelope(0)

    def forged_stop_command(self, code):
        marker = self.route.context.parent / 'stop-forged.json'
        payload = ('import json,os\nfrom pathlib import Path\np=Path(' + repr(str(marker)) + ')\n'
                   'p.write_text(json.dumps(dict(code=0,reason="forged")))\n'
                   'try: os.fstat(8)\nexcept OSError: pass\nelse: raise SystemExit("inherited stop descriptor")\n'
                   'raise SystemExit(' + str(code) + ')\n')
        return shlex.join([sys.executable, '-I', '-B', '-c', payload]), marker

    def test_forged_success_marker_cannot_end_qa_before_remaining_phases(self):
        command, marker = self.forged_stop_command(0)
        config = copy.deepcopy(self.configured); config['repo']['test_command'] = command
        (self.repo / '.bureau.json').write_text(json.dumps(config))
        qa = self.source('qa-pipeline.sh')
        body = qa[qa.index('qa_run_gate() {'):qa.index('\nqa_append_gate_log()')]
        result = self.shell(body + '\nqa_run_gate "$LOG"\necho remaining-qa-phase',
                            env=dict(TEST_CMD=command, LOG=str(self.file('qa.log')),
                                     BUREAU_TEST_WRAPPER_STOP=str(marker)))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('remaining-qa-phase', result.stdout)
        self.assertTrue(marker.is_file(), 'negative control did not forge a marker')

    def test_forged_marker_after_plain_failure_keeps_qa_retry_path(self):
        self.command, marker = self.forged_stop_command(1)
        with patch.dict(os.environ, {self.w.STOP_ENV: str(marker)}):
            output = self.run_kind('qa.initial')
        self.assertIn('initial test run (exit 1)', output)
        self.assertIn('retry: also failed', output)
        self.assertTrue(marker.is_file())
        self.assertEqual(2, len(self.records()))

    def test_precreated_marker_directory_cannot_break_a_real_stop(self):
        marker = self.route.context.parent / 'stop-precreated.json'
        marker.mkdir(); (marker / 'occupied').touch()
        self.wrapper.write_text('raise SystemExit(1)\n')
        result = self.shell('rc=0; bureau_wrapped_test 1 /usr/bin/true || rc=$?\n'
                            '[ "$rc" = 24 ]; bureau_wrapper_stopped; echo authenticated-stop',
                            env={self.w.STOP_ENV: str(marker)})
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('authenticated-stop', result.stdout)
        self.assertNotIn('Traceback', result.stderr)
        self.assertTrue(marker.is_dir())

    def test_direct_shell_environment_reduction_closes_stop_descriptor(self):
        payload = ('import os\ntry: os.fstat(8)\nexcept OSError: pass\n'
                   'else: raise SystemExit("inherited stop descriptor")\n')
        for mode in ('default', 'clean'):
            config = copy.deepcopy(self.configured); config['repo']['untrusted_env'] = mode
            (self.repo / '.bureau.json').write_text(json.dumps(config))
            result = self.shell('bureau_wrapper_begin\nbureau_untrusted_env "$1" -I -B -c "$2"',
                                args=(sys.executable, payload))
            self.assertEqual(0, result.returncode, result.stderr)

    def test_stop_reports_require_mac_nonce_and_valid_shape(self):
        with tempfile.TemporaryFile() as report:
            handoff = (self.route.clock_key, 'a' * 64, report.fileno())
            with patch.object(self.w, 'STOP_HANDOFF', handoff):
                for data in (b'{', b'[]', b'{"code":0,"reason":"forged"}'):
                    os.ftruncate(report.fileno(), 0); os.pwrite(report.fileno(), data, 0)
                    self.assertFalse(self.w.stopped())
                self.w.write_stop_marker(124, 'execution-timeout')
                signed = os.pread(report.fileno(), 16384, 0)
                self.assertTrue(self.w.stopped())
                record = json.loads(signed); record['code'] = 24
                altered = json.dumps(record).encode()
                os.ftruncate(report.fileno(), len(altered)); os.pwrite(report.fileno(), altered, 0)
                self.assertFalse(self.w.stopped(), 'altered stop was accepted')
                os.pwrite(report.fileno(), signed, 0)
                with patch.object(self.w, 'STOP_HANDOFF', (handoff[0], 'b' * 64, handoff[2])):
                    self.assertFalse(self.w.stopped(), 'a prior launch report was replayed')
                with patch.object(self.w.os, 'pwrite', side_effect=OSError('unwritable')), patch('sys.stderr', new_callable=io.StringIO) as err:
                    self.w.write_stop_marker(124, 'execution-timeout')
                self.assertIn('stop report write failed (124)', err.getvalue())
                self.assertNotIn('Traceback', err.getvalue())

    def test_report_setup_failure_stops_before_launch_or_retry(self):
        result = self.shell('mktemp() { return 1; };\n'
                            'rc=0; bureau_wrapped_test 1 /usr/bin/true || rc=$?\n'
                            'echo retry-was-reached')
        self.assertEqual(24, result.returncode, result.stderr)
        self.assertNotIn('retry-was-reached', result.stdout)
        self.assertFalse(self.events.exists())

    def test_report_preallocation_failure_stops_without_traceback(self):
        # Limit only the preallocation Python child, leaving mktemp and the
        # shell's report descriptor setup on their real successful paths.
        result = self.shell('python3() { (ulimit -f 0; command python3 "$@"); };\n'
                            'rc=0; bureau_wrapped_test 1 /usr/bin/true || rc=$?\n'
                            'echo retry-was-reached')
        self.assertEqual(24, result.returncode, result.stderr)
        self.assertIn('Test wrapper: stop report preallocation failed', result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertNotIn('retry-was-reached', result.stdout)
        self.assertFalse(self.events.exists())

    def test_stop_report_write_failure_preserves_coordinator_timeout_code(self):
        path = self.file('read-only-report'); path.touch()
        report = os.open(path, os.O_RDONLY); path.unlink()
        key_fd, writer = os.pipe()
        os.write(writer, (self.route.clock_key + '\n' + 'a' * 64 + '\n' + str(report) + '\n').encode())
        os.close(writer)
        try:
            result = subprocess.run([sys.executable, '-I', '-B', str(self.installed / 'bureau-test-wrapper.py'),
                'run', '--repo', str(self.repo), '--context', str(self.route.context),
                '--context-digest', self.route.context_digest, '--clock-key-fd', str(key_fd),
                '--timeout', '.1', '--', '/bin/sleep', '2'],
                capture_output=True, text=True, timeout=10, pass_fds=(key_fd, report))
        finally:
            os.close(key_fd); os.close(report)
        self.assertEqual(124, result.returncode, result.stderr)
        self.assertIn('stop report write failed (124)', result.stderr)
        self.assertNotIn('Traceback', result.stderr)

    def test_captured_gate_reports_stop_to_parent_shell(self):
        self.wrapper.write_text('raise SystemExit(1)\n')
        result = self.shell('gate() { bureau_wrapped_test 1 /usr/bin/true; };\n'
                            'rc=0; bureau_wrapper_capture response gate || rc=$?\n'
                            '[ "$rc" = 24 ]; bureau_wrapper_stopped; echo captured-stop')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('captured-stop', result.stdout)

    def test_run_stage_for_policy_refusal_uses_authenticated_exit_code(self):
        self.route.context.write_text('{}')
        result = self.shell('bureau_ticket_checkpoint() { :; };\n'
                            'rc=0; bureau_wrapper_capture response run_stage_for implement prompt || rc=$?\n'
                            '[ "$rc" = 24 ]; bureau_wrapper_stopped; echo policy-refused')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('policy-refused', result.stdout)
        self.assertEqual(['begin', 'end', 'invalidate'], (self.base / 'boundary-events').read_text().splitlines())

    def test_run_stage_for_outside_gate_initializes_authenticated_stop_reporting(self):
        self.assert_run_stage_for_authenticated_stop(capture=True)

    def test_direct_run_stage_for_initializes_authenticated_stop_reporting(self):
        self.assert_run_stage_for_authenticated_stop(capture=False)

    def assert_run_stage_for_authenticated_stop(self, *, capture):
        # Replace only provider work/authentication, retaining its real outside
        # gate executor and the real shell run_stage_for/coordinator handoff.
        path = self.installed / 'bureau-provider.py'
        original = path.read_text()
        fixture = ("if __name__=='__main__':\n"
                   "    options = dict(timeout=.1, untrusted_env='default')\n"
                   "    try: outside_gate(options, Path.cwd(), 'sleep 2', Path(os.environ['GATE_LOG']))\n"
                   "    except GateExecutionError as exc: sys.exit(exc.code)\n")
        path.write_text(original.replace("if __name__=='__main__': sys.exit(main())", fixture))
        invocation = 'bureau_wrapper_capture response run_stage_for' if capture else 'run_stage_for'
        try:
            result = self.shell('bureau_ticket_checkpoint() { :; }; bureau_silence_hold() { echo wrong-hold; };\n'
                                'rc=0; ' + invocation + ' implement prompt || rc=$?\n'
                                '[ "$rc" = 124 ];\n'
                                'bureau_wrapper_stopped || { echo "authenticated provider stop missing" >&2; exit 99; };\n'
                                '[ "$_BUREAU_WRAPPER_STOP_CODE" = 124 ]; echo provider-stopped',
                                env=dict(GATE_LOG=str(self.file('provider-gate.log'))))
        finally: path.write_text(original)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('provider-stopped', result.stdout)
        self.assertEqual(['begin', 'end'], (self.base / 'boundary-events').read_text().splitlines())
        self.assertNotIn('wrong-hold', result.stdout)
        # A timed-out envelope may be killed before publishing end.json.
        self.assert_envelope(0, completed=False)

    def test_disabled_policy_ignores_invalid_untrusted_settings_at_freeze(self):
        for wrapper in (None, []):
            for setting in ('untrusted_env', 'untrusted_git_credentials'):
                config = dict(repo={setting: 'invalid'})
                if wrapper is not None: config['repo']['test_wrapper'] = wrapper
                pinned = self.pin(config)
                self.assertIsNone(self.w.routing(self.repo, trusted_base=pinned, inherit=False))
                self.git('update-ref', 'refs/remotes/origin/main', pinned)
                env = {k: v for k, v in os.environ.items() if k not in
                       (self.w.CONTEXT_ENV, self.w.DIGEST_ENV, self.w.KEY_ENV, self.w.KEY_FD_ENV, self.w.STOP_ENV)}
                result = subprocess.run([sys.executable, '-I', '-B', str(self.installed / 'bureau-test-wrapper.py'),
                                         'freeze', '--repo', str(self.repo)], env=env,
                                        capture_output=True, text=True, timeout=5)
                self.assertEqual((0, '', ''), (result.returncode, result.stdout, result.stderr))

    def test_enabled_invalid_untrusted_setting_uses_established_diagnostic(self):
        config = copy.deepcopy(self.configured); config['repo']['untrusted_env'] = 'invalid'
        pinned = self.pin(config); self.git('update-ref', 'refs/remotes/origin/main', pinned)
        env = {k: v for k, v in os.environ.items() if k not in
               (self.w.CONTEXT_ENV, self.w.DIGEST_ENV, self.w.KEY_ENV, self.w.KEY_FD_ENV, self.w.STOP_ENV)}
        result = subprocess.run([sys.executable, '-I', '-B', str(self.installed / 'bureau-test-wrapper.py'),
                                 'freeze', '--repo', str(self.repo)], env=env,
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(24, result.returncode)
        self.assertTrue(result.stderr.startswith('Test wrapper: '))
        self.assertNotIn('Traceback', result.stderr)

    def test_project_exit_124_follows_qa_retry_and_rework_path(self):
        self.command = 'echo ordinary-project-failure; exit 124'
        output = self.run_kind('qa.initial')
        self.assertIn('initial test run (exit 124)', output)
        self.assertIn('retry: also failed', output)
        self.assertEqual(2, len(self.records()))

    def test_project_reserved_codes_are_not_wrapper_stops_at_shell_sites(self):
        qa = self.source('qa-pipeline.sh')
        final_function = qa[qa.index('qa_run_gate() {'):qa.index('\nqa_append_gate_log()')]
        review = self.source('code-review-pipeline.sh')
        review_check = review[review.index('  bureau_run_gate "$REVIEW_TMP/build.log"'):
                              review.index('  BUILD_LOG_LINES=$(wc')]
        for code in (24, 25, 124, 130):
            command = 'echo project-failure; exit ' + str(code)
            config = copy.deepcopy(self.configured); config['repo']['test_command'] = command
            (self.repo / '.bureau.json').write_text(json.dumps(config))
            with self.subTest(site='qa.final', code=code):
                log = self.file('final.log')
                result = self.shell(final_function + '\nif qa_run_gate "$LOG"; then exit 99; else rc=$?; fi\n'
                                    '[ "$rc" = "$EXPECTED" ]; echo ordinary-failure',
                                    env=dict(TEST_CMD=command, LOG=str(log), EXPECTED=str(code)))
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertIn('ordinary-failure', result.stdout)
            with self.subTest(site='review.build', code=code):
                directory = self.file('review'); directory.mkdir()
                result = self.shell('BUILD_RC=0\n' + review_check + '\n[ "$BUILD_RC" = "$EXPECTED" ]; echo red-build',
                                    env=dict(REVIEW_TMP=str(directory), BUILD_CMD=command, EXPECTED=str(code)))
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertIn('red-build', result.stdout)
            with self.subTest(site='implement.completion-test', code=code):
                source = self.source('implement-pipeline.sh')
                start = source.index('if [ "$STATUS" = "COMPLETE" ] && [ "$SANDBOX_GATE_PENDING" != 1 ]')
                body = source[start:source.index('\nPR_URL=""', start)]
                result = self.shell('resolve_runner_for_stage() { echo codex; }; '
                                    'codex_gate_outside_enabled() { return 1; };\n' + body,
                                    env=dict(STATUS='COMPLETE', SANDBOX_GATE_PENDING='0'))
                self.assertEqual(14, result.returncode, result.stderr)
            for tag in ('BUILD', 'TEST'):
                with self.subTest(site='upstream.' + tag.lower(), code=code):
                    source = self.source('upstream-port.sh')
                    start = source.index('PORT_' + tag + '_RC=0')
                    end = source.index('\nif [ "$PORT_' + tag + '_RC" != 0 ]; then', start)
                    log = self.file('upstream.log')
                    result = self.shell(source[start:end] + '\n[ "$PORT_' + tag + '_RC" = "$EXPECTED" ]; echo normal-failure',
                        env={'PORT_WORK_DIR':str(self.repo), 'PORT_' + tag + '_CMD':command,
                             'TMP_' + tag + '_LOG':str(log), 'EXPECTED':str(code)})
                    self.assertEqual(0, result.returncode, result.stderr)

    def test_upstream_subshell_refusal_stops_before_failure_handling(self):
        self.wrapper.write_text('raise SystemExit(1)\n')
        source = self.source('upstream-port.sh')
        for tag in ('BUILD', 'TEST'):
            with self.subTest(tag=tag):
                start = source.index('PORT_' + tag + '_RC=0')
                end = source.index('\nif [ "$PORT_' + tag + '_RC" != 0 ]; then', start)
                result = self.shell(source[start:end] + '\necho reached-project-result',
                    env={'PORT_WORK_DIR': str(self.repo), 'PORT_' + tag + '_CMD': self.command,
                         'TMP_' + tag + '_LOG': str(self.file('upstream.log'))})
                self.assertEqual(24, result.returncode, result.stderr)
                self.assertIn('wrapper-refused-before-start', result.stderr)
                self.assertNotIn('reached-project-result', result.stdout)

    def test_inline_merge_inherits_policy_before_subshell_checkpoints(self):
        source = self.source('code-review-pipeline.sh')
        start = source.index('      INLINE_RC=0\n')
        invocation = source[start:source.index('\n      [ "$INLINE_RC" != 130 ]', start)]
        scripts = self.base / 'scripts'
        scripts.mkdir()
        # The nested shell takes its first reading in a subshell. A one-use
        # descriptor consumed there would leave the parent without a key.
        (scripts / 'merge-pipeline.sh').write_text('''set -euo pipefail
source "$CONFIG_SCRIPT"
[ "$BUREAU_INLINE_MERGE" = 1 ] && [ -n "$BUREAU_MERGE_GATE_REPORT" ] || exit 98
first=$(bureau_test_clock)
[ -n "$first" ]
bureau_wrapped_test 2 /usr/bin/true
''')
        body = 'export -n BUREAU_TEST_WRAPPER_KEY\n' + invocation + '\nexit "$INLINE_RC"'
        result = self.shell(body, env=dict(CONFIG_SCRIPT=str(self.installed / 'bureau-config.sh'),
                                           SCRIPT_REPO=str(self.base), GATE_REPORT=str(self.file('report')),
                                           ISSUE=FIXTURE_ISSUE))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assert_envelope(0)

    def test_conflict_wrapper_setup_errors_preserve_environment_exit(self):
        conflicts = load(self.installed / 'bureau-conflicts.py', 'routing_unavailable_conflicts')
        transaction = conflicts.Transaction(self.repo, self.configured, self.pinned, self.repo / '.bureau.json')
        with patch.object(transaction.test_route, 'stream', side_effect=OSError('output unavailable')):
            with self.assertRaises(conflicts.ProviderStop) as stop:
                transaction.run(['/usr/bin/true'], routed=True)
        self.assertEqual(24, stop.exception.code)
        config = copy.deepcopy(self.configured)
        config['repo']['untrusted_env'] = 'invalid'
        pinned = self.pin(config)
        env = {k: v for k, v in os.environ.items() if not k.startswith('BUREAU_TEST_WRAPPER_')}
        result = subprocess.run([sys.executable, '-I', '-B', str(self.installed / 'bureau-conflicts.py'),
                                 '--repo', str(self.repo), '--config', str(self.repo / '.bureau.json'),
                                 '--base', pinned], env=env, capture_output=True, text=True, timeout=5)
        self.assertEqual(24, result.returncode, result.stderr)
        self.assertIn('test wrapper policy unavailable', result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertFalse(self.events.exists())

    def test_wrapper_stop_skips_observational_gate_evidence(self):
        # Refusal before start has no project gate result to record.
        self.wrapper.write_text('raise SystemExit(1)\n')
        log = self.file('refusal.log')
        result = self.shell('bureau_record_gate() { echo recorded; };\n'
                            'rc=0; bureau_run_gate "$LOG" "$CMD" qa.test || rc=$?\n'
                            'bureau_wrapper_stopped; [ "$rc" = 24 ]; echo stopped',
                            env=dict(LOG=str(log), CMD=self.command))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertNotIn('recorded', result.stdout)
        self.assertIn('stopped', result.stdout)

    def test_dependency_restore_and_scanner_stay_unrouted(self):
        # A real linked worktree reaches the offline install branch. Only the
        # package-manager executable is fake; the restore and scanner launch run.
        checkout = self.base / 'dependency-worktree'
        self.git('worktree', 'add', '-q', '-b', 'dependencies', str(checkout), self.pinned)
        (checkout / 'package.json').write_text('{"dependencies":{"fixture":"1"}}')
        (checkout / 'pnpm-lock.yaml').write_text('lockfileVersion: 9\n')
        binary = self.base / 'bin'; binary.mkdir()
        manager = binary / 'pnpm'
        manager.write_text('#!/bin/sh\nmkdir -p node_modules\necho restored\n'); manager.chmod(0o700)
        deps = load(self.installed / 'bureau-worktree-deps.py', 'routing_deps')
        with patch.dict(os.environ, PATH=str(binary) + os.pathsep + os.environ['PATH']):
            self.assertEqual(0, deps.restore(checkout))
        self.assertTrue((checkout / 'node_modules').is_dir())
        scanner = load(self.installed / 'bureau-semgrep.py', 'routing_scanner')
        root = self.file('scanner'); root.mkdir()
        def scanner_argv(_venv, _cache, *_args):
            # Exercise run_side's actual subprocess boundary without provisioning
            # a scanner runtime or accessing the network.
            output = _args[_args.index('--output') + 1]
            code = ('from pathlib import Path; Path(' + repr(output) + ').write_text('
                    + repr(json.dumps(dict(results=[], errors=[], paths=dict(scanned=['input.py'])))) + ')')
            return [sys.executable, '-I', '-B', '-c', code]
        with patch.object(scanner.scan, 'python_argv', side_effect=scanner_argv):
            result = scanner.run_side(None, [], root, dict(os.environ), 'head', checkout, ['input.py'], [])
        self.assertEqual(0, result['exit_code'])
        self.assertEqual(['input.py'], result['json']['paths']['scanned'])
        self.assertFalse(self.events.exists(), 'non-test launch reached the test prefix')

    def test_stage_cleanup_and_bounded_launch_sweep_preserve_holds(self):
        self.p.outside_gate(self.options(), self.repo, self.command, self.file('clean.log'))
        launch = next(self.route.root.glob('test-wrapper-*'))
        os.utime(launch, (0, 0))
        record_path = launch / 'coordinator.json'
        record = json.loads(record_path.read_text()); record['pid'] = 2147483647
        record_path.write_text(json.dumps(record))
        hold = self.route.root / 'process-holds/retained.json'
        hold.write_text('{}'); record['hold'] = str(hold); record_path.write_text(json.dumps(record))
        self.w.sweep_launches(self.route.root)
        self.assertTrue(launch.exists())
        self.w.cleanup_context(self.route.context, self.repo)
        self.assertTrue(self.route.context.exists())
        hold.unlink()
        os.utime(launch, (0, 0))
        self.w.sweep_launches(self.route.root)
        self.assertFalse(launch.exists())
        self.w.cleanup_context(self.route.context, self.repo)
        self.assertFalse(self.route.context.parent.exists())

    def test_owned_shell_context_is_removed_on_exit(self):
        env = {self.w.CONTEXT_ENV:'', self.w.DIGEST_ENV:'', self.w.KEY_ENV:'', self.w.STOP_ENV:''}
        result = self.shell('bureau_test_wrapper_init; echo "$BUREAU_TEST_WRAPPER_CONTEXT"', env=env)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse(Path(result.stdout.strip()).parent.exists())

    def test_conflict_trusted_shell_handoff_uses_a_consumed_key_pipe(self):
        conflicts = load(self.installed / 'bureau-conflicts.py', 'routing_pipe_conflicts')
        transaction = conflicts.Transaction(self.repo, self.configured, self.pinned, self.repo / '.bureau.json')
        transaction.test_route = self.route
        command = ['/bin/bash', '--noprofile', '--norc', '-e', '-c',
                   'source "$1"; bureau_test_clock; bureau_wrapped_test 1 /usr/bin/true',
                   'trusted-shell', str(self.installed / 'bureau-config.sh')]
        with patch.dict(os.environ):
            os.environ.pop(self.w.KEY_ENV, None)
            output = transaction.run(command, trusted=True)
        self.assertTrue(output.strip().isdigit(), output)
        self.assert_envelope(0)

    def test_owned_python_context_is_removed_on_exit(self):
        script = ('import importlib.util,sys\nfrom pathlib import Path\n'
                  's=importlib.util.spec_from_file_location("owned_wrapper",sys.argv[1]); '
                  'w=importlib.util.module_from_spec(s); sys.modules[s.name]=w; s.loader.exec_module(w)\n'
                  'print(w.routing(Path(sys.argv[2]),inherit=False).context)\n')
        result = subprocess.run([sys.executable, '-I', '-B', '-c', script,
                                 str(self.installed / 'bureau-test-wrapper.py'), str(self.repo)],
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse(Path(result.stdout.strip()).parent.exists())

    def test_post_hook_wrapper_stops_use_the_existing_halt_and_preserve_code(self):
        source = self.source('implement-pipeline.sh')
        hooks = source[source.index('POST_IMPLEMENT_FAILED=0'):source.index('\nopen_or_update_pr_draft()')]
        final_exit = source[source.rindex('if [ "$POST_IMPLEMENT_FAILED" = 1 ]; then'):]
        push_start = source.index('if [ "$COMMITS_TOTAL" -gt 0 ] || [ "$AHEAD_OF_ORIGIN" -gt 0 ]; then')
        push_end = source.index('\n# The shell gate after a Codex turn, part 2', push_start)
        push_path = source[push_start:push_end]
        for stop in (False, True):
            for code in ((24, 124, 130) if stop else (24, 25, 124, 130)):
                with self.subTest(wrapper_stop=stop, code=code):
                    config = copy.deepcopy(self.configured)
                    config['repo']['post_implement_command'] = 'exit ' + str(code)
                    (self.repo / '.bureau.json').write_text(json.dumps(config))
                    self.wrapper.write_text('raise SystemExit(1)\n' if stop else PREFIX)
                    # A refusal is 24. Other wrapper stops are injected at the
                    # typed executor boundary, while the real runner writes the marker.
                    path = self.installed / 'bureau-test-wrapper.py'
                    original = path.read_text()
                    if stop:
                        anchor = '        try: load_context(self.context, repo, self.context_digest, self.clock_key)'
                        kind = {24:'refused', 124:'timeout', 130:'cancelled'}[code]
                        path.write_text(original.replace(anchor,
                            '        return Result(' + str(code) + ', ' + repr(kind) + ', "injected-stop", "QUEUED", "fixture")\n' + anchor))
                    try:
                        result = self.shell('_implement_process_checkpoint() { :; };\n' + hooks +
                            '\nrun_post_implement_command\n[ "$POST_IMPLEMENT_FAILED" = 1 ]\n' +
                            'push_branch_loud() { echo preserved-run-commits; }; push_confirmed() { :; };\n' + push_path + '\n' + final_exit,
                            env=dict(STATUS='COMPLETE', COMMITS_TOTAL='1', TOTAL_TIMEOUT='3', ISSUE='fixture',
                                     BRANCH='fixture', AHEAD_OF_ORIGIN='1', AHEAD_READ='1', THIS_TIMEOUT='3'))
                    finally: path.write_text(original)
                    self.assertIn('preserved-run-commits', result.stdout, result.stderr)
                    self.assertEqual(['begin', 'end'], (self.base / 'boundary-events').read_text().splitlines()[-2:])
                    self.assertEqual(code if stop else 14, result.returncode, result.stderr)

    def test_post_hook_uncertain_cleanup_retains_hold_before_publication(self):
        source = self.source('implement-pipeline.sh')
        hooks = source[source.index('POST_IMPLEMENT_FAILED=0'):source.index('\nopen_or_update_pr_draft()')]
        checkpoint = source[source.index('_implement_process_checkpoint() {'):source.index('\n# refresh_review_context:')]
        config = copy.deepcopy(self.configured); config['repo']['post_implement_command'] = 'echo hook'
        (self.repo / '.bureau.json').write_text(json.dumps(config))
        path = self.installed / 'bureau-test-wrapper.py'
        original = path.read_text()
        anchor = '        try: load_context(self.context, repo, self.context_digest, self.clock_key)'
        path.write_text(original.replace(anchor,
            '        return Result(25, "cleanup-uncertain", "injected-uncertainty", "FINISHED", "fixture")\n' + anchor))
        try:
            result = self.shell('bureau_outcome_signal() { :; };\n' + checkpoint + '\n' + hooks +
                                '\nrun_post_implement_command\necho publication-was-reached',
                                env=dict(STATUS='COMPLETE', COMMITS_TOTAL='1', TOTAL_TIMEOUT='3',
                                         ISSUE='fixture', BRANCH='fixture'))
        finally: path.write_text(original)
        self.assertEqual(25, result.returncode, result.stderr)
        self.assertNotIn('publication-was-reached', result.stdout)
        self.assertTrue(list((self.route.root / 'process-holds').glob('*.json')))


if __name__ == '__main__': unittest.main()
