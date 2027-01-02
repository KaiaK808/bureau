"""Lint optional repository reads and assertions without executing test sources.

Python uses lexical AST bindings and local helper calls; shell uses local assignments and guard blocks. Only paths with a visible repository origin are checked. Dynamic helper returns, generated programs and arbitrary shell evaluation are outside this static lint.
"""
import ast
from dataclasses import dataclass
import inspect
import io
import itertools
from pathlib import Path
import re
import shlex
import tempfile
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
    lines = source.splitlines()
    return {token.start[0]: (token.string, not lines[token.start[0] - 1][:token.start[1]].strip())
            for token in tokenize.generate_tokens(io.StringIO(source).readline)
            if token.type == tokenize.COMMENT}


class Waivers:
    """An annotation owns one check; rescanning that check keeps its decision."""
    def __init__(self, comments):
        self.comments = comments
        self.used = set()
        self.decisions = {}

    def waived(self, line, column, shape):
        check = (line, column, shape)
        if check not in self.decisions:
            self.decisions[check] = False
            for number in (line, line - 1):
                comment, standalone = self.comments.get(number, ('', False))
                if number in self.used or (number != line and not standalone):
                    continue
                if re.search(r'\bhollow-ok:\s*\S', comment):
                    self.used.add(number)
                    self.decisions[check] = True
                    break
        return self.decisions[check]


def key(node):
    return ast.unparse(node)


def call_name(node):
    return key(node.func) if isinstance(node, ast.Call) else ''


def assertion_fails(call):
    """Prove value assertions using literal data and standard unittest methods."""
    name = call_name(call)
    method = name.split('.')[-1]
    literal_methods = (
        'assertTrue', 'assertFalse', 'assertIsNone', 'assertIsNotNone',
        'assertEqual', 'assertNotEqual', 'assertGreater', 'assertGreaterEqual',
        'assertLess', 'assertLessEqual', 'assertIn', 'assertNotIn',
        'assertListEqual', 'assertTupleEqual', 'assertSequenceEqual',
        'assertDictEqual', 'assertSetEqual', 'assertCountEqual',
        'assertAlmostEqual', 'assertNotAlmostEqual', 'assertIs', 'assertIsNot',
    )
    if not name.startswith(('self.', 'unittest.TestCase.')) or method not in literal_methods:
        return False
    arguments = call.args[1:] if name.startswith('unittest.TestCase.') else call.args
    if any(kw.arg is None for kw in call.keywords):
        return False
    assertion = getattr(unittest.TestCase(), method)
    try:
        bound = inspect.signature(assertion).bind(*arguments, **{kw.arg: kw.value for kw in call.keywords})
        values = {parameter: ast.literal_eval(value) for parameter, value in bound.arguments.items() if parameter != 'msg'}
        # Only singleton literals prove identity; other literals can be interned.
        if method in ('assertIs', 'assertIsNot') and any(value is not None and type(value) is not bool for value in values.values()):
            return False
        assertion(**values)
    except AssertionError:
        return True
    except (ValueError, TypeError, SyntaxError, OverflowError):
        # Unknown expressions and unsupported argument forms prove no failure.
        return False
    return False


def exit_fails(call):
    """Prove that sys.exit or os._exit ends the process with a nonzero status."""
    system_exit = call_name(call) == 'sys.exit'
    if call.keywords or any(isinstance(argument, ast.Starred) for argument in call.args):
        # Unpacked or keyword arguments hide the status, so they prove no failure.
        return False
    if not call.args:
        return not system_exit
    if len(call.args) != 1:
        return True
    try:
        status = ast.literal_eval(call.args[0])
    except (ValueError, TypeError, SyntaxError):
        # A computed status or message is how real handlers fail, so it counts as failure.
        return True
    if isinstance(status, int):
        # sys.exit converts the status to a 64-bit C long and os._exit to a 32-bit C int; outside
        # that range sys.exit ends with 255 and os._exit raises OverflowError, so both fail.
        bits = 63 if system_exit else 31
        if not -(1 << bits) <= status < (1 << bits):
            return True
        # Within range the process keeps only the low eight bits, so 256 exits with status 0.
        return status & 0xFF != 0
    return not (system_exit and status is None)


