"""Protected publication and merge contracts, using only disposable file remotes."""
import importlib.util
import inspect
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from agent_boundary_test import Fixture, SCRIPTS, boundary
from process_helpers import product_environment


GITHUB_PROBES = dict(GH_TOKEN='dummy-gh', GITHUB_TOKEN='dummy-github', GH_ENTERPRISE_TOKEN='abcdef',
                     GITHUB_ENTERPRISE_TOKEN='short', HEADER='Bearer abcdef')
PROBES = dict(GITHUB_PROBES, LINEAR_API_KEY='dummy-linear-key', LINEAR_COPY='x dummy-linear-key',
              BASH_ENV='/dev/null', HERDR_PANE_ID='dummy-pane', KEEP='ordinary')


@contextmanager
def record_git_calls():
    # check_output in the instruction reader also goes through run. Use the
    # nearest Boundary method so nested run and local_read calls stay separate.
    run = subprocess.run
    by_method = {}
    def record(command, *args, **kwargs):
        if Path(command[0]).name == 'git':
            method = next((frame.function for frame in inspect.stack(context=0)
                           if frame.frame.f_globals is vars(boundary) and frame.function in vars(boundary.Boundary)), None)
            by_method.setdefault(method, []).append((command, dict(kwargs['env'])))
        return run(command, *args, **kwargs)
    with patch.object(boundary.subprocess, 'run', side_effect=record) as calls:
        yield calls, by_method


def function(name, file='bureau-config.sh'):
    return re.search(r'^' + name + r'\(\) \{\n.*?^\}', (SCRIPTS / file).read_text(), re.M | re.S).group(0)


def archive_contacted_remote(trace):
    events = [json.loads(line) for line in trace.splitlines()]
    if not any(e['event'] == 'start' for e in events):
        raise ValueError('Missing Git start event')
    return any(e['event'] == 'child_start' and 'git-upload-archive' in e['argv'][0] for e in events)


