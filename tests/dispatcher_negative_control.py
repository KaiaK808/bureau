#!/usr/bin/env python3
"""Exercise the dispatcher semaphore and batch lock against synchronized workers."""
from contextlib import contextmanager
import os
from pathlib import Path
import time
import unittest
from unittest.mock import patch
from dispatcher_test import DispatcherFixture
from mutation_checks import baseline_fixture, caught_mutation
from process_helpers import scaled_seconds, wait_scale
import run_test_files as runner


FILE_START = time.monotonic()
# Reserve the batch probe, graceful dispatcher shutdown, group escalation and PID audit.
CLEANUP_SECONDS = 90


def startup_timeout(elapsed):
    # The runner exports the override and scale, but computes its default per file.
    weights = runner.read_weights(Path(__file__).with_name('shard-weights.tsv'))
    expected = runner.expected_seconds('test_dispatcher_negative_control.sh', weights, runner.runner_os())
    deadline = runner.timeout_override() or max(runner.DEADLINE_FLOOR_SECONDS, runner.DEADLINE_FACTOR * expected)
    # wait_for applies the scale to labelled waits. All starts share the file clock.
    return max(0, min(300, (deadline - elapsed - CLEANUP_SECONDS) / wait_scale()))


class StartupBudgetTest(unittest.TestCase):
    def test_scaled_wait_reserves_cleanup(self):
        deadline = runner.DEADLINE_FLOOR_SECONDS
        with patch.dict(os.environ, BUREAU_TEST_WAIT_SCALE='3', BUREAU_TEST_FILE_TIMEOUT=str(deadline)):
            for elapsed in (0, 200):
                wait = scaled_seconds(startup_timeout(elapsed))
                self.assertGreater(wait, 0)
                self.assertLessEqual(elapsed + wait + CLEANUP_SECONDS, deadline)

    def test_semaphore_waits_share_file_deadline(self):
        deadline = runner.DEADLINE_FLOOR_SECONDS
        control = SemaphoreControl()
        with patch.dict(os.environ, BUREAU_TEST_WAIT_SCALE='3', BUREAU_TEST_FILE_TIMEOUT=str(deadline)), \
                patch.object(control, 'start'), patch.object(control, 'stop'), patch.object(runner, 'stop_group'), \
                patch.object(control, 'wait_for') as wait:
            for count, elapsed in ((2, 0), (3, 300)):
                with patch.object(time, 'monotonic', return_value=FILE_START + elapsed), control.held_writers(count):
                    budget = wait.call_args.kwargs
                    self.assertTrue(budget.get('label'))
                    seconds = scaled_seconds(budget['timeout'])
                    self.assertGreater(seconds, 0)
                    self.assertLessEqual(elapsed + seconds + CLEANUP_SECONDS, deadline)


class DispatchControl(DispatcherFixture):
    @contextmanager
    def held_dispatcher(self, label, ready):
        timeout = startup_timeout(time.monotonic() - FILE_START)
        self.assertGreater(timeout, 0, f'{label}: file budget exhausted before startup')
        child = self.start()
        try:
            self.wait_for(ready, timeout=timeout, label=label)
            yield
        finally:
            try:
                self.stop(child)
            finally:
                # The dispatcher starts its own session outside the file runner's group.
                runner.stop_group(child)


class SemaphoreControl(DispatchControl):
    def held_writers(self, count):
        return self.held_dispatcher(f'{count} synchronized writers', lambda: len(self.started()) >= count)

    def probe(self):
        time.sleep(.2)
        live=len(self.started())
        self.assertFalse(self.events('provider-end'))
        self.assertLessEqual(live,2,f'{live} synchronized writers exceeded agents.parallel_lanes=2')

    def baseline(self):
        # Restore state as well as scripts at these exact paths after joining
        # the baseline's workers. The next start sees the same service/Git data.
        with baseline_fixture(self.root):
            self.run_baseline()
            self.cleanup()
        self.children.clear(); self.files.clear()

    def run_baseline(self):
        with self.held_writers(2):
            self.probe()
        print('PASS shipped dispatcher: exactly two synchronized writers, third held',flush=True)

    def test_private_semaphore_bypass(self):
        for n in (1,2,3): self.ticket(n,hold=True)
        file=self.repo/'scripts/bureau-dispatch.py'; text=file.read_text()
        needle='while len(self.lanes) < self.limit and not self.stopping:'
        self.assertEqual(text.count(needle),1,'semaphore mutation anchor changed')
        self.baseline()
        file.write_text(text.replace(needle,'while not self.stopping:',1))
        with self.held_writers(3):
            with caught_mutation() as caught:
                self.probe()
        error=caught[0]
        self.assertIn('3 synchronized writers exceeded agents.parallel_lanes=2', str(error))
        print('PASS NEGATIVE CONTROL: '+(str(error) or type(error).__name__),flush=True)


class BatchLockControl(DispatchControl):
    def held_lanes(self, label):
        return self.held_dispatcher(label, lambda: self.live_lanes() == 2)

    def baseline(self):
        with baseline_fixture(self.root):
            with self.held_lanes('baseline dispatcher lanes'):
                with self.batch() as batch:
                    self.assert_batch_refused(batch)
            self.cleanup()
        self.children.clear()
        self.files.clear()
        print('PASS shipped batch refused with two dispatcher lanes held', flush=True)

    def test_private_batch_lock_bypass(self):
        for n in (1, 2): self.ticket(n, hold=True)
        file = self.repo / 'scripts/orchestrate.sh'
        text = file.read_text()
        needle = '  if ! inherited_batch_lock; then'
        self.assertEqual(text.count(needle), 1, 'batch lock mutation anchor changed')
        self.baseline()
        file.write_text(text.replace(needle, '  if false; then', 1))
        with self.held_lanes('held dispatcher lanes before batch'):
            with self.batch():
                self.wait_for(lambda: bool(self.batch_pids()), timeout=15)
                with caught_mutation() as caught:
                    self.live_lanes()
        self.assertIn('3 live lanes exceeded agents.parallel_lanes=2', str(caught[0]))
        print('PASS NEGATIVE CONTROL: ' + str(caught[0]), flush=True)


if __name__ == '__main__':
    unittest.main(defaultTest=['StartupBudgetTest', 'SemaphoreControl.test_private_semaphore_bypass',
                               'BatchLockControl.test_private_batch_lock_bypass'], verbosity=2)