def fails(statements):
    """Recognize explicit failure, including common test failure helpers."""
    for statement in statements:
        if isinstance(statement, ast.Raise):
            return True
        if isinstance(statement, ast.Assert) and isinstance(statement.test, ast.Constant) and not statement.test.value:
            return True
        if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call):
            call = statement.value
            name = call_name(call)
            if name in ('self.fail', 'pytest.fail', 'unittest.TestCase.fail'):
                return True
            if name in ('sys.exit', 'os._exit') and exit_fails(call):
                return True
            if assertion_fails(call):
                return True
    return False


class PythonScanner(ast.NodeVisitor):
    def __init__(self, source, filename, arguments=None):
        self.source = source
        self.lines = source.splitlines()
        self.filename = filename
        self.waivers = Waivers(python_comments(source))
        self.bindings = dict.fromkeys(ROOT_NAMES, REPOSITORY)
        self.arguments = arguments or {}
        self.findings = []
        self.swallowing = False
        self.functions = {}
        self.calls = []
        self.filtered = {}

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
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
            return self.origin(node.generators[0].iter)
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
        if not self.waivers.waived(node.lineno, node.col_offset, shape):
            self.findings.append(Finding(self.filename, node.lineno, shape, self.lines[node.lineno - 1].strip()))

    def polarities(self, node, negative=False):
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return self.polarities(node.operand, not negative)
        if isinstance(node, ast.BoolOp):
            return {polarity for value in node.values for polarity in self.polarities(value, negative)}
        return {negative} if self.checks(node) else set()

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
            self.filtered.pop(key(target), None)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for element in target.elts:
                self.bind(element, origin)

    def visit_Assign(self, node):
        self.visit(node.value)
        conditions = self.filtered.get(key(node.value), ())
        for target in node.targets:
            origin = self.origin(node.value)
            # Shell entrypoints often receive ROOT as an argv value.
            if origin == UNKNOWN and key(target) in ROOT_NAMES and 'sys.argv' in key(node.value):
                origin = REPOSITORY
            self.bind(target, origin)
            if conditions:
                self.filtered[key(target)] = conditions

    def visit_AnnAssign(self, node):
        if node.value:
            self.visit(node.value)
            conditions = self.filtered.get(key(node.value), ())
            self.bind(node.target, self.origin(node.value))
            if conditions:
                self.filtered[key(node.target)] = conditions

    def visit_FunctionDef(self, node):
        self.scan_function(node, {})

    def scan_function(self, node, arguments):
        saved = self.bindings.copy()
        filtered = self.filtered.copy()
        swallowing = self.swallowing
        self.swallowing = False
        for argument in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
            self.bindings[argument.arg] = arguments.get(argument.arg, UNKNOWN)
            self.filtered.pop(argument.arg, None)
        for statement in node.body:
            self.visit(statement)
        self.bindings = saved
        self.filtered = filtered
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
        if self.reads_or_asserts(node.body):
            for condition in self.filtered.get(key(node.iter), ()):
                self.report(condition, 'conditional-skip')
        # Directory enumeration already selects existing entries. is_file then
        # separates files from directories and does not hide a missing target.
        self.bind(node.target, self.origin(node.iter))
        for statement in (*node.body, *node.orelse):
            self.visit(statement)

    def visit_comprehension_expression(self, node):
        saved = self.bindings.copy()
        filtered = self.filtered.copy()
        conditions = []
        for generator in node.generators:
            self.visit(generator.iter)
            self.bind(generator.target, self.origin(generator.iter))
            for condition in generator.ifs:
                self.visit(condition)
                if self.checks(condition):
                    conditions.append(condition)
        for value in (node.key, node.value) if isinstance(node, ast.DictComp) else (node.elt,):
            if self.reads_or_asserts([value]):
                for condition in conditions:
                    self.report(condition, 'conditional-skip')
            self.visit(value)
        self.bindings = saved
        self.filtered = filtered
        self.filtered[key(node)] = conditions

    visit_ListComp = visit_comprehension_expression
    visit_SetComp = visit_comprehension_expression
    visit_DictComp = visit_comprehension_expression
    visit_GeneratorExp = visit_comprehension_expression

    def visit_IfExp(self, node):
        if self.checks(node.test):
            paths = self.origin(node.body) == REPOSITORY and self.origin(node.orelse) == REPOSITORY
            if paths or self.reads_or_asserts([node.body, node.orelse]):
                self.report(node, 'fallback' if paths else 'conditional-skip')
        self.generic_visit(node)

    def visit_BoolOp(self, node):
        for index, value in enumerate(node.values[:-1]):
            polarities = self.polarities(value)
            skips_missing = (False in polarities and isinstance(node.op, ast.And)
                             or True in polarities and isinstance(node.op, ast.Or))
            if skips_missing and self.reads_or_asserts(node.values[index + 1:]):
                self.report(value, 'conditional-skip')
        self.generic_visit(node)

    def visit_If(self, node):
        self.visit(node.test)
        for negative in self.polarities(node.test):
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
        filtered = self.filtered.copy()
        for statement in node.body:
            self.visit(statement)
        self.bindings = saved.copy()
        self.filtered = filtered.copy()
        for statement in node.orelse:
            self.visit(statement)
        self.bindings = saved
        self.filtered = filtered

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
    if re.search(r'\$\(\s*mktemp\b|`\s*mktemp\b|\$\{?TMPDIR\b', text):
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


