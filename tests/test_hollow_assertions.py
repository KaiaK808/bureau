"""Lint optional repository reads and assertions without executing test sources.

Python uses lexical AST bindings and local helper calls; shell uses local assignments and guard blocks. Only paths with a visible repository origin are checked. Dynamic helper returns, generated programs and arbitrary shell evaluation are outside this static lint.
"""
import ast
from dataclasses import dataclass
import io
from pathlib import Path
import re
import shlex
import tokenize
import unittest


ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = 'repository'
TEMPORARY = 'temporary'
UNKNOWN = 'unknown'
ROOT_NAMES = ('ROOT', 'REPO', 'REPO_ROOT')


@dataclass(frozen=True, order=True)
class Finding:
    file: str
    line: int
    shape: str
    text: str

    def __str__(self):
        return f'{self.file}:{self.line}: {self.shape}: {self.text}'


def python_comments(source):
    return {token.start[0]: token.string for token in tokenize.generate_tokens(io.StringIO(source).readline)
            if token.type == tokenize.COMMENT}


def waived(comments, line):
    return any(re.search(r'\bhollow-ok:\s*\S', comments.get(number, ''))
               for number in (line - 1, line))


def key(node):
    return ast.unparse(node)


def call_name(node):
    return key(node.func) if isinstance(node, ast.Call) else ''


def fails(statements):
    """Recognize explicit failure, including common test failure helpers."""
    for statement in statements:
        if isinstance(statement, ast.Raise):
            return True
        if isinstance(statement, ast.Assert) and isinstance(statement.test, ast.Constant) and not statement.test.value:
            return True
        if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call):
            if call_name(statement.value).split('.')[-1] in ('fail', 'fatal', 'error'):
                return True
    return False


