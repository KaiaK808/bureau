"""Inventory publication transports and require review of every added call site."""
import ast
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
from unittest import mock
from collections import Counter
from pathlib import Path
import re
import subprocess
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'templates/scripts'
VERBS = ('comment', 'create', 'merge', 'review', 'edit')
SCRIPT_TYPES = ('.sh', '.py', '.js', '.mjs')
GH = r'''\bgh(?:\s+(?:(?:--repo|--hostname)(?:=[^\s]+|\s+(?:"[^"]*"|'[^']*'|[^\s]+))|-R(?:[^\s]+|\s+(?:"[^"]*"|'[^']*'|[^\s]+))))*'''


def gh_kind(items):
    index = 1
    while index < len(items):
        item = items[index]
        if item in ('--repo', '-R', '--hostname'): index += 2
        elif isinstance(item, str) and (item.startswith(('--repo=', '--hostname=')) or item.startswith('-R')): index += 1
        else: break
    command = items[index:]
    if not command: return None
    if command[0] == 'api': return 'api'
    if len(command) > 1 and command[0] in ('pr', 'issue') and command[1] in VERBS:
        if command[1] != 'merge' or any(isinstance(item, str) and item.startswith('--body') for item in command):
            return command[0] + '-' + command[1]
    return None


def shell_code(source):
    # Hide literal text while retaining commands in double-quoted substitutions.
    code, quote, stack, index = list(source), '', [], 0
    while index < len(source):
        char = source[index]
        if not quote and char == '#' and (index == 0 or source[index - 1].isspace()):
            end = source.find('\n', index)
            end = len(source) if end < 0 else end
            code[index:end] = ' ' * (end - index); index = end
            continue
        if char == '\\' and quote != "'":
            code[index:index + 2] = 'xx'[:len(source) - index]
            index += 2
            continue
        if quote != "'" and source.startswith('$(', index):
            stack.append(quote); quote = ''; index += 2
            continue
        if quote:
            if char == quote: quote = ''
            elif not char.isspace(): code[index] = 'x'
        elif char in ('"', "'"): quote = char
        elif char == '(': stack.append('')
        elif char == ')' and stack: quote = stack.pop()
        index += 1
    return ''.join(code)


def shell_string(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str): return node.value
    if isinstance(node, ast.JoinedStr): return ''.join(shell_string(part) for part in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return shell_string(node.left) + shell_string(node.right)
    return 'dynamic'


def sites(path, source):
    found = []
    if path.suffix == '.py':
        tree = ast.parse(source)
        parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
        for node in ast.walk(tree):
            if not isinstance(node, (ast.List, ast.Tuple)): continue
            items = node.elts
            if len(items) < 2 or not isinstance(items[0], ast.Constant) or items[0].value != 'gh': continue
            kind = gh_kind([item.value if isinstance(item, ast.Constant) else None for item in items])
            if kind:
                parent = node
                while parent in parents and not isinstance(parent, ast.FunctionDef): parent = parents[parent]
                found.append((path.name, kind, parent.name if isinstance(parent, ast.FunctionDef) else '<module>'))
        # Shell commands and raw service payloads can also live in strings.
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    or isinstance(node, ast.JoinedStr)
                    or isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add)): continue
            if isinstance(parents.get(node), (ast.JoinedStr, ast.FormattedValue, ast.BinOp)): continue
            parent = node
            while parent in parents and not isinstance(parent, ast.FunctionDef): parent = parents[parent]
            scope = parent.name if isinstance(parent, ast.FunctionDef) else '<module>'
            found.extend((path.name, kind, scope) for _, kind, _ in sites(Path('command.sh'), shell_string(node)))
        return found
    if path.suffix in ('.js', '.mjs'):
        arrays = re.findall(r'''\[\s*['"]gh['"][^\]]*\]''', source)
        for match in re.finditer(r'''\b(?:spawn|spawnSync|execFile|execFileSync)\(\s*['"]gh['"]\s*,\s*(\[[^\]]*\])''', source):
            arrays.append("['gh', " + match[1][1:])
        for array in arrays:
            # Literal argv arrays share Python's list/string syntax. Dynamic
            # arguments stay unknown, retaining their positions for option skips.
            try: items = ast.parse(array, mode='eval').body.elts
            except SyntaxError: continue
            kind = gh_kind([item.value if isinstance(item, ast.Constant) else None for item in items])
            if kind: found.append((path.name, kind, '<module>'))
    scope = '<top>'
    source = re.sub(r'\\\n[ \t]*', ' ', source)
    for raw, line in zip(source.splitlines(), shell_code(source).splitlines()):
        match = re.match(r'^([A-Za-z_][A-Za-z0-9_]*)\(\) \{', raw)
        if match: scope = match[1]
        if raw.startswith('}'): scope = '<top>'
        if raw.lstrip().startswith(('#', '//')): continue
        parts = re.split(r'[|;&()]', line)
        line = '\n'.join(part for part in parts if not part.lstrip().startswith(
            ('echo ', 'printf ', 'log_step ', 'on_failure ', 'post_comment ')))
        for match in re.finditer(GH + r'\s+(pr|issue)\s+(comment|create|merge|review|edit)\b(?=\s|$)', line):
            service, verb = match[1], match[2]
            found.append((path.name, service + '-' + verb, scope))
        for _ in re.finditer(GH + r'\s+api\b', line): found.append((path.name, 'api', scope))
        for _ in re.finditer(r'\bgh\s+pr\s+"\$@"', raw): found.append((path.name, 'pr-retry-transport', scope))
        for match in re.finditer(r'\b_?bureau_gh_pr_retry\s+[^\n]*?\b(comment|create|merge|review)\b', line):
            found.append((path.name, 'retry-' + match[1], scope))
        for mutation, kind in (('commentCreate', 'linear-comment'), ('commentUpdate', 'linear-comment-update'),
                               ('issueUpdate', 'linear-update'), ('issueCreate', 'linear-create'),
                               ('issueAddLabel', 'linear-add-label'), ('issueRemoveLabel', 'linear-remove-label')):
            for _ in re.finditer(r'\b' + mutation + r'\s*\(', raw): found.append((path.name, kind, scope))
        for _ in re.finditer(r'/sendMessage', raw): found.append((path.name, 'telegram', scope))
    return found


