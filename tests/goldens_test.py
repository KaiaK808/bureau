"""Exercise the actual change and local updater in independent repository copies."""
import ast
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from unittest.mock import patch

import git_maintenance
from publication_fixture import private_git_homes
import golden_diff
import update_goldens as goldens
from process_helpers import WAIT_SCALE_VARIABLE, scaled_seconds, wait_for_processes_exit


ROOT = Path(__file__).resolve().parents[1]
LEGACY = 'tests/fixtures/review-legacy/verdict.txt'
OPT_IN = {'BUREAU_UPDATE_GOLDENS': '1'}


def command_timeout(args, env, repo):
    script, *names = args
    if script == 'tests/update_goldens.py':
        try:
            includes_adr = goldens.ADR in goldens.targets(names, env, root=repo)
        except ValueError:
            # Refusals happen before the first capture.
            includes_adr = False
    else:
        # The ADR consumer runs the worker directly. ChangeTests captures all six.
        includes_adr = script in ('tests/review_adr_test.py', 'tests/goldens_test.py')
    return scaled_seconds(180, env=env) if includes_adr else 180


class ChangeTests(unittest.TestCase):
    def test_generated_lines_come_from_template_diff(self):
        failures = golden_diff.check(ROOT)
        self.assertFalse(failures, '\n'.join(failures))

    def test_zombie_only_group_counts_as_stopped(self):
        process = unittest.mock.Mock(pid=4242)
        with patch.object(goldens.os, 'killpg', side_effect=PermissionError(1, 'Operation not permitted')):
            with patch.object(goldens, 'process_group_running', return_value=False):
                goldens.stop_capture(process)
            process.wait.assert_called_once_with()
            with patch.object(goldens, 'process_group_running', return_value=True):
                with self.assertRaises(PermissionError):
                    goldens.stop_capture(process)
        # The last zombie can be reaped between the signal and the inspection.
        reaped = unittest.mock.Mock(pid=4242)
        with patch.object(goldens.os, 'killpg', side_effect=[PermissionError(1, 'Operation not permitted'),
                                                           ProcessLookupError(3, 'No such process')]), \
                patch.object(goldens, 'process_group_running', return_value=True):
            goldens.stop_capture(reaped)
        reaped.wait.assert_called_once_with()


