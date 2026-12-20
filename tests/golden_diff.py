"""Check both sides of each decoded golden diff against its own source templates."""
import ast
from collections import Counter
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys

import update_goldens as goldens


REVIEW = 'code-review-pipeline.sh'
IMPLEMENT = 'implement-pipeline.sh'
UX = 'ux-pipeline.sh'
QA = 'qa-pipeline.sh'
STAGE = 'bureau-stage.md'
SOURCES = {
    goldens.IMPECCABLE: {'ux': (UX,), 'implement': (IMPLEMENT,), 'review': (REVIEW,)},
    goldens.SEMGREP: {'prompts': (REVIEW, 'bureau-config.sh', 'bureau-provider.py', 'bureau-review-config.py'),
                     'comment': (REVIEW, 'bureau-review.py'), 'review_policy': (REVIEW, 'bureau-review.py'),
                     'verdict': (REVIEW,), STAGE: (STAGE,)},
    goldens.TRIVY: {'normal': (QA,), 'no-harness': (QA,)},
    goldens.BRIEF: {'text': ('bureau-acceptance.py',)},
    goldens.ADR: {'text': (REVIEW,)},
    goldens.LESSONS: {'IMPL_SYSTEM': (IMPLEMENT,), 'PROMPT': (IMPLEMENT,), 'QA_RESULT': (QA,)},
}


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


def python_lines(source, changed):
    """Only whole string literals touching the diff can contribute text."""
    def literals(node):
        if isinstance(node, ast.JoinedStr):
            return  # Literal pieces of an f-string are not complete lines.
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if not changed.isdisjoint(range(node.lineno, node.end_lineno + 1)):
                yield from node.value.split('\n')
        for child in ast.iter_child_nodes(node):
            yield from literals(child)

    return list(literals(ast.parse(source)))


def template_changes(root, base, tip, template):
    path = 'templates/scripts/' + template
    patch = git(root, 'diff', '--no-ext-diff', '--no-textconv', '--no-color', '--no-renames',
                '--unified=0', base, *([tip] if tip else []), '--', path)
    # Track both source positions. Ignore file headers, even for lines starting with ++.
    positions = {}
    changes = {'-': {}, '+': {}}
    for line in patch.split('\n'):
        hunk = re.match(r'^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@', line)
        if hunk:
            positions = {'-': int(hunk[1]), '+': int(hunk[2])}
        elif line[:1] in positions:
            side = line[0]
            changes[side][positions[side]] = line[1:]
            positions[side] += 1
        elif positions and line.startswith(' '):
            positions['-'] += 1
            positions['+'] += 1
    if template.endswith('.py'):
        # A comment or a sibling literal can change on an otherwise unchanged line.
        old, new = (python_lines(contents(root, rev, path), set(changes[side])) if changes[side] else []
                    for side, rev in (('-', base), ('+', tip)))
        return [(side, line) for side, _, line in changed_lines(old, new)]
    return [(side, line) for side, lines in changes.items() for line in lines.values()]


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
            if name == goldens.SEMGREP and path[0] == 'prompts':
                for line in obj.split('\n'):
                    if line.startswith('{"scripts/bureau-stage.md": '):
                        document = json.loads(line)
                        if (list(document) != ['scripts/bureau-stage.md'] or json.dumps(document) != line
                                or (STAGE, *path) in result):
                            raise ValueError('unexpected embedded stage document')
                        result[(STAGE, *path)] = document['scripts/bureau-stage.md']
                        obj = obj.replace(line, '<stage document>', 1)
            result[path] = obj
        else:
            raise ValueError(f'unexpected field {path}: {obj!r}')

    visit((), value)
    return result


def prior_text(root, base, name, tracked):
    if name in tracked:
        return git(root, 'show', base + ':' + name)
    # The first revision moves two inline expectations into data files. Verify
    # their old bytes independently, without importing or executing base code.
    if name == goldens.ADR:
        source = git(root, 'show', base + ':tests/review_adr_test.py')
        sentences = re.findall(r"^ +prompt = prompt\.replace\((b.+), b''\)$", source, re.M)
        return b''.join(ast.literal_eval(s) for s in sentences if s.endswith(("\\n'", '\\n"'))).decode()
    if name == goldens.LESSONS:
        source = git(root, 'show', base + ':tests/bounded_lessons_test.py')
        pins = re.findall(r"'([\w-]+\.sh)', '(\w+)', (\d+),\s+'([0-9a-f]{64})'", source)
        prompts = {}
        for script, symbol, size, digest in pins:
            template = git(root, 'show', base + ':templates/scripts/' + script)
            body = template.split('  ' + symbol + '=', 1)[1]
            body = body.split('--gate-context "$QA_GATE_CONTEXT" "', 1)[1] if symbol == 'QA_RESULT' else body[1:]
            body = re.split(r'(?<!\\)"\)?\n', body, maxsplit=1)[0]
            body = re.sub(r'\$\{\w+:\+[^}]*\}', '', body).replace('$IMPLEMENT_ANSWERS', '')
            prompts[symbol] = expand_shell(body, name, '')
            raw = prompts[symbol].encode()
            if len(raw) != int(size) or hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError(f'could not recover the original {symbol} prompt from {script}')
        if prompts.keys() != SOURCES[name].keys():
            raise ValueError('missing original prompt pins')
        return goldens.serialize(name, prompts)
    raise ValueError(f'no golden in {base}')


