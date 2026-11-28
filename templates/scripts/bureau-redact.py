#!/usr/bin/env python3
"""Secret scanning and explicit, local provider-log exports.

Bare long hex/base64 strings (commit IDs, digests and lockfile hashes), file
paths, and the word "token" without a value are deliberately not patterns.
Exact caller credentials of 6–4096 characters still match anywhere, including
inside those strings; longer environment values are skipped.
Credential names/prefixes come from bureau-provider.py's literal declarations;
reading them avoids importing the provider runtime or maintaining another list.
Raw provider logs and metadata evidence are never rewritten by this module.
"""
import argparse
import ast
from bisect import bisect_right
from collections import Counter
from functools import lru_cache
import hashlib
import io
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys


sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location('redact_secrets', Path(__file__).resolve().with_name('bureau-secrets.py'))
secrets = importlib.util.module_from_spec(spec)
spec.loader.exec_module(secrets)


class RedactionError(Exception):
    """Diagnostics must never contain input text, credentials or local paths."""


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        # Locate errors in this fixed grammar without formatting argparse's
        # message: even an unknown option or command may itself be a secret.
        arguments, position = sys.argv[1:], 1
        if arguments and arguments[0] in ('scan', 'export'):
            options, paths = True, 0
            for position, argument in enumerate(arguments[1:], 2):
                if options and argument == '--':
                    options = False; continue
                if options and argument.startswith('-') and argument != '-': break
                paths += 1
                if arguments[0] == 'export' and paths > 2: break
            else: position = len(arguments) + 1
        self.exit(2, 'usage: bureau-redact.py scan <path>... | export <run-dir> <dest-dir>\n'
                  'Secret scanner argument error at position %d.\n' % position)


@lru_cache(maxsize=1)
def credential_policy():
    wanted = {'UNTRUSTED_REMOVE', 'AGENT_KEEP_PREFIXES'}
    values = {}
    tree = ast.parse(Path(__file__).resolve().with_name('bureau-provider.py').read_text(encoding='utf-8'))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in wanted:
                    values[target.id] = ast.literal_eval(node.value)
    names = values['UNTRUSTED_REMOVE']
    prefixes = tuple(prefix for group in values['AGENT_KEEP_PREFIXES'].values() for prefix in group)
    if not names or not prefixes or not all(isinstance(v, str) and v for v in (*names, *prefixes)):
        raise RedactionError('Secret scanner credential policy unavailable.')
    return names, prefixes


PRIVATE_KEY = re.compile(r'-----(?P<edge>BEGIN|END) (?P<kind>(?:(?:RSA|EC|DSA|OPENSSH|ENCRYPTED) )?PRIVATE KEY|PGP PRIVATE KEY BLOCK)-----')
# Published-text extensions only. Shared vendor/assignment patterns and their
# thresholds belong to SECRET_RULES; changing them changes the review floor.
RULES = (
    ('gitlab-token', re.compile(r'\bglpat-[A-Za-z0-9_-]{20,}')),
    ('stripe-test-key', re.compile(r'\b[rs]k_test_[A-Za-z0-9]{16,}\b')),
    ('npm-token', re.compile(r'\bnpm_[A-Za-z0-9]{36,}\b')),
    ('huggingface-token', re.compile(r'\bhf_[A-Za-z0-9]{30,}\b')),
    ('linear-api-key', re.compile(r'\blin_api_[A-Za-z0-9]{20,}\b')),
    ('bearer-token', re.compile(r'\bauthorization[ \t]*:[ \t]*bearer[ \t]+(?P<value>[^\s\x22\x27<> ,;]+)', re.I)),
    # Only start at a scheme boundary; suffix retries make dotted input quadratic.
    ('url-password', re.compile(r'(?<![a-z0-9+.-])[a-z][a-z0-9+.-]*://[^\s/@:]*:(?P<value>[^@\s/]+)@', re.I)),
    # Look ahead so an unrelated assignment cannot consume a credential name.
    ('secret-assignment', re.compile(r'''(?=(?<![\w./-])["']?(?P<name>[A-Za-z_][A-Za-z0-9_.-]{0,127})["']?[ \t]*[:=][ \t]*(?P<value>))''')),
)
SECRET_NAME = re.compile(r'token|key|secret|password|passwd|pwd|credential|authorization|auth', re.I)
PLACEHOLDER = re.compile(r'\[redacted(?:-line)?:[a-z-]+\]')
REFERENCE = re.compile(r'(?:\$\w+|\$\{[^}]*\}|%[^%]+%|<[^>]*>|\[redacted(?:-line)?:[a-z-]+\])\Z')
NOT_TEXT = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
VALUE_END = {quote: re.compile('[' + quote + r'\r\n]') for quote in ('"', "'")}
VALUE_END[''] = re.compile(r'''[\s,;"'{}<>]''')
JSON_MARK = re.compile(r'["\\\r\n]')
MAX_PASSES = 8
MAX_JSON_DEPTH = 4
MAX_JSON_WORK = 4 * 1024 * 1024
MAX_CONTEXT = 4096
MAX_BLOCK = 64 * 1024
MAX_FRAGMENTS = 4096
MAX_ASSEMBLED_BYTES = 8 * 1024 * 1024
MAX_VALUE_WORK = 4 * 1024 * 1024
# Eight characters keep short partials useful while limiting accidental matches
# on high-entropy hex (1/16**8 per specified gram) and base62 (1/62**8) values.
SECRET_SUBSTRING = 8


