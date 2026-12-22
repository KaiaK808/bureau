"""Exercise full-suite inheritance against commits in a private Git repository."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import git_maintenance

HELPER = Path(__file__).resolve().parents[1] / 'scripts/suite_inherit.py'


class InheritTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='suite-inherit-')
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / 'repo'
        self.repo.mkdir()
        self.path = Path(temp.name) / 'receipt.json'
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        self.env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, **git_maintenance.OFF_ENV)
        self.git('init', '-q', '--template=')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        (self.repo / 'docs').mkdir()
        (self.repo / 'docs/guide.md').write_bytes(b'a')
        (self.repo / 'code').write_bytes(b'a')
        self.git('add', '.')
        self.git('commit', '-qm', 'tested')
        self.sha = self.git('rev-parse', 'HEAD')
        self.tree = self.git('rev-parse', 'HEAD^{tree}')
        self.receipt = dict(schema_version=1, state='passed', sha=self.sha, tree=self.tree)

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, env=self.env, check=True,
                              text=True, capture_output=True, timeout=5).stdout.strip()

    def change_byte(self, name):
        (self.repo / name).write_bytes(b'b')
        self.git('commit', '-qam', 'change one byte')

    def check(self, code, message, candidate='HEAD', *, raw=None):
        self.path.write_text(json.dumps(self.receipt) if raw is None else raw)
        child = subprocess.run([sys.executable, '-B', str(HELPER), str(self.path), candidate],
                               cwd=self.repo, env=self.env, text=True, capture_output=True, timeout=10)
        self.assertEqual((child.returncode, child.stdout, child.stderr), (code, message + '\n', ''))

    def test_different_commit_same_tree_inherits(self):
        self.git('commit', '--allow-empty', '-qm', 'same tree')
        self.assertNotEqual(self.git('rev-parse', 'HEAD'), self.sha)
        self.check(0, f'suite inherited from {self.sha}, tree {self.tree}')

    def test_same_commit_inherits_after_serial_rerun(self):
        self.receipt['state'] = 'passed_after_serial_rerun'
        self.check(0, f'suite inherited from {self.sha}, tree {self.tree}', self.sha)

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
        self.check(0, f'suite inherited from {self.sha}, tree {self.tree}', self.sha)
        self.receipt['sha'] = self.git('rev-parse', 'HEAD')
        self.check(1, 'refused: receipt tree does not match its own commit', self.sha)

    def test_non_green_states_are_refused(self):
        for state in ('failed', 'invalid', 'cancelled', 'unknown', None):
            with self.subTest(state=state):
                self.receipt['state'] = state
                self.check(1, 'refused: not green')

    def test_legacy_receipt_without_tree_is_refused(self):
        del self.receipt['tree']
        self.check(1, 'refused: missing tree')

    def test_invalid_receipt_is_refused(self):
        for raw in ('{', '[]'):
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
        for sha in ('0' * 40, self.tree):
            with self.subTest(sha=sha):
                self.receipt['sha'] = sha
                self.check(1, 'refused: unknown ref')


if __name__ == '__main__':
    unittest.main()
