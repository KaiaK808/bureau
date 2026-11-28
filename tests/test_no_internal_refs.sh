#!/bin/bash
# Check the whole published text tree, with test fixtures limited to full-line comments.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
python3 -B - "$ROOT" <<'PY'
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(sys.argv.pop()).resolve()
spec = importlib.util.spec_from_file_location('preflight', ROOT/'scripts/release_preflight.py')
preflight = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preflight)
SECRETS = preflight.load_secrets()
EMPTY = {kind: [] for kind in ('name', 'host', 'key', 'dir')}
KEY = 'EXP-'  # Build synthetic fixtures without literal private keys.
TOKEN = 'gh' + 'p_' + 'aB3cD4' * 6


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='bureau-preflight-')
        self.addCleanup(self.temp.cleanup)
        self.scratch = Path(self.temp.name)
        self.repo = self.scratch/'repository with spaces'
        # Disable maintenance and legacy auto-gc for every fixture Git child,
        # including scanner children, without changing the source Git config.
        self.env = dict(os.environ, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_CONFIG_COUNT='3', GIT_CONFIG_KEY_0='maintenance.auto', GIT_CONFIG_VALUE_0='false',
                        GIT_CONFIG_KEY_1='gc.auto', GIT_CONFIG_VALUE_1='0',
                        GIT_CONFIG_KEY_2='receive.autogc', GIT_CONFIG_VALUE_2='false',
                        GIT_AUTHOR_NAME='Release Fixture', GIT_COMMITTER_NAME='Release Fixture',
                        GIT_AUTHOR_EMAIL='fixture@example.invalid', GIT_COMMITTER_EMAIL='fixture@example.invalid',
                        PYTHONDONTWRITEBYTECODE='1')
        self.git('init', '--template=', '-q', str(self.repo), outside=True)
        self.matcher = preflight.Matcher(EMPTY, SECRETS)

    def git(self, *args, outside=False):
        command = ['git'] if outside else ['git', '-C', str(self.repo)]
        return subprocess.run(command+list(args), check=True, capture_output=True, text=True,
                              env=self.env, timeout=10).stdout.strip()

    def write(self, name, data):
        path = self.repo/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode())
        return path

    def scan(self, expected=0, *args, script=None):
        result = subprocess.run([sys.executable, '-B', str(script or ROOT/'scripts/release_preflight.py'),
                                 '--repo', str(self.repo), *args], capture_output=True, text=True,
                                env=self.env, timeout=30)
        self.assertEqual(expected, result.returncode, result.stdout+result.stderr)
        self.assertNotIn('Traceback', result.stdout+result.stderr)
        return result.stdout+result.stderr

    def commit(self):
        self.git('add', '-A')
        self.git('-c', 'commit.gpgSign=false', 'commit', '-qm', 'fixture')
        return self.git('rev-parse', 'HEAD')

    def test_matcher_self_check(self):
        lines = ['# provenance '+KEY+str(1), '  # indented comment '+KEY+str(7),
                 '\t# Python comment '+KEY+str(19), 'ISSUE="'+KEY+str(7)+'"',
                 '{"identifier":"'+KEY+str(910)+'"}', '# example TEAM-123',
                 'echo "TEAM-123"', '# EXP- is a prefix; EXP-example has no digit']
        for comments_only, expected in ((False, [1, 2, 3, 4, 5]), (True, [1, 2, 3])):
            found = [n for n, line in enumerate(lines, 1) if self.matcher.matches(line, comments_only)]
            self.assertEqual(expected, found)
        self.assertTrue(self.matcher.matches(KEY.lower()+str(2)))
        self.assertFalse(self.matcher.matches('prefix'+KEY+str(2)))

    def test_generic_paths_and_hostnames(self):
        username = 'private' + 'fixture'
        for prefix, separator in (('/Users/', '/'), ('/home/', '/'), ('C:'+chr(92)+'Users'+chr(92), chr(92))):
            with self.subTest(prefix=prefix):
                positive = prefix+username+separator+'project'
                self.assertIn(('local-path', positive), self.matcher.matches(positive))
                self.assertIn(('local-path', positive), self.matcher.matches('file://'+positive))
                for placeholder in preflight.PLACEHOLDERS:
                    self.assertEqual([], self.matcher.matches(prefix+placeholder+separator+'project'))
        self.assertEqual([], self.matcher.matches('~/ordinary/project'))
        for suffix in ('ts'+'.net', 'local', 'internal', 'lan', 'home'+'.arpa'):
            host = 'fixture.'+suffix
            for text in ('https://'+host+'/path', '//'+host, 'user@'+host, 'ssh '+host, host+':8080'):
                with self.subTest(text=text):
                    self.assertIn(('private-hostname', host), self.matcher.matches(text))
            for label in ('build-host', 'host7'):
                self.assertIn(('private-hostname', label+'.'+suffix), self.matcher.matches(label+'.'+suffix))
            self.assertEqual([], self.matcher.matches(host+'.example.invalid'))
        for neutral in ('localhost', '127.0.0.1', '::1', '192.0.2.1', '198.51.100.2', '203.0.113.3',
                        '2001:db8::1', 'example.invalid'):
            self.assertEqual([], self.matcher.matches(neutral))

    def test_attributes_and_strict_hosts(self):
        for text in ('args.local', 'self.local', 'x.internal', 'inputs.local()',
                     'admission.admit(args.issue, args.branch, args.local, args.continuation)',
                     'value = self.local;', 'call(x.internal)', '{x.internal: value}'):
            with self.subTest(text=text):
                self.assertEqual([], self.matcher.matches(text))
        tailnet = 'fixture.'+'ts.net'
        self.assertIn(('private-hostname', tailnet), self.matcher.matches('value = '+tailnet+';'))
        # An explicitly configured host remains strict even in attribute syntax.
        matcher = preflight.Matcher(dict(EMPTY, host=['x.internal']), SECRETS)
        self.assertIn(('private-hostname', 'x.internal'), matcher.matches('call(x.internal)'))

    def test_secret_table_and_no_values_in_output(self):
        samples = ['AK'+'IA'+'A'*16, TOKEN, 'sk-'+'ant-api03-'+'a'*90, 'sk-'+'proj-'+'a'*60,
                   'xox'+'b-'+'1'*10+'-'+'2'*10+'-'+'a'*24, 'sk_'+'live_'+'a'*24,
                   'AI'+'za'+'a'*35, '-----BEGIN '+'PRIVATE KEY-----',
                   'password='+'aB3!cD4@eF5#gH6$iJ7%kL8^mN9&']
        self.assertEqual(set(rule for rule, _, _ in SECRETS.SECRET_RULES),
                         {rule for sample in samples for rule, value in self.matcher.matches(sample) if value is None})
        for sample in samples:
            self.write('templates/value.txt', sample)
            output = self.scan(1)
            self.assertNotIn(sample, output)
            self.assertIn('templates/value.txt:1:', output)
        for neutral in ('password=example', 'gh'+'p_short', '-----BEGIN '+'PUBLIC KEY-----'):
            self.assertEqual([], self.matcher.matches(neutral))
        # A credential used as a filename must not escape through the locator.
        self.write('templates/'+TOKEN, TOKEN)
        output = self.scan(1)
        self.assertNotIn(TOKEN, output)
        self.assertIn('[REDACTED]:1: github-token', output)

    def test_private_terms_configuration_and_boundaries(self):
        person = ' '.join(('Jane', 'Example'))
        host = 'privatefixture'+'.example.invalid'
        directory = 'private'+'notes'
        terms = self.scratch/'private-terms.txt'
        terms.write_text('name:'+person+'\nhost:'+host+'\nkey:PRIV\ndir:'+directory+'\n')
        text = '\n'.join((person.lower(), host.upper(), 'PRIV-'+str(42), '~/'+directory+'/draft'))
        self.write('docs/example.md', text)
        self.assertIn('private terms were not configured', self.scan())
        output = self.scan(1, '--private-terms', str(terms))
        self.assertNotIn('not configured', output)
        for rule in ('personal-name', 'private-hostname', 'ticket-key', 'local-path'):
            self.assertIn(rule, output)
        matcher = preflight.Matcher(preflight.private_terms(terms, self.repo), SECRETS)
        for neutral in ('x'+person, person+'son', 'x'+host, 'xPRIV-'+str(42), '~/'+directory+'ish',
                        '~/'+directory+'-public', '~/ordinary', 'PRIV-example'):
            self.assertEqual([], matcher.matches(neutral))
        inside = self.write('private-terms.txt', 'name:'+person)
        self.scan(2, '--private-terms', str(inside))
        link = self.scratch/'linked-terms'
        link.symlink_to(inside)
        self.scan(2, '--private-terms', str(link))
        for invalid in ('name:', 'unknown:'+person, 'key:bad-key', 'dir:a/b'):
            terms.write_text(invalid)
            self.assertNotIn(person, self.scan(2, '--private-terms', str(terms)))
        self.scan(2, '--private-terms', str(self.scratch/'absent'))

    def test_working_inventory_and_scopes(self):
        self.write('.gitignore', '__pycache__/\n*.pyc\nignored-tracked.txt\n')
        tracked = self.write('templates/ignored-tracked.txt', 'clean baseline\n')
        self.git('add', '-f', '.gitignore', 'templates/ignored-tracked.txt')
        self.write('templates/__pycache__/x.pyc', KEY+str(1234))
        self.scan()
        print('PASS reference inventory skips ignored bytecode')
        name = 'templates/new file\nwith spaces.txt'
        untracked = self.write(name, KEY+str(1234))
        self.assertIn(name, self.scan(1))
        untracked.unlink()
        print('PASS reference inventory catches untracked non-ignored files (NUL-safe names)')
        tracked.write_text(KEY+str(1234))
        self.assertIn(str(tracked.relative_to(self.repo)), self.scan(1))
        tracked.write_text('clean baseline\n')
        print('PASS reference inventory scans tracked files even when ignored')
        for name in ('templates/nested/a.txt', 'CHANGELOG.md', 'changes/nested/a.md', 'AGENTS.md',
                     'README.md', 'SECURITY.md', 'CONTRIBUTING.md', 'docs/new.md', 'references/new.md'):
            path = self.write(name, KEY+str(1234))
            self.assertIn(name, self.scan(1))
            path.unlink()
        test = self.write('tests/new.py', 'ISSUE="'+KEY+str(1234)+'"\n'+TOKEN)
        self.scan()
        test.write_text('  # '+KEY+str(1234)+'\n# '+TOKEN)
        output = self.scan(1)
        self.assertIn('tests/new.py:1: ticket-key', output)
        self.assertIn('tests/new.py:2: github-token', output)
        test.unlink()
        tracked.unlink()
        self.scan()
        print('PASS reference inventory preserves the test-comment policy, including secrets')

    def test_whole_tree_scope_in_both_modes(self):
        names = ('scripts/fixture.py', '.github/workflows/fixture.yml', 'SKILL.md', 'NOTICE',
                 '.env.example', 'docs/site/fixture.html', 'docs/nested/fixture.md', 'docs/fixture.txt',
                 'references/nested/fixture.md', 'arbitrary/nested/fixture.txt', 'other.md', '.arbitrary')
        for name in names:
            self.write(name, KEY+str(1234)+'\n'+TOKEN+'\n')
        working = self.scan(1)
        ref = self.commit()
        released = self.scan(1, '--ref', ref)
        for output in (working, released):
            self.assertNotIn(TOKEN, output)
            for name in names:
                self.assertIn(name+':1: ticket-key', output)
                self.assertIn(name+':2: github-token', output)
        print('PASS whole-tree scope covers formerly excluded files in working and release modes')

    def test_test_comment_policy_for_every_rule_in_both_modes(self):
        person = 'Jane Example'
        terms = self.scratch/'private-terms.txt'
        terms.write_text('name:'+person+'\n')
        samples = (KEY+str(1234), '/Users/privatefixture/project', 'https://fixture.'+'local', person, TOKEN)
        self.write('tests/nested/fixture.py', '\n'.join('value = "'+s+'"' for s in samples))
        self.scan(0, '--private-terms', str(terms))
        self.scan(0, '--private-terms', str(terms), '--ref', self.commit())
        self.write('tests/nested/fixture.py', '\n'.join('  # '+s for s in samples))
        working = self.scan(1, '--private-terms', str(terms))
        released = self.scan(1, '--private-terms', str(terms), '--ref', self.commit())
        for output in (working, released):
            self.assertNotIn(TOKEN, output)
            for n, rule in enumerate(('ticket-key', 'local-path', 'private-hostname', 'personal-name', 'github-token'), 1):
                self.assertIn('tests/nested/fixture.py:'+str(n)+': '+rule, output)

    def test_release_tag_and_secret_negative_control(self):
        self.write('templates/tagged.txt', TOKEN)
        self.write('templates/binary.bin', b'\x00'+TOKEN.encode())
        self.write('tests/fixture.py', 'value="'+TOKEN+'"')
        bad = self.commit()
        self.git('-c', 'tag.gpgSign=false', 'tag', '-a', 'candidate', '-m', 'fixture', bad)
        self.write('templates/tagged.txt', 'clean\n')
        self.write('docs/large.md', 'a'*(1024*1024+1)+'\nclean\n')
        clean = self.commit()
        # Dirty and untracked text cannot affect either immutable scan.
        self.write('templates/tagged.txt', KEY+str(1234))
        self.write('templates/untracked.txt', KEY+str(1234))
        for ref in (bad, 'candidate'):
            output = self.scan(1, '--ref', ref)
            self.assertIn('templates/tagged.txt:1: github-token', output)
            self.assertNotIn(TOKEN, output)
            self.assertNotIn('ticket-key', output)
            self.assertIn('1 binary files skipped', output)
        output = self.scan(0, '--ref', clean)
        self.assertIn('1 files over 1 MiB scanned in full', output)
        # Local replacement objects must not substitute clean text for the tag.
        self.git('replace', bad, clean)
        self.assertIn('templates/tagged.txt:1: github-token', self.scan(1, '--ref', 'candidate'))
        self.git('replace', '-d', bad)
        self.write('docs/large.md', 'a'*(1024*1024+1)+'\n'+TOKEN)
        large_hit = self.commit()
        self.assertIn('docs/large.md:2: github-token', self.scan(1, '--ref', large_hit))
        self.scan(2, '--ref', 'missing-ref')
        self.scan(2, '--ref', '--bad-option')
        # Mutate only a scratch copy of the shared table, leaving the scanner intact.
        mutant = self.scratch/'mutant'
        for name in ('scripts/release_preflight.py', 'scripts/release-preflight-exceptions.json',
                     'templates/scripts/bureau-secrets.py', 'templates/scripts/bureau-scan.py'):
            target = mutant/name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT/name, target)
        secret_file = mutant/'templates/scripts/bureau-secrets.py'
        secret_file.write_text(secret_file.read_text()+'\nSECRET_RULES = ()\n')
        output = self.scan(0, '--ref', 'candidate', script=mutant/'scripts/release_preflight.py')
        # The same tagged-tree assertion must fail when secret detection is disabled.
        with self.assertRaises(AssertionError):
            self.assertIn('templates/tagged.txt:1: github-token', output)
        print('PASS negative control: tagged-tree secret assertion fails with SECRET_RULES disabled (exit 0)')

    def test_attributes_need_no_exception_and_hosts_still_fail(self):
        self.write('templates/scripts/bureau-admission.py',
                   'admission.admit(args.issue, args.branch, args.local, args.continuation)\n')
        self.assertIn('0 exact exceptions', self.scan())
        self.write('templates/scripts/bureau-admission.py', 'https://fixture.'+'local\n')
        self.assertIn('private-hostname', self.scan(1))

    def test_symlinks_are_text_not_external_reads(self):
        outside = self.scratch/('outside-'+KEY+str(1234))
        outside.write_text(TOKEN)
        link = self.repo/'templates/link'
        link.parent.mkdir()
        link.symlink_to(outside)
        output = self.scan(1)
        self.assertIn('ticket-key', output)
        self.assertNotIn('github-token', output)
        ref = self.commit()
        self.assertIn('ticket-key', self.scan(1, '--ref', ref))

    def test_git_and_usage_errors(self):
        self.scan(2, '--unknown-option')
        result = subprocess.run([sys.executable, '-B', str(ROOT/'scripts/release_preflight.py'),
                                 '--repo', str(self.scratch)], capture_output=True, text=True,
                                env=self.env, timeout=15)
        self.assertEqual(2, result.returncode)
        self.assertNotIn('Traceback', result.stderr)


suite = unittest.defaultTestLoader.loadTestsFromTestCase(PreflightTests)
if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
    sys.exit(1)
result = subprocess.run([sys.executable, '-B', str(ROOT/'scripts/release_preflight.py'), '--repo', str(ROOT)],
                        timeout=60)
if result.returncode:
    sys.exit(result.returncode)
print('PASS no internal references or secrets in the whole working text tree (test comments only)')
assert not (ROOT/'docs/2026-09-25-drift-inventar.md').exists(), 'internal drift inventory still exists'
print('PASS internal drift inventory is absent')
PY