def _secret_value(value):
    return (len(value) >= 8 and not REFERENCE.fullmatch(value) and re.search(r'[A-Za-z]', value)
            and re.search(r'[0-9_]|[^\w\s]', value))


def _quoted_end(text, start):
    """Return the whole quoted interior, respecting escapes; truncate at LF/CR."""
    quote, position = text[start], start + 1
    while position < len(text):
        char = text[position]
        if char in '\r\n': return position
        if char == quote: return position
        if char == '\\' and text[position + 1:position + 2] not in ('\r', '\n'):
            position += 1
        position += 1
    return len(text)


def _assignment_spans(text, pattern):
    # Cache the next delimiter, including a failed search, across overlapping
    # assignments. Placeholders never need a search for their closing delimiter.
    ends, covered = {}, 0
    for match in pattern.finditer(text):
        if not SECRET_NAME.search(match['name']): continue
        start = match.start('value')
        if text.startswith(('<', '${'), start): continue
        quote = text[start:start + 1]
        if quote not in ('"', "'"): quote = ''
        start += bool(quote)
        if start < covered: continue
        # Simple password/secret equals assignments use the public rule only.
        prefix = text[match.start():match.start('value')]
        if match['name'].lower() in ('password', 'secret') and '=' in prefix and not prefix.startswith(('"', "'")):
            continue
        if quote == '"':
            try:
                value, stop = json.decoder.scanstring(text, start, True)
            except ValueError:
                # Truncated JSON values are handled with decoded key context
                # below, rather than mistaking a string's closing quote for a
                # value opener (for example a delta containing "password: ").
                continue
            end = stop - 1
        else:
            end = ends.get(quote, -1)
            if end < start:
                closing = VALUE_END[quote].search(text, start)
                end = closing.start() if closing else len(text)
                ends[quote] = end
            if quote and text[end:end + 1] != quote: continue
            value = text[start:end]
        if end <= covered or not _secret_value(value): continue
        covered = end
        yield start, end


def _private_spans(text, tokens=()):
    # Match delimiters in raw text and decoded string tokens without parsing
    # event objects, losing duplicate members or imposing a nesting limit.
    markers = {(m.start(), m.end(), m['edge'], m['kind']) for m in PRIVATE_KEY.finditer(text)}
    for start, end, value in tokens:
        if value != text[start + 1:end - 1]:
            markers.update((start, end, m['edge'], m['kind']) for m in PRIVATE_KEY.finditer(value))
    begins = {}
    for start, end, edge, kind in sorted(markers):
        if edge == 'BEGIN': begins.setdefault(kind, start)
        elif kind in begins:
            yield begins.pop(kind), end


def _exact_pattern(environ):
    names, prefixes = credential_policy()
    environ = os.environ if environ is None else environ
    secrets = {value for name, value in environ.items()
               if (name in names or name.startswith(prefixes)) and 6 <= len(value) <= 4096}
    if secrets:
        return re.compile('(?=(' + '|'.join(re.escape(value) for value in sorted(secrets, key=lambda v: (-len(v), v))) + '))')
    return None


def _merge_spans(spans):
    merged = []
    for start, end, priority, rule in sorted(spans):
        if merged and start < merged[-1][1]:
            previous = merged[-1]
            chosen = (priority, rule) if priority < previous[2] else previous[2:]
            merged[-1] = (previous[0], max(end, previous[1]), *chosen)
        else:
            merged.append((start, end, priority, rule))
    return merged


