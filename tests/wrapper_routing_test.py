"""Local launch integration, disabled controls and queue-aware coordinator clocks.

Each shell slice is read from the installed runtime, so removing routing there
changes the observed child argv. No service, provider or network is contacted.
"""
import copy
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
import unittest
from unittest.mock import Mock, patch

from mutation_checks import caught_mutation
import test_wrapper_test as primitive

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(os.environ.get('BUREAU_ROUTING_SCRIPTS', ROOT / 'templates/scripts'))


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
    out.write(json.dumps(dict(argv=sys.argv, cwd=os.getcwd(), env=dict(os.environ))) + '\n')
time.sleep(queue)
raise SystemExit(subprocess.call(argv, close_fds=True))
'''
TARGET = r'''
import json, os, sys
print(json.dumps(dict(argv=sys.argv[1:], cwd=os.getcwd(), env=dict(os.environ), pgid=os.getpgrp())))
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
                          BUREAU_TEST_WRAPPER_CONTEXT=str(self.route.context),
                          BUREAU_CURRENT_ISSUE='fixture', BUREAU_DRY_RUN='0')
        self.counter = 0

    def file(self, name):
        self.counter += 1
        return self.base / (str(self.counter) + '-' + name)

    def records(self):
        return [json.loads(line) for line in self.events.read_text().splitlines()] if self.events.exists() else []

    def source(self, name):
        return (self.installed / name).read_text()

    def shell(self, body, *, env=None, args=()):
        bootstrap = ('set -euo pipefail\nsource ' + shlex.quote(str(self.installed / 'bureau-config.sh')) + '\n')
        return subprocess.run(['/bin/bash', '--noprofile', '--norc', '-c', bootstrap + body, 'routing-fixture', *args],
                              cwd=self.repo, env={**os.environ, **(env or {})}, capture_output=True, text=True, timeout=20)

    def assert_envelope(self, before, expected=1):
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
            self.assertNotIn('BUREAU_TEST_WRAPPER_CONTEXT', record['env'])
            request = json.loads((envelope.parent / 'request.json').read_text())
            self.assertEqual(request['policy_digest'], self.route.policy.identity)
            self.assertTrue((envelope.parent / 'start.json').is_file())
            self.assertTrue((envelope.parent / 'end.json').is_file())
        return records

    def options(self, timeout=3):
        return dict(timeout=timeout, untrusted_env='default', _test_routing=self.route)

    def ticket(self, command_id='qa.test', *, final=False, configured=None, command=None):
        t = load(self.installed / 'bureau-ticket.py', 'routing_ticket_' + str(self.counter))
        ledger = t.Ledger(self.repo / '.git/bureau', 'fixture', configured or self.configured)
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
                from qa_retry_test import FAILED, PASSED
                marker = self.file('assertion-once')
                runner = self.file('assertion.py')
                runner.write_text('from pathlib import Path\nimport sys\np=Path(' + repr(str(marker)) + ')\n'
                                  'first=not p.exists()\np.touch()\nprint(' + repr(FAILED) + ' if first else ' + repr(PASSED) + ')\nsys.exit(int(first))\n')
                command = shlex.join([sys.executable, '-I', '-B', str(runner)])
                config = copy.deepcopy(self.configured); config['repo']['test_command'] = command
                return self.ticket(final=True, configured=config, command=command)
            return self.ticket(final=True)
        if kind == 'review.build': return self.ticket('review.build')
        if kind == 'review.build-fallback':
            config = copy.deepcopy(self.configured); config['repo'].pop('test_command')
            directory = self.repo / 'scripts'; directory.mkdir(exist_ok=True)
            (directory / 'bureau-test.sh').write_text(self.command + '\n')
            return self.ticket('review.build', configured=config, command='bash scripts/bureau-test.sh')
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
            runner = source.split("_POST_IMPLEMENT_RUNNER='\n", 1)[1].split("\n'\n#", 1)[0]
            pg = self.p.pg
            hold = pg.ProcessHold(self.repo / '.git/bureau', 'post_implement', self.repo)
            hold.close()
            status = self.file('hook.status')
            # This is the same filtered runner argv as run_post_implement_command.
            env = self.p.untrusted_env(os.environ, 'default')
            result = subprocess.run([sys.executable, '-I', '-B', '-c', runner, '3', self.command, str(status),
                                     str(self.installed), str(hold.path), os.environ.get('BUREAU_TEST_WRAPPER_CONTEXT', '')],
                                    cwd=self.repo, env=env, capture_output=True, text=True, timeout=20)
            self.assertEqual(0, result.returncode, result.stderr)
            return result.stdout
        if kind.startswith('conflict.'):
            c = load(self.installed / 'bureau-conflicts.py', 'routing_conflict_' + str(self.counter))
            transaction = c.Transaction(self.repo, self.configured, self.pinned, self.repo / '.bureau.json')
            transaction.test_route = self.route if os.environ.get('BUREAU_TEST_WRAPPER_CONTEXT') else None
            transaction.checkpoint = Mock()
            transaction.identity = Mock(return_value='same')
            transaction.git = Mock(return_value=Mock(stdout=b''))
            if kind.endswith('validation'):
                transaction.validate(self.command, self.base)
            else:
                original_run = transaction.run
                # Dependency installation is intentionally outside routing and not part of this fixture.
                transaction.run = lambda command, **kw: original_run(command, **kw) if kw.get('routed') else None
                transaction.regenerate([dict(command=[sys.executable, '-I', '-B', str(self.target)], globs=['generated.txt'])], set())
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

    def test_each_launch_prefix_envelope_and_disabled_control(self):
        for kind in self.w.LAUNCH_KINDS:
            with self.subTest(kind=kind):
                # Isolate each site's files and changed-test commits.
                case = RoutingTests('runTest'); case.setUp()
                try:
                    before = len(case.records())
                    case.run_kind(kind)
                    expected = 2 if kind in ('qa.whole-suite-retry', 'qa.assertion-rerun') or kind.startswith('changed-tests.') else 1
                    records = case.assert_envelope(before, expected)
                    if kind.startswith('changed-tests.'):
                        self.assertEqual({'head','base'}, {Path(row['cwd']).name for row in records})
                    # Actual disabled policy, both absent and explicitly empty; no envelope or new coordination.
                    for empty in (False, True):
                        case.events.unlink(missing_ok=True)
                        os.environ.pop('BUREAU_TEST_WRAPPER_CONTEXT', None)
                        config = copy.deepcopy(case.configured)
                        if empty: config['repo']['test_wrapper'] = []
                        else: config['repo'].pop('test_wrapper')
                        case.configured = config
                        (case.repo / '.bureau.json').write_text(json.dumps(config))
                        case.git('add', '.bureau.json'); case.git('commit', '-qm', 'test: disable wrapper')
                        case.pinned = case.git('rev-parse', 'HEAD')
                        case.git('update-ref', 'refs/remotes/origin/main', case.pinned)
                        case.route = None
                        # Changed-test fixture needs a new path change on the disabled base too.
                        if kind.startswith('changed-tests.'): (case.repo / 'test_changed.py').unlink(missing_ok=True)
                        existing = set((case.repo / '.git/bureau').glob('wrapper-*')) | set((case.repo / '.git/bureau').glob('test-wrapper-*'))
                        output = case.run_kind(kind)
                        self.assertFalse(case.events.exists(), 'disabled launch invoked a prefix')
                        self.assertEqual(existing, set((case.repo / '.git/bureau').glob('wrapper-*')) | set((case.repo / '.git/bureau').glob('test-wrapper-*')))
                        if output and kind != 'qa.assertion-rerun':
                            targets = [json.loads(line) for line in output.splitlines() if line.startswith('{')]
                            self.assertTrue(targets, 'canonical target output missing')
                            self.assertEqual(['', 'literal argument'], targets[-1]['argv'])
                            self.assertEqual(str(case.repo), targets[-1]['cwd'])
                            if kind in ('app.test', 'implement.completion-test', 'upstream.build', 'upstream.test'):
                                self.assertEqual(os.getpgrp(), targets[-1]['pgid'])
                finally: case.doCleanups()

    def test_routing_removed_negative_controls(self):
        # A green behavioral baseline precedes each removed dispatch. The existing
        # mutation mechanism must catch the explicit missing-prefix assertion.
        for kind in self.w.LAUNCH_KINDS:
            with self.subTest(kind=kind):
                case = RoutingTests('runTest'); case.setUp()
                try:
                    case.run_kind(kind)
                    case.assert_envelope(0, 2 if kind in ('qa.whole-suite-retry','qa.assertion-rerun') or kind.startswith('changed-tests.') else 1)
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
                            '  bureau_untrusted_env python3 -I -B "$_BUREAU_SCRIPTS_DIR/bureau-test-wrapper.py" "${args[@]}" -- "$@"',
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
                            case.assert_envelope(0)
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
        os.environ['BUREAU_TEST_WRAPPER_CONTEXT'] = str(self.route.context)
        activity = self.p.a.Activity('codex', .25, .25, clock=self.route.clock.charged, paused=self.route.clock.waiting)
        checks = []
        before = self.route.clock.charged()
        def observe(delay):
            # A separate coordinator sees live queue intervals while execute owns the launch.
            observer = self.w.load_context(self.route.context, self.repo)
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
        os.environ['BUREAU_TEST_WRAPPER_CONTEXT'] = str(self.route.context)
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
        os.environ['BUREAU_TEST_WRAPPER_CONTEXT'] = str(self.route.context)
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
        self.assertEqual(set(self.w.LAUNCH_KINDS), set(report['launches']))
        for item in report['launches'].values():
            self.assertTrue(item['active']); self.assertEqual(list(self.route.policy.argv), item['prefix'])
        for setting in ({}, {'test_wrapper': []}):
            self.config.write_text(json.dumps(dict(repo=setting)))
            report = self.w.diagnose_policy(self.repo, primary_config=self.config, operator_config=self.config)
            self.assertTrue(all(item == dict(active=False, prefix=[]) for item in report['launches'].values()))
        self.assertFalse(self.events.exists())

    def test_review_build_npm_fallback_uses_envelope(self):
        config = copy.deepcopy(self.configured); config['repo'].pop('test_command')
        (self.repo / 'package.json').write_text('{"scripts":{"build":"unused fixture"}}')
        bin_dir = self.base / 'bin'; bin_dir.mkdir()
        npm = bin_dir / 'npm'; npm.write_text('#!/bin/sh\n' + self.command + '\n'); npm.chmod(0o700)
        with patch.dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ['PATH']):
            self.ticket('review.build', configured=config, command='npm run build')
        rows = self.assert_envelope(0)
        self.assertEqual('npm run build', rows[0]['argv'][-1])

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
        self.assertEqual(route.policy.argv, self.w.load_context(route.context, self.repo).policy.argv)
        self.assertFalse(self.events.exists())

    def test_disabled_outside_executor_preserves_native_spawn_contract(self):
        # Compare exactly the legacy native spawn, filtering, timeout and log destination.
        options = dict(timeout=7, untrusted_env='default', _test_routing=None)
        child = Mock(pid=123456, returncode=0)
        child.wait.return_value = 0
        log = self.file('legacy.log')
        with patch.object(self.p.subprocess, 'Popen', return_value=child) as spawn, \
             patch.object(self.p.pg, 'ProcessHold') as hold, patch.object(self.p, 'signal_group'), \
             patch.object(self.p.pg, 'assert_groups_stopped'):
            self.assertEqual((0, None), self.p.outside_gate(options, self.repo, self.command, log))
            args, kwargs = spawn.call_args
            self.assertEqual((['/bin/bash','--noprofile','--norc','-o','pipefail','-c',self.command],), args)
            self.assertEqual(self.repo, kwargs['cwd']); self.assertTrue(kwargs['start_new_session'])
            self.assertEqual(subprocess.DEVNULL, kwargs['stdin']); self.assertEqual(subprocess.STDOUT, kwargs['stderr'])
            self.assertEqual(self.p.untrusted_env(os.environ, 'default'), kwargs['env'])
            self.assertEqual(str(log), kwargs['stdout'].name)
            self.assertEqual(dict(timeout=7), child.wait.call_args_list[0].kwargs)


if __name__ == '__main__': unittest.main()
