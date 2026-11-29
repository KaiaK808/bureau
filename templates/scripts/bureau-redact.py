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
from contextlib import redirect_stderr, redirect_stdout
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
import tempfile


sys.dont_write_bytecode = True
try:
    spec = importlib.util.spec_from_file_location('redact_secrets', Path(__file__).resolve().with_name('bureau-secrets.py'))
    secrets = importlib.util.module_from_spec(spec)
    # Helper initialization is outside the publication protocol. Even otherwise
    # valid-looking output makes the scanner unavailable, never a forged result.
    for stream in (sys.__stdout__, sys.__stderr__):
        if stream is not None:
            stream.flush()
    with tempfile.TemporaryFile() as captured:
        stdout_fd, stderr_fd = os.dup(1), os.dup(2)
        try:
            os.dup2(captured.fileno(), 1)
            os.dup2(captured.fileno(), 2)
            with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
                spec.loader.exec_module(secrets)
        finally:
            try:
                # Also drain writes through the original buffered streams before
                # restoring descriptors. Native writes share the capture file.
                for stream in (sys.__stdout__, sys.__stderr__):
                    if stream is not None:
                        stream.flush()
            finally:
                os.dup2(stdout_fd, 1)
                os.dup2(stderr_fd, 2)
                os.close(stdout_fd)
                os.close(stderr_fd)
        if output.getvalue() or errors.getvalue() or os.fstat(captured.fileno()).st_size:
            raise RuntimeError('Secret scanner failed.')
except BaseException:
    if __name__ == '__main__':
        print('Secret scanner failed.', file=sys.stderr)
        sys.exit(2)
    raise RuntimeError('Secret scanner failed.') from None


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
                    if target.id in values: raise RedactionError('Secret scanner credential policy unavailable.')
                    values[target.id] = ast.literal_eval(node.value)
    names = values['UNTRUSTED_REMOVE']
    groups = values['AGENT_KEEP_PREFIXES']
    valid = lambda value: isinstance(value, str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,255}', value)
    if (not isinstance(names, (tuple, list)) or not names or not all(valid(v) for v in names)
            or len(set(names)) != len(names) or not isinstance(groups, dict) or not groups
            or not all(valid(key) and isinstance(group, (tuple, list)) and group and all(valid(v) for v in group)
                       for key, group in groups.items())):
        raise RedactionError('Secret scanner credential policy unavailable.')
    prefixes = tuple(prefix for group in groups.values() for prefix in group)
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
PLACEHOLDER = re.compile(r'\[redacted(?:-line)?:[a-z-]+\]|\[stream fragment omitted\]')
REFERENCE = re.compile(r'(?:\$\w+|\$\{[^}]*\}|%[^%]+%|<[^>]*>|\[redacted(?:-line)?:[a-z-]+\]|\[stream fragment omitted\])\Z')
NOT_TEXT = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
VALUE_END = {quote: re.compile('[' + quote + r'\r\n]') for quote in ('"', "'")}
VALUE_END[''] = re.compile(r'''[\s,;"'{}<>]''')
JSON_MARK = re.compile(r'["\\\r\n]')
MAX_PASSES = 8
MAX_JSON_DEPTH = 4
MAX_JSON_WORK = 4 * 1024 * 1024
MAX_CONTEXT = 4096
# Scan-only assembly bounds; exports never consume assembled text. Both views
# (the lifetime and each lifecycle segment) inspect at most twice this input.
MAX_STREAM_WORK = 16 * 1024 * 1024
MAX_STREAM_RECORDS = 262144
STREAM_OMITTED = '[stream fragment omitted]'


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


# Byte bounds for the private transport, independent of the exact-match policy
# (6 through 4096 characters). Four UTF-8 bytes per character fit this value cap.
MAX_SNAPSHOT_VALUE = 16384
MAX_SNAPSHOT_BYTES = 1024 * 1024


def credential_names(candidates=()):
    names, prefixes = credential_policy()
    result = set(names)
    for name in candidates:
        if isinstance(name, str) and (name in names or name.startswith(prefixes)):
            # Never silently omit a credential the shell cannot snapshot safely.
            if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,255}', name):
                raise RedactionError('Secret scanner credential policy unavailable.')
            result.add(name)
    return sorted(result)