def _spans(text, exact, merge=True):
    spans = []
    if exact: spans.extend((*m.span(1), 0, 'bureau-own-secret') for m in exact.finditer(text))
    spans.extend((*span, 1, 'private-key') for span in _private_spans(text))
    for rule, match in secrets.rule_matches(text):
        group = 'value' if 'value' in match.groupdict() else 0
        start, end = match.span(group)
        # Keep the shared rule's qualification/entropy floor. Only its removal
        # span grows: an escaped quote must not expose the rest of the value.
        if rule == 'generic-secret-assignment' and text[start - 1:start] in ('"', "'"):
            end = _quoted_end(text, start - 1)
        spans.append((start, end, 2, rule))
    for priority, (rule, pattern) in enumerate(RULES, 3):
        if rule == 'secret-assignment':
            spans.extend((*span, priority, rule) for span in _assignment_spans(text, pattern))
            continue
        for match in pattern.finditer(text):
            group = 'value' if 'value' in pattern.groupindex else 0
            spans.append((*match.span(group), priority, rule))
    # Union overlapping rules; exact own values have diagnostic priority.
    visible = []
    placeholders = iter(PLACEHOLDER.finditer(text))
    placeholder = next(placeholders, None)
    for start, end, priority, rule in sorted(spans):
        while placeholder and placeholder.end() <= start:
            placeholder = next(placeholders, None)
        if placeholder and placeholder.start() <= start and end <= placeholder.end(): continue
        visible.append((start, end, priority, rule))
    return _merge_spans(visible) if merge else visible


def redact(text, environ=None):
    """Return redacted text and sorted (stable rule ID, count) pairs, never matches."""
    try:
        exact, counts = _exact_pattern(environ), Counter()
        for _ in range(MAX_PASSES):
            spans = _spans(text, exact)
            if not spans: return text, sorted(counts.items())
            pieces, offset = [], 0
            for start, end, _, rule in spans:
                pieces.extend((text[offset:start], '[redacted:' + rule + ']'))
                counts[rule] += 1; offset = end
            pieces.append(text[offset:])
            text = ''.join(pieces)
        raise RedactionError('Secret scanner pass limit reached.')
    except Exception:
        raise RedactionError('Secret scanner failed.') from None


def _json_tokens(text):
    """Tokenize string boundaries once; the stdlib alone decodes escapes.

    LF/CR ends an invalid token. A backslash consumes the next character for
    boundary recognition only. No escape expansion or surrogate handling lives
    here; json.loads combines pairs and retains lone surrogates as strings.
    """
    start, escaped = None, -1
    for mark in JSON_MARK.finditer(text):
        position, char = mark.start(), mark[0]
        if char in ('\r', '\n'):
            start, escaped = None, -1
            continue
        if position == escaped:
            continue
        if start is None:
            if char == '"': start = position
        elif char == '\\':
            escaped = position + 1
        elif char == '"':
            try:
                value = json.loads(text[start:position + 1])
            except ValueError:
                pass  # Invalid strings still receive the complete raw scan.
            else:
                yield start, position + 1, value
            start = None


def _replace_detected(text, hits, lines):
    # Expand decoded/block hits to raw LF lines; retain all other detections
    # as precise replacement spans. Counts were collected before this union.
    offsets = [0] + [match.end() for match in re.finditer('\n', text)]
    replacements = [(a, b, p, rule, False) for a, b, p, rule in hits]
    for start, end, priority, rule in lines:
        first = bisect_right(offsets, start) - 1
        last = bisect_right(offsets, end - 1)
        replacements.append((offsets[first], offsets[last] if last < len(offsets) else len(text),
                             priority, rule, True))
    merged = []
    for start, end, priority, rule, whole in sorted(replacements):
        if merged and start < merged[-1][1]:
            a, b, p, name, line = merged[-1]
            if (whole and not line) or (whole == line and priority < p): p, name = priority, rule
            merged[-1] = (a, max(b, end), p, name, whole or line)
        else: merged.append((start, end, priority, rule, whole))
    output, offset = [], 0
    for start, end, _, rule, whole in merged:
        ending = ('\r\n' if text[max(start, end - 2):end] == '\r\n'
                  else '\n' if text[end - 1:end] == '\n' else '') if whole else ''
        tag = 'redacted-line' if whole else 'redacted'
        output.extend((text[offset:start], '[' + tag + ':' + rule + ']' + ending)); offset = end
    output.append(text[offset:])
    return ''.join(output)


def _project(segments, starts, start, end):
    def boundary(offset, right=False):
        left, finish, raw_left, raw_finish = segments[bisect_right(starts, offset) - 1]
        if finish - left == raw_finish - raw_left: return raw_left + offset - left + right
        return raw_finish if right else raw_left
    return boundary(start), boundary(end - 1, True)