class Repository(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='bureau-goldens-')
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name).resolve()
        env = {k: v for k, v in os.environ.items()
               if k == WAIT_SCALE_VARIABLE or (k != 'CI' and not k.startswith(('GITHUB_', 'GIT_', 'BUREAU_')))}
        env.update(**private_git_homes(self.repo), GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_ALLOW_PROTOCOL='file',
                   GIT_AUTHOR_NAME='Fixture', GIT_AUTHOR_EMAIL='fixture@example.invalid',
                   GIT_COMMITTER_NAME='Fixture', GIT_COMMITTER_EMAIL='fixture@example.invalid',
                   PYTHONDONTWRITEBYTECODE='1')
        environment = patch.dict(os.environ, env, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        self.git('init', '--template=', '-qb', 'feature')
        git_maintenance.disable(self.repo)
        self.populate()
        self.commit()
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')

    def git(self, *args):
        return golden_diff.git(self.repo, *args).strip()

    def commit(self):
        self.git('add', 'tests', 'templates')
        self.git('commit', '-qm', 'test: fixture snapshot')

    def command(self, *args, env=None):
        env = {**os.environ, **(env or {})}
        return subprocess.run([sys.executable, '-B', *args], cwd=self.repo, capture_output=True,
                              text=True, timeout=command_timeout(args, env, self.repo), env=env)

    def update(self, *names):
        result = self.command('tests/update_goldens.py', *names, env=OPT_IN)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for name in names:
            self.assertIn('updated ' + name, result.stdout)

    def replace(self, path, old, new):
        file = self.repo / path
        text = file.read_text()
        self.assertEqual(text.count(old), 1, old)
        file.write_text(text.replace(old, new))


class CommandTests(unittest.TestCase):
    def setUp(self):
        scale = patch.dict(os.environ, BUREAU_TEST_WAIT_SCALE='3')
        scale.start()
        self.addCleanup(scale.stop)
        self.fixture = GoldenTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()

    def test_command_preserves_wait_scale(self):
        os.environ['LANG'] = 'C'
        with patch.object(subprocess, 'run') as run:
            self.fixture.command('tests/update_goldens.py', goldens.ADR, env=OPT_IN)
        for env in (run.call_args.kwargs['env'], goldens.capture_environment('scratch')):
            self.assertEqual(env.get(WAIT_SCALE_VARIABLE), '3')
            self.assertEqual(env.get('LANG'), 'C')

    def test_adr_timeout_uses_child_checkout(self):
        source = self.fixture.repo
        adr = source / goldens.ADR
        adr.symlink_to(adr.rename(source / 'guidance'))
        self.fixture.repo = source / 'child'
        shutil.copytree(source / 'tests', self.fixture.repo / 'tests')
        with patch.object(goldens, 'ROOT', source), patch(__name__ + '.ROOT', source):
            with self.assertRaisesRegex(ValueError, 'not an allowlisted golden'):
                goldens.targets([], OPT_IN)
            with patch.object(subprocess, 'run') as run:
                self.fixture.command('tests/update_goldens.py', env=OPT_IN)
        options = run.call_args.kwargs
        self.assertIn(goldens.ADR, goldens.targets([], options['env'], root=options['cwd']))
        self.assertEqual(scaled_seconds(60, env=options['env']), 180)
        self.assertEqual(options['timeout'], 540)

    def test_adr_timeouts_follow_command_environment(self):
        os.environ.pop(WAIT_SCALE_VARIABLE, None)
        for scale, limit in ((None, 180), ('1.5', 270), ('3', 540)):
            env = dict(OPT_IN)
            if scale is not None:
                env[WAIT_SCALE_VARIABLE] = scale
            for args in (('tests/update_goldens.py',), ('tests/update_goldens.py', goldens.ADR),
                         ('tests/review_adr_test.py',), ('tests/goldens_test.py', 'ChangeTests')):
                with self.subTest(scale=scale, args=args), patch.object(subprocess, 'run') as run:
                    self.fixture.command(*args, env=env)
                    self.assertEqual(run.call_args.kwargs['env'].get(WAIT_SCALE_VARIABLE), scale)
                    self.assertEqual(run.call_args.kwargs['timeout'], limit)
        with patch.object(subprocess, 'run'), self.assertRaisesRegex(ValueError, WAIT_SCALE_VARIABLE):
            self.fixture.command('tests/update_goldens.py', env=dict(OPT_IN, BUREAU_TEST_WAIT_SCALE='4'))

    def test_only_commands_that_can_run_adr_scale(self):
        update = 'tests/update_goldens.py'
        cases = (
            ((update, goldens.TRIVY), OPT_IN, 180),
            ((update,), {}, 180),
            ((update,), dict(OPT_IN, CI=''), 180),
            ((update, goldens.ADR), dict(OPT_IN, GITHUB_ACTIONS='false'), 180),
            ((update, goldens.ADR, LEGACY), OPT_IN, 180),
            ((update,), OPT_IN, 540),
            ((update, goldens.TRIVY, goldens.ADR), OPT_IN, 540),
            (('tests/trivy_pipeline_test.py',), {}, 180),
            (('tests/review_adr_test.py',), {}, 540),
            (('tests/goldens_test.py', 'ChangeTests'), {}, 540),
        )
        for args, env, timeout in cases:
            with self.subTest(args=args, env=env), patch.object(subprocess, 'run') as run:
                self.fixture.command(*args, env=env)
                self.assertEqual(run.call_args.kwargs['timeout'], timeout)


class GoldenTests(Repository):
    def populate(self):
        for directory in ('templates', 'tests'):
            shutil.copytree(ROOT / directory, self.repo / directory, ignore=shutil.ignore_patterns('__pycache__'))

    def test_gate_command_changes_the_qa_capture(self):
        self.replace('templates/scripts/bureau-gates.py', 'return [configured]',
                     "return ['env ' + configured if stage == 'qa' else configured]")
        failures = golden_diff.check(self.repo)
        self.assertTrue(any(goldens.TRIVY in f and 'env printf' in f for f in failures), failures)
        self.commit()
        self.assertTrue(golden_diff.inputs_changed(self.repo, 'origin/main', None))

    def test_stored_policy_changes_the_review_capture(self):
        self.replace('templates/scripts/bureau-supervision.py', "record['review_policy'] = args.review_policy",
                     "record['review_policy'] = 'changed-' + args.review_policy")
        pending = golden_diff.inputs_changed(self.repo, 'origin/main', None)
        self.commit()
        failures = golden_diff.check(self.repo)
        self.assertTrue(any(goldens.SEMGREP in f and 'review_policy' in f and 'changed-' in f for f in failures), failures)
        self.assertTrue(pending)

    def test_timeout_cleans_up_fixture_and_process_group(self):
        inherited = self.repo / 'tmp'
        inherited.mkdir()
        ready = self.repo / 'ready'
        setup = 'with fixture(StageTests()) as case:'
        self.replace('tests/update_goldens.py', setup, setup + '''
        import subprocess
        assert case.provider.is_file() and case.collect.is_file() and case.scratch.is_dir()
        child = subprocess.Popen(['sleep', '5'], stdout=subprocess.DEVNULL)
        (ROOT / 'ready').write_text(json.dumps([os.getpid(), os.getpgrp(), child.pid,
                                                os.environ['TMPDIR'], str(case.root)]))
        try:
            child.wait()
        finally:
            child.wait(timeout=1)''')
        self.commit()
        communicate = subprocess.Popen.communicate

        def timeout_after_setup(process, *args, **kwargs):
            if kwargs.get('timeout'):
                deadline = time.monotonic() + 10
                while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(.02)
                kwargs['timeout'] = .1
            return communicate(process, *args, **kwargs)

        with patch.dict(os.environ, TMPDIR=str(inherited)), patch.object(tempfile, 'tempdir', str(inherited)), \
                patch.object(subprocess.Popen, 'communicate', timeout_after_setup):
            with self.assertRaises(subprocess.TimeoutExpired):
                golden_diff.capture(self.repo, [goldens.IMPECCABLE])
        leader, group, child, scratch, fixture = json.loads(ready.read_text())
        ready.unlink()
        with self.subTest('processes'):
            with self.assertRaises(ProcessLookupError):
                os.kill(child, 0)
            self.assertEqual(leader, group)
            with self.assertRaises(ProcessLookupError):
                os.kill(leader, 0)
        with self.subTest('scratch'):
            self.assertEqual(Path(fixture).parent, Path(scratch))
            self.assertFalse(Path(scratch).is_relative_to(self.repo))
            self.assertFalse(Path(scratch).exists())
        self.assertEqual(list(inherited.iterdir()), [])
        self.assertEqual(self.git('status', '--porcelain', '-uall'), '')

    def test_successful_capture_ends_background_children(self):
        ready = self.repo / 'ready'
        # Start the child after the generator returns, so only group shutdown can end it in time.
        dump = 'json.dump(GENERATORS[name](), sys.stdout)'
        self.replace('tests/update_goldens.py', dump, '''result = GENERATORS[name]()
    child = subprocess.Popen(['sleep', '600'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    (ROOT / 'ready').write_text(json.dumps([child.pid, os.environ['TMPDIR']]))
    json.dump(result, sys.stdout)''')
        self.commit()
        self.addCleanup(self.stop_sleeper, ready)
        captured = golden_diff.capture(self.repo, [goldens.IMPECCABLE])
        self.assertIn(goldens.IMPECCABLE, captured)
        child, scratch = json.loads(ready.read_text())
        self.assertEqual(wait_for_processes_exit({child}, time.monotonic() + 5), set(),
                         f'background child {child} survived a successful capture')
        self.assertFalse(Path(scratch).exists())
        ready.unlink()
        self.assertEqual(self.git('status', '--porcelain', '-uall'), '')

    @staticmethod
    def stop_sleeper(ready):
        # Never leave the test's own sleeper behind when an assertion fails.
        if not ready.exists():
            return
        child = json.loads(ready.read_text())[0]
        probe = subprocess.run(['ps', '-o', 'command=', '-p', str(child)], capture_output=True, text=True)
        if probe.stdout.strip() == 'sleep 600':
            os.kill(child, 9)

    def test_opt_in_and_ci_refusals_precede_writes(self):
        target = self.repo / goldens.LESSONS
        target.write_text('stale\n')
        for env, reason in (({}, 'BUREAU_UPDATE_GOLDENS=1'),
                            ({'BUREAU_UPDATE_GOLDENS': 'true'}, 'BUREAU_UPDATE_GOLDENS=1'),
                            (dict(OPT_IN, CI='1'), 'under CI'),
                            (dict(OPT_IN, CI=''), 'under CI'),
                            (dict(OPT_IN, GITHUB_ACTIONS='false'), 'GITHUB_ACTIONS')):
            with self.subTest(env=env):
                result = self.command('tests/update_goldens.py', env=env)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(reason, result.stderr)
                self.assertEqual(target.read_text(), 'stale\n')
        self.update(goldens.LESSONS)
        self.assertEqual(target.read_bytes(), (ROOT / goldens.LESSONS).read_bytes())

    def test_frozen_and_unknown_targets_reject_the_whole_request(self):
        with patch.dict(os.environ, OPT_IN), patch.object(goldens, 'ROOT', self.repo):
            self.assertCountEqual(goldens.targets([]), [goldens.IMPECCABLE, goldens.SEMGREP,
                                  goldens.TRIVY, goldens.BRIEF, goldens.ADR, goldens.LESSONS])
        target = self.repo / goldens.ADR
        target.write_text('stale\n')
        for name in (LEGACY, 'tests/fixtures/semgrep-disabled-merge.json',
                     'tests/fixtures/qa-changed-tests/disabled-requests.json',
                     'tests/fixtures/other.txt', 'tests/fixtures/../review_adr_test.py'):
            with self.subTest(name=name):
                result = self.command('tests/update_goldens.py', goldens.ADR, name, env=OPT_IN)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('not an allowlisted golden: ' + name, result.stderr)
                self.assertEqual(target.read_text(), 'stale\n')
                self.assertEqual(self.git('diff', '--name-only'), goldens.ADR)

    def test_frozen_fields_refuse_capture_drift(self):
        for name, keys in ((goldens.SEMGREP, ('comment',)), (goldens.SEMGREP, ('verdict',)),
                           (goldens.SEMGREP, ('review_policy',)), (goldens.TRIVY, ('normal', 'calls')),
                           (goldens.TRIVY, ('no-harness', 'calls')), (goldens.IMPECCABLE, ('ux', 0, 'phase'))):
            with self.subTest(field=keys), patch.dict(os.environ, OPT_IN), patch.object(goldens, 'ROOT', self.repo):
                path = self.repo / name
                original = (ROOT / name).read_bytes()
                path.write_bytes(original)
                capture = obj = json.loads(original)
                for key in keys[:-1]:
                    obj = obj[key]
                obj[keys[-1]] += ' changed'
                # Head capture drift must fail whether the golden was edited to match or left alone.
                for current in (goldens.serialize(name, capture), original.decode()):
                    failures = golden_diff.compare(name, original.decode(), current, json.loads(original), capture)
                    self.assertTrue(any('frozen field' in f and str(keys) in f for f in failures), failures)
                with patch.object(goldens, 'capture_one', return_value=capture):
                    with self.assertRaisesRegex(ValueError, keys[-1]):
                        goldens.main([name])
                self.assertEqual(path.read_bytes(), original)

    def test_exported_stage_inputs_do_not_change_captures(self):
        legacy = self.repo / 'alternate.sh'
        qa = (self.repo / 'templates/scripts/qa-pipeline.sh').read_text()
        marker = '--gate-context "$QA_GATE_CONTEXT" "'
        self.assertIn(marker, qa)
        legacy.write_text(qa.replace(marker, marker + 'Alternate script. '))
        env = dict(OPT_IN, QA_GATE_RULE='Other rule', IMPECCABLE_CONTEXT='Other context',
                   IMPLEMENT_GATE_FEEDBACK='Other feedback', TRIVY_LEGACY=str(legacy))
        for name in (goldens.LESSONS, goldens.TRIVY):
            with self.subTest(name=name):
                result = self.command('tests/update_goldens.py', name, env=env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('unchanged ' + name, result.stdout)
                self.assertEqual((self.repo / name).read_bytes(), (ROOT / name).read_bytes())

    def test_existing_symlinks_refused_before_capture(self):
        path = self.repo / goldens.BRIEF
        with patch.dict(os.environ, OPT_IN), patch.object(goldens, 'ROOT', self.repo):
            for entry in (path, path.parent):
                with self.subTest(entry=entry.name):
                    saved = entry.rename(self.repo / entry.name)
                    entry.symlink_to(saved)
                    with self.assertRaisesRegex(ValueError, 'not an allowlisted golden'):
                        goldens.targets([goldens.BRIEF])
                    entry.unlink()
                    saved.rename(entry)

    def test_parent_swapped_during_capture(self):
        path = self.repo / goldens.BRIEF
        outside = self.repo / 'outside'
        outside.mkdir()
        victim = outside / path.name
        victim.write_text('preserve\n')

        def capture(directory, name):
            path.parent.rename(self.repo / 'saved')
            path.parent.symlink_to(outside)
            return 'replacement\n'

        with patch.dict(os.environ, OPT_IN), patch.object(goldens, 'ROOT', self.repo), \
                patch.object(goldens, 'capture_one', capture):
            with self.assertRaises(ValueError):
                goldens.main([goldens.BRIEF])
        self.assertEqual(victim.read_text(), 'preserve\n')
        self.assertEqual(list(outside.iterdir()), [victim])

    def test_all_prompts_round_trip(self):
        # Exercise all six real generators in one update and one provenance check.
        adr = 'PipelineTests.test_disabled_adr_keeps_legacy_merger_schema_wire_and_prompt_context'
        review = 'templates/scripts/code-review-pipeline.sh'
        specialist = (self.repo / review).read_text().split('REVIEW_HUMAN_FIELDS="', 1)[1].split('"\n', 1)[0]
        self.replace(review, specialist, specialist + '\nDefer MINOR suggestions that do not affect the decision.')
        merger = (self.repo / review).read_text().split('\nMERGED_RAW=$(BUREAU_PROVIDER_PHASE=verdict ', 1)[1]
        guidance = merger.split('\nVerdict rules:\n', 1)[1].split('\n\n', 1)[0]
        self.replace(review, guidance, guidance + r' Keep the \"list\" concise.')
        stale = self.command('tests/review_adr_test.py', adr)
        self.assertEqual(stale.returncode, 1, stale.stderr)
        self.assertIn('AssertionError: 0 != 1', stale.stderr)
        directory = (self.repo / LEGACY).parent

        def frozen():
            return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in directory.iterdir()}

        original = frozen()
        ux = 'templates/scripts/ux-pipeline.sh'
        first = next(line for line in (self.repo / ux).read_text().splitlines() if line.startswith('UX_RESULT=$('))
        self.replace(ux, first, first + ' Check the layout.')

        stage = 'templates/scripts/bureau-stage.md'
        heading = (self.repo / stage).read_text().splitlines()[0]
        self.replace(stage, heading, heading + ' (fixture)')

        qa = 'templates/scripts/qa-pipeline.sh'
        marker = '--gate-context "$QA_GATE_CONTEXT" "'
        self.replace(qa, marker, marker + 'Command $TEST_CMD\nWhere $SPEC_DIR\n')
        self.replace(qa, '${QA_GATE_RULE:-', 'Verification: ${QA_GATE_RULE:-')

        brief = 'templates/scripts/bureau-acceptance.py'
        source = (self.repo / brief).read_text()
        render = next(node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef) and node.name == 'render')
        lines = next(node.value for node in render.body if isinstance(node, ast.Assign)
                     and isinstance(node.value, ast.List) and isinstance(node.targets[0], ast.Name)
                     and node.targets[0].id == 'lines')
        sentence = next(node for node in lines.elts if isinstance(node, ast.Constant) and node.value)
        self.replace(brief, ast.get_source_segment(source, sentence), repr(sentence.value + ' Review this brief.'))

        # Each 240s capture limit guards against hangs. The command keeps one shared budget under the runner's file deadline.
        self.update(*goldens.GENERATORS)
        self.assertIn(' Keep the "list" concise.\n', (self.repo / goldens.ADR).read_text())
        self.assertEqual(frozen(), original)
        qa_prompts = json.loads((self.repo / goldens.TRIVY).read_text())
        normal = qa_prompts['normal']['prompt']
        self.assertIn(r"Command printf 'fixture gate\n'", normal)
        self.assertIn('Where <fixture>/specs/001-test-branch/\n', normal)
        self.assertEqual(qa_prompts['no-harness']['prompt'], '')
        lessons = json.loads((self.repo / goldens.LESSONS).read_text())['QA_RESULT']
        self.assertIn('Command fixture-TEST_CMD\nWhere \n', lessons)
        for prompt in (normal, lessons):
            self.assertIn('Verification: ', prompt)

        failures = golden_diff.check(self.repo)
        self.assertFalse(failures, '\n'.join(failures))
        methods = {
            'review_adr_test.py': adr,
            'impeccable_test.py': 'StageTests.test_off_prompts_are_byte_identical_to_golden',
            'semgrep_pipeline_test.py': 'ReviewPipelineTests.test_off_prompts_comment_verdict_and_reuse_identity_match_golden',
            'trivy_pipeline_test.py': 'QATests.test_disabled_prompts_comments_and_routing_match_frozen_baseline',
            'bounded_lessons_test.py': 'LessonsTests.test_absent_lessons_keeps_base_prompt_bytes',
            'qa_changed_tests_test.py': 'ChangedTests.test_disabled_fixture_and_brief_match_golden',
        }
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = {file: pool.submit(self.command, 'tests/' + file, method) for file, method in methods.items()}
            for file, job in jobs.items():
                with self.subTest(consumer=file):
                    result = job.result()
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn('Ran 1 test', result.stderr)
                    self.assertIn('\nOK\n', result.stderr)