def private_environ(stream):
    """Accept only a complete, bounded snapshot; never merge process credentials."""
    try:
        data = stream.read(MAX_SNAPSHOT_BYTES + 1)
        if len(data) > MAX_SNAPSHOT_BYTES: raise ValueError
        fields = data.split(b'\0')
        if len(fields) < 3 or fields[0] != b'BUREAU_REDACT_V1' or fields[-2:] != [b'', b'']:
            raise ValueError
        fields = fields[1:-2]
        if len(fields) % 2: raise ValueError
        result = {}
        names, prefixes = credential_policy()
        for raw_name, raw_value in zip(fields[::2], fields[1::2]):
            name = raw_name.decode('ascii')
            if (not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,255}', name)
                    or not (name in names or name.startswith(prefixes))
                    or name in result or len(raw_value) > MAX_SNAPSHOT_VALUE): raise ValueError
            result[name] = raw_value.decode('utf-8')
        return result
    except Exception:
        raise RedactionError('Secret scanner failed.') from None


MAX_PUBLICATION_NOTICE_BYTES = 1024


def append_publication_notice(body, notice):
    if not notice: return body
    ending = body[len(body.rstrip('\n')):]
    return body.rstrip('\n') + '\n' + notice + ending


def publication(text, warn=True, environ=None):
    # Publishers must not discard controls after scanning and join token pieces.
    # HT and LF survive the shell, JSON and form transports unchanged. Refuse
    # all other C0 controls, DEL and C1 rather than guessing endpoint behavior.
    if any((ord(char) < 32 and char not in '\t\n') or 127 <= ord(char) <= 159 for char in text):
        raise RedactionError('Secret scanner failed.')
    body, counts = redact(text, environ)
    # Only scanner-produced counts and rule IDs enter this separate field.
    # Refuse rather than truncate a notice exceeding the fixed ASCII byte bound.
    notice = ''
    if counts:
        notice = 'Bureau redacted %d value(s) before publishing (rules: %s).' % (
            sum(count for _, count in counts), ', '.join(rule for rule, _ in counts))
        if len(notice.encode('ascii')) > MAX_PUBLICATION_NOTICE_BYTES:
            raise RedactionError('Secret scanner failed.')
    own = any(rule == 'bureau-own-secret' for rule, _ in counts)
    if own and warn:
        print('Bureau warning: bureau-own-secret detected; the secret should be rotated.', file=sys.stderr)
    return body, notice, own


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