def _fixed_spans(text, exact):
    """Retain source provenance even for matches revealed by a prior removal."""
    view, segments, found = text, [(0, len(text), 0, len(text))], []
    for _ in range(MAX_PASSES):
        hits = _spans(view, exact, merge=False)
        if not hits: return found
        starts = [part[0] for part in segments]
        found.extend((*_project(segments, starts, a, b), p, rule) for a, b, p, rule in hits)
        pieces, mapped, offset, length = [], [], 0, 0
        def copy(start, end):
            nonlocal length
            if start == end: return
            pieces.append(view[start:end])
            index = bisect_right(starts, start) - 1
            while index < len(segments) and segments[index][0] < end:
                left, right = max(start, segments[index][0]), min(end, segments[index][1])
                a, b = _project(segments, starts, left, right)
                mapped.append((length, length + right - left, a, b))
                length += right - left; index += 1
        for start, end, _, rule in _merge_spans(hits):
            copy(offset, start)
            replacement = '[redacted:' + rule + ']'
            pieces.append(replacement)
            a, b = _project(segments, starts, start, end)
            mapped.append((length, length + len(replacement), a, b))
            length += len(replacement); offset = end
        copy(offset, len(view))
        view, segments = ''.join(pieces), mapped
    raise RedactionError('Secret scanner pass limit reached.')


def _map_decoded_spans(text, start, end, spans):
    """Map decoded detections back to raw offsets; stdlib decodes every escape.

    Plain runs are affine. Each escaped codepoint maps to its complete source
    escape (both escapes for a surrogate pair). Build this map only on hits.
    """
    segments, decoded, position = [], 0, start + 1
    while position < end - 1:
        slash = text.find(chr(92), position, end - 1)
        stop = end - 1 if slash < 0 else slash
        if stop > position:
            segments.append((decoded, decoded + stop - position, position, stop))
            decoded += stop - position
        if slash < 0: break
        stop = slash + (6 if text[slash + 1:slash + 2] == 'u' else 2)
        # Asking the stdlib about two adjacent Unicode escapes combines pairs
        # without interpreting codepoint arithmetic here.
        if text[slash:slash + 2] == r'\u' and text[stop:stop + 2] == r'\u':
            pair = json.loads('"' + text[slash:stop + 6] + '"')
            if len(pair) == 1: stop += 6
        value = json.loads('"' + text[slash:stop] + '"')
        segments.append((decoded, decoded + len(value), slash, stop))
        decoded += len(value); position = stop
    starts = [part[0] for part in segments]
    return [(*_project(segments, starts, a, b), priority, rule) for a, b, priority, rule in spans]


def _value_after_key(text, end):
    # Bounded raw-whitespace context, including LF/CR. This also works for
    # ordinary keys: decoding is not a prerequisite for preserving context.
    context = re.match(r'\s*:\s*', text[end:end + MAX_CONTEXT])
    return end + context.end() if context else None


def _inspect_json(text, exact, depth, budget, values=None):
    hits = _fixed_spans(text, exact)
    tokens = list(_json_tokens(text))
    private = [(*span, -1, 'private-key') for span in _private_spans(text, tokens)]
    hits.extend(private)
    lines = list(private)
    ordered = sorted(hits)
    hit_starts, hit_ends, furthest = [], [], 0
    for start, end, _, _ in ordered:
        hit_starts.append(start); furthest = max(furthest, end); hit_ends.append(furthest)
    for index, (start, end, value) in enumerate(tokens):
        decoded = []
        changed = value != text[start + 1:end - 1]
        nested = value.lstrip().startswith(('{', '[', '"'))
        if changed or nested:
            if depth >= MAX_JSON_DEPTH or len(value) > budget[0]:
                decoded = [(start, end, 1, 'json-limit')]
            else:
                budget[0] -= len(value)
                found, _ = _inspect_json(value, exact, depth + 1, budget, values)
                decoded = _map_decoded_spans(text, start, end, found) if found else []
            if decoded:
                hits.extend(decoded)
                # Replace the OUTER token/line even for deeply nested matches.
                lines.extend((start, end, 2 if rule == 'bureau-own-secret' else 1, rule)
                             for _, _, priority, rule in decoded)
        if SECRET_NAME.search(value):
            value_start = _value_after_key(text, end)
            if value_start is not None and text[value_start:value_start + 1] == '"':
                value_end = _quoted_end(text, value_start)
                if (text[value_end:value_end + 1] != '"' and value_end > value_start + 1
                        and not REFERENCE.fullmatch(text[value_start + 1:value_end])):
                    hits.append((value_start + 1, value_end, 20, 'secret-assignment'))
        if index and SECRET_NAME.search(tokens[index - 1][2]):
            previous = tokens[index - 1]
            prior_hit = bisect_right(hit_starts, end - 1) - 1
            covered = decoded or (prior_hit >= 0 and hit_ends[prior_hit] > start)
            if (_value_after_key(text, previous[1]) == start and _secret_value(value)
                    and not covered):
                hits.append((start + 1, end - 1, 20, 'secret-assignment'))
    # Full private blocks subsume inner format/header matches, but exact own
    # credentials still count and warn. Every other rule retains its counts.
    private = _merge_spans(private)
    starts = [part[0] for part in private]
    visible = []
    for hit in hits:
        start, end, _, rule = hit
        block = bisect_right(starts, start) - 1
        if (rule not in ('private-key', 'bureau-own-secret') and block >= 0
                and end <= private[block][1]): continue
        visible.append(hit)
    if values is not None:
        for start, end, _, rule in visible:
            if rule != 'json-limit': values.add(text[start:end])
    return visible, lines


