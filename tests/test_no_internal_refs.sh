#!/bin/bash
# Check the whole published text tree, with test fixtures limited to full-line comments.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
"${PYTHON:-python3}" -B - "$ROOT" "$@" <<'PY'
import contextlib
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import zlib
from unittest import mock

ROOT = Path(sys.argv.pop(1)).resolve()
spec = importlib.util.spec_from_file_location('preflight', ROOT/'scripts/release_preflight.py')
preflight = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preflight)
SECRETS = preflight.load_secrets()
EMPTY = {kind: [] for kind in ('name', 'host', 'key', 'dir')}
KEY = 'EXP-'  # Build synthetic fixtures without literal private keys.
TOKEN = 'gh' + 'p_' + 'aB3cD4' * 6
SECRET_SAMPLES = ['AK'+'IA'+'A'*16, TOKEN, 'sk-'+'ant-api03-'+'a'*90, 'sk-'+'proj-'+'a'*60,
                  'xox'+'b-'+'1'*10+'-'+'2'*10+'-'+'a'*24, 'sk_'+'live_'+'a'*24,
                  'AI'+'za'+'a'*35, '-----BEGIN '+'PRIVATE KEY-----',
                  'password='+'aB3!cD4@eF5#gH6$iJ7%kL8^mN9&']


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='bureau-preflight-')
        self.addCleanup(self.temp.cleanup)
        self.scratch = Path(self.temp.name).resolve()
        self.repo = self.scratch/'repository with spaces'
        # Disable maintenance and legacy auto-gc for every fixture Git child,
        # including scanner children, without changing the source Git config.
        self.env = dict(os.environ, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                        HOME=str(self.scratch), XDG_CONFIG_HOME=str(self.scratch/'xdg'),
                        GIT_CONFIG_COUNT='3', GIT_CONFIG_KEY_0='maintenance.auto', GIT_CONFIG_VALUE_0='false',
                        GIT_CONFIG_KEY_1='gc.auto', GIT_CONFIG_VALUE_1='0',
                        GIT_CONFIG_KEY_2='receive.autogc', GIT_CONFIG_VALUE_2='false',
                        GIT_AUTHOR_NAME='Release Fixture', GIT_COMMITTER_NAME='Release Fixture',
                        GIT_AUTHOR_EMAIL='fixture@example.invalid', GIT_COMMITTER_EMAIL='fixture@example.invalid',
                        PYTHONDONTWRITEBYTECODE='1')
        self.git('init', '--template=', '-q', str(self.repo), outside=True)
        self.matcher = preflight.Matcher(EMPTY, SECRETS)

    def git(self, *args, outside=False, data=None):
        command = ['git'] if outside else ['git', '-C', str(self.repo)]
        return subprocess.run(command+list(args), input=data, check=True, capture_output=True, text=True,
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
            # Dots delimit references too, even within a longer dotted string.
            self.assertIn(('private-hostname', host), self.matcher.matches('https://'+host+'.example.invalid'))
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
        samples = SECRET_SAMPLES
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
                        '~/ordinary', 'PRIV-example'):
            self.assertEqual([], matcher.matches(neutral))
        self.assertIn(('local-path', '~/'+directory), matcher.matches('~/'+directory+'-public'))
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

    def test_later_secret_masks_earlier_and_other_file_findings(self):
        secret = 'aB3!cD4@eF5#gH6$iJ7%kL8^mN9&'
        self.write('docs/'+secret+'.txt', KEY+str(1234)+'\npassword='+secret)
        self.write('aaa/'+secret+'.txt', KEY+str(1234))
        for args in ((), ('--ref', self.commit())):
            output = self.scan(1, *args)
            self.assertNotIn(secret, output)
            self.assertIn('aaa/[REDACTED].txt:1: ticket-key', output)
            self.assertIn('docs/[REDACTED].txt:1: ticket-key', output)

    def test_nonsecret_matches_overlapping_secret_spans_are_masked(self):
        fragment = KEY+str(1234)
        secret = 'aB3!'+fragment+'@eF5#gH6$iJ7%kL8^mN9&'
        self.write('docs/overlap.txt', 'password='+secret)
        output = self.scan(1)
        self.assertNotIn(secret, output)
        self.assertNotIn(fragment, output)
        self.assertIn('ticket-key: [REDACTED]', output)
        # Partial intersection: only the secret part of a longer path is hidden.
        home = '/Users/privatefixture/'
        self.write('docs/overlap.txt', home+'password='+secret)
        output = self.scan(1)
        self.assertNotIn(fragment, output)
        self.assertIn('local-path: '+home+'[REDACTED]', output)

    def test_terms_ancestor_markers_and_git_discovery_environment(self):
        other = self.scratch/'other'
        self.git('init', '--template=', '-q', str(other), outside=True)
        terms = other/'nested/terms'
        terms.parent.mkdir()
        terms.write_text('name:Jane Example\n')
        self.env['GIT_CEILING_DIRECTORIES'] = str(other)
        with self.subTest(checkout='ordinary'):
            self.scan(2, '--private-terms', str(terms))
        self.write('clean.txt', 'clean')
        self.commit()
        linked = self.scratch/'linked'
        self.git('worktree', 'add', '-q', '--detach', str(linked))
        linked_terms = linked/'nested/terms'
        linked_terms.parent.mkdir()
        linked_terms.write_text('name:Jane Example\n')
        self.env['GIT_CEILING_DIRECTORIES'] = str(linked)
        with self.subTest(checkout='linked'):
            self.scan(2, '--private-terms', str(linked_terms))
        # Discovery redirection must not select the other (clean) repository.
        self.write('leak.txt', KEY+str(1234))
        self.env.update(GIT_DIR=str(other/'.git'), GIT_WORK_TREE=str(other),
                        GIT_COMMON_DIR=str(other/'.git'))
        self.assertIn('leak.txt:1: ticket-key', self.scan(1))
        with mock.patch.dict(os.environ, self.env, clear=True):
            for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_CEILING_DIRECTORIES'):
                self.assertNotIn(key, preflight.git_env())
        external = self.scratch/'external-terms'
        external.write_text('name:Jane Example')
        original = Path.lstat
        def inaccessible(path, *args, **kwargs):
            if path == self.scratch/'.git':
                raise PermissionError('private marker')
            return original(path, *args, **kwargs)
        with mock.patch.object(Path, 'lstat', inaccessible):
            with self.assertRaises(PermissionError):
                preflight.private_terms(external, self.repo)

    def test_bare_homes_and_placeholder_delimiters(self):
        for prefix in ('/Users/', '/home/', 'C:'+chr(92)+'Users'+chr(92)):
            path = prefix+'privatefixture'
            for left, right in (('', ''), ('"', '"'), ('(', ')'), ('', '\n'), ('', ',')):
                with self.subTest(path=path, right=right):
                    self.assertIn(('local-path', path), self.matcher.matches(left+path+right))
            for placeholder in preflight.PLACEHOLDERS:
                self.assertEqual([], self.matcher.matches('"'+prefix+placeholder+'"'))

    def test_punctuation_boundaries_and_original_self_check(self):
        key = KEY+str(1234)
        host = 'fixture.'+'ts.net'
        home = '/Users/privatefixture/project'
        for value, rule in ((key, 'ticket-key'), (host, 'private-hostname'), (home, 'local-path')):
            for mark in ('_', '*', '__', '**'):
                # Path punctuation remains literal; no wrapper trimming occurs.
                matched = value+mark if rule == 'local-path' else value
                self.assertIn((rule, matched), self.matcher.matches(mark+value+mark))
                self.assertIn((rule, matched), self.matcher.matches('  # '+mark+value+mark, True))
                self.assertEqual([], self.matcher.matches('value="'+mark+value+mark+'"', True))
        for value in ('prefix'+key, '7'+key, key+'suffix', key+'7suffix'):
            self.assertEqual([], self.matcher.matches(value))
        # These used to protect emphasis handling. Underscores are now boundaries.
        for value in ('prefix_'+key, key+'_suffix', 'prefix__'+key+'__suffix'):
            self.assertIn(('ticket-key', key), self.matcher.matches(value))
        # Preserve every original inline self-check and comment-scope guarantee.
        lines = ['# provenance '+KEY+str(1), '  # indented comment '+KEY+str(7),
                 '\t# Python comment '+KEY+str(19), 'ISSUE="'+KEY+str(7)+'"',
                 '{"identifier":"'+KEY+str(910)+'"}', '# example TEAM-123',
                 'echo "TEAM-123"', '# EXP- is a prefix; EXP-example has no digit']
        for comments, expected in ((False, [1, 2, 3, 4, 5]), (True, [1, 2, 3])):
            self.assertEqual(expected, [i for i, line in enumerate(lines, 1)
                                        if self.matcher.matches(line, comments)])

    def test_literal_underscores_in_references_in_both_modes(self):
        terms = self.scratch/'private-terms.txt'
        terms.write_text('dir:_private\nname:_Jane Example_\nhost:_fixture.example.invalid\n')
        matcher = preflight.Matcher(preflight.private_terms(terms, self.repo), SECRETS)
        samples = []
        for prefix, separator in (('/Users/', '/'), ('/home/', '/'),
                                  ('C:'+chr(92)+'Users'+chr(92), chr(92))):
            for user in ('_privatefixture', 'privatefixture_', '_private_fixture_'):
                samples.append(('local-path', prefix+user+separator+'project'))
        samples += [('local-path', '~/_private'), ('local-path', '~/_private/draft'),
                    ('personal-name', '_Jane Example_'),
                    ('private-hostname', '_fixture.example.invalid')]
        lines = []
        for rule, value in samples:
            for mark in ('', '_', '*', '__', '**'):
                line = mark+value+mark
                with self.subTest(line=line):
                    child_path = '/' in value[2:] or chr(92) in value[3:]
                    matched = value+mark if rule == 'local-path' and child_path else value
                    self.assertIn((rule, matched), matcher.matches(line))
                lines.append(line)
        self.write('docs/underscores.md', '\n'.join(lines))
        for args in ((), ('--ref', self.commit())):
            output = self.scan(1, '--private-terms', str(terms), *args)
            for number, line in enumerate(lines, 1):
                self.assertIn('docs/underscores.md:'+str(number)+': ', output, line)
        self.assertEqual([], matcher.matches('~/ordinary/_private/draft'))

    def test_round3_boundary_examples_in_both_modes(self):
        key = KEY+str(1234)
        person = 'Jane Example'
        terms = self.scratch/'private-terms.txt'
        terms.write_text('name:'+person+'\nhost:example.invalid\ndir:privatefixture\nkey:PRIVATE_FIXTURE\n')
        # The seven independent misses in the round-3 review log, then its other
        # asymmetric/nested examples and each configured rule. Keys stay synthetic.
        samples = [
            ('_'+key, 'ticket-key'), (key+'_', 'ticket-key'),
            ('_see '+key+'_', 'ticket-key'), ('**_see '+key+'_**', 'ticket-key'),
            ('_https://fixture.'+'ts.net_', 'private-hostname'),
            ('_/Users/privatefixture', 'local-path'), ('_'+person, 'personal-name'),
            ('**see _'+key+'**_', 'ticket-key'), ('_ssh fixture.'+'internal_', 'private-hostname'),
            ('_example.invalid', 'private-hostname'), ('example.invalid_', 'private-hostname'),
            (person+'_', 'personal-name'), ('_~/privatefixture', 'local-path'),
            ('_PRIVATE_FIXTURE-'+str(42)+'_', 'ticket-key'),
        ]
        self.write('docs/boundaries.md', '\n'.join(text for text, _ in samples))
        for args in ((), ('--ref', self.commit())):
            output = self.scan(1, '--private-terms', str(terms), *args)
            for number, (text, rule) in enumerate(samples, 1):
                with self.subTest(mode=args, text=text):
                    self.assertIn('docs/boundaries.md:'+str(number)+': '+rule, output)

    def test_ascii_alnum_boundaries_for_every_rule(self):
        matcher = preflight.Matcher(dict(EMPTY, name=['Jane Example'], host=['example.invalid'],
                                         key=['PRIVATE_FIXTURE'], dir=['privatefixture']), SECRETS)
        samples = [('ticket-key', KEY+str(1234)), ('ticket-key', 'PRIVATE_FIXTURE-'+str(42)),
                   ('personal-name', 'Jane Example'), ('private-hostname', 'example.invalid'),
                   ('private-hostname', 'fixture.'+'ts.net'), ('local-path', '~/privatefixture'),
                   ('github-token', TOKEN)]
        for rule, value in samples:
            for delimiter in ('_', '*', '-', '/', '.', ':', '!', 'é', 'İ', 'ı', 'ſ', 'K'):
                with self.subTest(rule=rule, delimiter=delimiter):
                    self.assertTrue(any(found == rule for found, _ in matcher.matches(delimiter+value+delimiter)))
            for text in ('a'+value, '7'+value, value+'a', value+'7'):
                # Generic hosts can absorb an alphanumeric prefix into the host;
                # only the complete reference, not that substring, may be found.
                if rule == 'github-token':
                    self.assertNotIn((rule, None), matcher.matches(text))
                else:
                    self.assertNotIn((rule, value), matcher.matches(text))
        # Body case folding stays Unicode-aware while boundaries stay ASCII-only.
        unicode_matcher = preflight.Matcher(dict(EMPTY, name=['Jäne Éxample']), SECRETS)
        self.assertIn(('personal-name', 'jäne éxample'), unicode_matcher.matches('_jäne éxample_'))
        with self.subTest(host='strict suffix before a generic suffix'):
            self.assertIn(('private-hostname', 'fixture.'+'ts.net'),
                          matcher.matches('fixture.'+'ts.net.internal'))
        for sample in SECRET_SAMPLES:
            expected = SECRETS.rule_ids(sample)
            for delimiter in ('_', '*', '-', '/', '.', ':', '!', 'İ'):
                with self.subTest(secret_rule=expected, delimiter=delimiter):
                    self.assertEqual(expected, SECRETS.rule_ids(delimiter+sample+delimiter))

    def test_linear_scaling(self):
        matcher = preflight.Matcher(dict(EMPTY, name=['Jane Example'], host=['example.invalid'],
                                         key=['PRIVATE_FIXTURE'], dir=['privatefixture']), SECRETS)

        class GrowthExceeded(Exception):
            pass

        def exceeded(signum, frame):
            raise GrowthExceeded('64 KiB exceeded 16 times the 8 KiB CPU work')

        def measure(text, repeats):
            start = time.process_time()
            for _ in range(repeats):
                matcher.matches(text)
            return time.process_time()-start

        # CPU time excludes host scheduling delays. Calibrate the small batch so
        # timer granularity/call overhead is insignificant; compare equal batches.
        # A relative CPU timer also bounds the old quadratic engine on 64 KiB.
        for name, unit in (('stars', '*'), ('underscores', '_'), ('mixed', '*__**_'),
                           ('dotted', 'a.'), ('hosts', '//a.ts.net '), ('suffixes', 'a.ts.net.local.')):
            small = (unit*(8192//len(unit)+1))[:8192]
            large = (unit*(65536//len(unit)+1))[:65536]
            repeats, small_cpu = 1, 0.0
            while small_cpu < 0.02:
                small_cpu = measure(small, repeats)
                if small_cpu < 0.02:
                    repeats *= 2
            previous = signal.signal(signal.SIGPROF, exceeded)
            try:
                signal.setitimer(signal.ITIMER_PROF, small_cpu*16)
                large_cpu = measure(large, repeats)
            except GrowthExceeded as error:
                self.fail(name+': '+str(error))
            finally:
                signal.setitimer(signal.ITIMER_PROF, 0)
                signal.signal(signal.SIGPROF, previous)
            ratio = large_cpu/small_cpu
            print('SCALING {}: 8 KiB={:.6f}s CPU; 64 KiB={:.6f}s CPU; ratio={:.2f}; repeats={}'
                  .format(name, small_cpu/repeats, large_cpu/repeats, ratio, repeats), flush=True)
            self.assertLess(ratio, 16, name+' grew faster than linear tolerance (8x input)')

    def test_working_inventory_skips_embedded_checkout_directory(self):
        self.write('clean.txt', 'clean\n')
        nested = self.repo/'nested'
        self.git('init', '--template=', '-q', str(nested), outside=True)
        (nested/'private.txt').write_text(TOKEN+'\n'+KEY+str(1234))
        inventory = self.git('ls-files', '--cached', '--others', '--exclude-standard', '-z')
        self.assertIn('nested/\0', inventory)
        output = self.scan()
        self.assertIn('1 text files', output)
        self.assertNotIn('nested/', output)
        # Even a stale directory record must not follow a replacement symlink.
        shutil.rmtree(nested)
        outside = self.scratch/'outside'
        outside.mkdir()
        (outside/'private.txt').write_text(TOKEN)
        nested.symlink_to(outside, target_is_directory=True)
        with mock.patch.object(preflight, 'git', return_value=b'nested/\0'), \
                mock.patch.object(os, 'stat', side_effect=AssertionError('directory record was inspected')):
            self.assertEqual([], list(preflight.working_files(self.repo)))

    def test_replaced_symlink_ancestor_is_only_link_text(self):
        self.write('d/file', 'clean')
        self.write('d/other', 'clean')
        self.commit()
        shutil.rmtree(self.repo/'d')
        outside = self.scratch/('outside-'+KEY+str(1234))
        outside.mkdir()
        (outside/'file').write_text(TOKEN)
        (outside/'other').write_text(TOKEN)
        (self.repo/'d').symlink_to(outside, target_is_directory=True)
        output = self.scan(1)
        self.assertIn('d:1: ticket-key', output)
        self.assertNotIn('github-token', output)
        self.assertEqual(1, output.count('ticket-key'))

    def test_usage_never_echoes_supplied_values(self):
        for args in (('--unknown-option='+TOKEN,), ('--ref', '--'+TOKEN)):
            output = self.scan(2, *args)
            self.assertNotIn(TOKEN, output)
            self.assertNotIn('usage:', output)
            self.assertIn('Pre-flight error:', output)

    def test_terms_resolution_loop_is_generic_error(self):
        link = self.scratch/'loop'
        link.symlink_to(link)
        output = self.scan(2, '--private-terms', str(link))
        self.assertNotIn(str(link), output)
        # Python 3.9 raises RuntimeError here, even on hosts using a newer Python.
        resolve = Path.resolve
        def loop(path, *args, **kwargs):
            if path == link:
                raise RuntimeError('Symlink loop: '+TOKEN)
            return resolve(path, *args, **kwargs)
        with mock.patch.object(Path, 'resolve', loop), mock.patch.dict(os.environ, self.env, clear=True):
            stdout, stderr = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                self.assertEqual(2, preflight.main(['--repo', str(self.repo), '--private-terms', str(link)]))
            self.assertNotIn(TOKEN, stdout.getvalue()+stderr.getvalue())
            self.assertNotIn('Traceback', stderr.getvalue())

    def test_root_preserves_trailing_space_and_filesystem_bytes(self):
        renamed = self.scratch/'repository with spaces '
        self.repo.rename(renamed)
        self.repo = renamed
        sibling = self.scratch/'repository with spaces'
        self.git('init', '--template=', '-q', str(sibling), outside=True)
        (sibling/'clean.txt').write_text('clean')
        self.write('leak.txt', KEY+str(1234))
        self.assertIn('leak.txt:1: ticket-key', self.scan(1))
        self.assertIn('leak.txt:1: ticket-key', self.scan(1, '--ref', self.commit()))
        # A root containing non-UTF-8 bytes must reach the file reader unchanged.
        root_bytes = os.fsencode(self.scratch)+b'/root-\xff '
        calls = []
        def files(repo):
            calls.append(os.fsencode(repo))
            return iter(())
        with mock.patch.object(preflight, 'git', return_value=root_bytes+b'\n'), \
                mock.patch.object(preflight, 'working_files', files), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, preflight.main(['--repo', str(self.repo)]))
        self.assertEqual([root_bytes], calls)

    def test_release_streams_unique_blobs_and_reports_all_paths(self):
        content = KEY+str(1234)+'\n# '+KEY+str(5678)+'\n'+'x'*(1024*1024)
        for name in ('docs/one', 'docs/two', 'tests/fixture'):
            self.write(name, content)
        ref = self.commit()
        real_run = subprocess.run
        def no_buffered_batch(command, *args, **kwargs):
            self.assertNotIn('cat-file', command, 'expanded tree must not use capture_output')
            return real_run(command, *args, **kwargs)
        # Count the shared matcher's calls on a real streamed Git object.
        # Three lines, one blob, with path-specific test-comment filtering later.
        method = SECRETS.rule_ids
        calls = []
        def counted(line, *args, **kwargs):
            calls.append(len(line))
            return method(line, *args, **kwargs)
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch.object(subprocess, 'run', no_buffered_batch), \
                mock.patch.object(preflight, 'load_secrets', return_value=SECRETS), \
                mock.patch.object(SECRETS, 'rule_ids', counted):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(1, preflight.main(['--repo', str(self.repo), '--ref', ref]))
        self.assertEqual(3, len(calls))
        self.assertIn('docs/one:1: ticket-key', output.getvalue())
        self.assertIn('docs/two:1: ticket-key', output.getvalue())
        self.assertNotIn('tests/fixture:1:', output.getvalue())
        self.assertIn('tests/fixture:2: ticket-key', output.getvalue())
        self.assertIn('3 files over 1 MiB', output.getvalue())

    def test_batch_validation_and_unusual_paths(self):
        names = ('docs/new\nline', 'docs/space name', os.fsdecode(b'docs/byte-\xff'))
        for name in names[:2]:
            self.write(name, 'abc\nnot a batch header\n')
        (self.repo/'link').symlink_to('docs/space name')
        ref = self.commit()
        original = preflight.git
        def unusual_inventory(repo, *args, **kwargs):
            output = original(repo, *args, **kwargs)
            if args[0] == 'ls-tree':
                oid = self.git('rev-parse', ref+':docs/space name').encode()
                output += b'100644 blob '+oid+b'\t'+os.fsencode(names[2])+b'\0'
            return output
        # macOS refuses non-UTF-8 filenames; inject that inventory row while
        # retaining the real Git object reader and every response validation.
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch.object(preflight, 'git', unusual_inventory):
            files = list(preflight.release_files(self.repo, ref))
        flattened = {name: data for group, data in files for name in group}
        self.assertEqual(set(names+('link',)), set(flattened))
        self.assertEqual(b'docs/space name', flattened['link'])
        self.assertEqual(2, len(files))
        oid = b'a'*40
        inventory = b'100644 blob '+oid+b'\tdocs/file\0'
        valid = oid+b' blob 3\nabc\n'
        for response in (b'', oid+b' missing\n', b'b'*40+b' blob 3\nabc\n',
                         oid+b' tree 3\nabc\n', oid+b' blob -1\n', oid+b' blob '+b'9'*100+b'\n',
                         oid+b' blob 3\nab', oid+b' blob 3\nabcX', valid+b'extra'):
            process = mock.MagicMock()
            process.__enter__.return_value = process
            process.stdin = io.BytesIO()
            process.stdout = io.BytesIO(response)
            process.wait.return_value = 0
            process.poll.return_value = 0
            with self.subTest(response=response), \
                    mock.patch.object(preflight, 'git', side_effect=[oid+b'\n', inventory]), \
                    mock.patch.object(subprocess, 'Popen', return_value=process):
                with self.assertRaises(ValueError):
                    list(preflight.release_files(self.repo, ref))

    def test_corrupt_loose_object_size_is_generic_error(self):
        # Git's actual pipe/BufferedReader is essential: BytesIO accepts huge
        # read sizes which raise OverflowError on the real buffered reader.
        for size in (sys.maxsize, sys.maxsize+1):
            raw = b'blob '+str(size).encode()+b'\0x'
            oid = hashlib.sha1(raw).hexdigest()
            path = self.repo/'.git/objects'/oid[:2]/oid[2:]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(zlib.compress(raw))
            tree = self.git('mktree', '--missing', data='100644 blob '+oid+'\tcorrupt.txt\n')
            ref = self.git('commit-tree', tree, data='fixture\n')
            with self.subTest(size=size):
                self.assertEqual(preflight.ERROR+'\n', self.scan(2, '--ref', ref))

    def test_many_paths_request_one_blob_with_bounded_reads(self):
        oid = b'a'*40
        count, data = 10000, b'x'*(2*1024*1024+7)
        inventory = b''.join(b'100644 blob '+oid+b'\tdocs/'+str(i).encode()+b'\0'
                             for i in range(count))
        inventory += b'160000 commit '+b'b'*40+b'\tsubmodule\0'
        requests, reads = [], []
        case = self
        class BoundedStream(io.BytesIO):
            def read(self, size=-1):
                case.assertGreaterEqual(size, 0, 'unbounded response read')
                case.assertLessEqual(size, 1024*1024)
                reads.append(size)
                return super().read(size)
        process = mock.MagicMock()
        process.__enter__.return_value = process
        process.stdin.write.side_effect = requests.append
        process.stdout = BoundedStream(oid+b' blob '+str(len(data)).encode()+b'\n'+data+b'\n')
        process.wait.return_value = process.poll.return_value = 0
        with mock.patch.object(preflight, 'git', side_effect=[oid+b'\n', inventory]), \
                mock.patch.object(subprocess, 'Popen', return_value=process):
            files = list(preflight.release_files(self.repo, 'fixture'))
        self.assertEqual([oid+b'\n'], requests)
        self.assertEqual([1024*1024, 1024*1024, 7, 1, 1], reads)
        self.assertEqual(1, len(files))
        self.assertEqual(count, len(files[0][0]))
        self.assertEqual(data, files[0][1])

    def test_git_and_usage_errors(self):
        self.scan(2, '--unknown-option')
        result = subprocess.run([sys.executable, '-B', str(ROOT/'scripts/release_preflight.py'),
                                 '--repo', str(self.scratch)], capture_output=True, text=True,
                                env=self.env, timeout=15)
        self.assertEqual(2, result.returncode)
        self.assertNotIn('Traceback', result.stderr)


suite = (unittest.defaultTestLoader.loadTestsFromNames(sys.argv[1:], sys.modules[__name__])
         if len(sys.argv) > 1 else unittest.defaultTestLoader.loadTestsFromTestCase(PreflightTests))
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
