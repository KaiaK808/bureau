"""Check decoded golden lines against additions in their own source templates."""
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
    return subprocess.check_output(['git', *args], cwd=root, encoding='utf-8', timeout=15)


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


def template_additions(root, base, template):
    patch = git(root, 'diff', '--no-ext-diff', '--no-textconv', '--no-color', '--no-renames',
                '--unified=0', base, '--', 'templates/scripts/' + template)
    # Start at the first hunk. A real added line can itself start with ++.
    hunk = False
    for line in patch.split('\n'):
        if line.startswith('@@ '):
            hunk = True
        elif hunk and line.startswith('+'):
            yield line[1:]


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
    """Render known fixture values without treating a variable as a wildcard."""
    line = re.sub(r'\\(["\\`$])', r'\1', line)
    line = re.sub(r'\$\{TASKS_FILE:-[^}]*\}', '$TASKS_FILE', line)
    line = re.sub(r'\$\{QA_GATE_RULE:-([^}]*)\}', r'\1', line)
    variables = dict(ISSUE='<issue>', ISSUE_TITLE='Test issue', BRANCH='001-task', PR_NUMBER='99',
                     SPEC_DIR='<repo>/specs/001-task/', TASKS_FILE='<repo>/specs/001-task/tasks.md',
                     PR_BASE_REF='main', REVIEW_DIFF='<commit>...<commit>')
    if name == goldens.LESSONS:
        return re.sub(r'\$(\w+)', r'fixture-\1', line)
    elif name == goldens.SEMGREP:
        variables.update(ISSUE_TITLE='Task 1', PR_NUMBER='1')
        issue = re.search(r'(?:reviewing |## Code Review v2 . )(\w+-\d+)', previous)
        if issue:
            variables['ISSUE'] = issue[1]
    elif name == goldens.TRIVY:
        variables.update(BRANCH='test-branch', TASKS_FILE='<fixture>/specs/001-test-branch/tasks.md')
        issue = re.search(r'QA agent for (\w+-\d+)', previous)
        if issue:
            variables['ISSUE'] = issue[1]
    return re.sub(r'\$\{(\w+)\}|\$(\w+)', lambda m: variables.get(m[1] or m[2], m[0]), line)


def render_lines(template, line, name, previous):
    if template == STAGE:
        yield line
    elif template.endswith('.py'):
        # A Python list can contribute several complete literal lines.
        for token in re.findall(r'''(?:'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")''', line):
            try:
                yield from ast.literal_eval(token).strip('\n').split('\n')
            except (ValueError, SyntaxError):
                continue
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
        yield expand_shell(re.sub(r'(?<!\\)"$', '', line), name, previous)


def added_lines(before, after):
    old, new = before.split('\n'), after.split('\n')
    for op, _, _, start, stop in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if op in ('insert', 'replace'):
            for index in range(start, stop):
                yield index + 1, new[index]


def check(root):
    if SOURCES.keys() != goldens.GENERATORS.keys():
        raise AssertionError('every generated golden needs a template mapping')
    base = comparison_base(root)
    tracked = git(root, 'ls-tree', '-r', '--name-only', base, '--', *SOURCES).splitlines()
    additions = {}
    failures = []
    for name, mapping in SOURCES.items():
        try:
            current = (root / name).read_bytes().decode('utf-8')
            original = prior_text(root, base, name, tracked)
            if original == current:
                continue
            before, after = fields(name, original), fields(name, current)
            if before.keys() != after.keys():
                raise ValueError(f'changed field layout: {before.keys() ^ after.keys()}')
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
                if source not in additions:
                    additions[source] = list(template_additions(root, base, source))
            available = Counter(rendered for source in sources for line in additions[source]
                                for rendered in render_lines(source, line, name, before[path]))
            for number, line in added_lines(before[path], text):
                if available[line] <= 0:
                    expected = ', '.join('templates/scripts/' + source for source in sources)
                    failures.append(f'{name} {path}:{number}: {line!r} absent from additions to {expected}')
                available[line] -= 1
    return failures
