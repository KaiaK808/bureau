"""Secret patterns, raw-log integrity and explicit scan/export commands."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch

from secret_rules_test import fake_keys

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'templates/scripts'
spec = importlib.util.spec_from_file_location('redact', SCRIPTS / 'bureau-redact.py')
r = importlib.util.module_from_spec(spec); spec.loader.exec_module(r)
NAMES, PREFIXES = r.credential_policy()
ENV = {key: value for key, value in os.environ.items() if key not in NAMES and not key.startswith(PREFIXES)}
TOKEN = fake_keys()[2][1]
OWN = 'fixture-credential-42'
CLEAN = 'Reviewed change ✓\r\nCommit: ' + 'a9' * 20 + '\n\n'

SAMPLES = {}
for rule, value in fake_keys():
    if rule == 'private-key-header': continue  # Full blocks have diagnostic priority.
    SAMPLES.setdefault(rule, []).append(value)
SAMPLES.update({
    'gitlab-token': ['glpat-' + 'FakeTest42' * 3, 'glpat-' + 'A' * 20 + '-_'],
    'stripe-test-key': ['sk_test_' + 'FakeTest42' * 3],
    'npm-token': ['npm_' + 'FakeTest42' * 4],
    'huggingface-token': ['hf_' + 'FakeTest42' * 4],
    'linear-api-key': ['lin_api_' + 'FakeTest42' * 4],
    'private-key': ['-----BEGIN PRIVATE KEY-----\nFakeTest42\n-----END PRIVATE KEY-----'],
    'bearer-token': ['Authorization: Bearer FakeBearer42', 'Authorization: Bearer FakeBearer42-_/+='],
    'url-password': ['https://user:FakePassword42@example.invalid/path', 'https://:FakePassword42@example.invalid',
                     'https://user:FakePassword42-_+=@example.invalid'],
    'secret-assignment': ['API_KEY=FakeValue42', '"access_token": "FakeValue42"', "password: 'FakeValue42'"],
    'bureau-own-secret': [OWN]})


class RedactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='bureau-redact-test-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def cli(self, *args, cwd=None, environ=None):
        return subprocess.run([sys.executable, '-I', str(SCRIPTS / 'bureau-redact.py'), *map(str, args)],
                              capture_output=True, text=True, env=ENV if environ is None else environ,
                              cwd=cwd or self.root, timeout=15)

    def test_shapes_and_values(self):
        corpus = SAMPLES
        self.assertEqual(set(corpus), ({rule for rule, _ in r.RULES} | {rule for rule, _, _ in r.secrets.SECRET_RULES}
                          | {'private-key', 'bureau-own-secret'}) - {'private-key-header'})
        placeholders = ['[' + tag + ':' + rule + ']' for tag in ('redacted', 'redacted-line') for rule in corpus]
        for rule, values in corpus.items():
            for value in values:
                with self.subTest(rule=rule, value=value):
                    output, counts = r.redact(value, {'GH_TOKEN': OWN})
                    self.assertEqual(counts, [(rule, 1)])
                    self.assertIn('[redacted:' + rule + ']', output)
                    self.assertNotIn(value, output)
                    if rule not in ('bearer-token', 'url-password', 'secret-assignment', 'generic-secret-assignment'):
                        self.assertEqual(output, '[redacted:' + rule + ']')
                    self.assertEqual(r.redact(output, {'GH_TOKEN': OWN}), (output, []))
                    for placeholder in placeholders:
                        body = output.replace('[redacted:' + rule + ']', placeholder)
                        self.assertEqual(r.redact(body, {'GH_TOKEN': 'redacted'}), (body, []))
                    with patch.dict(os.environ, {**ENV, 'GH_TOKEN': OWN}, clear=True):
                        stream = '[redacted-line:private-key]' if rule == 'private-key' else output
                        self.assertEqual(r.redact_stream(value), (stream, {rule: 1}))
                        self.assertEqual(r.redact_stream(stream), (stream, {}))
        body, counts = r.redact('Authorization: Bearer ' + TOKEN, {'GH_TOKEN': TOKEN})
        self.assertEqual(body, 'Authorization: Bearer [redacted:bureau-own-secret]')
        self.assertEqual(counts, [('bureau-own-secret', 1)])
        self.assertEqual(r.redact('abcdefghijk', {'GH_TOKEN':'abcdefg', 'OPENAI_CREDENTIAL':'defghijk'}),
                         ('[redacted:bureau-own-secret]', [('bureau-own-secret', 1)]))
        path = self.root/'stdout.txt'; path.write_text('AIza' + 'A' * 34 + '-')
        result = self.cli('scan', path)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)['rules'], {'google-api-key': 1})

    def test_shared_rules_are_reused_without_changing_the_review_floor(self):
        for rule, text in fake_keys():
            with self.subTest(rule=rule):
                self.assertIn(rule, dict(r.redact(text, {})[1]))
        for text in ('password=onlyletters', 'secret=' + 'abCD' * 20):
            self.assertEqual(r.redact(text, {}), (text, []))
        # A new public rule is immediately consumed without a copied pattern.
        import re
        with patch.object(r.secrets, 'SECRET_RULES', (('shared-probe', re.compile('fixture-probe'), None),)):
            self.assertEqual(r.redact('fixture-probe', {}), ('[redacted:shared-probe]', [('shared-probe', 1)]))

    def test_json_escaped_quote_surrogate_pair_and_lone_surrogate(self):
        # The prefix alone passes the shared assignment length/entropy/classes.
        value = 'aB3dE6gH9jK2mN5pQ8sT1vW4yZ7' + '"Tail42'
        self.assertIn('generic-secret-assignment', r.secrets.rule_ids('password=' + value.split('"')[0]))
        own = 'fixture-emoji-' + chr(0x1f600) + '-42'
        for text in (json.dumps({'password': value}), 'password: ' + json.dumps(value),
                     'password: ' + "'" + value + "'", json.dumps({'text': own}), own):
            with self.subTest(text=text), patch.dict(os.environ, {**ENV, 'GH_TOKEN': own}, clear=True):
                output, counts = r.redact_stream(text)
                self.assertTrue(counts, 'escaped or plain credential was missed')
                self.assertNotIn('Tail42', output)
                self.assertNotIn(own, output)
                self.assertNotIn(r'\ud83d\ude00', output)
                self.assertEqual(r.redact_stream(output)[1], {})
        # A valid string containing a lone surrogate still gets scanned.
        escaped = json.dumps({'text': '\ud800' + own})
        with patch.dict(os.environ, {**ENV, 'GH_TOKEN': own}, clear=True):
            self.assertEqual(r.redact_stream(escaped)[1], {'bureau-own-secret': 1})
            clean = json.dumps({'text': '\ud800'})
            self.assertEqual(r.redact_stream(clean), (clean, {}))
        run = self.root/'run'; run.mkdir()
        original = run/'stdout.jsonl'
        original.write_text(json.dumps({'password': value}) + '\n' + json.dumps({'text': own}) + '\n' + escaped)
        before = original.read_bytes()
        environment = {**ENV, 'GH_TOKEN': own}
        result = self.cli('scan', original, environ=environment)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('secret-assignment', json.loads(result.stdout)['rules'])
        self.assertEqual(self.cli('export', run, self.root/'copy', environ=environment).returncode, 0)
        self.assertEqual(original.read_bytes(), before)
        self.assertEqual(self.cli('scan', self.root/'copy', environ=environment).returncode, 0)

    def test_decoded_token_keeps_distinct_rule_counts(self):
        value = TOKEN + ' ' + TOKEN + ' ' + OWN
        text = json.dumps({'text': value}).replace('ghp_', r'\u0067hp_')
        with patch.dict(os.environ, {**ENV, 'GH_TOKEN': OWN}, clear=True):
            output, counts = r.redact_stream(text)
            self.assertEqual(counts, {'github-token': 2, 'bureau-own-secret': 1})
            self.assertNotIn(TOKEN, output)
            self.assertNotIn(OWN, output)
            self.assertEqual(r.redact_stream(output), (output, {}))
            mixed = json.dumps({'a': OWN, 'b': OWN}).replace(OWN, r'fixture-credential-4\u0032', 1)
            self.assertEqual(r.redact_stream(mixed)[1], {'bureau-own-secret': 2})

    def check_round_one_export(self, text, expected, absent=()):
        run = self.root/'run'; run.mkdir()
        original = run/'stdout.jsonl'; original.write_bytes(text.encode())
        before = original.read_bytes()
        destination = self.root/'copy'
        with patch.dict(os.environ, ENV, clear=True):
            output, counts = r.redact_stream(text)
            self.assertEqual(counts, expected)
            r.export_run(run, destination)
            exported = (destination/'stdout.jsonl').read_bytes().decode('utf-8')
            self.assertEqual(exported, output)
            for value in absent: self.assertNotIn(value, exported)
            self.assertEqual(r.redact_stream(exported)[1], {})
        rows = (destination/'REDACTION.txt').read_text().splitlines()
        self.assertEqual(json.loads(rows[1].split(': ', 1)[1]), expected)
        self.assertEqual(json.loads(rows[3])['rules'], expected)
        self.assertEqual(original.read_bytes(), before)
        return output

    @staticmethod
    def claude_delta(value, field='thinking', index=0, message=None):
        event = dict(type='content_block_delta', index=index,
                     delta=dict(type=field + '_delta', **{field: value}))
        if message is not None: event['message_id'] = message
        return dict(type='stream_event', session_id='fixture-session', event=event)

    def test_round_one_fragments(self):
        token = 'ghp_' + 'Test42' * 6
        fields = ('thinking', 'text', 'partial_json')
        records = []
        for index, field in enumerate(fields):
            for fragment in (token[:10], token[10:]):
                event = self.claude_delta(fragment, field, index)
                if field == 'partial_json': event['event']['delta']['type'] = 'input_json_delta'
                records.append(event)
        # Codex response deltas have item/content (or summary) identifiers.
        for kind in ('response.output_text.delta', 'response.reasoning_text.delta',
                     'response.reasoning_summary_text.delta', 'response.function_call_arguments.delta'):
            records.extend(dict(type=kind, item_id=kind, content_index=0, delta=part)
                           for part in (token[:10], token[10:]))
        # App-server logs use thread/turn/item IDs; exec item.updated text is a
        # snapshot, tested separately below rather than appended as a delta.
        for method in ('item/agentMessage/delta', 'item/reasoning/textDelta',
                       'item/reasoning/summaryTextDelta', 'item/commandExecution/outputDelta'):
            records.extend(dict(method=method, params=dict(threadId='thread', turnId='turn',
                               itemId=method, delta=part)) for part in (token[:10], token[10:]))
        records.append(dict(type='assistant', message=dict(content=[dict(type='text', text=token)])))
        text = '\n'.join(map(json.dumps, records)) + '\n'
        output = self.check_round_one_export(text, {'github-token': 12}, (token[:10], token[10:]))
        self.assertEqual(output.count('[redacted-line:github-token]'), len(records) - 1)

    def test_round_two_lifecycle_anomalies(self):
        token = 'gh' + 'p_' + os.urandom(18).hex()
        records = []
        def envelope(event):
            return dict(type='stream_event', session_id='fixture-session', event=event)
        for index, kind in enumerate(('content_block_start', 'content_block_stop', 'message_stop')):
            case = [envelope(dict(type='content_block_start', index=index,
                                  content_block=dict(type='text', text=''))),
                    self.claude_delta(token[:10], index=index),
                    envelope(dict(type=kind, index=index, content_block=dict(type='text', text=''))),
                    self.claude_delta(token[10:], index=index),
                    envelope(dict(type='content_block_stop', index=index))]
            records.extend(case)
            with self.subTest(kind=kind), patch.dict(os.environ, ENV, clear=True):
                output, counts = r.redact_stream('\n'.join(map(json.dumps, case)))
                self.assertEqual(counts, {'github-token': 1})
                self.assertNotIn(token[:10], output); self.assertNotIn(token[10:], output)
        self.check_round_one_export('\n'.join(map(json.dumps, records)), {'github-token': 3},
                                    (token[:10], token[10:]))

    def test_round_two_final_snapshots(self):
        token = 'gh' + 'p_' + os.urandom(18).hex()
        partial = token[:-1]
        cases = [[self.claude_delta(partial),
                  dict(type='assistant', message=dict(content=[dict(type='text', text=token)]))]]
        for kind in ('response.reasoning_text', 'response.reasoning_summary_text'):
            cases.append([dict(type=kind + '.delta', item_id=kind, delta=partial),
                          dict(type=kind + '.done', item_id=kind, text=token)])
        records = []
        for index, case in enumerate(cases):
            records.extend(case)
            with self.subTest(case=index), patch.dict(os.environ, ENV, clear=True):
                output, counts = r.redact_stream('\n'.join(map(json.dumps, case)))
                self.assertEqual(counts, {'github-token': 1})
                self.assertNotIn(partial, output)
        self.check_round_one_export('\n'.join(map(json.dumps, records)), {'github-token': 3}, (partial,))

    def test_round_two_substring_negative_control(self):
        token = 'gh' + 'p_' + os.urandom(18).hex()
        # No prefix, no stream assembly, and nested escapes: only the file-wide
        # substring index can remove this partial. Seven characters stay public.
        partial = token[9:-1]
        escaped = ''.join('\\u%04x' % ord(c) for c in partial)
        partial_line = json.dumps(dict(text='{"note":"' + escaped + '"}'))
        short_line = json.dumps(dict(text=token[9:16]))
        threshold_line = json.dumps(dict(text=token[9:17]))
        text = '\n'.join((partial_line, json.dumps(dict(text=token)), short_line, threshold_line))
        def check():
            output, counts = r.redact_stream(text)
            self.assertEqual(counts, {'github-token': 1})
            self.assertNotIn(partial_line, output, 'partial fragment survived substring redaction')
            self.assertIn(short_line, output)
            self.assertNotIn(threshold_line, output)
        with patch.dict(os.environ, ENV, clear=True):
            check()
            with patch.object(r, '_shares_secret', return_value=False):
                with self.assertRaisesRegex(AssertionError, 'partial fragment survived'):
                    check()

    def test_round_two_split_counts(self):
        value = os.urandom(12).hex() + 'Z9'
        records = []
        for index, parts in enumerate((('{"password":"' + value[:10], value[10:] + '"}'),
                                       ('Authorization: Bearer ' + value[:10], value[10:]))):
            records.extend(self.claude_delta(part, index=index) for part in parts)
        self.check_round_one_export('\n'.join(map(json.dumps, records)),
                                    {'secret-assignment': 1, 'bearer-token': 1}, (value[:10], value[10:]))

    def test_round_two_session_work_is_linear(self):
        # Count ALL executed Python lines in the real stream processor, rather
        # than selected old/new branches or wall time. Every pending session is
        # open before stops begin; the previous global close loop is quadratic.
        operations = []
        for size in (100, 200, 400):
            records = []
            for session in range(size):
                event = self.claude_delta('public ' + os.urandom(4).hex())
                event['session_id'] = str(session)
                records.append(event)
            records.extend(dict(type='stream_event', session_id=str(session), event=dict(type='message_stop'))
                           for session in range(size))
            visits = [0]
            def trace(frame, event, arg):
                if event == 'line' and frame.f_code is r._stream_spans.__code__: visits[0] += 1
                return trace
            previous = sys.gettrace()
            try:
                sys.settrace(trace)
                r.redact_stream('\n'.join(map(json.dumps, records)))
            finally:
                sys.settrace(previous)
            self.assertGreaterEqual(visits[0], size)
            operations.append(visits[0])
        print('Session operation counts (100/200/400): %s' % operations)
        for small, large in zip(operations, operations[1:]):
            self.assertLessEqual(large, small * 2 + 2, 'session-close work is superlinear')

    def test_round_two_scan_encoded_filename(self):
        token = 'gh' + 'p_' + os.urandom(18).hex()
        path = self.root/json.dumps(dict(text=token)).replace('ghp_', r'\u0067hp_')
        path.write_text('clean diagnostic\n')
        result = self.cli('scan', path)
        self.assertEqual(result.returncode, 0, result.stderr)
        label = json.loads(result.stdout)['file']
        self.assertNotIn(token[4:], label, 'encoded filename credential survived')
        self.assertNotIn(r'\u0067hp_', label)

    def test_round_two_provenance_counts(self):
        value = os.urandom(12).hex() + 'Z9'
        token = 'gh' + 'p_' + os.urandom(18).hex()
        # The same value in another member on a contributing line is a distinct
        # occurrence. Escaped fragment provenance must not swallow that member.
        first = self.claude_delta('Authorization: Bearer ' + value[:10])
        first['audit'] = 'Authorization: Bearer ' + value
        records = [first, self.claude_delta(value[10:])]
        records.extend(self.claude_delta(part, index=1) for part in (token + ' ', token))
        text = '\n'.join(map(json.dumps, records)).replace(value[:10], ''.join('\\u%04x' % ord(c) for c in value[:10]))
        self.check_round_one_export(text, {'bearer-token': 2, 'github-token': 2}, (value, token))

    def test_round_two_file_bounds_omit_and_keep_safe_files(self):
        token = 'gh' + 'p_' + os.urandom(18).hex()
        text = '\n'.join(map(json.dumps, [self.claude_delta(token[:10]), self.claude_delta(token[10:])]))
        for name, limits in (('assembly', dict(MAX_ASSEMBLED_BYTES=16)),
                             ('values', dict(MAX_VALUE_WORK=16))):
            run = self.root/name; run.mkdir()
            (run/'bad.jsonl').write_text(text)
            (run/'safe.txt').write_text('public diagnostic\n')
            destination = self.root/(name + '-copy')
            with patch.dict(os.environ, ENV, clear=True), patch.multiple(r, **limits):
                with self.assertRaises(r.RedactionError) as error: r.redact_stream(text)
                self.assertNotIn(token[:10], str(error.exception)); self.assertNotIn(str(run), str(error.exception))
                with patch('sys.argv', ['bureau-redact.py', 'scan', str(run/'bad.jsonl')]), \
                        patch('sys.stdout', new_callable=io.StringIO) as out, \
                        patch('sys.stderr', new_callable=io.StringIO) as err:
                    self.assertEqual(r.main(), 2)
                self.assertEqual(out.getvalue(), '')
                self.assertNotIn(str(run), err.getvalue()); self.assertNotIn(token[:10], err.getvalue())
                with self.assertRaises(r.RedactionError): r.export_run(run, destination)
            self.assertFalse((destination/'bad.jsonl').exists())
            self.assertEqual((destination/'safe.txt').read_text(), 'public diagnostic\n')
            self.assertIn('scanner limit or failure', (destination/'REDACTION.txt').read_text())
            self.assertIn('Counts per rule: {}', (destination/'REDACTION.txt').read_text())
            self.assertEqual((run/'bad.jsonl').read_text(), text)
        with patch.object(r, 'MAX_ASSEMBLED_BYTES', 16):
            # Global budget crosses keys, and limits are not reset by stops.
            records = [self.claude_delta(token[:10], index=0), self.claude_delta(token[10:], index=1)]
            with self.assertRaises(r.RedactionError): r.redact_stream('\n'.join(map(json.dumps, records)))
        # The per-key byte bound counts UTF-8 bytes, including non-ASCII text.
        with patch.object(r, 'MAX_BLOCK', 16):
            output, counts = r.redact_stream(json.dumps(self.claude_delta(chr(0x1f600) * 6)))
            self.assertEqual(counts, {'stream-limit': 1})
            self.assertNotIn('\\ud83d', output)

    def test_round_two_whole_tokens_and_split_escapes(self):
        token = 'gh' + 'p_' + os.urandom(18).hex()
        inner = json.dumps(dict(text=token)).replace('ghp_', r'\u0067hp_')
        cut = inner.index(r'\u0067') + 3
        records = [self.claude_delta(inner[:cut]), self.claude_delta(inner[cut:]),
                   dict(text='public before ' + token + ' public after')]
        output = self.check_round_one_export('\n'.join(map(json.dumps, records)), {'github-token': 2},
                                            ('public before', 'public after', token))
        self.assertIn(json.dumps(dict(text='[redacted:github-token]')), output)

    def test_round_one_stream_identity_bounds_and_fallback(self):
        token = 'ghp_' + 'Test42' * 6
        records = [self.claude_delta(token[:10], index=0, message='a'),
                   self.claude_delta(token[10:], index=1, message='a'),
                   self.claude_delta(token[10:], index=0, message='b'),
                   dict(type='item.updated', item=dict(id='one', type='agent_message', text=token[:10])),
                   dict(type='item.updated', item=dict(id='one', type='agent_message', text=token[10:]))]
        text = '\n'.join(map(json.dumps, records)) + '\n'
        with patch.dict(os.environ, ENV, clear=True):
            self.assertEqual(r.redact_stream(text), (text, {}))
            records = [self.claude_delta(token[:10]), self.claude_delta(token[10:])]
            for limits in (dict(MAX_BLOCK=16), dict(MAX_FRAGMENTS=1)):
                with patch.multiple(r, **limits):
                    output, counts = r.redact_stream('\n'.join(map(json.dumps, records)))
                    self.assertTrue(counts.get('stream-limit'))
                    self.assertNotIn(token[:10], output); self.assertNotIn(token[10:], output)
            # Reusing the same index in a later message is a different block.
            records = []
            for message, part in (('a', token[:10]), ('b', token[10:])):
                records.extend((dict(type='stream_event', session_id='fixture-session',
                                     event=dict(type='message_start', message=dict(id=message))),
                                self.claude_delta(part),
                                dict(type='stream_event', session_id='fixture-session',
                                     event=dict(type='content_block_stop', index=0)),
                                dict(type='stream_event', session_id='fixture-session', event=dict(type='message_stop'))))
            body = '\n'.join(map(json.dumps, records))
            self.assertEqual(r.redact_stream(body), (body, {}))
            # Interleaved block IDs do not get concatenated with one another.
            records = [self.claude_delta(token[:10], index=0), self.claude_delta('public', index=1),
                       self.claude_delta(token[10:], index=0)]
            output, counts = r.redact_stream('\n'.join(map(json.dumps, records)))
            self.assertEqual(counts, {'github-token': 1}); self.assertIn('public', output)
            # Context can cross a delta boundary even if the value does not.
            records = [self.claude_delta('password: '), self.claude_delta(json.dumps('Fake' + 'Value42'))]
            output, counts = r.redact_stream('\n'.join(map(json.dumps, records)))
            self.assertEqual(counts, {'secret-assignment': 1}); self.assertNotIn('Value42', output)
            # Malformed/unknown envelopes still receive raw AND decoded scans.
            bad_delta = self.claude_delta(token); bad_delta['event']['delta']['type'] = []
            for record in (dict(type='unknown', delta=token), bad_delta,
                           self.claude_delta(token, index=[]), dict(type='stream_event', event=[])):
                body = json.dumps(record).replace('ghp_', r'\u0067hp_')
                self.assertEqual(r.redact_stream(body)[1], {'github-token': 1} if token in json.dumps(record) else {})

    def test_round_one_nested_json(self):
        token = 'ghp_' + 'Test42' * 6
        inner = json.dumps({'text': token + ' ' + token}).replace('ghp_', r'\u0067hp_')
        password = 'Fake' + 'Value42'
        assignment = json.dumps({'password': password}).replace('password', r'pass\u0077ord').replace('Value', r'\u0056alue')
        text = json.dumps(dict(text=json.dumps(dict(inner=inner, credential=assignment)))) + '\n'
        self.check_round_one_export(text, {'github-token': 2, 'secret-assignment': 1},
                                    ('Test42', 'Value42', 'Tail42'))
        with patch.dict(os.environ, ENV, clear=True):
            for limits in (dict(MAX_JSON_DEPTH=1), dict(MAX_JSON_WORK=8)):
                with patch.multiple(r, **limits):
                    output, counts = r.redact_stream(text)
                    self.assertTrue(counts.get('json-limit'))
                    self.assertNotIn('Test42', output); self.assertNotIn('Value42', output)
                    self.assertEqual(r.redact_stream(output)[1], {})
            # Work is shared across sibling strings, rather than reset for each.
            sibling = json.dumps(['public'])
            body = json.dumps(dict(a=sibling, b=sibling))
            with patch.object(r, 'MAX_JSON_WORK', len(sibling) + 1):
                output, counts = r.redact_stream(body)
                self.assertEqual(counts, {'json-limit': 1})
                self.assertNotIn('public', output)

    def test_round_one_quoted_assignment_tails(self):
        prefix = ''.join(('aB3dE6gH9jK2mN5', 'pQ8sT1vW4yZ7'))
        cases = []
        for name in ('password', 'secret'):
            cases.extend((name + '=' + json.dumps(prefix + '"Tail42'),
                          name + "='" + prefix + chr(92) + "'Tail42'",
                          name + '="' + prefix + chr(92) + chr(92) + 'Tail42"'))
        self.check_round_one_export('\n'.join(cases) + '\n', {'generic-secret-assignment': len(cases)},
                                    (prefix, 'Tail42'))
        # A quoted value below the shared entropy/length floor stays untouched.
        for body in ('password="onlyletters"', 'secret="' + 'abCD' * 20 + '"'):
            self.assertEqual(r.redact(body, {}), (body, []))

    def test_round_one_multiline_assignment(self):
        value = 'Fake' + 'Value42'
        text = '{"password":\n' + json.dumps(value) + ',"pass\\u0077ord":\r\n' + json.dumps(value) + '}\n'
        output = self.check_round_one_export(text, {'secret-assignment': 2}, (value,))
        self.assertIn('"password":\n', output)
        self.assertIn('\r\n', output)

    def test_round_one_unterminated_assignment(self):
        value = 'Fake' + 'Value42'
        text = '{"password":"' + value + '\n{"pass\\u0077ord":\n"' + value + chr(92)
        output = self.check_round_one_export(text, {'secret-assignment': 2}, (value,))
        self.assertIn('"password":"[redacted:secret-assignment]', output)

    def test_round_one_counts_before_line_replacement(self):
        token = 'ghp_' + 'Test42' * 6
        aws = 'AKIA' + 'A' * 16
        text = json.dumps({'a': aws + ' ' + aws, 'b': token, 'c': token}).replace('ghp_', r'\u0067hp_') + '\n'
        self.check_round_one_export(text, {'aws-access-key-id': 2, 'github-token': 2}, (aws, token))
        # One escaped and one literal occurrence in a single outer token still
        # count twice, rather than once per token or twice per decoded layer.
        with patch.dict(os.environ, ENV, clear=True):
            mixed = json.dumps({'text': token + ' ' + token}).replace('ghp_', r'\u0067hp_', 1)
            self.assertEqual(r.redact_stream(mixed)[1], {'github-token': 2})

    def test_round_one_manifest_case_collision(self):
        run = self.root/'run'; run.mkdir()
        (run/'redaction.txt').write_text('ordinary source bytes')
        destination = self.root/'copy'
        with patch.dict(os.environ, ENV, clear=True): r.export_run(run, destination)
        rows = (destination/'REDACTION.txt').read_text().splitlines()
        entry = json.loads(rows[3])
        self.assertNotEqual(entry['exported'].casefold(), 'redaction.txt')
        self.assertEqual((destination/entry['exported']).read_text(), 'ordinary source bytes')
        self.assertEqual((run/'redaction.txt').read_text(), 'ordinary source bytes')

    def test_reasoning_only_acceptance_and_skipping_negative_control(self):
        run = self.root/'run'; run.mkdir()
        original = run/'stdout.jsonl'
        text = json.dumps({'type': 'item.completed', 'item': {'type': 'reasoning', 'text': TOKEN}}) + '\n'
        original.write_bytes(text.encode())
        before = original.read_bytes()
        digest = hashlib.sha256(before).hexdigest()

        def check_scan():
            with patch.object(sys, 'argv', ['bureau-redact.py', 'scan', str(original)]), \
                    patch('sys.stdout', new_callable=io.StringIO) as output:
                self.assertEqual(r.main(), 1, 'reasoning-only stream was reported clean')
            self.assertEqual(json.loads(output.getvalue())['rules'], {'github-token': 1})

        def check_export(destination):
            r.export_run(run, destination)
            self.assertNotIn(TOKEN, (destination/'stdout.jsonl').read_text(), 'reasoning-only token survived export')
            rows = [json.loads(line) for line in (destination/'REDACTION.txt').read_text().splitlines()[3:]]
            self.assertEqual(rows[0]['sha256'], digest)
            self.assertEqual(original.read_bytes(), before)

        with patch.dict(os.environ, ENV, clear=True):
            check_scan()
            check_export(self.root/'copy')
            scanner = r.redact_stream
            def skip_reasoning(body):
                if '"type": "reasoning"' in body:
                    return body, {}
                return scanner(body)
            with patch.object(r, 'redact_stream', side_effect=skip_reasoning):
                with self.assertRaisesRegex(AssertionError, 'reasoning-only stream was reported clean'):
                    check_scan()
                with self.assertRaisesRegex(AssertionError, 'reasoning-only token survived export'):
                    check_export(self.root/'negative-copy')
        self.assertEqual(original.read_bytes(), before)
        clean_run = self.root/'clean-run'; clean_run.mkdir()
        clean = json.dumps({'type': 'item.completed', 'item': {'type': 'reasoning', 'text': 'ordinary output'}}) + '\r\n'
        (clean_run/'stdout.jsonl').write_bytes(clean.encode())
        self.assertEqual(self.cli('scan', clean_run).returncode, 0)
        self.assertEqual(self.cli('export', clean_run, self.root/'clean-copy').returncode, 0)
        self.assertEqual((self.root/'clean-copy/stdout.jsonl').read_bytes(), clean.encode())
        self.assertIn('Counts per rule: {}', (self.root/'clean-copy/REDACTION.txt').read_text())

    def test_destination_subdirectory_swap_fails_closed_and_control(self):
        real_open = os.open
        for unsafe in (False, True):
            with self.subTest(unsafe=unsafe):
                run = self.root/('run-' + str(unsafe)); (run/'nested').mkdir(parents=True)
                (run/'nested/stdout.txt').write_text('inside fixture bytes')
                outside = self.root/('outside-' + str(unsafe)); outside.mkdir()
                sentinel = outside/'sentinel'; sentinel.write_text('unchanged sentinel')
                destination = self.root/('copy-' + str(unsafe))
                swapped = []
                def race(name, flags, *args, **kwargs):
                    # This is the destination open after mkdir, with root held.
                    if name == 'nested' and (destination/'nested').is_dir() and not swapped:
                        swapped.append(True)
                        (destination/'nested').rename(destination/'held')
                        (destination/'nested').symlink_to(outside, target_is_directory=True)
                        if unsafe: flags &= ~os.O_NOFOLLOW
                    return real_open(name, flags, *args, **kwargs)
                with patch.object(r.os, 'open', side_effect=race), \
                        patch.object(sys, 'argv', ['bureau-redact.py', 'export', str(run), str(destination)]), \
                        patch('sys.stderr', new_callable=io.StringIO) as errors:
                    code = r.main()
                self.assertTrue(swapped, 'destination race was not exercised')
                self.assertEqual(sentinel.read_text(), 'unchanged sentinel')
                def assert_confined():
                    self.assertFalse((outside/'stdout.txt').exists(), 'bytes escaped destination')
                if unsafe:
                    self.assertEqual(code, 0, errors.getvalue())
                    with self.assertRaisesRegex(AssertionError, 'bytes escaped destination'):
                        assert_confined()
                else:
                    assert_confined()
                    self.assertEqual(code, 2)
                    self.assertEqual(errors.getvalue(), 'Secret scanner failed.\n')
                    self.assertFalse(destination.exists())

    def test_argument_errors_do_not_echo_arguments(self):
        path = self.root/'stdout.txt'; path.write_text(CLEAN)
        cases = [
            (('scan', path, '--' + TOKEN), 3),
            (('export', self.root/'run', self.root/'copy', '--' + TOKEN), 4),
            (('export', self.root/'run', self.root/'copy', TOKEN), 4),
            (('scan', path, '--help=' + TOKEN), 3),
            (('export', self.root/'run', '--help=' + TOKEN), 3),
            ((TOKEN, 'scan', path), 1),
            ((TOKEN, 'export', self.root/'run', self.root/'copy'), 1),
            (('scan',), 2),
            (('export', self.root/'run'), 3),
        ]
        for args, position in cases:
            with self.subTest(args=args):
                result = self.cli(*args)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, '')
                self.assertEqual(result.stderr, 'usage: bureau-redact.py scan <path>... | export <run-dir> <dest-dir>\n'
                                 'Secret scanner argument error at position %d.\n' % position)
                self.assertNotIn(TOKEN, result.stderr)
        # Scan accepts several paths; extra paths and invalid filesystem values
        # must also fail without printing the supplied argument.
        for args in (('scan', path, TOKEN), ('scan', '\0' + TOKEN),
                     ('export', '\0' + TOKEN, self.root/'copy')):
            result = self.cli(*args) if '\0' not in ''.join(map(str, args)) else None
            if result is None:
                with patch.object(sys, 'argv', ['bureau-redact.py', *map(str, args)]), patch('sys.stderr', new_callable=io.StringIO) as err:
                    self.assertEqual(r.main(), 2)
                diagnostic = err.getvalue()
            else:
                self.assertEqual(result.returncode, 2)
                diagnostic = result.stdout + result.stderr
            self.assertNotIn(TOKEN, diagnostic)

    def test_clean_corpus_and_byte_preservation(self):
        clean = '\n'.join((CLEAN, 'sha256=' + 'ab42' * 16, 'integrity=sha512-' + 'aB/4+' * 40 + '==',
                           'KEY=$OTHER', 'KEY=${OTHER}', 'KEY=%OTHER%', 'token: <your token>',
                           'https://example.invalid/path?query=words', 'aB/4+' * 40 + '==',
                           'source/path/to/file.txt', 'A token is required.', 'password=onlyletters'))
        self.assertEqual(r.redact(clean, {}), (clean, []))
        run = self.root/'run'; run.mkdir()
        original = run/'stdout.txt'; original.write_bytes(clean.encode())
        proc = self.cli('scan', original)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)['rules'], {})
        proc = self.cli('export', run, self.root/'copy')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((self.root/'copy/stdout.txt').read_bytes(), clean.encode())
        self.assertEqual(original.read_bytes(), clean.encode())

    def test_assignment_prefixes_do_not_hide_credentials(self):
        for prefix in ('Config: ', 'Config=', 'Config: Settings: ', '"Config": '):
            for assignment in ('API_KEY=FakeValue42', '"access_token": "FakeValue42"', "password: 'FakeValue42'"):
                with self.subTest(prefix=prefix, assignment=assignment):
                    output, counts = r.redact(prefix + assignment, {})
                    self.assertEqual(counts, [('secret-assignment', 1)])
                    self.assertEqual(output, prefix + assignment.replace('FakeValue42', '[redacted:secret-assignment]'))

    def test_all_exact_names_and_prefixes_and_short_values(self):
        for name in (*NAMES, *(prefix + 'CREDENTIAL' for prefix in PREFIXES)):
            with self.subTest(name=name):
                self.assertEqual(r.redact('before ' + OWN + ' after', {name: OWN}),
                                 ('before [redacted:bureau-own-secret] after', [('bureau-own-secret', 1)]))
        self.assertEqual(r.redact('abc12 abc123', {'GH_TOKEN': 'abc12'}), ('abc12 abc123', []))
        self.assertEqual(r.redact('abc123', {'GH_TOKEN': 'abc123'})[1], [('bureau-own-secret', 1)])
        with patch.dict(os.environ, {**ENV, 'OPENAI_CREDENTIAL': OWN}, clear=True), patch('sys.stderr', new_callable=io.StringIO) as err:
            body, counts = r.redact(OWN + ' and ' + OWN)
        self.assertEqual(body.count('[redacted:bureau-own-secret]'), 2)
        self.assertEqual(counts, [('bureau-own-secret', 2)])
        self.assertEqual(err.getvalue(), '')

    def test_counts_and_idempotent_placeholders(self):
        body, counts = r.redact(TOKEN + '\nAPI_KEY=FakeValue42\n' + TOKEN, {})
        self.assertEqual(counts, [('github-token', 2), ('secret-assignment', 1)])
        self.assertEqual(r.redact(body, {}), (body, []))

    def test_adjacent_credentials_reach_fixed_point(self):
        token = 'ghp_' + 'Test42' * 6
        environ = {'GH_TOKEN': 'prefix42'}
        expected = '[redacted:bureau-own-secret][redacted:github-token]'
        for separator in ('', ' '):
            text = 'prefix42' + separator + token
            output, counts = r.redact(text, environ)
            self.assertEqual(output, expected.replace('][', ']' + separator + '['))
            self.assertEqual(counts, [('bureau-own-secret', 1), ('github-token', 1)])
            self.assertEqual(r.redact(output, environ), (output, []))
        matching = r._spans
        with patch.object(r, '_spans', side_effect=lambda text, exact: matching(text, exact) if text.startswith('prefix42') else []):
            partial, _ = r.redact('prefix42' + token, environ)
        self.assertIn(token, partial)
        self.assertNotEqual(r.redact(partial, environ)[0], partial)
        samples = [sample for values in SAMPLES.values() for sample in values]
        for left in samples:
            for right in samples:
                with self.subTest(left=left, right=right), patch.object(r, '_spans', wraps=matching) as calls:
                    output, counts = r.redact(left + right, {'GH_TOKEN': OWN})
                    self.assertLess(calls.call_count, r.MAX_PASSES)
                self.assertEqual(r.redact(output, {'GH_TOKEN': OWN}), (output, []))
        with patch.object(r, 'MAX_PASSES', 1):
            with self.assertRaises(r.RedactionError) as caught: r.redact('prefix42' + token, environ)
        self.assertNotIn(token, str(caught.exception))

    def test_export_bearer_and_url_password(self):
        run = self.root/'run'; run.mkdir()
        samples = {'bearer.txt': ('Authorization: Bearer FakeBearer42', 'bearer-token'),
                   'url.txt': ('https://user:FakePassword42@example.invalid/path', 'url-password')}
        for name, (text, _) in samples.items(): (run/name).write_text(text)
        dest = self.root/'copy'
        result = self.cli('export', run, dest)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = (dest/'REDACTION.txt').read_text()
        self.assertIn('Counts per rule: {"bearer-token": 1, "url-password": 1}', report)
        for name, (text, rule) in samples.items():
            output = (dest/name).read_text()
            self.assertIn('[redacted:' + rule + ']', output)
            self.assertEqual(self.cli('scan', dest/name).returncode, 0)
            self.assertEqual((run/name).read_text(), text)

    def test_exact_secret_logs_warn_without_disclosing_values(self):
        run = self.root/'run'; run.mkdir()
        original = run/'stdout.jsonl'
        original.write_text(json.dumps(dict(type='item.completed', item=dict(type='reasoning', text=OWN + ' ' + OWN), chat_id=1234567)))
        digest = hashlib.sha256(original.read_bytes()).hexdigest()
        environ = {**ENV, 'OPENAI_CREDENTIAL':OWN, 'TELEGRAM_ALERT_CHAT_ID':'1234567'}
        result = self.cli('scan', run, environ=environ)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)['rules'], {'bureau-own-secret':3})
        self.assertEqual(result.stderr.count('should be rotated'), 1)
        self.assertNotIn(OWN, result.stdout + result.stderr)
        result = self.cli('export', run, self.root/'copy', environ=environ)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr.count('should be rotated'), 1)
        self.assertNotIn(OWN, (self.root/'copy/stdout.jsonl').read_text())
        self.assertNotIn('1234567', (self.root/'copy/stdout.jsonl').read_text())
        self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), digest)

    def test_stream_scan_export_and_original_digests(self):
        repo = self.root/'repo'; repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(repo)], check=True, timeout=10)
        run = repo/'logs/provider-runs/fixture'; run.mkdir(parents=True)
        records = [dict(type='item.completed', item=dict(type='reasoning', text=TOKEN)),
                   dict(type='assistant', message=dict(content=[dict(type='thinking', thinking=TOKEN)])),
                   dict(type='item.completed', item=dict(type='command_execution', aggregated_output=TOKEN)),
                   dict(type='stream_event', event=dict(delta=dict(type='thinking_delta', thinking=TOKEN)))]
        original = run/'stdout.jsonl'
        # Escape the token's first letter in one item: scanning raw JSON is insufficient.
        original.write_text(json.dumps(records[0]).replace('ghp_', '\\u0067hp_') + '\n')
        (run/'other.jsonl').write_text('\n'.join(json.dumps(item) for item in records[1:]) + '\nplain ' + TOKEN + '\n')
        (run/'stderr.txt').write_text('clean diagnostic\r\n')
        (run/'binary').write_bytes(b'\x00\xff\x01')
        (run/'link').symlink_to(original)
        before = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in run.iterdir() if path.is_file() and not path.is_symlink()}
        result = self.cli('scan', original)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)['rules'], {'github-token': 1})
        self.assertNotIn(TOKEN, result.stdout + result.stderr)
        dest = self.root/'export'
        result = self.cli('export', run, dest)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(TOKEN, (dest/'stdout.jsonl').read_text())
        self.assertEqual((dest/'stdout.jsonl').read_text(), '[redacted-line:github-token]\n')
        self.assertEqual((dest/'other.jsonl').read_text().count('[redacted:github-token]'), 4)
        self.assertEqual((dest/'stderr.txt').read_bytes(), (run/'stderr.txt').read_bytes())
        report = (dest/'REDACTION.txt').read_text()
        self.assertIn('redaction ran', report)
        self.assertIn('"github-token": 5', report)
        for name, digest in before.items():
            self.assertIn(digest, report)
            self.assertEqual(hashlib.sha256((run/name).read_bytes()).hexdigest(), digest)
        self.assertFalse((dest/'binary').exists()); self.assertFalse((dest/'link').exists())
        self.assertIn('"file": "binary"', report); self.assertIn('"file": "link"', report)
        refused = self.cli('export', run, dest)
        self.assertEqual(refused.returncode, 2)
        self.assertIn('already exists', refused.stderr)
        for forbidden in (repo/'copy', run/'copy'):
            self.assertNotEqual(self.cli('export', run, forbidden).returncode, 0)
            self.assertFalse(forbidden.exists())
        with patch.object(r.subprocess, 'run', return_value=types.SimpleNamespace(returncode=128)):
            with self.assertRaises(r.RedactionError): r.export_run(run, repo/'copy')
        self.assertFalse((repo/'copy').exists())
        self.assertEqual(self.cli('scan', dest/'stdout.jsonl').returncode, 0)
        self.assertEqual(self.cli('scan', run/'missing').returncode, 2)
        self.assertEqual(self.cli('scan', run/'binary').returncode, 2)
        # The directory scanner reaches the reasoning-only file as well.
        (run/'binary').unlink(); (run/'link').unlink()
        self.assertEqual(self.cli('scan', repo/'logs/provider-runs').returncode, 1)

    def test_multiline_plain_key_and_failed_export_cleanup(self):
        run = self.root/'run'; run.mkdir()
        key = '-----BEGIN RSA PRIVATE KEY-----\nFakeTest42\n-----END RSA PRIVATE KEY-----\n'
        (run/'stderr').write_text(key)
        self.assertEqual(json.loads(self.cli('scan', run).stdout)['rules'], {'private-key': 1})
        with patch.object(r, 'redact_stream', side_effect=RuntimeError('fixture failure')):
            with self.assertRaises(RuntimeError): r.export_run(run, self.root/'copy')
        self.assertFalse((self.root/'copy').exists())

    def test_private_keys_across_json_fields_and_lines(self):
        parts = ['-----BEGIN PRIVATE KEY-----', 'QUJDRA==', '-----END PRIVATE KEY-----']
        cases = [json.dumps(dict(pem=parts)) + '\n',
                 json.dumps(dict(pem='\n'.join(parts))) + '\n',
                 '\n'.join(json.dumps(dict(text=part)) for part in parts) + '\n',
                 '{"begin":' + json.dumps(parts[0]) + ',"body":"QUJDRA==","end":' + json.dumps(parts[2]) + ',"end":"public"}\n',
                 json.dumps(dict(pem=parts)).replace('-----BEGIN', r'\u002d----BEGIN') + '\n',
                 '\n'.join(json.dumps(dict(text=part)) for part in parts).replace('-----BEGIN', r'\u002d----BEGIN') + '\n',
                 '{"begin":"\\u002d----BEGIN PRIVATE KEY-----","body":"QUJDRA==","end":' + json.dumps(parts[2]) + ',"end":"public"}\n',
                 '{"text":"\\u002d----BEGIN PRIVATE KEY-----","text":"public"}\n' +
                 '\n'.join(json.dumps(dict(text=part)) for part in parts[1:]) + '\n',
                 '{"key":"\\u002d----BEGIN PRIVATE KEY-----","body":"QUJDRA==","key":' + json.dumps(parts[2]) + '}\n',
                 '{"key":"\\u002d----BEGIN PRIVATE KEY-----"}\n{"body":"QUJDRA=="}\n{"key":' + json.dumps(parts[2]) + '}\n',
                 '{"key":"-----BEGIN PRIVATE KEY-----"}\n{"body":"QUJDRA=="}\n{"key":"-----END PRIVATE KEY-----"}\n']
        for index, text in enumerate(cases):
            with self.subTest(case=index):
                run = self.root/('run-%d' % index); run.mkdir()
                original = run/'stdout.jsonl'; original.write_text(text)
                digest = hashlib.sha256(original.read_bytes()).hexdigest()
                result = self.cli('scan', original)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(json.loads(result.stdout)['rules'], {'private-key': 1})
                output, counts = r.redact_stream(text)
                self.assertEqual(counts, {'private-key': 1})
                self.assertEqual(output, '[redacted-line:private-key]\n')
                self.assertEqual(r.redact_stream(output)[1], {})
                # Isolate block detection: the new independent substring pass
                # can also remove an entire line via a detected END delimiter.
                with patch.object(r, '_private_spans', return_value=iter(())), \
                        patch.object(r, '_shares_secret', return_value=False), \
                        patch.object(r.secrets, 'SECRET_RULES', tuple(row for row in r.secrets.SECRET_RULES if row[0] != 'private-key-header')):
                    partial, _ = r.redact_stream(text)
                self.assertIn('QUJDRA==', partial)
                dest = self.root/('copy-%d' % index)
                result = self.cli('export', run, dest)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.cli('scan', dest/'stdout.jsonl').returncode, 0)
                self.assertNotIn('QUJDRA==', (dest/'stdout.jsonl').read_text())
                self.assertIn(digest, (dest/'REDACTION.txt').read_text())
                self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), digest)
        incomplete = '{ "text": "\\u002d----BEGIN PRIVATE KEY-----", "text": "public" }\r\n'
        self.assertEqual(r.redact_stream(incomplete), ('[redacted-line:private-key-header]\r\n', {'private-key-header': 1}))

    def test_json_unicode_line_separators(self):
        token = 'ghp_' + 'Test42' * 6
        for index, separator in enumerate(('\u2028', '\u0085', '\u2029')):
            with self.subTest(separator=repr(separator)):
                run = self.root/('run-%d' % index); run.mkdir()
                text = json.dumps(dict(item=dict(type='reasoning', text='prefix ' + separator + token)),
                                  ensure_ascii=False).replace('ghp_', r'\u0067hp_') + ('\n', '\r\n', '')[index]
                original = run/'stdout.jsonl'; original.write_bytes(text.encode())
                result = self.cli('scan', original)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(json.loads(result.stdout)['rules'], {'github-token': 1})
                output, counts = r.redact_stream(text)
                self.assertEqual(counts, {'github-token': 1})
                self.assertEqual(output, '[redacted-line:github-token]' + ('\n', '\r\n', '')[index])
                self.assertEqual(r.redact_stream(output), (output, {}))
                dest = self.root/('copy-%d' % index)
                result = self.cli('export', run, dest)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((dest/'stdout.jsonl').read_bytes(), output.encode())
                self.assertEqual(self.cli('scan', dest/'stdout.jsonl').returncode, 0)
                self.assertEqual(original.read_bytes(), text.encode())

    def test_exact_values_in_replaced_key_lines_still_warn(self):
        run = self.root/'run'; run.mkdir()
        value = r'Fake\u0056alue42'
        text = '{"key":"-----BEGIN PRIVATE KEY-----"}\n{"body":"' + value + '"}\n{"key":"-----END PRIVATE KEY-----"}\n'
        original = run/'stdout.jsonl'; original.write_text(text)
        for own in (value, 'FakeValue42'):
            environ = {**ENV, 'GH_TOKEN': own}
            result = self.cli('scan', original, environ=environ)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertEqual(json.loads(result.stdout)['rules'], {'bureau-own-secret': 1, 'private-key': 1})
            self.assertIn('should be rotated', result.stderr)
        dest = self.root/'copy'
        result = self.cli('export', run, dest, environ=environ)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('should be rotated', result.stderr)
        self.assertEqual((dest/'stdout.jsonl').read_text(), '[redacted-line:private-key]\n')
        self.assertEqual(self.cli('scan', dest, environ=environ).returncode, 0)

    def test_export_redacts_names_and_resolves_collisions(self):
        run = self.root/'run'; run.mkdir()
        tokens = ['ghp_' + 'Test42' * 6, 'ghp_' + 'Other4' * 6]
        samples = {'[redacted:github-token].txt': 'existing placeholder\n'}
        for index, token in enumerate(tokens):
            samples[token + '.txt'] = 'file %d\n' % index
            samples[token + '/stdout.txt'] = 'directory %d\n' % index
            samples[('Case-' if index == 0 else 'case-') + token + '.txt'] = 'case %d\n' % index
        for name, text in samples.items():
            path = run/name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(text)
        dest = self.root/'copy'
        result = self.cli('export', run, dest)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = (dest/'REDACTION.txt').read_text()
        entries = [json.loads(line) for line in report.splitlines()[3:]]
        self.assertEqual(len(entries), len(samples))
        for token in tokens:
            self.assertNotIn(token, report)
            self.assertFalse(any(token in path.relative_to(dest).as_posix() for path in dest.rglob('*')))
        self.assertEqual(len({entry['exported'] for entry in entries}), len(samples))
        self.assertEqual({(dest/entry['exported']).read_text() for entry in entries}, set(samples.values()))
        for path in dest.rglob('*'):
            self.assertEqual(r.redact_stream(path.relative_to(dest).as_posix())[1], {})
        self.assertEqual(self.cli('scan', dest).returncode, 0)
        for name, text in samples.items():
            self.assertEqual((run/name).read_text(), text)
            self.assertIn(hashlib.sha256(text.encode()).hexdigest(), report)

    def test_export_rescans_before_writing_and_finishes_safe_files(self):
        run = self.root/'run'; run.mkdir()
        for name, text in (('a-unsafe.txt', TOKEN), ('b-clean.txt', CLEAN), ('c-secret.txt', 'API_KEY=FakeValue42')):
            (run/name).write_text(text)
        dest = self.root/'copy'
        scanner = r.redact_stream
        def missed_redaction(text):
            return (text, {'github-token': 1}) if text == TOKEN else scanner(text)
        with patch.dict(os.environ, ENV, clear=True), patch.object(r, 'redact_stream', side_effect=missed_redaction), \
                patch.object(sys, 'argv', ['bureau-redact.py', 'export', str(run), str(dest)]), \
                patch('sys.stderr', new_callable=io.StringIO) as err:
            self.assertEqual(r.main(), 2)
        self.assertNotIn(TOKEN, err.getvalue())
        self.assertFalse((dest/'a-unsafe.txt').exists())
        self.assertEqual((dest/'b-clean.txt').read_text(), CLEAN.replace('\r\n', '\n'))
        self.assertIn('[redacted:secret-assignment]', (dest/'c-secret.txt').read_text())
        entries = [json.loads(line) for line in (dest/'REDACTION.txt').read_text().splitlines()[3:]]
        omitted = next(entry for entry in entries if entry['file'] == 'a-unsafe.txt')
        self.assertEqual(omitted['omitted'], 'left out: could not be redacted safely')
        self.assertEqual(omitted['rules'], {'github-token': 1})
        self.assertEqual(omitted['sha256'], hashlib.sha256(TOKEN.encode()).hexdigest())
        for path in dest.iterdir(): self.assertEqual(self.cli('scan', path).returncode, 0)
        self.assertEqual((run/'a-unsafe.txt').read_text(), TOKEN)

    def test_export_manifest_rescan_failure_cleans_destination(self):
        run = self.root/'run'; run.mkdir()
        original = run/'stdout.txt'; original.write_bytes(CLEAN.encode())
        digest = hashlib.sha256(original.read_bytes()).hexdigest()
        dest = self.root/'copy'
        with patch.dict(os.environ, {**ENV, 'GH_TOKEN': digest}, clear=True):
            with self.assertRaisesRegex(r.RedactionError, 'manifest'): r.export_run(run, dest)
        self.assertFalse(dest.exists())
        self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(), digest)

    def test_json_assignments_duplicates_and_raw_text(self):
        cases = [
            '{"item":{"credentials":[{"password":"FakeValue42"}]}}',
            '{"item":{"pass\\u0077ord":"Fake\\u0056alue42"}}',
            '{"password":"FakeValue42", "password":"public"}',
            '{"text":' + json.dumps(TOKEN) + ', "text":"public"}',
            '{"text":' + json.dumps(TOKEN).replace('ghp_', '\\u0067hp_') + ', "text":"public"}',
        ]
        for index, line in enumerate(cases):
            with self.subTest(line=index):
                path = self.root/('event-%d.jsonl' % index); path.write_text(line + '\n')
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                result = self.cli('scan', path)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertTrue(json.loads(result.stdout)['rules'])
                run = self.root/('run-%d' % index); run.mkdir(); shutil.copy(path, run/'stdout.jsonl')
                dest = self.root/('copy-%d' % index)
                result = self.cli('export', run, dest)
                self.assertEqual(result.returncode, 0, result.stderr)
                output = (dest/'stdout.jsonl').read_text()
                self.assertNotIn('FakeValue42', output); self.assertNotIn(TOKEN, output)
                self.assertIn(digest, (dest/'REDACTION.txt').read_text())
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)
                self.assertEqual(hashlib.sha256((run/'stdout.jsonl').read_bytes()).hexdigest(), digest)
                self.assertEqual(self.cli('scan', dest/'stdout.jsonl').returncode, 0)
                # The old keys/values-only walk loses these assignments or the
                # earlier duplicate member, so this corpus distinguishes it.
                def leaves(value):
                    if isinstance(value, dict):
                        for key, item in value.items(): yield key; yield from leaves(item)
                    elif isinstance(value, list):
                        for item in value: yield from leaves(item)
                    elif isinstance(value, str): yield value
                self.assertFalse(any(r.redact(field, {})[1] for field in leaves(json.loads(line))))
        path = self.root/'raw.jsonl'; path.write_text('{"text":"value\\u0034"}\n')
        result = self.cli('scan', path, environ={**ENV, 'OPENAI_CREDENTIAL':r'value\u0034'})
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)['rules'], {'bureau-own-secret':1})

    def test_deep_json_uses_decoded_view(self):
        token = 'ghp_' + 'Test42' * 6
        text = '[' * 1100 + json.dumps(token).replace('ghp_', r'\u0067hp_') + ']' * 1100 + '\n'
        self.assertEqual(r.redact(text, {}), (text, []))
        with patch.dict(os.environ, ENV, clear=True):
            self.assertEqual(r.redact_stream(text), ('[redacted-line:github-token]\n', {'github-token': 1}))
        run = self.root/'run'; run.mkdir()
        original = run/'stdout.jsonl'; original.write_bytes(text.encode())
        result = self.cli('scan', original)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)['rules'], {'github-token': 1})
        dest = self.root/'copy'
        result = self.cli('export', run, dest)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((dest/'stdout.jsonl').read_text(), '[redacted-line:github-token]\n')
        self.assertEqual(self.cli('scan', dest).returncode, 0)
        self.assertEqual(original.read_bytes(), text.encode())

    def test_duplicate_members_and_clean_lines_are_preserved(self):
        token = 'ghp_' + 'Test42' * 6
        for index, value in enumerate((token, token.replace('ghp_', r'\u0067hp_'), 'public')):
            with self.subTest(case=index):
                line = '{"audit":"keep-first","audit":"keep-second","text":"' + value + '"}\r\n'
                text = CLEAN + line + '  {"text": "untouched"}  \n'
                replacement = line.replace(token, '[redacted:github-token]') if index == 0 else '[redacted-line:github-token]\r\n' if index == 1 else line
                expected = CLEAN + replacement + '  {"text": "untouched"}  \n'
                with patch.dict(os.environ, ENV, clear=True):
                    output, counts = r.redact_stream(text)
                self.assertEqual(output, expected)
                self.assertEqual(counts, {'github-token': 1} if index < 2 else {})
                if index != 1: self.assertEqual(output.count('"audit"'), 2)
                self.assertNotIn('keep-first', json.dumps(json.loads(line)))
                run = self.root/('run-%d' % index); run.mkdir()
                original = run/'stdout.jsonl'; original.write_bytes(text.encode())
                self.assertEqual(self.cli('scan', original).returncode, 1 if index < 2 else 0)
                dest = self.root/('copy-%d' % index)
                result = self.cli('export', run, dest)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((dest/'stdout.jsonl').read_bytes(), expected.encode())
                self.assertEqual(self.cli('scan', dest).returncode, 0)
                self.assertEqual(original.read_bytes(), text.encode())

    def test_json_tokens_decode_once_with_stdlib(self):
        value = 'g"\\/\b\f\n\r\t' + r'\u0067'
        text = json.dumps(value)
        self.assertEqual(list(r._json_tokens(text)), [(0, len(text), value)])
        self.assertEqual(list(r._json_tokens(r'"bad\q"')), [])
        # Even an invalid backslash-newline cannot consume the next event.
        next_line = json.dumps({'text': TOKEN}).replace('ghp_', r'\u0067hp_')
        with patch.dict(os.environ, ENV, clear=True):
            self.assertEqual(r.redact_stream('"unfinished' + chr(92) + '\n' + next_line)[1], {'github-token': 1})
        with patch.dict(os.environ, {**ENV, 'GH_TOKEN': OWN}, clear=True):
            for rule, samples in SAMPLES.items():
                for sample in samples:
                    with self.subTest(rule=rule, sample=sample):
                        text = '{"text":"' + ''.join('\\u%04x' % ord(char) for char in sample) + '"}\n'
                        output, counts = r.redact_stream(text)
                        self.assertEqual(output, '[redacted-line:' + rule + ']\n')
                        self.assertEqual(counts, {rule: 1})
                        self.assertEqual(r.redact_stream(output), (output, {}))

    def test_both_views_precede_raw_replacements(self):
        token = 'ghp_' + 'Test42' * 6
        escaped = token.replace('ghp_', r'\u0067hp_')
        for index, own in enumerate(('u0067hp_', 'prefix42')):
            line = '{"text":"' + (own if index else '') + escaped + '"}\n'
            text = CLEAN + line + CLEAN
            environ = {**ENV, 'GH_TOKEN': own}
            partial, _ = r.redact(text, environ)
            self.assertIn('Test42' * 6, partial)
            with patch.dict(os.environ, environ, clear=True):
                if index == 0: self.assertEqual(r.redact_stream(partial), (partial, {}))
                output, counts = r.redact_stream(text)
                self.assertEqual(output, CLEAN + '[redacted-line:github-token]\n' + CLEAN)
                self.assertEqual(counts, {'bureau-own-secret': 1, 'github-token': 1})
                self.assertEqual(r.redact_stream(output), (output, {}))
            run = self.root/('run-%d' % index); run.mkdir()
            original = run/'stdout.jsonl'; original.write_bytes(text.encode())
            result = self.cli('scan', original, environ=environ)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertEqual(json.loads(result.stdout)['rules'], counts)
            dest = self.root/('copy-%d' % index)
            result = self.cli('export', run, dest, environ=environ)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((dest/'stdout.jsonl').read_bytes(), output.encode())
            self.assertEqual(self.cli('scan', dest, environ=environ).returncode, 0)
            self.assertEqual(original.read_bytes(), text.encode())

    def test_export_replacement_races_and_negative_controls(self):
        outside = self.root/'outside'; outside.mkdir()
        sentinel = 'Outside fixture must never be exported.\n'
        (outside/'stdout.txt').write_text(sentinel)
        digest = hashlib.sha256(sentinel.encode()).hexdigest()
        original_open = os.open
        for kind in ('file', 'directory'):
            for unsafe in (False, True):
                with self.subTest(kind=kind, unsafe=unsafe):
                    run = self.root/('%s-%s' % (kind, unsafe)); (run/'nested').mkdir(parents=True)
                    (run/'nested/stdout.txt').write_text('Inside fixture.\n')
                    dest = self.root/('copy-' + run.name)
                    replaced = []
                    def race(path, flags, *args, **kwargs):
                        if not replaced and path == ('stdout.txt' if kind == 'file' else 'nested'):
                            replaced.append(True)
                            if kind == 'file':
                                (run/'nested/stdout.txt').unlink()
                                (run/'nested/stdout.txt').symlink_to(outside/'stdout.txt')
                            else:
                                (run/'nested').rename(run/'held')
                                (run/'nested').symlink_to(outside, target_is_directory=True)
                        return original_open(path, flags & ~os.O_NOFOLLOW if unsafe else flags, *args, **kwargs)
                    with patch.object(r.os, 'open', side_effect=race): r.export_run(run, dest)
                    self.assertTrue(replaced)
                    exported = ''.join(path.read_text() for path in dest.rglob('*') if path.is_file())
                    if unsafe:
                        self.assertIn(sentinel, exported)
                        self.assertIn(digest, exported)
                    else:
                        self.assertNotIn(sentinel, exported)
                        self.assertNotIn(digest, exported)
                        self.assertIn('omitted', exported)
        alias = self.root/'alias'; alias.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(OSError): r.export_run(alias, self.root/'refused')
        self.assertFalse((self.root/'refused').exists())

    def test_filter_failure_has_no_partial_output_or_private_diagnostics(self):
        with patch.object(r, 'credential_policy', side_effect=RuntimeError(TOKEN)):
            with self.assertRaises(r.RedactionError) as caught: r.redact(TOKEN)
        self.assertNotIn(TOKEN, str(caught.exception))

    def minimum_time(self, operation):
        times = []
        for _ in range(3):
            start = time.perf_counter(); result = operation()
            times.append(time.perf_counter() - start)
        return result, min(times)

    def assert_doubling(self, smaller, larger):
        # Minimums discard scheduling delays; leave room below quadratic 4x.
        self.assertLess(larger, smaller * 3.5 + .02)

    def test_minimum_time_discards_outliers(self):
        with patch.object(time, 'perf_counter', side_effect=(0, 30, 30, 30.1, 31, 61)):
            result, elapsed = self.minimum_time(lambda: 'result')
        self.assertEqual(result, 'result')
        self.assertAlmostEqual(elapsed, .1)

    def test_scaling_bound_negative_control(self):
        clock = [0.]
        def quadratic(text):
            clock[0] += (len(text) / 16000) ** 2 * .1
            return text, []
        times = []
        # A deterministic quadratic work clock keeps this control free of load noise.
        with patch.object(time, 'perf_counter', side_effect=lambda: clock[0]):
            for size in (16000, 32000):
                _, elapsed = self.minimum_time(lambda: quadratic('x' * size))
                times.append(elapsed)
        self.assertAlmostEqual(times[1] / times[0], 4)
        with self.assertRaises(AssertionError): self.assert_doubling(*times)

    def test_performance(self):
        text = ('ordinary diagnostic output with commit ' + 'ab42' * 10 + '\n')
        large = (text * (5 * 1024 * 1024 // len(text) + 1))[:5 * 1024 * 1024]
        (output, counts), elapsed = self.minimum_time(lambda: r.redact(large, {}))
        self.assertEqual(output, large); self.assertEqual(counts, [])
        self.assertLess(elapsed, 10)
        _, comment = self.minimum_time(lambda: r.redact(large[:60000], {}))
        self.assertLess(comment, .5)
        print('Scanner timing: 5 MiB %.3fs; 60 KB %.4fs' % (elapsed, comment))

    def test_performance_bound_negative_control(self):
        with patch.object(time, 'perf_counter', side_effect=(0, 30) * 3), patch('sys.stdout', new_callable=io.StringIO):
            with self.assertRaises(AssertionError): self.test_performance()

    def test_long_exact_secret_performance(self):
        text = 'a' * 60000
        (output, counts), elapsed = self.minimum_time(lambda: r.redact(text, {'GH_TOKEN': 'a' * 30000 + 'b'}))
        self.assertEqual((output, counts), (text, []))
        self.assertLess(elapsed, .5)
        for length, expected in ((4096, 1), (4097, 0)):
            value = 'a' * (length - 1) + 'b'
            self.assertEqual(dict(r.redact(value, {'GH_TOKEN': value})[1]).get('bureau-own-secret', 0), expected)
        print('Long exact-value timing: 60 KB %.4fs' % elapsed)

    def test_reasoning_stream_performance(self):
        line = json.dumps(dict(type='item.completed', item=dict(type='reasoning', text='ordinary output ' * 60))) + '\n'
        times = []
        with patch.dict(os.environ, ENV, clear=True):
            for size in (5 * 1024 * 1024 // 2, 5 * 1024 * 1024):
                text = line * (size // len(line))
                text += json.dumps(dict(text=' ' * (size - len(text) - len('{"text": ""}\n')))) + '\n'
                self.assertEqual(len(text), size)
                (output, counts), elapsed = self.minimum_time(lambda: r.redact_stream(text))
                times.append(elapsed)
                self.assertEqual((output, counts), (text, {}))
        self.assertLess(times[1], 15)
        self.assert_doubling(*times)
        print('Reasoning JSONL timing: 2.5 MiB %.3fs; 5 MiB %.3fs' % tuple(times))

    def test_incomplete_private_key_performance(self):
        times = []
        for count in (4096, 8192):
            text = ('-----BEGIN PRIVATE KEY-----\n' * count)
            (output, counts), elapsed = self.minimum_time(lambda: r.redact(text, {}))
            times.append(elapsed)
            self.assertEqual(output, '[redacted:private-key-header]\n' * count)
            self.assertEqual(counts, [('private-key-header', count)])
        self.assertLess(times[1], .75)
        self.assert_doubling(*times)
        print('Incomplete key timing: %.4fs / %.4fs for doubled input' % tuple(times))

    def test_url_scheme_performance(self):
        times = []
        for size in (8000, 16000, 32000, 60000):
            text = 'a.' * (size // 2)
            (output, counts), elapsed = self.minimum_time(lambda: r.redact(text, {}))
            times.append(elapsed)
            self.assertEqual((output, counts), (text, []))
        self.assertLess(times[-1], .5)
        print('URL scheme timing: ' + ' / '.join('%.4fs' % elapsed for elapsed in times))

    def test_assignment_suffix_performance(self):
        for fragment in ('key=${', 'key=<', 'key='):
            times = []
            for size in (8000, 16000, 32000, 60000):
                text = (fragment * (size // len(fragment) + 1))[:size]
                (output, counts), elapsed = self.minimum_time(lambda: r.redact(text, {}))
                times.append(elapsed)
                if fragment == 'key=':
                    self.assertEqual(counts, [('secret-assignment', 1)])
                    self.assertEqual(output, 'key=[redacted:secret-assignment]')
                else:
                    self.assertEqual((output, counts), (text, []))
            self.assertLess(times[-1], .5)
            self.assert_doubling(*times[1:3])
            print('Assignment %r timing: ' % fragment + ' / '.join('%.4fs' % elapsed for elapsed in times))

if __name__ == '__main__': unittest.main()