class ProtectedPathsTests(unittest.TestCase):
    def fixture(self, callback):
        with tempfile.TemporaryDirectory(prefix='protected-paths-') as scratch:
            f = Fixture(scratch)
            with patch.dict(os.environ, f.env, clear=True): callback(f)

    def seed(self, f):
        f.git('checkout', '-q', 'main')
        for name, content in {'LESSONS.md':'Curated.\n', 'CLAUDE.md':'@docs/policy.md\n',
                              'docs/policy.md':'@nested.md\n', 'docs/nested.md':'Trusted.\n'}.items():
            path = f.repo / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(content)
        f.git('add', '-A'); f.git('commit', '-qm', 'test: trusted policy')
        f.git('push', '-q', 'origin', 'main')
        f.base = f.git('rev-parse', 'HEAD')
        f.git('checkout', '-q', 'ticket'); f.git('merge', '--no-edit', 'main')
        f.git('push', '-q', 'origin', 'ticket')

    def test_shared_predicate_and_empty_authorization(self):
        policy = boundary.protected_policy()
        for name in ('LESSONS.md', 'nested/AGENTS.md', 'AGENTS.override.md', '.claude/settings.json',
                     '.agents/skills/task/SKILL.md', '.codex/config.toml', 'scripts/implement-pipeline.sh',
                     'scripts/bureau-stage.md', 'scripts/bureau-boundary.py', 'scripts/bureau-config.sh',
                     'scripts/bureau-review-config.py', 'scripts/bureau-provider.py', 'scripts/bureau-env.sh',
                     'scripts/bureau-merge-review.py',
                     'scripts/merge-pipeline.sh', '.bureau.json', 'claude.md', 'Lessons.md',
                     'nested/aGeNtS.Md', '.Claude/settings.json', '.CODEX/config.toml',
                     '.AGENTS/skills/policy.md', '.MCP.JSON', '.BUREAU-INSTALL.JSON',
                     'Scripts/MERGE-BODY.SH', '.SPECIFY/MEMORY/CONSTITUTION.MD', '.specify', '.specify/memory',
                     '.specify/scripts/bash/create-new-feature.sh'):
            self.assertTrue(policy.sensitive(name), name)
        self.assertTrue(policy.sensitive('docs/nested.md', {'docs/nested.md'}))
        self.assertTrue(policy.sensitive('docs', {'docs/nested.md'}))
        self.assertTrue(policy.sensitive('DOCS/NESTED.md', {'docs/nested.md'}))
        for name in ('proposals/lessons.md', 'templates/scripts/merge-body.sh', 'SPEC.md', '.github/workflows/ci.yml'):
            self.assertFalse(policy.sensitive(name), name)
        self.assertEqual(boundary.authorized_protected_paths('.', '0' * 40), frozenset())

    def test_every_installed_runtime_file_is_protected(self):
        policy = boundary.protected_policy()
        files = [path for path in SCRIPTS.iterdir() if path.is_file()]
        self.assertTrue(files)
        for path in files:
            self.assertTrue(policy.sensitive('scripts/' + path.name), path.name)
        self.assertTrue(policy.sensitive('scripts/future-runtime-data.txt'))
        for name in ('scripts/__pycache__/x.cpython-314.pyc', 'Scripts/__pycache__/x.pyc',
                     '.specify/scripts/python/__pycache__/x.pyc',
                     '.claude/skills/task/scripts/__pycache__/x.pyc',
                     '.agents/skills/task/scripts/__pycache__/x.pyc', '.codex/__pycache__/x.pyc'):
            self.assertTrue(policy.sensitive(name), name)

    def test_force_added_caches_and_root_env_hold_publication_and_merge(self):
        for name in ('scripts/__pycache__/x.cpython-314.pyc', 'Scripts/__pycache__/x.pyc',
                     '.specify/scripts/python/__pycache__/x.pyc', '.agents/skills/task/__pycache__/x.pyc',
                     '.env', '.ENV'):
            for gate in ('publish', 'merge', 'index', 'tracked'):
                with self.subTest(path=name, gate=gate):
                    def check(f):
                        path = f.repo / name; path.parent.mkdir(parents=True, exist_ok=True)
                        if gate == 'tracked':
                            path.write_text('Published.\n'); f.git('add', '-f', name)
                            f.git('commit', '-qm', 'test: existing protected path')
                            f.git('push', '-q', 'origin', 'ticket')
                        self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot,
                                                  'preparation' if gate == 'publish' else 'implement'), 0)
                        path.write_text('Untrusted.\n'); f.git('add', '-f', name)
                        if gate in ('index', 'tracked'):
                            self.assertEqual(f.end(), 25); return
                        f.git('commit', '-qm', 'test: force added protected path')
                        head = f.git('rev-parse', 'HEAD')
                        if gate == 'publish':
                            # Exercise the publisher itself without a prior end hold.
                            self.assertEqual(f.b.publish('ticket', 'main', '', head, None), 25)
                            self.assertEqual(f.tip('ticket'), f.base)
                            return
                        f.git('push', '-q', 'origin', 'ticket')
                        pin = f.b.load_pin()
                        boundary.atomic(f.b.publication_record(pin, head), dict(version=1, head=head,
                            base=f.base, ticket=pin['ticket'], destination=boundary.hashlib.sha256(pin['destination'].encode()).hexdigest()))
                        self.assertEqual(boundary.Boundary(f.repo, f.root / 'merge.json').merge_check('ticket', 'main', head), 25)
                    self.fixture(check)

    def test_preparation_reports_hold_and_spec_recovery_preserves_it(self):
        def check(f):
            script = function('bureau_publication_prepare') + '\n' + function('_spec_recovery', 'spec-pipeline.sh') + r'''
set -euo pipefail
_BUREAU_BOUNDARY_SESSION=fixture
_BUREAU_BOUNDARY_OWNER_PID=$$
bureau_boundary_path() { printf '%s\n' "$STATE"; }
bureau_agent_boundary_begin() { return 25; }
bureau_boundary_hold() { printf '%s\n' "$1" >> "$HOLDS"; }
bureau_boundary_session_ending() { :; }
bureau_boundary_session_cleanup() { :; }
bureau_ticket_checkpoint() { echo checkpoint >> "$ROUTING"; }
move_issue() { echo move >> "$ROUTING"; }
post_comment() { echo comment >> "$ROUTING"; }
alert_telegram() { echo alert >> "$ROUTING"; }
ISSUE=fixture
trap _spec_recovery EXIT
bureau_publication_prepare || exit $?
'''
            for stage in ('', 'spec'):
                hold = f.root / 'holds'; routing = f.root / 'routing'
                hold.unlink(missing_ok=True)
                result = subprocess.run(['/bin/bash', '-c', script], cwd=f.repo,
                    env={**f.env, 'STATE':str(f.state), 'HOLDS':str(hold), 'ROUTING':str(routing),
                         'BUREAU_STAGE':stage}, capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 25, result.stderr)
                self.assertEqual(hold.read_text().strip(), stage or 'preparation')
                self.assertFalse(routing.exists())
        self.fixture(check)

    def test_preparation_accepts_only_trusted_merge_or_rebase_layers(self):
        for operation in ('merge', 'rebase'):
            for variant in ('trusted', 'hostile-index', 'hostile-worktree', 'unmerged'):
                with self.subTest(operation=operation, variant=variant):
                    def check(f):
                        self.seed(f)
                        if operation == 'rebase':
                            (f.repo / 'LESSONS.md').write_text('Published branch policy.\n')
                            f.git('add', 'LESSONS.md')
                        (f.repo / 'work.txt').write_text('ticket conflict\n')
                        f.git('add', 'work.txt'); f.git('commit', '-qm', 'test: published ticket')
                        f.git('push', '-q', 'origin', 'ticket')
                        f.git('checkout', '-q', 'main')
                        if operation == 'merge':
                            (f.repo / 'LESSONS.md').write_text('Published base policy.\n')
                            f.git('add', 'LESSONS.md')
                        (f.repo / 'work.txt').write_text('main conflict\n')
                        f.git('add', 'work.txt'); f.git('commit', '-qm', 'test: base advance')
                        f.git('push', '-q', 'origin', 'main'); f.git('checkout', '-q', 'ticket')
                        self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
                        args = ['merge', '--no-commit', '--no-ff', 'main'] if operation == 'merge' else ['rebase', 'main']
                        result = subprocess.run([f.real, *args], cwd=f.repo, env=f.env, capture_output=True, timeout=10)
                        self.assertEqual(result.returncode, 1)
                        if variant.startswith('hostile'):
                            (f.repo / 'LESSONS.md').write_text('Hostile policy.\n')
                            if variant == 'hostile-index': f.git('add', 'LESSONS.md')
                        elif variant == 'unmerged':
                            oid = f.git('rev-parse', 'HEAD:LESSONS.md')
                            f.git('update-index', '--force-remove', 'LESSONS.md')
                            subprocess.run([f.real, 'update-index', '--index-info'], cwd=f.repo, env=f.env,
                                input='100644 ' + oid + ' 2\tLESSONS.md\n100644 ' + oid + ' 3\tLESSONS.md\n',
                                text=True, check=True, timeout=10)
                        self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'),
                                         0 if variant == 'trusted' else 25)
                        if variant == 'trusted':
                            self.assertEqual(f.begin(), 0); self.assertEqual(f.end(), 0)
                    self.fixture(check)

    def test_preparation_checks_bureaus_clean_three_way_merge(self):
        for hostile in (False, True):
            def check(f):
                self.seed(f)
                lines = ['Curated line ' + str(i) + '\n' for i in range(20)]
                f.git('checkout', '-q', 'main'); (f.repo / 'LESSONS.md').write_text(''.join(lines))
                f.git('add', 'LESSONS.md'); f.git('commit', '-qm', 'test: multiline policy')
                f.git('push', '-q', 'origin', 'main'); f.git('checkout', '-q', 'ticket'); f.git('merge', '--no-edit', 'main')
                branch_lines = lines.copy(); branch_lines[0] = 'Published branch curation.\n'
                (f.repo / 'LESSONS.md').write_text(''.join(branch_lines)); (f.repo / 'work.txt').write_text('ticket conflict\n')
                f.git('add', '-A'); f.git('commit', '-qm', 'test: published branch policy'); f.git('push', '-q', 'origin', 'ticket')
                f.git('checkout', '-q', 'main'); base_lines = lines.copy(); base_lines[-1] = 'Published base curation.\n'
                (f.repo / 'LESSONS.md').write_text(''.join(base_lines)); (f.repo / 'work.txt').write_text('base conflict\n')
                f.git('add', '-A'); f.git('commit', '-qm', 'test: base policy'); f.git('push', '-q', 'origin', 'main')
                f.git('checkout', '-q', 'ticket')
                self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
                result = subprocess.run([f.real, 'merge', '--no-commit', '--no-ff', 'main'], cwd=f.repo,
                                        env=f.env, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 1)
                merged = (f.repo / 'LESSONS.md').read_text()
                self.assertIn('Published branch curation.', merged); self.assertIn('Published base curation.', merged)
                if hostile:
                    (f.repo / 'LESSONS.md').write_text(merged + 'Injected policy.\n'); f.git('add', 'LESSONS.md')
                self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 25 if hostile else 0)
            self.fixture(check)

    def test_preparation_uses_only_pinned_builtin_merge_attributes(self):
        cases = [('union', 'overlap', False, 0), ('union', 'overlap', True, 25),
                 ('text', 'separate', False, 0), ('binary', 'separate', False, 25),
                 ('unset', 'separate', False, 25), ('set', 'separate', False, 0),
                 ('custom', 'separate', False, 25), ('named-set', 'separate', False, 25),
                 ('named-unset', 'separate', False, 25), ('named-unspecified', 'separate', False, 25),
                 ('ticket-union', 'overlap', False, 25),
                 ('ticket-custom', 'separate', False, 0)]
        for attribute, layout, hostile, expected in cases:
            with self.subTest(attribute=attribute, layout=layout, hostile=hostile):
                def check(f):
                    self.seed(f)
                    f.git('checkout', '-q', 'main')
                    lines = ['Curated line ' + str(i) + '\n' for i in range(20)]
                    (f.repo / 'LESSONS.md').write_text(''.join(lines))
                    if not attribute.startswith('ticket-'):
                        rule = '-merge' if attribute == 'unset' else 'merge' if attribute == 'set' else 'merge=' + attribute.removeprefix('named-')
                        (f.repo / '.gitattributes').write_text('LESSONS.md ' + rule + '\n')
                    f.git('add', '-A'); f.git('commit', '-qm', 'test: trusted merge attributes')
                    f.git('push', '-q', 'origin', 'main'); f.git('checkout', '-q', 'ticket')
                    f.git('merge', '--no-edit', 'main')
                    left = lines + ['Ticket lesson.\n'] if layout == 'overlap' else ['Ticket lesson.\n'] + lines[1:]
                    (f.repo / 'LESSONS.md').write_text(''.join(left))
                    if attribute.startswith('ticket-'):
                        (f.repo / '.gitattributes').write_text('LESSONS.md merge=' + attribute[7:] + '\n')
                    (f.repo / 'work.txt').write_text('ticket conflict\n')
                    f.git('add', '-A'); f.git('commit', '-qm', 'test: published ticket curation')
                    f.git('push', '-q', 'origin', 'ticket'); f.git('checkout', '-q', 'main')
                    right = lines + ['Main lesson.\n'] if layout == 'overlap' else lines[:-1] + ['Main lesson.\n']
                    (f.repo / 'LESSONS.md').write_text(''.join(right))
                    (f.repo / 'work.txt').write_text('main conflict\n')
                    f.git('add', '-A'); f.git('commit', '-qm', 'test: published main curation')
                    f.git('push', '-q', 'origin', 'main'); f.git('checkout', '-q', 'ticket')
                    self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
                    result = subprocess.run([f.real, 'merge', '--no-commit', '--no-ff', 'main'], cwd=f.repo,
                                            env=f.env, capture_output=True, timeout=10)
                    self.assertEqual(result.returncode, 1)
                    # Stage the composition, even when Git's binary/custom driver
                    # cannot produce it. Only the trusted driver may authorize it.
                    merged = (lines + ['Ticket lesson.\n', 'Main lesson.\n'] if layout == 'overlap'
                              else ['Ticket lesson.\n'] + lines[1:-1] + ['Main lesson.\n'])
                    if hostile: merged += ['Injected lesson.\n']
                    if attribute == 'union' and not hostile:
                        self.assertEqual((f.repo / 'LESSONS.md').read_text(), ''.join(merged))
                    (f.repo / 'LESSONS.md').write_text(''.join(merged)); f.git('add', 'LESSONS.md')
                    self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), expected)
                    if expected == 0:
                        self.assertEqual(f.begin(), 0); self.assertEqual(f.end(), 0)
                self.fixture(check)

    def test_pinned_attribute_macros_and_quoted_patterns_ignore_checkout_overrides(self):
        def check(f):
            f.git('checkout', '-q', 'main')
            (f.repo / '.gitattributes').write_text('[attr]curated merge=union\n"space file" curated\nnested/* merge=text\n')
            nested = f.repo / 'nested'; nested.mkdir()
            (nested / '.gitattributes').write_text('policy merge=binary\n')
            f.git('add', '-A'); f.git('commit', '-qm', 'test: trusted attribute macros')
            f.git('push', '-q', 'origin', 'main'); f.git('checkout', '-q', 'ticket')
            f.git('merge', '--no-edit', 'main'); f.git('push', '-q', 'origin', 'ticket')
            self.assertEqual(f.begin(), 0)
            (f.repo / '.gitattributes').write_text('* merge=custom\n'); f.git('add', '.gitattributes')
            (f.repo / '.gitattributes').write_text('* -merge\n')
            (f.repo / '.git/info/attributes').write_text('* merge=custom\n')
            pin = f.b.load_pin()
            with f.b.history(pin, [pin['paths']['base']]) as context:
                self.assertEqual(f.b.merge_attributes(context, pin, ['space file', 'nested/policy', 'other']),
                                 {'space file':'builtin-union', 'nested/policy':'builtin-binary', 'other':'unspecified'})
        self.fixture(check)

    def test_ambiguous_operation_needs_sides_only_for_dirty_protected_entries(self):
        for operation in ('missing-replay-head', 'multiple-merge-bases'):
            for dirty in (False, True):
                with self.subTest(operation=operation, dirty=dirty):
                    def check(f):
                        self.seed(f)
                        if operation == 'multiple-merge-bases':
                            root = f.git('rev-parse', 'HEAD')
                            a = f.commit('side a'); tree_a = f.git('rev-parse', 'HEAD^{tree}')
                            f.git('reset', '--hard', root)
                            b = f.commit('side b'); tree_b = f.git('rev-parse', 'HEAD^{tree}')
                            x = f.git('commit-tree', tree_a, '-p', a, '-p', b, '-m', 'test: first merge')
                            y = f.git('commit-tree', tree_b, '-p', b, '-p', a, '-m', 'test: second merge')
                            f.git('reset', '--hard', x); f.git('update-ref', 'refs/heads/main', y)
                            f.git('push', '-q', 'origin', 'main', 'ticket')
                            self.assertEqual(len(f.git('merge-base', '--all', x, y).splitlines()), 2)
                        self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
                        if operation == 'missing-replay-head':
                            (f.repo / '.git/rebase-merge').mkdir()
                        else:
                            result = subprocess.run([f.real, 'merge', '--no-commit', '--no-ff', 'main'],
                                cwd=f.repo, env=f.env, capture_output=True, timeout=10)
                            self.assertEqual(result.returncode, 1)
                        if dirty:
                            (f.repo / 'LESSONS.md').write_text('Unresolved protected content.\n')
                            f.git('add', 'LESSONS.md')
                        with patch('sys.stderr', new_callable=io.StringIO) as report:
                            self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 25 if dirty else 0)
                        if dirty:
                            reason = 'REBASE_HEAD' if operation == 'missing-replay-head' else 'merge base'
                            self.assertIn(reason, report.getvalue())
                            self.assertEqual(json.loads(f.state.read_text())['blocked'], 25)
                    self.fixture(check)

    def test_casefolded_runtime_and_constitution_hold_publication_and_merge(self):
        for name in ('scripts/merge-body.sh', 'scripts/ci-skip-markers.txt', 'claude.md',
                     '.Claude/settings.json', '.specify/memory/constitution.md'):
            with self.subTest(path=name):
                def check(f):
                    self.assertEqual(f.begin(), 0)
                    path = f.repo / name; path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text('Untrusted policy.\n')
                    f.git('add', '-A'); f.git('commit', '-qm', 'test: policy edit')
                    head = f.git('rev-parse', 'HEAD')
                    self.assertEqual(f.end(), 25)
                    self.assertEqual(f.tip('ticket'), f.base)
                    # Even a prepublished head with an old publisher's proof cannot merge.
                    f.git('push', '-q', 'origin', 'ticket')
                    pin = json.loads(f.state.read_text())
                    boundary.atomic(f.b.publication_record(pin, head), dict(version=1, head=head,
                        base=f.base, ticket=pin['ticket'], destination=boundary.hashlib.sha256(pin['destination'].encode()).hexdigest()))
                    self.assertEqual(boundary.Boundary(f.repo, f.root / 'merge.json').merge_check('ticket', 'main', head), 25)
                self.fixture(check)

    def test_preparation_reanchors_after_research_checkout_and_rebase(self):
        for flow in ('research-checkout', 'rebase-resolver', 'hostile-before-preparation'):
            with self.subTest(flow=flow):
                def check(f):
                    self.seed(f)
                    old = f.git('rev-parse', 'HEAD')
                    f.git('checkout', '-q', 'main')
                    (f.repo / 'LESSONS.md').write_text('New base policy.\n')
                    f.git('add', 'LESSONS.md'); f.git('commit', '-qm', 'test: base policy advance')
                    f.git('push', '-q', 'origin', 'main')
                    if flow == 'research-checkout':
                        self.assertEqual(f.b.begin('', 'main', '', f.snapshot, 'research'), 0)
                        self.assertEqual(f.end(), 0)
                        f.git('checkout', '-q', 'ticket')
                    else:
                        f.git('checkout', '-q', 'ticket')
                        self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
                        f.git('checkout', '-q', '--detach', 'main')
                    if flow == 'hostile-before-preparation':
                        (f.repo / 'LESSONS.md').write_text('Hostile.\n')
                        f.git('add', 'LESSONS.md'); f.git('commit', '-qm', 'test: unpublished policy')
                    rc = f.b.begin('ticket', 'main', '', f.snapshot, 'preparation')
                    self.assertEqual(rc, 25 if flow == 'hostile-before-preparation' else 0)
                    if rc: return
                    pin = json.loads(f.state.read_text())
                    self.assertEqual(pin['paths']['start'], f.git('rev-parse', 'HEAD'))
                    if flow == 'research-checkout': self.assertEqual(pin['paths']['start'], old)
                    stage = 'spec' if flow == 'research-checkout' else 'conflict_resolver'
                    self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, stage), 0)
                    f.commit('clean stage'); self.assertEqual(f.end(), 0)
                self.fixture(check)
        self.assertIn('bureau_publication_prepare || exit $?', (SCRIPTS / 'bureau-conflicts.py').read_text())

    def test_wrapper_screens_token_bearing_config_parameters(self):
        def check(f):
            f.env.update(GH_TOKEN='dummy-only-header',
                         GIT_CONFIG_PARAMETERS="'core.sshCommand=false' "
                                               "'http.extraHeader=Authorization: Bearer dummy-only-header'")
            # Only the remote command retains the combined parameter string.
            for operation, args, expected in (('ls-remote', ['origin'], 25), ('status', [], 0)):
                with self.subTest(operation=operation):
                    result, events = f.wrapped([operation, *args], operation)
                    self.assertEqual(result.returncode, expected, result.stderr)
                    if expected:
                        self.assertEqual(json.loads(events.read_text())['operation'], operation)
                    else:
                        self.assertEqual(events.read_text(), '')
        self.fixture(check)

    def test_preparation_pins_token_bearing_http_header(self):
        def check(f):
            header = 'Authorization: Bearer dummy-only-header'
            with patch.dict(os.environ, GH_TOKEN='dummy-only-header',
                            GIT_CONFIG_PARAMETERS="'http.extraHeader=" + header + "'"):
                self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
            pin = f.b.load_pin()
            with self.subTest(source='pin'):
                self.assertIn('http.extraheader\n' + header, pin['transport_config'].split('\0'))
            for history in (False, True):
                with self.subTest(source='history' if history else 'publication'):
                    with f.b.transport_context(pin, history=history) as (command, env):
                        self.assertNotIn('GIT_CONFIG_PARAMETERS', env)
                        result = subprocess.run([*command, 'config', '--get-all', 'http.extraHeader'],
                                                cwd=f.repo, env=env, capture_output=True, text=True, timeout=10)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stdout.splitlines(), [header])
        self.fixture(check)

    def test_preparation_publishes_to_pinned_pushurl(self):
        for variant in ('parameters', 'counted', 'pushurl-only', 'config-file'):
            with self.subTest(variant=variant):
                def check(f):
                    publication = f.root / 'publication.git'
                    f.git('init', '-q', '--bare', str(publication))
                    f.git('push', '-q', str(publication), 'main', 'ticket')
                    header = 'Authorization: Bearer dummy-only-header'
                    settings = dict(GH_TOKEN='dummy-only-header',
                                    GIT_CONFIG_PARAMETERS="'remote.origin.pushurl=" + str(publication) + "'")
                    if variant == 'parameters':
                        settings['GIT_CONFIG_PARAMETERS'] += " 'http.extraHeader=" + header + "'"
                    elif variant == 'counted':
                        settings = dict(GH_TOKEN='dummy-only-header', GIT_CONFIG_COUNT='2',
                                        GIT_CONFIG_KEY_0='remote.origin.pushurl', GIT_CONFIG_VALUE_0=str(publication),
                                        GIT_CONFIG_KEY_1='http.extraHeader', GIT_CONFIG_VALUE_1=header)
                    elif variant == 'config-file':
                        override = f.root / 'config-only'
                        f.git('config', '--file', str(override), 'remote.origin.pushurl', str(f.origin))
                        settings['GIT_CONFIG'] = str(override)
                    with patch.dict(os.environ, settings):
                        self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
                    pin = f.b.load_pin()
                    rows = pin['transport_config'].split('\0')
                    self.assertIn('remote.origin.pushurl\n' + str(publication), rows)
                    if variant in ('parameters', 'counted'):
                        self.assertIn('http.extraheader\n' + header, rows)
                    # Publish after the overrides have gone away. Check both bare
                    # repositories directly, without consulting the named remote.
                    head = f.commit('publish to pushurl')
                    self.assertEqual(f.b.publish('ticket', 'main', '', head, None), 0)
                    self.assertEqual((pin['destination'], f.git('--git-dir=' + str(publication), 'rev-parse', 'ticket'),
                                      f.tip('ticket')), (str(publication.resolve()), head, f.base))
                self.fixture(check)

    def test_preparation_pins_only_execution_config_headers(self):
        header = 'Authorization: Bearer dummy-only-header'
        for source, expected in (('GIT_CONFIG', []), ('HOME', [header]), ('GIT_CONFIG_GLOBAL', [header])):
            with self.subTest(source=source):
                def check(f):
                    # The fixture's HOME is private. Git 2.26 reads .gitconfig
                    # there but does not recognize GIT_CONFIG_GLOBAL.
                    config = f.root / ('.gitconfig' if source == 'HOME' else 'headers')
                    f.git('config', '--file', str(config), 'http.extraHeader', header)
                    if source == 'HOME':
                        f.env.pop('GIT_CONFIG_GLOBAL', None)
                    else:
                        f.env[source] = str(config)
                    if source == 'GIT_CONFIG_GLOBAL' and not f.git('config', '--default=', '--get', 'http.extraHeader'):
                        self.skipTest('This Git does not honor GIT_CONFIG_GLOBAL')
                    with patch.dict(os.environ, f.env, clear=True, GH_TOKEN='dummy-only-header'):
                        self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
                    config.unlink()  # Both transports must get the header from the pin alone.
                    pin = f.b.load_pin()
                    for history in (False, True):
                        with self.subTest(history=history), f.b.transport_context(pin, history=history) as (command, env):
                            result = subprocess.run([*command, 'config', '--get-all', 'http.extraHeader'],
                                                    cwd=f.repo, env=env, capture_output=True, text=True, timeout=10)
                            self.assertEqual(result.returncode, 0 if expected else 1, result.stderr)
                            self.assertEqual(result.stdout.splitlines(), expected)
                self.fixture(check)

    def use_linked_worktree(self, f):
        linked = f.root / 'linked tree'
        f.git('checkout', '-q', 'main')
        f.git('worktree', 'add', '-q', str(linked), 'ticket')
        f.repo = linked
        f.b = boundary.Boundary(linked, f.state)

    def test_preparation_accepts_shared_path_configuration(self):
        for variant in ('ordinary', 'sparse', 'linked', 'unprotected-override'):
            with self.subTest(variant=variant):
                def check(f):
                    os.environ.pop('GIT_CONFIG_GLOBAL', None)
                    if variant == 'sparse':
                        f.git('sparse-checkout', 'init', '--cone')
                        self.assertEqual(f.git('config', '--bool', 'core.sparseCheckout'), 'true')
                    elif variant == 'linked':
                        self.use_linked_worktree(f)
                    elif variant == 'unprotected-override':
                        os.environ['GIT_CONFIG_PARAMETERS'] = "'user.name=Override'"
                    (f.repo / 'AGENTS.md').write_text('Local policy.\n')
                    f.git('add', 'AGENTS.md')
                    before = f.b.local_paths([])
                    self.assertIn('work:AGENTS.md', before)
                    self.assertIn('index:AGENTS.md:0', before)
                    self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
                    pin = f.b.load_pin()
                    self.assertEqual(pin['paths']['baseline'], before)
                    if variant == 'unprotected-override':
                        self.assertIn('user.name\nOverride', pin['transport_config'].split('\0'))
                self.fixture(check)

    def assert_protected_config_refused(self, f, **settings):
        with patch.dict(os.environ, settings), self.assertRaises(boundary.BoundaryError) as error:
            f.b.begin('ticket', 'main', '', f.snapshot, 'preparation')
        self.assertEqual(error.exception.code, 24)
        self.assertEqual(str(error.exception), 'Protected path configuration differs from the publication configuration')
        self.assertFalse(f.snapshot.exists())

    def test_preparation_refuses_equivalent_local_configuration(self):
        for override in ('core.sparseCheckout=false', 'core.bare=0', 'core.bare=false', 'CORE.ignoreCASE=TRUE',
                         'core.sparseCheckoutCone=off', 'core.precomposeUnicode=no',
                         'core.excludesFile=~/.config/git/ignore', 'core.worktree=..'):
            with self.subTest(override=override):
                def check(f):
                    # Make the filesystem-dependent init settings deterministic.
                    f.git('config', 'core.ignoreCase', 'true')
                    f.git('config', 'core.precomposeUnicode', 'false')
                    os.environ.pop('XDG_CONFIG_HOME', None)
                    self.assert_protected_config_refused(f, GIT_CONFIG_PARAMETERS="'" + override + "'")
                self.fixture(check)

    def test_preparation_refuses_equivalent_path_spellings(self):
        for variant in ('missing-excludes', 'missing-excludes-case', 'excludes-case',
                        'worktree-case', 'linked-worktree-case'):
            with self.subTest(variant=variant):
                def check(f):
                    if variant == 'linked-worktree-case':
                        self.use_linked_worktree(f)
                    alias = f.repo.with_name(f.repo.name.swapcase())
                    if variant.endswith('-case') and (not alias.exists() or not alias.samefile(f.repo)):
                        self.skipTest('Case-sensitive fixture volume has no case aliases')
                    if variant in ('worktree-case', 'linked-worktree-case'):
                        gitdir = f.git('rev-parse', '--absolute-git-dir')
                        override = 'core.worktree=' + os.path.relpath(alias, gitdir)
                    elif variant == 'excludes-case':
                        (f.repo / 'Global Ignore').write_text('*.tmp\n')
                        self.assertTrue((f.repo / 'global ignore').samefile(f.repo / 'Global Ignore'))
                        f.git('config', 'core.excludesFile', 'Global Ignore')
                        override = 'core.excludesFile=global ignore'
                    else:
                        f.git('config', 'core.excludesFile', './.gitignore.local')
                        name = '.gitignore.local' if variant == 'missing-excludes' else '.GITIGNORE.LOCAL'
                        override = 'core.excludesFile=' + name
                    self.assert_protected_config_refused(f, GIT_CONFIG_PARAMETERS="'" + override + "'")
                self.fixture(check)

    def test_preparation_refuses_excludes_aliases(self):
        for variant, local, override in (('hard-links', 'one.ignore', 'two.ignore'),
                                         ('nfc-nfd', '\u00e0 ignorer', 'a\u0300 ignorer'),
                                         ('empty', '', '.')):
            with self.subTest(variant=variant):
                def check(f):
                    if local:
                        (f.repo / local).touch()
                    if variant == 'hard-links':
                        os.link(f.repo / local, f.repo / override)
                    f.git('config', 'core.excludesFile', local)
                    self.assert_protected_config_refused(f, GIT_CONFIG_PARAMETERS="'core.excludesFile=" + override + "'")
                self.fixture(check)

    def test_preparation_refuses_changed_origin_or_duplicate_setting(self):
        for variant in ('origin', 'duplicate'):
            with self.subTest(variant=variant):
                def check(f):
                    config = f.root / '.gitconfig'
                    f.git('config', '--file', str(config), 'core.bare', 'false')
                    if variant == 'origin':
                        other = f.root / 'other-config'
                        shutil.copyfile(config, other)
                        f.env['GIT_CONFIG_GLOBAL'] = str(other)
                        origin = f.git('config', '--global', '--show-origin', '--get', 'core.bare')
                        if not origin.startswith('file:' + str(other)):
                            self.skipTest('This Git does not honor GIT_CONFIG_GLOBAL')
                        self.assert_protected_config_refused(f, GIT_CONFIG_GLOBAL=str(other))
                    else:
                        os.environ.pop('GIT_CONFIG_GLOBAL', None)
                        self.assert_protected_config_refused(f, GIT_CONFIG_PARAMETERS="'include.path=" + str(config) + "'")
                self.fixture(check)

    def test_preparation_refuses_mismatched_global_settings(self):
        for variant in ('include-order', 'cr-lf', 'local-only'):
            with self.subTest(variant=variant):
                def check(f):
                    local = f.root / '.gitconfig'
                    headers = f.root / 'headers'
                    f.git('config', '--file', str(headers), 'http.extraHeader', 'Bearer dummy-only-header')
                    f.env['GIT_CONFIG_GLOBAL'] = str(headers)
                    if not f.git('config', '--default=', '--get', 'http.extraHeader'):
                        self.skipTest('This Git does not honor GIT_CONFIG_GLOBAL')
                    if variant == 'local-only':
                        f.git('config', '--file', str(local), 'core.ignoreCase', 'true')
                    else:
                        if variant == 'include-order':
                            sources = ('A', 'B')
                            policies = ('one.ignore', 'two.ignore')
                            publication_order, local_order = sources[::-1], sources
                        else:
                            sources = ('source\rfile', 'source\nfile')
                            policies = ('policy\rignore', 'policy\nignore')
                            publication_order, local_order = sources[:1], sources[1:]
                            try:
                                for source, policy in zip(sources, policies):
                                    (f.root / source).touch(exist_ok=False)
                                    (f.repo / policy).touch(exist_ok=False)
                            except OSError as exc:
                                self.skipTest('Fixture volume needs distinct CR and LF names: ' + str(exc))
                        for source, policy in zip(sources, policies):
                            f.git('config', '--file', str(f.root / source), 'core.excludesFile', policy)
                        for config, order in ((headers, publication_order), (local, local_order)):
                            for source in order:
                                f.git('config', '--file', str(config), '--add', 'include.path', source)
                        (f.repo / policies[0]).write_text('')
                        (f.repo / policies[1]).write_text('AGENTS.md\n')
                        (f.repo / 'AGENTS.md').write_text('Local policy.\n')
                        args = ('ls-files', '--others', '--exclude-standard', '--', 'AGENTS.md')
                        self.assertEqual(f.git(*args), 'AGENTS.md')
                        self.assertEqual(f.b.local_read(*args), b'')
                    self.assert_protected_config_refused(f, GIT_CONFIG_GLOBAL=str(headers))
                self.fixture(check)

    def test_preparation_pins_one_publication_listing(self):
        def check(f):
            f.git('config', 'hook.fixture.event', 'pre-push')
            f.git('config', 'fixture.note', 'literal\rvalue')
            pin_env = boundary.config_env()
            expected = subprocess.check_output([f.real, '-C', str(f.repo), 'config', '--null', '--list'],
                                               env=pin_env, timeout=10)
            self.assertIn(b'fixture.note\nliteral\rvalue\0', expected)
            with patch.object(boundary.subprocess, 'run', wraps=subprocess.run) as calls:
                self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
            listings = [call for call in calls.call_args_list
                        if 'config' in call.args[0] and '--list' in call.args[0]]
            publication = [call.args[0][3:] for call in listings if call.kwargs['env'] == pin_env]
            self.assertEqual(publication, [['config', '--null', '--show-origin', '--list']])
            self.assertEqual(len(listings), 2)
            pin = f.b.load_pin()
            self.assertEqual(pin['transport_config'].encode('utf-8'), expected)
            with f.b.transport_context(pin) as (command, env):
                self.assertEqual(subprocess.check_output([*command, 'config', '--get', 'hook.fixture.enabled'],
                                                         env=env, timeout=10), b'false\n')
        self.fixture(check)

    def test_config_listing_shape(self):
        with self.subTest(variant='empty'):
            self.assertEqual(boundary.parse_config_listing(b''), [])
        row = b'file:config\0core.bare\0'
        self.assertEqual(boundary.parse_config_listing(row + b'file:config\0core.bare\n\0'),
                         [(b'file:config', b'core.bare', b''), (b'file:config', b'core.bare', b'\n')])
        for raw in (row + b' ', row + b'file:other\0', row + b'\0', row[:-1], b'\0key\0', b'origin\0\nvalue\0'):
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(boundary.BoundaryError, '^Invalid Git configuration listing$') as error:
                    boundary.parse_config_listing(raw)
                self.assertEqual(error.exception.code, 24)

    def test_preparation_refuses_non_utf8_transport_config(self):
        def check(f):
            with (f.repo / '.git/config').open('ab') as config:
                config.write(b'[fixture]\n\tnote = \xff\n')
            with self.assertRaisesRegex(boundary.BoundaryError, '^Invalid Git configuration listing$') as error:
                f.b.begin('ticket', 'main', '', f.snapshot, 'preparation')
            self.assertEqual(error.exception.code, 24)
            self.assertFalse(f.snapshot.exists())
        self.fixture(check)

    def test_preparation_refuses_split_local_configuration(self):
        for variant in ('common-dir', 'excludes', 'missing-parent', 'sparse', 'worktree'):
            with self.subTest(variant=variant):
                def check(f):
                    if variant == 'common-dir':
                        common = f.root / 'dummy-only-header.git'
                        shutil.copytree(f.repo / '.git', common)
                        settings = dict(GIT_COMMON_DIR=str(common))
                    elif variant == 'sparse':
                        settings = dict(GIT_CONFIG_PARAMETERS="'core.sparseCheckout=true'")
                    elif variant == 'worktree':
                        settings = dict(GIT_CONFIG_PARAMETERS="'core.worktree=.'")
                    else:
                        ignore = f.root / 'ignore'
                        ignore.write_text('AGENTS.md\n')
                        (f.repo / 'AGENTS.md').write_text('Local policy.\n')
                        if variant == 'missing-parent':
                            f.git('config', 'core.excludesFile', str(ignore))
                            ignore = f.root / 'missing/../ignore'
                        settings = dict(GIT_CONFIG_PARAMETERS="'core.excludesFile=" + str(ignore) + "' "
                                        "'http.extraHeader=Authorization: Bearer dummy-only-header'")
                    with patch.dict(os.environ, GH_TOKEN='dummy-only-header', **settings):
                        with self.assertRaises(boundary.BoundaryError) as error:
                            f.b.begin('ticket', 'main', '', f.snapshot, 'preparation')
                    self.assertEqual(error.exception.code, 24)
                    self.assertFalse(f.snapshot.exists())
                self.fixture(check)

    def test_wrapper_allows_remote_config_env_header(self):
        def check(f):
            f.env.update(GH_TOKEN='dummy-only-header', HEADER='Bearer dummy-only-header')
            result, events = f.wrapped(['--config-env=http.extraHeader=HEADER', 'ls-remote', 'origin'])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f.base + '\trefs/heads/main', result.stdout.splitlines())
            self.assertEqual(events.read_text(), '')
        self.fixture(check)

    def test_wrapper_status_after_provider_filters_counted_configuration(self):
        def check(f):
            spec = importlib.util.spec_from_file_location('provider', SCRIPTS / 'bureau-provider.py')
            provider = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(provider)
            f.env.update(GH_TOKEN='dummy-counted-token', GIT_CONFIG_COUNT='2',
                         GIT_CONFIG_KEY_0='http.extraHeader', GIT_CONFIG_VALUE_0='Authorization: Bearer dummy-counted-token',
                         GIT_CONFIG_KEY_1='core.quotepath', GIT_CONFIG_VALUE_1='false')
            f.env = provider.untrusted_env(f.env, 'default', 'codex')
            result, events = f.wrapped(['status'])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(events.read_text(), '')
        self.fixture(check)

    def test_wrapper_screen_ignores_git_config_override(self):
        def check(f):
            override = f.root / 'override.config'
            override.touch()
            f.git('config', 'remote.origin.uploadpack', 'git-upload-pack')
            f.env['GIT_CONFIG'] = str(override)
            denied, events = f.wrapped(['ls-remote', 'origin'], 'blocked')
            self.assertEqual(denied.returncode, 25, denied.stderr)
            self.assertEqual(json.loads(events.read_text())['type'], 'agent_publication_denied')

            del f.env['GIT_CONFIG']
            f.git('config', '--unset', 'remote.origin.uploadpack')
            f.git('config', '--file', str(override), 'remote.origin.uploadpack', 'git-upload-pack')
            f.env['GIT_CONFIG'] = str(override)
            allowed, events = f.wrapped(['ls-remote', 'origin'], 'allowed')
            self.assertEqual(allowed.returncode, 0, allowed.stderr)
            self.assertIn(f.base + '\trefs/heads/main', allowed.stdout.splitlines())
            self.assertEqual(events.read_text(), '')
        self.fixture(check)

    def run_archive(self, f, args):
        # Run the wrapper's exact command and environment against real Git. Keep the agent shim
        # off the bare server's PATH because it separately denies upload-archive--writer.
        with patch.dict(os.environ, GITHUB_PROBES), patch.object(boundary.os, 'execve') as execute:
            boundary.git_wrapper(f.real, f.attempts, {}, ['-C', str(f.repo), 'archive', *args])
        execute.assert_called_once()
        _, command, env = execute.call_args.args
        return subprocess.run(command, cwd=f.repo, env=env, capture_output=True, timeout=10), env

    def test_wrapper_denies_archive_exec(self):
        def check(f):
            remote = '--remote=' + str(f.origin)
            helper = f.repo / 'archive-helper'
            helper.write_text('#!/bin/sh\n: >helper-ran\nexit 1\n')
            helper.chmod(0o700)
            marker = f.repo / 'helper-ran'
            override = ['--prefix', '--exec=./archive-helper', '--remote=origin', 'project/', 'main']
            subprocess.run([f.real, 'archive', *override], cwd=f.repo, env=f.env, capture_output=True, timeout=10)
            self.assertTrue(marker.exists())
            marker.unlink()
            f.env.update(GITHUB_PROBES)
            for index, args in enumerate(([remote, '--exec=git-upload-archive', 'main'],
                                          ['--exec=git-upload-archive', remote, 'main'],
                                          ['--remote', str(f.origin), '--exec', 'git-upload-archive', 'main'],
                                          ['--exec', '--end-of-options', '--remote=origin', 'main'],
                                          ['--exec=x', '--no-exec', 'HEAD'],
                                          ['--exe=x', remote, 'main'], ['HEAD', '--exec=x'],
                                          ['--mtime=2024-01-02T03:04:05Z', '--exec=x', 'HEAD'], override)):
                with self.subTest(args=args):
                    denied, events = f.wrapped(['archive', *args], 'denied-' + str(index))
                    self.assertEqual(denied.returncode, 25, denied.stderr)
                    event = json.loads(events.read_text())
                    self.assertEqual(event['type'], 'agent_publication_denied')
                    self.assertEqual(event['operation'], 'archive')
            self.assertFalse(marker.exists())
            # Even a missed remote and override must fail before Git starts the helper.
            with patch.object(boundary, 'archive_options', return_value=(False, False)):
                blocked, _ = self.run_archive(f, override)
                remote_read, _ = self.run_archive(f, ['--remote=origin', 'main'])
            self.assertNotEqual(blocked.returncode, 0)
            self.assertFalse(marker.exists())
            self.assertNotEqual(remote_read.returncode, 0)
            allowed, events = f.wrapped(['archive', '--format=tar', 'HEAD'], 'local')
            self.assertEqual(allowed.returncode, 0, allowed.stderr)
            self.assertEqual(events.read_text(), '')
        self.fixture(check)

    def test_wrapper_allows_local_archive_mtime_values(self):
        def check(f):
            timestamp = '2024-01-02T03:04:05Z'
            output = f.root / 'a.tar'
            for index, args in enumerate((['--e=' + timestamp], [timestamp, '--output', str(output)])):
                with self.subTest(args=args):
                    allowed, events = f.wrapped(['archive', '--mtime', *args, 'HEAD'], 'mtime-' + str(index))
                    self.assertEqual(allowed.returncode, 0, allowed.stderr)
                    self.assertEqual(events.read_text(), '')
            self.assertGreater(output.stat().st_size, 0)
        self.fixture(check)

    def test_wrapper_allows_local_archive_paths_and_output_values(self):
        def check(f):
            (f.repo / '-usage.txt').write_text('Usage.\n')
            (f.repo / '--exec=notes').write_text('Notes.\n')
            f.git('add', '--', '-usage.txt', '--exec=notes')
            f.git('commit', '-qm', 'test: archive option-shaped paths')
            for index, name in enumerate(('-usage.txt', '--exec=notes')):
                with self.subTest(path=name):
                    allowed, events = f.wrapped(['archive', 'HEAD', '--', name], 'path-' + str(index), text=False)
                    self.assertEqual(allowed.returncode, 0, allowed.stderr)
                    self.assertEqual(events.read_text(), '')
                    self.assertTrue(allowed.stdout)
                    with tarfile.open(fileobj=io.BytesIO(allowed.stdout)) as archive:
                        self.assertEqual(archive.getnames(), [name])
            for index, output in enumerate((str(f.root / '-update.tar'), '-update.tar', '--exec=x')):
                with self.subTest(output=output):
                    allowed, events = f.wrapped(['archive', '--output', output, 'HEAD'], 'output-' + str(index))
                    self.assertEqual(allowed.returncode, 0, allowed.stderr)
                    self.assertEqual(events.read_text(), '')
                    self.assertGreater((f.repo / output).stat().st_size, 0)
        self.fixture(check)

    def test_wrapper_denial_and_helper_discovery_strip_tokens(self):
        def check(f):
            fake = f.root / 'git'
            fake.write_text('#!' + sys.executable + '\n'
                            'import json, os, pathlib, sys\n'
                            'if sys.argv[1] in ("--exec-path", "check-ref-format"):\n'
                            '    seen = {k: os.environ[k] for k in ' + repr(list(PROBES)) + ' if k in os.environ}\n'
                            '    pathlib.Path(__file__).with_name(sys.argv[1]).write_text(json.dumps(seen))\n'
                            'os.execv(' + repr(f.real) + ', sys.argv)\n')
            fake.chmod(0o700)
            f.env.update(PROBES, PATH=str(f.root) + os.pathsep + f.env['PATH'])
            result, events = f.wrapped(['push', 'origin', 'HEAD:refs/heads/ticket'])
            self.assertEqual(result.returncode, 25, result.stderr)
            event = json.loads(events.read_text())
            self.assertEqual(event['type'], 'agent_publication_denied')
            self.assertEqual(event['target_ref'], 'refs/heads/ticket')
            for operation in ('--exec-path', 'check-ref-format'):
                with self.subTest(operation=operation):
                    self.assertEqual(json.loads((f.root / operation).read_text()), {'KEEP': 'ordinary'})
        self.fixture(check)

    def test_trusted_gh_keeps_only_github_tokens(self):
        def check(f):
            def record(args, **kwargs):
                return subprocess.CompletedProcess(args, 0, stdout='{}', stderr='')
            with patch.dict(os.environ, PROBES), patch.object(boundary.subprocess, 'run', side_effect=record) as calls:
                self.assertEqual(f.b.github('api', 'user'), '{}')
            calls.assert_called_once()
            self.assertEqual(calls.call_args.args[0], ['gh', 'api', 'user'])
            env = calls.call_args.kwargs['env']
            self.assertEqual({key: env[key] for key in PROBES if key in env}, dict(GITHUB_PROBES, KEEP='ordinary'))
        self.fixture(check)

    def test_remote_classification_follows_git_spellings(self):
        source = dict(GITHUB_PROBES, KEEP='ordinary')
        remote = ('remote add --fet one url', 'remote add --fetch one url', 'remote add -f one url',
                  'remote add -ft main one url', 'remote add -fmmain one url',
                  'remote set-head --aut origin', 'remote set-head --auto origin', 'remote set-head -a origin',
                  'remote show origin', 'remote update', 'remote prune origin',
                  'archive --remote=origin HEAD', 'archive --remote origin HEAD',
                  'archive --prefix --remote=origin project/ main', 'archive --no-remote --remote=origin HEAD')
        local = ('remote show', 'remote -v show', 'remote show -n origin', 'remote add --no-fetch one url',
                 'remote add one url', 'remote add fetch url', 'remote add -tfoo one url', 'remote add -mfoo one url',
                 'archive HEAD', 'archive --output=x.tar HEAD',
                 'archive HEAD -- --remote=notes', 'archive --output --remote=x HEAD',
                 'archive --prefix --output --remote=notes project/ HEAD',
                 'archive --remote=origin --no-remote HEAD', 'archive --rem=origin HEAD')
        for args in remote + local:
            with self.subTest(args=args):
                env = boundary.process_env(['git', *args.split()], source)
                self.assertEqual(env, source if args in remote else {'KEEP': 'ordinary'})

    def require_archive_transport(self, f):
        version = re.search(r'(\d+)\.(\d+)', f.git('--version'))
        if tuple(map(int, version.groups())) < (2, 50):
            self.skipTest('Archive transport comparison requires Git 2.50 or newer')
        f.git('--git-dir=' + str(f.origin), 'symbolic-ref', 'HEAD', 'refs/heads/main')

    def test_archive_option_separators(self):
        def check(f):
            self.require_archive_transport(f)
            paths = ['--prefix', '--remote=origin', '--exec=notes', '--no-remote']
            for name in paths:
                (f.repo / name).write_text(name)
            f.git('add', '--', *paths)
            f.git('commit', '-qm', 'test: archive paths after option separators')
            f.git('push', '-q', 'origin', 'HEAD:main')
            for separator in ('--', '--end-of-options'):
                for options, names, expected in (([], ['--prefix', '--remote=origin'], {}),
                                                 (['--remote=origin'], ['--no-remote'], GITHUB_PROBES),
                                                 ([], ['--prefix', '--exec=notes'], {})):
                    args = [*options, 'HEAD', separator, *names]
                    with self.subTest(args=args):
                        result, env = self.run_archive(f, args)
                        self.assertEqual({k: env[k] for k in GITHUB_PROBES if k in env}, expected)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        with tarfile.open(fileobj=io.BytesIO(result.stdout)) as archive:
                            self.assertCountEqual(archive.getnames(), names)
        self.fixture(check)

    def test_archive_transport_requires_start(self):
        for trace in ('', '{"event":"version"}'):
            with self.subTest(trace=trace), self.assertRaisesRegex(ValueError, 'Missing Git start event'):
                archive_contacted_remote(trace)

    def test_archive_transport_matches_git(self):
        def check(f):
            self.require_archive_transport(f)
            trace = f.root / 'archive.trace'
            for args in ('--prefix --exec=git-upload-archive --remote=origin project/ main',
                         '--prefix --remote=origin project/ main', '--prefix --output --remote=notes project/ HEAD',
                         '--remote=origin --no-remote HEAD', '--no-remote --remote=origin HEAD',
                         'HEAD -- --remote=notes', 'HEAD -- --exec=notes', '--output --remote=x HEAD',
                         '--remote=origin HEAD', '--remote origin HEAD', '-o --remote=x HEAD',
                         '--remote --end-of-options --no-remote HEAD', '--remote -- --no-remote HEAD',
                         '--remote --end-of-options --remote=origin main', '--remote -- --remote=origin main',
                         '--exec --end-of-options --exec=git-upload-archive --remote=origin main',
                         '--exec -- --exec=git-upload-archive --remote=origin main',
                         '--output --end-of-options --remote=origin main', '--output -- --remote=origin main',
                         '-o --end-of-options --remote=origin main', '-o -- --remote=origin main',
                         '-ofile --remote=origin main', '--output=file --remote=origin main',
                         '-vo file --remote=origin main', '-vo --remote=origin main',
                         '--out --remote=origin main', '--rem=origin HEAD', '--exe=git-upload-archive --remote=origin main',
                         '--prefix --rem=origin HEAD', '--remote=origin --no-rem HEAD',
                         '--no-output --remote=origin main', '--exec=x --no-exec HEAD'):
                with self.subTest(args=args):
                    trace.write_text('')
                    # The remote can reject forwarded options after Git has already connected.
                    subprocess.run([f.real, 'archive', *args.split()], cwd=f.repo, capture_output=True,
                                   env=dict(f.env, GIT_TRACE2_EVENT=str(trace)), timeout=10)
                    contacted = archive_contacted_remote(trace.read_text())
                    self.assertEqual(boundary.archive_options(args.split())[0], contacted)
        self.fixture(check)

    def test_wrapper_executes_with_screened_environment(self):
        def check(f):
            tokens = dict(GH_TOKEN='dummy-only-header', GITHUB_TOKEN='dummy-github',
                          GH_ENTERPRISE_TOKEN='dummy-enterprise', GITHUB_ENTERPRISE_TOKEN='short')
            copies = dict(HEADER='Bearer dummy-only-header', COPY='short',
                          GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='http.extraHeader',
                          GIT_CONFIG_VALUE_0='Bearer dummy-only-header')
            probes = dict(**tokens, **copies, LINEAR_API_KEY='dummy-linear', HERDR_PANE_ID='dummy-pane')
            # Capture only the fixed probes. Delegate discovery and the screen to Git.
            fake = f.root / 'git'
            fake.write_text('#!' + sys.executable + '\n'
                            'import json, os, pathlib, sys\n'
                            'args = sys.argv[1:]\n'
                            'if args != ["--exec-path"]:\n'
                            '    name = "screen" if args[0] == "config" else "execution"\n'
                            '    seen = {k: os.environ[k] for k in ' + repr(list(probes)) + ' if k in os.environ}\n'
                            '    pathlib.Path(name).write_text(json.dumps(seen))\n'
                            '    if name == "execution": sys.exit(0)\n'
                            'os.execv(' + repr(f.real) + ', ["git", *args])\n')
            fake.chmod(0o700)
            f.env.update(probes, PATH=str(f.root) + os.pathsep + f.env['PATH'])
            for operation, args in (('status', []), ('ls-remote', ['origin']),
                                    ('remote-http', ['origin', 'http://example.invalid/repo']),
                                    ('remote-https', ['origin', 'https://example.invalid/repo'])):
                with self.subTest(operation=operation):
                    result, events = f.wrapped([operation, *args], operation, input='')
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(events.read_text(), '')
                    screen = f.repo / 'screen'
                    execution = f.repo / 'execution'
                    self.assertEqual(json.loads(screen.read_text()), copies if operation != 'status' else {})
                    self.assertEqual(json.loads(execution.read_text()), {**tokens, **copies} if operation != 'status' else {})
                    screen.unlink()
                    execution.unlink()
        self.fixture(check)

    def test_preparation_clean_filter_cannot_read_github_tokens(self):
        def check(f):
            self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
            head = f.commit('move head')
            self.assertNotEqual(head, f.b.load_pin()['paths']['start'])
            marker = f.root / 'filter.log'
            probes = dict(GH_TOKEN='dummy-gh-boundary', GITHUB_TOKEN='dummy-github-boundary',
                          GH_ENTERPRISE_TOKEN='dummy-enterprise', GITHUB_ENTERPRISE_TOKEN='short',
                          HEADER='Bearer dummy-gh-boundary', GIT_CONFIG_COUNT='1',
                          GIT_CONFIG_KEY_0='http.extraHeader', GIT_CONFIG_VALUE_0='Bearer dummy-gh-boundary')
            probe = ('{ echo ran; ' + ''.join('echo "' + key + '=${' + key + '-unset}"; ' for key in probes)
                     + '} >> "$PROBE_LOG"; cat')
            result, _ = f.wrapped(['config', 'filter.probe.clean', probe])
            self.assertEqual(result.returncode, 0, result.stderr)
            (f.repo / '.gitattributes').write_text('work.txt filter=probe\n')
            # Force Git to compare content even on filesystems with coarse timestamps.
            os.utime(f.repo / 'work.txt', (1000000000, 1000000000))
            with patch.dict(os.environ, **probes, PROBE_LOG=str(marker)):
                self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
            self.assertTrue(marker.exists(), 'clean filter did not run')
            seen = marker.read_text().splitlines()
            self.assertIn('ran', seen)
            for name in probes:
                with self.subTest(variable=name):
                    self.assertEqual({line for line in seen if line.startswith(name + '=')}, {name + '=unset'})
        self.fixture(check)

    def git_calls(self, calls, expected):
        recorded = [(call.args[0], call.kwargs['env']) for call in calls if Path(call.args[0][0]).name == 'git']
        seen = {boundary.parse_git(command[1:])[0] for command, _ in recorded}
        self.assertFalse(expected - seen, 'missing Git operations ' + repr(expected - seen))
        return recorded

    def assert_git_hardening(self, by_method, methods):
        self.assertFalse(methods - by_method.keys(), 'missing Git calls from ' + repr(methods - by_method.keys()))
        if 'import_stage_commits' in methods:
            reads = {tuple(cmd[-3:-1]) for cmd, _ in by_method['import_stage_commits']}
            self.assertIn(('cat-file', 'commit'), reads)
            self.assertIn(('cat-file', 'tree'), reads)
        for method in methods & {'ensure_paths', 'merge_check'}:
            imports = [cmd for cmd, _ in by_method[method]]
            self.assertTrue(any('ls-tree' in cmd for cmd in imports), method)
            self.assertTrue(any(cmd[-3:-1] == ['cat-file', 'blob'] for cmd in imports), method)
        settings = dict(GIT_CONFIG_SYSTEM=os.devnull, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1',
                        GIT_NO_REPLACE_OBJECTS='1', GIT_NO_LAZY_FETCH='1')
        for method in methods:
            for command, env in by_method[method]:
                with self.subTest(method=method, operation=boundary.parse_git(command[1:])[0]):
                    self.assertEqual({key: env.get(key) for key in settings}, settings)

    @staticmethod
    def fixed_config_read(command):
        operation, args = boundary.parse_git(command[1:])
        return ((operation == 'config' and '--no-replace-objects' not in command) or
                (operation == 'remote' and args == ['get-url', '--push', '--all', 'origin']))

    def assert_git_environment(self, command, env, probes, config_copies=None):
        operation, _ = boundary.parse_git(command[1:])
        expected = {'KEEP': probes['KEEP']}
        checked = probes.keys()
        if self.fixed_config_read(command):
            # config_env strips names only. The preparation test also pins
            # the exact copies needed for the publication configuration.
            if config_copies is None:
                checked = checked - {'HEADER', 'LINEAR_COPY'}
            else:
                expected.update(config_copies)
        elif operation in ('push', 'fetch', 'ls-remote'):
            expected.update(GITHUB_PROBES)
            if 'COPY' in probes: expected['COPY'] = probes['COPY']
        with self.subTest(operation=operation):
            self.assertEqual({key: env[key] for key in checked if key in env}, expected)

    def test_only_remote_preparation_commands_keep_github_tokens(self):
        def check(f):
            f.commit('local commit for import')
            counted = dict(GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='http.extraHeader',
                           GIT_CONFIG_VALUE_0='Bearer dummy-gh')
            probes = dict(GITHUB_PROBES, **counted, COPY='short', KEEP='xshorty')
            with patch.dict(os.environ, probes):
                with patch.object(boundary.subprocess, 'run', wraps=subprocess.run) as calls:
                    self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
            expected = {'config', 'fetch', 'ls-remote', 'remote', 'rev-list', 'cat-file', 'hash-object', 'ls-tree'}
            recorded = self.git_calls(calls.call_args_list, expected)
            copies = dict(counted, HEADER='Bearer abcdef', COPY='short')
            for command, env in recorded:
                self.assert_git_environment(command, env, probes, copies)
        self.fixture(check)

    def test_publication_and_merge_environments_follow_the_remote_rule(self):
        def check(f):
            self.seed(f)
            with patch.dict(os.environ, PROBES):
                with patch.object(boundary.subprocess, 'run', wraps=subprocess.run) as stage:
                    self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
                    self.assertEqual(f.begin(), 0)
                    (f.repo / 'work.txt').write_text('Ordinary change.\n')
                    f.b.run('commit', '-qm', 'test: publish ordinary change', '--', 'work.txt')
                    head = f.b.run('rev-parse', 'HEAD')
                    self.assertEqual(f.end(), 0)
                    self.assertEqual(f.b.publish('ticket', 'main', '', head, None), 0)
                with record_git_calls() as (merge, by_method):
                    self.assertEqual(boundary.Boundary(f.repo, f.root / 'merge.json').merge_check('ticket', 'main', head), 0)
            expected = {'config', 'remote', 'fetch', 'ls-remote', 'commit', 'cat-file', 'push'}
            publication = self.git_calls(stage.call_args_list, expected)
            merging = self.git_calls(merge.call_args_list, {'fetch', 'ls-remote', 'ls-tree'})
            self.assertTrue(any(command[0] == 'git' and 'ls-tree' in command for command, _ in merging))
            self.assert_git_hardening(by_method, {'merge_check'})
            # Fixed configuration reads strip names only, so HEADER and LINEAR_COPY may remain.
            for command, env in publication + merging:
                self.assert_git_environment(command, env, PROBES)
        self.fixture(check)

    def test_short_token_values_keep_boundary_git_settings(self):
        def check(f):
            self.seed(f)
            head = f.commit('import local history')
            store = f.state.with_suffix('.history').resolve()
            grafts = store / 'empty-grafts'
            # Also collide with each history setting so leaving either out of
            # the restoration would lose it. The operator's prompt stays filtered.
            with patch.dict(os.environ, GH_TOKEN='1', TELEGRAM_ALERT_CHAT_ID='1', ONE='1', GIT_TERMINAL_PROMPT='1',
                            LINEAR_API_KEY=str(grafts), TELEGRAM_BOT_TOKEN='refs/bureau-empty-replace/'):
                with record_git_calls() as (calls, by_method):
                    self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
                    self.assertEqual(f.b.publish('ticket', 'main', '', head, None), 0)
                    self.assertEqual(f.b.merge_check('ticket', 'main', head), 0)
            recorded = self.git_calls(calls.call_args_list, {'config', 'remote', 'fetch', 'ls-remote', 'rev-list'})
            methods = {'transport', 'history_read', 'import_stage_commits', 'ensure_paths', 'merge_check'}
            self.assert_git_hardening(by_method, methods)
            private = [call for method in methods for call in by_method[method]]
            history = [(command, env) for command, env in private
                       if boundary.parse_git(command[1:])[0] not in ('ls-remote', 'push')]
            self.assertTrue({'fetch', 'rev-list'} <= {boundary.parse_git(cmd[1:])[0] for cmd, _ in history})
            self.assertTrue(any(cmd[0] == 'git' and '-C' in cmd for cmd, _ in history))
            self.assertTrue(any('ls-remote' in cmd for cmd, _ in private))
            for command, env in private:
                with self.subTest(operation=boundary.parse_git(command[1:])[0]):
                    self.assertFalse('GIT_TERMINAL_PROMPT' in env)
            for command, env in history:
                with self.subTest(operation=boundary.parse_git(command[1:])[0]):
                    self.assertEqual(env.get('GIT_REPLACE_REF_BASE'), 'refs/bureau-empty-replace/')
                    self.assertEqual(env.get('GIT_GRAFT_FILE'), str(grafts))
                    self.assertEqual(grafts.read_bytes(), b'')
            local = [(cmd, env) for cmd, env in recorded if boundary.parse_git(cmd[1:])[0] not in ('fetch', 'ls-remote', 'push')]
            self.assertTrue(any('rev-list' in cmd for cmd, _ in local))
            for command, env in local:
                # Fixed configuration reads strip names only and may retain ONE.
                excluded = {'GH_TOKEN'} if self.fixed_config_read(command) else {'GH_TOKEN', 'ONE'}
                self.assertEqual(excluded.intersection(env), set())
        self.fixture(check)

    def test_preparation_does_not_absorb_unbracketed_protected_work(self):
        for variant in ('unstaged', 'staged', 'untracked', 'before-agent'):
            with self.subTest(variant=variant):
                def check(f):
                    self.seed(f)
                    self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
                    path = f.repo / ('AGENTS.override.md' if variant == 'untracked' else 'LESSONS.md')
                    path.write_text('Unbracketed policy edit.\n')
                    if variant == 'staged': f.git('add', 'LESSONS.md')
                    stage = 'implement' if variant == 'before-agent' else 'preparation'
                    self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, stage), 25)
                    self.assertEqual(json.loads(f.state.read_text())['blocked'], 25)
                self.fixture(check)

    def test_private_store_reuses_validated_remote_tips_across_process_instances(self):
        def check(f):
            with patch.object(f.b, 'transport', wraps=f.b.transport) as transport:
                self.assertEqual(f.begin(), 0)
                fetches = [call for call in transport.call_args_list if call.args[1][0] == 'fetch']
                self.assertEqual(len(fetches), 1)
                self.assertEqual(fetches[0].kwargs['timeout'], boundary.INITIAL_FETCH_SECONDS)
                self.assertEqual(f.end(), 0)
                self.assertEqual(len([call for call in transport.call_args_list if call.args[1][0] == 'fetch']), 1)
            pin = f.b.load_pin()
            newer = f.commit('independent remote history')
            f.git('push', '-q', 'origin', newer + ':refs/heads/other')
            fresh = boundary.Boundary(f.repo, f.state)
            with patch.object(fresh, 'transport', wraps=fresh.transport) as transport:
                with fresh.history(pin, [f.base, newer]) as context:
                    store = Path(context[0][1].split('=', 1)[1])
                    self.assertFalse((store / 'objects').is_symlink())
                    self.assertFalse((store / 'objects/info/alternates').exists())
                    self.assertEqual(fresh.history_read(context, 'rev-parse', 'refs/heads/validated/' + f.base).stdout.decode().strip(), f.base)
                fetches = [call for call in transport.call_args_list if call.args[1][0] == 'fetch']
                self.assertEqual(len(fetches), 1)
                self.assertEqual(fetches[0].args[1][-1:], [newer])
                self.assertEqual(fetches[0].kwargs['timeout'], boundary.INCREMENTAL_FETCH_SECONDS)
                with fresh.history(pin, [newer]): pass
                self.assertEqual(len([call for call in transport.call_args_list if call.args[1][0] == 'fetch']), 1)
            # Stage commits first imported for optional evidence still need complete trees.
            local = f.commit('stage trees after evidence')
            f.b.stage_commits(pin, newer, local, pin['tips'])
            self.assertEqual(f.b.validate_paths(pin), 0)
        self.fixture(check)

    def test_reused_store_rejects_shallow_alternates_grafts_and_replace_refs(self):
        for name in ('commondir', 'shallow', 'objects/info/alternates', 'objects/info/http-alternates',
                     'info/grafts', 'info/attributes', 'refs/replace/injected'):
            with self.subTest(metadata=name):
                def check(f):
                    self.assertEqual(f.begin(), 0)
                    path = f.state.with_suffix('.history') / 'repo.git' / name
                    path.parent.mkdir(parents=True, exist_ok=True); path.write_text(f.base + '\n')
                    with self.assertRaises(boundary.BoundaryError) as unavailable:
                        with f.b.history(f.b.load_pin(), [f.base]): pass
                    self.assertEqual(unavailable.exception.code, 24)
                self.fixture(check)

    def test_empty_grafts_are_recreated_and_checked_without_following_links(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            pin = f.b.load_pin(); store = f.state.with_suffix('.history'); grafts = store / 'empty-grafts'
            grafts.write_text(f.base + '\n')
            with self.assertRaises(boundary.BoundaryError) as unsafe: f.b.check_store(store / 'repo.git')
            self.assertEqual(unsafe.exception.code, 24)
            with f.b.history(pin, [f.base]): self.assertEqual(grafts.read_bytes(), b'')
            target = f.root / 'untouched'; target.write_text('Keep.\n')
            grafts.unlink(); grafts.symlink_to(target)
            with self.assertRaises(boundary.BoundaryError) as unsafe:
                with f.b.history(pin, [f.base]): pass
            self.assertEqual(unsafe.exception.code, 24)
            self.assertEqual(target.read_text(), 'Keep.\n')
        self.fixture(check)

    def test_session_history_cleanup_and_dead_owner_retention_bound(self):
        def check(f):
            parent = f.root / 'agent-boundaries'; parent.mkdir()
            f.state = parent / 'state.json'
            f.b = boundary.Boundary(f.repo, f.state)
            self.assertEqual(f.begin(), 0); self.assertEqual(f.end(), 0)
            store = f.state.with_suffix('.history')
            self.assertTrue(store.is_dir())  # Reuse through this session's publication.
            self.assertEqual(f.b.finish_session(), 0)
            self.assertFalse(store.exists()); self.assertTrue(f.state.exists())
            now = boundary.time.time()
            for name, pid, age in (('dead', 99999999, 90000), ('live', os.getpid(), 90000),
                                   ('recent', 99999999, 60)):
                path = parent / (name + '.history'); path.mkdir()
                boundary.atomic(path / 'owner.json', dict(pid=pid))
                os.utime(path, (now - age, now - age))
            target = f.root / 'outside'; target.mkdir()
            (parent / 'link.history').symlink_to(target, target_is_directory=True)
            b = boundary.Boundary(f.repo, parent / 'new.json')
            b.prune_history()
            self.assertFalse((parent / 'dead.history').exists())
            self.assertTrue((parent / 'live.history').exists()); self.assertTrue((parent / 'recent.history').exists())
            self.assertTrue(target.exists())
        self.fixture(check)

    def test_finish_is_guarded_nonblocking_and_never_latches_on_removal_failure(self):
        def check(f):
            parent = f.root / 'agent-boundaries'; parent.mkdir()
            own = parent / 'own.history'; own.mkdir()
            blocked = own / 'unreadable'; blocked.mkdir(); (blocked / 'keep').write_text('Keep.\n')
            boundary.atomic(own / 'owner.json', dict(pid=os.getpid()))
            other = parent / 'other.history'; other.mkdir()
            boundary.atomic(other / 'owner.json', dict(pid=os.getpid() + 1))
            state = parent / 'other.json'; state.write_text('{"blocked":0}\n')
            before = state.read_bytes()
            # Even a supplied unrelated state must never be locked or changed.
            with state.with_suffix('.lock').open('a') as lock:
                boundary.fcntl.flock(lock, boundary.fcntl.LOCK_EX)
                blocked.chmod(0)
                try:
                    b = boundary.Boundary(f.repo, state, owner_pid=os.getpid())
                    # Deterministic permission failure also holds when run as root.
                    with patch.object(boundary.shutil, 'rmtree', side_effect=PermissionError), patch('sys.stderr', new_callable=io.StringIO) as report:
                        self.assertEqual(b.finish_session(), 0)
                    self.assertIn('cleanup incomplete', report.getvalue())
                    result = subprocess.run(['python3', '-I', '-B', str(SCRIPTS / 'bureau-boundary.py'), 'finish',
                        '--repo', str(f.repo), '--state', str(state), '--owner-pid', str(os.getpid())],
                        env=f.env, capture_output=True, text=True, timeout=5)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    if os.geteuid() != 0:
                        self.assertIn('cleanup incomplete', result.stderr); self.assertTrue(own.exists())
                finally:
                    if blocked.exists(): blocked.chmod(0o700)
            self.assertEqual(state.read_bytes(), before); self.assertTrue(other.exists())
            outside = f.root / 'outside.history'; outside.mkdir()
            boundary.atomic(outside / 'owner.json', dict(pid=os.getpid()))
            self.assertEqual(boundary.Boundary(f.repo, f.state, owner_pid=os.getpid()).finish_session(), 0)
            self.assertTrue(outside.exists())
        self.fixture(check)

    def test_prune_skips_store_removed_between_directory_check_and_stat(self):
        def check(f):
            parent = f.root / 'agent-boundaries'; parent.mkdir()
            store = parent / 'vanishing.history'; store.mkdir()
            original = Path.is_dir
            def racing_is_dir(path, *args, **kwargs):
                exists = original(path, *args, **kwargs)
                if path == store and exists: store.rmdir()
                return exists
            with patch.object(Path, 'is_dir', racing_is_dir):
                boundary.Boundary(f.repo, parent / 'current.json').prune_history()
            self.assertFalse(store.exists())
            self.assertFalse((parent / 'current.json').exists())
        self.fixture(check)

    def test_upstream_exit_ends_session_and_preserves_status(self):
        def check(f):
            script = function('_upstream_cleanup', 'upstream-port.sh') + r'''
set -euo pipefail
bureau_boundary_session_ending() { echo ending >> "$ORDER"; }
bureau_boundary_session_cleanup() { echo cleanup >> "$ORDER"; }
TMP_DIFF="$SCRATCH/diff" TMP_BUILD_LOG="$SCRATCH/build" TMP_TEST_LOG="$SCRATCH/test"
trap _upstream_cleanup EXIT
exit "$CODE"
'''
            for code in (0, 25, 124, 130):
                order = f.root / 'order'; order.unlink(missing_ok=True)
                result = subprocess.run(['/bin/bash', '-c', script], cwd=f.repo,
                    env={**f.env, 'ORDER':str(order), 'SCRATCH':str(f.root), 'CODE':str(code)}, timeout=5)
                self.assertEqual(result.returncode, code)
                self.assertEqual(order.read_text().splitlines(), ['ending', 'cleanup'])
        self.fixture(check)

    def test_pipeline_exit_cleans_after_writers_and_keeps_preservation_status(self):
        def check(f):
            script = function('bureau_boundary_session_ending') + '\n' + function('_push_on_exit', 'implement-pipeline.sh') + r'''
set -euo pipefail
bureau_boundary_session_cleanup() { echo cleanup >> "$ORDER"; }
_stop_post_implement_runner() { echo drain >> "$ORDER"; }
_implement_process_checkpoint() { [ "$EXPLICIT" != return ] || return 24; [ "$EXPLICIT" = no ] || exit 26; }
push_if_ahead() { echo "publish:$_BUREAU_BOUNDARY_ENDING" >> "$ORDER"; echo confirm >> "$ORDER"; }
EXIT_PUSH_ARMED=1
IMPLEMENT_GATE_TMP="$SCRATCH/removed"
trap _push_on_exit EXIT
exit "$CODE"
'''
            for code in (0, 25, 124, 130):
                for explicit in ('no', 'yes', 'return'):
                    order = f.root / 'order'; order.unlink(missing_ok=True)
                    result = subprocess.run(['/bin/bash', '-c', script], cwd=f.repo,
                        env={**f.env, 'ORDER':str(order), 'CODE':str(code), 'EXPLICIT':explicit, 'SCRATCH':str(f.root)}, timeout=5)
                    self.assertEqual(result.returncode, code if explicit == 'no' else 24 if explicit == 'return' else 26)
                    self.assertEqual(order.read_text().splitlines(), ['drain'] +
                                     (['publish:1', 'confirm'] if explicit == 'no' else []) + ['cleanup'])
        self.fixture(check)

    def test_final_boundary_call_removes_history_on_success_and_hold(self):
        for hostile in (False, True):
            def check(f):
                parent = f.root / 'agent-boundaries'; parent.mkdir()
                f.state = parent / 'state.json'
                f.b = boundary.Boundary(f.repo, f.state)
                self.assertEqual(f.begin(), 0)
                if hostile: (f.repo / 'LESSONS.md').write_text('Hostile.\n')
                result = subprocess.run(['python3', '-I', '-B', str(SCRIPTS / 'bureau-boundary.py'), 'end',
                    '--repo', str(f.repo), '--state', str(f.state), '--snapshot', str(f.snapshot),
                    '--attempts', str(f.attempts), '--owner-pid', str(f.b.owner_pid), '--finish-session'],
                    env=f.env, capture_output=True, text=True, timeout=20)
                self.assertEqual(result.returncode, 25 if hostile else 0, result.stderr)
                self.assertFalse(f.state.with_suffix('.history').exists())
                self.assertTrue(f.state.exists())
            self.fixture(check)

    def test_exit_preservation_keeps_warm_store_through_publication_and_confirmation(self):
        def check(f):
            config = f.root / 'trusted.json'; config.write_text('{}')
            script = '\n'.join(function(name) for name in ('bureau_boundary_path', 'bureau_boundary_branch',
                'bureau_boundary_command', 'bureau_boundary_session_ending', 'bureau_boundary_session_cleanup'))
            script += '\n' + function('_push_on_exit', 'implement-pipeline.sh') + r'''
set -euo pipefail
BUREAU_RUNTIME="$RUNTIME" BUREAU_CONFIG="$CONFIG"
_BUREAU_BOUNDARY_SESSION=fixture
_BUREAU_BOUNDARY_OWNER_PID=$$
BRANCH=ticket
bureau_get() { echo main; }
_bureau_env_build() { _BUREAU_ENV_ARGV=(PYTHONDONTWRITEBYTECODE=1); }
bureau_boundary_command begin --stage preparation --snapshot "$SNAPSHOT" || exit $?
state=$(bureau_boundary_path)
store="${state%.json}.history"
printf 'warm' > "$store/warm-marker"
_stop_post_implement_runner() { :; }
_implement_process_checkpoint() { :; }
push_if_ahead() {
  test -f "$store/warm-marker" || exit 91
  bureau_boundary_command publish --sha "$(git rev-parse HEAD)" || exit $?
  test -f "$store/warm-marker" || exit 92
  bureau_boundary_command confirm --sha "$(git rev-parse HEAD)" || exit $?
  test -f "$store/warm-marker" || exit 93
}
EXIT_PUSH_ARMED=1
IMPLEMENT_GATE_TMP="$SCRATCH/gate"
trap _push_on_exit EXIT
'''
            result = subprocess.run(['/bin/bash', '-c', script], cwd=f.repo,
                env={**f.env, 'RUNTIME':str(SCRIPTS / 'bureau-runtime.py'), 'CONFIG':str(config),
                     'SNAPSHOT':str(f.snapshot), 'SCRATCH':str(f.root)}, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            parent = f.repo / '.git/bureau/agent-boundaries'
            self.assertFalse(list(parent.glob('*.history')))
        self.fixture(check)

    def test_exit_cleanup_uses_only_frozen_code_without_candidate_config(self):
        def check(f):
            config = f.root / 'trusted.json'; config.write_text('{}')
            script = '\n'.join(function(name) for name in ('bureau_boundary_path', 'bureau_boundary_branch',
                'bureau_boundary_command', 'bureau_boundary_session_cleanup')) + r'''
set -euo pipefail
BUREAU_RUNTIME="$RUNTIME"
BUREAU_CONFIG="$CONFIG"
_BUREAU_BOUNDARY_SESSION=fixture
_BUREAU_BOUNDARY_OWNER_PID=$$
BRANCH=ticket
bureau_get() { echo main; }
_bureau_env_build() { _BUREAU_ENV_ARGV=(PYTHONDONTWRITEBYTECODE=1); }
bureau_boundary_command begin --stage preparation --snapshot "$SNAPSHOT" || exit $?
state=$(bureau_boundary_path)
test -d "${state%.json}.history"
printf 'invalid configuration' > "$CONFIG"
bureau_get() { return 24; }
bureau_boundary_session_cleanup
test ! -e "${state%.json}.history"
'''
            result = subprocess.run(['/bin/bash', '-c', script], cwd=f.repo,
                env={**f.env, 'RUNTIME':str(SCRIPTS / 'bureau-runtime.py'), 'CONFIG':str(config),
                     'SNAPSHOT':str(f.snapshot)}, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.fixture(check)

    def test_history_deadlines_are_pinned_bounded_and_not_reloaded_from_checkout(self):
        def check(f):
            config = f.root / 'trusted.json'
            limits = dict(initial_fetch_seconds=900, incremental_fetch_seconds=180, read_seconds=240)
            config.write_text(json.dumps({'repo':{'boundary_history':limits}}))
            b = boundary.Boundary(f.repo, f.state, config)
            with patch.object(b, 'transport', wraps=b.transport) as calls:
                self.assertEqual(b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
            fetch = [call for call in calls.call_args_list if call.args[1][0] == 'fetch']
            self.assertEqual(fetch[0].kwargs['timeout'], 900)
            (f.repo / '.bureau.json').write_text('{"repo":{"boundary_history":{"read_seconds":1}}}')
            config.write_text('invalid candidate configuration')
            fresh = boundary.Boundary(f.repo, f.state, f.repo / '.bureau.json')
            pin = fresh.load_pin(); self.assertEqual(pin['history_limits'], limits)
            with fresh.history(pin, [f.base]) as context:
                with patch.object(boundary.subprocess, 'run', wraps=boundary.subprocess.run) as calls:
                    fresh.history_read(context, 'rev-parse', '--is-shallow-repository')
                self.assertEqual(calls.call_args.kwargs['timeout'], 240)
            for index, value in enumerate((True, '600', 0, 7201)):
                config.write_text(json.dumps({'repo':{'boundary_history':{'initial_fetch_seconds':value}}}))
                invalid = boundary.Boundary(f.repo, f.root / ('invalid-' + str(index) + '.json'), config)
                with self.assertRaises(boundary.BoundaryError) as rejected: invalid.pin('ticket', 'main', '')
                self.assertEqual(rejected.exception.code, 24)
        self.fixture(check)

    def test_external_looking_imports_first_match_exact_tree_paths(self):
        def check(f):
            f.git('checkout', '-q', 'main')
            (f.repo / 'docs').mkdir()
            for name in ('docs/a:b.md', '~notes.md', 'docs/absolute.md'):
                (f.repo / name).write_text('@secret.md\n' if name == '~notes.md' else 'Trusted.\n')
            (f.repo / 'secret.md').write_text('Recursive policy.\n')
            (f.repo / 'CLAUDE.md').write_text('@docs/a:b.md @~notes.md @"' + str(f.repo / 'docs/absolute.md') + '"\nsee @./ @.. here\n')
            (f.repo / 'AGENTS.md').symlink_to(f.repo / 'docs/a:b.md')
            f.git('add', '-A'); f.git('commit', '-qm', 'test: exact repository imports')
            head = f.git('rev-parse', 'HEAD')
            f.git('push', '-q', 'origin', 'main')
            policy = boundary.protected_policy()
            imports = policy.imported_paths(head, f.repo, strict=True)
            self.assertTrue({'docs/a:b.md', '~notes.md', 'secret.md', 'docs/absolute.md'} <= imports)
            f.git('checkout', '-q', 'ticket'); f.git('merge', '--no-edit', 'main')
            self.assertEqual(f.begin(), 0)
            self.assertTrue({'docs/a:b.md', '~notes.md', 'secret.md', 'docs/absolute.md'} <= set(f.b.load_pin()['paths']['imports']))
        self.fixture(check)

    def test_ignored_untracked_listing_matches_staging(self):
        def check(f):
            (f.repo / '.gitignore').write_text('scripts/ignored.txt\nnode_modules/\n')
            f.git('add', '.gitignore'); f.git('commit', '-qm', 'test: ignore local files')
            self.assertEqual(f.begin(), 0)
            (f.repo / 'scripts').mkdir()
            (f.repo / 'scripts/ignored.txt').write_text('Ignored local data.\n')
            (f.repo / 'node_modules').mkdir()
            (f.repo / 'node_modules/local').write_text('Ignored.\n')
            self.assertEqual(f.end(), 0)
            f.git('add', '-A')
            self.assertEqual(f.git('diff', '--cached', '--name-only'), '')
            f.git('add', '-f', 'scripts/ignored.txt')
            self.assertEqual(f.b.validate_paths(f.b.load_pin()), 25)
        self.fixture(check)

    def test_untracked_inventory_matches_real_commit_helper_candidates(self):
        def check(f):
            files = ('.env', '.bureau.json', '.bureau-install.json', 'logs/AGENTS.md',
                     'scripts/__pycache__/local.pyc', 'scripts/new-data.txt', 'AGENTS.md',
                     '.claude/settings.json', 'ordinary.txt')
            for name in files:
                path = f.repo / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text('{}')
            source = function('commit_stage_changes').split("<<'PY_PATHS'\n", 1)[1].split('\nPY_PATHS', 1)[0]
            listing = f.root / 'staging-paths'
            with patch('sys.argv', ['-', str(listing), str(SCRIPTS / 'bureau-paths.py')]):
                previous = Path.cwd()
                try:
                    os.chdir(f.repo); exec(compile(source, '<staging inventory>', 'exec'), {})
                finally: os.chdir(previous)
            stageable = {os.fsdecode(raw) for raw in listing.read_bytes().split(b'\0') if raw}
            expected = {name for name in stageable if boundary.protected_policy().sensitive(name)}
            observed = {key[5:] for key in f.b.local_paths(()) if key.startswith('work:')}
            self.assertEqual(observed, expected)
            self.assertEqual(expected, {'scripts/new-data.txt', 'AGENTS.md', '.claude/settings.json'})
        self.fixture(check)

    def test_reconciliation_base_race_returns_twenty(self):
        def check(f):
            self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
            before = f.git('rev-parse', 'HEAD')
            f.git('checkout', '-q', 'main'); f.commit('base advanced after pin')
            f.git('push', '-q', 'origin', 'main'); f.git('checkout', '-q', 'ticket')
            f.git('merge', '--no-ff', '--no-edit', 'main')
            self.assertEqual(f.b.reconciled('ticket', 'main', '', before), 20)
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 20)
        self.fixture(check)

    def test_hold_reports_bound_paths_bytes_and_escape_controls(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            names = ['scripts/control\n\x1b.txt'] + ['scripts/' + str(i) + 'x' * 1000 for i in range(40)]
            findings = [dict(commit=f.base, paths=names)]
            with patch('sys.stderr', new_callable=io.StringIO) as errors:
                self.assertEqual(f.b.path_hold(f.b.load_pin(), findings), 25)
            self.assertLessEqual(len(errors.getvalue().encode()), boundary.REPORT_BYTES)
            self.assertIn('\\n\\u001b', errors.getvalue())
            with patch('sys.stdout', new_callable=io.StringIO) as output:
                self.assertEqual(f.b.protected_report(), 0)
            report = json.loads(output.getvalue())
            self.assertLessEqual(sum(len(row['paths']) for row in report['findings']), boundary.REPORT_PATHS)
            self.assertLessEqual(len(output.getvalue().encode()), boundary.REPORT_BYTES)
            self.assertGreater(report['omitted_paths'], 0)
            event = json.loads(f.state.with_suffix('.events.jsonl').read_text().splitlines()[-1])
            self.assertEqual(event['findings'], findings)
        self.fixture(check)

    def test_git_imports_skip_external_prose_and_follow_instruction_symlinks(self):
        def check(f):
            f.git('checkout', '-q', 'main')
            (f.repo / 'AGENTS.md').write_text('@~/preferences.md @org/pkg:latest @/absolute @https://example.com/policy\n@docs/policy.md\n')
            (f.repo / 'docs').mkdir(); (f.repo / 'docs/policy.md').write_text('Trusted policy.\n')
            (f.repo / 'CLAUDE.md').symlink_to('AGENTS.md')
            f.git('add', '-A'); f.git('commit', '-qm', 'test: trusted link and prose')
            f.git('push', '-q', 'origin', 'main'); f.git('checkout', '-q', 'ticket'); f.git('merge', '--no-edit', 'main')
            self.assertEqual(f.begin(), 0)
            imports = f.b.load_pin()['paths']['imports']
            self.assertIn('AGENTS.md', imports); self.assertIn('docs/policy.md', imports)
            self.assertTrue(boundary.protected_policy().sensitive('DOCS/POLICY.MD', imports))
            (f.repo / 'docs/policy.md').write_text('Hostile policy.\n')
            self.assertEqual(f.end(), 25)
        self.fixture(check)
        def unreadable(f):
            f.git('checkout', '-q', 'main')
            (f.repo / 'CLAUDE.md').write_text('@docs/policy.md\n')
            (f.repo / 'docs').mkdir(); (f.repo / 'docs/policy.md').write_bytes(b'\xff')
            f.git('add', '-A'); f.git('commit', '-qm', 'test: unreadable import')
            with self.assertRaisesRegex(ValueError, 'docs/policy.md'):
                boundary.protected_policy().imported_paths(f.git('rev-parse', 'HEAD'), f.repo, strict=True)
        self.fixture(unreadable)

    def test_validator_checksum_lives_in_private_state_and_rejects_copy_edits(self):
        def check(f):
            script = function('bureau_boundary_command') + r'''
BUREAU_RUNTIME="$RUNTIME"
bureau_boundary_path() { printf '%s\n' "$STATE"; }
bureau_get() { printf 'main\n'; }
bureau_boundary_branch() { printf 'ticket\n'; }
_bureau_env_build() { _BUREAU_ENV_ARGV=(); }
bureau_boundary_command begin --snapshot "$SNAPSHOT" --stage implement || exit $?
test -f "$STATE.checksums" || exit 90
test ! -e "$STATE.code/checksums" || exit 91
printf '\n# changed copy\n' >> "$STATE.code/bureau-boundary.py"
(cd "$STATE.code" && shasum -a 256 bureau-boundary.py bureau-review-config.py > checksums)
bureau_boundary_command status
'''
            result = subprocess.run(['/bin/bash', '-c', script], cwd=f.repo,
                                    env={**f.env, 'RUNTIME':str(SCRIPTS / 'bureau-runtime.py'), 'STATE':str(f.state),
                                         'SNAPSHOT':str(f.snapshot)}, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 24, result.stdout + result.stderr)
            self.assertTrue(Path(str(f.state) + '.checksums').is_file())
        self.fixture(check)

    def test_history_index_worktree_modes_types_and_both_rename_endpoints(self):
        for variant in ('commit', 'delete', 'rename-from', 'rename-to', 'symlink', 'mode',
                        'unstaged', 'staged-then-restored-worktree', 'untracked', 'import', 'restore'):
            with self.subTest(variant=variant):
                def check(f):
                    self.seed(f); before = f.tip('ticket'); self.assertEqual(f.begin(), 0)
                    path = f.repo / 'LESSONS.md'
                    if variant == 'delete': path.unlink()
                    elif variant == 'rename-from': path.rename(f.repo / 'proposal.md')
                    elif variant == 'rename-to':
                        (f.repo / 'proposal.md').write_text('Injected.\n')
                        (f.repo / 'proposal.md').rename(f.repo / 'AGENTS.md')
                    elif variant == 'symlink': path.unlink(); path.symlink_to('work.txt')
                    elif variant == 'mode': path.chmod(0o755)
                    elif variant == 'untracked': (f.repo / 'AGENTS.override.md').write_text('Injected.\n')
                    elif variant == 'import': (f.repo / 'docs/nested.md').write_text('Injected.\n')
                    else: path.write_text('Injected.\n')
                    if variant == 'staged-then-restored-worktree':
                        f.git('add', 'LESSONS.md'); path.write_text('Curated.\n')
                    elif variant not in ('unstaged', 'untracked'):
                        f.git('add', '-A'); f.git('commit', '-qm', 'test: injected change')
                        if variant == 'restore':
                            path.write_text('Curated.\n'); f.git('add', 'LESSONS.md'); f.git('commit', '-qm', 'test: restore')
                    head = f.git('rev-parse', 'HEAD')
                    self.assertEqual(f.end(), 25)
                    self.assertEqual(f.tip('ticket'), before)
                    self.assertEqual(f.git('rev-parse', 'HEAD'), head)
                    self.assertEqual(json.loads(f.state.read_text())['blocked'], 25)
                    findings = [json.loads(row) for row in f.state.with_suffix('.events.jsonl').read_text().splitlines()
                                if json.loads(row)['type'] == 'protected_paths'][0]['findings']
                    self.assertTrue(findings)
                    if variant == 'restore': self.assertIn(f.git('rev-parse', 'HEAD~1'), {row['commit'] for row in findings})
                    with self.assertRaises(boundary.BoundaryError) as held:
                        f.b.publish('ticket', 'main', '', head, None)
                    self.assertEqual(held.exception.code, 25)
                self.fixture(check)

    def test_crash_pending_validation_and_staging_checkpoint(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            head = f.commit('partial work')
            with self.assertRaises(boundary.BoundaryError) as incomplete:
                f.b.publish('ticket', 'main', '', head, None)
            self.assertEqual(incomplete.exception.code, 24)
            self.assertEqual(f.tip('ticket'), f.base)
            self.assertEqual(f.end(), 0)
            (f.repo / 'LESSONS.md').write_text('Uncommitted rule.\n')
            # Run the real pre-staging helper with no staging permission after
            # its boundary refuses. The index bytes must stay identical.
            index = (f.repo / '.git/index').read_bytes()
            script = function('commit_stage_changes') + '\n' + '''
bureau_validate_protected_paths() { python3 -I -B "$1" validate --repo "$PWD" --state "$2"; }
'''.replace('"$1"', '"' + str(SCRIPTS / 'bureau-boundary.py') + '"').replace('"$2"', '"' + str(f.state) + '"')
            result = subprocess.run(['/bin/bash', '-c', script + '\ncommit_stage_changes implement fixture'],
                                    cwd=f.repo, env=f.env, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 25, result.stderr)
            self.assertEqual((f.repo / '.git/index').read_bytes(), index)
        self.fixture(check)

    def test_exit_push_cannot_publish_before_validation(self):
        def check(f):
            self.assertEqual(f.begin(), 0)
            (f.repo / 'LESSONS.md').write_text('Unvalidated hostile rule.\n')
            f.git('add', 'LESSONS.md'); f.git('commit', '-qm', 'test: interrupted protected edit')
            head = f.git('rev-parse', 'HEAD')
            script = function('_push_on_exit', 'implement-pipeline.sh') + '''
_stop_post_implement_runner() { :; }
bureau_boundary_session_ending() { :; }
bureau_boundary_session_cleanup() { :; }
_implement_process_checkpoint() { :; }
push_if_ahead() { python3 -I -B "$BOUNDARY" publish --repo "$PWD" --state "$STATE" --branch ticket --sha HEAD; }
EXIT_PUSH_ARMED=1
IMPLEMENT_GATE_TMP=$(mktemp -d)
trap _push_on_exit EXIT
exit 7
'''.replace('--sha HEAD', '--sha ' + head)
            result = subprocess.run(['/bin/bash', '-c', script], cwd=f.repo,
                                    env={**f.env, 'BOUNDARY':str(SCRIPTS / 'bureau-boundary.py'), 'STATE':str(f.state)},
                                    capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 7)
            self.assertEqual(f.tip('ticket'), f.base)
            self.assertEqual(json.loads(f.state.read_text())['blocked'], 24)
            self.assertEqual(f.git('rev-parse', 'HEAD'), head)
            self.assertIn('hostile rule', (f.repo / 'LESSONS.md').read_text())
        self.fixture(check)

    def test_clean_lessons_proposal_and_trusted_reconciliation(self):
        def check(f):
            # Base lessons advance before preparation, while the ticket remains
            # behind. The base merge is Bureau's work, before agent launch.
            f.git('checkout', '-q', 'main'); (f.repo / 'LESSONS.md').write_text('Base lessons.\n')
            f.git('add', 'LESSONS.md'); f.git('commit', '-qm', 'test: base curation'); f.git('push', '-q', 'origin', 'main')
            f.git('checkout', '-q', 'ticket'); before = f.git('rev-parse', 'HEAD')
            self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
            f.git('merge', '--no-ff', '--no-edit', 'main')
            self.assertEqual(f.b.reconciled('ticket', 'main', '', before), 0)
            self.assertEqual(f.begin(), 0)
            (f.repo / 'lessons-proposal.md').write_text('Proposed addition.\n')
            f.git('add', 'lessons-proposal.md'); f.git('commit', '-qm', 'test: propose lesson')
            self.assertEqual(f.end(), 0)
            head = f.git('rev-parse', 'HEAD'); self.assertEqual(f.b.publish('ticket', 'main', '', head, None), 0)
            self.assertEqual(boundary.Boundary(f.repo, f.root / 'merge.json').merge_check('ticket', 'main', head), 0)
            self.assertEqual((f.repo / 'LESSONS.md').read_text(), 'Base lessons.\n')
        self.fixture(check)

    def test_merge_proof_missing_stale_and_protected_prepublished_head(self):
        for variant in ('clean', 'missing', 'stale', 'protected', 'restore'):
            with self.subTest(variant=variant):
                def check(f):
                    self.assertEqual(f.begin(), 0); head = f.commit('safe'); self.assertEqual(f.end(), 0)
                    self.assertEqual(f.b.publish('ticket', 'main', '', head, None), 0)
                    if variant == 'missing': f.b.publication_record(f.b.load_pin(), head).unlink()
                    if variant in ('stale', 'protected', 'restore'):
                        if variant != 'stale':
                            (f.repo / 'LESSONS.md').write_text('Injected.\n'); f.git('add', 'LESSONS.md')
                            f.git('commit', '-qm', 'test: protected head')
                            if variant == 'restore':
                                f.git('rm', '-q', 'LESSONS.md'); f.git('commit', '-qm', 'test: restore final tree')
                            head = f.git('rev-parse', 'HEAD')
                        else: head = f.commit('stale proof')
                        f.git('push', '-q', 'origin', 'ticket')
                        if variant != 'stale':
                            # Model an older/bypassed publisher's record: it
                            # cannot waive the independent protected merge scan.
                            pin = f.b.load_pin()
                            boundary.atomic(f.b.publication_record(pin, head), dict(version=1, head=head,
                                base=f.base, ticket=pin['ticket'], destination=boundary.hashlib.sha256(pin['destination'].encode()).hexdigest()))
                    gate = boundary.Boundary(f.repo, f.root / 'merge.json')
                    if variant in ('missing', 'stale'):
                        with self.assertRaises(boundary.BoundaryError) as blocked: gate.merge_check('ticket', 'main', head)
                        self.assertEqual(blocked.exception.code, 25)
                    else: self.assertEqual(gate.merge_check('ticket', 'main', head), 0 if variant == 'clean' else 25)
                self.fixture(check)

    def test_trusted_union_reconciliation_does_not_become_an_agent_rewrite(self):
        def check(f):
            self.seed(f)
            f.git('checkout', '-q', 'main')
            (f.repo / '.gitattributes').write_text('LESSONS.md merge=union\n')
            f.git('add', '.gitattributes'); f.git('commit', '-qm', 'test: trusted lessons driver')
            f.git('push', '-q', 'origin', 'main')
            f.git('checkout', '-q', 'ticket'); f.git('merge', '--no-edit', 'main')
            (f.repo / 'LESSONS.md').write_text('Curated.\nExisting branch curation.\n')
            f.git('add', 'LESSONS.md'); f.git('commit', '-qm', 'test: human branch curation')
            f.git('push', '-q', 'origin', 'ticket'); before = f.git('rev-parse', 'HEAD')
            f.git('checkout', '-q', 'main'); (f.repo / 'LESSONS.md').write_text('Curated.\nExisting base curation.\n')
            f.git('add', 'LESSONS.md'); f.git('commit', '-qm', 'test: base curation'); f.git('push', '-q', 'origin', 'main')
            f.git('checkout', '-q', 'ticket')
            self.assertEqual(f.b.begin('ticket', 'main', '', f.snapshot, 'preparation'), 0)
            f.git('merge', '--no-ff', '--no-edit', 'main')
            self.assertEqual(f.b.reconciled('ticket', 'main', '', before), 0)
            self.assertEqual(f.begin(), 0); self.assertEqual(f.end(), 0)
            head = f.git('rev-parse', 'HEAD'); self.assertEqual(f.b.publish('ticket', 'main', '', head, None), 0)
            self.assertIn('Existing base curation.', (f.repo / 'LESSONS.md').read_text())
            self.assertIn('Existing branch curation.', (f.repo / 'LESSONS.md').read_text())
            # Existing protected PR changes still require a human merge.
            self.assertEqual(boundary.Boundary(f.repo, f.root / 'merge.json').merge_check('ticket', 'main', head), 25)
        self.fixture(check)

    def test_runtime_validator_is_frozen_before_agent_edit(self):
        def check(f):
            scripts = f.repo / 'scripts'; scripts.mkdir()
            for name in ('bureau-boundary.py', 'bureau-review-config.py'):
                shutil.copyfile(SCRIPTS / name, scripts / name)
            config = f.root / 'config.json'; config.write_text('{}')
            script = '\n'.join(function(name) for name in ('bureau_boundary_path', 'bureau_boundary_branch',
                'bureau_boundary_command')) + '''
BUREAU_RUNTIME="$PWD/scripts/bureau-runtime.py"
BUREAU_CONFIG="$CONFIG"
_BUREAU_BOUNDARY_SESSION=fixture
BRANCH=ticket
bureau_get() { echo main; }
_bureau_env_build() { _BUREAU_ENV_ARGV=(); }
bureau_boundary_command begin --snapshot "$SNAPSHOT" --stage implement || exit $?
printf 'raise SystemExit(0)\n' > scripts/bureau-boundary.py
bureau_boundary_command end --snapshot "$SNAPSHOT" --attempts "$ATTEMPTS"
'''
            result = subprocess.run(['/bin/bash', '-c', script], cwd=f.repo,
                env={**f.env, 'CONFIG':str(config), 'SNAPSHOT':str(f.snapshot), 'ATTEMPTS':str(f.attempts)},
                capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 25, result.stderr)
            self.assertIn('scripts/bureau-boundary.py', result.stderr)
            self.assertEqual(f.tip('ticket'), f.base)
        self.fixture(check)

    def test_unenrolled_clean_pr_merges_with_real_publication_proof(self):
        root = SCRIPTS.parents[1]
        script = '''
set -euo pipefail
export BUREAU_MERGE_TEST_LIBRARY_ONLY=1
source "$ROOT/tests/test_merge_pipeline_correctness.sh"
unset BUREAU_MERGE_TEST_LIBRARY_ONLY
export GIT_ALLOW_PROTOCOL=file GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null
export HOME="$SANDBOX_ROOT/home" XDG_CONFIG_HOME="$SANDBOX_ROOT/xdg"
mkdir "$HOME" "$XDG_CONFIG_HOME"
sb=$(make_sandbox protected-clean)
populate_happy_fixtures "$sb"
python3 -I -B - "$ROOT" "$sb" <<'PREPARE'
import importlib.util, pathlib, sys
root, repo = map(pathlib.Path, sys.argv[1:])
spec = importlib.util.spec_from_file_location('fixture', root/'tests/charter_git_test.py')
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
# The older unenrolled charter fixture intentionally edits .bureau.json.
# This positive control keeps the PR clean while retaining absent enrollment.
module.prepare_pipeline(repo, 'unenrolled', history=lambda r, c: module.build_history(r, 'clean'))
PREPARE
cp "$ROOT/templates/scripts/bureau-boundary.py" "$ROOT/templates/scripts/bureau-review-config.py" "$sb/scripts/"
# Restore the real integrity helper over the synthetic-OID fixture's stub.
sed -n '/^bureau_merge_protected_paths() {/,/^}/p' "$ROOT/templates/scripts/bureau-config.sh" >> "$sb/scripts/bureau-config.sh"
python3 -I -B - "$ROOT" "$sb" <<'PROOF'
import importlib.util, pathlib, subprocess, sys
root, repo = map(pathlib.Path, sys.argv[1:])
spec = importlib.util.spec_from_file_location('proof', root/'templates/scripts/bureau-boundary.py')
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
b = module.Boundary(repo, repo/'.git/bureau/clean-publication.json')
snapshot = repo/'.git/bureau/clean-snapshot.json'
assert b.begin('feat/test', 'main', '', snapshot, 'implement') == 0
assert b.end(snapshot, repo/'.git/bureau/no-attempts') == 0
head = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
assert b.publish('feat/test', 'main', '', head, None) == 0
PROOF
if ! run_pipeline "$sb" "$(printf '%s-%s' TEAM 1)"; then
  cat "$sb/pipeline.out" "$sb/pipeline.err"
  exit 1
fi
test -s "$sb/stub_data/merge_calls.log"
test ! -e "$sb/.git/bureau/charter"
'''
        result = subprocess.run(['/bin/bash', '-c', script], cwd=root,
                                env={**product_environment(), 'ROOT':str(root)}, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__': unittest.main()
