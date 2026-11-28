#!/usr/bin/env python3
"""Scan published text for internal references and secrets, offline and without checkout."""
import argparse
from collections import defaultdict
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

sys.dont_write_bytecode = True
SOURCE = Path(__file__).resolve().parents[1]
PLACEHOLDERS = frozenset(('you', 'me', 'user', 'example', '<name>', '$user'))
HOME = re.compile(r'''(?<!\w)(?:/(?:Users|home)/(?P<unix><name>|[^/\s'"`<>()\[\]{},;:]+?)|[A-Z]:\\Users\\(?P<windows><name>|[^\\\s'"`<>()\[\]{},;:]+?))(?:[/\\][^\s'"`<>]*|(?=$|[\s'"`<>()\[\]{},;:]))''', re.I)
HOST = re.compile(r'(?<![\w.-])(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+(?:ts\.net|local|internal|lan|home\.arpa)(?![\w-]|\.[\w-])', re.I)
EMPHASIS = re.compile(r'(?<!\w)[_*]+|[_*]+(?!\w)')
ERROR = 'Pre-flight error: invalid usage, ref, Git/input failure, private terms location/format, or secret rules unavailable.'


def host_context(line, match):
    # Plain dotted identifiers are common code attributes. Generic private
    # suffixes need host evidence; tailnet and explicitly configured hosts do not.
    return (match.group().lower().endswith('.ts.net')
            or re.search(r'[-0-9]', match.group()) is not None
            or re.search(r'(?://|@|\bssh\s+)$', line[:match.start()], re.I) is not None
            or re.match(r':[0-9]+', line[match.end():]) is not None)