# Keep the real updater, environment, Git selection and archive path. Replace
# only the generators in these small repositories so each control can afford
# two fresh captures and owns all wording that it changes.
SYNTHETIC_GENERATORS = """
import subprocess
from process_helpers import product_environment

def run_fixture(program, script):
    return subprocess.check_output([program, ROOT / 'templates/scripts' / script], env=product_environment()).decode()

def ux_prompts():
    return {stage: [dict(phase=stage, prompt=run_fixture('bash', stage + '-pipeline.sh'))]
            for stage in ('ux', 'implement')}

def qa_prompts():
    return {'normal': dict(prompt=run_fixture('bash', 'qa-pipeline.sh'), calls='prepare\\nfinish\\n'),
            'no-harness': dict(prompt='', calls='prepare\\nstop\\n')}

def acceptance():
    return run_fixture(sys.executable, 'bureau-acceptance.py') + (ROOT / 'tests/extra.txt').read_text()

def adr_environment():
    return json.dumps({key: os.environ.get(key) for key in (WAIT_SCALE_VARIABLE, 'LANG')}) + '\\n'

GENERATORS = {
    IMPECCABLE: ux_prompts,
    SEMGREP: lambda: dict(prompts=dict(security='Review'), comment='Result', verdict='Approve', review_policy='Policy'),
    TRIVY: qa_prompts, BRIEF: acceptance, ADR: adr_environment,
    LESSONS: lambda: dict(IMPL_SYSTEM='Implement', PROMPT='Work', QA_RESULT='Verify'),
}
"""