def _replace_detected(text, hits, lines, omissions=(), envelopes=()):
    # Expand decoded/block hits to raw LF lines; retain all other detections
    # as precise replacement spans. Counts were collected before this union.
    offsets = [0] + [match.end() for match in re.finditer('\n', text)]
    replacements = [(a, b, p, rule, False) for a, b, p, rule in hits]
    for start, end, priority, rule in lines:
        first = bisect_right(offsets, start) - 1
        last = bisect_right(offsets, end - 1)
        replacements.append((offsets[first], offsets[last] if last < len(offsets) else len(text),
                             priority, rule, True))
    envelope_values = {(a, b): value for a, b, value in envelopes}
    omissions = sorted([*omissions, *((a, b) for a, b, _ in envelopes)])
    if omissions:
        # Valid fragment records keep their JSON envelope even when another
        # member has a decoded-only hit. Replace the contributing string token
        # interiors instead of the ordinary whole-line representation.
        protected, token_replacements, offset = [], [], 0
        ordered = _merge_spans(hits)
        hit_starts = [a for a, _, _, _ in ordered]
        omission_starts = [a for a, _ in omissions]
        for line in io.StringIO(text, newline='\n'):
            end = offset + len(line)
            index = bisect_right(omission_starts, end - 1) - 1
            if index >= 0 and omissions[index][1] > offset:
                protected.append((offset, end))
                strings = list(_json_tokens(line))
                candidates = [(a + 1, b - 1, value, False) for a, b, value in strings]
                # Exact inherited credentials can also occur as JSON numbers.
                # Quote a replacement for a non-string scalar to keep JSON valid.
                cursor = 0
                for a, b, _ in strings + [(len(line), len(line), '')]:
                    for scalar in re.finditer(r'-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null', line[cursor:a]):
                        candidates.append((cursor + scalar.start(), cursor + scalar.end(), None, None))
                    cursor = b
                for a, b, value, whole in candidates:
                    omitted = bisect_right(omission_starts, offset + b - 1) - 1
                    if omitted >= 0 and omissions[omitted][1] > offset + a: continue
                    index = bisect_right(hit_starts, offset + b - 1) - 1
                    if index >= 0 and ordered[index][1] > offset + a:
                        _, _, priority, rule = ordered[index]
                        token_replacements.append((offset + a, offset + b, priority, rule, whole))
            offset = end
        # Subtract protected lines from the normal raw/whole-line spans.
        starts = [a for a, _ in protected]
        clipped = []
        for a, b, priority, rule, whole in replacements:
            index = max(0, bisect_right(starts, a) - 1)
            while index < len(protected) and protected[index][0] < b:
                left, right = protected[index]
                if left > a: clipped.append((a, min(left, b), priority, rule, whole))
                a = max(a, right)
                if a >= b: break
                index += 1
            if a < b: clipped.append((a, b, priority, rule, whole))
        replacements = clipped + token_replacements
        # Both plans use ORIGINAL offsets. A block spanning an omitted BEGIN
        # or END therefore still covers every surviving byte of its body.
        # Whole payload subtrees win over detections inside them; those hits
        # already contributed their original rule counts.
        replacements.extend((a, b, -100, None, None) for a, b in omissions)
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
        marker = '[' + tag + ':' + rule + ']' if rule else STREAM_OMITTED
        if whole is None: marker = envelope_values.get((start, end), json.dumps(marker))
        output.extend((text[offset:start], marker + ending)); offset = end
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


def _inspect_json(text, exact, depth, budget):
    hits = _fixed_spans(text, exact)
    tokens = list(_json_tokens(text))
    private = [(*span, -1, 'private-key') for span in _private_spans(text, tokens)]
    hits.extend(private)
    lines = list(private)
    ordered = sorted(hits)
    hit_starts, hit_ends, furthest = [], [], 0
    for start, end, _, _ in ordered:
        hit_starts.append(start); furthest = max(furthest, end); hit_ends.append(furthest)
    record_end = -1
    for index, (start, end, value) in enumerate(tokens):
        # Independent JSONL records do not exhaust one another's decoding
        # budget. Nested tokens and siblings within a record still share it.
        if depth == 0 and start >= record_end:
            budget = [MAX_JSON_WORK]
            newline = text.find('\n', start)
            record_end = len(text) if newline < 0 else newline + 1
        decoded = []
        changed = value != text[start + 1:end - 1]
        nested = value.lstrip().startswith(('{', '[', '"'))
        if changed or nested:
            if depth >= MAX_JSON_DEPTH or len(value) > budget[0]:
                decoded = [(start, end, 1, 'json-limit')]
            else:
                budget[0] -= len(value)
                found, _ = _inspect_json(value, exact, depth + 1, budget)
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
    return _subsume_private_blocks(hits), lines


def _subsume_private_blocks(hits):
    # Apply this floor to combined views too: a lifecycle segment can expose
    # a header already contained in a complete block in the lifetime view.
    # Exact own credentials still count and warn inside private blocks.
    private = _merge_spans(hit for hit in hits if hit[3] == 'private-key')
    starts = [part[0] for part in private]
    visible = []
    for hit in hits:
        start, end, _, rule = hit
        block = bisect_right(starts, start) - 1
        if (rule not in ('private-key', 'bureau-own-secret') and block >= 0
                and end <= private[block][1]): continue
        visible.append(hit)
    return visible


def _distinct_hits(hits):
    # The same occurrence can be visible raw and through several JSON layers.
    # Raw provenance lets us union those spans per rule without collapsing
    # different rules or distinct occurrences within one outer token/line.
    grouped = {}
    for start, end, priority, rule in hits:
        if end > start: grouped.setdefault(rule, []).append((start, end, priority, rule))
    return [hit for spans in grouped.values() for hit in _merge_spans(spans)]


