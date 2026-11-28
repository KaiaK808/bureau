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


def _secret_value(value):
    return (len(value) >= 8 and not REFERENCE.fullmatch(value) and re.search(r'[A-Za-z]', value)
            and re.search(r'[0-9_]|[^\w\s]', value))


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


def _spans(text, exact):
    spans = []
    if exact: spans.extend((*m.span(1), 0, 'bureau-own-secret') for m in exact.finditer(text))
    spans.extend((*span, 1, 'private-key') for span in _private_spans(text))
    for rule, match in secrets.rule_matches(text):
        group = 'value' if 'value' in match.groupdict() else 0
        spans.append((*match.span(group), 2, rule))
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
    return _merge_spans(visible)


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


def _replace_lines(text, spans):
    # Only LF delimits raw lines; Unicode separators and escaped newlines do not.
    lines = list(io.StringIO(text, newline='\n'))
    offsets, offset = [], 0
    for line in lines:
        offsets.append(offset); offset += len(line)
    ranges, counts = [], Counter()
    for start, end, priority, rule in sorted(spans):
        first, last = bisect_right(offsets, start) - 1, bisect_right(offsets, end - 1) - 1
        counts[rule] += 1
        if ranges and first <= ranges[-1][1]:
            previous = ranges[-1]
            chosen = (priority, rule) if priority < previous[2] else previous[2:]
            ranges[-1] = (previous[0], max(last, previous[1]), *chosen)
        else: ranges.append((first, last, priority, rule))
    output, offset = [], 0
    for first, last, _, rule in ranges:
        ending = '\r\n' if lines[last].endswith('\r\n') else '\n' if lines[last].endswith('\n') else ''
        output.extend(lines[offset:first])
        output.append('[redacted-line:' + rule + ']' + ending)
        offset = last + 1
    output.extend(lines[offset:])
    return ''.join(output), counts


def redact_stream(text):
    """Scan every raw byte and decoded JSON string, including reasoning items."""
    tokens = list(_json_tokens(text))
    private = _merge_spans([(*span, -1, 'private-key') for span in _private_spans(text, tokens)])
    starts = [span[0] for span in private]
    lines, decoded_own = list(private), 0
    for index, (start, end, value) in enumerate(tokens):
        block = bisect_right(starts, start) - 1
        covered = block >= 0 and end <= private[block][1]
        decoded = []
        if value != text[start + 1:end - 1]:
            _, decoded = redact(value)
            own_hits = dict(decoded).get('bureau-own-secret', 0)
            if own_hits:
                raw_hits = dict(redact(text[start:end])[1]).get('bureau-own-secret', 0)
                decoded_own += max(0, own_hits - raw_hits)
            for rule, count in decoded if not covered else ():
                lines.extend((start, end, 2 if rule == 'bureau-own-secret' else 1, rule) for _ in range(count))
        # Preserve key/value context, even for escaped keys or quotes in values.
        # Never build a dict: earlier duplicate members are still scanned.
        if index and not covered and not decoded and SECRET_NAME.search(tokens[index - 1][2]):
            previous = tokens[index - 1]
            if text[previous[1]:start].strip() == ':' and _secret_value(value):
                if previous[2] != text[previous[0] + 1:previous[1] - 1]:
                    lines.append((start, end, 20, 'secret-assignment'))
    own = decoded_own + dict(redact(text)[1]).get('bureau-own-secret', 0) if lines else 0
    # Keep distinct detections within a decoded token even though their raw
    # replacement is the same whole line. Private blocks subsume inner rules,
    # while exact own-credential detections must still produce a warning.
    text, counts = _replace_lines(text, lines)
    text, raw = redact(text)
    counts.update(dict(raw))
    if own: counts['bureau-own-secret'] = max(own, counts['bureau-own-secret'])
    return text, counts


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
        paths, used, sequence = {Path(): Path()}, {Path('REDACTION.txt')}, 0
        def export_path(relative):
            nonlocal sequence
            if relative in paths: return paths[relative]
            parent = export_path(relative.parent)
            name = redact_stream(relative.name)[0]
            target = parent / name
            if (not name or name in ('.', '..') or Path(name).name != name or target in used
                    or os.path.lexists(destination / target) or redact_stream(target.as_posix())[1]):
                while True:
                    sequence += 1
                    target = parent / str(sequence)
                    if redact_stream(target.as_posix())[1]: target = Path(str(sequence))
                    if target not in used and not os.path.lexists(destination / target) and not redact_stream(target.as_posix())[1]: break
            paths[relative] = target; used.add(target)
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
                redacted, counts = redact_stream(text)
                _, remaining = redact_stream(redacted)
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
                    print(json.dumps(dict(file=redact(str(file))[0], rules=dict(sorted(counts.items())))))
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
