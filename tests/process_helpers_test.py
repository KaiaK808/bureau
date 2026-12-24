"""Real live, stopped, zombie and vanished fixtures, plus platform stat parsing."""
import errno
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import review_adr_negative_control as adr_control
import review_convergence_negative_controls as convergence_controls
from process_helpers import (PIPELINE_TIMEOUT_SECONDS, communicate_until, product_environment,
                             process_group_running, process_running, run_pipeline, running_processes,
                             scaled_seconds, wait_for_processes_exit, wait_limit_text, wait_scale)


class DeadlineWaits(unittest.TestCase):
    def test_wait_scale_defaults_to_one_and_multiplies_seconds(self):
        with patch.dict(os.environ):
            os.environ.pop('BUREAU_TEST_WAIT_SCALE', None)
            self.assertEqual(wait_scale(), 1.0)
            self.assertEqual(scaled_seconds(60), 60)
            os.environ['BUREAU_TEST_WAIT_SCALE'] = '2.5'
            self.assertEqual(wait_scale(), 2.5)
            self.assertEqual(scaled_seconds(60), 150)

    def test_invalid_wait_scale_names_variable_and_value(self):
        for raw in ('', '0', '0.5', '-1', 'nan', 'inf', 'x', '3.5', '9', '1e308'):
            with self.subTest(raw=raw), patch.dict(os.environ, BUREAU_TEST_WAIT_SCALE=raw):
                with self.assertRaises(ValueError) as caught:
                    wait_scale()
                self.assertEqual(str(caught.exception),
                                 f'BUREAU_TEST_WAIT_SCALE must be a finite number from 1 to 3 inclusive, got {raw!r}')

    def test_wait_limit_text(self):
        with patch.dict(os.environ, BUREAU_TEST_WAIT_SCALE='3'):
            self.assertEqual(wait_limit_text('probe', 60), 'probe: limit 180s (60s x wait scale 3)')

    def test_pipeline_supervision_keeps_filtered_environment(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, BUREAU_TEST_WAIT_SCALE='3'):
            result = run_pipeline(['bash', '-c', 'echo "${BUREAU_TEST_WAIT_SCALE-unset}"'],
                                  root=root, cwd=root, env=product_environment())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), 'unset')
            self.assertEqual(wait_scale(), 3)

    def test_product_environment_removes_only_wait_scale(self):
        expected = dict(PATH=os.environ['PATH'], LANG='C', TEST_SENTINEL='retained')
        with patch.dict(os.environ, expected, clear=True, BUREAU_TEST_WAIT_SCALE='3'):
            self.assertEqual(product_environment(), expected)
            self.assertEqual(wait_scale(), 3)

    def test_pipeline_overlays_filtered_parent(self):
        parent = dict(PATH=os.environ['PATH'], LANG='C', TEST_SENTINEL='parent',
                      BUREAU_ACTIVE_ENTRY='entry', BUREAU_RUN_ID='run',
                      BUREAU_CURRENT_ISSUE='issue', BUREAU_CALLER_STOP='0')
        probe = 'import json, os, sys; print(json.dumps({k: os.environ[k] for k in sys.argv[1:] if k in os.environ}))'
        command = [sys.executable, '-c', probe, *parent, 'BUREAU_TEST_WAIT_SCALE']
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, parent, BUREAU_TEST_WAIT_SCALE='3'):
            for env in ({}, {'TEST_SENTINEL': 'child', 'BUREAU_TEST_WAIT_SCALE': '1.5'}):
                with self.subTest(env=env):
                    result = run_pipeline(command, root=root, cwd=root, env=env)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout), {**parent, **env})
                    self.assertEqual(wait_scale(), 3)

    def test_scaled_wait_call_sites(self):
        tests = Path(__file__).resolve().parent
        dispatcher = (tests / 'dispatcher_test.py').read_text()
        supervisor = dispatcher.split('def inherited_lane_supervisor(', 1)[1].split('def test_', 1)[0]
        self.assertRegex(supervisor, r"self\.wait_for\([^\n]*'TST-2'[^\n]*timeout=120,\s*label='TST-2 lane start after TST-1 release'\)")
        adr = (tests / 'review_adr_test.py').read_text()
        review = adr.split('def review(', 1)[1].split('\n    def ', 1)[0]
        self.assertIn('timeout=scaled_seconds(60)', review)

    def test_convergence_control_reports_scaled_limit(self):
        for scale, limit in ((None, 60), ('1.5', 90), ('3', 180)):
            with self.subTest(scale=scale), patch.dict(os.environ):
                os.environ.pop('BUREAU_TEST_WAIT_SCALE', None)
                if scale is not None:
                    os.environ['BUREAU_TEST_WAIT_SCALE'] = scale
                with patch.object(convergence_controls, 'mutation_caught', side_effect=AssertionError('expired')) as run, \
                        self.assertRaises(SystemExit) as caught:
                    convergence_controls.run_control('probe', 'test', 'CONFIG', Path('config.sh'), 'original', 'expected')
                self.assertEqual(run.call_args.kwargs['timeout'], limit)
                self.assertEqual(str(caught.exception),
                                 f'CONTROL ERROR: probe: negative control probe: limit {limit}s (60s x wait scale {scale or 1})\nexpired')

    def test_adr_control_reports_scaled_limit(self):
        for scale, limit in (('1', 90), ('1.5', 135), ('3', 270)):
            error = subprocess.TimeoutExpired('review', limit)
            with self.subTest(scale=scale), patch.dict(os.environ, BUREAU_TEST_WAIT_SCALE=scale):
                with patch.object(subprocess, 'run', side_effect=error) as run, self.assertRaises(SystemExit) as caught:
                    adr_control.run_control('probe', 'test', Path('scripts'))
                self.assertEqual(run.call_args.kwargs['timeout'], limit)
                self.assertEqual(run.call_args.kwargs['env']['BUREAU_TEST_WAIT_SCALE'], scale)
                self.assertEqual(str(caught.exception),
                                 f'CONTROL ERROR: probe: negative control probe: limit {limit}s (90s x wait scale {scale})\n{error}')

    def test_pipeline_can_finish_after_old_command_bound_without_losing_output(self):
        child = Mock()
        def communicate(timeout):
            if timeout < 46:
                raise subprocess.TimeoutExpired('fixture', timeout, output='partial')
            return 'complete', 'diagnostic'
        child.communicate.side_effect = communicate
        with patch('process_helpers.time.monotonic', return_value=10):
            self.assertEqual(('complete', 'diagnostic'),
                             communicate_until(child, 10 + PIPELINE_TIMEOUT_SECONDS))

    def test_launch_time_consumes_budget_and_hung_command_still_times_out(self):
        child = Mock()
        child.communicate.side_effect = subprocess.TimeoutExpired('fixture', 1, output='partial')
        with patch('process_helpers.time.monotonic', return_value=19), \
                self.assertRaises(subprocess.TimeoutExpired) as caught:
            communicate_until(child, 20)
        child.communicate.assert_called_once_with(timeout=1)
        self.assertEqual('partial', caught.exception.output)

    def test_transient_transport_teardown_is_allowed(self):
        now = [0]
        def sleep(seconds): now[0] += seconds
        with patch('process_helpers.time.monotonic', side_effect=lambda: now[0]), \
                patch('process_helpers.time.sleep', side_effect=sleep), \
                patch('process_helpers.running_processes', side_effect=lambda pids: set(pids) if now[0] < .1 else set()):
            self.assertEqual(set(), wait_for_processes_exit({41, 42}, .2))

    def test_persistent_survivor_fails_with_one_budget_for_all_transports(self):
        now = [0]
        def sleep(seconds): now[0] += seconds
        with patch('process_helpers.time.monotonic', side_effect=lambda: now[0]), \
                patch('process_helpers.time.sleep', side_effect=sleep), \
                patch('process_helpers.running_processes', side_effect=lambda pids: set(pids) & {42}):
            self.assertEqual({42}, wait_for_processes_exit({41, 42}, .2))
        self.assertLessEqual(now[0], .2)

    def test_unreadable_transport_is_never_treated_as_exited(self):
        # A fixed clock: a paused runner must not reach the deadline before the probe.
        with patch('process_helpers.time.monotonic', return_value=0), \
                patch('process_helpers.running_processes', side_effect=PermissionError), \
                self.assertRaises(PermissionError):
            wait_for_processes_exit({42}, 1)

    def test_probe_cost_consumes_the_shared_deadline(self):
        now = [0]
        def probe(pids):
            now[0] += .1
            return set(pids)
        with patch('process_helpers.time.monotonic', side_effect=lambda: now[0]), \
                patch('process_helpers.running_processes', side_effect=probe):
            self.assertEqual(set(range(10)), wait_for_processes_exit(range(10), .2))
        self.assertLessEqual(now[0], .2)


