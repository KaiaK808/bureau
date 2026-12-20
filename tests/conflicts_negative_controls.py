"""Expected assertion failures against the base and isolated runtime mutations."""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from mutation_checks import historical_scripts, mutation_caught, snapshot_files

ROOT = Path(__file__).resolve().parents[1]
TIMEOUT = float(os.environ.get('BUREAU_CONFLICT_CONTROL_TIMEOUT', '300'))


class NegativeControls(unittest.TestCase):
    def test_wrapper_transaction_regression_mutations(self):
        cases = (
            ('bureau-conflicts.py', 'trusted_base=self.base)', 'trusted_base=base)',
             'test_symbolic_base_pins_wrapper_and_merge_to_one_commit', 'wrapper policy did not receive the merge commit'),
            ('bureau-conflicts.py', "        self.base = self.git('rev-parse', '--verify', base + '^{commit}').stdout.strip().decode()",
             '        self.base = base', 'test_invalid_base_uses_existing_refusal_before_routing', 'Declined not raised'),
            ('bureau-test-wrapper.py', '        if not validate_policy(config)[0]: return None\n', '',
             'test_disabled_wrapper_never_resolves_policy', 'disabled wrapper resolved policy'),
            ('bureau-config.sh', '10|16|18|20|21|24|25|26|27|124|130)', '10|16|18|20|21|25|26|27|124|130)',
             'test_wrapper_environment_failure_is_not_a_conflict', 'wrapper environment failure became a conflict'),
        )
        for name, anchor, replacement, case, expected in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory(prefix='bureau-conflict-routing-mutation-') as directory:
                scripts = Path(directory).resolve() / 'scripts'; shutil.copytree(ROOT / 'templates/scripts', scripts)
                originals = snapshot_files(scripts)
                path = scripts / name; source = path.read_text()
                self.assertEqual(source.count(anchor), 1)
                path.write_text(source.replace(anchor, replacement))
                self.check_failure(scripts, [case], originals=originals, expected=expected)

    def test_wrapper_caller_regression_mutations(self):
        cases = (
            ('merge-pipeline.sh', '10|16|18|21|24|25|26|27|124|130)', '10|16|18|21|25|26|27|124|130)',
             'test_wrapper_environment_failure_reaches_merge_base_refresh_exit', 'merge'),
            ('rebase-pipeline.sh', '10|16|18|20|21|24|25|26|27|124|130)', '10|16|18|20|21|25|26|27|124|130)',
             'test_wrapper_environment_failure_reaches_direct_rebase_exit', 'rebase'),
        )
        for name, anchor, replacement, case, caller in cases:
            with self.subTest(caller=caller), tempfile.TemporaryDirectory(prefix='bureau-conflict-caller-mutation-') as directory:
                scripts = Path(directory).resolve() / 'scripts'; shutil.copytree(ROOT / 'templates/scripts', scripts)
                originals = snapshot_files(scripts)
                path = scripts / name; source = path.read_text()
                self.assertEqual(source.count(anchor), 1)
                path.write_text(source.replace(anchor, replacement))
                self.check_failure(scripts, [case], group='ConflictCallerTests', originals=originals,
                    expected='wrapper environment failure became a conflict in ' + caller)

    def check_withdrawal_failure(self, scripts, case, originals, **kwargs):
        return self.check_failure(scripts, [case], 'conflicts_withdrawal_test.py', 'ConflictWithdrawal', originals=originals, **kwargs)

    @unittest.skipUnless(os.environ.get('BUREAU_CONFLICT_WITHDRAWAL_BASELINE'), 'explicit pre-integration ref required')
    def test_pre_integration_bypasses_withdrawal(self):
        baseline = os.environ['BUREAU_CONFLICT_WITHDRAWAL_BASELINE']
        with historical_scripts(ROOT, baseline) as (scripts, originals):
            for case in ('test_withdrawal_before_transaction', 'test_throttled_failed_generator_respects_withdrawal'):
                self.check_withdrawal_failure(scripts, case, originals)
            print('PASS pre-integration control: fetch and throttled-failure withdrawal assertions fail on ' + baseline)

    def test_bypass_command_checkpoints_breaks_rollback_and_step_boundary(self):
        with tempfile.TemporaryDirectory(prefix='bureau-conflicts-withdrawal-mutation-') as directory:
            scripts = Path(directory).resolve() / 'scripts'; shutil.copytree(ROOT / 'templates/scripts', scripts)
            originals = snapshot_files(scripts)
            path = scripts / 'bureau-conflicts.py'; source = path.read_text()
            self.assertEqual(source.count('self.checkpoint()'), 10)
            path.write_text(source.replace('self.checkpoint()', 'None  # private mutation: no command checkpoint'))
            # Generator 1 leaves dependencies/output to roll back; the next
            # generator's checkpoint must stop generator 2 even for Done (0).
            self.check_withdrawal_failure(scripts, 'test_withdrawal_before_dependencies_and_between_commands', originals,
                env={'BUREAU_TEST_WITHDRAWAL_CASES':'["generator-1:done"]'},
                expected='withdrawal started a later resolution step')
            print('PASS command-boundary control: removing transaction checkpoints starts later steps or commits withdrawn work')

    def check_failure(self, scripts, cases, module='conflicts_test.py', group='ConflictTests', *, originals, env=None, expected=None):
        output = ''
        for case in cases:
            result = mutation_caught([sys.executable, str(ROOT/'tests'/module), group+'.'+case],
                env={'BUREAU_CONFLICT_TEST_SCRIPTS': str(scripts), **(env or {})},
                originals=originals, timeout=TIMEOUT,
                expected=expected or ('FAIL: '+case, 'AssertionError:'), expected_exit=1)
            output += result.stdout + result.stderr
        return output

    @unittest.skipUnless(os.environ.get('BUREAU_CONFLICT_BASELINE'), 'explicit baseline ref required; shallow CI need not retain build history')
    def test_base_lacks_configured_repairs(self):
        baseline = os.environ['BUREAU_CONFLICT_BASELINE']
        with historical_scripts(ROOT, baseline) as (scripts, originals):
            cases = ['test_generated_only', 'test_append_only_under_unreleased',
                     'test_combined_sources_precede_regeneration', 'test_pinned_base_is_not_refetched',
                     'test_append_only_unusual_filename', 'test_generated_unusual_filename_and_argv',
                     'test_append_repair_also_regenerates_nonconflicted_outputs', 'test_check_command_process_is_reaped',
                     'test_recursive_globs_and_new_parent_directories', 'test_generator_and_check_use_untrusted_environment',
                     'test_append_filename_is_not_a_git_pathspec']
            self.check_failure(scripts, cases, originals=originals)
            print(f'PASS base control: all {len(cases)} successful configured-repair assertions fail on ' + baseline)
            for case in ('published', 'unpublished'):
                mutation_caught(['/bin/bash', str(ROOT / 'tests/test_conflicts_worker.sh')],
                    env={'BUREAU_CONFLICT_TEST_SCRIPTS': str(scripts),
                         'BUREAU_CONFLICT_WORKER_CASE': case},
                    originals=originals, timeout=TIMEOUT,
                    expected='repair succeeds before genuine provider failure' if case=='published' else 'refused push retains provider exit',
                    expected_exit=1)
            print('PASS base control: both worker success assertions fail before the provider on ' + baseline)

    def test_bypass_regeneration_breaks_success_assertion(self):
        with tempfile.TemporaryDirectory(prefix='bureau-conflicts-mutation-') as directory:
            scripts = Path(directory).resolve() / 'scripts'; shutil.copytree(ROOT / 'templates/scripts', scripts)
            originals = snapshot_files(scripts)
            path = scripts / 'bureau-conflicts.py'; source = path.read_text()
            anchor = "            self.run(rule['command'], routed=True)"
            self.assertEqual(source.count(anchor), 1)
            path.write_text(source.replace(anchor, '            pass  # private negative control: bypass regeneration'))
            self.check_failure(scripts, ['test_generated_only'], originals=originals, expected='AssertionError: 17 != 0')
            print('PASS negative control: bypassing regeneration leaves invalid old output; the successful-resolution assertion fails')


if __name__ == '__main__': unittest.main(verbosity=2)