def expand_shell(line, name, previous):
    """Bind each variable to its exact fixture value. Unknowns never match arbitrary text."""
    variables = dict(ISSUE='<issue>', ISSUE_TITLE='Test issue', BRANCH='001-task', PR_NUMBER='99',
                     SPEC_DIR='<repo>/specs/001-task/', TASKS_FILE='<repo>/specs/001-task/tasks.md',
                     PR_BASE_REF='main', REVIEW_DIFF='<commit>...<commit>')
    if name == goldens.LESSONS:
        keys = ('ISSUE ISSUE_TITLE BRANCH SPEC_CONTEXT PROJECT_CONTEXT DESIGN_CONTEXT REVIEW_CONTEXT '
                'ISSUE_DESC TASKS_FILE NEGATIVE_CONSTRAINTS TIMEOUT_NOTE TEST_CMD TEST_LOG_TAIL '
                'QA_PROMPT_INTENT NEGATIVE_CONSTRAINTS_BODY SCRIPT_REPO QA_GATE_CONTEXT').split()
        variables = {key: 'fixture-' + key for key in keys}
        variables.update(QA_GATE_RULE='', IMPLEMENT_ANSWERS='', LESSONS_CONTEXT='')
    elif name == goldens.SEMGREP:
        variables.update(ISSUE_TITLE='Task 1', PR_NUMBER='1')
    elif name == goldens.TRIVY:
        variables.update(BRANCH='test-branch', TASKS_FILE='<fixture>/specs/001-test-branch/tasks.md',
                         TEST_CMD=r"printf 'fixture gate\n'", TEST_LOG_TAIL='fixture gate')
    if name in (goldens.SEMGREP, goldens.TRIVY):
        issue = re.search(r'\b[A-Z]+-\d+\b', previous)
        if issue:
            variables['ISSUE'] = issue[0]
    return goldens.double_quoted(line, variables)


def render_lines(template, line, name, previous):
    if template == STAGE or template.endswith('.py'):
        yield line
    else:
        # Strip the assignment or provider invocation around the first line.
        for prefix in ('--schema "$SCRIPT_REPO/scripts/bureau-ux.schema.json" "',
                       '--gate-context "$QA_GATE_CONTEXT" "', '"${CLAUDE[@]}" "${CAVEMAN_PREFIX}'):
            if prefix in line:
                line = line.split(prefix, 1)[1]
                if name == goldens.TRIVY and prefix.startswith('--gate-context'):
                    line = '--schema <fixture>/scripts/bureau-qa.schema.json --gate-context <gate-context> ' + line
                break
        line = re.sub(r'^ *(?:PROMPT|IMPL_SYSTEM|REVIEW_HUMAN_FIELDS|SPEC_CONTEXT|REVIEW_COMMENT|QA_PROMPT_INTENT)="', '', line)
        try:
            yield expand_shell(re.sub(r'(?<!\\)((?:\\\\)*)"(?:\).*)?$', r'\1', line), name, previous)
        except ValueError:
            # Unsupported shell expressions cannot authorize either side of an edit.
            return


def changed_lines(old, new):
    for op, a, b, c, d in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if op != 'equal':
            for index in range(a, b):
                yield '-', index + 1, old[index]
            for index in range(c, d):
                yield '+', index + 1, new[index]


def check(root):
    if SOURCES.keys() != goldens.GENERATORS.keys():
        raise AssertionError('every generated golden needs a template mapping')
    base, tip = comparison_range(root)
    tracked = git(root, 'ls-tree', '-r', '--name-only', base, '--', *SOURCES).splitlines()
    changes = {}
    failures = []
    for name, mapping in SOURCES.items():
        try:
            current = contents(root, tip, name)
            original = prior_text(root, base, name, tracked)
            if original == current:
                continue
            before, after = fields(name, original), fields(name, current)
            if before.keys() != after.keys():
                raise ValueError(f'changed field layout: {before.keys() ^ after.keys()}')
            if list(before) != list(after):
                raise ValueError('changed JSON field order')
            if name.endswith('.json') and goldens.serialize(name, json.loads(current)) != current:
                templates = sorted({t for sources in mapping.values() for t in sources})
                failures.append(f'{name}: unexpected JSON serialization or duplicate key ({", ".join(templates)})')
        except (OSError, ValueError) as exc:
            templates = sorted({t for sources in mapping.values() for t in sources})
            failures.append(f'{name}: {exc} ({", ".join(templates)})')
            continue
        for path, text in after.items():
            if before[path] == text:
                continue
            sources = mapping[path[0]]
            for source in sources:
                if source not in changes:
                    changes[source] = template_changes(root, base, tip, source)
            available = Counter((side, rendered) for source in sources for side, line in changes[source]
                                for rendered in render_lines(source, line, name, before[path]))
            for side, number, line in changed_lines(before[path].split('\n'), text.split('\n')):
                if available[side, line] <= 0:
                    expected = ', '.join('templates/scripts/' + source for source in sources)
                    direction = 'additions to' if side == '+' else 'removals from'
                    failures.append(f'{name} {path}:{number}: {line!r} absent from {direction} {expected}')
                available[side, line] -= 1
    return failures