# The provider persists raw JSONL from Claude and Codex, including partial
# messages. Classify payloads independently of IDs and successful assembly.
RESPONSE_DELTAS = ('response.output_text.delta', 'response.reasoning_text.delta',
                   'response.reasoning_summary_text.delta', 'response.function_call_arguments.delta')
APP_DELTAS = ('item/agentMessage/delta', 'item/reasoning/textDelta',
              'item/reasoning/summaryTextDelta', 'item/commandExecution/outputDelta')
# Fixed event vocabulary from the adapter/stream fixtures in
# provider_adapter_test.py and redact_test.py. No prefix/suffix exemption.
FRAGMENT_EVENTS = frozenset((
    'stream_event', 'content_block_start', 'content_block_delta',
    *RESPONSE_DELTAS, *APP_DELTAS,
))
FRAGMENT_INDICES = frozenset({
    'index', 'content_index', 'summary_index', 'output_index', 'contentIndex', 'summaryIndex',
})
FRAGMENT_IDS = frozenset({
    'id', 'session_id', 'parent_tool_use_id', 'message_id', 'item_id',
    'response_id', 'threadId', 'turnId', 'itemId',
})
FRAGMENT_ENVELOPE_FIELDS = frozenset({
    'type', 'method', 'id', 'session_id', 'parent_tool_use_id', 'message_id',
    'item_id', 'response_id', 'threadId', 'turnId', 'itemId', 'index',
    'content_index', 'summary_index', 'output_index', 'contentIndex', 'summaryIndex',
})
JSON_SEPARATORS = re.compile(r'[\s,:]*')
JSON_SCALAR = re.compile(r'[^\s,\]}]+')


class _Pairs(list):
    """Keep duplicate object members and their lexical string-token order."""


def _fragment_tokens(line, scopes=None):
    """Yield whole payload subtrees in original lexical coordinates.

    Initial Claude block text is also partial stream content. Snapshots, done
    records and tool results have no delta shape and keep their normal scan.
    Parsing is only for classification. Walk lexical strings and container
    boundaries together to retain duplicates and whitespace without recursive
    traversal. Once payload is entered, no nested name or value is exempt.
    """
    try:
        event = json.loads(line, object_pairs_hook=_Pairs)
    except (ValueError, RecursionError):
        # A malformed delta-like record has no trustworthy envelope boundary.
        # Omit the record, including possible content in dynamic object keys.
        tokens = list(_json_tokens(line))
        if not any('delta' in value.lower() for _, _, value in tokens): return
        yield 0, len(line.rstrip('\r\n')), None
        return
    if not isinstance(event, (list, _Pairs)): return
    tokens = iter(_json_tokens(line))
    stack = [(event, 'normal')]
    cursor = 0
    while stack:
        value, mode = stack.pop()
        cursor = JSON_SEPARATORS.match(line, cursor).end()
        if mode == 'close':
            cursor += 1  # the closing object/array delimiter
            start, payload, envelope = value
            if envelope and scopes is not None: scopes.append(start)
            if payload: yield start, cursor, None
            continue
        start = cursor
        if isinstance(value, str):
            token = next(tokens)
            cursor = token[1]
            if mode == 'payload': yield token
        elif isinstance(value, _Pairs):
            cursor += 1
            if mode in ('payload', 'opaque'):
                stack.append(((start, mode == 'payload', False), 'close'))
                stack.extend(reversed([(child, 'opaque') for key, item in value for child in (key, item)]))
                continue
            headers = [item for key, item in value if key in ('type', 'method') and isinstance(item, str)]
            delta_header = any('delta' in item.lower() for item in headers)
            complete = (mode == 'complete' or (not delta_header and any(item in ('assistant', 'result', 'tool_result',
                        'item.updated', 'item.completed', 'response.completed') or
                        item.endswith(('.done', '/completed')) for item in headers)))
            claude = not complete and any(item in ('content_block_start', 'content_block_delta') for item in headers)
            response = not complete and any(item in RESPONSE_DELTAS for item in headers)
            app = not complete and any(item in APP_DELTAS for item in headers)
            unknown = (not (complete or claude or response or app) and
                       (any('delta' in item.lower() for item in headers) or
                        any('delta' in key.lower() for key, _ in value)))
            stack.append(((start, False, claude or response or app or unknown or mode == 'app'), 'close'))
            children = []
            for key, item in value:
                child_mode = 'complete' if complete else 'normal'
                if unknown and key not in FRAGMENT_ENVELOPE_FIELDS: child_mode = 'payload'
                if claude and key == 'delta': child_mode = 'payload'
                if claude and key == 'content_block': child_mode = 'payload'
                if response and key == 'delta': child_mode = 'payload'
                if app and key == 'params': child_mode = 'app'
                if mode == 'app' and key == 'delta': child_mode = 'payload'
                children.extend(((key, 'normal'), (item, child_mode)))
            stack.extend(reversed(children))
        elif isinstance(value, list):
            cursor += 1
            stack.append(((start, mode == 'payload', False), 'close'))
            child_mode = 'opaque' if mode == 'payload' else mode
            stack.extend((item, child_mode) for item in reversed(value))
        else:
            cursor = JSON_SCALAR.match(line, cursor).end()
            if mode == 'payload': yield start, cursor, None