def _distinct_hits(hits):
    # The same occurrence can be visible raw and through several JSON layers.
    # Raw provenance lets us union those spans per rule without collapsing
    # different rules or distinct occurrences within one outer token/line.
    grouped = {}
    for start, end, priority, rule in hits:
        if end > start: grouped.setdefault(rule, []).append((start, end, priority, rule))
    return [hit for spans in grouped.values() for hit in _merge_spans(spans)]


class _DetectedValues:
    """Bound both retained values and construction work for the substring index."""
    def __init__(self):
        self.values, self.size = set(), 0

    def add(self, value):
        if not value or value in self.values: return
        self.size += len(value)
        if self.size > MAX_VALUE_WORK:
            raise RedactionError('Secret scanner detected-value limit reached.')
        self.values.add(value)

    def index(self):
        return {value[i:i + SECRET_SUBSTRING] for value in self.values
                for i in range(len(value) - SECRET_SUBSTRING + 1)}


def _shares_secret(value, index):
    return any(value[i:i + SECRET_SUBSTRING] in index
               for i in range(len(value) - SECRET_SUBSTRING + 1))


def _partial_lines(text, index, depth=0, budget=None):
    """Second pass: select whole tokens if any decoded layer shares a gram.

    Each gram lookup has constant bounded width, independent of secret count.
    """
    if not index: return []
    if budget is None: budget = [MAX_JSON_WORK]
    lines = []
    for start, end, value in _json_tokens(text):
        if _shares_secret(value, index):
            lines.append((start, end, 1, 'partial-secret'))
            continue
        if value != text[start + 1:end - 1] or value.lstrip().startswith(('{', '[', '"')):
            if depth >= MAX_JSON_DEPTH or len(value) > budget[0]:
                lines.append((start, end, 1, 'json-limit'))
            else:
                budget[0] -= len(value)
                if _partial_lines(value, index, depth + 1, budget):
                    lines.append((start, end, 1, 'partial-secret'))
    return lines


def _substring_replacements(text, hits, index):
    # A plain raw-visible match retains its established rule/JSON representation,
    # expanding to the WHOLE string interior. Decoded/partial-only matches erase
    # the whole line. Existing decoded/stream diagnostics have priority over this
    # additional removal, and substring matches never add occurrence counts.
    direct = _merge_spans(hits)
    tokens, lines, position = [], [], -1
    for start, end, _, rule in _partial_lines(text, index):
        while position + 1 < len(direct) and direct[position + 1][0] < end:
            position += 1
        if (rule == 'partial-secret' and position >= 0 and direct[position][1] > start
                and chr(92) not in text[start:end]):
            tokens.append((start + 1, end - 1, *direct[position][2:]))
        else:
            lines.append((start, end, 30, rule))
    return tokens, lines


def _fragment_token(event, container, field, line):
    """Locate the selected parsed string, preserving its exact raw provenance.

    Walk strings in JSON lexical order, including keys. Object parsing is used
    only for recognized, unique-member envelopes; the ordinary scan never loses
    duplicate members. Iterators avoid recursive walking of event objects.
    """
    def members(value):
        for key, item in value.items():
            yield None, None, key
            yield value, key, item
    stack = [iter(((None, None, event),))]
    tokens = iter(_json_tokens(line))
    while stack:
        try: owner, key, value = next(stack[-1])
        except StopIteration:
            stack.pop(); continue
        if isinstance(value, str):
            token = next(tokens)
            if owner is container and key == field: return token
        elif isinstance(value, dict): stack.append(iter(members(value)))
        elif isinstance(value, list): stack.append(iter((None, None, item) for item in value))
    raise RedactionError('Secret scanner fragment provenance unavailable.')


