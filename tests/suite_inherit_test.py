"""Exercise full-suite inheritance against commits in a private Git repository."""
from copy import deepcopy
import json
import shutil
import subprocess
import sys
import unittest

from run_suite import is_green
from run_suite_test import GIT_OVERRIDES, ROOT, SuiteFixture


class InheritTests(SuiteFixture):
    def setUp(self):
        super().setUp()
        self.path = self.base / 'receipt.json'
        self.helper = self.repo / 'scripts/suite_inherit.py'
        self.helper.parent.mkdir()
        shutil.copy2(ROOT / 'scripts/suite_inherit.py', self.helper)
        (self.repo / 'docs').mkdir()
        (self.repo / 'docs/guide.md').write_bytes(b'a')
        (self.repo / 'code').write_bytes(b'a')
        self.record('passed', 0)

    def record(self, state, code, *, tag=None):
        self.commit()
        child, self.receipt = self.run_suite(tag=tag or state)
        self.assert_state(child, self.receipt, state, code)
        self.sha = self.git('rev-parse', 'HEAD')
        self.tree = self.git('rev-parse', 'HEAD^{tree}')

    def change_byte(self, name):
        (self.repo / name).write_bytes(b'b')
        self.git('commit', '-qam', 'change one byte')

    def check(self, code, message, candidate='HEAD', *, raw=None, env=None):
        self.path.write_text(json.dumps(self.receipt) if raw is None else raw)
        child = subprocess.run([sys.executable, '-B', str(self.helper), str(self.path), candidate],
                               cwd=self.base, env={**self.env, **(env or {})},
                               text=True, capture_output=True, timeout=10)
        self.assertEqual((child.returncode, child.stdout, child.stderr), (code, message + '\n', ''))

    def assert_inherits(self, resolved, candidate='HEAD'):
        self.check(0, f'suite inherited from {self.sha}, tree {self.tree}, candidate {resolved}', candidate)

    def test_different_commit_same_tree_inherits(self):
        self.git('commit', '--allow-empty', '-qm', 'same tree')
        resolved = self.git('rev-parse', 'HEAD')
        self.assertNotEqual(resolved, self.sha)
        self.assert_inherits(resolved)

    def test_same_commit_inherits_after_serial_rerun(self):
        self.fail_once()
        self.record('passed_after_serial_rerun', 0)
        self.assert_inherits(self.sha, self.sha)

    def test_initialized_nested_submodule_inherits(self):
        self.add_submodule(nested=True)
        self.record('passed', 0, tag='initialized')
        self.assertEqual(self.receipt['submodules'], {'complete': True, 'uninitialized': []})
        self.assert_inherits(self.sha)

    def assert_submodule_checkouts(self, guard, empty_passes):
        path = self.add_submodule()
        self.plant('test_a.sh', f'if [ {guard} ]; then bash "../{path}/check.sh"; fi\n')
        self.commit()
        sha, tree = self.git('rev-parse', 'HEAD'), self.git('rev-parse', 'HEAD^{tree}')
        module = self.repo / path
        for tag in ('initialized', 'empty', 'absent', 'restored'):
            with self.subTest(checkout=tag):
                if tag == 'empty':
                    self.git('submodule', 'deinit', '-q', '--', path)
                    self.assertEqual(list(module.iterdir()), [])
                elif tag == 'absent':
                    module.rmdir()
                elif tag == 'restored':
                    self.git('-c', 'protocol.file.allow=always', 'submodule', 'update', '--init', '--', path)
                child, self.receipt = self.run_suite(tag)
                passed = tag == 'absent' or (tag == 'empty' and empty_passes)
                self.assert_state(child, self.receipt, 'passed' if passed else 'failed', int(not passed))
                self.assertEqual((self.receipt['sha'], self.receipt['tree']), (sha, tree))
                if tag in ('empty', 'absent'):
                    self.assertEqual(self.receipt['submodules'], {'complete': False, 'uninitialized': [path]})
                    self.check(1, f'refused: uninitialized submodules: {[path]!r}')
                else:
                    self.assertEqual(self.receipt['submodules'], {'complete': True, 'uninitialized': []})
                    self.check(1, 'refused: not green')

    def test_submodule_directory_guard(self):
        self.assert_submodule_checkouts('-d "../a module"', empty_passes=False)

    def test_submodule_file_guard(self):
        self.assert_submodule_checkouts('-f "../a module/check.sh"', empty_passes=True)

    def test_missing_submodules_field_is_refused(self):
        del self.receipt['submodules']
        self.check(1, 'refused: missing submodules field')

    def test_incomplete_submodules_are_refused(self):
        self.receipt['submodules'] = {'complete': False, 'uninitialized': ['a module/inner', 'other']}
        self.check(1, "refused: uninitialized submodules: ['a module/inner', 'other']")
        self.receipt['submodules']['uninitialized'] = []
        self.check(1, 'refused: incomplete submodule check')

    def test_invalid_submodules_field_is_refused(self):
        for modules in (None, [], {}, {'complete': 1, 'uninitialized': []}, {'complete': True},
                        {'complete': True, 'uninitialized': 'path'}, {'complete': False, 'uninitialized': [1]}):
            with self.subTest(submodules=modules):
                self.receipt['submodules'] = modules
                self.check(1, 'refused: invalid submodules field')
        self.receipt['submodules'] = {'complete': True, 'uninitialized': ['a module']}
        self.check(1, 'refused: inconsistent submodules field')

    def test_git_overrides_pointing_elsewhere(self):
        other = self.copy_repo()
        self.change_byte('code')
        self.check(1, 'refused: GIT_DIR must be unset', env={
            'GIT_DIR': str(other / '.git'), 'GIT_WORK_TREE': str(other)})

    def test_empty_git_overrides_are_refused(self):
        for key in GIT_OVERRIDES:
            with self.subTest(key=key):
                self.check(1, f'refused: {key} must be unset', env={key: ''})

    def test_ambiguous_branch_and_tag(self):
        self.git('tag', 'release')
        self.change_byte('code')
        self.git('branch', 'release')
        self.git('config', 'core.warnAmbiguousRefs', 'false')
        self.check(1, 'refused: ambiguous ref release', 'release')
        self.assert_inherits(self.sha, 'refs/tags/release')
        self.check(1, 'refused: candidate tree differs', 'refs/heads/release')

    def test_annotated_tag_is_not_a_tested_commit(self):
        self.git('tag', '-a', 'annotated', '-m', 'tested')
        self.assert_inherits(self.sha, 'annotated')
        self.receipt['sha'] = self.git('rev-parse', 'refs/tags/annotated')
        self.assertNotEqual(self.receipt['sha'], self.sha)
        self.check(1, 'refused: tested sha is not a commit')

    def test_failed_receipt_with_only_state_flipped(self):
        self.plant('test_a.sh', 'exit 1\n')
        self.record('failed', 1)
        self.receipt['state'] = 'passed'
        self.check(1, 'refused: not green')

    def test_recovered_receipt_missing_attempts(self):
        self.fail_once()
        self.record('passed_after_serial_rerun', 0)
        del self.receipt['attempts']['test_a.sh']
        self.check(1, 'refused: not green')

    def test_file_removed_from_both_shards_and_attempts(self):
        shard = self.receipt['shards'].pop()
        name, = shard['files']
        del self.receipt['attempts'][name]
        self.check(1, 'refused: not green')

    def test_green_decision_parity(self):
        files = ['test_a.sh', 'test_b.sh']
        for state in ('passed', 'passed_after_serial_rerun'):
            if state == 'passed_after_serial_rerun':
                self.fail_once()
                self.record(state, 0)
            original = self.receipt
            self.assertTrue(is_green(original, files))
            self.assert_inherits(self.sha)
            defects = [
                ('state', 'passed_with_warnings'), ('schema_version', True),
                ('not_attempted', ['test_b.sh']), ('shards', []), ('attempts', {}),
                ('shards/1/log', original['shards'][0]['log']),
                ('proposal_ids', ['invalid']), ('first_pass_failures', ['test_b.sh']),
                ('shards/0/exit_code', 2), ('shards/0/files', ['test_a.sh', 'test_a.sh']),
                ('attempts/test_b.sh/0/cleanup_ok', False), ('attempts/test_b.sh/0/deadline', 0),
                ('attempts/test_b.sh/0/phase', 'serial'), ('attempts/test_b.sh/0/elapsed_seconds', -1),
                ('attempts/test_b.sh/0/file', 'test_a.sh'), ('attempts/test_b.sh/0/log', 'wrong'),
            ]
            if state == 'passed_after_serial_rerun':
                defects.extend([('state', 'passed'), ('recovered', {}), ('rerun_logs', {}),
                                ('attempts/test_a.sh/1/outcome', 'FAIL'), ('attempts/test_a.sh/1/deadline', 5)])
            for path, value in defects:
                with self.subTest(state=state, path=path, value=value):
                    self.receipt = deepcopy(original)
                    target = self.receipt
                    *keys, field = path.split('/')
                    for key in keys:
                        target = target[int(key) if isinstance(target, list) else key]
                    target[field] = value
                    self.assertFalse(is_green(self.receipt, files))
                    self.check(1, 'refused: not green')

    def test_one_byte_change_is_refused(self):
        self.change_byte('code')
        self.check(1, 'refused: candidate tree differs')

    def test_docs_only_change_is_refused(self):
        self.change_byte('docs/guide.md')
        self.check(1, 'refused: candidate tree differs')

    def test_local_replacement_cannot_hide_a_changed_tree(self):
        self.change_byte('code')
        self.git('replace', 'HEAD', self.sha)
        self.assertEqual(self.git('rev-parse', 'HEAD^{tree}'), self.tree)
        self.check(1, 'refused: candidate tree differs')

    def test_forged_tree_matches_only_the_candidate(self):
        self.change_byte('code')
        self.receipt['tree'] = self.git('rev-parse', 'HEAD^{tree}')
        self.check(1, 'refused: receipt tree does not match its own commit')

    def test_negative_control_swap_only_the_tested_sha(self):
        # A candidate-only check would give the same answer for both receipts.
        self.change_byte('code')
        self.assert_inherits(self.sha, self.sha)
        self.receipt['sha'] = self.git('rev-parse', 'HEAD')
        self.check(1, 'refused: receipt tree does not match its own commit', self.sha)

    def test_non_green_states_are_refused(self):
        for state in ('failed', 'invalid', 'cancelled', 'unknown', 'green', 'passed_after_serial_rerun', None):
            with self.subTest(state=state):
                self.receipt['state'] = state
                self.check(1, 'refused: not green')

    def test_legacy_receipt_without_tree_is_refused(self):
        del self.receipt['tree']
        self.check(1, 'refused: missing tree')

    def test_invalid_receipt_is_refused(self):
        duplicate = '{"state": "failed", ' + json.dumps(self.receipt)[1:]
        for raw in ('{', '[]', duplicate):
            with self.subTest(raw=raw):
                self.check(1, 'refused: invalid receipt', raw=raw)

    def test_invalid_object_ids_are_refused(self):
        for field in ('sha', 'tree'):
            original = self.receipt[field]
            for value in (original[:12], 'g' * 40, 42):
                with self.subTest(field=field, value=value):
                    self.receipt[field] = value
                    self.check(1, f'refused: invalid {field}')
            self.receipt[field] = original

    def test_unknown_refs_and_non_commits_are_refused(self):
        for candidate in ('missing', '--help', self.tree):
            with self.subTest(candidate=candidate):
                self.check(1, 'refused: unknown ref', candidate)
        self.receipt['sha'] = '0' * 40
        self.check(1, 'refused: unknown ref')
        self.receipt['sha'] = self.tree
        self.check(1, 'refused: tested sha is not a commit')


if __name__ == '__main__':
    unittest.main()