class ProcessHelpers(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='bureau-process-helper-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def fork_fixture(self):
        # EOF on ready proves the child has exited. Its parent deliberately
        # does not wait until cleanup, so the PID deterministically stays Z.
        ready, ready_writer = os.pipe()
        finish_reader, finish = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.close(ready); os.close(finish)
            os.chdir(self.root)
            os.setsid()
            os.write(ready_writer, b'r')
            os.read(finish_reader, 1)
            os._exit(0)
        os.close(ready_writer); os.close(finish_reader)
        self.addCleanup(os.close, ready)
        self.addCleanup(os.close, finish)
        self.addCleanup(self.reap, pid)
        self.assertEqual(b'r', os.read(ready, 1))
        return pid, ready, finish

    @staticmethod
    def reap(pid):
        try: os.kill(pid, signal.SIGKILL)
        except ProcessLookupError: pass
        os.waitpid(pid, 0)

    def test_running_and_stopped_processes_are_running(self):
        pid, ready, finish = self.fork_fixture()
        self.assertTrue(process_running(pid))
        self.assertTrue(process_group_running(pid))
        os.kill(pid, signal.SIGSTOP)
        os.waitpid(pid, os.WUNTRACED)
        self.assertTrue(process_running(pid), 'a stopped writer is still running')
        self.assertTrue(process_group_running(pid))

    def test_zombie_is_gone_before_parent_waits(self):
        pid, ready, finish = self.fork_fixture()
        os.write(finish, b'x')
        self.assertEqual(b'', os.read(ready, 1))
        # The kernel may close the pipe just before marking the task Z. Observe
        # the state without reaping, then make exactly one liveness assertion.
        deadline = time.monotonic() + 3
        while True:
            if sys.platform.startswith('linux'):
                state = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[0]
            else:
                state = subprocess.check_output(['ps', '-o', 'stat=', '-p', str(pid)], text=True).strip()
            if state.startswith('Z'): break
            self.assertLess(time.monotonic(), deadline, 'fixture did not become a zombie')
            time.sleep(.01)
        os.kill(pid, 0)  # The old survivor rule sees this unreaped PID as alive.
        self.assertFalse(process_running(pid), 'zombie counted as a running writer')
        self.assertFalse(process_group_running(pid), 'zombie-only group counted as running')

    def test_vanished_pid_is_gone(self):
        pid = os.fork()
        if pid == 0: os._exit(0)
        os.waitpid(pid, 0)
        self.assertFalse(process_running(pid))

    def test_linux_parses_state_after_last_parenthesis(self):
        for state in ('Z', 'S', 'R', 'T', 'D'):
            with self.subTest(state=state), patch('process_helpers.sys.platform', 'linux'), \
                    patch('process_helpers.Path.read_text', return_value=f'42 (a ) (worker)) {state} 1 2 3'):
                self.assertEqual(state != 'Z', process_running(42))
        with patch('process_helpers.sys.platform', 'linux'), \
                patch('process_helpers.Path.read_text', side_effect=FileNotFoundError):
            self.assertFalse(process_running(42))

    def test_linux_group_scan_skips_unreadable_foreign_entry(self):
        group = 42
        foreign, member = self.root/'proc'/'41', self.root/'proc'/'42'

        def read_stat(path, *args, **kwargs):
            if path.parent.name == foreign.name:
                raise PermissionError('foreign stat is hidden')
            return f'42 (sleep) {state} 1 {group} 0'

        for state in ('S', 'Z'):
            with self.subTest(state=state), patch('process_helpers.sys.platform', 'linux'), \
                    patch('process_helpers.os.killpg', return_value=None) as exists, \
                    patch('process_helpers.os.getpgid', return_value=99), \
                    patch('process_helpers.Path.iterdir', return_value=iter([foreign, member])), \
                    patch('process_helpers.Path.read_text', autospec=True, side_effect=read_stat):
                self.assertEqual(state != 'Z', process_group_running(group))
                exists.assert_called_once_with(group, 0)

    def test_group_scan_after_eperm(self):
        group = 42
        for platform in ('darwin', 'linux'):
            for state in ('Z', 'S'):
                with self.subTest(platform=platform, state=state), \
                        patch('process_helpers.sys.platform', platform), \
                        patch('process_helpers.os.killpg', side_effect=PermissionError(errno.EPERM, 'not permitted')) as exists, \
                        patch('process_helpers.Path.iterdir', return_value=iter([self.root/'42'])), \
                        patch('process_helpers.Path.read_text', return_value=f'42 (sleep) {state} 1 {group} 0'), \
                        patch('process_helpers.subprocess.run', return_value=Mock(stdout=f'42 {group} {state}\n')):
                    self.assertEqual(state != 'Z', process_group_running(group))
                    exists.assert_called_once_with(group, 0)

    def test_group_scan_failure_is_running(self):
        failures = (
            ('linux', PermissionError(errno.EACCES, 'proc is hidden')),
            ('darwin', PermissionError(errno.EACCES, 'ps is unavailable')),
            ('darwin', subprocess.CalledProcessError(1, ['ps'])),
            ('darwin', subprocess.TimeoutExpired(['ps'], 1)),
        )
        for platform, failure in failures:
            for probe_error in (None, PermissionError(errno.EPERM, 'not permitted')):
                with self.subTest(platform=platform, failure=type(failure).__name__, probe_error=probe_error), \
                        patch('process_helpers.sys.platform', platform), \
                        patch('process_helpers.os.killpg', side_effect=probe_error), \
                        patch('process_helpers.Path.iterdir', side_effect=failure), \
                        patch('process_helpers.subprocess.run', side_effect=failure):
                    self.assertTrue(process_group_running(42))

    def test_group_probe_other_errors_keep_existing_rules(self):
        for code in (errno.ESRCH, errno.EACCES, errno.EIO):
            with self.subTest(errno=code), \
                    patch('process_helpers.os.killpg', side_effect=OSError(code, 'probe failed')), \
                    patch('process_helpers.Path.iterdir') as proc, \
                    patch('process_helpers.subprocess.run') as ps:
                self.assertEqual(code != errno.ESRCH, process_group_running(42))
                proc.assert_not_called()
                ps.assert_not_called()

    def test_group_without_visible_members_is_running(self):
        for platform in ('darwin', 'linux'):
            with self.subTest(platform=platform), patch('process_helpers.sys.platform', platform), \
                    patch('process_helpers.os.killpg', side_effect=PermissionError(errno.EPERM, 'not permitted')), \
                    patch('process_helpers.Path.iterdir', return_value=iter([])), \
                    patch('process_helpers.subprocess.run', return_value=Mock(stdout='')):
                self.assertTrue(process_group_running(42))

    def test_ps_group_scan_skips_foreign_unreadable_state(self):
        for state in ('S', 'Z'):
            with self.subTest(state=state), patch('process_helpers.sys.platform', 'darwin'), \
                    patch('process_helpers.os.killpg', side_effect=PermissionError(errno.EPERM, 'not permitted')), \
                    patch('process_helpers.subprocess.run', return_value=Mock(stdout=f'41 99\n42 42 {state}\n')) as ps:
                self.assertEqual(state != 'Z', process_group_running(42))
                self.assertEqual(['ps', '-axo', 'pid=,pgid=,stat='], ps.call_args.args[0])

    def test_ps_group_unknown_membership_or_state_is_running(self):
        for row in ('41 ? Z', '42 42', '42 42 ?'):
            with self.subTest(row=row), patch('process_helpers.sys.platform', 'darwin'), \
                    patch('process_helpers.os.killpg', side_effect=PermissionError(errno.EPERM, 'not permitted')), \
                    patch('process_helpers.subprocess.run', return_value=Mock(stdout=f'43 42 Z\n{row}\n')):
                self.assertTrue(process_group_running(42))

    def test_ps_states_and_raced_exit(self):
        for state in ('Z', 'Z+', 'S', 'R+', 'T', 'D'):
            with self.subTest(state=state), patch('process_helpers.sys.platform', 'darwin'), \
                    patch('process_helpers.subprocess.run', return_value=Mock(returncode=0, stdout='42 '+state)) as ps:
                self.assertEqual(bool(state) and not state.startswith('Z'), process_running(42))
                self.assertEqual(['ps', '-o', 'pid=,stat=', '-p', '42'], ps.call_args.args[0])
        for code in (0, 1):
            with self.subTest(code=code), patch('process_helpers.sys.platform', 'freebsd'), \
                    patch('process_helpers.subprocess.run', return_value=Mock(returncode=code, stdout='', stderr='gone')), \
                    patch('process_helpers.os.kill', side_effect=ProcessLookupError):
                self.assertFalse(process_running(42))
        with patch('process_helpers.sys.platform', 'darwin'), \
                patch('process_helpers.subprocess.run', return_value=Mock(returncode=0, stdout='')), \
                patch('process_helpers.os.kill', return_value=None), self.assertRaises(RuntimeError):
            process_running(42)  # Unreadable state must not hide a live writer.


    def test_one_ps_snapshot_answers_every_pid_in_a_sweep(self):
        pids = set(range(40, 140))
        output = ''.join(f'{pid} {"Z" if pid % 2 else "S"}\n' for pid in pids)
        with patch('process_helpers.sys.platform', 'darwin'), \
                patch('process_helpers.subprocess.run', return_value=Mock(returncode=0, stdout=output)) as ps:
            self.assertEqual(set(range(40, 140, 2)), running_processes(pids))
        ps.assert_called_once()
        self.assertEqual(','.join(map(str, sorted(pids))), ps.call_args.args[0][-1])
        self.assertEqual(10, ps.call_args.kwargs['timeout'])

    def test_ps_snapshot_timeout_retries_once_and_uses_the_result(self):
        for grouped in (False, True):
            output = '41 42 Z\n42 42 S\n' if grouped else '41 Z\n42 S\n'
            snapshot = subprocess.CompletedProcess(['ps'], 0, output, '')
            with self.subTest(grouped=grouped), patch('process_helpers.sys.platform', 'darwin'), \
                    patch('process_helpers.os.killpg', return_value=None), \
                    patch('process_helpers.subprocess.run',
                          side_effect=[subprocess.TimeoutExpired('ps', 10), snapshot]) as ps:
                if grouped:
                    self.assertTrue(process_group_running(42))
                else:
                    self.assertEqual({42}, running_processes({41, 42}))
            self.assertEqual(2, ps.call_count)
            self.assertEqual(ps.call_args_list[0], ps.call_args_list[1])
            self.assertEqual(10, ps.call_args.kwargs['timeout'])

    def test_snapshot_failure_cannot_report_all_pids_exited(self):
        for error in (PermissionError('ps unavailable'), subprocess.TimeoutExpired('ps', 10)):
            with self.subTest(error=type(error).__name__), \
                    patch('process_helpers.sys.platform', 'darwin'), \
                    patch('process_helpers.subprocess.run', side_effect=error) as ps:
                with self.assertRaises(type(error)):
                    running_processes({41, 42})
            self.assertEqual(2, ps.call_count)

    def test_incomplete_snapshot_cannot_discard_a_live_pid(self):
        with patch('process_helpers.sys.platform', 'darwin'), \
                patch('process_helpers.subprocess.run', return_value=Mock(returncode=0, stdout='41 Z\n')), \
                patch('process_helpers.os.kill', return_value=None), self.assertRaises(RuntimeError):
            running_processes({41, 42})


if __name__ == '__main__': unittest.main(verbosity=2)
