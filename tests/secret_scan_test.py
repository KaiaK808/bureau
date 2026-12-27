"""Real Git branch diffs and base-controlled secret exceptions; offline fixtures."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from publication_fixture import private_git_homes
from secret_rules_test import fake_keys, load
from process_helpers import product_environment


class SecretScanTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='bureau-secret-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        self.env = {**product_environment(), **private_git_homes(self.root), 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1',
                    'GIT_CEILING_DIRECTORIES': str(self.root), 'GIT_AUTHOR_NAME': 'Fixture',
                    'GIT_COMMITTER_NAME': 'Fixture', 'GIT_AUTHOR_EMAIL': 'fixture@example.invalid',
                    'GIT_COMMITTER_EMAIL': 'fixture@example.invalid', 'PYTHONDONTWRITEBYTECODE': '1'}
        # Use Git's own executable when available, avoiding platform launchers
        # for the many short, real Git reads in large-range fixtures.
        core = Path(subprocess.check_output(['git', '--exec-path'], env=self.env,
                                           text=True, timeout=15).strip())
        if (core / 'git').is_file() and os.access(core / 'git', os.X_OK):
            self.env['PATH'] = str(core) + os.pathsep + self.env.get('PATH', os.defpath)
        self.m = load()
        self.key = fake_keys()[0][1]
        self.git('init', '-qb', 'main')
        self.write('source.txt', 'safe\n')
        self.commit()
        self.base = self.head
        self.git('checkout', '-qb', 'work')

    def git(self, *args, input=None):
        return subprocess.check_output(['git', '-c', 'maintenance.auto=false', '-c', 'gc.auto=0',
                                       '-C', str(self.repo), *args], env=self.env,
                                       text=True, input=input, stderr=subprocess.DEVNULL, timeout=15).strip()

    def write(self, name, content):
        target = self.repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)

    def commit(self):
        self.git('add', '.')
        self.git('commit', '-qm', 'test: secret scan fixture')
        self.head = self.git('rev-parse', 'HEAD')

    def measure(self, **kw):
        with patch.dict(os.environ, self.env, clear=True):
            return self.m.measure(self.repo, self.base, self.head, **kw)

    def commit_files(self, files=None, *, missing_count=0):
        """One tree and commit for many flat paths, reusing identical blobs."""
        entries = [self.git('ls-tree', self.base)]
        blobs = {}
        for name, content in (files or {}).items():
            if content not in blobs:
                blobs[content] = self.git('hash-object', '-w', '--stdin', input=content)
            entries.append('100644 blob ' + blobs[content] + '\t' + name)
        entries.extend('100644 blob ' + 'f' * 40 + '\tfile-' + str(index).zfill(4) + '.txt'
                       for index in range(missing_count))
        tree = self.git('mktree', '--missing', input='\n'.join(entries) + '\n')
        self.head = self.git('commit-tree', tree, '-p', self.base, '-m', 'test: large-range scan fixture')

    def test_more_than_200_clean_files_are_measured(self):
        self.commit_files({f'file-{index:04d}.txt': 'ordinary addition\n' for index in range(450)})
        result = self.measure()
        self.assertEqual(result['status'], 'measured', 'large clean range was not measured')
        self.assertEqual(result['findings_count'], 0)
        self.assertFalse(result['blocking'])

    def test_secret_only_in_last_file_is_masked_and_blocks(self):
        files = {f'file-{index:04d}.txt': 'ordinary addition\n' for index in range(450)}
        files['file-0449.txt'] = self.key + '\n'
        self.commit_files(files)
        process = subprocess.run(['python3', '-I', '-B', self.m.__file__, '--repo', str(self.repo),
                                  '--base', self.base, '--head', self.head], env=self.env,
                                 capture_output=True, text=True, timeout=25)
        self.assertEqual(process.returncode, 0, process.stderr)
        result = json.loads(process.stdout)
        self.assertEqual((result['status'], result['findings_count'], result['blocking']),
                         ('measured', 1, True), 'last file secret was missed')
        self.assertEqual(result['findings'], [dict(file='file-0449.txt', line=1,
                         rule_id='aws-access-key-id', value='[REDACTED]', locator=self.locator('file-0449.txt'))])
        self.assertNotIn(self.key, process.stdout + process.stderr)

    def test_total_file_bound_precedes_every_blob_read(self):
        # ls-tree can enumerate this commit, but any content read would fail.
        self.commit_files(missing_count=5001)
        with patch.object(self.m.scan, 'blob', wraps=self.m.scan.blob) as blob:
            result = self.measure()
        self.assertEqual((result['status'], result['blocking']), ('not_measured', True))
        self.assertEqual(result['reason'], 'changed files exceed the secret scan limit',
                         'total file guard did not reject before content reads')
        self.assertEqual(result['findings'], [])
        self.assertEqual((result['findings_count'], result['findings_omitted'], result['findings_suppressed']),
                         (0, 0, 0))
        blob.assert_not_called()

    def test_counts_cap_and_metadata_redaction_are_global_across_whole_range(self):
        suppressed_value = 'aB3dE6gH9jK2mN5pQ8sT1vW4yZ7'
        omitted_value = suppressed_value[::-1]
        early_only_value = 'cD4fG7iJ0lM3oP6rS9uV2xY5zA8'
        suppressed_names = [f'file-{index:04d}.txt' for index in (10, 210, 410)]
        rows = [dict(id='generic-secret-assignment', file=name, owner='security-team',
                     reason='Approved synthetic fixture', expires='2099-01-01') for name in suppressed_names]
        self.write(self.m.EXCEPTIONS, json.dumps(rows))
        self.commit()
        self.base = self.head
        files = {f'file-{index:04d}.txt': 'ordinary addition\n' for index in range(450)}
        for start in (0, 200, 400):
            for index in range(start, start + 10):
                files[f'file-{index:04d}.txt'] = self.key + '\n'
        early_name = 'file-0000-' + suppressed_value + '-' + omitted_value + '.txt'
        files[early_name] = files.pop('file-0000.txt')
        # Only an early addition detects this value; later metadata has no rule context.
        files['file-0001.txt'] = 'password=' + early_only_value + '\n'
        late_name = 'file-0200-' + early_only_value + '.txt'
        files[late_name] = files.pop('file-0200.txt')
        for name in suppressed_names:
            files[name] = 'password=' + suppressed_value + '\n'
        files['file-0449.txt'] = 'password=' + omitted_value + '\n'
        self.assertLess(sorted(files).index('file-0001.txt'), 200)
        self.assertGreaterEqual(sorted(files).index(late_name), 200)
        self.commit_files(files)
        result = self.measure()
        self.assertEqual((result['status'], result['blocking']), ('measured', True))
        self.assertEqual((len(result['findings']), result['findings_count'], result['findings_omitted'],
                          result['findings_suppressed']), (20, 31, 11, 3), 'range counters were reset')
        self.assertEqual(result['findings'][0]['file'], 'file-0000-[REDACTED]-[REDACTED].txt',
                         'later detections did not protect earlier metadata')
        self.assertEqual(result['findings'][0]['locator'], self.locator(early_name))
        self.assertEqual(result['findings'][10]['file'], 'file-0200-[REDACTED].txt',
                         'early-only detection did not protect later metadata')
        self.assertEqual(result['findings'][10]['locator'], self.locator(late_name))
        for value in (self.key, suppressed_value, omitted_value, early_only_value):
            self.assertNotIn(value, json.dumps(result))

    def locator(self, name):
        return dict(blob=self.git('rev-parse', self.head + ':' + name),
                    path_sha256=hashlib.sha256(name.encode()).hexdigest()[:16])

    def test_added_key_is_masked_and_same_diff_without_key_is_clean(self):
        self.write('source.txt', 'safe\n' + self.key + '\n')
        self.commit()
        result = self.measure()
        self.assertEqual(result['status'], 'measured')
        self.assertTrue(result['blocking'])
        self.assertEqual(result['findings'], [dict(file='source.txt', line=2,
                         rule_id='aws-access-key-id', value='[REDACTED]', locator=self.locator('source.txt'))])
        self.assertNotIn(self.key, json.dumps(result))
        self.write('source.txt', 'safe\nordinary addition\n')
        self.commit()
        control = self.measure()
        self.assertEqual(control['status'], 'measured')
        self.assertFalse(control['blocking'])
        self.assertEqual(control['findings_count'], 0)

    def test_existing_key_and_deleted_key_do_not_block(self):
        self.git('checkout', '-q', 'main')
        self.write('source.txt', self.key + '\nkeep\n')
        self.commit()
        self.base = self.head
        self.git('checkout', '-B', 'work', 'main')
        self.write('source.txt', self.key + '\nkeep\nnew ordinary line\n')
        self.commit()
        self.assertFalse(self.measure()['blocking'])
        self.write('source.txt', 'keep\n')
        self.commit()
        self.assertFalse(self.measure()['blocking'])

    def assert_deletion_measures_clean(self, name):
        self.commit()
        self.base = self.head
        self.git('checkout', '-B', 'work', 'main')
        (self.repo / name).unlink()
        self.commit()
        result = self.measure()
        self.assertEqual(result['status'], 'measured', 'deletion left the scan unmeasured')
        self.assertFalse(result['blocking'])
        self.assertEqual(result['findings_count'], 0)

    def test_deleted_file_over_one_mib_measures_clean(self):
        self.git('checkout', '-q', 'main')
        self.write('large.txt', 'x' * (1024 * 1024 + 1))
        self.assertGreater((self.repo / 'large.txt').stat().st_size, 1024 * 1024)
        self.assert_deletion_measures_clean('large.txt')

    def test_deleted_symlink_measures_clean(self):
        self.git('checkout', '-q', 'main')
        (self.repo / 'link').symlink_to('source.txt')
        self.assert_deletion_measures_clean('link')

    def test_credential_filename_is_masked_in_findings_and_cli_stdout(self):
        name = self.key + '.txt'
        self.write(name, self.key + '\n')
        self.commit()
        result = self.measure()
        self.assertEqual((result['status'], result['blocking']), ('measured', True))
        self.assertEqual(result['findings'], [dict(file='[REDACTED].txt', line=1,
                         rule_id='aws-access-key-id', value='[REDACTED]', locator=self.locator(name))])
        process = subprocess.run(['python3', '-I', '-B', self.m.__file__, '--repo', str(self.repo),
                                  '--base', self.base, '--head', self.head], env=self.env,
                                 capture_output=True, text=True, timeout=15)
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertEqual(json.loads(process.stdout), result)
        self.assertNotIn(self.key, process.stdout + process.stderr)

    def test_uses_merge_base_and_literal_paths(self):
        name = 'nested/space [literal].txt'
        self.git('checkout', '-q', 'main')
        self.write('base-only.txt', self.key + '\n')
        # The target independently gained this same key after the fork. It is
        # still a branch addition, even though a base-tip diff would hide it.
        self.write(name, 'safe\n' + self.key + '\n')
        self.commit()
        self.base = self.head
        self.git('checkout', '-q', 'work')
        self.write(name, 'safe\n' + self.key + '\n')
        self.commit()
        result = self.measure()
        self.assertEqual(result['status'], 'measured')
        self.assertEqual([(f['file'], f['line']) for f in result['findings']], [(name, 2)])

    def test_base_exception_future_passes_and_expired_blocks(self):
        self.git('checkout', '-q', 'main')
        now = datetime.now(timezone.utc)
        rows = [dict(id='aws-access-key-id', file='source.txt', owner='security-team',
                     reason='Approved fixture', expires=(now + timedelta(hours=1)).isoformat())]
        self.write(self.m.EXCEPTIONS, json.dumps(rows))
        self.commit()
        self.base = self.head
        self.git('checkout', '-B', 'work', 'main')
        self.write('source.txt', self.key + '\n')
        self.commit()
        active = self.measure(now=now)
        self.assertEqual(active['status'], 'measured')
        self.assertFalse(active['blocking'])
        self.assertEqual(active['findings_suppressed'], 1)
        expired = self.measure(now=now + timedelta(hours=2))
        self.assertEqual(expired['status'], 'measured')
        self.assertTrue(expired['blocking'])
        self.assertEqual(expired['findings_suppressed'], 0)

    def test_head_exception_cannot_suppress_itself(self):
        rows = [dict(id='aws-access-key-id', owner='security-team', reason='Head proposal', expires='2099-01-01')]
        self.write(self.m.EXCEPTIONS, json.dumps(rows))
        self.write('source.txt', self.key + '\n')
        self.commit()
        result = self.measure()
        self.assertTrue(result['blocking'])
        self.assertEqual(result['findings_suppressed'], 0)

    def test_exception_requires_owner_reason_expiry_and_exact_selectors(self):
        valid = dict(id='aws-access-key-id', owner='security-team', reason='Fixture', expires='2099-01-01')
        invalid = [{k: v for k, v in valid.items() if k != missing} for missing in ('owner', 'reason', 'expires')]
        invalid += [dict(valid, expires='invalid'), dict(valid, id='*'), dict(valid, kind='coverage', file='source.txt')]
        for row in invalid:
            with self.subTest(fields=sorted(row)):
                self.write(self.m.EXCEPTIONS, json.dumps([row]))
                self.commit()
                self.base = self.head
                self.assertEqual(self.measure()['status'], 'not_measured')
                self.assertTrue(self.measure()['blocking'])

    def test_unreadable_or_malformed_diff_and_scanner_failure_are_not_measured(self):
        self.write('source.txt', self.key + '\n')
        self.commit()
        original = self.m.scan.git
        for mode in ('unreadable', 'malformed', 'empty', 'scanner'):
            def fail(repo, *args):
                if args[0] == 'diff' and '--name-only' not in args:
                    if mode == 'unreadable':
                        raise subprocess.CalledProcessError(128, ['git', 'diff'], output=self.key.encode())
                    return b'' if mode == 'empty' else b'not a patch\n'
                return original(repo, *args)
            target = patch.object(self.m, 'rule_ids', side_effect=ValueError(self.key)) if mode == 'scanner' else patch.object(self.m.scan, 'git', side_effect=fail)
            with self.subTest(mode=mode), target:
                result = self.measure()
                self.assertEqual(result['status'], 'not_measured')
                self.assertTrue(result['blocking'])
                self.assertNotIn(self.key, json.dumps(result))

    def test_finding_budget_and_file_limit_never_turn_findings_green(self):
        self.write('source.txt', (self.key + '\n') * 25)
        self.commit()
        result = self.measure()
        self.assertTrue(result['blocking'])
        self.assertEqual((len(result['findings']), result['findings_omitted']), (20, 5))
        with patch.object(self.m, 'MAX_BYTES', 4):
            result = self.measure()
        self.assertEqual(result['status'], 'not_measured')
        self.assertTrue(result['blocking'])


if __name__ == '__main__':
    unittest.main()
