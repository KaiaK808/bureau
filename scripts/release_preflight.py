#!/usr/bin/env python3
"""Scan published text for internal references and secrets, offline and without checkout."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.dont_write_bytecode = True
SOURCE = Path(__file__).resolve().parents[1]
PLACEHOLDERS = frozenset(('you', 'me', 'user', 'example', '<name>', '$user'))
HOME = re.compile(r'(?<!\w)(?:/(?:Users|home)/(?P<unix>[^/\s]+?)/|[A-Z]:\\Users\\(?P<windows>[^\\\s]+?)\\)[^\s\'"`<>]*', re.I)
HOST = re.compile(r'(?<![\w.-])(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+(?:ts\.net|local|internal|lan|home\.arpa)(?![\w-]|\.[\w-])', re.I)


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


def git(repo, *args, data=None):
    # Do not lazily fetch missing objects in a partial clone.
    env = dict(os.environ, GIT_NO_LAZY_FETCH='1', GIT_OPTIONAL_LOCKS='0', GIT_NO_REPLACE_OBJECTS='1')
    return subprocess.run(['git', '-C', str(repo), *args], input=data, capture_output=True,
                          check=True, timeout=60, env=env).stdout


def bounded(value):
    return r'(?<!\w)' + re.escape(value) + r'(?!\w)'


def private_terms(filename, repo):
    terms = {kind: [] for kind in ('name', 'host', 'key', 'dir')}
    if filename is None:
        return terms
    path = Path(filename).resolve(strict=True)
    if any(path == root or root in path.parents for root in (repo, SOURCE)):
        raise ValueError('private terms must be outside repository trees')
    # Also refuse a file in another checkout, including a linked worktree.
    try:
        git(path.parent, 'rev-parse', '--show-toplevel')
    except subprocess.CalledProcessError:
        pass
    else:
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

    def matches(self, line, comments_only=False):
        # Test bodies deliberately contain synthetic secrets as well as private
        # references. Apply every rule only to full-line # comments there.
        if comments_only and not line.lstrip().startswith('#'):
            return []
        found = [('ticket-key', match.group()) for match in self.keys.finditer(line)]
        found.extend(('local-path', match.group()) for match in HOME.finditer(line)
                     if (match['unix'] or match['windows']).casefold() not in PLACEHOLDERS)
        found.extend(('private-hostname', match.group()) for match in HOST.finditer(line)
                     if host_context(line, match))
        found.extend((rule, match.group()) for rule, pattern in self.configured for match in pattern.finditer(line))
        found.extend(('local-path', match.group()) for pattern in self.directories for match in pattern.finditer(line))
        found.extend((rule, None) for rule in self.secrets.rule_ids(line))
        return list(dict.fromkeys(found))


def working_files(repo):
    inventory = git(repo, 'ls-files', '--cached', '--others', '--exclude-standard', '-z')
    for raw in sorted(set(inventory.split(b'\0')) - {b''}):
        name = os.fsdecode(raw)
        path = repo/name
        if path.is_symlink():
            yield name, os.fsencode(os.readlink(path))
        elif path.is_file():
            yield name, path.read_bytes()
        elif path.exists():
            continue  # Submodule directories have no text blob in the parent tree.
        # Tracked deletions are absent from the working tree.


def release_files(repo, ref):
    commit = git(repo, 'rev-parse', '--verify', '--end-of-options', ref+'^{commit}').strip().decode('ascii')
    inventory = git(repo, 'ls-tree', '-r', '-z', '--full-tree', commit)
    rows = []
    for record in inventory.split(b'\0'):
        if not record:
            continue
        header, raw = record.split(b'\t', 1)
        mode, kind, oid = header.split()
        name = os.fsdecode(raw)
        if kind == b'blob':
            rows.append((name, oid))
    # Batch object IDs, never paths or ref expressions, so newlines in paths are safe.
    output = git(repo, 'cat-file', '--batch', data=b''.join(oid+b'\n' for _, oid in rows))
    offset = 0
    for name, oid in rows:
        end = output.index(b'\n', offset)
        actual, kind, size = output[offset:end].split()
        if actual != oid or kind != b'blob':
            raise ValueError('invalid Git object response')
        start, length = end + 1, int(size)
        stop = start + length
        if output[stop:stop+1] != b'\n':
            raise ValueError('incomplete Git object response')
        yield name, output[start:stop]
        offset = stop + 1
    if offset != len(output):
        raise ValueError('unexpected Git object response')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', default='.', help='source repository (default: current directory)')
    parser.add_argument('--ref', help='commit or tag; omit to scan tracked and non-ignored working files')
    parser.add_argument('--private-terms', metavar='FILE', help='external UTF-8 file: name:, host:, key:, dir:')
    args = parser.parse_args(argv)
    try:
        repo = Path(git(Path(args.repo).resolve(), 'rev-parse', '--show-toplevel').decode().strip()).resolve()
        terms = private_terms(args.private_terms, repo)
        secrets = load_secrets()
        matcher = Matcher(terms, secrets)
        exceptions = json.loads((SOURCE/'scripts/release-preflight-exceptions.json').read_text(encoding='utf-8'))
        if args.private_terms is None:
            print('NOTE private terms were not configured; generic rules only.')
        files = release_files(repo, args.ref) if args.ref is not None else working_files(repo)
        hits = binary = scanned = large = suppressed = 0
        for name, data in files:
            if b'\0' in data[:8192]:
                binary += 1
                continue
            scanned += 1
            large += len(data) > 1024 * 1024
            for number, line in enumerate(data.decode('utf-8', errors='replace').splitlines(), 1):
                values = set()
                secrets.rule_ids(line, values=values)
                for rule, value in matcher.matches(line, name.startswith('tests/')):
                    if any(row['path'] == name and row['rule'] == rule and row['line'] == line.strip()
                           and row['match'] == value for row in exceptions):
                        suppressed += 1
                        continue
                    # Even a secret in a filename or overlapping a non-secret hit stays masked.
                    location = secrets.mask_metadata(name, values)
                    suffix = '' if value is None else ': ' + secrets.mask_metadata(value, values)
                    print(f'{location}:{number}: {rule}{suffix}')
                    hits += 1
        print(f'Pre-flight: {hits} hits; {scanned} text files; {binary} binary files skipped; '
              f'{large} files over 1 MiB scanned in full; {suppressed} exact exceptions.')
        return 1 if hits else 0
    except (OSError, UnicodeError, ValueError, subprocess.SubprocessError, ImportError, AttributeError,
            SyntaxError, KeyError, TypeError):
        # Git stderr and configuration errors can contain private values. Never echo them.
        print('Pre-flight error: invalid ref, Git/input failure, private terms location/format, or secret rules unavailable.', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