class PythonScanner(ast.NodeVisitor):
    def __init__(self, source, filename, arguments=None):
        self.source = source
        self.lines = source.splitlines()
        self.filename = filename
        self.comments = python_comments(source)
        self.bindings = dict.fromkeys(ROOT_NAMES, REPOSITORY)
        self.arguments = arguments or {}
        self.findings = []
        self.swallowing = False
        self.functions = {}
        self.calls = []

    def origin(self, node):
        if node is None:
            return UNKNOWN
        spelling = key(node)
        if spelling in self.bindings:
            return self.bindings[spelling]
        if isinstance(node, ast.Name):
            return REPOSITORY if node.id == '__file__' else UNKNOWN
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
            return self.origin(node.left)
        if isinstance(node, ast.JoinedStr):
            origins = [self.origin(value.value) for value in node.values if isinstance(value, ast.FormattedValue)]
            return origins[0] if origins else UNKNOWN
        if isinstance(node, ast.IfExp):
            origins = {self.origin(node.body), self.origin(node.orelse)}
            return REPOSITORY if REPOSITORY in origins else UNKNOWN
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            origins = {self.origin(element) for element in node.elts}
            return REPOSITORY if REPOSITORY in origins else UNKNOWN
        if isinstance(node, ast.Attribute):
            return self.origin(node.value)
        if isinstance(node, ast.Subscript):
            if spelling in ("os.environ['TMPDIR']", 'os.environ["TMPDIR"]'):
                return TEMPORARY
            if key(node.value) == 'sys.argv' and isinstance(node.slice, ast.Constant):
                return self.arguments.get(node.slice.value, UNKNOWN)
            return self.origin(node.value)
        if isinstance(node, ast.Call):
            name = call_name(node)
            if name.split('.')[-1] in ('TemporaryDirectory', 'mkdtemp', 'NamedTemporaryFile'):
                return TEMPORARY
            if name in ('os.getenv', 'os.environ.get') and node.args and key(node.args[0]) in ("'TMPDIR'", '"TMPDIR"'):
                return TEMPORARY
            if name == 'sys.argv.pop':
                index = node.args[0].value if node.args and isinstance(node.args[0], ast.Constant) else -1
                return self.arguments.get(index, UNKNOWN)
            if name.split('.')[-1] in ('Path', 'PurePath', 'str', 'join', 'abspath', 'realpath', 'dirname'):
                return self.origin(node.args[0]) if node.args else UNKNOWN
            if isinstance(node.func, ast.Attribute) and node.func.attr in ('resolve', 'absolute', 'joinpath', 'with_name', 'with_suffix'):
                return self.origin(node.func.value)
        return UNKNOWN

    def report(self, node, shape):
        if not waived(self.comments, node.lineno):
            self.findings.append(Finding(self.filename, node.lineno, shape, self.lines[node.lineno - 1].strip()))

    def checks(self, node):
        result = []
        for child in ast.walk(node):
            if not isinstance(child, ast.Call):
                continue
            if call_name(child) in ('os.path.exists', 'os.path.isfile') and child.args:
                target = child.args[0]
            elif isinstance(child.func, ast.Attribute) and child.func.attr in ('exists', 'is_file'):
                target = child.func.value
            else:
                continue
            if self.origin(target) == REPOSITORY:
                result.append(target)
        return result

    def reads_or_asserts(self, nodes):
        for node in nodes:
            for child in ast.walk(node):
                if isinstance(child, ast.Assert):
                    return True
                if isinstance(child, ast.Call):
                    name = call_name(child)
                    if name.split('.')[-1].startswith('assert'):
                        return True
                    if self.read_target(child) is not None:
                        return True
        return False

    def read_target(self, node):
        if not isinstance(node, ast.Call):
            return None
        if isinstance(node.func, ast.Attribute) and node.func.attr in ('read_text', 'read_bytes', 'open'):
            target = node.func.value
            if call_name(node) in ('io.open', 'os.open'):
                target = node.args[0] if node.args else next((kw.value for kw in node.keywords if kw.arg == 'file'), None)
        elif call_name(node) == 'open':
            target = node.args[0] if node.args else next((kw.value for kw in node.keywords if kw.arg == 'file'), None)
        else:
            return None
        # A write-only open does not read a potentially missing file.
        mode = next((kw.value for kw in node.keywords if kw.arg == 'mode'), None)
        mode_index = 1 if call_name(node) in ('open', 'io.open', 'os.open') else 0
        is_open = call_name(node) == 'open' or (isinstance(node.func, ast.Attribute) and node.func.attr == 'open')
        if is_open and len(node.args) > mode_index:
            mode = node.args[mode_index]
        if mode is not None and isinstance(mode, ast.Constant) and isinstance(mode.value, str):
            if any(letter in mode.value for letter in 'wax') and '+' not in mode.value:
                return None
        return target if self.origin(target) == REPOSITORY else None

    def bind(self, target, origin):
        if isinstance(target, (ast.Name, ast.Attribute)):
            self.bindings[key(target)] = origin
        elif isinstance(target, (ast.Tuple, ast.List)):
            for element in target.elts:
                self.bind(element, origin)

    def visit_Assign(self, node):
        self.visit(node.value)
        for target in node.targets:
            origin = self.origin(node.value)
            # Shell entrypoints often receive ROOT as an argv value.
            if origin == UNKNOWN and key(target) in ROOT_NAMES and 'sys.argv' in key(node.value):
                origin = REPOSITORY
            self.bind(target, origin)

    def visit_AnnAssign(self, node):
        if node.value:
            self.visit(node.value)
            self.bind(node.target, self.origin(node.value))

    def visit_FunctionDef(self, node):
        self.scan_function(node, {})

    def scan_function(self, node, arguments):
        saved = self.bindings.copy()
        swallowing = self.swallowing
        self.swallowing = False
        for argument in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
            self.bindings[argument.arg] = arguments.get(argument.arg, UNKNOWN)
        for statement in node.body:
            self.visit(statement)
        self.bindings = saved
        self.swallowing = swallowing

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_With(self, node):
        for item in node.items:
            self.visit(item.context_expr)
            if item.optional_vars:
                self.bind(item.optional_vars, self.origin(item.context_expr))
        for statement in node.body:
            self.visit(statement)

    def visit_For(self, node):
        self.visit(node.iter)
        # Directory enumeration already selects existing entries. is_file then
        # separates files from directories and does not hide a missing target.
        self.bind(node.target, self.origin(node.iter))
        for statement in (*node.body, *node.orelse):
            self.visit(statement)

    def visit_comprehension_expression(self, node):
        saved = self.bindings.copy()
        for generator in node.generators:
            self.visit(generator.iter)
            self.bind(generator.target, self.origin(generator.iter))
            for condition in generator.ifs:
                self.visit(condition)
        for value in (node.key, node.value) if isinstance(node, ast.DictComp) else (node.elt,):
            self.visit(value)
        self.bindings = saved

    visit_ListComp = visit_comprehension_expression
    visit_SetComp = visit_comprehension_expression
    visit_DictComp = visit_comprehension_expression
    visit_GeneratorExp = visit_comprehension_expression

    def visit_IfExp(self, node):
        if self.checks(node.test):
            paths = self.origin(node.body) == REPOSITORY and self.origin(node.orelse) == REPOSITORY
            self.report(node, 'fallback' if paths else 'conditional-skip')
        self.generic_visit(node)

    def visit_If(self, node):
        self.visit(node.test)
        if self.checks(node.test):
            negative = isinstance(node.test, ast.UnaryOp) and isinstance(node.test.op, ast.Not)
            present, missing = (node.orelse, node.body) if negative else (node.body, node.orelse)
            skips = any(isinstance(child, (ast.Pass, ast.Continue, ast.Return, ast.Break))
                        or (isinstance(child, ast.Call) and call_name(child).endswith('skipTest'))
                        for statement in missing for child in ast.walk(statement))
            path_assignments = lambda branch: any(isinstance(statement, (ast.Assign, ast.AnnAssign))
                                                  and self.origin(statement.value) == REPOSITORY for statement in branch)
            if path_assignments(present) and path_assignments(missing):
                self.report(node, 'fallback')
            elif not fails(missing) and (self.reads_or_asserts(present) or skips):
                self.report(node, 'conditional-skip')
        saved = self.bindings.copy()
        for statement in node.body:
            self.visit(statement)
        self.bindings = saved.copy()
        for statement in node.orelse:
            self.visit(statement)
        self.bindings = saved

    def visit_Try(self, node):
        catches_missing = any(
            (handler.type is None or any((isinstance(child, ast.Name) and child.id in
                                        ('FileNotFoundError', 'OSError', 'IOError', 'Exception', 'BaseException'))
                                        or (isinstance(child, ast.Attribute) and child.attr in ('FileNotFoundError', 'OSError'))
                                        for child in ast.walk(handler.type))) and not fails(handler.body)
            for handler in node.handlers)
        saved = self.swallowing
        self.swallowing = saved or catches_missing
        for statement in node.body:
            self.visit(statement)
        self.swallowing = saved
        for statement in (*node.handlers, *node.orelse, *node.finalbody):
            self.visit(statement)

    def visit_Call(self, node):
        if self.swallowing and self.read_target(node) is not None:
            self.report(node, 'swallowed-read')
        self.generic_visit(node)
        # A newly built directory is a fixture even when it lives below ROOT.
        if isinstance(node.func, ast.Attribute) and node.func.attr == 'mkdir':
            if not any(kw.arg == 'exist_ok' and isinstance(kw.value, ast.Constant) and kw.value.value for kw in node.keywords):
                self.bind(node.func.value, TEMPORARY)
        elif call_name(node) in ('os.mkdir', 'os.makedirs') and node.args:
            self.bind(node.args[0], TEMPORARY)
        function = self.functions.get(call_name(node))
        if function:
            arguments = {parameter.arg: self.origin(value)
                         for parameter, value in zip((*function.args.posonlyargs, *function.args.args), node.args)}
            arguments.update({kw.arg: self.origin(kw.value) for kw in node.keywords if kw.arg})
            repository_arguments = tuple(sorted((name, origin) for name, origin in arguments.items() if origin == REPOSITORY))
            if repository_arguments:
                self.calls.append((function.name, repository_arguments))