def _fragment_envelopes(line, omissions, scopes, references):
    """Restrict every object containing a fragment using ORIGINAL coordinates.

    Keep duplicate members and lexical formatting. Only event/params containers
    may expose another envelope; payloads and unknown subtrees stay opaque.
    """
    try: event = json.loads(line, object_pairs_hook=_Pairs)
    except (ValueError, RecursionError): return []  # Whole-record omission.
    starts = [a for a, _ in omissions]
    scopes = sorted(scopes)
    def overlaps(a, b):
        index = bisect_right(starts, b - 1) - 1
        return index >= 0 and omissions[index][1] > a

    marker = json.dumps(STREAM_OMITTED)
    edits, cursor = [], 0
    tokens = iter(_json_tokens(line))
    stack = [('value', None, event, None)]
    while stack:
        action, key, value, parent = stack.pop()
        if action == 'member_close':
            start, token = key
            parent.append((token, value, start, cursor))
            continue
        if action == 'close':
            start, members = key
            cursor = JSON_SEPARATORS.match(line, cursor).end() + 1
            scope = bisect_right(scopes, cursor - 1) - 1
            if isinstance(value, _Pairs) and scope >= 0 and scopes[scope] >= start:
                headers = [item for token, item, a, b in members
                           if token[2] in ('type', 'method') and isinstance(item, str)]
                for token, item, a, b in members:
                    field = token[2]
                    child_scope = bisect_right(scopes, b - 1) - 1
                    # A wrapper may expose only a child envelope that this
                    # same pass sanitizes, even when its payload is absent.
                    if (isinstance(item, _Pairs) and child_scope >= 0 and scopes[child_scope] >= a
                            and ((field == 'event' and 'stream_event' in headers) or
                                 (field == 'params' and any(h in APP_DELTAS for h in headers)))):
                        continue
                    if overlaps(a, b):
                        replacement = marker
                    elif field in FRAGMENT_INDICES and type(item) is int and 0 <= item <= 1000000:
                        continue
                    elif field in ('type', 'method') and isinstance(item, str) and item in FRAGMENT_EVENTS:
                        continue
                    elif field in FRAGMENT_IDS and isinstance(item, str):
                        if item not in references: references[item] = 'ref-%d' % (len(references) + 1)
                        replacement = json.dumps(references[item])
                    else:
                        replacement = marker
                    edits.append((a, b, replacement))
                    if field not in FRAGMENT_ENVELOPE_FIELDS and field not in ('event', 'params', 'delta', 'content_block', 'payload', 'fragment', 'chunk'):
                        edits.append((token[0], token[1], marker))
            continue
        # Key tokens precede their values in the lexical token iterator.
        value_token = next(tokens) if key is not None else None
        cursor = JSON_SEPARATORS.match(line, cursor).end() if key is None else value_token[1]
        cursor = JSON_SEPARATORS.match(line, cursor).end()
        start = cursor
        if isinstance(value, (list, _Pairs)):
            members = []
            # Carry this member's key on its close frame, rather than relying
            # on the loop's current key after visiting nested values.
            if parent is not None:
                stack.append(('member_close', (start, value_token), value, parent))
            stack.append(('close', (start, members), value, None))
            cursor += 1
            if isinstance(value, _Pairs):
                stack.extend(('value', field, item, members) for field, item in reversed(value))
            else:
                stack.extend(('value', None, item, None) for item in reversed(value))
        elif isinstance(value, str):
            cursor = next(tokens)[1]
            if parent is not None: parent.append((value_token, value, start, cursor))
        else:
            cursor = JSON_SCALAR.match(line, cursor).end()
            if parent is not None: parent.append((value_token, value, start, cursor))
    # An omitted outer subtree supersedes edits to its nested members.
    result, end = [], -1
    for a, b, replacement in sorted(edits, key=lambda edit: (edit[0], -edit[1])):
        if a >= end:
            result.append((a, b, replacement)); end = b
    return result