def shell_control_parts(text):
    """Keep raw word spans separate from unquoted shell control operators."""
    quote = None
    escaped = comment = False
    start = index = 0
    while index < len(text):
        char = text[index]
        if comment and char != '\n':
            index += 1
            continue
        if escaped:
            escaped = False
        elif char == '\\' and quote != "'":
            escaped = True
        elif char == quote:
            quote = None
        elif char in ('"', "'") and quote is None:
            quote = char
        elif quote is None:
            if char == '#' and (index == 0 or text[index - 1].isspace()):
                comment = True
            elif char in ';&|\n':
                yield text[start:index], False, start
                operator = text[index:index + 2] if text[index:index + 2] in ('&&', '||') else char
                yield operator, True, index
                index += len(operator)
                start = index
                comment = False
                continue
        index += 1
    yield text[start:], False, start


def shell_branches(text):
    """Collect commands and their control depth in the arms of a shell if body.

    Nested control structures cannot establish an unconditional failure. This bounded token pass handles the guard forms used by the tests, without evaluating shell code or treating quoted command arguments as keywords.
    """
    commands = [[], []]
    branch = depth = 0
    connector = ''
    pending = []
    tokens = ((token, control) for part, control, _ in shell_control_parts(text)
              for token in ([part] if control else shell_tokens(part)))
    for token, control in itertools.chain(tokens, [(';', True)]):
        if not control:
            pending.append(token)
            continue
        words, pending = pending, []
        while words and words[0] in ('then', 'do', 'else', 'elif', 'fi', 'done', 'esac'):
            keyword, words = words[0], words[1:]
            if keyword in ('fi', 'done', 'esac'):
                if depth == 0:
                    return commands
                depth -= 1
                words = []
            elif keyword in ('else', 'elif') and depth == 0:
                branch = 1
        if words and words[0] in ('if', 'for', 'while', 'until', 'case'):
            depth += 1
        elif words:
            commands[branch].append((words, connector, depth))
        connector = token
    return commands