def _stream_spans(text, exact, budget, values):
    """Append every fragment for a key, independent of start/stop lifecycles.

    Only message-start IDs select Claude message identity. Closing a session
    does no work and never discards fragments or identity. Exec item snapshots
    and done records receive the ordinary scan and enter the same value index.
    """
    blocks, messages, lines, coverage, counts = {}, {}, [], {}, Counter()
    total_bytes = 0
    def add(key, event, container, field, line, offset):
        nonlocal total_bytes
        value = container[field]
        size_bytes = len(value.encode('utf-8', errors='surrogatepass'))
        total_bytes += size_bytes
        if total_bytes > MAX_ASSEMBLED_BYTES:
            raise RedactionError('Secret scanner assembled-file limit reached.')
        start, end = offset, offset + len(line)
        state = blocks.setdefault(key, dict(parts=[], fragments=[], size=0, bytes=0, closed=False))
        if state['closed']:
            lines.append((start, end, 1, 'stream-limit')); return
        size = state['size']
        token_start, token_end, _ = _fragment_token(event, container, field, line)
        state['fragments'].append((size, size + len(value), offset + token_start, offset + token_end, start, end))
        if state['bytes'] + size_bytes > MAX_BLOCK or len(state['fragments']) > MAX_FRAGMENTS:
            counts['stream-limit'] += 1
            lines.extend((a, b, 1, 'stream-limit') for _, _, _, _, a, b in state['fragments'])
            state.update(parts=[], fragments=[], size=0, bytes=0, closed=True)
        else:
            state['parts'].append(value)
            state['size'] += len(value); state['bytes'] += size_bytes
    def unique(pairs):
        value = {}
        for key, item in pairs:
            if key in value: raise ValueError('duplicate event field')
            value[key] = item
        return value
    offset = 0
    for line in io.StringIO(text, newline='\n'):
        start, end = offset, offset + len(line); offset = end
        if not any(mark in line for mark in ('content_block_', 'message_start',
                                             '.delta', '/delta', 'Delta')): continue
        try: event = json.loads(line, object_pairs_hook=unique)
        except (ValueError, RecursionError): continue
        if not isinstance(event, dict): continue
        inner = event.get('event') if event.get('type') == 'stream_event' else event
        if not isinstance(inner, dict): continue
        kind = inner.get('type')
        session = (event.get('session_id'), event.get('parent_tool_use_id'))
        if not all(value is None or isinstance(value, str) for value in session): continue
        if kind == 'message_start':
            message = inner.get('message')
            if isinstance(message, dict) and isinstance(message.get('id'), str):
                messages[session] = message['id']
        elif kind in ('content_block_start', 'content_block_delta'):
            index = inner.get('index')
            message = inner.get('message_id', messages.get(session))
            if type(index) is not int or index < 0 or not (message is None or isinstance(message, str)): continue
            key = ('claude', session, message, index)
            delta = inner.get('delta') if kind == 'content_block_delta' else inner.get('content_block')
            if not isinstance(delta, dict): continue
            if not isinstance(delta.get('type'), str): continue
            field = {'thinking_delta': 'thinking', 'text_delta': 'text', 'input_json_delta': 'partial_json',
                     'thinking': 'thinking', 'text': 'text'}.get(delta.get('type'))
            if field and isinstance(delta.get(field), str):
                add(key, event, delta, field, line, start)
        elif kind in ('response.output_text.delta', 'response.reasoning_text.delta',
                      'response.reasoning_summary_text.delta', 'response.function_call_arguments.delta'):
            item = inner.get('item_id')
            index = inner.get('content_index', inner.get('summary_index', inner.get('output_index', 0)))
            response = inner.get('response_id')
            if (isinstance(item, str) and type(index) is int and index >= 0
                    and (response is None or isinstance(response, str)) and isinstance(inner.get('delta'), str)):
                add(('codex-response', response, item, index, kind), event, inner, 'delta', line, start)
        elif event.get('method') in ('item/agentMessage/delta', 'item/reasoning/textDelta',
                                     'item/reasoning/summaryTextDelta', 'item/commandExecution/outputDelta'):
            params = event.get('params')
            if not isinstance(params, dict): continue
            ids = tuple(params.get(field) for field in ('threadId', 'turnId', 'itemId'))
            index = params.get('contentIndex', params.get('summaryIndex', 0))
            if (all(isinstance(value, str) for value in ids) and type(index) is int
                    and index >= 0 and isinstance(params.get('delta'), str)):
                add(('codex-app', *ids, index, event['method']), event, params, 'delta', line, start)
    for state in blocks.values():
        if state['closed']: continue
        found, _ = _inspect_json(''.join(state['parts']), exact, 0, budget, values)
        fragments = state['fragments']
        ends = [part[1] for part in fragments]
        contributed = {}
        for start, end, priority, rule in _distinct_hits(found):
            counts[rule] += 1
            first, last = bisect_right(ends, start), bisect_right(ends, end - 1)
            for index in range(first, last + 1):
                left, right, a, b, line_start, line_end = fragments[index]
                if right <= left: continue
                lines.append((line_start, line_end, priority, rule))
                contributed.setdefault(index, []).append(
                    (max(start, left) - left, min(end, right) - left, priority, rule))
        # Decode/map each contributing token once, even if it holds many hits.
        # Never project across intervening records or unrelated event members.
        for index, spans in contributed.items():
            a, b = fragments[index][2:4]
            for hit in _map_decoded_spans(text, a, b, spans):
                coverage.setdefault(hit[3], []).append(hit)
    return counts, lines, coverage


