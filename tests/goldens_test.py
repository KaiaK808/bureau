"""Exercise the actual change and local updater in independent repository copies."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import git_maintenance
import golden_diff
import update_goldens as goldens


ROOT = Path(__file__).resolve().parents[1]
LEGACY = 'tests/fixtures/review-legacy/verdict.txt'
OPT_IN = {'BUREAU_UPDATE_GOLDENS': '1'}


class ChangeTests(unittest.TestCase):
    def test_generated_lines_come_from_template_diff(self):
        failures = golden_diff.check(ROOT)
        self.assertFalse(failures, '\n'.join(failures))


class GoldenTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='bureau-goldens-')
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name).resolve()
        for directory in ('templates', 'tests'):
            shutil.copytree(ROOT / directory, self.repo / directory, ignore=shutil.ignore_patterns('__pycache__'))
        env = {k: v for k, v in os.environ.items()
               if k != 'CI' and not k.startswith(('GITHUB_', 'GIT_', 'BUREAU_'))}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_ALLOW_PROTOCOL='file',
                   GIT_AUTHOR_NAME='Fixture', GIT_AUTHOR_EMAIL='fixture@example.invalid',
                   GIT_COMMITTER_NAME='Fixture', GIT_COMMITTER_EMAIL='fixture@example.invalid',
                   PYTHONDONTWRITEBYTECODE='1')
        environment = patch.dict(os.environ, env, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        self.git('init', '--template=', '-qb', 'feature')
        git_maintenance.disable(self.repo)
        self.commit()
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')

    def git(self, *args):
        return golden_diff.git(self.repo, *args).strip()

    def commit(self):
        self.git('add', 'tests', 'templates')
        self.git('commit', '-qm', 'test: fixture snapshot')

    def command(self, *args, env=None):
        return subprocess.run([sys.executable, '-B', *args], cwd=self.repo, capture_output=True,
                              text=True, timeout=180, env={**os.environ, **(env or {})})

    def update(self, *names):
        result = self.command('tests/update_goldens.py', *names, env=OPT_IN)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for name in names:
            self.assertIn('updated ' + name, result.stdout)

    def verify(self, file, method):
        result = self.command('tests/' + file, method)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Ran 1 test', result.stderr)
        self.assertIn('\nOK\n', result.stderr)
        self.assertEqual(golden_diff.check(self.repo), [])

    def replace(self, path, old, new):
        file = self.repo / path
        text = file.read_text()
        self.assertEqual(text.count(old), 1, old)
        file.write_text(text.replace(old, new))

    def test_opt_in_and_ci_refusals_precede_writes(self):
        target = self.repo / goldens.ADR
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
        self.update(goldens.ADR)
        self.assertEqual(target.read_bytes(), (ROOT / goldens.ADR).read_bytes())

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
        for name, keys in example.items():
            template = golden_diff.SOURCES[name][keys[0] if keys else 'text'][0]
            self.assertTrue(any(name in f and template in f and 'Unexplained addition' in f for f in failures), failures)

    def test_json_reformatting_cannot_hide_a_line(self):
        path = self.repo / goldens.SEMGREP
        data = json.loads(path.read_text())
        data['comment'] += '\nUnexpected comment'
        path.write_text(json.dumps(data))
        result = self.command('tests/goldens_test.py', 'ChangeTests')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('Unexpected comment', result.stderr)
        self.assertIn('code-review-pipeline.sh', result.stderr)
        path.write_text(goldens.serialize(goldens.SEMGREP, data) + 'Malformed addition\n')
        self.assertIn('Malformed addition', '\n'.join(golden_diff.check(self.repo)))

    def test_wrong_template_partial_match_and_duplicate_lines_fail(self):
        path = self.repo / goldens.IMPECCABLE
        data = json.loads(path.read_text())
        data['ux'][0]['prompt'] += '\nFixture line\nFixture line'
        path.write_text(goldens.serialize(goldens.IMPECCABLE, data))
        self.replace('templates/scripts/implement-pipeline.sh', 'Implement tasks from', 'Fixture line\nImplement tasks from')
        ux = 'templates/scripts/ux-pipeline.sh'
        self.replace(ux, 'Inputs:', 'Inputs:\nFixture line with extra text')
        self.assertEqual(len(golden_diff.check(self.repo)), 2)
        self.replace(ux, 'Fixture line with extra text', 'Fixture line')
        self.assertEqual(len(golden_diff.check(self.repo)), 1)
        self.replace(ux, 'Inputs:\nFixture line', 'Inputs:\nFixture line\nFixture line')
        self.assertEqual(golden_diff.check(self.repo), [])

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

    def test_adr_stale_then_regenerated_with_frozen_legacy(self):
        method = 'PipelineTests.test_disabled_adr_keeps_legacy_merger_schema_wire_and_prompt_context'
        guidance = (self.repo / goldens.ADR).read_text().splitlines()[1]
        self.replace('templates/scripts/code-review-pipeline.sh', guidance, guidance + ' Keep the list concise.')
        stale = self.command('tests/review_adr_test.py', method)
        self.assertEqual(stale.returncode, 1, stale.stderr)
        self.assertIn('AssertionError: 0 != 1', stale.stderr)
        directory = (self.repo / LEGACY).parent

        def frozen():
            return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in directory.iterdir()}

        original = frozen()
        self.update(goldens.ADR)
        self.assertEqual(frozen(), original)
        self.verify('review_adr_test.py', method)

    def test_impeccable_prompt_round_trip(self):
        self.replace('templates/scripts/ux-pipeline.sh', 'You are the UX/UI design agent for',
                     'You are the UX/UI design agent assigned to')
        self.update(goldens.IMPECCABLE)
        self.verify('impeccable_test.py', 'StageTests.test_off_prompts_are_byte_identical_to_golden')

    def test_semgrep_prompt_round_trip(self):
        stage = 'templates/scripts/bureau-stage.md'
        heading = (self.repo / stage).read_text().splitlines()[0]
        self.replace(stage, heading, heading + ' (fixture)')
        review = 'templates/scripts/code-review-pipeline.sh'
        first = (self.repo / review).read_text().split('REVIEW_HUMAN_FIELDS="', 1)[1].splitlines()[0]
        self.replace(review, first, first + ' Name the decision maker.')
        self.update(goldens.SEMGREP)
        self.verify('semgrep_pipeline_test.py', 'ReviewPipelineTests.test_off_prompts_comment_verdict_and_reuse_identity_match_golden')

    def test_qa_prompt_round_trip(self):
        self.replace('templates/scripts/qa-pipeline.sh', '1. Read the test output and the source',
                     '1. Read the entire test output and the source')
        self.update(goldens.TRIVY, goldens.LESSONS)
        self.verify('trivy_pipeline_test.py', 'QATests.test_disabled_prompts_comments_and_routing_match_frozen_baseline')
        self.verify('bounded_lessons_test.py', 'LessonsTests.test_absent_lessons_keeps_base_prompt_bytes')

    def test_brief_round_trip(self):
        self.replace('templates/scripts/bureau-acceptance.py', 'Awaiting human decision.',
                     'Awaiting a human decision.')
        self.update(goldens.BRIEF)
        self.verify('qa_changed_tests_test.py', 'ChangedTests.test_disabled_fixture_and_brief_match_golden')


if __name__ == '__main__':
    unittest.main()