# API entries include reviewed reads and the structured approval status; a new write cannot hide
# behind a broad exemption for gh api. Retry transport callers are listed below.
REVIEWED = Counter([
    ('bureau-config.sh', 'pr-retry-transport', '_bureau_gh_pr_retry'),
    ('bureau-config.sh', 'linear-comment', '_bureau_post_comment'),
    ('bureau-config.sh', 'linear-update', 'move_issue'),
    ('bureau-config.sh', 'linear-add-label', 'add_issue_label'),
    ('bureau-config.sh', 'linear-remove-label', 'remove_issue_label'),
    ('grab-issue.sh', 'linear-update', '<top>'),
    ('complete-issue.sh', 'linear-update', '<top>'),
    ('bureau-config.sh', 'pr-comment', 'comment_on_branch_pr'),
    ('bureau-config.sh', 'telegram', 'alert_telegram'),
    ('bureau-config.sh', 'api', 'pr_ci_is_green'),
    ('bureau-config.sh', 'api', '_pr_head_commit_age'),
    ('bureau-config.sh', 'api', 'pr_base_is_current'),
    ('bureau-config.sh', 'api', 'pr_base_is_current'),
    ('code-review-pipeline.sh', 'pr-comment', '<top>'),
    ('merge-pipeline.sh', 'pr-comment', '<top>'),
    ('merge-pipeline.sh', 'pr-comment', 'refresh_stale_approval'),
    ('merge-pipeline.sh', 'pr-merge', '_merge_pr'),
    ('upstream-port.sh', 'pr-create', '<top>'),
    ('upstream-port.sh', 'api', '<top>'),
    ('upstream-port.sh', 'api', '<top>'),
    ('upstream-port.sh', 'api', '<top>'),
    ('implement-pipeline.sh', 'retry-create', 'open_or_update_pr_draft'),
    ('implement-pipeline.sh', 'retry-create', 'open_or_update_pr_ready'),
    ('bureau-acceptance.py', 'pr-comment', 'deliver'),
    ('bureau-acceptance.py', 'api', 'ci_status'),
    ('bureau-admission.py', 'api', 'gh'),
    ('bureau-charter.py', 'api', 'api'),
    ('bureau-merge-review.py', 'api', 'api'),
    ('bureau-trivy.sh', 'api', 'bureau_trivy'),
    ('merge-pipeline.sh', 'api', '_merge_pr'),
    ('bureau-semgrep.sh', 'api', 'bureau_semgrep'),
    ('bureau-approval-status.py', 'api', 'api'),
    ('bureau-doctor.py', 'api', 'approval_warnings'),
])