def _without_stream_duplicates(hits, coverage):
    # Same value occurrence, seen partially in an individual fragment and fully
    # in its stream: source overlap identifies it even through JSON escapes.
    # Sorting once + binary lookup avoids a hits-by-fragments cross product.
    indexed = {}
    for rule, spans in coverage.items():
        merged = _merge_spans(spans)
        indexed[rule] = ([a for a, _, _, _ in merged], [b for _, b, _, _ in merged])
    for hit in hits:
        start, end, _, rule = hit
        rules = (rule, 'private-key') if rule != 'bureau-own-secret' else (rule,)
        for name in rules:
            if name not in indexed: continue
            starts, ends = indexed[name]
            position = bisect_right(starts, end - 1) - 1
            if position >= 0 and ends[position] > start: break
        else: yield hit


def redact_stream(text):
    """Two passes per file: collect values/occurrences, then erase all views."""
    exact, values = _exact_pattern(None), _DetectedValues()
    budget = [MAX_JSON_WORK]
    hits, lines = _inspect_json(text, exact, 0, budget, values)
    counts, stream_lines, coverage = _stream_spans(text, exact, budget, values)
    lines.extend(stream_lines)
    counts.update(rule for _, _, _, rule in _distinct_hits(_without_stream_duplicates(hits, coverage)))
    token_hits, partial_lines = _substring_replacements(text, hits, values.index())
    hits.extend(token_hits); lines.extend(partial_lines)
    output = _replace_detected(text, hits, lines)
    output, _ = redact(output)
    return output, +counts


def _open_directory(path):
    descriptor = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor); descriptor = child
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def _export_files(directory, relative=Path()):
    for name in sorted(os.listdir(directory)):
        path = relative / name
        descriptor = None
        try:
            info = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if stat.S_ISDIR(info.st_mode):
                descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
                yield from _export_files(descriptor, path)
                continue
            if stat.S_ISREG(info.st_mode):
                descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
                if stat.S_ISREG(os.fstat(descriptor).st_mode):
                    with os.fdopen(descriptor, 'rb') as source:
                        descriptor = None
                        yield path, source.read()
                    continue
        except OSError:
            pass
        finally:
            if descriptor is not None: os.close(descriptor)
        yield path, None


def _files(directory):
    def failed(_): raise RedactionError('Cannot enumerate run files.')
    for base, dirs, files in os.walk(directory, followlinks=False, onerror=failed):
        for name in sorted(dirs + files):
            path = Path(base) / name
            if path.is_symlink() or name in files: yield path
        dirs[:] = sorted(name for name in dirs if not (Path(base) / name).is_symlink())


def _text(data):
    try: text = data.decode('utf-8')
    except UnicodeError: return None
    return None if NOT_TEXT.search(text) else text


def _git_root(path):
    while not path.exists(): path = path.parent
    result = subprocess.run(['git', '-C', str(path), 'rev-parse', '--show-toplevel'],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=10)
    if result.returncode == 0: return Path(result.stdout.strip()).resolve()
    if result.returncode != 128 or any(os.path.lexists(parent / '.git') for parent in (path, *path.parents)):
        raise RedactionError('Cannot check export destination.')
    return None


def _write_export(directory, relative, content):
    """Create all outputs relative to held directories; never follow a link."""
    parent = os.dup(directory)
    try:
        for part in relative.parts[:-1]:
            try:
                os.mkdir(part, 0o700, dir_fd=parent)
            except FileExistsError:
                pass
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            os.close(parent)
            parent = child
        descriptor = os.open(relative.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=parent)
        with os.fdopen(descriptor, 'wb') as output:
            output.write(content.encode('utf-8'))
    finally:
        os.close(parent)


def _clear_export(directory):
    """Remove partial output through descriptors, including swapped symlinks."""
    for name in os.listdir(directory):
        info = os.stat(name, dir_fd=directory, follow_symlinks=False)
        if stat.S_ISDIR(info.st_mode):
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            try:
                _clear_export(child)
            finally:
                os.close(child)
            os.rmdir(name, dir_fd=directory)
        else:
            os.unlink(name, dir_fd=directory)