class ProvenanceTests(Repository):
    def populate(self):
        tests = self.repo / 'tests'
        tests.mkdir()
        for name in ('git_maintenance.py', 'golden_diff.py', 'goldens_test.py', 'process_helpers.py',
                     'publication_fixture.py', 'update_goldens.py'):
            shutil.copy(ROOT / 'tests' / name, tests)
        marker = "if __name__ == '__main__':"
        self.replace('tests/update_goldens.py', marker, SYNTHETIC_GENERATORS + marker)
        (tests / 'extra.txt').write_text('')
        scripts = self.repo / 'templates/scripts'
        scripts.mkdir(parents=True)
        (scripts / 'bureau-acceptance.py').write_text("print('Brief line')\n")
        (scripts / 'ux-pipeline.sh').write_text('ISSUE=Opening\nBRANCH=topic\nSPEC_DIR=ux/spec\necho Opening\necho Closing\n')
        (scripts / 'implement-pipeline.sh').write_text('echo Implement\n')
        (scripts / 'qa-pipeline.sh').write_text('TEST_CMD=check\nSPEC_DIR=qa/spec\necho QA\n')
        for name, value in golden_diff.capture(self.repo, goldens.GENERATORS).items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(goldens.serialize(name, value))

    def test_capture_deadline_covers_large_direct_adr_waits(self):
        for name, scale in ((goldens.ADR, '1'), (goldens.ADR, '1.5'), (goldens.ADR, '3'), (goldens.BRIEF, '3')):
            expected = {WAIT_SCALE_VARIABLE: scale, 'LANG': 'C'}
            with self.subTest(name=name, scale=scale), patch.dict(os.environ, expected), \
                    patch.object(subprocess.Popen, 'communicate', autospec=True,
                                 side_effect=subprocess.Popen.communicate) as communicate:
                captured = goldens.capture_one(self.repo, name)
                timeout = communicate.call_args_list[0].kwargs['timeout']
                self.assertEqual(timeout, 240)
                if name == goldens.ADR:
                    self.assertEqual(json.loads(captured), expected)
                    self.assertGreaterEqual(timeout, scaled_seconds(60) + 60)

    def test_skip_only_when_range_and_worktree_are_unrelated(self):
        path = self.repo / 'tests/unrelated.sh'
        path.write_text('echo unrelated\n')
        self.commit()
        (self.repo / 'tests/extra.txt').write_text('Harness only\n')
        output = io.StringIO()
        with redirect_stdout(output), patch.object(golden_diff, 'capture_pair') as capture:
            self.assertEqual(golden_diff.check(self.repo), [])
            capture.assert_not_called()
        self.assertEqual(len(output.getvalue().splitlines()), 1)
        self.assertIn('Skipping prompt captures', output.getvalue())

        source = self.repo / 'templates/new.md'
        source.write_text('Template only\n')
        with patch.object(golden_diff, 'capture_pair', wraps=golden_diff.capture_pair) as capture:
            self.assertEqual(golden_diff.check(self.repo), [])
            capture.assert_called_once()
            self.commit()
            source.unlink()
            self.assertEqual(golden_diff.check(self.repo), [])
            self.assertEqual(capture.call_count, 2)

    def test_unbacked_lines_in_every_golden(self):
        example = {
            goldens.IMPECCABLE: ('ux', 0, 'prompt'), goldens.SEMGREP: ('prompts', 'security'),
            goldens.TRIVY: ('normal', 'prompt'), goldens.LESSONS: ('IMPL_SYSTEM',),
            goldens.BRIEF: (), goldens.ADR: (),
        }
        self.assertEqual(example.keys(), goldens.GENERATORS.keys())
        for name, keys in example.items():
            path = self.repo / name
            if keys:
                value = obj = json.loads(path.read_text())
                for key in keys[:-1]:
                    obj = obj[key]
                obj[keys[-1]] += '\nUnexplained addition'
                path.write_text(goldens.serialize(name, value))
            else:
                path.write_text(path.read_text() + 'Unexplained addition\n')
        failures = golden_diff.check(self.repo)
        for name in example:
            self.assertTrue(any(name in f and 'Unexplained addition' in f for f in failures), failures)

    def edit_ux(self, transform):
        path = self.repo / goldens.IMPECCABLE
        data = json.loads(path.read_text())
        entry = data['ux'][0]
        entry['prompt'] = transform(entry['prompt'])
        path.write_text(goldens.serialize(goldens.IMPECCABLE, data))

    def test_golden_only_ux_deletion(self):
        self.edit_ux(lambda text: text.removeprefix('Opening\n'))
        self.assertIn("- 'Opening'", '\n'.join(golden_diff.check(self.repo)))
        self.replace('templates/scripts/ux-pipeline.sh', 'echo Opening\n', '')
        self.assertEqual(golden_diff.check(self.repo), [])

    def test_golden_only_call_deletions(self):
        path = self.repo / goldens.TRIVY
        data = json.loads(path.read_text())
        for case in data.values():
            case['calls'] = case['calls'].removeprefix('prepare\n')
        path.write_text(goldens.serialize(goldens.TRIVY, data))
        failures = golden_diff.check(self.repo)
        for case in data:
            self.assertTrue(any(case in f and 'frozen field' in f and 'calls' in f and 'prepare' in f
                                for f in failures), failures)

    def test_unchanged_template_line_is_not_an_addition(self):
        self.edit_ux(lambda text: text + 'Closing\n')
        self.assertIn("+ 'Closing'", '\n'.join(golden_diff.check(self.repo)))

    def test_adjacent_literal_and_comments_authorize_nothing(self):
        source = 'templates/scripts/bureau-acceptance.py'
        path = self.repo / goldens.BRIEF
        self.replace(source, "print('Brief line')", "print('' 'Brief line')  # \"Comment only\"")
        path.write_text('Brief line\nBrief line\nComment only\n')
        failures = '\n'.join(golden_diff.check(self.repo))
        self.assertIn("+ 'Brief line'", failures)
        self.assertIn("+ 'Comment only'", failures)
        path.write_text('Brief line\n')
        self.commit()
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.replace(source, "'' 'Brief line'", "'Brief line'")
        path.write_text('')
        self.assertIn("- 'Brief line'", '\n'.join(golden_diff.check(self.repo)))

    def test_shell_defaults_comments_and_escapes(self):
        ux = 'templates/scripts/ux-pipeline.sh'
        self.replace(ux, 'echo Opening', r'''echo "${ISSUE:-${BRANCH} fake}"
# Comment $ISSUE''')
        result = self.command('tests/update_goldens.py', goldens.IMPECCABLE, env=OPT_IN)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('unchanged ' + goldens.IMPECCABLE, result.stdout)
        self.edit_ux(lambda text: text + 'Opening fake}\n# Comment Opening\n')
        failures = '\n'.join(golden_diff.check(self.repo))
        for line in ('Opening fake}', '# Comment Opening'):
            self.assertIn(f"+ {line!r}", failures)

        self.replace(ux, 'echo Closing', r'''echo "Literal \$ISSUE"
echo "Nested ${ISSUE:-${BRANCH} fake}"
echo Closing''')
        self.update(goldens.IMPECCABLE)
        self.assertEqual(golden_diff.check(self.repo), [])
        self.edit_ux(lambda text: text + 'Literal Opening\n')
        self.assertIn("+ 'Literal Opening'", '\n'.join(golden_diff.check(self.repo)))

    def test_harness_change_cannot_explain_golden_change(self):
        self.replace('tests/update_goldens.py', "return run_fixture(sys.executable,",
                     "return 'Harness drift\\n' + run_fixture(sys.executable,")
        (self.repo / 'tests/extra.txt').write_text('Fixture drift\n')
        self.update(goldens.BRIEF)
        failures = '\n'.join(golden_diff.check(self.repo))
        self.assertIn("+ 'Harness drift'", failures)
        self.assertIn("+ 'Fixture drift'", failures)

    def test_qa_capture_boundaries(self):
        self.replace('templates/scripts/ux-pipeline.sh', 'echo Closing', 'echo Closing\necho "$SPEC_DIR"')
        self.replace('templates/scripts/qa-pipeline.sh', 'echo QA', 'echo QA\necho "$TEST_CMD"\necho "$SPEC_DIR"')
        self.update(goldens.IMPECCABLE, goldens.TRIVY)
        self.assertEqual(golden_diff.check(self.repo), [])
        path = self.repo / goldens.TRIVY
        data = json.loads(path.read_text())
        data['normal']['prompt'] = 'QA\ncheck\nux/spec\n'
        data['no-harness']['prompt'] = 'check\n'
        path.write_text(goldens.serialize(goldens.TRIVY, data))
        failures = golden_diff.check(self.repo)
        self.assertEqual(len(failures), 2, failures)
        for case, line in (('normal', 'ux/spec'), ('no-harness', 'check')):
            self.assertTrue(any(case in f and f"+ {line!r}" in f for f in failures), failures)

    def test_wrong_template_partial_match_and_duplicate_lines_fail(self):
        self.replace('templates/scripts/implement-pipeline.sh', 'echo Implement', 'echo Fixture line')
        self.update(goldens.IMPECCABLE)
        self.edit_ux(lambda text: text + 'Fixture line\nFixture line\n')
        ux = 'templates/scripts/ux-pipeline.sh'
        self.replace(ux, 'echo Closing', 'echo Closing\necho Fixture line with extra text')
        self.assertEqual(len(golden_diff.check(self.repo)), 2)
        self.replace(ux, 'Fixture line with extra text', 'Fixture line')
        self.assertEqual(len(golden_diff.check(self.repo)), 1)
        self.replace(ux, 'echo Fixture line', 'echo Fixture line\necho Fixture line')
        self.assertEqual(golden_diff.check(self.repo), [])

    def test_whitespace_is_significant(self):
        self.replace('templates/scripts/ux-pipeline.sh', 'echo Closing', 'echo Closing\necho Fixture line')
        self.edit_ux(lambda text: text + ' Fixture line \n')
        self.assertIn(' Fixture line ', '\n'.join(golden_diff.check(self.repo)))

    def test_reformatting_alone_fails(self):
        path = self.repo / goldens.SEMGREP
        path.write_text(json.dumps(json.loads(path.read_text())))
        self.assertIn('unexpected JSON serialization', '\n'.join(golden_diff.check(self.repo)))

    def test_field_order_alone_fails(self):
        path = self.repo / goldens.TRIVY
        data = json.loads(path.read_text())
        path.write_text(goldens.serialize(goldens.TRIVY, dict(reversed(data.items()))))
        self.assertIn('field order', '\n'.join(golden_diff.check(self.repo)))

    def test_json_reformatting_cannot_hide_a_line(self):
        path = self.repo / goldens.SEMGREP
        data = json.loads(path.read_text())
        data['comment'] += '\nUnexpected comment'
        path.write_text(json.dumps(data))
        result = self.command('tests/goldens_test.py', 'ChangeTests')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('Unexpected comment', result.stderr)
        self.assertIn(goldens.SEMGREP, result.stderr)
        path.write_text(goldens.serialize(goldens.SEMGREP, data) + 'Malformed addition\n')
        self.assertIn('Malformed addition', '\n'.join(golden_diff.check(self.repo)))

    def test_previous_commit_includes_last_commit_drift(self):
        path = self.repo / goldens.BRIEF
        path.write_text(path.read_text() + 'Last commit drift\n')
        self.commit()
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        for branch in ('main', 'release/fixture', 'feature'):
            with self.subTest(branch=branch):
                self.git('branch', '-m', branch)
                if branch == 'feature':
                    self.git('update-ref', '-d', 'refs/remotes/origin/main')
                self.assertIn('Last commit drift', '\n'.join(golden_diff.check(self.repo)))

    def test_pull_request_uses_target_merge_base(self):
        path = self.repo / goldens.BRIEF
        path.write_text(path.read_text() + 'On both branches\n')
        self.commit()
        self.git('branch', 'release/fixture')
        path.write_text(path.read_text() + 'PR drift\n')
        self.commit()
        self.git('checkout', '-q', 'release/fixture')
        path.write_text(path.read_text() + 'Target only\n')
        self.commit()
        self.git('update-ref', 'refs/remotes/origin/release/fixture', 'HEAD')
        self.git('checkout', '-q', '--detach', 'feature')
        with patch.dict(os.environ, GITHUB_EVENT_NAME='pull_request', GITHUB_BASE_REF='release/fixture'):
            failures = '\n'.join(golden_diff.check(self.repo))
        self.assertIn('PR drift', failures)
        self.assertNotIn('On both branches', failures)
        self.assertNotIn('Target only', failures)

    def test_push_uses_both_event_commits(self):
        self.git('branch', '-m', 'main')
        before = self.git('rev-parse', 'HEAD')
        path = self.repo / goldens.BRIEF
        path.write_text(path.read_text() + 'First commit drift\n')
        snapshot = self.repo / goldens.TRIVY
        snapshot.write_bytes(snapshot.read_bytes().replace(b'\n', b'\r\n'))
        self.commit()
        self.git('commit', '--allow-empty', '-qm', 'test: follow-up')
        after = self.git('rev-parse', 'HEAD')
        with patch.dict(os.environ, GITHUB_EVENT_NAME='push', BUREAU_GOLDEN_BEFORE=before, BUREAU_GOLDEN_AFTER=after):
            failures = '\n'.join(golden_diff.check(self.repo))
            self.assertIn('First commit drift', failures)
            self.assertIn('unexpected JSON serialization', failures)
            path.write_text(path.read_text() + 'Outside push\n')
            source = self.repo / 'templates/scripts/bureau-acceptance.py'
            source.write_text(source.read_text() + '\nprint("First commit drift")\n')
            self.commit()
            self.assertEqual('\n'.join(golden_diff.check(self.repo)), failures)

    def test_new_branch_uses_default_merge_base(self):
        self.git('branch', '-m', 'release/fixture')
        self.git('update-ref', 'refs/remotes/origin/trunk', 'HEAD')
        path = self.repo / goldens.BRIEF
        path.write_text(path.read_text() + 'New branch drift\n')
        self.commit()
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.git('commit', '--allow-empty', '-qm', 'test: follow-up')
        with patch.dict(os.environ, GITHUB_EVENT_NAME='push', BUREAU_GOLDEN_BEFORE='0' * 40,
                        BUREAU_GOLDEN_AFTER=self.git('rev-parse', 'HEAD'), BUREAU_GOLDEN_DEFAULT_BRANCH='trunk'):
            self.assertIn('New branch drift', '\n'.join(golden_diff.check(self.repo)))

    def test_change_base_and_missing_remote_fallback(self):
        base = self.git('rev-parse', 'HEAD')
        path = self.repo / goldens.BRIEF
        path.write_text(path.read_text() + 'Previously committed drift\n')
        self.commit()
        self.git('commit', '--allow-empty', '-qm', 'test: follow-up')
        self.assertEqual(golden_diff.comparison_base(self.repo), base)
        self.assertIn('Previously committed drift', '\n'.join(golden_diff.check(self.repo)))
        for branch in ('main', 'release/fixture'):
            self.git('branch', '-m', branch)
            self.assertEqual(golden_diff.check(self.repo), [])
        self.git('branch', '-m', 'feature')
        self.git('checkout', '-q', '--detach')
        self.assertEqual(golden_diff.comparison_base(self.repo), base)
        self.git('tag', 'v0.0.0')
        self.assertEqual(golden_diff.check(self.repo), [])
        self.git('checkout', '-q', 'feature')
        self.git('update-ref', '-d', 'refs/remotes/origin/main')
        result = self.command('tests/goldens_test.py', 'ChangeTests')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('No merge base with origin/main. Falling back to HEAD^', result.stderr)


if __name__ == '__main__':
    unittest.main()
