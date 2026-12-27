#!/usr/bin/env python3
"""Exercise the dispatcher semaphore and batch lock against synchronized workers."""
import time
import unittest
from dispatcher_test import DispatcherFixture
from mutation_checks import baseline_fixture, caught_mutation


class SemaphoreControl(DispatcherFixture):
    def probe(self, bypass):
        self.wait_for(lambda:len(self.started()) >= (3 if bypass else 2))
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
        child=self.start()
        try:
            self.probe(False)
        finally:
            self.stop(child)
        print('PASS shipped dispatcher: exactly two synchronized writers, third held',flush=True)

    def test_private_semaphore_bypass(self):
        for n in (1,2,3): self.ticket(n,hold=True)
        file=self.repo/'scripts/bureau-dispatch.py'; text=file.read_text()
        needle='while len(self.lanes) < self.limit and not self.stopping:'
        self.assertEqual(text.count(needle),1,'semaphore mutation anchor changed')
        self.baseline()
        file.write_text(text.replace(needle,'while not self.stopping:',1))
        child=self.start()
        try:
            with caught_mutation() as caught:
                self.probe(True)
        finally:
            self.stop(child)
        error=caught[0]
        print('PASS NEGATIVE CONTROL: '+(str(error) or type(error).__name__),flush=True)


class BatchLockControl(DispatcherFixture):
    def baseline(self):
        with baseline_fixture(self.root):
            child = self.start()
            try:
                self.wait_for(lambda: self.live_lanes() == 2, timeout=300, label='baseline dispatcher lanes')
                with self.batch() as batch:
                    self.assert_batch_refused(batch)
            finally:
                self.stop(child)
            self.cleanup()
        self.children.clear()
        self.files.clear()
        print('PASS shipped batch refused with two dispatcher lanes held', flush=True)

    def test_private_batch_lock_bypass(self):
        for n in (1, 2): self.ticket(n, hold=True)
        file = self.repo / 'scripts/orchestrate.sh'
        text = file.read_text()
        needle = '''if [ "$EXECUTE" = 1 ] && [ "$DRY_RUN" != 1 ] && [ "${BUREAU_BATCH_LOCKED:-0}" != 1 ]; then
  export BUREAU_MAX_CONCURRENT="$MAX_CONCURRENT"
  bureau_exec_runtime python3 -I -B "$(dirname "$0")/bureau-dispatch.py" --repo "$REPO_DIR" batch -- bash "$0" ${ORIG_ARGS[@]+"${ORIG_ARGS[@]}"}
fi
'''
        self.assertEqual(text.count(needle), 1, 'batch lock mutation anchor changed')
        self.baseline()
        file.write_text(text.replace(needle, '', 1))
        child = self.start()
        try:
            self.wait_for(lambda: self.live_lanes() == 2, timeout=300, label='held dispatcher lanes before batch')
            with self.batch():
                self.wait_for(lambda: bool(self.batch_pids()), timeout=15)
                with caught_mutation() as caught:
                    self.live_lanes()
        finally:
            self.stop(child)
        self.assertIn('3 live lanes exceeded agents.parallel_lanes=2', str(caught[0]))
        print('PASS NEGATIVE CONTROL: ' + str(caught[0]), flush=True)


if __name__ == '__main__':
    unittest.main(defaultTest=['SemaphoreControl.test_private_semaphore_bypass',
                               'BatchLockControl.test_private_batch_lock_bypass'], verbosity=2)
