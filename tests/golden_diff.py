"""Check both sides of each golden edit against offline captures with the same harness."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import difflib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile

import update_goldens as goldens


STAGE = 'bureau-stage.md'


def git(root, *args):
    # Text mode would silently normalize CRLF in committed snapshots.
    return subprocess.check_output(['git', *args], cwd=root, timeout=15).decode('utf-8')


def comparison_base(root):
    branch = git(root, 'branch', '--show-current').strip()
    if not branch:
        branch = os.environ.get('GITHUB_REF', '').removeprefix('refs/heads/')
    release = branch.startswith(('release/', 'refs/tags/v')) or branch == 'release'
    if not branch:
        release = bool(git(root, 'tag', '--points-at', 'HEAD', '--list', 'v*'))
    if branch == 'main' or release:
        return 'HEAD^'
    result = subprocess.run(['git', 'merge-base', 'HEAD', 'origin/main'], cwd=root,
                            text=True, capture_output=True, timeout=15)
    if result.returncode:
        print('No merge base with origin/main. Falling back to HEAD^.', file=sys.stderr)
        return 'HEAD^'
    base = result.stdout.strip()
    if not branch and base == git(root, 'rev-parse', 'HEAD').strip():
        return 'HEAD^'
    return base


def comparison_range(root):
    event = os.environ.get('GITHUB_EVENT_NAME')
    if event == 'pull_request':
        target = 'origin/' + os.environ['GITHUB_BASE_REF']
        return git(root, 'merge-base', 'HEAD', target).strip(), 'HEAD'
    if event == 'push':
        before, after = os.environ['BUREAU_GOLDEN_BEFORE'], os.environ['BUREAU_GOLDEN_AFTER']
        if not all(re.fullmatch(r'[0-9a-f]{40}', sha) for sha in (before, after)):
            raise ValueError('missing or invalid push range')
        if before == '0' * 40:
            target = 'origin/' + os.environ['BUREAU_GOLDEN_DEFAULT_BRANCH']
            before = git(root, 'merge-base', after, target).strip()
        return before, after
    return comparison_base(root), None


def contents(root, revision, path):
    if revision:
        return git(root, 'show', revision + ':' + path)
    return (root / path).read_bytes().decode('utf-8')


def inputs_changed(root, base, tip):
    paths = ['templates/', *goldens.GENERATORS]
    # A local edit can undo a committed change. Check the two ranges separately.
    committed = git(root, 'diff', '--name-only', '--no-renames', '--no-ext-diff', '--no-textconv',
                    base, tip or 'HEAD', '--', *paths)
    return bool(committed or git(root, '--no-optional-locks', 'status', '--porcelain', '--untracked-files=all',
                                 '--', *paths))


def archive(root, revision, destination, *paths):
    data = subprocess.check_output(['git', 'archive', '--format=tar', revision, '--', *paths],
                                   cwd=root, timeout=30)
    with tarfile.open(fileobj=io.BytesIO(data)) as files:
        for member in files:
            path = Path(member.name)
            if path.is_absolute() or '..' in path.parts or not (member.isdir() or member.isfile()):
                raise ValueError(f'unexpected archive entry {member.name!r}')
        files.extractall(destination)


def capture(directory, names, parent=None):
    return {name: goldens.capture_one(directory, name, parent) for name in names}


def capture_pair(root, base, tip):
    with goldens.capture_directory(root) as temp:
        before, after = Path(temp) / 'base', Path(temp) / 'head'
        archive(root, base, before, 'templates')
        if tip:
            archive(root, tip, after, 'templates', 'tests')
        else:
            for path in ('templates', 'tests'):
                shutil.copytree(root / path, after / path, ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(after / 'tests', before / 'tests')
        # The first two stage fixtures take about as long as the remaining four.
        names = list(goldens.GENERATORS)
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = [(pool.submit(capture, side, names[:2], temp), pool.submit(capture, side, names[2:], temp))
                    for side in (before, after)]
            return tuple(first.result() | rest.result() for first, rest in jobs)


def fields(name, data):
    """Keep JSON paths separate, including the JSON document inside each review prompt."""
    if not name.endswith('.json'):
        return {('text',): data}
    try:
        value = json.loads(data)
    except json.JSONDecodeError as error:
        line = data.split('\n')[error.lineno - 1]
        raise ValueError(f'invalid JSON on line {error.lineno}: {line!r}') from error
    result = {}

    def visit(path, obj):
        if isinstance(obj, dict) and obj:
            for key, child in obj.items():
                visit((*path, key), child)
        elif isinstance(obj, list) and obj:
            for index, child in enumerate(obj):
                visit((*path, index), child)
        elif isinstance(obj, str):
            if name == goldens.SEMGREP and path[:1] == ('prompts',):
                for line in obj.split('\n'):
                    if line.startswith('{"scripts/bureau-stage.md": '):
                        document = json.loads(line)
                        if (list(document) != ['scripts/bureau-stage.md'] or json.dumps(document) != line
                                or not isinstance(document['scripts/bureau-stage.md'], str)
                                or (STAGE, *path) in result):
                            raise ValueError('unexpected embedded stage document')
                        result[(STAGE, *path)] = document['scripts/bureau-stage.md']
                        obj = obj.replace(line, '<stage document>', 1)
            result[path] = obj
        else:
            raise ValueError(f'unexpected field {path}: {obj!r}')

    visit((), value)
    return result


def prior_text(root, base, name, tracked, captured):
    if name in tracked:
        return contents(root, base, name)
    # The first revision moves two inline expectations into data files.
    # Check the base capture against the old pins without importing base tests.
    if name == goldens.ADR:
        source = contents(root, base, 'tests/review_adr_test.py')
        lines = captured.encode().splitlines(keepends=True)
        if len(lines) == 3:
            for line in lines:
                _, found, source = source.partition(f"prompt = prompt.replace({line!r}, b'')")
                if not found:
                    raise ValueError(f'no matching inline guidance in {base}')
            return captured
    if name == goldens.LESSONS:
        source = contents(root, base, 'tests/bounded_lessons_test.py')
        pins = re.findall(r"'[\w-]+\.sh', '(\w+)', (\d+),\s+'([0-9a-f]{64})'", source)
        expected = {key: (int(size), digest) for key, size, digest in pins}
        actual = {key: (len(text.encode()), hashlib.sha256(text.encode()).hexdigest())
                  for key, text in captured.items()}
        if expected and actual == expected:
            return goldens.serialize(name, captured)
    raise ValueError(f'no matching golden or inline expectations in {base}')


def changed_lines(old, new):
    old, new = old.split('\n'), new.split('\n')
    for op, a, b, c, d in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if op != 'equal':
            for index in range(a, b):
                yield '-', index + 1, old[index]
            for index in range(c, d):
                yield '+', index + 1, new[index]


def compare(name, original, current, base_capture, head_capture):
    before, after = fields(name, original), fields(name, current)
    left = fields(name, goldens.serialize(name, base_capture))
    right = fields(name, goldens.serialize(name, head_capture))
    for other in (after, left, right):
        if before.keys() != other.keys():
            raise ValueError(f'changed field layout: {before.keys() ^ other.keys()}')
    if list(before) != list(after):
        raise ValueError('changed JSON field order')
    failures = []
    if name.endswith('.json') and goldens.serialize(name, json.loads(current)) != current:
        failures.append('unexpected JSON serialization or duplicate key')
    for path, text in after.items():
        if path[0] != STAGE and not goldens.is_prompt(name, path):
            if before[path] != text or right[path] != text:
                expected = before[path] if before[path] != text else right[path]
                for side, number, line in changed_lines(expected, text):
                    failures.append(f'frozen field {path}:{number} changed: {side} {line!r}')
            continue
        if before[path] == text:
            if left[path] != right[path] and right[path] != text:
                for side, number, line in changed_lines(text, right[path]):
                    failures.append(f'{path}:{number}: unchanged golden differs from capture: {side} {line!r}')
            continue
        available = Counter((side, line) for side, _, line in changed_lines(left[path], right[path]))
        for side, number, line in changed_lines(before[path], text):
            if available[side, line] <= 0:
                failures.append(f'{path}:{number}: {side} {line!r} absent from capture diff')
            available[side, line] -= 1
    return failures


def check(root):
    base, tip = comparison_range(root)
    if not inputs_changed(root, base, tip):
        print('Skipping prompt captures because no file under templates/ or regenerable golden changed.')
        return []
    left, right = capture_pair(root, base, tip)
    tracked = git(root, 'ls-tree', '-r', '--name-only', base, '--', *goldens.GENERATORS).splitlines()
    failures = []
    for name in goldens.GENERATORS:
        try:
            original = prior_text(root, base, name, tracked, left[name])
            current = contents(root, tip, name)
            errors = compare(name, original, current, left[name], right[name])
        except (OSError, ValueError) as exc:
            errors = [str(exc)]
        failures.extend(f'{name}: {error}' for error in errors)
    return failures