def export_run(source, destination):
    source = Path(os.path.abspath(source))
    if os.path.lexists(destination): raise RedactionError('Export destination already exists.')
    destination = destination.resolve()
    if source == destination or source in destination.parents:
        raise RedactionError('Export destination must be outside the original run.')
    for root in (_git_root(source), _git_root(Path.cwd()), _git_root(destination.parent)):
        if root and (root == destination or root in destination.parents):
            raise RedactionError('Export destination must be outside repository worktrees.')
    parent = _open_directory(destination.parent)
    output_directory = None
    try:
        os.mkdir(destination.name, 0o700, dir_fd=parent)
        output_directory = os.open(destination.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    except BaseException:
        os.close(parent)
        raise
    try:
        total, entries, unsafe = Counter(), [], False
        # Reserve before allocating any source name, including on filesystems
        # with case-insensitive lookup. The exclusive final write still guards
        # against a concurrent filesystem-equivalent name or symlink.
        paths, used, sequence = {Path(): Path()}, {'redaction.txt'}, 0
        def export_path(relative):
            nonlocal sequence
            if relative in paths: return paths[relative]
            parent = export_path(relative.parent)
            name = redact_stream(relative.name)[0]
            target = parent / name
            if (not name or name in ('.', '..') or Path(name).name != name or target.as_posix().casefold() in used
                    or os.path.lexists(destination / target) or redact_stream(target.as_posix())[1]):
                while True:
                    sequence += 1
                    target = parent / str(sequence)
                    if redact_stream(target.as_posix())[1]: target = Path(str(sequence))
                    if target.as_posix().casefold() not in used and not os.path.lexists(destination / target) and not redact_stream(target.as_posix())[1]: break
            paths[relative] = target; used.add(target.as_posix().casefold())
            return target
        directory = _open_directory(source)
        files = _export_files(directory)
        try:
            for relative, data in files:
                label = redact_stream(relative.as_posix())[0]
                if data is None:
                    entries.append(dict(file=label, omitted='not a regular readable file')); continue
                digest = hashlib.sha256(data).hexdigest()
                text = _text(data)
                if text is None or relative.parts[0] == 'REDACTION.txt':
                    entries.append(dict(file=label, sha256=digest, omitted='not proven UTF-8 text or reserved manifest name')); continue
                try:
                    redacted, counts = redact_stream(text)
                    _, remaining = redact_stream(redacted)
                except RedactionError:
                    entries.append(dict(file=label, sha256=digest, omitted='left out: scanner limit or failure'))
                    unsafe = True; continue
                if remaining:
                    entries.append(dict(file=label, sha256=digest, omitted='left out: could not be redacted safely',
                                        rules=dict(sorted(remaining.items()))))
                    unsafe = True; continue
                exported = export_path(relative)
                _write_export(output_directory, exported, redacted)
                total.update(counts)
                entries.append(dict(file=label, exported=exported.as_posix(), sha256=digest, rules=dict(sorted(counts.items()))))
        finally:
            files.close(); os.close(directory)
        report = ('Bureau secret redaction ran on this copy. Originals were not changed.\n'
                  'Counts per rule: ' + json.dumps(dict(sorted(total.items()))) + '\n'
                  'Original SHA-256 digests and omissions (no symlinks followed):\n'
                  + ''.join(json.dumps(entry, ensure_ascii=True) + '\n' for entry in entries))
        if redact_stream(report)[1]: raise RedactionError('Export manifest could not be redacted safely.')
        _write_export(output_directory, Path('REDACTION.txt'), report)
    except BaseException:
        _clear_export(output_directory)
        os.rmdir(destination.name, dir_fd=parent)
        raise
    finally:
        os.close(output_directory)
        os.close(parent)
    if unsafe: raise RedactionError('Some files could not be redacted safely; see REDACTION.txt.')
    return total


def main():
    parser = _ArgumentParser(prog='bureau-redact.py', description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    scan = commands.add_parser('scan', help='report counts only; never modify originals')
    scan.add_argument('paths', nargs='+', type=Path)
    export = commands.add_parser('export', help='write a separate redacted copy of one run')
    export.add_argument('run_dir', type=Path); export.add_argument('dest_dir', type=Path)
    try:
        args = parser.parse_args()
        if args.command == 'export':
            counts = export_run(args.run_dir, args.dest_dir)
            if counts.get('bureau-own-secret'):
                print('Bureau warning: bureau-own-secret detected; the secret should be rotated.', file=sys.stderr)
            return 0
        hits, errors, own = False, False, False
        for path in args.paths:
            files = _files(path) if path.is_dir() and not path.is_symlink() else (path,)
            for file in files:
                try:
                    if file.is_symlink() or not file.is_file(): raise RedactionError('not a regular file')
                    text = _text(file.read_bytes())
                    if text is None: raise RedactionError('not proven text')
                    _, counts = redact_stream(text)
                    print(json.dumps(dict(file=redact_stream(str(file))[0], rules=dict(sorted(counts.items())))))
                    hits = hits or bool(counts); own = own or bool(counts.get('bureau-own-secret'))
                except (OSError, RedactionError):
                    print('Secret scan could not read a regular text file.', file=sys.stderr); errors = True
        if own: print('Bureau warning: bureau-own-secret detected; the secret should be rotated.', file=sys.stderr)
        return 2 if errors else 1 if hits else 0
    except RedactionError as error:
        print(str(error), file=sys.stderr)
        return 2
    except Exception:
        print('Secret scanner failed.', file=sys.stderr)
        return 2


if __name__ == '__main__': sys.exit(main())
