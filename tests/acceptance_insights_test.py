"""Real Git/evidence fixtures; publication and providers never reach the network."""
import concurrent.futures
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch

from process_helpers import product_environment
from publication_fixture import private_git_homes

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = Path(os.environ.get('BUREAU_TEST_ACCEPTANCE_SCRIPT', ROOT / 'templates/scripts/bureau-acceptance.py'))
spec = importlib.util.spec_from_file_location('acceptance', PROGRAM)
a = importlib.util.module_from_spec(spec); spec.loader.exec_module(a)
e = a.e


def append_observation(args):
    directory, receipt = args
    e.Store(directory).put_receipt(receipt)


class AcceptanceInsightsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='bureau-pr7-fixture-'); self.addCleanup(self.temp.cleanup)
        self.environ = patch.dict(os.environ, GIT_CEILING_DIRECTORIES=str(Path(self.temp.name).resolve()),
                                  GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', **private_git_homes(self.temp.name))
        self.environ.start(); self.addCleanup(self.environ.stop)
        self.home = Path(self.temp.name).resolve() / 'Users/canary-private-operator'
        self.repo = self.home / 'canary-private-client-repository'; self.spec = self.repo / 'specs/001-brief/spec.md'
        self.spec.parent.mkdir(parents=True); self.spec.write_text('# Intent\nPRIVATE_SPEC_SENTINEL\n')
        self.git('init', '-q', '-b', 'main'); self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.invalid'); self.git('config', 'maintenance.auto', 'false')
        self.git('add', '.'); self.git('commit', '-qm', 'intent')
        self.base = self.git('rev-parse', 'HEAD')
        self.git('update-ref', 'refs/remotes/origin/main', self.base)
        (self.repo / 'change').write_text('changed'); self.git('add', '.'); self.git('commit', '-qm', 'change')
        self.head = self.git('rev-parse', 'HEAD'); self.issue = 'TEAM-12'; self.pr = 7
        self.url = 'https://github.com/test/repo/pull/7'
        self.store = e.Store(self.repo / '.git/bureau')
        self.run = uuid.uuid4().hex
        self.store.begin_run(self.run, self.issue, self.repo, self.head)
        self.attempt = self.store.begin_attempt(self.run, self.issue, 'code_review', 'stage', self.repo, self.head)
        self.raw = self.repo / 'gate.log'; self.raw.write_text('RAW_GATE_SENTINEL secret=canary\n')
        self.store.gate(self.run, self.attempt, self.raw, self.head, self.head, 'PRIVATE_COMMAND_SENTINEL', 0, pr=self.pr, command_id='review.build')

    def git(self, *args): return a.git(self.repo, *args)

    def render(self, **kwargs):
        return a.render(self.store, self.repo, self.issue, self.pr, self.head, self.url,
                        spec=self.spec, base=self.base, **kwargs)

    def receipt(self, observation='The runner cap required splitting a test pass.', **changes):
        original = self.repo / ('original-' + uuid.uuid4().hex); original.mkdir()
        result = dict(verdict='APPROVE', missing_acceptance=[], fixes_needed=[], summary='PRIVATE_REVIEW_SENTINEL', insights=[observation])
        (original / 'final.txt').write_text(json.dumps(result))
        receipt = dict(run_id=self.run, issue=self.issue, stage='code_review', phase='verdict', provider='codex',
                    provider_attempt_id=uuid.uuid4().hex, stage_attempt_id=self.attempt,
                    started_at=1, ended_at=2, normalized_exit=0, provider_exit=0, outcome='complete',
                    provider_logs=str(original), transcript=None, structured_result=result,
                    start_head=self.head, end_head=self.head, schema_sha256='a' * 64)
        receipt.update(changes)
        return receipt

    def completed_round(self, number, mode, verdict, complete=True, matching=True):
        # A separate run also checks ordering across manifests. The fallback
        # provider deliberately claims APPROVE/zero blockers; retained metadata wins.
        self.run = uuid.uuid4().hex
        self.store.begin_run(self.run, self.issue, self.repo, self.head)
        self.attempt = self.store.begin_attempt(self.run, self.issue, 'code_review', 'stage', self.repo, self.head)
        self.store.gate(self.run, self.attempt, self.raw, self.head, self.head, 'fixture', 0, pr=self.pr)
        phases = ['correctness', 'security', 'performance']
        if mode == 'model_fallback' and complete: phases.append('verdict')
        for phase in phases:
            fields = dict(phase=phase, started_at=number * 10, ended_at=number * 10 + 1,
                          end_head=self.head if matching else self.base)
            if phase != 'verdict': fields.update(structured_result=None, schema_sha256=None)
            receipt = self.receipt(**fields)
            self.store.put_receipt(receipt)
            # Modern round evidence must survive expiration of provider originals.
            Path(receipt['provider_logs'], 'final.txt').unlink()
        blocked = verdict == 'BLOCK'
        merge = dict(mode=mode, malformed_specialists=['performance'] if mode == 'model_fallback' else [],
                     grounding='off', invalid_anchors=0, anchor_checks=[], verifier=[], verifier_omitted=0,
                     critical_floor=int(blocked), security_floor=int(blocked), adr_refs=[],
                     human_holds=2 if blocked else 0, verdict_floor=verdict,
                     severity_counts=dict(critical=int(blocked), bug=0, minor=0, skip=0),
                     result_sha256=str(number) * 64, missing_acceptance_count=2 if blocked else 0,
                     fixes_needed_count=3 if blocked else 0)
        return self.store.review_round(self.run, self.attempt, number, 'BUG', 'APPROVE', verdict, merge)

    def test_latest_completed_round_uses_retained_counts_across_merge_modes(self):
        self.completed_round(1, 'deterministic', 'APPROVE')
        self.completed_round(2, 'model_fallback', 'BLOCK')
        brief = self.render()
        for expected in ('model_fallback round 2', 'Recorded final verdict: BLOCK', 'missing_acceptance: 2',
                         'fixes_needed: 3', 'Human review holds: 2', 'Critical floor: 1; security floor: 1',
                         'result sha256=' + '2' * 64):
            self.assertIn(expected, brief)
        for stale in ('deterministic round 1', 'Recorded final verdict: APPROVE', 'missing_acceptance: 0',
                      'fixes_needed: 0', 'Provider verdict: APPROVE', 'original result unavailable'):
            self.assertNotIn(stale, brief)
        self.completed_round(3, 'deterministic', 'APPROVE')
        brief = self.render()
        self.assertIn('deterministic round 3', brief); self.assertIn('Recorded final verdict: APPROVE', brief)
        self.assertIn('missing_acceptance: 0', brief); self.assertIn('fixes_needed: 0', brief)
        self.assertNotIn('model_fallback round 2', brief); self.assertNotIn('Recorded final verdict: BLOCK', brief)

    def test_newer_incomplete_or_unmatched_round_does_not_replace_completed_review(self):
        self.completed_round(1, 'deterministic', 'APPROVE')
        self.completed_round(2, 'model_fallback', 'BLOCK', complete=False)
        self.completed_round(3, 'model_fallback', 'BLOCK', matching=False)
        brief = self.render()
        self.assertIn('deterministic round 1', brief); self.assertIn('Recorded final verdict: APPROVE', brief)
        self.assertNotIn('Recorded final verdict: BLOCK', brief)

    def cli_fixture(self):
        self.bin = self.repo/'bin'; self.bin.mkdir()
        gh = self.bin/'gh'
        gh.write_text('#!'+sys.executable+'''\nimport json, os, pathlib, sys
root=pathlib.Path(os.environ['PR7_ROOT']); stored=root/'pr-comment'
(root/'gh-env.json').write_text(json.dumps(dict(os.environ)))
if sys.argv[1]=='api':
    with (root/'ci-queries').open('a') as out: out.write(json.dumps(sys.argv[1:])+'\\n')
    if os.environ.get('PR7_CI_FAIL') == '1': sys.exit(1)
    pages=root/('ci-job-pages' if '/actions/runs/' in sys.argv[-1] else 'ci-check-pages')
    if pages.exists():
        print(pages.read_text()); sys.exit(0)
    head=sys.argv[-1].split('/commits/')[1].split('/')[0]
    print(json.dumps([{'check_runs':[{'head_sha':head,'status':'completed','conclusion':'success',
                                   'name':'PRIVATE_CI_SENTINEL','output':{'text':'API_KEY=private-ci-value'}}]}]))
elif sys.argv[2]=='view':
    print(json.dumps({'comments':[{'body':stored.read_text()}] if stored.exists() else []}))
else:
    body=sys.stdin.read()
    with stored.open('a') as out: out.write(body)
'''); gh.chmod(0o755)
        self.config = self.repo/'config.sh'
        cap = (ROOT/'templates/scripts/bureau-config.sh').read_text().split('bureau_cap_comment() {\n', 1)[1].split('\n}', 1)[0]
        self.config.write_text('bureau_cap_comment() {\n' + cap + '\n}\n' + '''bureau_ticket_checkpoint() { :; }
get_issue_comments() {
  if [ "${PR7_BAD_TICKET_LOOKUP:-0}" = 1 ]; then echo invalid; return 0; fi
  python3 -c 'import json, os, pathlib; p=pathlib.Path(os.environ["PR7_ROOT"])/"ticket-comment"; print(json.dumps([{"body":p.read_text()}] if p.exists() else []))'
}
post_comment() { printf '%s\\n' "$2" >> "$PR7_ROOT/ticket-comment"; }
_bureau_post_comment() { post_comment "$@"; }
''')

    def cli(self, repo=None, **env):
        command = [sys.executable, '-I', str(PROGRAM), '--repo', str(repo or self.repo), '--issue', self.issue,
                   '--pr', str(self.pr), '--head', self.head, '--url', self.url, '--spec', str(self.spec),
                   '--base', self.base, '--config-script', str(self.config), '--publish']
        result = subprocess.run(command, capture_output=True, text=True, timeout=10,
                                env={**product_environment(), 'PATH':str(self.bin)+os.pathsep+os.environ['PATH'], 'PR7_ROOT':str(self.repo),
                                     'BUREAU_ENV_FILE':'', 'BUREAU_CONFIG':'', **env})
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_render_links_metadata_review_and_privacy(self):
        observation = 'A narrow runner cap required dividing the private canary pass.'
        path = self.store.put_receipt(self.receipt(observation=observation))
        self.assertIn(observation, (self.store.root/'insights.jsonl').read_text())
        wait = self.store.open_wait(self.issue, 'approval', 'decision', 'private reason', 'maintainer', 'code_review', 20)
        self.write_config(session=dict(cost_tracking=True))
        tasks = self.spec.with_name('tasks.md'); tasks.write_text('PRIVATE_TICKET_SENTINEL\n`specs/`\n')
        changed = self.repo / 'docs/extra.md'; changed.parent.mkdir()
        changed.write_text('PRIVATE_DIFF_SENTINEL\nAPI_KEY=private-diff-value\n')
        self.git('add', 'specs', 'docs'); self.git('commit', '-qm', 'test: metadata projection')
        self.head = self.git('rev-parse', 'HEAD')
        cost = self.repo / 'cost'; cost.mkdir()
        (cost / (self.issue + '.jsonl')).write_text(json.dumps(dict(issue=self.issue, stage='qa',
            input_tokens=3, output_tokens=4, cost_usd=.01, raw='RAW_USAGE_SENTINEL', ticket='PRIVATE_TICKET_SENTINEL',
            secret='API_KEY=private-cost-value')) + '\n')
        # Keep the original receipt correlated after adding the privacy canaries.
        path = self.store.put_receipt(self.receipt(observation=observation))
        ci = json.dumps([dict(check_runs=[dict(head_sha=self.head, status='completed', conclusion='success',
                        output=dict(text='PRIVATE_CI_SENTINEL API_KEY=private-ci-value'))])])
        with patch.dict(os.environ, HOME=str(self.home), BUREAU_COST_DIR=str(cost)), patch.object(a, 'bounded', return_value=(0, ci)):
            brief = self.render(verdict='APPROVE', review_head=self.head, ci=a.ci_status(self.repo, self.url, self.head))
        for private in ('file:', str(self.repo), str(self.repo.resolve()), str(self.home), os.environ['HOME'],
                        '$HOME', self.repo.name, self.home.name):
            self.assertNotIn(private, brief, 'brief leaked local identity or absolute path')
        self.assertNotRegex(brief, r'(?<![:/\w])/(?:Users|home|private|var|tmp)/')
        self.assertIn(f'/blob/{self.head}/specs/001-brief/spec.md', brief)
        self.assertIn(f'/compare/{self.base}...{self.head}', brief)
        self.assertIn('receipt ' + path.stem, brief)
        self.assertIn('run ' + self.run + '/manifest', brief)
        self.assertIn('wait ' + wait['wait_id'], brief)
        self.assertIn('`<git common dir>/bureau/evidence/v1`', brief)
        self.assertIn('exit=0', brief); self.assertIn('REVIEW_HEAD=' + self.head, brief)
        self.assertIn(hashlib.sha256(self.raw.read_bytes()).hexdigest(), brief)
        self.assertIn('Final verdict: APPROVE', brief); self.assertIn('missing_acceptance: 0', brief)
        for section in ('**Stage verdicts**', 'CI status: success=1', 'Diff size:', 'Files outside declared scope:',
                        'Review rounds used:', 'Tokens spent', 'Risk tier:'):
            self.assertIn(section, brief)
        for secret in ('RAW_GATE_SENTINEL', 'canary', 'PRIVATE_SPEC_SENTINEL', 'PRIVATE_REVIEW_SENTINEL', 'PRIVATE_COMMAND_SENTINEL', observation,
                       'PRIVATE_TICKET_SENTINEL', 'PRIVATE_DIFF_SENTINEL', 'PRIVATE_CI_SENTINEL', 'RAW_USAGE_SENTINEL',
                       'API_KEY=', 'private-diff-value', 'private-cost-value', 'private-ci-value', '@@ '):
            self.assertNotIn(secret, brief, 'brief privacy leaked raw source bytes')

    def write_config(self, **config):
        (self.repo / '.bureau.json').write_text(json.dumps(config))

    def change_files(self, files):
        self.git('reset', '--hard', self.base)
        for name, content in files.items():
            target = self.repo / name; target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content if isinstance(content, bytes) else content.encode())
        self.git('add', '--', *files); self.git('commit', '-qm', 'test: packet fixture')
        self.head = self.git('rev-parse', 'HEAD')

    def test_packet_diff_counts_and_declared_inventory_at_head(self):
        self.write_config(repo=dict(path_prefix_strip='project/'))
        self.change_files({'change': 'two\nlines\n', 'image.bin': b'\0binary',
                           'specs/001-brief/tasks.md': '`project/change` `specs/`\n'})
        # The overlap gate's committed inventory wins over uncommitted task text.
        self.spec.with_name('tasks.md').write_text('PRIVATE_TICKET_SENTINEL `image.bin`')
        brief = self.render()
        self.assertIn('Diff size: 3 files, 3 insertions, 0 deletions, 1 binary files', brief)
        self.assertIn('Files outside declared scope: 1; `image.bin`', brief)
        (self.repo/'change').write_text('replacement\n'); self.git('add', 'change')
        self.git('commit', '-qm', 'test: count deletions'); self.head = self.git('rev-parse', 'HEAD')
        size = a.diff_size(self.repo, self.base, self.head)
        self.assertEqual((size['files'], size['insertions'], size['deletions'], size['binary']), (3, 2, 0, 1))
        size = a.diff_size(self.repo, self.head, self.base)
        self.assertEqual((size['insertions'], size['deletions']), (0, 2))

    def test_outside_paths_are_bounded_and_unsafe_metadata_withheld(self):
        files = {f'src/file-{i:02}.py':'pass\n' for i in range(22)}
        files.update({'specs/001-brief/tasks.md':'`specs/`\n', 'src/API_KEY=private-value.py':'pass\n'})
        self.change_files(files)
        brief = self.render()
        self.assertIn('Files outside declared scope: 23;', brief)
        self.assertIn('2 additional paths', brief); self.assertIn('1 paths withheld', brief)
        self.assertNotIn('file-20.py', brief); self.assertNotIn('private-value', brief)

    def test_stage_attempt_results_are_pr_and_head_scoped(self):
        ids = []
        for stage, pr, head, code in (('implement', self.pr, self.head, 0), ('qa', self.pr, self.head, 14),
                                      ('qa', self.pr, self.head, 0), ('qa', self.pr + 1, self.head, 0),
                                      ('implement', self.pr, self.base, 14)):
            attempt = self.store.begin_attempt(self.run, self.issue, stage, 'stage', self.repo, head)
            self.store.gate(self.run, attempt, self.raw, head, head, 'fixture', code, pr=pr)
            self.store.end_attempt(self.run, attempt, code, head)
            ids.append(attempt)
        self.completed_round(1, 'deterministic', 'BLOCK')
        brief = self.render()
        for attempt in ids[:3]: self.assertIn('attempt `' + attempt + '`', brief)
        stage_section = brief.split('**Stage verdicts**')[1].split('**Test evidence**')[0]
        for attempt in ids[3:]: self.assertNotIn(attempt, stage_section)
        for expected in ('implement: ok; exit=0', 'qa: failed; exit=14', 'qa: ok; exit=0', 'code_review: BLOCK;', 'spec: missing.'):
            self.assertIn(expected, stage_section)

    def test_stale_cleanup_does_not_credit_verdict_to_replacement_head(self):
        self.completed_round(1, 'deterministic', 'APPROVE')
        approved = self.head
        # The provider receipts and review remain on A; cleanup lands on B.
        self.git('commit', '-qm', 'replacement', '--allow-empty')
        self.head = self.git('rev-parse', 'HEAD')
        self.store.end_attempt(self.run, self.attempt, 20, self.head)
        for retained in (False, True):
            with self.subTest(retained_review_head=retained):
                if retained:
                    self.store.review_round(self.run, self.attempt, 1, 'BUG', 'APPROVE', 'APPROVE',
                                            reviewed_head=approved)
                brief = self.render()
                section = brief.split('**Stage verdicts**')[1].split('**Test evidence**')[0]
                self.assertNotIn('code_review: APPROVE', section)
                self.assertIn('Review receipt/verdict for this HEAD: missing.', brief)
                previous = a.render(self.store, self.repo, self.issue, self.pr, approved, self.url, base=self.base)
                self.assertIn('code_review: APPROVE', previous)

    def test_review_round_count_is_for_pr_across_heads_and_uses_cap(self):
        self.completed_round(1, 'deterministic', 'REQUEST_CHANGES')
        self.completed_round(2, 'deterministic', 'APPROVE', matching=False)
        self.write_config(agents=dict(max_review_rounds=6))
        self.assertIn('Review rounds used: 2 recorded for this PR; cap=6', self.render())
        self.write_config(agents=dict(max_review_cycles=1))
        self.assertIn('cap=2 (effective max_review_rounds)', self.render())
        self.write_config(agents=dict(max_review_rounds='00006', max_review_cycles='01'))
        self.assertIn('cap=6 (effective max_review_rounds)', self.render())

    def test_cost_log_stage_and_total_usage_nulls_and_receipt_fallback(self):
        self.write_config(session=dict(cost_tracking=True))
        cost = self.repo / 'cost'; cost.mkdir(); log = cost / (self.issue + '.jsonl')
        rows = [dict(issue=self.issue, stage=stage, input_tokens=inp, output_tokens=out, cost_usd=usd)
                for stage, inp, out, usd in [('implement', 100, 20, .1), ('qa', 30, 5, .02), ('qa', 10, 2, .01)]]
        log.write_text('\n'.join(json.dumps(row) for row in rows))
        with patch.dict(os.environ, BUREAU_COST_DIR=str(cost)):
            brief = self.render()
            self.assertIn('legacy per-issue cost log fallback; PR/HEAD correlation unavailable', brief)
            self.assertIn('implement: input=100, output=20, estimated cost=$0.100000', brief)
            self.assertIn('qa: input=40, output=7, estimated cost=$0.030000', brief)
            self.assertIn('total: input=140, output=27, estimated cost=$0.130000', brief)
            rows[0]['cost_usd'] = None; log.write_text('\n'.join(json.dumps(row) for row in rows))
            self.assertIn('total: input=140, output=27, estimated cost=missing', self.render())
            log.unlink()
            self.store.put_receipt(self.receipt(usage=dict(input_tokens=12, output_tokens=3, total_cost_usd=.04)))
            brief = self.render()
            self.assertIn('PR/HEAD receipts; one entry per provider attempt', brief)
            self.assertIn('code_review: input=12, output=3, estimated cost=$0.040000', brief)
            unmeasured = self.receipt(); self.store.put_receipt(unmeasured)
            self.assertIn('total: input=missing, output=missing, estimated cost=missing; partial: 1 of 2 attempts measured', self.render())
            log.write_text(json.dumps(dict(issue=self.issue, stage='code_review',
                provider_attempt_id=unmeasured['provider_attempt_id'], input_tokens=5, output_tokens=2, cost_usd=.01)))
            brief = self.render()
            self.assertIn('legacy cost log fallback for 1 attempt', brief)
            self.assertIn('total: input=17, output=5, estimated cost=$0.050000', brief)
            self.write_config(session=dict(cost_tracking=False))
            with patch.dict(os.environ, BUREAU_COST_TRACKING='0'):
                self.assertIn('Tokens spent: missing (cost tracking off)', self.render())

    def test_spending_includes_all_correlated_receipts_despite_implement_log(self):
        self.write_config(session=dict(cost_tracking=True))
        cost = self.repo / 'cost'; cost.mkdir()
        (cost / (self.issue + '.jsonl')).write_text(json.dumps(dict(issue=self.issue, stage='implement',
            input_tokens=100, output_tokens=20, cost_usd=.1)))
        validation = self.validation_merge()
        review = None
        for stage, pr, head, inp, out, usd in (
                ('implement', self.pr, self.base, 100, 20, .1), ('qa', self.pr, self.head, 40, 7, .03),
                ('code_review', self.pr, validation, 12, 3, .04),
                ('qa', self.pr + 1, self.head, 900, 900, 9), ('qa', self.pr, self.base, 900, 900, 9)):
            attempt = self.store.begin_attempt(self.run, self.issue, stage, 'stage', self.repo, head)
            self.store.gate(self.run, attempt, self.raw, head, head, 'fixture', 0, pr=pr)
            receipt = self.receipt(stage=stage, stage_attempt_id=attempt, start_head=head, end_head=head,
                usage=dict(input_tokens=inp, output_tokens=out, total_cost_usd=usd),
                review_inputs=dict(head=self.head, base=self.base, validation_head=validation))
            self.store.put_receipt(receipt)
            # Implement's wrapper may commit after the provider receipt ends.
            self.store.end_attempt(self.run, attempt, 0, self.head if stage == 'implement' else head)
            if stage == 'code_review': review = receipt
        # A repeated manifest link must not create another provider attempt.
        manifest = self.store.manifest_path(self.run)
        record = json.loads(manifest.read_text())
        attempt = next(item for item in record['attempts'] if item['stage'] == 'implement')
        attempt['receipts'] *= 2
        manifest.write_text(json.dumps(record))
        with patch.dict(os.environ, BUREAU_COST_DIR=str(cost)):
            brief = self.render()
            self.assertIn('PR/HEAD receipts; one entry per provider attempt', brief)
            for expected in ('implement: input=100, output=20, estimated cost=$0.100000',
                             'qa: input=40, output=7, estimated cost=$0.030000',
                             'code_review: input=12, output=3, estimated cost=$0.040000',
                             'total: input=152, output=30, estimated cost=$0.170000'):
                self.assertIn(expected, brief)
            self.assertNotIn('legacy cost log fallback', brief)
            # An unmeasured review cannot disappear behind the implement log.
            review.pop('usage'); self.store.put_receipt(review)
            self.assertIn('total: input=missing, output=missing, estimated cost=missing; partial: 2 of 3 attempts measured', self.render())

    def test_ci_counts_are_for_immutable_head_and_allowlist_only(self):
        checks = [dict(head_sha=self.head, conclusion=value, status='completed', name='PRIVATE_CI_SENTINEL')
                  for value in ('success', 'success', 'failure', 'skipped')]
        checks.append(dict(head_sha=self.head, conclusion=None, status='in_progress'))
        with patch.object(a, 'bounded', return_value=(0, json.dumps([dict(check_runs=checks)]))) as query:
            ci = a.ci_status(self.repo, self.url, self.head)
        self.assertEqual(ci.splitlines()[0], 'failure=1, pending=1, skipped=1, success=2; failing=1; failure causes: CI-caused=0, code-caused=0, unknown=1')
        self.assertIn('/commits/' + self.head + '/check-runs', query.call_args.args[0][-1])
        self.assertIn('CI status: ' + ci.splitlines()[0], self.render(ci=ci))
        self.assertNotIn('PRIVATE_CI_SENTINEL', self.render(ci=ci))
        for code, output in ((1, 'PRIVATE_CI_SENTINEL'), (0, 'not json'),
                             (0, json.dumps([dict(check_runs=[dict(head_sha=self.base, conclusion='success')])])),
                             (0, json.dumps([dict(check_runs=[dict(head_sha=self.head, conclusion='PRIVATE_CI_SENTINEL')])]))):
            with patch.object(a, 'bounded', return_value=(code, output)):
                self.assertIsNone(a.ci_status(self.repo, self.url, self.head))
        with patch.object(a, 'bounded', side_effect=OSError('unavailable')):
            self.assertIsNone(a.ci_status(self.repo, self.url, self.head))

    def ci_check(self, identifier=101, conclusion='failure', **fields):
        return dict(id=identifier, head_sha=self.head, status='completed', conclusion=conclusion,
                    details_url=f'https://github.com/test/repo/actions/runs/50/job/{identifier + 1000}',
                    app=dict(id=15368, slug='github-actions'), **fields)

    def ci_step(self, number, name, conclusion='success'):
        return dict(number=number, name=name, status='completed', conclusion=conclusion,
                    started_at='2026-01-01T00:00:00Z', completed_at='2026-01-01T00:01:00Z')

    def ci_job(self, check, steps=None, **fields):
        job = dict(id=check['id'] + 1000, run_id=50, run_attempt=1, head_sha=self.head,
                   status=check['status'], conclusion=check['conclusion'],
                   check_run_url=f'https://api.github.com/repos/test/repo/check-runs/{check["id"]}',
                   runner_id=9, runner_name='fixture-runner', runner_group_id=1,
                   steps=steps if steps is not None else [self.ci_step(1, 'Set up job'),
                       self.ci_step(2, 'Install dependencies'), self.ci_step(3, 'Run tests', 'failure'),
                       self.ci_step(4, 'Complete job')])
        job.update(fields)
        return job

    def ci_snapshot(self, checks, jobs=(), job_pages=None):
        # Exercise the actual page parsing and binding, with transport alone faked.
        responses = [json.dumps([dict(total_count=len(checks), check_runs=checks[:2]),
                                dict(total_count=len(checks), check_runs=checks[2:])])]
        if job_pages is None:
            job_pages = [dict(total_count=len(jobs), jobs=list(jobs)[:1]),
                         dict(total_count=len(jobs), jobs=list(jobs)[1:])]
        responses.append(json.dumps(job_pages))
        def api(command, repo, **kwargs):
            route = command[-1]
            self.assertEqual(command[:7], ['gh', 'api', '--hostname', 'github.com', '--paginate', '--slurp', route])
            self.assertGreater(kwargs.get('timeout', 45), 0); self.assertLessEqual(kwargs.get('timeout', 45), 45)
            if '/commits/' in route:
                self.assertIn('/commits/' + self.head + '/check-runs?per_page=100', route)
                return 0, responses[0]
            self.assertEqual(route, 'repos/test/repo/actions/runs/50/jobs?filter=all&per_page=100')
            return 0, responses[1]
        with patch.object(a, 'bounded', side_effect=api) as query:
            value = a.ci_status(self.repo, self.url, self.head)
        return value, query

    def test_ci_failing_set_covers_every_conclusion_and_separates_cancelled_pending(self):
        conclusions = ('success', 'failure', 'neutral', 'cancelled', 'skipped', 'timed_out',
                       'action_required', 'stale', 'startup_failure')
        checks = [self.ci_check(101 + i, value) for i, value in enumerate(conclusions)]
        for status in ('queued', 'in_progress', 'waiting', 'requested', 'pending'):
            check = self.ci_check(201 + len(checks), None); check['status'] = status; checks.append(check)
        ci, query = self.ci_snapshot(checks)
        summary = ci.splitlines()[0]
        self.assertIn('failing=4;', summary)
        for conclusion in conclusions: self.assertIn(conclusion + '=1', summary)
        self.assertIn('pending=5', summary)
        self.assertIn('failure causes: CI-caused=1, code-caused=0, unknown=3', summary)
        self.assertEqual(ci.count('  - Failing '), 4)
        self.assertEqual(ci.count('  - Cancelled (excluded from failing) '), 1)
        self.assertIn('startup_failure; CI-caused; evidence: startup_failure', ci)
        self.assertNotIn('  - Pending queue ', ci)
        self.assertEqual(query.call_count, 2, 'one jobs collection shared by the run')
        brief = self.render(ci=ci, verdict='APPROVE', review_head=self.head)
        self.assertIn('CI status: ' + summary + ' (HEAD=' + self.head + ').', brief)
        self.assertIn('CI cause labels are evidence only', brief)
        self.assertEqual(brief.count('  - Failing '), 4)
        for forbidden in ('SAFE', 'LOW RISK', 'MERGEABLE', 'NO IMPACT', 'VERIFIED'): self.assertNotIn(forbidden, ci)

    def test_ci_job_steps_classify_each_failure_with_metadata_only_evidence(self):
        checks = [self.ci_check(101 + i) for i in range(5)]
        setup = [self.ci_step(1, 'Set up job'), self.ci_step(2, 'Install dependencies', 'failure'),
                 self.ci_step(3, 'Run tests', 'skipped'), self.ci_step(4, 'Complete job')]
        lost = [self.ci_step(1, 'Set up job'), self.ci_step(2, 'Run tests', 'cancelled'), self.ci_step(3, 'Complete job')]
        checks[2]['output'] = dict(title='The runner has lost communication with the server.', text='PRIVATE_CI_SENTINEL')
        checks[3]['output'] = dict(summary='The job was canceled by GitHub Actions.')
        for check in checks: check['name'] = 'PRIVATE_CI_SENTINEL'
        jobs = [self.ci_job(checks[0]), self.ci_job(checks[1], setup), self.ci_job(checks[2], lost),
                self.ci_job(checks[3], lost), self.ci_job(checks[4], [])]
        other_attempt = self.ci_job(checks[0], setup, id=9000, run_attempt=2,
                                    check_run_url='https://api.github.com/repos/test/repo/check-runs/9000')
        ci, _ = self.ci_snapshot(checks, [other_attempt, *jobs])
        self.assertIn('failure causes: CI-caused=0, code-caused=2, unknown=3', ci)
        for identifier, cause, reason in ((101, 'code-caused', 'step 3 failed after a complete successful or skipped prefix'),
                                         (102, 'code-caused', 'step 2 failed after a complete successful or skipped prefix'),
                                         (103, 'unknown', 'step evidence does not establish a cause'),
                                         (104, 'unknown', 'step evidence does not establish a cause'),
                                         (105, 'unknown', 'step evidence unavailable')):
            line = next(line for line in ci.splitlines() if f'check run {identifier}]' in line)
            self.assertIn(f'; {cause}; evidence: {reason}', line)
        self.assertNotIn('PRIVATE_CI_SENTINEL', ci)
        self.assertNotIn('fixture-runner', ci)

    def test_ci_code_failure_never_becomes_ci_caused_from_names_or_platform_text(self):
        check = self.ci_check(output=dict(title='The runner has lost communication with the server.'))
        check['name'] = 'Setup runner cancelled platform failure'
        for name in ('Setup', 'Install dependencies', 'Complete job', 'Runner lost', None):
            with self.subTest(name=name):
                job = self.ci_job(check); job['steps'][2]['name'] = name
                ci, _ = self.ci_snapshot([check], [job])
                self.assertIn('failing=1; failure causes: CI-caused=0, code-caused=1, unknown=0', ci)
                self.assertIn('; code-caused; evidence: step 3 failed after a complete successful or skipped prefix', ci)
                self.assertNotIn('; CI-caused; evidence:', ci)

    def test_ci_setup_named_assertion_failure_is_code_caused(self):
        check = self.ci_check()
        # The project assertion runs in a step whose display name claims setup.
        steps = [self.ci_step(1, 'Set up job'), self.ci_step(2, 'Setup', 'failure'),
                 self.ci_step(3, 'Run tests', 'skipped')]
        ci, _ = self.ci_snapshot([check], [self.ci_job(check, steps)])
        self.assertIn('failing=1; failure causes: CI-caused=0, code-caused=1, unknown=0', ci)
        self.assertNotIn('; CI-caused; evidence:', ci)

    def test_ci_truncated_failing_tail_with_platform_looking_output_is_unknown(self):
        signals = ('The runner has lost communication with the server.',
                   'The job was canceled by GitHub Actions.')
        for field in ('title', 'summary'):
            for message in signals:
                with self.subTest(field=field, message=message):
                    check = self.ci_check(output={field: message})
                    job = self.ci_job(check)
                    # Preserve matching identities and an assigned runner while
                    # omitting the failing tail from an otherwise valid prefix.
                    job['steps'] = job['steps'][:2]
                    ci, _ = self.ci_snapshot([check], [job])
                    self.assertIn('failing=1; failure causes: CI-caused=0, code-caused=0, unknown=1', ci)
                    self.assertIn('; unknown; evidence: step evidence does not establish a cause', ci)
                    self.assertNotIn('; CI-caused; evidence:', ci)

    def test_ci_authored_output_cannot_establish_runner_loss_or_platform_cancellation(self):
        output = dict(title='The runner has lost communication with the server.',
                      summary='The job was canceled by GitHub Actions.',
                      text='The runner has lost communication with the server.',
                      annotations=[dict(message='The job was canceled by GitHub Actions.')])
        for conclusion in ('failure', 'timed_out', 'action_required', 'cancelled'):
            for step_conclusion in ('success', 'skipped', 'cancelled'):
                with self.subTest(conclusion=conclusion, step_conclusion=step_conclusion):
                    check = self.ci_check(conclusion=conclusion, output=output)
                    check['name'] = 'The job was canceled by GitHub Actions.'
                    steps = [self.ci_step(1, 'The runner has lost communication with the server.', step_conclusion)]
                    ci, _ = self.ci_snapshot([check], [self.ci_job(check, steps)])
                    self.assertIn('; unknown; evidence: step evidence does not establish a cause', ci)
                    self.assertNotIn('; CI-caused; evidence:', ci)
                    if conclusion == 'cancelled':
                        self.assertIn('cancelled=1; failing=0;', ci)
                        self.assertIn('Cancelled (excluded from failing)', ci)
                    else:
                        self.assertIn('failing=1; failure causes: CI-caused=0, code-caused=0, unknown=1', ci)

    def test_ci_omitted_first_step_is_unknown(self):
        check = self.ci_check()
        for failed_name in ('Run tests', 'Install dependencies'):
            with self.subTest(failed_name=failed_name):
                steps = [self.ci_step(2, 'Setup'), self.ci_step(3, failed_name, 'failure'),
                         self.ci_step(4, 'Run tests', 'skipped')]
                ci, _ = self.ci_snapshot([check], [self.ci_job(check, steps)])
                self.assertIn('failing=1; failure causes: CI-caused=0, code-caused=0, unknown=1', ci)

    def test_ci_omitted_interior_step_is_unknown(self):
        check = self.ci_check()
        for failed_name in ('Run tests', 'Install dependencies'):
            with self.subTest(failed_name=failed_name):
                steps = [self.ci_step(1, 'Set up job'), self.ci_step(3, failed_name, 'failure'),
                         self.ci_step(4, 'Run tests', 'skipped')]
                ci, _ = self.ci_snapshot([check], [self.ci_job(check, steps)])
                self.assertIn('failing=1; failure causes: CI-caused=0, code-caused=0, unknown=1', ci)

    def test_ci_code_attribution_requires_runner_and_known_prefix(self):
        check = self.ci_check()
        for runner in (None, 0, -1, True, '9'):
            with self.subTest(runner=runner):
                ci, _ = self.ci_snapshot([check], [self.ci_job(check, runner_id=runner)])
                self.assertIn('failure causes: CI-caused=0, code-caused=0, unknown=1', ci)
        for fields in (dict(status=None), dict(status='in_progress'), dict(conclusion=None),
                       dict(conclusion='unknown'), dict(conclusion='cancelled'), dict(conclusion='timed_out')):
            with self.subTest(fields=fields):
                job = self.ci_job(check)
                job['steps'][1].update(fields)
                ci, _ = self.ci_snapshot([check], [job])
                self.assertIn('failure causes: CI-caused=0, code-caused=0, unknown=1', ci)

    def test_ci_complete_success_or_skipped_prefix_needs_no_step_names(self):
        check = self.ci_check()
        variants = [[self.ci_step(1, 'Setup', 'failure')],
                    [self.ci_step(1, 'Run tests', 'skipped'), self.ci_step(2, 'Setup', 'failure')],
                    [self.ci_step(1, None), self.ci_step(2, None, 'failure')]]
        for steps in variants:
            with self.subTest(steps=steps):
                ci, _ = self.ci_snapshot([check], [self.ci_job(check, list(reversed(steps)))])
                self.assertIn('failure causes: CI-caused=0, code-caused=1, unknown=0', ci)
                self.assertNotIn('; CI-caused; evidence:', ci)

    def test_ci_unknown_for_ambiguous_steps_generic_cancellation_and_unbound_jobs(self):
        check = self.ci_check()
        base = self.ci_job(check)
        variants = [dict(steps=None), dict(steps=[]),
                    dict(steps=[self.ci_step(1, 'Run tests', 'timed_out')]),
                    dict(steps=[self.ci_step(1, 'Setup', 'cancelled'), self.ci_step(2, 'Run tests', 'failure')]),
                    dict(steps=[self.ci_step(1, 'Set up job'), self.ci_step(1, 'Run tests', 'failure')]),
                    dict(steps=[self.ci_step(1, 'Setup'), {**self.ci_step(2, 'Run tests', 'failure'), 'status': 'in_progress'}]),
                    dict(head_sha=self.base), dict(check_run_url='https://api.github.com/repos/other/repo/check-runs/101'),
                    dict(run_id=51), dict(id=999), dict(conclusion='cancelled'), dict(status='in_progress')]
        for fields in variants:
            with self.subTest(fields=fields):
                ci, _ = self.ci_snapshot([check], [{**base, **fields}])
                self.assertIn('failing=1; failure causes: CI-caused=0, code-caused=0, unknown=1', ci)
        for title in ('The operation was canceled.', 'A runner might have failed', 'Run tests failed'):
            cancelled = self.ci_check(conclusion='cancelled', output=dict(title=title))
            ci, _ = self.ci_snapshot([cancelled], [self.ci_job(cancelled, [self.ci_step(1, 'Run tests', 'cancelled')])])
            self.assertIn('failing=0;', ci)
            self.assertIn('Cancelled (excluded from failing)', ci)
            self.assertIn('; unknown; evidence:', ci)
            self.assertNotIn('; CI-caused; evidence:', ci)
        for pointer in ('https://other.invalid/test/repo/actions/runs/50/job/1101', None, {}, 'invalid'):
            with self.subTest(pointer=pointer):
                check['details_url'] = pointer
                ci, query = self.ci_snapshot([check], [base])
                self.assertEqual(query.call_count, 1)
                self.assertIn('unknown=1', ci)
        ci, _ = self.ci_snapshot([self.ci_check()], [base, base])
        self.assertIn('unknown=1', ci)

    def test_ci_queue_grace_and_platform_cancellation_stay_outside_failing_total(self):
        self.write_config(agents=dict(merge_ci_queued_grace_seconds=60))
        queued = self.ci_check(conclusion=None); queued['status'] = 'queued'
        queued['started_at'] = '2025-01-01T00:00:00Z'
        job = self.ci_job(queued, [], runner_id=0, runner_name='', created_at='2026-01-01T00:00:00Z')
        now = 1767225600
        for age in (59, 60):
            with self.subTest(age=age), patch('time.time', return_value=now + age):
                ci, _ = self.ci_snapshot([queued], [job])
                self.assertIn('pending=1; failing=0; failure causes: CI-caused=0, code-caused=0, unknown=0', ci)
                self.assertEqual('Pending queue' in ci, age == 60)
                if age == 60: self.assertIn('; CI-caused; evidence: no runner assigned for at least 60 seconds', ci)
        for fields in (dict(runner_id=8, runner_name='runner'), dict(created_at='unreadable')):
            with patch('time.time', return_value=now + 60):
                ci, _ = self.ci_snapshot([queued], [{**job, **fields}])
            self.assertNotIn('Pending queue', ci)
        for fields in ({}, dict(created_at=None), dict(created_at='unreadable')):
            without_created = {key: value for key, value in job.items() if key != 'created_at'}
            unavailable = {**without_created, **fields}
            with self.subTest(job_timestamp=fields), patch('time.time', return_value=now + 60):
                ci, _ = self.ci_snapshot([queued], [unavailable])
                self.assertEqual(a.ci_cause(queued, unavailable, 60, now + 60)[0], 'unknown')
                self.assertIn('pending=1; failing=0; failure causes: CI-caused=0, code-caused=0, unknown=0', ci)
                self.assertNotIn('Pending queue', ci)
                self.assertNotIn('; CI-caused; evidence:', ci)
        cancelled = self.ci_check(conclusion='cancelled', output=dict(title='The job was canceled by GitHub Actions.'))
        ci, _ = self.ci_snapshot([cancelled], [self.ci_job(cancelled, [self.ci_step(1, 'Set up job'), self.ci_step(2, 'Run tests', 'cancelled')])])
        self.assertIn('cancelled=1; failing=0; failure causes: CI-caused=0, code-caused=0, unknown=0', ci)
        self.assertIn('Cancelled (excluded from failing)', ci)
        self.assertIn('; unknown; evidence: step evidence does not establish a cause', ci)
        self.assertNotIn('; CI-caused; evidence:', ci)

    def test_ci_budget_exhaustion_preserves_counts_and_falls_back_to_unknown(self):
        checks = [self.ci_check(), self.ci_check(102)]
        checks[1]['details_url'] = 'https://github.com/test/repo/actions/runs/51/job/1102'
        pages = json.dumps([dict(total_count=2, check_runs=checks)])
        # Check collection consumes the budget. Neither jobs request can start.
        with patch('time.monotonic', side_effect=[0, 0, 89, 90, 91]), \
                patch.object(a, 'bounded', return_value=(0, pages)) as query:
            ci = a.ci_status(self.repo, self.url, self.head)
        self.assertEqual(query.call_count, 1)
        self.assertIn('failure=2; failing=2; failure causes: CI-caused=0, code-caused=0, unknown=2', ci)
        self.assertEqual(ci.count('; unknown; evidence:'), 2)
        # Jobs start with ten seconds left and time out, with no reset deadline.
        with patch('time.monotonic', side_effect=[0, 0, 80, 80, 91]), \
                patch.object(a, 'bounded', side_effect=[(0, pages), subprocess.TimeoutExpired('fixture', 10)]) as query:
            ci = a.ci_status(self.repo, self.url, self.head)
        self.assertEqual(query.call_count, 2)
        self.assertEqual(query.call_args.kwargs.get('timeout', 45), 10)
        self.assertIn('unknown=2', ci)

    def test_ci_missing_malformed_or_partial_job_pages_degrade_only_attribution(self):
        check = self.ci_check(); job = self.ci_job(check)
        for pages in ([dict(total_count=2, jobs=[job])], [dict(total_count=1, jobs=[job]), dict(total_count=2, jobs=[])],
                      [dict(total_count=1, jobs=[None])], [dict(jobs=[job])], [dict(jobs='unreadable')], []):
            with self.subTest(pages=pages):
                ci, _ = self.ci_snapshot([check], job_pages=pages)
                self.assertIn('failure=1; failing=1; failure causes: CI-caused=0, code-caused=0, unknown=1', ci)
        for failure in (OSError('unavailable'), subprocess.TimeoutExpired('fixture', 1)):
            with patch.object(a, 'bounded', side_effect=[(0, json.dumps([dict(check_runs=[check])])), failure]):
                ci = a.ci_status(self.repo, self.url, self.head)
            self.assertIn('failing=1;', ci); self.assertIn('unknown=1', ci)

    def test_ci_failure_attribution_is_frozen_across_delivery_retries(self):
        self.cli_fixture()
        check = self.ci_check(); job = self.ci_job(check)
        (self.repo/'ci-check-pages').write_text(json.dumps([dict(total_count=1, check_runs=[check])]))
        (self.repo/'ci-job-pages').write_text(json.dumps([dict(total_count=1, jobs=[job])]))
        self.cli(PR7_BAD_TICKET_LOOKUP='1')
        first = (self.repo/'pr-comment').read_text()
        self.assertIn('failing=1; failure causes: CI-caused=0, code-caused=1, unknown=0', first)
        self.assertIn('; code-caused; evidence: step 3 failed after a complete successful or skipped prefix', first)
        self.assertEqual(len((self.repo/'ci-queries').read_text().splitlines()), 2)
        # A retry cannot reclassify the already frozen PR/HEAD from newer job data.
        (self.repo/'ci-job-pages').write_text('unreadable')
        self.cli()
        self.assertEqual((self.repo/'ticket-comment').read_text().strip(), first.strip())
        self.assertEqual((self.repo/'pr-comment').read_text(), first)
        self.assertEqual(len((self.repo/'ci-queries').read_text().splitlines()), 2)

    def test_ci_failure_still_publishes_once_and_freezes_unavailable(self):
        self.cli_fixture(); self.cli(PR7_CI_FAIL='1')
        for name in ('ticket-comment', 'pr-comment'):
            self.assertIn('CI status: unavailable', (self.repo / name).read_text())
        self.cli()
        self.assertEqual(len((self.repo / 'ci-queries').read_text().splitlines()), 1)
        for name in ('ticket-comment', 'pr-comment'):
            self.assertEqual((self.repo / name).read_text().count('<!-- bureau-acceptance:'), 1)

    def test_ci_collection_runs_outside_evidence_store_lock(self):
        def query(*args, **kwargs):
            with self.store.guard(): pass
            return 0, json.dumps([dict(check_runs=[])])
        def build():
            with patch.object(a, 'bounded', side_effect=query):
                return self.render(ci=a.ci_status(self.repo, self.url, self.head))
        record = a.publish(self.store, self.issue, self.pr, self.head, build, lambda *_: True)
        self.assertIn('CI status: 0 check runs', record['body'])

    def test_workflow_is_high(self):
        self.change_files({'.github/workflows/check.yml':'name: check\n'})
        self.assertIn('Risk tier: high;', self.render(), 'workflow must be high risk')

    def test_risk_tiers_and_facts(self):
        cases = [({'docs/guide.md':'short\n'}, 'low'), ({'tests/test_feature.py':'pass\n'}, 'low'),
                 ({'src/feature.py':'pass\n'}, 'normal'), ({'config/runtime.ini':'mode=safe\n'}, 'high'),
                 ({'package.json':'{}\n', 'yarn.lock':'bump\n'}, 'high'), ({'go.sum':'bump\n'}, 'high'),
                 ({'setup.py':'dependencies = []\n'}, 'high'), ({'.editorconfig':'root = true\n'}, 'high'),
                 ({'src/large.py':'line\n' * 1000}, 'high'), ({'CLAUDE.md':'agent\n'}, 'high'),
                 ({'nested/AGENTS.md':'agent\n'}, 'high'), ({'.claude/skill.md':'agent\n'}, 'high'),
                 ({'AGENTS.override.md':'agent\n'}, 'high'),
                 ({'.codex/instructions.md':'agent\n'}, 'high'), ({'.mcp.json':'{}\n'}, 'high'),
                 ({'scripts/bureau-stage.md':'agent\n'}, 'high'), ({'.env':'KEY=value\n'}, 'high'),
                 ({f'docs/page-{i}.md':'short\n' for i in range(6)}, 'normal'),
                 ({'docs/big.md':'line\n' * 101}, 'normal'), ({'docs/picture.bin':b'\0binary'}, 'normal')]
        for files, tier in cases:
            with self.subTest(files=list(files)):
                self.change_files(files); brief = self.render(verdict='APPROVE', review_head=self.head)
                self.assertIn('Risk tier: ' + tier + ';', brief)
                self.assertIn('Final verdict: APPROVE;', brief)
                self.assertIn('- Risk tier is advisory only: it changes no routing, holds, verdicts or merge decision; `agents.merge_mode` decides who merges.', brief)
                self.assertIn('changed lines', brief)
        self.write_config(agents=dict(risk_tier=dict(sensitive_patterns=['docs/private/*'])))
        self.change_files({'docs/private/guide.md':'short\n'})
        self.assertIn('Risk tier: high;', self.render())

    def test_invalid_risk_configuration_exits_with_config_error(self):
        values = [None, False, [], {'unknown':1}, {'low_max_files':True}, {'low_max_files':-1},
                  {'low_max_changed_lines':'10'}, {'high_min_changed_lines':1.5},
                  {'low_max_changed_lines':1000}, {'docs_patterns':'docs/*'},
                  {'sensitive_patterns':[42]}, {'test_patterns':['../tests/*']}, {'docs_patterns':['bad\npattern']}]
        for value in values:
            with self.subTest(value=value):
                self.write_config(agents=dict(risk_tier=value))
                result = subprocess.run(['bash', '-c', 'source "$1"; echo unexpected', 'fixture',
                                         str(PROGRAM.with_name('bureau-config.sh'))], cwd=self.repo,
                                        env={**product_environment(), 'BUREAU_CONFIG':str(self.repo / '.bureau.json')},
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 24, result.stdout + result.stderr)
                self.assertIn('invalid agents.risk_tier configuration', result.stderr)
                self.assertNotIn('unexpected', result.stdout)

    def test_risk_configuration_preserves_verdict_and_merge_routing(self):
        # Exercise the real decision/config helpers and manual pipeline entry;
        # no provider, Linear or GitHub command can authorize a merge here.
        script = '''source "$1"
for verdict in APPROVE REQUEST_CHANGES BLOCK; do
  decide_review_verdict "$verdict" 0 0 true 0 3 1 4
done
printf 'mode=%s\\n' "$BUREAU_MERGE_MODE"
for stage in merge rebase; do
  if agent_enabled "$stage"; then printf '%s=enabled\\n' "$stage"; else printf '%s=disabled\\n' "$stage"; fi
done
'''
        for mode in ('auto', 'manual'):
            results = []
            for risk in (None, {}, dict(sensitive_patterns=['src/*'], low_max_files=0)):
                agents = dict(merge_mode=mode, merge=True, rebase=True)
                if risk is not None: agents['risk_tier'] = risk
                self.write_config(agents=agents)
                env = {**product_environment(), 'BUREAU_CONFIG':str(self.repo / '.bureau.json')}
                result = subprocess.run(['bash', '-c', script, 'fixture', str(PROGRAM.with_name('bureau-config.sh'))],
                                        cwd=self.repo, env=env, capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(result.stdout.splitlines()[:3], ['APPROVE', 'REQUEST_CHANGES', 'BLOCK'])
                self.assertIn('mode=' + mode, result.stdout)
                for stage in ('merge', 'rebase'):
                    self.assertIn(stage + ('=disabled' if mode == 'manual' else '=enabled'), result.stdout)
                results.append(result.stdout)
                if mode == 'manual':
                    for stage in ('merge', 'rebase'):
                        result = subprocess.run(['bash', str(PROGRAM.with_name(stage + '-pipeline.sh'))],
                                                cwd=self.repo, env=env, capture_output=True, text=True, timeout=10)
                        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                        self.assertIn('manual', result.stdout)
            self.assertEqual(results, [results[0]] * 3)

    def validation_merge(self):
        self.git('checkout', '-qb', 'advanced-base', self.base)
        (self.repo / 'base-only').write_text('base advanced')
        self.git('add', 'base-only'); self.git('commit', '-qm', 'advance base')
        self.base = self.git('rev-parse', 'HEAD')
        self.git('update-ref', 'refs/remotes/origin/main', self.base)
        self.git('checkout', '-q', 'main')
        self.git('merge', '--no-ff', '--no-edit', self.base)
        validation = self.git('rev-parse', 'HEAD')
        self.assertNotEqual(validation, self.head)
        self.assertEqual(self.git('rev-list', '--parents', '-n', '1', validation).split(), [validation, self.head, self.base])
        return validation

    def test_review_receipt_matches_actual_diverged_base_validation_merge(self):
        validation = self.validation_merge()
        inputs = dict(head=self.head, base=self.base, validation_head=validation)
        path = self.store.put_receipt(self.receipt(start_head=validation, end_head=validation, review_inputs=inputs))
        brief = self.render(verdict='APPROVE', review_head=self.head)
        self.assertIn('receipt ' + path.stem, brief)
        self.assertIn('Validation merge: ' + validation, brief)
        self.assertIn('verified parents', brief)
        self.assertIn('Provider verdict: APPROVE', brief)

    def test_receipt_keeps_gate_attempts_with_review_only_inputs(self):
        inputs = dict(head=self.head, base=self.base, validation_head=self.head)
        execution = dict(attempt_id=uuid.uuid4().hex, gate_id='1'*64, command_id='repo.test_command',
                         command_sha256='1'*64, head=self.head, end_head=self.head, normalized_exit=1,
                         source='codex.command_execution', environment='sandbox', abort=None,
                         call_id_sha256='2'*64, duration_seconds=.1, bytes=3, sha256='3'*64, stage_log=None)
        for stage in ('code_review', 'implement', 'qa'):
            with self.subTest(stage=stage):
                path = self.store.put_receipt(self.receipt(stage=stage, gate_attempts=[execution], review_inputs=inputs))
                stored = json.loads(path.read_text())
                self.assertEqual(stored['gate_attempts'], [execution])
                self.assertEqual(stored.get('review_inputs'), inputs if stage == 'code_review' else None)

    def test_review_receipt_rejects_uncorrelated_validation_heads(self):
        validation = self.validation_merge()
        inputs = dict(head=self.head, base=self.base, validation_head=validation)
        (self.repo / 'after-review').write_text('unreviewed')
        self.git('add', 'after-review'); self.git('commit', '-qm', 'after validation')
        later = self.git('rev-parse', 'HEAD')
        for changes in ({'review_inputs': None},
                        {'review_inputs': {**inputs, 'head': self.base}},
                        {'review_inputs': {**inputs, 'base': self.head}},
                        {'review_inputs': {**inputs, 'validation_head': self.head}},
                        {'start_head': self.head}, {'end_head': later},
                        {'start_head': later, 'end_head': later, 'review_inputs': {**inputs, 'validation_head': later}}):
            with self.subTest(changes=changes):
                receipt = self.receipt(start_head=validation, end_head=validation, review_inputs=inputs)
                receipt.update(changes); path = self.store.put_receipt(receipt)
                self.assertIn('Review receipt/verdict for this HEAD: missing.', self.render())
                path.unlink()

    def test_absent_evidence_is_explicit(self):
        brief = a.render(self.store, self.repo, 'OTHER-1', 9, self.head, self.url, spec=None)
        for value in ('Spec intent: missing', 'Gate records (exit/digest): missing', 'Final verdict: missing',
                      'Review receipt/verdict for this HEAD: missing', 'Run manifest: missing', 'Wait records: missing',
                      'spec: missing', 'declared files: missing', 'CI status: unavailable',
                      'Review rounds used: 0 recorded', 'Tokens spent: missing'):
            self.assertIn(value, brief)
        brief = a.render(self.store, self.repo, 'OTHER-1', 9, self.head, self.url, base='f' * 40)
        self.assertIn('Diff size: missing', brief)
        self.assertIn('diff metadata: missing; low cannot be established', brief)

    def test_old_head_gate_is_not_current(self):
        (self.repo / 'change').write_text('next'); self.git('add', '.'); self.git('commit', '-qm', 'next')
        self.head = self.git('rev-parse', 'HEAD')
        self.assertIn('other/missing HEAD', self.render())

    def test_wait_and_missing_original(self):
        receipt = self.receipt(); self.store.put_receipt(receipt)
        Path(receipt['provider_logs'], 'final.txt').unlink()
        wait = self.store.open_wait(self.issue, 'approval', 'decision', 'private reason', 'maintainer', 'code_review', 20, self.run, self.head, self.pr)
        brief = self.render()
        self.assertIn('original result unavailable', brief)
        self.assertIn('Wait: decision', brief)
        self.assertNotIn('private reason', brief)

    def test_invalid_receipt_and_wait_metadata_do_not_echo_source_text(self):
        path = self.store.put_receipt(self.receipt())
        value = json.loads(path.read_text()); value['result_sha256'] = 'RAW_GATE_SENTINEL'
        value.pop('provider_logs'); path.write_text(json.dumps(value))
        wait = self.store.open_wait(self.issue, 'approval', 'decision', 'private reason', 'maintainer', 'code_review', 20)
        wait_path = self.store.root/'waits'/(wait['wait_id']+'.json')
        value = json.loads(wait_path.read_text()); value.update(stage='RAW_GATE_SENTINEL',exit_code='RAW_GATE_SENTINEL')
        wait_path.write_text(json.dumps(value))
        brief = self.render()
        self.assertNotIn('RAW_GATE_SENTINEL', brief)
        self.assertIn('result sha256=missing', brief)
        self.assertIn('exit=missing', brief)

    def test_publish_independent_retry_and_changed_head(self):
        calls = []
        def delivery(destination, body):
            calls.append((destination, body)); return destination == 'ticket'
        record = a.publish(self.store, self.issue, self.pr, self.head, self.render, delivery)
        self.assertEqual((record['ticket'], record['pull_request']), ('delivered', 'pending'))
        self.assertEqual([c[0] for c in calls], ['ticket', 'pull_request'])
        calls.clear()
        record = a.publish(self.store, self.issue, self.pr, self.head, lambda: 'different content', lambda d, b: calls.append((d, b)) or True)
        self.assertEqual([c[0] for c in calls], ['pull_request'])
        self.assertEqual(calls[0][1], record['body'])
        calls.clear()
        a.publish(self.store, self.issue, self.pr, self.head, self.render, lambda d, b: calls.append(d) or True)
        self.assertEqual(calls, [])
        a.publish(self.store, self.issue, self.pr, 'b' * 40, lambda: 'new HEAD', lambda d, b: calls.append(d) or True)
        self.assertEqual(calls, ['ticket', 'pull_request'])

    def test_reverse_failure_and_exception_are_pending(self):
        calls = []
        def fail(destination, body):
            calls.append(destination)
            if destination == 'ticket': raise ValueError('API malformed JSON')
            return True
        a.publish(self.store, self.issue, self.pr, self.head, self.render, fail)
        calls.clear()
        a.publish(self.store, self.issue, self.pr, self.head, self.render, lambda d, b: calls.append(d) or True)
        self.assertEqual(calls, ['ticket'])

    def test_pre_fix_pending_body_is_rendered_without_private_paths(self):
        unsafe = '[manifest](file:///Users/canary-private-operator/private-client/.git/manifest.json)'
        a.publish(self.store, self.issue, self.pr, self.head, lambda: unsafe, lambda d, b: d == 'ticket')
        calls = []
        record = a.publish(self.store, self.issue, self.pr, self.head, self.render,
                           lambda d, b: calls.append((d, b)) or True)
        self.assertEqual([d for d, _ in calls], ['pull_request'])
        self.assertEqual(calls[0][1], record['body'])
        self.assertNotIn('file:', record['body'])
        self.assertNotIn('canary-private-operator', record['body'])
        self.assertEqual(record['body_sha256'], hashlib.sha256(record['body'].encode()).hexdigest())

    def test_cli_remote_markers_recover_lost_acknowledgments(self):
        observation = 'A narrow runner cap required dividing the private canary pass.'
        self.store.put_receipt(self.receipt(observation=observation))
        self.assertIn(observation, (self.store.root/'insights.jsonl').read_text())
        self.cli_fixture(); self.cli()
        path = self.store.root/'acceptance'/f'{self.pr}-{self.head}.json'
        record = json.loads(path.read_text()); record.update(ticket='pending',pull_request='pending')
        path.write_text(json.dumps(record))
        self.cli()
        for name in ('ticket-comment', 'pr-comment'):
            self.assertEqual((self.repo/name).read_text().count('<!-- bureau-acceptance:'), 1)
            self.assertNotIn(observation, (self.repo/name).read_text(), 'brief transport leaked local insight')
        self.assertEqual(json.loads(path.read_text())['ticket'], 'delivered')

    def test_cli_bad_ticket_response_does_not_prevent_pr_delivery(self):
        self.cli_fixture(); self.cli(PR7_BAD_TICKET_LOOKUP='1')
        self.assertFalse((self.repo/'ticket-comment').exists())
        self.assertTrue((self.repo/'pr-comment').exists())
        self.cli()
        for name in ('ticket-comment', 'pr-comment'):
            self.assertEqual((self.repo/name).read_text().count('<!-- bureau-acceptance:'), 1)

    def test_cli_retry_keeps_explicit_saved_head_when_resolving_url(self):
        self.cli_fixture(); self.cli()
        receipt = self.store.root/'acceptance'/f'{self.pr}-{self.head}.json'
        value = json.loads(receipt.read_text()); value['ticket'] = 'pending'; receipt.write_text(json.dumps(value))
        gh = self.bin/'gh'
        source = gh.read_text().replace("if sys.argv[2]=='view':", """if 'number,headRefOid,baseRefOid,url' in sys.argv:
    print(json.dumps({'number':7, 'headRefOid':'b'*40, 'baseRefOid':'c'*40, 'url':'https://github.com/test/repo/pull/7'}))
elif sys.argv[2]=='view':""")
        gh.write_text(source)
        command = [sys.executable, '-I', str(PROGRAM), '--repo', str(self.repo), '--issue', self.issue,
                   '--pr', str(self.pr), '--head', self.head, '--config-script', str(self.config), '--publish']
        result = subprocess.run(command, capture_output=True, text=True, timeout=10,
                                env={**product_environment(), 'PATH':str(self.bin)+os.pathsep+os.environ['PATH'], 'PR7_ROOT':str(self.repo),
                                     'BUREAU_ENV_FILE':'', 'BUREAU_CONFIG':''})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(list(receipt.parent.glob('*.json'))), 1)
        self.assertEqual(json.loads(receipt.read_text())['ticket'], 'delivered')

    def test_git_and_gh_filter_secrets_and_shell_startup(self):
        self.cli_fixture()
        original_git = shutil.which('git')
        shim = self.bin/'git'
        shim.write_text('#!'+sys.executable+'\nimport json,os,pathlib,sys\n'
                        '(pathlib.Path(os.environ["PR7_ROOT"])/"git-env.json").write_text(json.dumps(dict(os.environ)))\n'
                        'os.execv('+repr(original_git)+', ['+repr(original_git)+']+sys.argv[1:])\n')
        shim.chmod(0o755)
        startup = self.repo/'startup.sh'; marker = self.repo/'startup-ran'
        startup.write_text('touch "'+str(marker)+'"\n')
        probes = dict(LINEAR_API_KEY='linear-probe-123456',TELEGRAM_BOT_TOKEN='telegram-probe-123456',
                      COPY_OF_KEY='prefix-linear-probe-123456-suffix',GH_TOKEN='github-probe-123456',
                      HERDR_PANE_ID='operator-pane',BASH_ENV=str(startup),ENV=str(startup))
        # The trusted shell API callback must still have the Linear credential.
        self.config.write_text(self.config.read_text().replace('post_comment() {',
                               'post_comment() { [ "$LINEAR_API_KEY" = linear-probe-123456 ] || return 1;'))
        self.cli(**probes)
        for tool in ('git','gh'):
            environ = json.loads((self.repo/(tool+'-env.json')).read_text())
            for key in ('LINEAR_API_KEY','TELEGRAM_BOT_TOKEN','COPY_OF_KEY','HERDR_PANE_ID','BASH_ENV','ENV'):
                self.assertNotIn(key,environ.keys())
            self.assertEqual(environ.get('GH_TOKEN'),probes['GH_TOKEN'] if tool=='gh' else None)
        self.assertFalse(marker.exists())
        self.assertTrue((self.repo/'ticket-comment').exists())

    def test_ticket_callback_reloads_private_env(self):
        self.cli_fixture()
        envfile=self.repo/'.env'; envfile.write_text('LINEAR_API_KEY=dotenv-only-probe\n')
        source='source "'+str(ROOT/'templates/scripts/bureau-env.sh')+'"\n'
        config=self.config.read_text().replace('post_comment() {',
                    'post_comment() { [ "$LINEAR_API_KEY" = dotenv-only-probe ] && [ "$API_KEY" = dotenv-only-probe ] || return 1;')
        self.config.write_text(source+config)
        self.cli(BUREAU_ENV_FILE=str(envfile), LINEAR_API_KEY='')
        self.assertTrue((self.repo/'ticket-comment').exists())
        record=json.loads(next((self.store.root/'acceptance').glob('*.json')).read_text())
        self.assertEqual(record['ticket'],'delivered')

    def test_linked_worktree_shares_delivery_and_insights(self):
        self.cli_fixture(); self.cli()
        linked = self.repo/'linked-worktree'
        self.git('worktree', 'add', '--quiet', '--detach', str(linked), self.head)
        self.cli(repo=linked)
        for name in ('ticket-comment', 'pr-comment'):
            self.assertEqual((self.repo/name).read_text().count('<!-- bureau-acceptance:'), 1)
        common = a.git(linked, 'rev-parse', '--git-common-dir')
        shared = e.Store((linked/Path(common)).resolve()/'bureau')
        receipt = self.receipt(); shared.put_receipt(receipt); self.store.put_receipt(receipt)
        self.assertEqual(shared.root.resolve(), self.store.root.resolve())
        self.assertEqual(len((shared.root/'insights.jsonl').read_text().splitlines()), 1)

    def test_receipt_collects_once_and_keeps_metadata_private(self):
        receipt = self.receipt(); path = self.store.put_receipt(receipt)
        self.store.put_receipt(receipt)
        self.assertTrue((self.store.root / 'insights.jsonl').exists(), 'valid emitted observation absent')
        rows = [json.loads(line) for line in (self.store.root / 'insights.jsonl').read_text().splitlines()]
        self.assertEqual(len(rows), 1, 'valid emitted observation absent or duplicated')
        self.assertEqual(rows[0]['observation'], receipt['structured_result']['insights'][0])
        for key in ('issue', 'stage', 'run_id', 'provider_attempt_id', 'stage_attempt_id'):
            self.assertEqual(rows[0][key], receipt[key])
        self.assertIsInstance(rows[0]['timestamp'], (float, int))
        self.assertNotIn('PRIVATE_REVIEW_SENTINEL', path.read_text())
        self.assertEqual((self.store.root / 'insights.jsonl').stat().st_mode & 0o777, 0o600)

    def test_old_empty_and_malformed_insights(self):
        for items in (None, [], {}, ['good', 4], 'text', ['x' * 281], ['x'] * 4, ['a\nb']):
            receipt = self.receipt()
            if items is None: receipt['structured_result'].pop('insights')
            else: receipt['structured_result']['insights'] = items
            self.store.put_receipt(receipt)
        self.assertFalse((self.store.root / 'insights.jsonl').exists())

    def test_insights_filter_credentials_paths_and_raw_output_before_persistence(self):
        canaries = [name + '=CANARY_VALUE' for name in ('TOKEN', 'API_KEY', 'client_secret', 'PASSWORD', 'AUTH', 'COOKIE', 'SESSION')]
        canaries += [prefix + 'CANARY_VALUE' for prefix in ('ghp_', 'gho_', 'github_pat_', 'sk-', 'lin_api_', 'xoxb-', 'AKIA')]
        canaries += ['-----BEGIN PRIVATE KEY-----', '-----BEGIN CERTIFICATE-----', 'a' * 32,
                    'ABCDEF0123456789' * 2, 'QWxhZGRpbjpvcGVuIHNlc2FtZUNhbmFyeQ==',
                    'https://canary-user:canary-pass@example.invalid/api', 'ssh://canary-user@example.invalid/repo',
                    '/Users/canary-private-operator/project', '/home/canary-user/project', '/root/.config',
                    r'C:\Users\canary-user\project', str(self.home / 'private-file'),
                    '[INFO] CANARY_RAW_OUTPUT', 'INFO: CANARY_RAW_OUTPUT', '2026-10-24T12:30:00Z CANARY_RAW_OUTPUT',
                    '12:30:00 CANARY_RAW_OUTPUT', 'npm ERR! CANARY_RAW_OUTPUT', '$ printenv CANARY_RAW_OUTPUT',
                    '> node CANARY_RAW_OUTPUT', '+ export CANARY_RAW_OUTPUT', '{"raw":"CANARY_RAW_OUTPUT"}',
                    'total 42', '-rw-r--r-- 1 canary staff 42 file', 'Traceback (most recent call last):',
                    'ok 1 - CANARY_RAW_OUTPUT', '2 passed in 0.4s']
        safe = 'The runner cap required splitting a test pass.'
        for canary in canaries:
            with self.subTest(canary=canary), patch.object(e.os, 'write') as warning:
                receipt = self.receipt()
                receipt['structured_result']['insights'] = [canary, safe]
                path = self.store.put_receipt(receipt)
                self.assertTrue(path.exists(), 'advisory filtering must preserve completion')
                self.assertEqual(json.loads(path.read_text())['normalized_exit'], 0)
                rows = [json.loads(line) for line in (self.store.root / 'insights.jsonl').read_text().splitlines()]
                attempt_rows = [r for r in rows if r['provider_attempt_id'] == receipt['provider_attempt_id']]
                self.assertEqual([r['observation'] for r in attempt_rows], [safe])
                self.assertTrue(warning.called, 'filtered observation needs a content-free warning')
                self.assertNotIn(canary.encode(), b''.join(c.args[1] for c in warning.call_args_list))

    def test_insights_multiline_canaries_preserve_success_without_persistence(self):
        for canary in ('CANARY_OUTPUT\nnext line', 'CANARY_OUTPUT\rnext line', 'CANARY_OUTPUT\u2028next line', '\x1b[31mCANARY_OUTPUT'):
            with self.subTest(canary=canary), patch.object(e.os, 'write') as warning:
                receipt = self.receipt(observation=canary)
                path = self.store.put_receipt(receipt)
                self.assertEqual(json.loads(path.read_text())['normalized_exit'], 0)
                self.assertFalse((self.store.root / 'insights.jsonl').exists())
                self.assertTrue(warning.called)
                self.assertNotIn(canary.encode(), b''.join(c.args[1] for c in warning.call_args_list))

    def test_concurrent_append(self):
        receipts = [self.receipt(observation='Observation ' + str(i) + '.') for i in range(12)]
        with concurrent.futures.ProcessPoolExecutor(max_workers=2) as pool:
            list(pool.map(append_observation, [(self.repo / '.git/bureau', receipt) for receipt in receipts] * 2))
        rows = [json.loads(line) for line in (self.store.root / 'insights.jsonl').read_text().splitlines()]
        self.assertEqual(len(rows), 12)
        self.assertEqual(len({r['provider_attempt_id'] for r in rows}), 12)

    def test_corrupt_brief_does_not_block_receipts(self):
        path = self.store.root/'acceptance'/'invalid.json'; path.parent.mkdir()
        path.write_text('RAW_CORRUPTION_SENTINEL')
        self.store.put_receipt(self.receipt())
        self.assertFalse(path.exists())
        for record in (self.store.root/'quarantine').glob('*.json'):
            self.assertNotIn('RAW_CORRUPTION_SENTINEL', record.read_text())


if __name__ == '__main__': unittest.main()
