"""Protected publication and merge contracts, using only disposable file remotes."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from agent_boundary_test import Fixture, SCRIPTS, boundary


def function(name, file='bureau-config.sh'):
    return re.search(r'^' + name + r'\(\) \{\n.*?^\}', (SCRIPTS / file).read_text(), re.M | re.S).group(0)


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
                     'scripts/merge-pipeline.sh', '.bureau.json'):
            self.assertTrue(policy.sensitive(name), name)
        self.assertTrue(policy.sensitive('docs/nested.md', {'docs/nested.md'}))
        self.assertTrue(policy.sensitive('docs', {'docs/nested.md'}))
        self.assertFalse(policy.sensitive('proposals/lessons.md'))
        self.assertEqual(boundary.authorized_protected_paths('.', '0' * 40), frozenset())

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
                                env={**os.environ, 'ROOT':str(root)}, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__': unittest.main()