def scan_python(source, filename='fixture.py', arguments=None):
    scanner = PythonScanner(source, filename, arguments)
    tree = ast.parse(source, filename=filename)
    scanner.functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    scanner.visit(tree)
    # Follow visibly rooted arguments into local helpers without assuming that
    # every parameter named root or repo refers to the source repository.
    seen = set()
    while scanner.calls:
        name, origins = scanner.calls.pop()
        if (name, origins) not in seen:
            seen.add((name, origins))
            scanner.scan_function(scanner.functions[name], dict(origins))
    return sorted(set(scanner.findings))


def shell_tokens(line):
    lexer = shlex.shlex(line, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = '#'
    return list(lexer)


def shell_comment(line):
    """Ignore annotation-like strings inside quotes."""
    quote = None
    escaped = False
    for index, char in enumerate(line):
        if escaped:
            escaped = False
        elif char == '\\' and quote != "'":
            escaped = True
        elif char == quote:
            quote = None
        elif char in ('"', "'") and quote is None:
            quote = char
        elif char == '#' and quote is None and (index == 0 or line[index - 1].isspace()):
            return line[index:]
    return ''


def shell_origin(text, bindings, cwd=UNKNOWN):
    if 'mktemp' in text or re.search(r'\$\{?TMPDIR\b', text):
        return TEMPORARY
    if ('dirname' in text and ('$0' in text or 'BASH_SOURCE' in text)) or 'rev-parse --show-toplevel' in text:
        return REPOSITORY
    variables = re.findall(r'\$\{?([A-Za-z_][A-Za-z_0-9]*)', text)
    for variable in variables:
        if variable in bindings:
            return bindings[variable]
    if not variables and re.match(r'[\w./-]+$', text.strip('"\'')):
        return cwd
    return UNKNOWN


def scan_shell(source, filename='fixture.sh'):
    lines = source.splitlines()
    masked = lines.copy()
    bindings = dict.fromkeys(ROOT_NAMES, REPOSITORY)
    comments = {}
    findings = []
    cwd = UNKNOWN
    index = 0
    # Mask all heredocs from the shell pass; parse executed Python heredocs with
    # the same AST scanner, retaining original line numbers and argv origins.
    while index < len(lines):
        line = lines[index]
        marker = re.search(r"(?<!<)<<(?!<)(-?)\s*['\"]?([A-Za-z_][A-Za-z_0-9]*)['\"]?", line)
        if marker:
            end = index + 1
            while end < len(lines) and lines[end].lstrip('\t') != marker[2]:
                end += 1
            interpreter = re.search(r'''(?<![\w/.])python[0-9.]*(?=\s|[}"'])''', line[:marker.start()])
            if interpreter and end < len(lines):
                # Discard an enclosing command substitution before tokenizing.
                command = line[:marker.start()]
                if '$(' in command and '${PYTHON' not in command:
                    command = command[interpreter.start():]
                tokens = shell_tokens(command)
                arguments = {}
                if '-' in tokens:
                    for number, token in enumerate(tokens[tokens.index('-') + 1:], 1):
                        arguments[number] = shell_origin(token, bindings)
                    if arguments:
                        arguments[-1] = arguments[max(arguments)]
                body = [''] * (index + 1) + lines[index + 1:end]
                if marker[1]:
                    body = [part.lstrip('\t') for part in body]
                findings.extend(scan_python('\n'.join(body), filename, arguments))
            for number in range(index + 1, min(end + 1, len(lines))):
                masked[number] = ''
            index = end
        else:
            assignment = re.match(r'\s*(?:export |local )?([A-Za-z_][A-Za-z_0-9]*)=(.*)', line)
            if assignment:
                bindings[assignment[1]] = shell_origin(assignment[2], bindings, cwd)
        index += 1

    bindings = dict.fromkeys(ROOT_NAMES, REPOSITORY)
    guard = re.compile(r'''(?:\[\[?|\btest)\s+(!\s+)?-[ef]\s+("[^"]*"|'[^']*'|[^\s;\]]+)''')
    evidence = re.compile(r'\b(?:grep|cat|head|tail|sed|awk|wc|diff|cmp|source|assert\w*|check\w*)\b|\[\s|\b\w+=')
    failure = re.compile(r'(?:^|[;&|{\n])\s*(?:fail|fatal|exit [1-9][0-9]*|return [1-9][0-9]*)\b')
    for index, line in enumerate(masked):
        comments[index + 1] = shell_comment(line)
    for index, raw in enumerate(masked):
        line = raw[:len(raw) - len(comments[index + 1])] if comments[index + 1] else raw
        assignment = re.match(r'\s*(?:export |local )?([A-Za-z_][A-Za-z_0-9]*)=(.*)', line)
        if assignment:
            bindings[assignment[1]] = shell_origin(assignment[2], bindings, cwd)
        loop = re.match(r'\s*for\s+(\w+)\s+in\s+(.+?);?\s*do\b', line)
        if loop and not re.search(r'[*?]', loop[2]):
            origins = {shell_origin(token, bindings, cwd) for token in shell_tokens(loop[2].rstrip(';'))}
            bindings[loop[1]] = origins.pop() if len(origins) == 1 else UNKNOWN
        mkdir = re.match(r'\s*mkdir(?:\s+-[A-Za-z]+)*\s+(.+?)(?:;|$)', line)
        if mkdir:
            for variable in re.findall(r'^["\']?\$\{?(\w+)\}?["\']?$', mkdir[1]):
                bindings[variable] = TEMPORARY
        cd = re.match(r'\s*cd\s+([^;]+)', line)
        if cd:
            cwd = shell_origin(cd[1], bindings, cwd)
        for match in guard.finditer(line):
            if shell_origin(match[2], bindings, cwd) != REPOSITORY:
                continue
            tail = line[match.end():]
            shape = None
            if re.search(r'\bthen\b', tail):
                block = tail.split('then', 1)[1]
                depth = 1 - len(re.findall(r'(?:^|;)\s*fi\b', block))
                cursor = index + 1
                while depth > 0 and cursor < len(masked):
                    part = masked[cursor]
                    depth += len(re.findall(r'(?:^|;)\s*if\b', part))
                    depth -= len(re.findall(r'(?:^|;)\s*fi\b', part))
                    block += '\n' + part
                    cursor += 1
                branches = re.split(r'\belse\b', block, maxsplit=1)
                present = branches[0]
                missing = branches[1] if len(branches) > 1 else ''
                if match[1]:
                    present, missing = missing, present
                if not failure.search(missing) and evidence.search(present):
                    shape = 'fallback' if len(branches) > 1 and evidence.search(missing) else 'conditional-skip'
                if not failure.search(missing) and re.search(r'\b(?:continue|return 0)\b', missing):
                    shape = 'conditional-skip'
            elif '&&' in tail:
                branches = tail.split('&&', 1)[1].split('||', 1)
                missing = branches[1] if len(branches) > 1 else ''
                if evidence.search(branches[0]) and not failure.search(missing):
                    shape = 'fallback' if len(branches) > 1 and evidence.search(missing) else 'conditional-skip'
            elif re.search(r'\|\|\s*(?:continue|return(?:\s+0)?\b)', tail):
                shape = 'conditional-skip'
            if shape and not waived(comments, index + 1):
                findings.append(Finding(filename, index + 1, shape, raw.strip()))
    return sorted(set(findings))


def scan_tree(root):
    findings = []
    for path in sorted((root / 'tests').iterdir()):
        if path.suffix not in ('.py', '.sh') or path.name == Path(__file__).name:
            continue
        scanner = scan_python if path.suffix == '.py' else scan_shell
        findings.extend(scanner(path.read_text(encoding='utf-8'), 'tests/' + path.name))
    return findings


class HollowAssertionTests(unittest.TestCase):
    def test_python_negative_controls(self):
        examples = (
            ('fallback', "a = ROOT / 'a.md'\nb = ROOT / 'b.md'\np = a if a.exists() else b"),
            ('fallback', "a = REPO / 'a.md'\nb = REPO / 'b.md'\np = a if os.path.exists(a) else b"),
            ('fallback', "if (ROOT / 'a').exists():\n    selected = ROOT / 'a'\nelse:\n    selected = ROOT / 'b'\nassert selected.read_text()"),
            ('swallowed-read', "try:\n    text = (ROOT / 'a.md').read_text()\nexcept FileNotFoundError:\n    pass"),
            ('swallowed-read', "try:\n    path = ROOT / 'a.md'\n    text = path.read_text()\nexcept FileNotFoundError:\n    return_default = None"),
            ('swallowed-read', "try:\n    text = open(ROOT / 'a.md').read()\nexcept OSError:\n    text = ''"),
            ('swallowed-read', "try:\n    with (ROOT / 'a.md').open() as stream:\n        assert stream.read()\nexcept builtins.FileNotFoundError:\n    pass"),
            ('swallowed-read', "for item in items:\n    try:\n        text = (ROOT / item).read_bytes()\n    except:\n        continue"),
            ('conditional-skip', "if (ROOT / 'a.md').exists():\n    assert 'guard' in (ROOT / 'a.md').read_text()"),
            ('conditional-skip', "if os.path.exists(REPO / 'a.md'):\n    self.assertTrue(check())"),
            ('conditional-skip', "for item in items:\n    if not (ROOT / item).exists():\n        continue\n    assert check(item)"),
        )
        for shape, source in examples:
            with self.subTest(source=source):
                findings = scan_python(source)
                self.assertEqual([shape], [finding.shape for finding in findings])
                self.assertRegex(str(findings[0]), r'^fixture\.py:[1-9][0-9]*: ' + shape + ': .+')

    def test_shell_negative_controls(self):
        examples = (
            ('fallback', '[ -f "$ROOT/a" ] && grep guard "$ROOT/a" || grep guard "$ROOT/b"'),
            ('fallback', 'if [ -e "$REPO/a" ]; then\n    selected="$REPO/a"\nelse\n    selected="$REPO/b"\nfi\ngrep guard "$selected"'),
            ('conditional-skip', 'if [ -e "$ROOT/a" ]; then\n    grep guard "$ROOT/a"\nfi'),
            ('conditional-skip', '[ -f "$ROOT/a" ] && grep guard "$ROOT/a"'),
            ('conditional-skip', 'if [ -e "$ROOT/a" ]; then\n    grep guard "$ROOT/a"\nelse\n    echo fail\nfi'),
            ('conditional-skip', '[ -e "$ROOT/a" ] || continue'),
            ('conditional-skip', 'SCRIPTS="$ROOT/scripts"\nif [ -f "$SCRIPTS/a" ]; then\n    cat "$SCRIPTS/a"\nfi'),
            ('conditional-skip', 'for file in "$ROOT/a" "$ROOT/b"; do\n    [ -e "$file" ] && grep guard "$file"\ndone'),
            ('conditional-skip', 'cd "$ROOT"\nif [ -f docs/a.md ]; then\n    grep guard docs/a.md\nfi'),
        )
        for shape, source in examples:
            with self.subTest(source=source):
                findings = scan_shell(source)
                self.assertEqual([shape], [finding.shape for finding in findings])
                self.assertRegex(str(findings[0]), r'^fixture\.sh:[1-9][0-9]*: ' + shape + ': .+')

    def test_annotation_requires_adjacent_comment_and_reason(self):
        for scanner, guard in ((scan_python, "p = ROOT / 'a' if (ROOT / 'a').exists() else ROOT / 'b'"),
                               (scan_shell, '[ -f "$ROOT/a" ] && cat "$ROOT/a" || cat "$ROOT/b"')):
            for comment in ('# hollow-ok:', '# hollow-ok:   '):
                with self.subTest(scanner=scanner.__name__, comment=comment):
                    self.assertEqual(len(scanner(guard + '  ' + comment)), 1)
                    self.assertEqual(len(scanner(comment + '\n' + guard)), 1)
            self.assertEqual(scanner(guard + '  # hollow-ok: release relocation'), [])
            self.assertEqual(scanner('# hollow-ok: release relocation\n' + guard), [])
            self.assertEqual(len(scanner('# hollow-ok: release relocation\n\n' + guard)), 1)
        self.assertEqual(len(scan_python('reason = "# hollow-ok: string"\n' + guard_python())), 1)
        self.assertEqual(len(scan_shell('echo "# hollow-ok: string"\n' + guard_shell())), 1)

    def test_original_release_fallback_negative_control(self):
        # This is the original release-note pattern, with its assertions intact.
        source = ("fragment = ROOT / 'changes/unreleased/agent-git-publication-boundary.md'\n"
                  "for path in (ROOT / 'docs/configuration.md', fragment if fragment.exists() else ROOT / 'CHANGELOG.md'):\n"
                  "    prose = path.read_text()\n    self.assertIn('indistinguishable', prose)\n"
                  "    self.assertIn('server-side branch protection', prose)\n")
        self.assertEqual([(finding.line, finding.shape) for finding in scan_python(source)], [(2, 'fallback')])

    def test_local_helpers_and_explicit_path_collections(self):
        source = ("def inspect(root):\n    paths = {root / 'a', root / 'b'}\n"
                  "    return [p.read_text() if p.exists() else '' for p in paths]\ninspect(ROOT)")
        self.assertEqual([(finding.line, finding.shape) for finding in scan_python(source)], [(3, 'conditional-skip')])
        self.assertEqual(scan_python(source.replace('inspect(ROOT)', 'inspect(Path(tempfile.mkdtemp()))')), [])
        self.assertEqual(scan_python("for p in ROOT.rglob('*'):\n    if p.is_file():\n        assert p.read_text()"), [])

    def test_repository_bindings_do_not_leak_between_functions(self):
        source = ("def fixture():\n    ROOT = Path(tempfile.mkdtemp())\n"
                  "    if (ROOT / 'a').exists():\n        assert check()\n"
                  "def guard():\n    if (ROOT / 'a').exists():\n        assert check()")
        self.assertEqual([(finding.line, finding.shape) for finding in scan_python(source)], [(6, 'conditional-skip')])

    def test_changelog_temp_repository_fixtures_are_out_of_scope(self):
        source = (ROOT / 'tests/test_changelog_fragments.sh').read_text(encoding='utf-8')
        self.assertEqual(scan_shell(source, 'tests/test_changelog_fragments.sh'), [])
        # The cited creation and removal both use the repository built in setUp.
        self.assertIn("first = self.write('changes/unreleased/a-fixed.md'", source)
        self.assertIn("(self.repo/'changes/unreleased/valid.md').unlink()", source)

    def test_temporary_fixture_reads_are_out_of_scope(self):
        for constructor in ('tempfile.mkdtemp()', 'tempfile.TemporaryDirectory().name', 'os.environ.get("TMPDIR")', 'os.environ["TMPDIR"]'):
            source = (f"ROOT = Path({constructor})\na = ROOT / 'a'\nb = ROOT / 'b'\n"
                      "p = a if a.exists() else b\ntry:\n    a.read_text()\nexcept OSError:\n    pass\n"
                      "if a.exists():\n    assert a.read_text()")
            with self.subTest(constructor=constructor):
                self.assertEqual(scan_python(source), [])
        self.assertEqual(scan_python("with tempfile.TemporaryDirectory() as directory:\n"
                                     "    repo = Path(directory)\n    if (repo / 'a').exists():\n"
                                     "        assert (repo / 'a').read_text()"), [])
        fixture = "fixture = ROOT / 'fixture'\nfixture.mkdir()\nif (fixture / 'a').exists():\n    assert (fixture / 'a').read_text()"
        self.assertEqual(scan_python(fixture), [])
        self.assertEqual(len(scan_python(fixture.replace('fixture.mkdir()\n', ''))), 1)
        for prefix in ('ROOT=$(mktemp -d)', 'ROOT="$TMPDIR/fixture"', 'TMP=$(mktemp -d)\nROOT="$TMP/repo"'):
            self.assertEqual(scan_shell(prefix + '\n' + guard_shell()), [])
        self.assertEqual(scan_shell('FIXTURE="$ROOT/fixture"\nmkdir "$FIXTURE"\n' + guard_shell().replace('$ROOT', '$FIXTURE')), [])

    def test_explicit_missing_file_failures_are_safe(self):
        self.assertEqual(scan_python("try:\n    (ROOT / 'a').read_text()\nexcept OSError:\n    raise"), [])
        self.assertEqual(scan_python("try:\n    (ROOT / 'a').open('w')\nexcept OSError:\n    pass"), [])
        self.assertEqual(scan_python("if (ROOT / 'a').exists():\n    assert check()\nelse:\n    self.fail('missing')"), [])
        self.assertEqual(scan_shell('if [ -e "$ROOT/a" ]; then\n    grep guard "$ROOT/a"\nelse\n    exit 1\nfi'), [])
        self.assertEqual(scan_shell('[ -f "$ROOT/a" ] && grep guard "$ROOT/a" || fail missing'), [])

    def test_shell_python_heredoc_preserves_lines_and_temp_origin(self):
        source = 'ROOT="$(cd "$(dirname "$0")/.." && pwd)"\npython3 - "$ROOT" <<\'PY\'\n'
        body = "from pathlib import Path\nroot = Path(sys.argv[1])\nif (root / 'a').exists():\n    assert check()\nPY"
        findings = scan_shell(source + body, 'test.sh')
        self.assertEqual([(finding.line, finding.shape) for finding in findings], [(5, 'conditional-skip')])
        self.assertEqual(scan_shell(source.replace('$(cd "$(dirname "$0")/.." && pwd)', '$(mktemp -d)') + body), [])
        self.assertEqual(len(scan_shell(source.replace('python3 -', '"${PYTHON:-python3}" -') + body)), 1)
        self.assertEqual(len(scan_shell(source.replace('python3 -', 'result="$(python3 -') + body + '\n)"')), 1)

    def test_shell_data_and_here_strings_do_not_hide_guards(self):
        source = 'cat > "$TMPDIR/python3" <<\'SH\'\n' + guard_shell() + '\nSH\n'
        self.assertEqual(scan_shell(source), [])
        findings = scan_shell(source + 'cat <<< "WORD"\n' + guard_shell())
        self.assertEqual([(finding.line, finding.shape) for finding in findings], [(5, 'fallback')])

    def test_real_tree(self):
        findings = scan_tree(ROOT)
        self.assertEqual(findings, [], '\n' + '\n'.join(map(str, findings)))


def guard_python():
    return "p = ROOT / 'a' if (ROOT / 'a').exists() else ROOT / 'b'"


def guard_shell():
    return '[ -f "$ROOT/a" ] && cat "$ROOT/a" || cat "$ROOT/b"'


if __name__ == '__main__':
    unittest.main()