class OutboundStructureTests(unittest.TestCase):
    def test_shells_parse_in_posix_mode_and_negative_control(self):
        # These four templates already use process substitution on HEAD.
        exceptions = {'implement-pipeline.sh', 'orchestrate.sh', 'qa-pipeline.sh', 'upstream-port.sh'}
        def check(source, name):
            parsed = subprocess.run(['/bin/bash', '--posix', '-n'], input=source,
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(parsed.returncode, 0, parsed.stderr)
            # Newer Bash accepts process substitution in POSIX mode too.
            if name == 'bureau-config.sh': self.assertNotRegex(shell_code(source), r'[<>]\(')
        for path in sorted(SCRIPTS.glob('*.sh')):
            if path.name in exceptions: continue
            with self.subTest(script=path.name):
                check(path.read_text(), path.name)
        source = (SCRIPTS/'bureau-config.sh').read_text() + '\n_snapshot() { : 3< <(printf fixture); }\n'
        parsed = subprocess.run(['/bin/bash', '-n'], input=source,
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(parsed.returncode, 0, parsed.stderr)
        with self.assertRaises(AssertionError): check(source, 'bureau-config.sh')

    def test_only_reviewed_transports_exist(self):
        actual = Counter()
        for path in sorted(SCRIPTS.rglob('*')):
            if path.suffix in SCRIPT_TYPES: actual.update(sites(path, path.read_text()))
        self.assertFalse(actual - REVIEWED or REVIEWED - actual,
                         'Unreviewed: %s; missing: %s' % (actual - REVIEWED, REVIEWED - actual))

    def test_added_transport_negative_controls(self):
        shell = ('gh issue comment 1 --body "$body"', 'gh issue create --body "$body"',
                 'gh pr edit 1 --body "$body"',
                 "query='mutation { issueUpdate(input: {}) { success } }'",
                 'gh pr comment 1 --body "$body"', 'gh pr create --title "$title" --body "$body"',
                 'gh pr merge 1 --squash --body "$body"', 'gh pr review 1 --approve',
                 'gh api repos/test/repo/issues -X POST -f body="$body"',
                 'gh -R test/repo pr comment 1 --body "$body"',
                 'gh --repo=example/project --hostname example.invalid pr comment 1 --body "$body"',
                 'echo starting; gh pr comment 1 --body "$body"',
                 'printf \'%s\' "$body" | gh pr comment 1 --body-file -',
                 'printf starting && gh pr comment 1 --body "$body"',
                 'printf starting | cat; gh pr comment 1 --body "$body"',
                 'body=$(printf starting | gh pr comment 1 --body-file -)',
                 'echo "$(gh pr comment 1 --body "$body")"',
                 "query='mutation { commentCreate(input: {}) { success } }'",
                 'curl https://api.telegram.org/botfixture/sendMessage',
                 'bureau_gh_pr_retry "$branch" create --body "$body"')
        for source in shell:
            with self.subTest(source=source):
                self.assertEqual(len(sites(Path('new.sh'), source)), 1)
        for command in (['gh', 'pr', 'comment', '1', '--body', 'body'], ['gh', 'pr', 'review', '1', '--approve'],
                        ['gh', 'api', 'endpoint', '--method', 'POST']):
            for options in ([], ['--repo', 'example/project'], ['-Rexample/project'],
                            ['--hostname', 'example.invalid', '--repo=example/project']):
                for suffix in ('.py', '.js', '.mjs'):
                    with self.subTest(command=command, options=options, suffix=suffix):
                        actual = Counter(sites(Path('new' + suffix), 'command = ' + repr(command[:1] + options + command[1:])))
                        self.assertEqual(sum(actual.values()), 1)
                        self.assertTrue(actual - REVIEWED)
        for suffix in SCRIPT_TYPES:
            self.assertEqual(len(sites(Path('new' + suffix), "command = ['gh', '--repo', project, 'pr', 'comment', '1', '--body', body]")),
                             0 if suffix == '.sh' else 1)
        for suffix in ('.js', '.mjs'):
            for function in ('spawn', 'spawnSync', 'execFile', 'execFileSync'):
                self.assertEqual(len(sites(Path('new' + suffix), function + "('gh', ['--repo', project, 'pr', 'comment', '1', '--body', body])")), 1)
        self.assertEqual(sites(Path('display.sh'), 'echo "gh pr create --body example"'), [])
        self.assertEqual(sites(Path('display.sh'), 'printf \'%s\' \'example | gh pr comment 1 --body example\''), [])
        self.assertEqual(sites(Path('display.sh'), "echo '$(gh pr comment 1 --body example)'"), [])

    def test_python_shell_string_negative_controls(self):
        for command in ('gh pr comment 1 --body example', 'gh pr create --title example --body example',
                        'gh pr merge 1 --squash --body example', 'gh pr review 1 --approve',
                        'gh --repo example/project api endpoint --method POST'):
            for launch in ('subprocess.run', 'subprocess.call', 'subprocess.check_call', 'subprocess.Popen'):
                with self.subTest(command=command, launch=launch):
                    source = 'def publish():\n    ' + launch + '(' + repr(command) + ', shell=True)\n'
                    actual = Counter(sites(Path('new.py'), source))
                    self.assertEqual(sum(actual.values()), 1)
                    self.assertEqual(next(iter(actual))[2], 'publish')
                    self.assertTrue(actual - REVIEWED)
        for command in ('f"gh pr merge {pr} --squash --body {body}"',
                        '"gh pr merge " + pr + " --squash --body " + body',
                        'f"gh pr merge {pr}" + " --squash --body " + body'):
            with self.subTest(command=command):
                actual = Counter(sites(Path('new.py'), 'subprocess.run(' + command + ', shell=True)'))
                self.assertEqual(sum(actual.values()), 1)
                self.assertTrue(actual - REVIEWED)

    def test_reviewed_publishers_call_scanner(self):
        config = (SCRIPTS/'bureau-config.sh').read_text()
        for name in ('post_comment', 'comment_on_branch_pr', 'alert_telegram'):
            body = re.search(r'^' + name + r'\(\) \{.*?^\}', config, re.M | re.S)[0]
            self.assertIn('| bureau_redact', body)
        review = (SCRIPTS/'code-review-pipeline.sh').read_text()
        self.assertIn('| bureau_redact', re.search(r'^cap_review_comment\(\) \{.*?^\}', review, re.M | re.S)[0])
        self.assertIn('REVIEW_COMMENT_BODY=$(cap_review_comment "$REVIEW_COMMENT" && printf x) || exit 18', review)
        for file, needle in (
                ('merge-pipeline.sh', 'if NEW_BODY=$(printf'),
                ('merge-pipeline.sh', "MERGE_BODY=$(printf '%s'"),
                ('upstream-port.sh', "PR_BODY=$(printf '%s'")):
            line = next(line for line in (SCRIPTS/file).read_text().splitlines() if needle in line)
            self.assertIn('| bureau_redact', line)
        implementation = (SCRIPTS/'implement-pipeline.sh').read_text()
        for name in ('open_or_update_pr_draft', 'open_or_update_pr_ready'):
            body = re.search(r'^' + name + r'\(\) \{.*?^\}', implementation, re.M | re.S)[0]
            self.assertIn('| bureau_redact', body)
        self.assertIn("sibling('bureau-redact').publication(body, environ=scanner_environ)", (SCRIPTS/'bureau-acceptance.py').read_text())




def module(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), SCRIPTS / (name + '.py'))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def function(source, name):
    found = re.search(r'^' + name + r'\(\) \{.*?^\}', source, re.M | re.S)
    if not found: raise AssertionError('missing function: ' + name)
    return found[0]


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='bureau-outbound-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.r = module('bureau-redact')
        self.token = 'gh' + 'p_' + 'Ab3D' * 9
        self.own = 'caller-value-' + 'Z9' * 12

    def cli(self, *args, data=b'', snapshot=None, environ=None):
        argv = [sys.executable, '-I', '-B', str(SCRIPTS/'bureau-redact.py'), *args]
        env = {**os.environ, **(environ or {})}
        if snapshot is None:
            return subprocess.run(argv, input=data, capture_output=True, env=env, timeout=15)
        with tempfile.TemporaryFile() as private:
            private.write(snapshot); private.seek(0)
            return subprocess.run([*argv, '--secrets-fd', str(private.fileno())], input=data,
                                  pass_fds=(private.fileno(),), capture_output=True, env=env, timeout=15)

    def test_publish_and_private_snapshot(self):
        for ending in ('', '\n', '\n\n', '\r\n\r\n'):
            clean = ('Clean Ω text' + ending).encode()
            self.assertEqual(self.cli('publish', data=clean).stdout, clean)
            result = self.cli('publish', data=(self.token + ending).encode())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn(self.token.encode(), result.stdout)
            self.assertIn(b'Bureau redacted 1 value(s) before publishing (rules: github-token).', result.stdout)
            self.assertTrue(result.stdout.endswith(ending.encode()))
        private = b'BUREAU_REDACT_V1\0GH_TOKEN\0' + self.own.encode() + b'\0\0'
        result = self.cli('publish-shell', data=(self.own + '\n\n').encode(), snapshot=private)
        self.assertTrue(result.stdout.startswith(b'own\n'))
        self.assertNotIn(self.own.encode(), result.stdout)
        self.assertTrue(result.stdout.endswith(b'\n\n'))
        # The shell protocol ignores process credentials that were not snapshotted.
        result = self.cli('publish-shell', data=self.own.encode(), snapshot=b'BUREAU_REDACT_V1\0\0',
                          environ={'GH_TOKEN': self.own})
        self.assertEqual(result.stdout, b'ok\n' + self.own.encode())
        short = b'BUREAU_REDACT_V1\0GH_TOKEN\0tiny\0\0'
        self.assertEqual(self.cli('publish-shell', data=b'tiny', snapshot=short).stdout, b'ok\ntiny')

    def test_snapshot_rejections_and_fixed_diagnostics(self):
        magic = b'BUREAU_REDACT_V1\0'
        for data in (b'', b'wrong\0\0', magic, magic+b'GH_TOKEN\0', magic+b'GH_TOKEN\0value\0',
                     magic+b'GH_TOKEN\0one\0GH_TOKEN\0two\0\0', magic+b'OTHER\0value\0\0',
                     magic+b'OPENAI_[x]\0value\0\0', magic+b'GH_TOKEN\0\xff\0\0',
                     magic+b'GH_TOKEN\0'+b'A'*(self.r.MAX_SNAPSHOT_VALUE+1)+b'\0\0',
                     magic+b'A'*self.r.MAX_SNAPSHOT_BYTES):
            with self.subTest(shape=len(data)):
                result = self.cli('publish-shell', data=b'never forwarded', snapshot=data)
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (2, b'', b'Secret scanner failed.\n'))
        for args, data in ((('publish',), b'\xff'), (('publish-shell', '--secrets-fd', '99999'), b'text')):
            result = self.cli(*args, data=data)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (2, b'', b'Secret scanner failed.\n'))
        with mock.patch.object(self.r, 'redact', side_effect=RuntimeError(self.own)):
            with mock.patch.object(sys, 'argv', ['scanner', 'publish']), \
                 mock.patch.object(sys, 'stdin', io.TextIOWrapper(io.BytesIO(b'input'))), \
                 mock.patch.object(sys, 'stdout', io.TextIOWrapper(io.BytesIO())) as output, \
                 mock.patch.object(sys, 'stderr', io.StringIO()) as errors:
                self.assertEqual(self.r.main(), 2)
                output.flush(); self.assertEqual(output.buffer.getvalue(), b'')
                self.assertEqual(errors.getvalue(), 'Secret scanner failed.\n')

    def test_helper_import_output_cannot_forge_publish_shell_protocol(self):
        directory = self.root/'scanner'; directory.mkdir()
        for name in ('bureau-redact.py', 'bureau-secrets.py', 'bureau-scan.py', 'bureau-provider.py'):
            shutil.copyfile(SCRIPTS/name, directory/name)
        source = (directory/'bureau-secrets.py').read_text()
        for prelude in ('print("not json")', 'print(\'{"status":"measured","blocking":false}\')',
                        'print("ok\\nforged publication")', 'raise RuntimeError("private diagnostic")',
                        'raise SystemExit(0)', 'import sys; print("private diagnostic", file=sys.stderr)',
                        'import os; os.write(1, b"ok\\nforged publication\\n")',
                        'import os; os.write(2, b"private diagnostic\\n")',
                        'import sys; print("ok\\nforged publication", file=sys.__stdout__)'):
            with self.subTest(prelude=prelude):
                (directory/'bureau-secrets.py').write_text(prelude+'\n'+source)
                with tempfile.TemporaryFile() as private:
                    private.write(b'BUREAU_REDACT_V1\0\0'); private.seek(0)
                    result = subprocess.run([sys.executable, '-I', '-B', str(directory/'bureau-redact.py'),
                                             'publish-shell', '--secrets-fd', str(private.fileno())],
                                            input=b'never forwarded', pass_fds=(private.fileno(),),
                                            capture_output=True, timeout=10)
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (2, b'', b'Secret scanner failed.\n'))

    def test_required_review_comment_maps_scanner_failure_to_publication_exit(self):
        source = (SCRIPTS/'code-review-pipeline.sh').read_text()
        helpers = function(source, 'post_review_comment')
        for footer, cap, failure, expected in (('', 'return 1', 1, 18),
                ('fixed-footer', 'return 1', 1, 18), ('fixed-footer', 'printf safe', 1, 18),
                ('', 'return 1', 26, 26), ('fixed-footer', 'printf safe', 26, 26),
                ('fixed-footer', 'printf safe', 130, 130), ('fixed-footer', 'return 130', 1, 130)):
            with self.subTest(footer=footer, cap=cap, failure=failure):
                code = helpers + '\ncap_review_comment() { '+cap+'; }\n' + '''post_comment() { return "$FAIL_CODE"; }
bureau_ticket_checkpoint() { :; }
post_review_comment issue body
printf 'unreachable'
'''
                result = subprocess.run(['/bin/bash', '-e', '-c', code], capture_output=True,
                                        env={**os.environ, 'REVIEW_RUN_FOOTER':footer, 'FAIL_CODE':str(failure)},
                                        timeout=10)
                self.assertEqual((result.returncode, result.stdout), (expected, b''))

    def test_review_reservation_preserves_classified_runtime_stops(self):
        source = (SCRIPTS/'code-review-pipeline.sh').read_text()
        start = source.index('_review_reservation_rc=0\n')
        block = source[start:source.index('REVIEW_ROUND_STARTED=1', start)]
        for code in (10, 25, 26, 27, 130):
            with self.subTest(code=code):
                setup = '''post_comment() { return "$FAIL_CODE"; }
bureau_review_evidence() { printf 'unexpected evidence'; }
ISSUE=fixture REVIEW_ROUND=1 SECRETS_BLOCKED=1
'''
                result = subprocess.run(['/bin/bash', '-e', '-c', setup+block], capture_output=True,
                                        env={**os.environ, 'FAIL_CODE':str(code)}, timeout=10)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (code, b'', b''))

    def test_optional_review_notices_preserve_stage_outcome_when_withheld(self):
        source = (SCRIPTS/'code-review-pipeline.sh').read_text()
        for start, code in (('if [ -z "$BRANCH" ]', 12),
                            ('if ! [[ "$PR_NUMBER" =~', 15),
                            ('if [ "$PR_STATE" = "MERGED" ]', 0)):
            with self.subTest(code=code):
                block = source[source.index(start):].split('\nfi', 1)[0] + '\nfi\n'
                setup = '''post_comment() { echo 'Secret scanner failed; publication stopped.' >&2; return 1; }
move_issue() { printf moved; }
ISSUE=fixture BRANCH='' PR_NUMBER='' PR_STATE=MERGED
BUREAU_STATE_BUILD=build BUREAU_STATE_DONE=done
'''
                result = subprocess.run(['/bin/bash', '-e', '-c', setup+block], capture_output=True, timeout=10)
                self.assertEqual(result.returncode, code)
                self.assertTrue(result.stdout.endswith(b'moved'), result.stdout)
                self.assertIn(b'Secret scanner failed; publication stopped.', result.stderr)

    def test_names_are_literal_policy_not_provider_execution(self):
        result = self.cli('names', '--shell-names', data=b'OPENAI_PRIVATE\nOTHER\nCLAUDE_LOCAL\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'OPENAI_PRIVATE\n', result.stdout)
        self.assertIn(b'CLAUDE_LOCAL\n', result.stdout)
        self.assertNotIn(b'OTHER', result.stdout)
        for candidate in (b'OPENAI_[x]\n', b'OPENAI_'+b'A'*256+b'\n'):
            failed = self.cli('names', '--shell-names', data=candidate)
            self.assertEqual((failed.returncode, failed.stdout), (2, b''))
        source = (SCRIPTS/'bureau-provider.py').read_text()
        for policy in (source + '\nraise RuntimeError("must not execute")\n',
                       'UNTRUSTED_REMOVE = "bad"\nAGENT_KEEP_PREFIXES = {}\n',
                       'UNTRUSTED_REMOVE = ("VALID",)\n',
                       'UNTRUSTED_REMOVE = ("VALID",)\nAGENT_KEEP_PREFIXES = {"x": "BAD"}\n'):
            with mock.patch.object(Path, 'read_text', return_value=policy):
                self.r.credential_policy.cache_clear()
                if 'must not execute' in policy:
                    self.assertIn('GH_TOKEN', self.r.credential_names())
                else:
                    with self.assertRaises(Exception): self.r.credential_names()
        self.r.credential_policy.cache_clear()

    def test_names_cli_rejects_malformed_policy_without_execution(self):
        directory = self.root/'scanner'; directory.mkdir()
        for name in ('bureau-redact.py', 'bureau-secrets.py', 'bureau-scan.py'):
            shutil.copyfile(SCRIPTS/name, directory/name)
        for policy in ('', 'UNTRUSTED_REMOVE = "bad"\nAGENT_KEEP_PREFIXES = {}',
                       'UNTRUSTED_REMOVE = ("VALID",)\nAGENT_KEEP_PREFIXES = {"x": ("PREFIX_",)}\nUNTRUSTED_REMOVE = ()'):
            (directory/'bureau-provider.py').write_text(policy)
            result = subprocess.run([sys.executable, '-I', '-B', str(directory/'bureau-redact.py'), 'names'],
                                    capture_output=True, timeout=10)
            self.assertEqual((result.returncode, result.stdout), (2, b''))
            self.assertNotIn(b'Traceback', result.stderr)
        policy = (SCRIPTS/'bureau-provider.py').read_text()
        (directory/'bureau-provider.py').write_text(policy+'\nraise RuntimeError("provider must not execute")\n')
        result = subprocess.run([sys.executable, '-I', '-B', str(directory/'bureau-redact.py'), 'names'],
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def shell(self, code, text, broken=False, cat=False, trace=False):
        config = (SCRIPTS/'bureau-config.sh').read_text()
        helpers = '\n'.join(function(config, n) for n in (
            '_bureau_redact_python', '_bureau_redact_snapshot', 'bureau_redact', 'bureau_cap_comment',
            'post_comment', '_bureau_post_comment', 'comment_on_branch_pr', 'alert_telegram', 'post_implementation_hold',
            'bureau_acceptance_brief'))
        helpers += '\n' + function(config, '_bureau_curl_config')
        self.input = self.root/'input'; self.input.write_text(text)
        self.log = self.root/'publications'; self.log.unlink(missing_ok=True)
        bindir = self.root/'bin'; bindir.mkdir(exist_ok=True)
        fake = '''#!INTERPRETER
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
if args[:2] == ['pr', 'list']: print('7'); sys.exit()
if args[:2] == ['pr', 'view']:
    if 'title,body' in args: print(Path(os.environ['MESSAGE']).read_text())
    elif 'comments' in args: print('{"comments":[]}')
    else: print('main')
    sys.exit()
body = sys.stdin.read()
with open(os.environ['PUBLICATIONS'], 'a') as output:
    output.write(json.dumps(dict(tool=Path(sys.argv[0]).name, argv=args, stdin=body))+'\\n')
print('{"data":{"commentCreate":{"success":true}}}' if Path(sys.argv[0]).name == 'linear' else '')
'''.replace('INTERPRETER', sys.executable)
        for name in ('gh', 'curl', 'linear'):
            target = bindir/name
            target.write_text((SCRIPTS.parents[1]/'tests/lib/bin/gh').read_text() if name == 'gh' else fake)
            target.chmod(0o755)
        message = self.root/'message'; message.write_text(json.dumps(dict(title=text, body=text)))
        prelude = '''set -euo pipefail
BUREAU_DRY_RUN=0
BUREAU_COMMENT_MAX_BYTES=60000
ISSUE=TEAM-1
BRANCH=feature
PR_NUMBER=7
REVIEW_RUN_FOOTER=''
bureau_ticket_checkpoint() { :; }
bureau_secret_set() { [ -n "${!1:-}" ]; }
_bureau_drop_secrets() { :; }
_bureau_repo_name() { printf repository; }
_throttle_should_suppress() { return 1; }
_throttle_record() { :; }
_resolve_issue_uuid() { printf issue-uuid; }
linear_raw() { printf '%s' "$1" | linear; }
bureau_comment_projection() { printf '%s' "$1"; }
bureau_common_dir() { printf '%s' "$SCRATCH"; }
bureau_gh_pr_retry() { shift; gh pr "$@"; }
body=$(cat "$INPUT" && printf x); body=${body%x}
GH_TOKEN=$(cat "$OWN_FILE")
OPENAI_LOCAL=$(cat "$OWN_FILE")
export GH_TOKEN
TELEGRAM_BOT_TOKEN=transport-credential
TELEGRAM_ALERT_CHAT_ID=123
'''
        own_file = self.root/'own'; own_file.write_text(self.own)
        if broken: prelude += '_bureau_redact_python() { printf partial-unsafe-output; return 1; }\n'
        if cat: prelude += 'bureau_redact() { cat; }\n'
        if trace: prelude += 'set -x\n'
        env = {**os.environ, 'PATH':str(bindir)+os.pathsep+os.environ['PATH'],
               '_BUREAU_SCRIPTS_DIR':str(SCRIPTS), 'PUBLICATIONS':str(self.log),
               'GH_STUB_PUBLICATIONS':str(self.log), 'GH_STUB_CALLS':str(self.root/'gh-argv'),
               'GH_STUB_EXISTING_PR':'7', 'GH_STUB_TITLE_BODY':str(message),
               'INPUT':str(self.input), 'OWN_FILE':str(own_file), 'SCRATCH':str(self.root), 'MESSAGE':str(message)}
        result = subprocess.run(['/bin/bash', '-c', helpers+'\n'+prelude+code],
                                env=env, capture_output=True, text=True, timeout=25)
        records = [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []
        return result, records

    def assert_redacted(self, records, token):
        self.assertTrue(records, 'no endpoint publication observed')
        for record in records:
            encoded = json.dumps(record)
            self.assertNotIn(token, encoded)
            self.assertIn('Bureau redacted ', encoded)

    def shell_sites(self):
        review = (SCRIPTS/'code-review-pipeline.sh').read_text()
        merge = (SCRIPTS/'merge-pipeline.sh').read_text()
        upstream = (SCRIPTS/'upstream-port.sh').read_text()
        implement = (SCRIPTS/'implement-pipeline.sh').read_text()
        review_helpers = function(review, 'cap_review_comment')+'\n'+function(review, 'post_review_comment')+'\n'
        direct_review = review[review.index('if [ "$REUSED_GATE_WAIT" = 1 ] && [ "$VERDICT" = APPROVE ]; then',
                                           review.index('REVIEW_COMMENT="')):review.index('\ncase "$VERDICT" in', review.index('REVIEW_COMMENT="'))]
        blockers = merge[merge.index('    if NEW_BODY=$(printf'):merge.index('\n  merge_gate_exit "$GATE_OUTCOME"', merge.index('    if NEW_BODY=$(printf'))]
        blockers = blockers[:blockers.rfind('\n  fi')]
        upstream_create = upstream[upstream.index('SUBJECT=$(printf'):upstream.index('\n# Defensive:', upstream.index('SUBJECT=$(printf'))]
        prepare = function(merge, 'prepare_merge_message')+'\n'
        return {
            'linear-comment': ('post_comment "$ISSUE" "$body"', 1),
            'linear-transport': ('_bureau_post_comment "$ISSUE" "$body"', 1),
            'linear-hold': ('post_implementation_hold "$ISSUE" "$BRANCH" "$body" attempt', 24),
            'branch-comment': ('comment_on_branch_pr "$BRANCH" "$body"', 0),
            'required-branch-comment': ('comment_on_branch_pr "$BRANCH" "$body" required', 18),
            'telegram': ('alert_telegram "$ISSUE" qa 14 "alert" "$body"', 0),
            'review-linear': (review_helpers+'post_review_comment "$ISSUE" "$body"', 18),
            'review-pr': (review_helpers+'REUSED_GATE_WAIT=0; VERDICT=REQUEST_CHANGES; REVIEW_COMMENT=$body\n'+direct_review, 18),
            'merge-blockers': ('NEW_BODY=$body\n'+blockers, 0),
            'merge-stale': (function(merge,'refresh_stale_approval')+'''
merge_gate_key() { printf '%s' "$1"; }
merge_gate_mark() { :; }
move_issue() { :; }
BUREAU_STATE_BUILD_REVIEW=review
DRY_RUN=false
refresh_stale_approval "approval_binding: $body"
''', 20),
            'merge-message': ('source "$_BUREAU_SCRIPTS_DIR/merge-body.sh"\n'+prepare+'''
MERGE_MESSAGE_READY=false
prepare_merge_message || exit 18
gh pr merge 7 --subject "$MERGE_SUBJECT" --body "$MERGE_BODY"
''', 18),
            'implement-draft': (function(implement,'open_or_update_pr_draft')+'\n'+
                                'bureau_gh_pr_retry() { shift; if [ "$1" = list ]; then return 0; fi; gh pr "$@"; }\n'+
                                'open_or_update_pr_draft "$ISSUE" "$body"', 18),
            'implement-ready': (function(implement,'open_or_update_pr_ready')+'\n'+
                                'bureau_gh_pr_retry() { shift; if [ "$1" = list ]; then return 0; fi; gh pr "$@"; }\n'+
                                'open_or_update_pr_ready "$ISSUE" "$body"', 18),
            'upstream-create': ('SUBJECT=$body; PR_BODY=$body; EXIT_GH_FAILED=18\non_failure() { exit "$1"; }\n'+upstream_create, 18),
        }

    def test_each_shell_site_redacts_and_fails_closed(self):
        for name, (code, failure) in self.shell_sites().items():
            with self.subTest(site=name):
                result, records = self.shell(code, self.token)
                self.assertIn(result.returncode, (0, 20), result.stderr)
                self.assert_redacted(records, self.token)
                result, records = self.shell(code, self.token, broken=True)
                self.assertEqual(result.returncode, failure, result.stderr)
                self.assertEqual(records, [])
                self.assertIn('Secret scanner failed; publication stopped.', result.stderr)
                if failure == 0:
                    result, _ = self.shell(code+'\necho continued', self.token, broken=True)
                    self.assertIn('continued', result.stdout)

    def test_site_negative_control_cat_is_detected(self):
        for name, (code, _) in self.shell_sites().items():
            with self.subTest(site=name):
                result, records = self.shell(code, self.token, cat=True)
                self.assertIn(result.returncode, (0, 20), result.stderr)
                with self.assertRaises(AssertionError): self.assert_redacted(records, self.token)
                self.assertIn(self.token, json.dumps(records))

    def test_shell_own_warning_newlines_and_no_secret_in_scanner_argv_env_or_trace(self):
        result, _ = self.shell('bureau_redact < "$INPUT"', self.own+'\n\n', trace=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.endswith('\n\n'))
        self.assertIn('the secret should be rotated.', result.stderr)
        self.assertNotIn(self.own, result.stderr)
        result, _ = self.shell('unset GH_TOKEN; bureau_redact < "$INPUT"', self.own, trace=True)
        self.assertIn('[redacted:bureau-own-secret]', result.stdout)
        result, _ = self.shell('bureau_redact < "$INPUT"', 'clean Ω\n\n', trace=True)
        self.assertEqual(result.stdout, 'clean Ω\n\n')
        # Record the actual scanner interpreter argv and environment, then delegate.
        probe = self.root/'probe'
        interpreter = self.root/'bin/python3'
        interpreter.write_text('#!'+sys.executable+'\nimport json, os, sys\n'+
                               'with open('+repr(str(probe))+', "a") as f: f.write(json.dumps([sys.argv, dict(os.environ)])+"\\n")\n'+
                               'os.execv('+repr(sys.executable)+', ['+repr(sys.executable)+', *sys.argv[1:]])\n')
        interpreter.chmod(0o755)
        result, _ = self.shell('bureau_redact < "$INPUT"', self.own, trace=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(self.own, probe.read_text())
        self.assertNotIn(self.own, result.stderr)
        for argv, env in map(json.loads, probe.read_text().splitlines()):
            self.assertNotIn('GH_TOKEN', env)
            self.assertNotIn('OPENAI_LOCAL', env)
            self.assertNotIn(self.own, json.dumps(argv))

    def test_clean_shell_publications_match_bypass_byte_for_byte(self):
        for name, (code, _) in self.shell_sites().items():
            if name == 'linear-hold': continue  # Random hold IDs are checked separately below.
            with self.subTest(site=name):
                normal, actual = self.shell(code, 'clean Ω\n\n')
                bypass, expected = self.shell(code, 'clean Ω\n\n', cat=True)
                self.assertEqual(normal.returncode, bypass.returncode, normal.stderr)
                self.assertEqual(actual, expected)
        code, _ = self.shell_sites()['linear-hold']
        _, actual = self.shell(code, 'clean Ω\n\n')
        payload = json.loads(actual[0]['stdin'])
        self.assertTrue(payload['variables']['body'].endswith('clean Ω\n\n'))

    def test_acceptance_python_destinations_and_snapshot_failure(self):
        acceptance = module('bureau-acceptance')
        self.shell(':', '')  # Install the offline gh endpoint recorder.
        body = '<!-- acceptance -->\n' + self.token + '\n' + self.own + '\n\n'
        for kind in ('normal', 'clean', 'bad-snapshot', 'scanner-error', 'bypass'):
            sent, outcomes = [], {}
            packet = 'Clean brief Ω\n\n' if kind == 'clean' else body
            def bounded(command, repo, input_text=None, diagnostics=False):
                if command[0] == 'bash':
                    if 'get_issue_comments' in command[2]: return 0, '[]'
                    if 'post_comment' in command[2]:
                        sent.append(dict(argv=command, body=input_text)); return 0, 'published'
                    return 0, 'authorized'
                if command[1:3] == ['pr', 'view']: return 0, '{"comments":[]}'
                result = subprocess.run(command, input=input_text, capture_output=True, text=True, timeout=10)
                sent.append(dict(argv=command, body=input_text))
                return result.returncode, result.stdout
            def publish(store, issue, pr, head, build, deliver):
                for destination in ('ticket', 'pull_request'):
                    outcomes[destination] = 'delivered' if deliver(destination, packet) else 'pending'
                return outcomes
            real_sibling = acceptance.sibling
            scanner = self.r
            if kind == 'scanner-error':
                scanner = mock.Mock(private_environ=self.r.private_environ,
                                    publication=mock.Mock(side_effect=RuntimeError(self.own)))
            elif kind == 'bypass':
                scanner = mock.Mock(private_environ=self.r.private_environ,
                                    publication=lambda text, **kwargs: (text, False))
            with tempfile.TemporaryFile() as private:
                private.write(b'bad' if kind == 'bad-snapshot' else
                              b'BUREAU_REDACT_V1\0GH_TOKEN\0' + self.own.encode() + b'\0\0')
                private.seek(0)
                args = ['acceptance', '--repo', str(self.root), '--issue', 'TEAM-1', '--pr', '7',
                        '--head', 'a'*40, '--url', 'https://github.com/test/repo/pull/7',
                        '--config-script', str(SCRIPTS/'bureau-config.sh'), '--publish',
                        '--secrets-fd', str(os.dup(private.fileno()))]
                with mock.patch.object(sys, 'argv', args), \
                     mock.patch.dict(os.environ, {'BUREAU_DRY_RUN':'0', 'PATH':str(self.root/'bin')+os.pathsep+os.environ['PATH'],
                                                   'PUBLICATIONS':str(self.log), 'GH_STUB_PUBLICATIONS':str(self.log),
                                                   'GH_STUB_CALLS':str(self.root/'gh-argv')}), \
                     mock.patch.object(acceptance, 'git', return_value='.git'), \
                     mock.patch.object(acceptance.e, 'Store', return_value=object()), \
                     mock.patch.object(acceptance.e, 'warn'), \
                     mock.patch.object(acceptance, 'publish', side_effect=publish), \
                     mock.patch.object(acceptance, 'bounded', side_effect=bounded), \
                     mock.patch.object(acceptance, 'sibling', side_effect=lambda name: scanner if name == 'bureau-redact' else real_sibling(name)), \
                     mock.patch.object(sys, 'stderr', io.StringIO()) as errors:
                    acceptance.main()
                with self.subTest(kind=kind):
                    if kind in ('bad-snapshot', 'scanner-error'):
                        self.assertEqual(sent, [])
                        self.assertEqual(set(outcomes.values()), {'pending'})
                        self.assertIn('Secret scanner failed; publication stopped.', errors.getvalue())
                    elif kind == 'clean':
                        self.assertEqual([record['body'] for record in sent], [packet, packet])
                    elif kind == 'bypass':
                        with self.assertRaises(AssertionError): self.assert_redacted(sent, self.token)
                        self.assertIn(self.token, json.dumps(sent))
                    else:
                        self.assert_redacted(sent, self.token)
                        self.assertNotIn(self.own, json.dumps(sent))
                        self.assertIn('the secret should be rotated.', errors.getvalue())
                        self.assertEqual(set(outcomes.values()), {'delivered'})

    def test_acceptance_shell_passes_private_descriptor(self):
        probe = self.root/'acceptance-probe.py'
        probe.write_text("import importlib.util, json, os, subprocess, sys\n" +
                         "from pathlib import Path\n" +
                         "p = Path(os.environ['_BUREAU_SCRIPTS_DIR'])/'bureau-redact.py'\n" +
                         "s = importlib.util.spec_from_file_location('redactor', p)\n" +
                         "r = importlib.util.module_from_spec(s); s.loader.exec_module(r)\n" +
                         "with os.fdopen(3, 'rb') as f: private = r.private_environ(f)\n" +
                         "assert 'OPENAI_LOCAL' in private\n" +
                         "body, _ = r.publication(sys.stdin.read(), environ=private)\n" +
                         "subprocess.run(['gh', 'pr', 'comment', '7', '--body-file', '-'], input=body, text=True, check=True)\n")
        code = '''
bureau_spec_dir_for_branch() { return 1; }
bureau_exec_runtime() { python3 -B "$SCRATCH/acceptance-probe.py"; }
bureau_acceptance_brief "$ISSUE" "$BRANCH" < "$INPUT"
echo continued
'''
        result, records = self.shell(code, self.own+'\n\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('continued', result.stdout)
        self.assert_redacted(records, self.own)
        result, records = self.shell(code, self.own, broken=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(records, [])
        self.assertIn('continued', result.stdout)

    def test_long_hold_retains_notice_and_review_binding_survives_redaction(self):
        code, _ = self.shell_sites()['linear-hold']
        result, records = self.shell(code, self.token+'\n'+'A'*70000)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_redacted(records, self.token)
        body = json.loads(records[0]['stdin'])['variables']['body']
        self.assertLessEqual(len(body.encode()), 60000)
        self.assertIn('Questions truncated', body)
        context = module('bureau-review-context')
        footer = '<!-- bureau-review-run: run='+'a'*32+' stage='+'b'*32+' round=1 verdict=REQUEST_CHANGES -->'
        review = 'Code Review Changes Requested\n'+self.token+'\n'+footer
        published, _ = self.r.publication(review, environ={})
        self.assertEqual(context.binding(published)[-1], 'REQUEST_CHANGES')
        with self.assertRaises(context.Unavailable): context.binding(published.replace(footer, ''))

    def test_dry_run_skips_scanners_and_endpoints(self):
        for name in ('linear-comment', 'linear-hold', 'branch-comment', 'telegram', 'implement-draft', 'implement-ready'):
            code, _ = self.shell_sites()[name]
            result, records = self.shell('BUREAU_DRY_RUN=1\n'+code, 'clean text', broken=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(records, [])
            self.assertNotIn('Secret scanner failed', result.stderr)


if __name__ == '__main__': unittest.main()