def shell_fails(commands):
    for words, connector, depth in commands:
        if depth or connector in ('&&', '||', '|', '&'):
            continue
        if words[0] in ('fail', 'fatal'):
            return True
        if words[0] in ('exit', 'return') and len(words) > 1 and re.fullmatch(r'[1-9][0-9]*', words[1]):
            return True
    return False


def shell_assertion(line):
    return bool(re.search(r'\b(?:assert\w*|check\w*|grep|diff|cmp)\b|\[\[?\s', line))


def shell_swallowed_read(lines, index, bindings, cwd):
    """Find optional read substitutions whose result reaches a visible assertion."""
    assignment = re.match(r'\s*(?:export |local )?(\w+)=(.*)', lines[index])
    if not assignment:
        return None
    for substitution in re.finditer(r'\$\(([^()]*)\)', assignment[2]):
        read = re.search(r'\b(?:cat|head|tail|sed|awk)\s+(.+?)\s*\|\|\s*(?:true\b|:(?=\s|$)|echo\b)', substitution[1])
        if not read:
            continue
        targets = shell_tokens(read[1])
        if not any(shell_origin(target, bindings, cwd) == REPOSITORY for target in targets):
            continue
        variable = assignment[1]
        end = assignment.start(2) + substitution.end()
        same_line = (part for part, control, start in shell_control_parts(lines[index]) if not control and start >= end)
        for later in itertools.chain(same_line, lines[index + 1:]):
            if re.match(r'\s*(?:export |local )?' + re.escape(variable) + r'=', later):
                break
            if re.search(r'\$\{?' + re.escape(variable) + r'\b', later) and shell_assertion(later):
                return assignment.start(2)
    return None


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
    for index, line in enumerate(masked):
        comment = shell_comment(line)
        comments[index + 1] = (comment, line.lstrip().startswith('#'))
        if comment:
            masked[index] = line[:-len(comment)]
    waivers = Waivers(comments)
    for index, raw in enumerate(masked):
        line = raw
        assignment = re.match(r'\s*(?:export |local )?([A-Za-z_][A-Za-z_0-9]*)=(.*)', line)
        if assignment:
            bindings[assignment[1]] = shell_origin(assignment[2], bindings, cwd)
        loop = re.match(r'\s*for\s+(\w+)\s+in\s+(.+?);?\s*do\b', line)
        if loop and not re.search(r'[*?]', loop[2]):
            origins = {shell_origin(token, bindings, cwd) for token in shell_tokens(loop[2].rstrip(';'))}
            bindings[loop[1]] = origins.pop() if len(origins) == 1 else UNKNOWN
        cd = re.match(r'\s*cd\s+([^;]+)', line)
        if cd:
            cwd = shell_origin(cd[1], bindings, cwd)
        swallowed = shell_swallowed_read(masked, index, bindings, cwd)
        if swallowed is not None and not waivers.waived(index + 1, swallowed, 'swallowed-read'):
            findings.append(Finding(filename, index + 1, 'swallowed-read', lines[index].strip()))
        matches = list(guard.finditer(line))
        for number, match in enumerate(matches):
            if shell_origin(match[2], bindings, cwd) != REPOSITORY:
                continue
            end = matches[number + 1].start() if number + 1 < len(matches) else len(line)
            tail = line[match.end():end]
            shape = None
            then_tail = tail
            if not re.search(r'\bthen\b', tail) and index + 1 < len(masked) and re.match(r'\s*then\b', masked[index + 1]):
                then_tail += '\n' + masked[index + 1]
            if re.search(r'\bthen\b', then_tail):
                block = then_tail.split('then', 1)[1]
                start = index + (2 if '\n' in then_tail else 1)
                present, missing = shell_branches(block + '\n' + '\n'.join(masked[start:]))
                if match[1]:
                    present, missing = missing, present
                branch_text = lambda branch: '\n'.join(' '.join(words) for words, _, _ in branch)
                if not shell_fails(missing) and evidence.search(branch_text(present)):
                    shape = 'fallback' if evidence.search(branch_text(missing)) else 'conditional-skip'
                if not shell_fails(missing) and re.search(r'\b(?:continue|return 0)\b', branch_text(missing)):
                    shape = 'conditional-skip'
            elif '&&' in tail:
                branches = tail.split('&&', 1)[1].split('||', 1)
                missing = branches[1] if len(branches) > 1 else ''
                if not match[1] and evidence.search(branches[0]) and not shell_fails(shell_branches(missing)[0]):
                    shape = 'fallback' if len(branches) > 1 and evidence.search(missing) else 'conditional-skip'
            elif match[1] and '||' in tail and evidence.search(tail.split('||', 1)[1]):
                shape = 'conditional-skip'
            elif re.search(r'\|\|\s*(?:continue|return(?:\s+0)?\b)', tail):
                shape = 'conditional-skip'
            if shape and not waivers.waived(index + 1, match.start(), shape):
                findings.append(Finding(filename, index + 1, shape, lines[index].strip()))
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
    def test_passing_handler_calls_do_not_hide_swallowed_reads(self):
        passing = ('self.assertTrue(True)', 'sys.exit(0)', 'sys.exit()', 'sys.exit(None)',
                   'sys.exit(False)', 'os._exit(0)', 'os._exit(False)',
                   'sys.exit(*[0])', 'sys.exit(*[])', 'os._exit(*[0])', 'sys.exit(256)', 'os._exit(256)',
                   'sys.exit(4294967296)', 'sys.exit(-9223372036854775808)', 'os._exit(-2147483648)',
                   'self.assertEqual(1, 1)', 'self.assertTrue(x)',
                   'self.assertFalse(False)', 'self.assertIsNone(None)',
                   'unittest.TestCase.assertEqual(self, 1, 1)', 'self.assertNotEqual(1, 2)',
                   'self.assertIn(x, values)', 'self.assertTrue(expr=True)',
                   'self.assertIsNotNone(1)', 'self.assertGreater(2, 1)',
                   'self.assertIn(1, [1])', 'self.assertAlmostEqual(1, 1)',
                   'self.assertEqual(*values)', 'self.assertEqual(**values)',
                   'self.assertIs(1, 1)')
        for call in passing:
            with self.subTest(call=call):
                source = "try:\n    (ROOT / 'a').read_text()\nexcept FileNotFoundError:\n    " + call
                self.assertEqual(['swallowed-read'], [hit.shape for hit in scan_python(source)])
        source = "if (ROOT / 'a').exists():\n    assert check()\nelse:\n    self.assertEqual(1, 1)"
        self.assertEqual(['conditional-skip'], [hit.shape for hit in scan_python(source)])

    def test_quoted_shell_operators_do_not_establish_failure(self):
        for argument in ("';'", "'&&'", "'||'", "'|'", '";"', r'\;'):
            with self.subTest(argument=argument):
                source = ('if [ -f "$ROOT/a" ]; then\n    grep guard "$ROOT/a"\nelse\n'
                          f"    printf '%s\\n' {argument} exit 1\nfi")
                self.assertEqual(['conditional-skip'], [hit.shape for hit in scan_shell(source)])
        source = ('if [ -f "$ROOT/a" ]; then\n    grep guard "$ROOT/a"\nelse\n'
                  "    printf '%s\\n' prefix';' exit 1\nfi")
        self.assertEqual(['conditional-skip'], [hit.shape for hit in scan_shell(source)])

    def test_same_line_swallowed_read_assertions(self):
        for suffix in ('; [[ "$text" != *danger* ]]', ' && [[ "$text" != *danger* ]]',
                       '; assert_contains "${text}" guard', ' || check_text "$text"'):
            with self.subTest(suffix=suffix):
                source = 'text=$(cat "$ROOT/missing" 2>/dev/null || true)' + suffix
                self.assertEqual(['swallowed-read'], [hit.shape for hit in scan_shell(source)])
        source = 'text="$(cat "$ROOT/missing" || :)"; grep guard <<< "$text"'
        self.assertEqual(['swallowed-read'], [hit.shape for hit in scan_shell(source)])

    def test_logging_is_not_explicit_failure(self):
        for logger in ('logging.error', 'logging.fatal', 'logger.error', 'logger.fail'):
            with self.subTest(logger=logger):
                source = f"try:\n    (ROOT / 'a').read_text()\nexcept FileNotFoundError:\n    {logger}('missing')"
                self.assertEqual(['swallowed-read'], [hit.shape for hit in scan_python(source)])

    def test_compound_and_filtered_assertion_controls(self):
        examples = {
            'return-or': "def check(skip):\n    p = ROOT / 'a'\n    if not p.exists() or skip:\n        return\n    assert p.read_text()",
            'continue-or': "for p in [ROOT / 'a']:\n    if not p.exists() or skip:\n        continue\n    assert p.read_text()",
            'short-circuit': "p = ROOT / 'a'\np.exists() and self.assertIn('guard', p.read_text())",
            'comprehension-assert': "[self.assertIn('guard', p.read_text()) for p in [ROOT / 'a'] if p.exists()]",
            'filtered-loop': "for p in [p for p in [ROOT / 'a'] if p.exists()]:\n    assert p.read_text()",
            'assigned-filter': "paths = [p for p in [ROOT / 'a'] if p.exists()]\nfor p in paths:\n    self.assertIn('guard', p.read_text())",
        }
        for name, source in examples.items():
            with self.subTest(control=name):
                self.assertEqual(['conditional-skip'], [hit.shape for hit in scan_python(source)])

    def test_shell_guard_and_swallowed_read_controls(self):
        examples = {
            'next-line-then': ('conditional-skip', 'if [ -f "$ROOT/a" ]\nthen\n    grep guard "$ROOT/a"\nfi'),
            'negative-or': ('conditional-skip', '[ ! -f "$ROOT/a" ] || grep guard "$ROOT/a"'),
            'conditional-failure': ('conditional-skip', 'if [ -f "$ROOT/a" ]; then\n    grep guard "$ROOT/a"\nelse\n    if [ "$strict" = yes ]; then\n        exit 1\n    fi\nfi'),
        }
        for recovery in ('true', ':', 'echo missing'):
            examples['swallowed-' + recovery] = ('swallowed-read', f'text=$(cat "$ROOT/a" 2>/dev/null || {recovery})\nassert_contains "$text" guard')
        for name, (shape, source) in examples.items():
            with self.subTest(control=name):
                self.assertEqual([shape], [hit.shape for hit in scan_shell(source)])

    def test_waiver_belongs_to_one_check(self):
        for scanner, guard, statement in ((scan_python, guard_python(), 'unrelated = 1'),
                                          (scan_shell, guard_shell(), 'unrelated=1')):
            with self.subTest(scanner=scanner.__name__, control='unrelated-inline'):
                source = statement + '  # hollow-ok: unrelated fixture\n' + guard
                self.assertEqual(1, len(scanner(source)))
            with self.subTest(scanner=scanner.__name__, control='inline-reuse'):
                source = guard + '  # hollow-ok: release relocation\n' + guard
                self.assertEqual([2], [hit.line for hit in scanner(source)])
            with self.subTest(scanner=scanner.__name__, control='same-line-reuse'):
                source = guard + '; ' + guard + '  # hollow-ok: one relocation'
                self.assertEqual(1, len(scanner(source)))

    def test_directory_creation_does_not_prove_temporary_origin(self):
        # os.mkdir(p) and p.mkdir(exist_ok=True) already passed at 778f020; retain them as provenance regressions.
        for creation in ('os.makedirs(p, exist_ok=True)', 'os.mkdir(p)', 'p.mkdir()', 'p.mkdir(exist_ok=True)'):
            with self.subTest(creation=creation):
                source = f"p = ROOT / 'fixture'\n{creation}\nif (p / 'a').exists():\n    assert (p / 'a').read_text()"
                self.assertEqual(['conditional-skip'], [hit.shape for hit in scan_python(source)])
        for creation in ('mkdir -p "$X"', 'mkdir "$X"'):
            with self.subTest(creation=creation):
                source = 'X="$ROOT/fixture"\n' + creation + '\n[ -f "$X/a" ] && grep guard "$X/a"'
                self.assertEqual(['conditional-skip'], [hit.shape for hit in scan_shell(source)])

    def test_optional_observations_are_safe(self):
        self.assertEqual(scan_python("path = ROOT / 'a'\nlabel = 'present' if path.exists() else 'absent'"), [])
        for recovery in ('true', ':', 'echo missing'):
            self.assertEqual(scan_shell(f'text=$(cat "$ROOT/a" 2>/dev/null || {recovery})\necho "$text"'), [])
        self.assertEqual(scan_shell('text=$(cat "$ROOT/a" || true)\ntext=fixture\nassert_contains "$text" guard'), [])
        self.assertEqual(scan_shell('ROOT=$(mktemp -d)\ntext=$(cat "$ROOT/a" || true)\nassert_contains "$text" guard'), [])
        self.assertEqual(scan_shell('X="$TMPDIR/fixture"\ntext=$(cat "$X/a" || true)\nassert_contains "$text" guard'), [])
        self.assertEqual(scan_shell('code=$(sed -n "1p" "$ROOT/a"); echo "$code" | grep guard || true'), [])
        for assignment in ('text=$(cat "$ROOT/a" || true)', 'text="$(cat "$ROOT/a" || true)"'):
            for suffix in ('; echo "$text"', '; text=fixture; [[ "$text" != *danger* ]]',
                           ' && text=fixture; assert_contains "$text" guard'):
                with self.subTest(assignment=assignment, suffix=suffix):
                    self.assertEqual(scan_shell(assignment + suffix), [])
        self.assertEqual(scan_shell('ROOT=$(mktemp -d)\ntext=$(cat "$ROOT/a" || true); [[ "$text" != *danger* ]]'), [])

    def test_explicit_failure_helpers_and_nested_shell_commands(self):
        for failure in ("self.fail('missing')", "pytest.fail('missing')", 'sys.exit(1)', 'assert False',
                        'sys.exit(-1)', 'sys.exit(status)', "sys.exit('missing')", 'sys.exit(True)', 'sys.exit(257)',
                        'sys.exit(9223372036854775807)', 'sys.exit(9223372036854775808)', 'sys.exit(-9223372036854775809)',
                        'sys.exit(-9223372036854776064)', 'os._exit(2147483648)', 'os._exit(-2147483649)',
                        'os._exit(-2147483904)',
                        'os._exit(1)', 'os._exit()', 'os._exit(None)',
                        "self.assertTrue(False, 'missing')", 'self.assertFalse(True)',
                        'self.assertIsNone(1)', 'self.assertIsNotNone(None)',
                        'self.assertTrue(expr=False, msg=message)', 'self.assertEqual(first=1, second=0)',
                        'self.assertNotEqual(1, 1)', 'self.assertGreater(0, 1)',
                        'self.assertIn(1, [])', 'self.assertIs(None, False)', 'self.assertIsNot(None, None)',
                        "unittest.TestCase.assertEqual(self, 1, 0)", 'raise'):
            with self.subTest(failure=failure):
                self.assertEqual(scan_python("try:\n    (ROOT / 'a').read_text()\nexcept FileNotFoundError:\n    " + failure), [])
        source = 'if [ -f "$ROOT/a" ]; then\n    pass=$((pass + 1))\nelse\n    fail=$((fail + 1))\n    messages+=("missing")\n    exit 1\nfi'
        self.assertEqual(scan_shell(source), [])
        self.assertEqual(scan_shell(source.replace('; then', '\nthen')), [])
        source = 'if [ -f "$ROOT/a" ]; then\n    if [ "$strict" = yes ]; then\n        grep guard "$ROOT/a"\n    fi\nfi'
        self.assertEqual(['conditional-skip'], [hit.shape for hit in scan_shell(source)])

    lint_bullet_prefix = '- Add a static test lint for repository file fallbacks, swallowed missing-file reads and conditionally skipped assertions'

    def check_lint_release_note(self, root):
        fragment = root / 'changes/unreleased/hollow-assertion-lint.md'
        changelog = root / 'CHANGELOG.md'
        self.assertTrue(fragment.is_file() or changelog.is_file(), 'Missing both the hollow-assertion lint fragment and CHANGELOG.md')
        # hollow-ok: The release step moves the fragment into CHANGELOG.md. Existence and all three text checks remain mandatory.
        path = fragment if fragment.exists() else changelog
        source = path.read_text()
        if path == changelog:
            # Keep indented continuation lines with their bullet.
            bullets = [item for item in re.split(r'\n(?=\S)', source) if item.startswith(self.lint_bullet_prefix)]
            self.assertEqual(len(bullets), 1, 'Expected exactly one hollow-assertion lint bullet in CHANGELOG.md')
            source = bullets[0]
        self.assertIn('Validation:', source)
        validation = source.split('Validation:', 1)[1]
        self.assertNotRegex(validation.lower(), r'pending|full.suite|hosted|publication boundary|source inventory|git snapshot')
        self.assertIn('no resync', source.lower())
        self.assertIn('tests and contributor docs only', source.lower())

    def test_fragment_describes_focused_validation_and_upgrade(self):
        self.check_lint_release_note(ROOT)

    released_bullet = lint_bullet_prefix + '. Upgrade requires no resync (tests and contributor docs only). Validation: focused checks passed.'

    def check_temporary_release_notes(self, *bullets):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            if bullets:
                (root / 'CHANGELOG.md').write_text('\n\n'.join(bullets))
            self.check_lint_release_note(root)

    def test_released_lint_bullet(self):
        self.check_temporary_release_notes('- Earlier change.', self.released_bullet, '- Later change. Validation: hosted.')

    def test_missing_lint_release_notes(self):
        with self.assertRaisesRegex(AssertionError, 'Missing both the hollow-assertion lint fragment and CHANGELOG'):
            self.check_temporary_release_notes()

    def test_missing_lint_bullet(self):
        with self.assertRaisesRegex(AssertionError, 'Expected exactly one hollow-assertion lint bullet'):
            self.check_temporary_release_notes('- Unrelated change.')

    def test_released_lint_bullet_requires_no_resync(self):
        with self.assertRaisesRegex(AssertionError, "'no resync' not found"):
            self.check_temporary_release_notes(self.released_bullet.replace('no resync', ''), '- Another change needs no resync.')

    def test_duplicate_lint_bullets(self):
        with self.assertRaisesRegex(AssertionError, 'Expected exactly one hollow-assertion lint bullet'):
            self.check_temporary_release_notes(self.released_bullet, self.released_bullet)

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
        fixture = "fixture = Path(tempfile.mkdtemp()) / 'fixture'\nfixture.mkdir()\nif (fixture / 'a').exists():\n    assert (fixture / 'a').read_text()"
        self.assertEqual(scan_python(fixture), [])
        self.assertEqual(scan_python(fixture.replace('fixture.mkdir()\n', '')), [])
        for prefix in ('ROOT=$(mktemp -d)', 'ROOT="$TMPDIR/fixture"', 'TMP=$(mktemp -d)\nROOT="$TMP/repo"'):
            self.assertEqual(scan_shell(prefix + '\n' + guard_shell()), [])
        self.assertEqual(scan_shell('FIXTURE="$TMPDIR/fixture"\nmkdir "$FIXTURE"\n' + guard_shell().replace('$ROOT', '$FIXTURE')), [])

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
