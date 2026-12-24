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
from process_helpers import product_environment

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'templates/scripts'
spec = importlib.util.spec_from_file_location('redact', SCRIPTS / 'bureau-redact.py')
r = importlib.util.module_from_spec(spec); spec.loader.exec_module(r)
NAMES, PREFIXES = r.credential_policy()
ENV = {key: value for key, value in product_environment().items() if key not in NAMES and not key.startswith(PREFIXES)}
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

    def check_round_one_export(self, text, expected, absent=(), export_counts=None):
        run = self.root/'run'; run.mkdir()
        original = run/'stdout.jsonl'; original.write_bytes(text.encode())
        before = original.read_bytes()
        destination = self.root/'copy'
        with patch.dict(os.environ, ENV, clear=True):
            output, counts = r.redact_stream(text)
            self.assertEqual(r.scan_counts(text), expected)
            if export_counts is None: export_counts = expected
            self.assertEqual(counts, export_counts)
            r.export_run(run, destination)
            exported = (destination/'stdout.jsonl').read_bytes().decode('utf-8')
            self.assertEqual(exported, output)
            for value in absent: self.assertNotIn(value, exported)
            self.assertEqual(r.redact_stream(exported)[1], {})
        rows = (destination/'REDACTION.txt').read_text().splitlines()
        self.assertEqual(json.loads(rows[1].split(': ', 1)[1]), export_counts)
        self.assertEqual(json.loads(rows[3])['rules'], export_counts)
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
        output = self.check_round_one_export(text, {'github-token': 12}, (token[:10], token[10:]), export_counts={'github-token': 1})
        self.assertEqual(output.count('[stream fragment omitted]'), len(records) - 1)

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
                self.assertEqual(r.scan_counts('\n'.join(map(json.dumps, case))), {'github-token': 1})
                self.assertNotIn(token[:10], output); self.assertNotIn(token[10:], output)
        self.check_round_one_export('\n'.join(map(json.dumps, records)), {'github-token': 3},
                                    (token[:10], token[10:]), export_counts={})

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

    def test_round_two_split_counts(self):
        value = os.urandom(12).hex() + 'Z9'
        records = []
        for index, parts in enumerate((('{"password":"' + value[:10], value[10:] + '"}'),
                                       ('Authorization: Bearer ' + value[:10], value[10:]))):
            records.extend(self.claude_delta(part, index=index) for part in parts)
        self.check_round_one_export('\n'.join(map(json.dumps, records)),
                                    {'secret-assignment': 1, 'bearer-token': 1}, (value[:10], value[10:]),
                                    export_counts={'bearer-token': 1, 'secret-assignment': 1})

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
                r.scan_counts('\n'.join(map(json.dumps, records)))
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

    def test_round_two_whole_tokens_and_split_escapes(self):
        token = 'gh' + 'p_' + os.urandom(18).hex()
        inner = json.dumps(dict(text=token)).replace('ghp_', r'\u0067hp_')
        cut = inner.index(r'\u0067') + 3
        records = [self.claude_delta(inner[:cut]), self.claude_delta(inner[cut:]),
                   dict(text='public before ' + token + ' public after')]
        output = self.check_round_one_export('\n'.join(map(json.dumps, records)), {'github-token': 2}, (token,), export_counts={'github-token': 1})
        self.assertIn(json.dumps(dict(text='public before [redacted:github-token] public after')), output)

    def test_round_one_stream_identity_and_fallback(self):
        token = 'ghp_' + 'Test42' * 6
        records = [self.claude_delta(token[:10], index=0, message='a'),
                   self.claude_delta(token[10:], index=1, message='a'),
                   self.claude_delta(token[10:], index=0, message='b'),
                   dict(type='item.updated', item=dict(id='one', type='agent_message', text=token[:10])),
                   dict(type='item.updated', item=dict(id='one', type='agent_message', text=token[10:]))]
        text = '\n'.join(map(json.dumps, records)) + '\n'
        with patch.dict(os.environ, ENV, clear=True):
            self.assertEqual(r.scan_counts(text), {})
            self.assertEqual(r.redact_stream(text)[0].count('[stream fragment omitted]'), 3)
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
            self.assertEqual(r.scan_counts(body), {})
            # Interleaved block IDs do not get concatenated with one another.
            records = [self.claude_delta(token[:10], index=0), self.claude_delta('public', index=1),
                       self.claude_delta(token[10:], index=0)]
            output, counts = r.redact_stream('\n'.join(map(json.dumps, records)))
            self.assertEqual(r.scan_counts('\n'.join(map(json.dumps, records))), {'github-token': 1})
            self.assertEqual(output.count('[stream fragment omitted]'), 3)
            # Context can cross a delta boundary even if the value does not.
            records = [self.claude_delta('password: '), self.claude_delta(json.dumps('Fake' + 'Value42'))]
            output, counts = r.redact_stream('\n'.join(map(json.dumps, records)))
            self.assertEqual(r.scan_counts('\n'.join(map(json.dumps, records))), {'secret-assignment': 1})
            self.assertNotIn('Value42', output)
            # Malformed/unknown envelopes still receive raw AND decoded scans.
            bad_delta = self.claude_delta(token); bad_delta['event']['delta']['type'] = []
            for record in (dict(type='unknown', delta=token), bad_delta,
                           self.claude_delta(token, index=[]), dict(type='stream_event', event=[])):
                body = json.dumps(record).replace('ghp_', r'\u0067hp_')
                self.assertEqual(r.redact_stream(body)[1], {'github-token': 1} if token in json.dumps(record) else {})

    def round_three_export(self, records, environment=None):
        run = self.root/'run'; run.mkdir()
        text = '\n'.join(map(json.dumps, records)) + '\n'
        original = run/'stdout.jsonl'; original.write_text(text)
        before = original.read_bytes()
        destination = self.root/'copy'
        with patch.dict(os.environ, ENV if environment is None else environment, clear=True):
            r.export_run(run, destination)
        output = (destination/'stdout.jsonl').read_text()
        manifest = (destination/'REDACTION.txt').read_text().splitlines()
        entry = json.loads(manifest[3])
        self.assertEqual(entry['sha256'], hashlib.sha256(before).hexdigest())
        self.assertEqual(original.read_bytes(), before)
        self.assertEqual(self.cli('scan', destination).returncode, 0)
        return output, entry

    def assert_fragments_omitted(self, output, expected):
        # Inspect actual exported JSON strings, rather than just rescanning for
        # a recognizable prefix. Exact marker equality leaves no secret edges.
        payloads = []
        for line in output.splitlines():
            if not line.startswith('{'): continue
            record = json.loads(line)
            inner = record.get('event', record)
            if inner.get('type') == 'content_block_delta':
                payloads.append(inner['delta'])
            elif inner.get('type') == 'content_block_start':
                payloads.append(inner['content_block'])
        self.assertTrue(payloads == ['[stream fragment omitted]'] * expected,
                         'fragment payloads retain recoverable secret characters')

    @staticmethod
    def unrelated_records():
        return [dict(type='result', session_id='fixture-session', text='public record %d' % i)
                for i in range(20)]

    def assert_unrelated_retained(self, output):
        for record in self.unrelated_records():
            self.assertIn(json.dumps(record), output, 'unrelated record was erased')

    def test_round_three_short_fragment_reassembly(self):
        token = 'ghp_' + os.urandom(18).hex()
        # A detected complete snapshot cannot protect seven-character edges.
        records = [self.claude_delta(token[i:i + 7]) for i in range(0, len(token) - 1, 7)]
        records[-1]['event']['delta']['thinking'] = token[35:-1]
        # Different keys prevent assembly; all forty characters still leaked.
        records += [self.claude_delta(token[i:i + 7], index=i + 1) for i in range(0, len(token), 7)]
        fragments = len(records)
        records += [dict(type='assistant', message=dict(content=[dict(type='text', text=token)]))]
        records += self.unrelated_records()
        output, entry = self.round_three_export(records)
        self.assert_fragments_omitted(output, fragments)
        self.assert_unrelated_retained(output)
        self.assertEqual(entry['rules'], {'github-token': 1})

    def test_round_three_key_reuse_collision(self):
        token = 'ghp_' + os.urandom(18).hex()
        def start(text):
            return dict(type='stream_event', session_id='fixture-session',
                        event=dict(type='content_block_start', index=0,
                                   content_block=dict(type='text', text=text)))
        records = [start('unrelated'), dict(type='stream_event', session_id='fixture-session',
                   event=dict(type='content_block_stop', index=0)), start(token[:10]), self.claude_delta(token[10:])]
        path = self.root/'scan.jsonl'; path.write_text('\n'.join(map(json.dumps, records)))
        output, _ = self.round_three_export(records + self.unrelated_records())
        self.assert_fragments_omitted(output, 3)
        self.assert_unrelated_retained(output)
        result = self.cli('scan', path)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)['rules'], {'github-token': 1})

    def test_round_three_explicit_start_implicit_delta_collision(self):
        token = 'ghp_' + os.urandom(18).hex()
        records = [dict(type='stream_event', session_id='fixture-session',
                        event=dict(type='content_block_start', index=0, message_id='explicit-message',
                                   content_block=dict(type='text', text=token[:10]))), self.claude_delta(token[10:])]
        path = self.root/'scan.jsonl'; path.write_text('\n'.join(map(json.dumps, records)))
        output, _ = self.round_three_export(records + self.unrelated_records())
        self.assert_fragments_omitted(output, 2)
        self.assert_unrelated_retained(output)
        result = self.cli('scan', path)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)['rules'], {'github-token': 1})

    def test_round_three_envelope_propagation(self):
        body = os.urandom(32).hex()
        records = [dict(type='result', session_id='fixture-session', text=part) for part in
                   ('-----BEGIN PRIVATE KEY-----', body, '-----END PRIVATE KEY-----')]
        output, entry = self.round_three_export(records + self.unrelated_records())
        self.assertNotIn(body, output)
        self.assertEqual(entry['rules'], {'private-key': 1})
        self.assert_unrelated_retained(output)

    def test_round_three_low_information_values_do_not_propagate(self):
        value = '0' * 8 + '1'
        records = [dict(text=value)] + [dict(text='0' * 8 + ' public record %d' % i) for i in range(20)]
        output, _ = self.round_three_export(records, {**ENV, 'GH_TOKEN': value})
        for record in records[1:]: self.assertIn(json.dumps(record), output)

    def test_round_three_ordinary_long_stream(self):
        prose = ('ordinary public response with many words. ' * 500)[:20485]
        records = [self.claude_delta(prose[i:i + 5]) for i in range(0, len(prose), 5)]
        fragments = len(records)
        started = time.perf_counter()
        output, entry = self.round_three_export(records + self.unrelated_records())
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 15)
        print('Ordinary 20,485-character stream export/rescan: %.3fs' % elapsed)
        self.assert_fragments_omitted(output, fragments)
        self.assert_unrelated_retained(output)
        self.assertEqual(entry['rules'], {})
        with patch.dict(os.environ, ENV, clear=True):
            self.assertEqual(r.scan_counts('\n'.join(map(json.dumps, records))), {})

    def test_round_three_independent_snapshot_budgets(self):
        # Each escaped snapshot is modest; 65 of them exhausted the old shared
        # decoding budget although no fragment or secret was present.
        records = [dict(type='item.updated', item=dict(type='command_execution',
                        aggregated_output=('public output\n' * 5000)[:65536])) for _ in range(65)]
        output, entry = self.round_three_export(records)
        self.assertEqual(output, '\n'.join(map(json.dumps, records)) + '\n')
        self.assertEqual(entry['rules'], {})

    def test_round_three_scan_provenance_and_reuse(self):
        token = 'ghp_' + os.urandom(18).hex()
        records = [self.claude_delta(token[:10]), self.claude_delta(token[10:]),
                   dict(type='stream_event', session_id='fixture-session', event=dict(type='content_block_stop', index=0)),
                   dict(type='stream_event', session_id='fixture-session', event=dict(type='content_block_start', index=0,
                        content_block=dict(type='text', text='unrelated'))),
                   dict(type='stream_event', session_id='fixture-session', event=dict(type='content_block_stop', index=0)),
                   dict(type='stream_event', session_id='fixture-session', event=dict(type='content_block_start', index=0,
                        content_block=dict(type='text', text=token[:10]))), self.claude_delta(token[10:])]
        text = '\n'.join(map(json.dumps, records)).replace(token[:10], ''.join('\\u%04x' % ord(c) for c in token[:10]))
        path = self.root/'stream.jsonl'; path.write_text(text)
        result = self.cli('scan', path)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)['rules'], {'github-token': 2})

    def test_round_three_codex_lifecycle_segments(self):
        token = 'ghp_' + os.urandom(18).hex()
        def response(part):
            return dict(type='response.output_text.delta', response_id='response', item_id='item', delta=part)
        def app(part):
            return dict(method='item/agentMessage/delta', params=dict(threadId='thread', turnId='turn', itemId='item', delta=part))
        cases = [(response, dict(type='response.output_text.done', response_id='response', item_id='item', text='')),
                 (response, dict(type='response.output_item.done', response_id='response', item=dict(id='item'))),
                 (response, dict(type='response.completed', response=dict(id='response'))),
                 (app, dict(method='item/completed', params=dict(threadId='thread', turnId='turn', item=dict(id='item')))),
                 (app, dict(method='turn/completed', params=dict(threadId='thread', turn=dict(id='turn'))))]
        for index, (delta, done) in enumerate(cases):
            with self.subTest(lifecycle=index):
                records = [delta('unrelated'), done, delta(token[:10]), delta(token[10:])]
                path = self.root/('stream-%d.jsonl' % index); path.write_text('\n'.join(map(json.dumps, records)))
                result = self.cli('scan', path)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(json.loads(result.stdout)['rules'], {'github-token': 1})

    def test_round_three_manifest_and_classification(self):
        value = 'probe-' + os.urandom(12).hex()
        records = [self.claude_delta(value, field) for field in ('text', 'thinking', 'signature')]
        partial = self.claude_delta(value, 'partial_json'); partial['event']['delta']['type'] = 'input_json_delta'
        records.append(partial)
        for kind in ('response.output_text.delta', 'response.reasoning_text.delta',
                     'response.reasoning_summary_text.delta', 'response.function_call_arguments.delta'):
            records.append(dict(type=kind, delta=value))  # No IDs needed to omit.
        for method in ('item/agentMessage/delta', 'item/reasoning/textDelta',
                       'item/reasoning/summaryTextDelta', 'item/commandExecution/outputDelta'):
            records.append(dict(method=method, params=dict(delta=value)))
        records += [dict(type='FUTURE.DELTA', fragment=value),
                    dict(type='future.delta', payload=dict(chunk=value)),
                    dict(type='stream_event', event=dict(type='content_block_delta', delta=dict(type='unknown', text=value)))]
        omitted = len(records)
        complete = [dict(type='assistant', text=value), dict(type='response.output_text.done', text=value),
                    dict(type='item.completed', item=dict(type='agent_message', text=value)),
                    dict(type='tool_result', output=dict(delta=value))]
        output, entry = self.round_three_export(records + complete)
        self.assertEqual(entry.get('fragment_payloads_omitted'), omitted,
                         'manifest must disclose every omitted fragment payload')
        self.assertEqual(output.count(value), len(complete))
        self.assertEqual(output.count('[stream fragment omitted]'), omitted + 2)
        for record in complete: self.assertIn(json.dumps(record), output)
        for line in output.splitlines(): json.loads(line)
        self.assertEqual(entry['rules'], {})

    def test_round_three_omission_negative_control(self):
        value = 'probe-' + os.urandom(12).hex()
        text = json.dumps(self.claude_delta(value))
        with patch.dict(os.environ, ENV, clear=True):
            self.assertNotIn(value, r.redact_stream(text)[0])
            # Disable only omission. The normal scanner cannot recognize this
            # harmless-looking partial, so the assertion must now fail.
            with patch.object(r, '_omit_fragments', return_value=[]):
                self.assertIn(value, r.redact_stream(text)[0])
                with self.assertRaises(AssertionError):
                    self.assertNotIn(value, r.redact_stream(text)[0])

    def test_round_three_scan_bound_continues_without_export_masking(self):
        token = 'ghp_' + os.urandom(18).hex()
        records = [self.claude_delta('public output'), self.claude_delta('more public output'), dict(text=token)]
        text = '\n'.join(map(json.dumps, records))
        for limits in (dict(MAX_STREAM_WORK=16), dict(MAX_STREAM_RECORDS=1)):
            with patch.dict(os.environ, ENV, clear=True), patch.multiple(r, **limits):
                self.assertEqual(r.scan_counts(text), {'stream-limit': 1, 'github-token': 1})
                output, counts = r.redact_stream(text)
                self.assertEqual(counts, {'github-token': 1})
                self.assert_fragments_omitted(output, 2)
                self.assertIn('[redacted:github-token]', output)

    def test_round_three_fragment_metadata_and_duplicate_payloads(self):
        token = 'ghp_' + os.urandom(18).hex()
        record = self.claude_delta(token[:7], 'text')
        record['audit'] = token
        text = json.dumps(record).replace(token, ''.join('\\u%04x' % ord(c) for c in token))
        duplicate = json.dumps(self.claude_delta('first')).replace('"thinking": "first"',
                    '"thinking": "first", "thinking": ' + json.dumps(token[7:14]))
        unknown = json.dumps(dict(type='future.delta', payload=dict(chunk=token[14:])))
        text += '\n' + duplicate + '\n' + unknown
        with patch.dict(os.environ, ENV, clear=True):
            output, counts = r.redact_stream(text)
        rows = output.splitlines()
        self.assertTrue(all(line.startswith('{') for line in rows), 'fragment JSON envelope was destroyed')
        parsed = [json.loads(line) for line in rows]
        self.assertEqual(parsed[0]['type'], 'stream_event')
        self.assertEqual(parsed[0]['[stream fragment omitted]'], '[stream fragment omitted]')
        self.assertEqual(parsed[0]['event']['delta'], '[stream fragment omitted]')
        self.assertEqual(rows[1].count('[stream fragment omitted]'), 1)
        self.assertEqual(parsed[2]['payload'], '[stream fragment omitted]')
        self.assertEqual(counts, {'github-token': 1})
        self.assertNotIn(token[7:14], output)
        self.assertNotIn(token[14:], output)

    def test_round_three_numeric_fragment_metadata(self):
        value = str(1000000000 + int.from_bytes(os.urandom(4), 'big'))
        record = self.claude_delta('probe-' + os.urandom(12).hex())
        record['audit'] = int(value)
        with patch.dict(os.environ, {**ENV, 'GH_TOKEN': value}, clear=True):
            output, counts = r.redact_stream(json.dumps(record))
        self.assertNotIn(value, output)
        try: parsed = json.loads(output)
        except ValueError: self.fail('fragment metadata redaction broke JSON')
        self.assertEqual(parsed['[stream fragment omitted]'], '[stream fragment omitted]')
        self.assertEqual(parsed['event']['delta'], '[stream fragment omitted]')
        self.assertEqual(counts, {'bureau-own-secret': 1})

    def test_round_three_ambiguous_delta_envelopes(self):
        value = 'probe-' + os.urandom(12).hex()
        duplicate = '{"type":"assistant","type":"future.delta","payload":' + json.dumps(value) + '}'
        array = json.dumps([dict(type='future.delta', chunk=value)])
        escaped = json.dumps(dict(type='future.delta', chunk=value)).replace('delta', r'\u0064elta')
        text = '\n'.join((duplicate, array, escaped))
        with patch.dict(os.environ, ENV, clear=True):
            output, counts = r.redact_stream(text)
        self.assertNotIn(value, output)
        self.assertEqual(output.count('[stream fragment omitted]'), 7)
        for line in output.splitlines(): json.loads(line)
        self.assertEqual(counts, {})

    def test_round_three_manifest_counts_each_file(self):
        run = self.root/'run'; run.mkdir()
        fragment = json.dumps(self.claude_delta(os.urandom(6).hex()))
        (run/'two.jsonl').write_text(fragment + '\n' + fragment)
        (run/'one.jsonl').write_text(fragment)
        (run/'complete.txt').write_text('public final message')
        with patch.dict(os.environ, ENV, clear=True): r.export_run(run, self.root/'copy')
        rows = (self.root/'copy/REDACTION.txt').read_text().splitlines()[3:]
        self.assertEqual({row['file']: row.get('fragment_payloads_omitted') for row in map(json.loads, rows)},
                         {'two.jsonl': 2, 'one.jsonl': 1, 'complete.txt': 0})

    def round_four_export(self, records, environment=None, escaped_delimiter=None):
        # Exercise the actual CLI and manifest, using independent directories
        # for each runtime-generated case. Never print the generated values.
        case = self.root / str(len(list(self.root.iterdir())))
        case.mkdir(); run = case/'run'; run.mkdir()
        original = run/'stdout.jsonl'
        text = '\n'.join(map(json.dumps, records)) + '\n'
        if escaped_delimiter:
            text = text.replace(escaped_delimiter, r'\u002d' + escaped_delimiter[1:])
        before = text.encode()
        original.write_bytes(before)
        destination = case/'copy'
        result = self.cli('export', run, destination, environ=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        output = (destination/'stdout.jsonl').read_text()
        manifest = (destination/'REDACTION.txt').read_text().splitlines()
        entry = json.loads(manifest[3])
        self.assertEqual(json.loads(manifest[1].split(': ', 1)[1]), entry['rules'])
        self.assertEqual(entry['sha256'], hashlib.sha256(before).hexdigest())
        self.assertEqual(original.read_bytes(), before)
        self.assertEqual(self.cli('scan', destination, environ=environment).returncode, 0)
        return output, entry

    def check_round_four_private_delimiter(self, edge):
        for encoded in (False, True):
            with self.subTest(encoded=encoded):
                body = [os.urandom(24).hex() for _ in range(3)]
                begin, end = '-----BEGIN PRIVATE KEY-----', '-----END PRIVATE KEY-----'
                records = [dict(type='result', text=part) for part in [begin, *body, end]]
                index = 0 if edge == 'BEGIN' else -1
                records[index] = self.claude_delta(begin if edge == 'BEGIN' else end)
                # Force decoded delimiter provenance as well as raw spans.
                part = (begin if edge == 'BEGIN' else end) if encoded else None
                output, entry = self.round_four_export(records + self.unrelated_records(), escaped_delimiter=part)
                self.assertTrue(all(part[i:i + 8] not in output for part in body
                                    for i in range(0, len(part), 8)),
                                'original private-key body survived fragment omission')
                self.assertEqual(entry['rules'], {'private-key': 1})
                self.assertEqual(entry['fragment_payloads_omitted'], 1)
                self.assert_unrelated_retained(output)

    def test_round_four_begin_in_fragment(self):
        self.check_round_four_private_delimiter('BEGIN')

    def test_round_four_end_in_fragment(self):
        self.check_round_four_private_delimiter('END')

    def check_round_four_payload(self, keys):
        token = 'ghp_' + os.urandom(18).hex()
        chunks = [token[i:i + 7] for i in range(0, len(token), 7)]
        for kind in ('unknown', 'claude', 'response', 'app'):
            with self.subTest(kind=kind):
                records = []
                for chunk in chunks:
                    payload = {chunk: dict(id=chunk)} if keys else dict(id=chunk)
                    if kind == 'unknown': record = dict(type='future.delta', payload=payload)
                    elif kind == 'claude':
                        record = self.claude_delta('')
                        record['event']['delta'] = payload
                    elif kind == 'response': record = dict(type='response.output_text.delta', delta=payload)
                    else: record = dict(method='item/agentMessage/delta', params=dict(delta=payload))
                    records.append(record)
                records.append(dict(type='assistant', text=token))
                output, entry = self.round_four_export(records)
                self.assertTrue(all(chunk not in output for chunk in chunks),
                                'payload values or object keys reconstruct the token')
                self.assertEqual(entry['fragment_payloads_omitted'], len(chunks))
                self.assertEqual(output.count('[stream fragment omitted]'), len(chunks) * (2 if kind == 'unknown' else 1))
                self.assertEqual(entry['rules'], {'github-token': 1})
                for line in output.splitlines(): json.loads(line)

    def test_round_four_payload_ids(self):
        self.check_round_four_payload(False)

    def test_round_four_payload_object_keys(self):
        self.check_round_four_payload(True)

    def test_round_four_payload_boundary_and_envelope_scan(self):
        token = 'ghp_' + os.urandom(18).hex()
        chunk = 'probe-' + os.urandom(12).hex()
        fields = {'type', 'method', 'id', 'session_id', 'parent_tool_use_id', 'message_id',
                  'item_id', 'response_id', 'threadId', 'turnId', 'itemId', 'index',
                  'content_index', 'summary_index', 'output_index', 'contentIndex', 'summaryIndex'}
        # Keep the public field list explicit so additions require a conscious
        # policy/test change. The same names INSIDE payload confer no exemption.
        envelope = {field: token for field in fields - {'type', 'method'}}
        payload = {field: [chunk, {chunk: dict(type='assistant', id=chunk)}] for field in fields}
        records = [dict(type='future.delta', method='future', payload=payload, **envelope),
                   dict(type='future.delta', extra=dict(id=chunk), other=[chunk],
                        numeric=123, boolean=True, empty=None),
                   dict(type='stream_event', event=dict(type='content_block_start', index=0,
                        content_block=dict(type='text', id=chunk, **{chunk: chunk})))]
        output, entry = self.round_four_export(records)
        self.assertNotIn(chunk, output)
        self.assertNotIn(token, output)
        self.assertEqual(entry['fragment_payloads_omitted'], 7)
        self.assertEqual(entry['rules'], {'github-token': len(envelope)})
        parsed = list(map(json.loads, output.splitlines()))
        for field in envelope:
            if field in r.FRAGMENT_IDS: self.assertRegex(parsed[0][field], r'^ref-[1-9][0-9]*$')
            else: self.assertEqual(parsed[0][field], '[stream fragment omitted]')
        self.assertEqual(parsed[0]['type'], '[stream fragment omitted]')
        self.assertEqual(parsed[0]['method'], '[stream fragment omitted]')
        self.assertEqual(parsed[0]['payload'], '[stream fragment omitted]')
        self.assertEqual(parsed[2]['event']['index'], 0)
        self.assertEqual(parsed[2]['event']['content_block'], '[stream fragment omitted]')
        self.assertEqual(r.FRAGMENT_ENVELOPE_FIELDS, fields)

    def check_round_five_chunks(self, fields):
        token = 'ghp_' + os.urandom(18).hex()
        chunks = [token[i:i + 7] for i in range(0, len(token), 7)]
        records = [dict(type='future.delta', payload='plain',
                        **{fields[i % len(fields)]: chunk}) for i, chunk in enumerate(chunks)]
        records += [{key: value for key, value in row.items() if key != 'payload'} for row in records]
        records.append(dict(type='assistant', text=token))
        output, entry = self.round_four_export(records)
        parsed = list(map(json.loads, output.splitlines()))
        for group in (parsed[:len(chunks)], parsed[len(chunks):-1]):
            recovered = ''.join(row[fields[i % len(fields)]] for i, row in enumerate(group))
            self.assertNotEqual(recovered, token, 'envelope chunks reconstruct the entire credential')
        self.assertTrue(all(chunk not in output for chunk in chunks), 'original envelope characters survive')
        self.assertEqual(entry['rules'], {'github-token': 1})

    def test_round_five_string_index_chunks(self):
        self.check_round_five_chunks(('index',))

    def test_round_five_content_summary_chunks(self):
        for fields in (('content_index',), ('summaryIndex',), ('content_index', 'summaryIndex')):
            with self.subTest(fields=fields): self.check_round_five_chunks(fields)

    def test_round_five_id_item_method_chunks(self):
        for fields in (('id',), ('item_id',), ('method',), ('id', 'item_id', 'method')):
            with self.subTest(fields=fields): self.check_round_five_chunks(fields)

    def test_round_five_integer_indices(self):
        fields = ('index', 'content_index', 'summary_index', 'output_index', 'contentIndex', 'summaryIndex')
        invalid = [True, False, -1, 1000001, 1.0, 0.5, str(int.from_bytes(os.urandom(4), 'big')), None, [], {}]
        values = [0, 1, 1000000, *invalid]
        records = [dict(type='response.output_text.delta', delta='plain', **dict.fromkeys(fields, value))
                   for value in values]
        output, _ = self.round_four_export(records)
        for value, row in zip(values, map(json.loads, output.splitlines())):
            for field in fields:
                if type(value) is int and 0 <= value <= 1000000:
                    self.assertIs(type(row[field]), int)
                    self.assertEqual(row[field], value)
                else: self.assertEqual(row[field], '[stream fragment omitted]')

    def test_round_five_opaque_references(self):
        first, second = (os.urandom(16).hex() for _ in range(2))
        fields = ('id', 'session_id', 'parent_tool_use_id', 'message_id', 'item_id',
                  'response_id', 'threadId', 'turnId', 'itemId')
        records = [dict(type='response.output_text.delta', delta='plain', **dict.fromkeys(fields, value))
                   for value in (first, first, second)]
        output, _ = self.round_four_export(records)
        rows = list(map(json.loads, output.splitlines()))
        for field in fields:
            self.assertRegex(rows[0][field], r'^ref-[1-9][0-9]*$')
            self.assertEqual(rows[0][field], rows[1][field])
            self.assertNotEqual(rows[0][field], rows[2][field])
            self.assertEqual(rows[0][field], rows[0]['item_id'])
        self.assertNotIn(first, output); self.assertNotIn(second, output)
        # Reference scope is the export run, including separate files. A new
        # export starts numbering again; no original-to-reference map is saved.
        run = self.root/'multi'; run.mkdir()
        for name, value in (('a', first), ('b', second), ('c', first)):
            (run/name).write_text(json.dumps(dict(type='response.output_text.delta', item_id=value, delta='plain')))
        destination = self.root/'multi-copy'
        self.assertEqual(self.cli('export', run, destination).returncode, 0)
        refs = [json.loads((destination/name).read_text())['item_id'] for name in ('a', 'b', 'c')]
        self.assertEqual(refs, ['ref-1', 'ref-2', 'ref-1'])
        for path in destination.iterdir():
            self.assertNotIn(first, path.read_text()); self.assertNotIn(second, path.read_text())

    def test_round_five_closed_envelope(self):
        value = os.urandom(16).hex()
        known = ('stream_event', 'content_block_start', 'content_block_delta',
                 'response.output_text.delta', 'response.reasoning_text.delta',
                 'response.reasoning_summary_text.delta', 'response.function_call_arguments.delta',
                 'item/agentMessage/delta', 'item/reasoning/textDelta',
                 'item/reasoning/summaryTextDelta', 'item/commandExecution/outputDelta')
        records = [dict(type=kind, method=kind, delta='plain') for kind in known]
        records += [dict(type='stream_event', session_id=value,
                         event=dict(type='content_block_delta', index=2, item_id=value)),
                    dict(method='item/agentMessage/delta', id=value,
                         params=dict(itemId=value, contentIndex=3, delta='plain')),
                    dict(type='response.output_text.delta', id=[value], method=value, delta='plain',
                         **{value: dict(id=value)})]
        output, _ = self.round_four_export(records)
        rows = list(map(json.loads, output.splitlines()))
        for row, kind in zip(rows, known):
            self.assertEqual(row['type'], kind); self.assertEqual(row['method'], kind)
        claude, app, unknown = rows[-3:]
        self.assertEqual(claude['event']['index'], 2)
        self.assertEqual(app['params']['contentIndex'], 3)
        self.assertEqual(claude['session_id'], claude['event']['item_id'])
        self.assertEqual(app['id'], app['params']['itemId'])
        self.assertEqual(app['id'], claude['session_id'])
        self.assertEqual(unknown['id'], '[stream fragment omitted]')
        self.assertEqual(unknown['method'], '[stream fragment omitted]')
        self.assertEqual(unknown['[stream fragment omitted]'], '[stream fragment omitted]')
        self.assertNotIn(value, output)

    def test_round_five_unknown_type(self):
        kind = 'future.' + os.urandom(12).hex() + '.delta'
        records = [dict(type=kind, payload='plain'),
                   dict(type='stream_event', event=dict(type=kind, delta='plain'))]
        output, _ = self.round_four_export(records)
        rows = list(map(json.loads, output.splitlines()))
        self.assertEqual(rows[0]['type'], '[stream fragment omitted]')
        self.assertEqual(rows[1]['event']['type'], '[stream fragment omitted]')
        self.assertNotIn(kind, output)

    def round_six_export(self, metadata, ending='\n', failure=None):
        case = self.root / str(len(list(self.root.iterdir())))
        case.mkdir(); run = case/'run'; run.mkdir()
        record = ('{"type":"response.output_text.delta","metadata":' + metadata
                  + ',"delta":"plain"}')
        safe = json.dumps(dict(type='result', text='public'))
        sources = {'a.jsonl': safe + ending, 'stdout.jsonl': ending.join((safe, record, safe)) + ending,
                   'z.jsonl': safe + ending}
        for name, text in sources.items(): (run/name).write_bytes(text.encode())
        destination = case/'copy'
        if failure is None:
            result = self.cli('export', run, destination)
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            with patch.dict(os.environ, ENV, clear=True):
                r.export_run(run, destination)
        # JSONL records end at LF; a bare CR is legal JSON whitespace within one.
        rows = {}
        for name, text in sources.items():
            output = (destination/name).read_bytes().decode()
            rows[name] = [json.loads(line) for line in io.StringIO(output, newline='\n')]
            self.assertEqual((run/name).read_bytes(), text.encode())
        self.assertEqual(rows['a.jsonl'], [json.loads(safe)])
        self.assertEqual(rows['z.jsonl'], [json.loads(safe)])
        marker = '[stream fragment omitted]'
        expected = marker if failure else dict(type='response.output_text.delta',
                                               delta=marker, **{marker: marker})
        self.assertEqual(rows['stdout.jsonl'], [json.loads(safe), expected, json.loads(safe)])
        entries = list(map(json.loads, (destination/'REDACTION.txt').read_text().splitlines()[3:]))
        self.assertEqual({entry['exported'] for entry in entries}, set(sources))
        for entry in entries:
            self.assertEqual(entry['sha256'], hashlib.sha256(sources[entry['file']].encode()).hexdigest())
        self.assertEqual(next(entry for entry in entries if entry['file'] == 'stdout.jsonl')
                         ['fragment_payloads_omitted'], 1)
        self.assertEqual(self.cli('scan', destination).returncode, 0)

    def test_round_six_whitespace_before_brace(self):
        self.round_six_export('{"note":"public" }')

    def test_round_six_whitespace_before_bracket(self):
        for metadata in ('[1 ]', '[{"note":"public" },1]'):
            with self.subTest(metadata=metadata): self.round_six_export(metadata)

    def test_round_six_empty_object(self):
        self.round_six_export('{ }')

    def test_round_six_empty_array(self):
        self.round_six_export('[ ]')

    def test_round_six_nested_arrays_of_objects(self):
        self.round_six_export('[[{"note":"public" },1 ],[{ },[ ] ] ]')

    def test_round_six_crlf_whitespace(self):
        self.round_six_export('[{"note":"public" \r},1 \r]', ending='\r\n')

    def test_round_six_tab_whitespace(self):
        self.round_six_export('[{"note":"public"\t},1\t]')

    def test_round_six_walker_failure_is_record_local(self):
        for walker in ('_fragment_tokens', '_fragment_envelopes'):
            with self.subTest(walker=walker):
                original = getattr(r, walker)
                def fail_tokens(*args, **kwargs):
                    # Exhaustion raises after payloads/scopes have been yielded.
                    yield from original(*args, **kwargs)
                    raise AttributeError('fixture walker failure')
                # The envelope walker is not a generator; raise after its real walk.
                def fail_envelopes(*args, **kwargs):
                    original(*args, **kwargs)
                    raise AttributeError('fixture walker failure')
                with patch.object(r, walker, side_effect=fail_tokens if walker == '_fragment_tokens'
                                  else fail_envelopes):
                    self.round_six_export('{"note":"public"}', failure=walker)

    def test_round_four_malformed_payload_keys(self):
        chunk = 'probe-' + os.urandom(12).hex()
        text = '{"type":"future.delta","payload":{' + json.dumps(chunk) + ': [null, true, 1]\r\n'
        with patch.dict(os.environ, ENV, clear=True):
            output, counts = r.redact_stream(text)
            self.assertNotIn(chunk, output)
            self.assertEqual(output, json.dumps('[stream fragment omitted]') + '\r\n')
            self.assertEqual(counts, {})
            self.assertEqual(len(r._omit_fragments(text)), 1)
            self.assertEqual(r.scan_counts(output), {})

    def test_round_four_private_lifecycle_subsumption(self):
        body = os.urandom(24).hex()
        records = [self.claude_delta('-----BEGIN PRIVATE KEY-----\n'),
                   dict(type='stream_event', session_id='fixture-session',
                        event=dict(type='content_block_stop', index=0)),
                   self.claude_delta(body + '\n-----END PRIVATE KEY-----')]
        # An exact caller credential inside a private block must still count.
        for own in (False, True):
            for copies in (1, 2):
                environment = {**ENV, **({'GH_TOKEN': body} if own else {})}
                expected = {'private-key': copies, **({'bureau-own-secret': copies} if own else {})}
                with self.subTest(own=own, copies=copies), patch.dict(os.environ, environment, clear=True):
                    text = '\n'.join(map(json.dumps, records * copies))
                    self.assertEqual(r.scan_counts(text), expected)
                    path = self.root/'split.jsonl'; path.write_text(text)
                    result = self.cli('scan', path, environ=environment)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertEqual(json.loads(result.stdout)['rules'], expected)
                    self.assertEqual('should be rotated' in result.stderr, own)
                    # An unrelated incomplete key must retain its header count.
                    extra = json.dumps(self.claude_delta('-----BEGIN PRIVATE KEY-----', index=1))
                    self.assertEqual(r.scan_counts(text + '\n' + extra), {**expected, 'private-key-header': 1})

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
            def skip_reasoning(body, references=None):
                if '"type": "reasoning"' in body:
                    return body, {}
                return scanner(body, references)
            with patch.object(r, 'scan_counts', return_value={}):
                with self.assertRaisesRegex(AssertionError, 'reasoning-only stream was reported clean'):
                    check_scan()
            with patch.object(r, 'redact_stream', side_effect=skip_reasoning):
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
        self.assertEqual((dest/'other.jsonl').read_text().count('[redacted:github-token]'), 3)
        self.assertEqual((dest/'other.jsonl').read_text().count('[stream fragment omitted]'), 1)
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
                # Isolate block detection from the shared header rule.
                with patch.object(r, '_private_spans', return_value=iter(())), \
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
        def missed_redaction(text, references=None):
            return (text, {'github-token': 1}) if text == TOKEN else scanner(text, references)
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
        times, scan_times = [], []
        with patch.dict(os.environ, ENV, clear=True):
            for size in (5 * 1024 * 1024 // 2, 5 * 1024 * 1024):
                text = line * (size // len(line))
                text += json.dumps(dict(text=' ' * (size - len(text) - len('{"text": ""}\n')))) + '\n'
                self.assertEqual(len(text), size)
                (output, counts), elapsed = self.minimum_time(lambda: r.redact_stream(text))
                times.append(elapsed)
                self.assertEqual((output, counts), (text, {}))
                scanned, scan_elapsed = self.minimum_time(lambda: r.scan_counts(text))
                self.assertEqual(scanned, {})
                scan_times.append(scan_elapsed)
        self.assertLess(scan_times[1], 15)
        self.assert_doubling(*scan_times)
        print('Reasoning scan timing: 2.5 MiB %.3fs; 5 MiB %.3fs' % tuple(scan_times))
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