def load_secrets():
    spec = importlib.util.spec_from_file_location('release_secrets', SOURCE/'templates/scripts/bureau-secrets.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git_env():
    # A caller's discovery context must not redirect any source/object read.
    discovery = {'GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE',
                 'GIT_CEILING_DIRECTORIES', 'GIT_DISCOVERY_ACROSS_FILESYSTEM',
                 'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE',
                 'GIT_IMPLICIT_WORK_TREE', 'GIT_PREFIX', 'GIT_INTERNAL_SUPER_PREFIX'}
    env = {key: value for key, value in os.environ.items() if key not in discovery}
    env.update(GIT_NO_LAZY_FETCH='1', GIT_OPTIONAL_LOCKS='0', GIT_NO_REPLACE_OBJECTS='1')
    return env


def git(repo, *args, data=None):
    return subprocess.run(['git', '-C', str(repo), *args], input=data, capture_output=True,
                          check=True, timeout=60, env=git_env()).stdout


def bounded(value):
    return r'(?<!\w)' + re.escape(value) + r'(?!\w)'


def private_terms(filename, repo):
    terms = {kind: [] for kind in ('name', 'host', 'key', 'dir')}
    if filename is None:
        return terms
    try:
        path = Path(filename).resolve(strict=True)
    except Exception:
        raise ValueError('invalid private terms path') from None
    if any(path == root or root in path.parents for root in (repo, SOURCE)):
        raise ValueError('private terms must be outside repository trees')
    # Inspect markers ourselves: Git discovery errors never prove absence.
    # lstat also refuses dangling markers and propagates permission/I/O errors.
    for parent in path.parents:
        try:
            (parent/'.git').lstat()
        except FileNotFoundError:
            continue
        raise ValueError('private terms must be outside repository trees')
    for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        kind, separator, value = line.partition(':')
        value = value.strip()
        if not separator or kind not in terms or not value:
            raise ValueError(f'invalid private terms entry on line {number}')
        if kind == 'key' and not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', value):
            raise ValueError(f'invalid key prefix on line {number}')
        if kind == 'dir' and ('/' in value or '\\' in value):
            raise ValueError(f'directory must be one name on line {number}')
        terms[kind].append(value)
    return terms


class Matcher:
    def __init__(self, terms, secrets):
        self.secrets = secrets
        prefixes = ['EXP'] + terms['key']
        self.keys = re.compile(r'(?<!\w)(?:' + '|'.join(re.escape(p) for p in prefixes) + r')-[0-9]+(?!\w)', re.I)
        self.configured = [(rule, re.compile(bounded(value), re.I))
                           for kind, rule in (('name', 'personal-name'), ('host', 'private-hostname'))
                           for value in terms[kind]]
        self.directories = [re.compile(r'(?<![\w/~])~/' + re.escape(value) + r'''(?=$|[/\\\s'"`<>)\],;:])''', re.I)
                            for value in terms['dir']]

    def spans(self, line, comments_only=False):
        if comments_only and not line.lstrip().startswith('#'):
            return []
        # Replace emphasis with equal-length spaces, retaining source positions.
        text = EMPHASIS.sub(lambda m: ' ' * len(m.group()), line)
        found = [('ticket-key', m.start(), m.end()) for m in self.keys.finditer(text)]
        found.extend(('local-path', m.start(), m.end()) for m in HOME.finditer(text)
                     if (m['unix'] or m['windows']).casefold() not in PLACEHOLDERS)
        found.extend(('private-hostname', m.start(), m.end()) for m in HOST.finditer(text)
                     if host_context(text, m))
        found.extend((rule, m.start(), m.end()) for rule, pattern in self.configured for m in pattern.finditer(text))
        found.extend(('local-path', m.start(), m.end()) for pattern in self.directories for m in pattern.finditer(text))
        found.extend((rule, None, None) for rule in self.secrets.rule_ids(line))
        return list(dict.fromkeys(found))

    def matches(self, line, comments_only=False):
        return list(dict.fromkeys((rule, None if start is None else line[start:stop])
                                  for rule, start, stop in self.spans(line, comments_only)))


def working_files(repo):
    inventory = git(repo, 'ls-files', '--cached', '--others', '--exclude-standard', '-z')
    seen = set()
    # Directory descriptors pin each ancestor; O_NOFOLLOW closes the lstat/open race.
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    root_fd = os.open(repo, flags)
    try:
        for raw in sorted(set(inventory.split(b'\0')) - {b''}):
            parts = os.fsdecode(raw).split('/')
            if any(part in ('', '.', '..') for part in parts):
                raise ValueError('invalid Git path')
            directory = os.dup(root_fd)
            try:
                for index, part in enumerate(parts):
                    name = '/'.join(parts[:index+1])
                    try:
                        mode = os.stat(part, dir_fd=directory, follow_symlinks=False).st_mode
                    except FileNotFoundError:
                        break  # Tracked deletion.
                    if stat.S_ISLNK(mode):
                        if name not in seen:
                            seen.add(name)
                            yield [name], os.fsencode(os.readlink(part, dir_fd=directory))
                        break  # A replacement ancestor link is text, never a directory.
                    if index < len(parts)-1:
                        if not stat.S_ISDIR(mode):
                            break
                        child = os.open(part, flags, dir_fd=directory)
                        os.close(directory)
                        directory = child
                    elif stat.S_ISREG(mode):
                        fd = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
                        with os.fdopen(fd, 'rb') as stream:
                            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                                raise ValueError('working file changed type')
                            yield [name], stream.read()
            finally:
                os.close(directory)
    finally:
        os.close(root_fd)


def release_files(repo, ref):
    commit = git(repo, 'rev-parse', '--verify', '--end-of-options', ref+'^{commit}').strip().decode('ascii')
    inventory = git(repo, 'ls-tree', '-r', '-z', '--full-tree', commit)
    objects = defaultdict(list)
    for record in inventory.split(b'\0'):
        if not record:
            continue
        header, raw = record.split(b'\t', 1)
        mode, kind, oid = header.split()
        if kind == b'blob':
            if not re.fullmatch(rb'[0-9a-f]{40}|[0-9a-f]{64}', oid):
                raise ValueError('invalid Git object ID')
            objects[oid].append(os.fsdecode(raw))
    # Request one object at a time: neither pipe can fill while the other waits.
    # Each blob is read and scanned once; only its findings fan out to all paths.
    with subprocess.Popen(['git', '-C', str(repo), 'cat-file', '--batch'], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=git_env()) as process:
        try:
            for oid, names in objects.items():
                process.stdin.write(oid+b'\n')
                process.stdin.flush()
                header = process.stdout.readline(256)
                match = re.fullmatch(rb'([0-9a-f]+) blob ([0-9]+)\n', header)
                if not match or match[1] != oid:
                    raise ValueError('invalid Git object response')
                length = int(match[2])
                if length > sys.maxsize:
                    raise ValueError('invalid Git object size')
                data = process.stdout.read(length)
                if len(data) != length or process.stdout.read(1) != b'\n':
                    raise ValueError('incomplete Git object response')
                yield names, data
            process.stdin.close()
            if process.stdout.read(1):
                raise ValueError('unexpected Git object response')
            if process.wait(timeout=60):
                raise ValueError('Git object read failed')
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def scan_blob(data, matcher, secrets, values):
    found = []
    for number, line in enumerate(data.decode('utf-8', errors='replace').splitlines(), 1):
        secret_spans = []
        for _, match in secrets.rule_matches(line):
            values.add(match.groupdict().get('value', match.group()))
            secret_spans.append(match.span())
        for rule, start, stop in matcher.spans(line):
            value = masked = None if start is None else line[start:stop]
            if start is not None:
                # A short non-secret match can be wholly inside a longer secret.
                # Redact intersections before losing the source span/context.
                end, pieces = start, []
                for left, right in sorted(secret_spans):
                    left, right = max(start, left), min(stop, right)
                    if right > max(left, end):
                        pieces.extend((line[end:max(left, end)], secrets.MASK))
                        end = right
                pieces.append(line[end:stop])
                masked = ''.join(pieces)
            found.append((number, line.strip(), line.lstrip().startswith('#'), rule, value, masked))
    return found


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default includes the supplied arguments, possibly secrets.
        self.exit(2, ERROR+'\n')


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--repo', default='.', help='source repository (default: current directory)')
    parser.add_argument('--ref', help='commit or tag; omit to scan tracked and non-ignored working files')
    parser.add_argument('--private-terms', metavar='FILE', help='external UTF-8 file: name:, host:, key:, dir:')
    args = parser.parse_args(argv)
    try:
        root = git(Path(args.repo).resolve(), 'rev-parse', '--show-toplevel')
        if not root.endswith(b'\n'):
            raise ValueError('invalid Git root response')
        repo = Path(os.fsdecode(root[:-1])).resolve()
        terms = private_terms(args.private_terms, repo)
        secrets = load_secrets()
        matcher = Matcher(terms, secrets)
        exceptions = json.loads((SOURCE/'scripts/release-preflight-exceptions.json').read_text(encoding='utf-8'))
        files = release_files(repo, args.ref) if args.ref is not None else working_files(repo)
        binary = scanned = large = suppressed = 0
        findings, values = [], set()
        for names, data in files:
            for name in names:
                values.update(m.groupdict().get('value', m.group()) for _, m, _ in secrets.metadata_matches(name))
            if b'\0' in data[:8192]:
                binary += len(names)
                continue
            scanned += len(names)
            large += len(names) * (len(data) > 1024 * 1024)
            matches = scan_blob(data, matcher, secrets, values)
            for name in names:
                for number, line, comment, rule, value, masked in matches:
                    if name.startswith('tests/') and not comment:
                        continue
                    if any(row['path'] == name and row['rule'] == rule and row['line'] == line
                           and row['match'] == value for row in exceptions):
                        suppressed += 1
                        continue
                    findings.append((name, number, rule, masked))
        # Even later, suppressed and test-body secrets protect all earlier fields.
        # Preserve masked forms too, since span redaction may create one of these.
        values.update(secrets.mask_metadata(value) for value in tuple(values))
        output = []
        if args.private_terms is None:
            output.append('NOTE private terms were not configured; generic rules only.')
        for name, number, rule, value in findings:
            fields = (secrets.mask_metadata(str(field), values) for field in (name, number, rule))
            location, line_number, rule_id = fields
            suffix = '' if value is None else ': ' + secrets.mask_metadata(value, values)
            output.append(f'{location}:{line_number}: {rule_id}{suffix}')
        output.append(f'Pre-flight: {len(findings)} hits; {scanned} text files; {binary} binary files skipped; '
                      f'{large} files over 1 MiB scanned in full; {suppressed} exact exceptions.')
        # Mask every field, including static notes and counts, with the complete set.
        print(secrets.mask_metadata('\n'.join(output), values))
        return 1 if findings else 0
    except (OSError, UnicodeError, ValueError, RuntimeError, subprocess.SubprocessError, ImportError,
            AttributeError, SyntaxError, KeyError, TypeError):
        print(ERROR, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