def _omit_fragments(text, references=None, envelopes=None):
    """Plan omissions without destroying the original scan's source context."""
    spans, offset = [], 0
    for line in io.StringIO(text, newline='\n'):
        # Escaped JSON names must be decoded before classifying a record.
        if 'delta' in line.lower() or 'content_block_start' in line or '\\' in line:
            scopes = []
            try:
                local = [(start, end) for start, end, _ in _fragment_tokens(line, scopes)]
                edits = (_fragment_envelopes(line, local, scopes, references)
                         if scopes and envelopes is not None else [])
            except Exception:
                # No partial walker result is trustworthy. Omit this record,
                # including dynamic keys, without losing other records/files.
                local, edits = [(0, len(line.rstrip('\r\n')))], []
            spans.extend((offset + start, offset + end) for start, end in local)
            if envelopes is not None:
                envelopes.extend((offset + a, offset + b, value) for a, b, value in edits)
        offset += len(line)
    return spans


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


def _stream_spans(text, exact):
    """Scan-only lifetime and lifecycle views, with shared source provenance.

    Starts/stops create segment boundaries without discarding the lifetime.
    Both views are needed: anomalous early stops must not hide split secrets,
    while reused keys must not prepend unrelated text to a fresh credential.
    """
    blocks, messages, identities, epochs, coverage = {}, {}, {}, {}, {}
    lifecycle = {}
    work, records, limited = 0, 0, False
    counts = Counter()

    def add(key, event, container, field, line, offset, epoch=0, boundary=False):
        nonlocal work, limited
        value = container[field]
        work += len(value)
        if work > MAX_STREAM_WORK:
            limited = True
            return
        state = blocks.setdefault(key, dict(parts=[], fragments=[], size=0, cuts=[0], epoch=epoch))
        if boundary or state['epoch'] != epoch:
            state['cuts'].append(state['size'])
        state['epoch'] = epoch
        size = state['size']
        a, b, _ = _fragment_token(event, container, field, line)
        state['fragments'].append((size, size + len(value), offset + a, offset + b))
        state['parts'].append(value)
        state['size'] += len(value)

    def cut(key):
        if key in blocks: blocks[key]['cuts'].append(blocks[key]['size'])

    def unique(pairs):
        value = {}
        for key, item in pairs:
            if key in value: raise ValueError('duplicate event field')
            value[key] = item
        return value

    offset = 0
    for line in io.StringIO(text, newline='\n'):
        start = offset; offset += len(line)
        if limited: continue
        if not any(mark in line for mark in ('content_block_', 'message_', '.delta', '.done',
                                             '/delta', 'Delta', '.completed', '/completed', '\\')): continue
        try: event = json.loads(line, object_pairs_hook=unique)
        except (ValueError, RecursionError): continue
        if not isinstance(event, dict): continue
        inner = event.get('event') if event.get('type') == 'stream_event' else event
        if not isinstance(inner, dict): continue
        kind = inner.get('type')
        response_kind = kind.replace('.done', '.delta') if isinstance(kind, str) else None
        if not (kind in ('message_start', 'message_stop', 'content_block_start', 'content_block_delta',
                         'content_block_stop', 'response.completed', 'response.output_item.done') or
                response_kind in RESPONSE_DELTAS or event.get('method') in (*APP_DELTAS, 'item/completed', 'turn/completed')):
            continue
        records += 1
        if records > MAX_STREAM_RECORDS:
            limited = True; continue
        session = (event.get('session_id'), event.get('parent_tool_use_id'))
        if not all(value is None or isinstance(value, str) for value in session): continue
        if kind in ('message_start', 'message_stop'):
            epochs[session] = epochs.get(session, 0) + 1
            message = inner.get('message')
            if isinstance(message, dict) and isinstance(message.get('id'), str):
                messages[session] = message['id']
        elif kind in ('content_block_start', 'content_block_delta', 'content_block_stop'):
            index = inner.get('index')
            explicit = inner.get('message_id')
            if type(index) is not int or index < 0 or not (explicit is None or isinstance(explicit, str)): continue
            slot = (session, messages.get(session), index)
            if explicit is not None: identities[slot] = explicit
            message = explicit if explicit is not None else identities.get(slot, messages.get(session))
            key = ('claude', session, message, index)
            if kind == 'content_block_stop':
                cut(key); continue
            delta = inner.get('delta') if kind == 'content_block_delta' else inner.get('content_block')
            if not isinstance(delta, dict) or not isinstance(delta.get('type'), str): continue
            field = {'thinking_delta': 'thinking', 'text_delta': 'text', 'input_json_delta': 'partial_json',
                     'signature_delta': 'signature', 'thinking': 'thinking', 'text': 'text'}.get(delta['type'])
            if field and isinstance(delta.get(field), str):
                add(key, event, delta, field, line, start, epochs.get(session, 0), kind == 'content_block_start')
        elif kind in RESPONSE_DELTAS or (isinstance(kind, str) and kind.replace('.done', '.delta') in RESPONSE_DELTAS):
            item = inner.get('item_id')
            index = inner.get('content_index', inner.get('summary_index', inner.get('output_index', 0)))
            response = inner.get('response_id')
            if not (isinstance(item, str) and type(index) is int and index >= 0
                    and (response is None or isinstance(response, str))): continue
            key = ('codex-response', response, item, index, kind.replace('.done', '.delta'))
            if kind.endswith('.done'): cut(key)
            elif isinstance(inner.get('delta'), str):
                epoch = (lifecycle.get(('response', response), 0), lifecycle.get(('response-item', response, item), 0))
                add(key, event, inner, 'delta', line, start, epoch)
        elif event.get('method') in APP_DELTAS:
            params = event.get('params')
            if not isinstance(params, dict): continue
            ids = tuple(params.get(field) for field in ('threadId', 'turnId', 'itemId'))
            index = params.get('contentIndex', params.get('summaryIndex', 0))
            if (all(isinstance(value, str) for value in ids) and type(index) is int
                    and index >= 0 and isinstance(params.get('delta'), str)):
                epoch = (lifecycle.get(('app-turn', *ids[:2]), 0), lifecycle.get(('app-item', *ids), 0))
                add(('codex-app', *ids, index, event['method']), event, params, 'delta', line, start, epoch)
        elif kind == 'response.completed':
            response = inner.get('response')
            if isinstance(response, dict) and isinstance(response.get('id'), str):
                key = ('response', response['id'])
                lifecycle[key] = lifecycle.get(key, 0) + 1
        elif kind == 'response.output_item.done':
            item = inner.get('item')
            response = inner.get('response_id')
            if isinstance(item, dict) and isinstance(item.get('id'), str) and (response is None or isinstance(response, str)):
                key = ('response-item', response, item['id'])
                lifecycle[key] = lifecycle.get(key, 0) + 1
        elif event.get('method') in ('item/completed', 'turn/completed'):
            params = event.get('params')
            if not isinstance(params, dict): continue
            ids = [params.get(field) for field in ('threadId', 'turnId', 'itemId')]
            member = params.get('item' if event['method'] == 'item/completed' else 'turn')
            slot = 2 if event['method'] == 'item/completed' else 1
            if isinstance(member, dict): ids[slot] = member.get('id', ids[slot])
            ids = ids if slot == 2 else ids[:2]
            if all(isinstance(value, str) for value in ids):
                key = ('app-item' if slot == 2 else 'app-turn', *ids)
                lifecycle[key] = lifecycle.get(key, 0) + 1

    for state in blocks.values():
        assembled = ''.join(state['parts'])
        found, _ = _inspect_json(assembled, exact, 0, [MAX_JSON_WORK])
        cuts = state['cuts'] + [state['size']]
        # Segment slices partition the lifetime, so their total work is linear.
        if len(cuts) > 2:
            for a, b in zip(cuts, cuts[1:]):
                if a == b: continue
                hits, _ = _inspect_json(assembled[a:b], exact, 0, [MAX_JSON_WORK])
                found.extend((a + c, a + d, p, rule) for c, d, p, rule in hits)
        fragments = state['fragments']
        ends = [part[1] for part in fragments]
        contributed = {}
        for start, end, priority, rule in _distinct_hits(_subsume_private_blocks(found)):
            counts[rule] += 1
            first, last = bisect_right(ends, start), bisect_right(ends, end - 1)
            for index in range(first, last + 1):
                left, right, a, b = fragments[index]
                if right <= left: continue
                contributed.setdefault(index, []).append(
                    (max(start, left) - left, min(end, right) - left, priority, rule))
        for index, spans in contributed.items():
            a, b = fragments[index][2:4]
            for hit in _map_decoded_spans(text, a, b, spans):
                coverage.setdefault(hit[3], []).append(hit)
    if limited: counts['stream-limit'] += 1
    return counts, coverage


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


def scan_counts(text):
    """Count original occurrences; assembled text never enters an export."""
    exact = _exact_pattern(None)
    hits, _ = _inspect_json(text, exact, 0, [MAX_JSON_WORK])
    counts, coverage = _stream_spans(text, exact)
    counts.update(rule for _, _, _, rule in _distinct_hits(_without_stream_duplicates(hits, coverage)))
    return +counts


def redact_stream(text, references=None):
    """Scan originals, then apply omissions and detections in one source view.

    Export counts describe detections in individual original records. Only
    scan_counts assembles fragments; omissions have their own manifest count.
    """
    exact = _exact_pattern(None)
    hits, lines = _inspect_json(text, exact, 0, [MAX_JSON_WORK])
    counts = Counter(rule for _, _, _, rule in _distinct_hits(hits))
    envelopes = []
    omissions = _omit_fragments(text, {} if references is None else references, envelopes)
    output = _replace_detected(text, hits, lines, omissions=omissions, envelopes=envelopes)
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
        references = {}  # Export-local only; shared across files, never written.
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
                    redacted, counts = redact_stream(text, references)
                    omissions = len(_omit_fragments(text))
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
                entries.append(dict(file=label, exported=exported.as_posix(), sha256=digest, fragment_payloads_omitted=omissions,
                                    rules=dict(sorted(counts.items()))))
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
    commands.add_parser('publish', help='redact stdin before publication')
    shell = commands.add_parser('publish-shell', help=argparse.SUPPRESS)
    shell.add_argument('--secrets-fd', required=True, type=int)
    names = commands.add_parser('names', help=argparse.SUPPRESS)
    names.add_argument('--shell-names', action='store_true', help=argparse.SUPPRESS)
    try:
        args = parser.parse_args()
        if args.command == 'names':
            candidates = sys.stdin.buffer.read().decode('ascii').splitlines() if args.shell_names else os.environ
            output = '\n'.join(credential_names(candidates)) + '\n'
            sys.stdout.buffer.write(output.encode('ascii'))
            return 0
        if args.command in ('publish', 'publish-shell'):
            environ = None
            if args.command == 'publish-shell':
                with os.fdopen(args.secrets_fd, 'rb') as private:
                    environ = private_environ(private)
            body, notice, own = publication(sys.stdin.buffer.read().decode('utf-8'),
                                            warn=args.command == 'publish', environ=environ)
            output = (('own\n' if own else 'ok\n') + notice + '\n' + body
                      if args.command == 'publish-shell' else append_publication_notice(body, notice))
            # Encode everything before the first write, including on Python 3.9.
            sys.stdout.buffer.write(output.encode('utf-8'))
            return 0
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
                    counts = scan_counts(text)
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
