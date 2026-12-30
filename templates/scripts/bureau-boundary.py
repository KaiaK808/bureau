#!/usr/bin/env python3
"""Command and publication boundaries; persistent remote changes are a backstop, not containment."""
import argparse
from collections import Counter
from contextlib import contextmanager, nullcontext
import hashlib
import importlib.util
import fcntl
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import stat
import shlex
import subprocess
import sys
import time
import tempfile

SHA = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})\Z')
REPORT_PATHS = 20
REPORT_BYTES = 8192
INITIAL_FETCH_SECONDS = 600
INCREMENTAL_FETCH_SECONDS = 120
HISTORY_RETENTION_SECONDS = 24 * 60 * 60
HISTORY_LIMITS = {'initial_fetch_seconds': (INITIAL_FETCH_SECONDS, 30, 7200),
                  'incremental_fetch_seconds': (INCREMENTAL_FETCH_SECONDS, 10, 1800),
                  'read_seconds': (INCREMENTAL_FETCH_SECONDS, 10, 1800)}

# Boundary outcomes only, not arbitrary process exits. bool is never an int here.
BLOCKED_CODES = frozenset((0, 18, 19, 20, 24, 25))
UNTRUSTED_HOST_PREFIXES = ('HERDR_',)
DOTENV_NAMES = ('LINEAR_API_KEY', 'TELEGRAM_BOT_TOKEN', 'TELEGRAM_ALERT_CHAT_ID')
GITHUB_TOKEN_NAMES = ('GH_TOKEN', 'GITHUB_TOKEN', 'GH_ENTERPRISE_TOKEN', 'GITHUB_ENTERPRISE_TOKEN')
COUNTED_CONFIG = re.compile(r'GIT_CONFIG_(?:COUNT|(?:KEY|VALUE)_[0-9]+)')
GIT_HARDENING = dict(GIT_CONFIG_SYSTEM=os.devnull, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1',
                     GIT_NO_REPLACE_OBJECTS='1', GIT_NO_LAZY_FETCH='1')
HISTORY_HARDENING = ('GIT_GRAFT_FILE', 'GIT_REPLACE_REF_BASE')


def protected_policy():
    spec = importlib.util.spec_from_file_location('bureau_protected_policy',
                                                 Path(__file__).with_name('bureau-review-config.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def authorized_protected_paths(repo, head):
    # Only a future trusted, head-bound operator authorization may change this.
    return frozenset()


# Only named operations and the fixed internal helpers below are approved.
# Aliases and unapproved external git-* commands fail closed.
COMMANDS = frozenset('add am apply archive bisect blame branch bundle cat-file check-attr check-ignore check-mailmap check-ref-format checkout checkout-index cherry cherry-pick clean clone column commit commit-tree config count-objects credential describe diff diff-files diff-index diff-tree difftool fetch fmt-merge-msg for-each-ref format-patch fsck gc get-tar-commit-id grep hash-object help init log ls-files ls-remote ls-tree maintenance merge merge-base merge-file merge-index merge-tree mktag mktree mv name-rev notes pack-objects pack-redundant pack-refs patch-id prune prune-packed pull range-diff read-tree rebase reflog remote repack rerere reset restore rev-list rev-parse revert rm shortlog show show-branch show-index show-ref sparse-checkout stash status stripspace submodule symbolic-ref tag unpack-file unpack-objects update-index update-ref update-server-info var verify-commit verify-pack verify-tag version whatchanged worktree write-tree'.split())
VALUES = ('-C', '-c', '--git-dir', '--work-tree', '--namespace', '--super-prefix', '--config-env', '--attr-source', '--shallow-file')
FLAGS = frozenset(('-p', '-P', '--paginate', '--no-pager', '--bare', '--no-replace-objects', '--literal-pathspecs', '--no-literal-pathspecs', '--glob-pathspecs', '--noglob-pathspecs', '--icase-pathspecs', '--no-optional-locks', '--no-lazy-fetch', '--no-advice'))
# Pack-transfer traces invoke index-pack, pack-objects and rev-list through
# plain git. Other Git versions split out fetch-pack/unpack-objects. HTTP
# helpers also speak a write protocol, so their stdin needs a separate gate.
INTERNAL_COMMANDS = frozenset(('exec-path', 'index-pack', 'fetch-pack', 'upload-pack',
                               'remote-http', 'remote-https', 'submodule--helper', 'sh-i18n--envsubst'))
DENIAL_OPERATIONS = COMMANDS | INTERNAL_COMMANDS | {'push', 'gh'}
REMOTE_READ_OPTIONS = frozenset('verbosity progress depth deepen-since deepen-not deepen-relative followtags check-connectivity cloning update-shallow updateshallow rejectshallow from-promisor no-dependents connectivity-check family server-option filter object-format refetch'.split())


class BoundaryError(Exception):
    def __init__(self, code, message, fatal=True):
        self.code = code
        self.fatal = fatal
        super().__init__(message)


def decode_json(raw, code=18):
    # Hostile JSON can exhaust decoder recursion or memory, not just syntax.
    # Keep every decode on the same exit/latch protocol without exposing input.
    try:
        def unique(pairs):
            value = {}
            for key, item in pairs:
                if key in value: raise ValueError('duplicate field')
                value[key] = item
            return value
        return json.loads(raw, object_pairs_hook=unique)
    except Exception as exc:
        raise BoundaryError(code, 'Invalid boundary JSON response or snapshot') from exc


def read_json(path, code):
    try:
        raw = Path(path).read_text(encoding='utf-8')
    except Exception as exc:
        raise BoundaryError(code, 'Boundary state unreadable') from exc
    return decode_json(raw, code)


def require(valid, code):
    if not valid: raise BoundaryError(code, 'Invalid persisted boundary state')


def text(value):
    return type(value) is str and bool(value) and not any(ord(c) < 32 or ord(c) == 127 or
                                                        0xd800 <= ord(c) <= 0xdfff for c in value)


def sha(value):
    return type(value) is str and SHA.fullmatch(value) is not None


def parse_git(args, locations=None):
    """Consume supported globals exactly; ambiguity is a denial, never a guess."""
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in VALUES:
            if i + 1 >= len(args): return 'unknown', []
            if locations is not None and arg in ('-C', '--git-dir'):
                locations.extend(args[i:i + 2])
            i += 2
        elif any(arg.startswith(option + '=') for option in VALUES if option.startswith('--')):
            if locations is not None and arg.startswith('--git-dir='): locations.append(arg)
            i += 1
        elif arg in FLAGS:
            if locations is not None and arg == '--bare': locations.append(arg)
            i += 1
        elif arg == '--exec-path': return 'exec-path', args[i + 1:]
        elif arg in ('--version', '-v'): return 'version', args[i + 1:]
        elif arg in ('--help', '-h'): return 'help', args[i + 1:]
        elif arg.startswith('-'): return 'unknown', []
        else: return arg, args[i + 1:]
    return 'help', []


def without_names(environ, names):
    return {key: value for key, value in environ.items()
            if key not in names and key not in ('BASH_ENV', 'ENV')
            and not key.startswith(UNTRUSTED_HOST_PREFIXES)}


def config_env(environ=None):
    # Strip names only so token copies in configuration (such as HTTP headers)
    # survive. These fixed reads inspect settings without running branch code.
    # With include.path, insteadOf and pushurl active, GIT_TRACE2_EVENT showed
    # no child process for remote get-url --push --all origin.
    return without_names(os.environ if environ is None else environ, DOTENV_NAMES + GITHUB_TOKEN_NAMES)


def process_env(command=(), environ=None):
    # Default to local Git. Only the agent shim, pinned transports and gh
    # can select a remote command.
    environ = os.environ if environ is None else environ
    names = DOTENV_NAMES
    operation, args = parse_git(command[1:])
    remote = operation in ('push', 'fetch', 'pull', 'ls-remote', 'clone', 'fetch-pack', 'remote-http', 'remote-https')
    if operation in ('remote', 'submodule', 'submodule--helper'):
        # A local operation can have a remote-looking operand (e.g. a
        # remote named "update"). Classify the subcommand, never the name.
        sub = next((arg for arg in args if not arg.startswith('-')), '')
        if operation == 'remote':
            remote = (sub in ('update', 'prune')
                      or (sub == 'show' and any(not arg.startswith('-') for arg in args[args.index(sub) + 1:])
                          and not any(short_option(arg, 'n') for arg in args))
                      or (sub == 'add' and any(short_option(arg, 'f', 'tm') or long_option(arg, '--fetch') for arg in args))
                      or (sub == 'set-head' and any(short_option(arg, 'a') or long_option(arg, '--auto') for arg in args)))
        else:
            remote = sub in ('add', 'clone', 'update')
    elif operation == 'archive':
        remote, _ = archive_options(args)
    if not remote and not (command and os.path.basename(command[0]) == 'gh'):
        names += GITHUB_TOKEN_NAMES
    values = [environ.get(name, '') for name in names]
    long_secrets = [value for value in values if len(value) >= 6]
    short_secrets = {value for value in values if 0 < len(value) < 6}
    filtered = {key: value for key, value in without_names(environ, names).items()
                if value not in short_secrets and not any(secret in value for secret in long_secrets)}
    # Git rejects a count with a missing key or value. Drop the whole set
    # if filtering removed any member, including the count itself.
    if any(COUNTED_CONFIG.fullmatch(key) for key in environ.keys() - filtered.keys()):
        filtered = {key: value for key, value in filtered.items() if not COUNTED_CONFIG.fullmatch(key)}
    return filtered


def context_env(command, environ):
    # Restore only the boundary's own public constants and paths. Operator
    # settings must still pass the secret filter even when a value is short.
    env = process_env(command, environ)
    env.update(GIT_HARDENING)
    env.update((key, environ[key]) for key in HISTORY_HARDENING if key in environ)
    return env


def atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_name(path.name + '.' + str(os.getpid()))
    with temp.open('w') as out:
        os.chmod(temp, 0o600)
        json.dump(value, out)
        out.flush(); os.fsync(out.fileno())
    temp.replace(path)
    fd = os.open(path.parent, os.O_RDONLY)
    try: os.fsync(fd)
    finally: os.close(fd)


def append(path, value):
    data = (json.dumps(value, sort_keys=True) + '\n').encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        if os.write(fd, data) != len(data): raise OSError('short boundary event write')
        os.fsync(fd)
    finally: os.close(fd)


def command_transport(value):
    # Helper protocols (including ext and fd) can execute arbitrary programs.
    return bool(re.match(r'^[A-Za-z][A-Za-z0-9+.-]*::', value))


def short_option(arg, flag, takes_value=''):
    if not arg.startswith('-') or arg.startswith('--'): return False
    for letter in arg[1:]:
        if letter == flag: return True
        if letter in takes_value: break  # The rest of the cluster is its argument.
    return False


def long_option(arg, *names):
    # Git accepts unambiguous long-option abbreviations too.
    option = arg.split('=', 1)[0]
    return option.startswith('--') and len(option) > 2 and any(name.startswith(option) for name in names)


def archive_options(args):
    # Git 2.50.1 takes only full long names before passing unknown options to the archive parser.
    remote = has_exec = archive_value = False
    args_iter = iter(args)
    for arg in args_iter:
        # A first-pass option consumes its value below, even when it spells a separator.
        if arg in ('--', '--end-of-options'): break
        name, attached, value = arg.partition('=')
        if name in ('--remote', '--exec', '--output') or arg == '-o':
            if not attached: value = next(args_iter, None)
            if name == '--remote': remote = bool(value)
            if name == '--exec': has_exec = True  # Never clear a denial on --no-exec.
        elif name == '--no-remote':
            remote = False
        elif name in ('--no-output', '--no-exec') or arg.startswith('-o'):
            continue
        else:
            # Deny abbreviated --exec unless it is a second-pass value such as --mtime --e=<timestamp>.
            if not archive_value and long_option(arg, '--exec'): has_exec = True
            archive_value = not archive_value and not attached and long_option(
                arg, '--format', '--prefix', '--add-file', '--add-virtual-file', '--mtime')
    return remote, has_exec


def remote_read_helper(command, deny, env=None):
    """Relay only the remote-helper read protocol, including upload-pack streams."""
    if env is None: env = process_env(command)
    child = subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
    incoming = os.fdopen(os.dup(sys.stdin.fileno()), 'rb', buffering=0)
    def response(single=False):
        while True:
            line = child.stdout.readline()
            if line:
                sys.stdout.buffer.write(line); sys.stdout.buffer.flush()
            if single or not line or line == b'\n': return line
    try:
        fetching = False
        while True:
            line = incoming.readline()
            if not line: break
            words = line.rstrip(b'\n').split(b' ')
            kind = words[0]
            valid = line.endswith(b'\n') and (
                words in ([b'capabilities'], [b'list']) or
                (kind == b'option' and len(words) >= 3 and words[1].decode('ascii', 'replace') in REMOTE_READ_OPTIONS) or
                (kind == b'fetch' and len(words) == 3 and SHA.fullmatch(words[1].decode('ascii', 'replace'))) or
                (kind in (b'connect', b'stateless-connect') and words[1:] == [b'git-upload-pack']) or
                line == b'\n')
            if not valid or (fetching and kind not in (b'fetch', b'')): return deny()
            child.stdin.write(line); child.stdin.flush()
            if line == b'\n' and not fetching: break
            if kind == b'fetch':
                fetching = True
                continue
            if kind in (b'connect', b'stateless-connect'):
                answer = response(single=True)
                if answer == b'\n':
                    # Only an accepted upload-pack connection becomes opaque.
                    # A fallback stays in the command gate, never raw mode.
                    with selectors.DefaultSelector() as ready:
                        ready.register(incoming, selectors.EVENT_READ, child.stdin)
                        ready.register(child.stdout, selectors.EVENT_READ, sys.stdout.buffer)
                        while True:
                            for key, _ in ready.select():
                                data = os.read(key.fd, 65536)
                                if not data:
                                    if key.fileobj is child.stdout: return child.wait()
                                    ready.unregister(key.fileobj); child.stdin.close()
                                else:
                                    key.data.write(data); key.data.flush()
                elif not answer: break
            elif not response(single=kind == b'option'): break
            fetching = False
        child.stdin.close()
        return child.wait()
    except BrokenPipeError:
        return child.wait()
    finally:
        incoming.close()
        if child.poll() is None:
            child.terminate()
            try: child.wait(timeout=2)
            except subprocess.TimeoutExpired: child.kill(); child.wait()


def discovery_env(environ):
    # Of the caller's Git settings, only repository selection matters here.
    selectors = ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_OBJECT_DIRECTORY',
                 'GIT_CEILING_DIRECTORIES', 'GIT_DISCOVERY_ACROSS_FILESYSTEM')
    env = {key: value for key, value in process_env(environ=environ).items()
           if not key.startswith('GIT_') or key in selectors}
    env.update(GIT_HARDENING)
    return env


def repository_digest(real, locations, env, cwd=None):
    # Git canonicalizes the absolute common directory within the timeout.
    try:
        result = subprocess.run([real, *locations, 'rev-parse', '--path-format=absolute', '--git-common-dir'],
                                cwd=cwd, env=discovery_env(env), capture_output=True, timeout=5, check=True)
        common = result.stdout.removesuffix(b'\n')
        if os.path.isabs(common):
            return hashlib.sha256(common).hexdigest()
    except Exception:
        return None


def git_wrapper(real, events, identity, args, stage_digest=None):
    locations = []
    operation, rest = parse_git(args, locations)
    def deny():
        # Never record arbitrary arguments or destinations: they can contain credentials.
        targets = [part.split(':')[-1] for part in rest if re.fullmatch(r'\+?(?:[^\s:]*:)?refs/heads/[A-Za-z0-9_./-]+', part)]
        target = targets[-1] if targets and not targets[-1].startswith('refs/heads/-') else None
        if target is not None:
            try:
                checked = subprocess.run([real, 'check-ref-format', target], env=discovery_env(os.environ), capture_output=True, timeout=25)
                if checked.returncode: target = None
            except (OSError, subprocess.SubprocessError, ValueError, UnicodeError):
                target = None
        scope = 'unknown'
        if stage_digest and operation != 'unknown':
            current = repository_digest(real, locations, os.environ)
            if current: scope = 'stage' if current == stage_digest else 'other'
        append(events, dict(type='agent_publication_denied', operation=operation if re.fullmatch(r'[a-z][a-z-]{0,40}', operation) else 'unknown',
                            target_ref=target, repository_scope=scope, **identity))
        print('Bureau denied agent Git publication or unsupported command; human reconciliation required (25).', file=sys.stderr)
        return 25
    if operation == 'fsmonitor--daemon':
        # Claude Code starts its own watcher. Never launch a daemon that
        # outlives the stage or write denial evidence, which latches a hold.
        print('Bureau refuses the Git file-system watcher daemon.', file=sys.stderr)
        return 1
    if operation not in COMMANDS | INTERNAL_COMMANDS: return deny()
    globals_ = args[:len(args) - len(rest) - 1] if args else []
    command = [real, *args]
    env = process_env(command)
    # Only git config honors GIT_CONFIG. Ignore it in the screen so the
    # listing reflects the configuration the command reads, as in pin().
    screen_env = config_env(env)
    screen_env.pop('GIT_CONFIG', None)
    config = subprocess.run([real, *globals_, 'config', '--null', '--list'],
                            env=screen_env, capture_output=True, text=True, timeout=25)
    if config.returncode: return deny()
    rows = [row.partition('\n') for row in config.stdout.split('\0') if row]
    for key, _, value in rows:
        key = key.lower()
        if key in ('core.sshcommand', 'core.gitproxy', 'uploadpack.packobjectshook') or re.fullmatch(r'remote\..*\.(uploadpack|receivepack|vcs|proxy)', key):
            return deny()
        if (re.fullmatch(r'remote\..*\.(url|pushurl)', key) or key.startswith('url.')) and command_transport(value):
            return deny()
        if key.startswith('url.') and command_transport(key[4:].rsplit('.', 1)[0]): return deny()
    # Claude Code runs its own background git with GIT_SSH_COMMAND=false (any
    # SSH connection runs false and fails) and an empty GIT_PROXY_COMMAND (no
    # proxy command); it blocks transports with GIT_ALLOW_PROTOCOL=/. Exactly
    # these values pass through unchanged; any other override fails closed.
    inert = {'GIT_SSH_COMMAND': ('false',), 'GIT_PROXY_COMMAND': ('',)}
    if any((name.startswith('GIT_SSH') or name == 'GIT_PROXY_COMMAND') and value not in inert.get(name, ())
           for name, value in os.environ.items()):
        return deny()
    if any(command_transport(arg) for arg in rest): return deny()
    if operation in ('clone', 'fetch', 'pull', 'ls-remote', 'fetch-pack') and any(
            long_option(arg, '--upload-pack', '--exec') or arg.startswith('-u') for arg in rest):
        return deny()
    if operation == 'archive':
        remote, has_exec = archive_options(rest)
        if has_exec: return deny()
        if not remote:
            # No protocol matches '/'. Even if Git sees a remote here, it cannot start a helper.
            env['GIT_ALLOW_PROTOCOL'] = '/'
    if operation == 'clone' and any(arg.startswith('-c') or long_option(arg, '--config') for arg in rest): return deny()
    if operation == 'upload-pack':
        # This server helper reads a local repository only; no remote service
        # selection or command override is accepted.
        options = rest[:-1]
        # Git itself resolves the repository after its global -C options.
        # upload-pack never interprets this positional path as a transport.
        if (not rest or rest[-1].startswith('-') or re.match(r'^[A-Za-z][A-Za-z0-9+.-]*://', rest[-1]) or
                any(arg not in ('--strict', '--stateless-rpc', '--advertise-refs', '--') and
                    not re.fullmatch(r'--timeout=[0-9]+', arg) for arg in options)):
            return deny()
    if operation in ('remote-http', 'remote-https'):
        if len(rest) != 2 or not re.match(r'https?://', rest[1]): return deny()
    # These apply to agent Git only. The parent shell retains its own hooks,
    # credential policy and executable search path.
    # Empty alternateRefsCommand tries an empty executable; this fixed shell
    # no-op ignores the appended alternate path and runs no configured program.
    settings = ['-c', 'core.hooksPath=' + str(Path(events).parent / 'empty-hooks'),
                '-c', 'core.fsmonitor=false', '-c', 'core.alternateRefsCommand=:; :',
                '-c', 'protocol.allow=never']
    protocols = {'file', 'http', 'https', 'git', 'ssh'}
    protocols.update(key.split('.')[1] for key, _, _ in rows if re.fullmatch(r'protocol\.[^.]+\.allow', key.lower()))
    for protocol in sorted(protocols | {'ext', 'fd'}):
        settings += ['-c', 'protocol.' + protocol + '.allow=' + ('always' if protocol in ('file', 'http', 'https', 'git', 'ssh') else 'never')]
    for key, _, _ in rows:
        if key.lower().startswith('hook.') and key.lower().endswith(('.command', '.event')):
            settings += ['-c', key.rsplit('.', 1)[0] + '.enabled=false']
    command = [real, *globals_, *settings, *args[len(globals_):]]
    if operation in ('remote-http', 'remote-https'): return remote_read_helper(command, deny, env)
    os.execve(real, command, env)


def gh_wrapper(events, identity, args):
    # Deny the entire CLI, including aliases, extensions, auth, REST and GraphQL.
    # Arguments can contain secrets, so only the fixed operation is recorded.
    append(events, dict(type='agent_github_denied', operation='gh', target_ref=None, **identity))
    print('Bureau denied agent GitHub CLI use; human reconciliation required (25).', file=sys.stderr)
    return 25


def child_environment(env, directory, stage, repository, event_file=None, stage_repo=None):
    """Resolve Git before changing PATH. Only the provider child sees this shim."""
    real = shutil.which('git', path=env.get('PATH'))
    if not real: raise BoundaryError(24, 'Git command boundary could not be established')
    real = str(Path(real).absolute())
    directory = Path(directory).resolve()
    directory.mkdir(mode=0o700, exist_ok=True)
    events = Path(event_file).resolve() if event_file else directory / 'attempts.jsonl'
    events.touch(mode=0o600)
    (events.parent / 'empty-hooks').mkdir(mode=0o700, exist_ok=True)
    # Git prepends GIT_EXEC_PATH for hooks and scripted helpers. Mirror the
    # installed helper directory here so its nested plain git still hits us.
    try:
        # Honor the filtered launch path without enabling trace destinations.
        helper_env = {key: value for key, value in process_env(environ=env).items() if not key.startswith('GIT_TRACE')}
        helper_env.update(GIT_HARDENING)
        helpers = subprocess.run([real, '--exec-path'], env=helper_env, capture_output=True, timeout=25)
    except (OSError, subprocess.SubprocessError) as exc:
        raise BoundaryError(24, 'Git helper boundary unavailable') from exc
    if helpers.returncode: raise BoundaryError(24, 'Git helper boundary unavailable')
    helper_path = os.fsdecode(helpers.stdout)
    if helper_path.endswith('\n'): helper_path = helper_path[:-1]
    for source in Path(helper_path).absolute().iterdir():
        if source.name == 'git': continue
        link = directory / source.name
        if not link.exists() and not link.is_symlink(): link.symlink_to(source)
    # Capture the executable and evidence locations in the shim, not in an
    # allow-push environment variable the agent could set.
    stage_digest = repository_digest(real, [], env, cwd=stage_repo) if stage_repo else None
    shim = directory / 'git'
    code = ('import runpy, sys; sys.dont_write_bytecode = True; '
            + 'm = runpy.run_path(' + repr(str(Path(__file__).resolve())) + '); '
            + 'sys.exit(m["git_wrapper"](' + repr(real) + ', ' + repr(str(events)) + ', '
            + repr(dict(stage=stage, repository=repository)) + ', sys.argv[1:], ' + repr(stage_digest) + '))')
    shim.write_text('#!/bin/sh\nexec ' + shlex.quote(sys.executable) + ' -I -B -c ' + shlex.quote(code) + ' "$@"\n')
    shim.chmod(0o700)
    gh = directory / 'gh'
    code = ('import runpy, sys; sys.dont_write_bytecode = True; '
            + 'm = runpy.run_path(' + repr(str(Path(__file__).resolve())) + '); '
            + 'sys.exit(m["gh_wrapper"](' + repr(str(events)) + ', '
            + repr(dict(stage=stage, repository=repository)) + ', sys.argv[1:]))')
    # Replace a possible Git helper symlink with our own child-only command.
    if gh.is_symlink(): gh.unlink()
    gh.write_text('#!/bin/sh\nexec ' + shlex.quote(sys.executable) + ' -I -B -c ' + shlex.quote(code) + ' "$@"\n')
    gh.chmod(0o700)
    # Fresh for every provider pass, after either environment filtering mode.
    # HOME and provider login directories stay with their existing owners.
    config = tempfile.mkdtemp(prefix='gh-empty-', dir=directory)
    return {**env, 'PATH': str(directory) + os.pathsep + env.get('PATH', ''), 'GIT_EXEC_PATH': str(directory),
            'GH_CONFIG_DIR': config, 'GH_PROMPT_DISABLED': '1', 'GIT_TERMINAL_PROMPT': '0'}, events


def parse_config_listing(raw):
    """Parse --null --show-origin --list, retaining the LF only for valued keys."""
    fields = raw.split(b'\0')
    if fields.pop() or len(fields) % 2:
        raise BoundaryError(24, 'Invalid Git configuration listing')
    rows = []
    for i in range(0, len(fields), 2):
        origin, entry = fields[i:i + 2]
        key, separator, value = entry.partition(b'\n')
        if not origin or not key:
            raise BoundaryError(24, 'Invalid Git configuration listing')
        rows.append((origin, key, separator + value))
    return rows


def write_git_config(path, entries):
    """Write Git's quoted config syntax; credential values never enter argv."""
    def quote(value, subsection=False):
        escaped = value.replace('\\', '\\\\').replace('"', '\\"')
        # Subsection names only interpret escaped quotes and backslashes.
        if subsection:
            if '\n' in value: raise BoundaryError(24, 'Invalid pinned Git subsection')
        else:
            escaped = escaped.replace('\n', '\\n').replace('\t', '\\t').replace('\b', '\\b')
        return '"' + escaped + '"'
    with path.open('w') as out:
        os.chmod(path, 0o600)
        for key, value in entries:
            section, _, tail = key.partition('.')
            subsection, dot, name = tail.rpartition('.')
            if not dot: name = tail
            if not re.fullmatch(r'[A-Za-z0-9-]+', section) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9-]*', name):
                raise BoundaryError(24, 'Invalid pinned Git configuration key')
            out.write('[' + section + (' ' + quote(subsection, True) if dot else '') + ']\n\t' + name + ' = ' + quote(value) + '\n')


class Boundary:
    def __init__(self, repo, state, config=None, operation_base='', agent_temp_dirs=(), owner_pid=None):
        self.repo, self.state = Path(repo).resolve(), Path(state)
        self.import_root = Path(os.path.abspath(repo))
        self.config = config
        self.operation_base = operation_base
        self.agent_temp_dirs = agent_temp_dirs
        self.owner_pid = os.getppid() if owner_pid is None else owner_pid
        require(type(self.owner_pid) is int and self.owner_pid > 0, 24)
        self.git = shutil.which('git')
        if not self.git: raise BoundaryError(24, 'Git boundary unavailable')

    def run(self, *args, code=24, env=None, raw=False):
        try:
            p = subprocess.run([self.git, '-C', str(self.repo), *args], env=process_env() if env is None else env,
                               capture_output=True, text=not raw, timeout=25)
        except (OSError, subprocess.SubprocessError, ValueError, UnicodeError) as exc:
            raise BoundaryError(code, 'Boundary Git operation unavailable') from exc
        if p.returncode: raise BoundaryError(code, 'Boundary Git operation failed')
        return p.stdout if raw else p.stdout.strip()

    def valid_ref(self, value, code):
        require(text(value) and value.startswith('refs/heads/'), code)
        try: self.ref(value[len('refs/heads/'):])
        except BoundaryError as exc: raise BoundaryError(code, 'Invalid persisted boundary ref') from exc

    def valid_tips(self, value, refs, code, missing=True):
        require(type(value) is dict and set(value) == set(refs), code)
        require(all(sha(tip) or (missing and tip is None) for tip in value.values()), code)
        require(len({len(tip) for tip in value.values() if tip is not None}) <= 1, code)

    def valid_pull(self, value, number, code=18):
        fields = {'number', 'state', 'headRefOid', 'headRefName', 'baseRefName', 'mergeCommit'}
        require(type(value) is dict and set(value) == fields, code)
        require(type(value['number']) is int and value['number'] > 0 and value['number'] == number, code)
        require(type(value['state']) is str and value['state'] in ('OPEN', 'CLOSED', 'MERGED') and
                sha(value['headRefOid']), code)
        for key in ('headRefName', 'baseRefName'):
            require(type(value[key]) is str, code)
            self.valid_ref('refs/heads/' + value[key], code)
        merge = value['mergeCommit']
        require(merge is None or (type(merge) is dict and set(merge) == {'oid'} and sha(merge['oid'])), code)
        require((value['state'] == 'MERGED') == (merge is not None), code)

    def valid_pin(self, pin):
        code = 24
        require(type(pin) is dict and type(pin.get('blocked')) is int and pin['blocked'] in BLOCKED_CODES, code)
        if set(pin) == {'blocked'}:
            require(pin['blocked'] != 0, code)
            return
        fields = {'blocked', 'repository', 'destination', 'ticket', 'protected', 'hooks_mode',
                  'operator_hooks', 'transport_config', 'tips'}
        require(fields <= set(pin) and set(pin) <= fields | {'askpass_env', 'pr', 'github_repository', 'pr_target', 'paths', 'history_limits'}, code)
        # A pin from before askpass pinning, or one with a malformed helper
        # record, needs a fresh stage; the named error says so.
        self.pinned_askpass(pin)
        if 'history_limits' in pin:
            limits = pin['history_limits']
            require(type(limits) is dict and set(limits) == set(HISTORY_LIMITS), code)
            for key, (_, low, high) in HISTORY_LIMITS.items():
                require(type(limits[key]) is int and low <= limits[key] <= high, code)
        require(type(pin['repository']) is str and re.fullmatch(r'[0-9a-f]{64}', pin['repository']) is not None, code)
        require(text(pin['destination']) and not pin['destination'].startswith('-'), code)
        require(text(pin['operator_hooks']) and Path(pin['operator_hooks']).is_absolute(), code)
        require(type(pin['hooks_mode']) is str and pin['hooks_mode'] in ('off', 'on', 'operator'), code)
        require(type(pin['protected']) is list and bool(pin['protected']) and
                all(type(ref) is str for ref in pin['protected']), code)
        require(pin['protected'] == sorted(set(pin['protected'])), code)
        for ref in pin['protected']: self.valid_ref(ref, code)
        if pin['ticket'] is not None: self.valid_ref(pin['ticket'], code)
        require(pin['ticket'] not in pin['protected'], code)
        config = pin['transport_config']
        require(type(config) is str and not any(0xd800 <= ord(c) <= 0xdfff for c in config), code)
        for row in config.split('\0'):
            if not row: continue
            key = row.partition('\n')[0]
            section, _, tail = key.partition('.')
            subsection, dot, name = tail.rpartition('.')
            if not dot: name = tail
            require(re.fullmatch(r'[A-Za-z0-9-]+', section) is not None and
                    re.fullmatch(r'[A-Za-z][A-Za-z0-9-]*', name) is not None and '\n' not in subsection, code)
        refs = pin['protected'] + ([pin['ticket']] if pin['ticket'] else [])
        self.valid_tips(pin['tips'], refs, 18)
        require(all(pin['tips'][ref] is not None for ref in pin['protected']), 18)
        require(('pr' in pin) == ('github_repository' in pin), 18)
        if 'pr' in pin:
            require(type(pin['pr']) is int and pin['pr'] > 0 and pin['ticket'] is not None, 18)
            require(type(pin['github_repository']) is str and
                    re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', pin['github_repository']) is not None, 18)
        if 'pr_target' in pin:
            require('pr' in pin and type(pin['pr_target']) is str, 18)
            self.valid_ref('refs/heads/' + pin['pr_target'], 18)
            require('refs/heads/' + pin['pr_target'] in pin['protected'], 18)
        if 'paths' in pin:
            paths = pin['paths']
            require(type(paths) is dict and set(paths) ==
                    {'base', 'imports', 'start', 'excluded', 'reconciled', 'baseline', 'pending', 'validated'}, 24)
            require(sha(paths['base']) and sha(paths['start']), 24)
            for key in ('excluded', 'reconciled'):
                require(type(paths[key]) is list and all(sha(item) for item in paths[key]), 24)
            for key in ('imports', 'pending'):
                require(type(paths[key]) is list and all(text(item) for item in paths[key]) and
                        paths[key] == sorted(set(paths[key])), 24)
            require(type(paths['baseline']) is dict and all(type(k) is str and text(v)
                    for k, v in paths['baseline'].items()), 24)
            require(paths['validated'] is None or sha(paths['validated']), 24)

    def load_pin(self):
        pin = read_json(self.state, 24)
        # A recognisable human hold wins even when another field is damaged.
        if type(pin) is dict and type(pin.get('blocked')) is int and pin['blocked'] == 25:
            raise BoundaryError(25, 'Publication boundary is held; prepare a fresh stage')
        self.valid_pin(pin)
        if pin['blocked']:
            raise BoundaryError(pin['blocked'], 'Publication boundary is held; prepare a fresh stage')
        require(pin['repository'] == self.identity(), 24)
        return pin

    def valid_snapshot(self, saved, pin):
        fields = {'repository', 'before', 'pr', 'head', 'stage'}
        legacy = fields - {'pr'}
        completion = {'end_head', 'base_tips', 'stage_commits'}
        # The original writer omitted both PR fields for these two shapes only.
        if type(saved) is dict and 'pr' not in pin and set(saved) in (legacy, legacy | completion):
            saved['pr'] = None
            if 'end_head' in saved: saved['end_pr'] = None
        require(type(saved) is dict and fields <= set(saved) and
                set(saved) <= fields | {'end_pr', 'end_head', 'base_tips', 'stage_commits'}, 18)
        require(type(saved['repository']) is str and saved['repository'] == pin['repository'], 24)
        require(sha(saved['head']) and text(saved['stage']), 18)
        self.valid_tips(saved['before'], pin['tips'], 18)
        require(all(saved['before'][ref] is not None for ref in pin['protected']), 18)
        pull = saved['pr']
        if 'pr' in pin:
            self.valid_pull(pull, pin['pr'])
            require(pull['state'] == 'OPEN' and 'refs/heads/' + pull['headRefName'] == pin['ticket'] and
                    pull['baseRefName'] == pin.get('pr_target'), 18)
        else: require(pull is None, 18)
        if 'end_pr' in saved:
            if 'pr' in pin: self.valid_pull(saved['end_pr'], pin['pr'])
            else: require(saved['end_pr'] is None, 18)
        require(not (set(saved) & completion) or completion <= set(saved), 18)
        if 'end_head' in saved:
            require('end_pr' in saved and sha(saved['end_head']), 18)
            self.valid_tips(saved['base_tips'], pin['protected'], 18)
            commits = saved['stage_commits']
            require(commits is None or (type(commits) is list and all(sha(item) for item in commits) and
                                       len(commits) == len(set(commits))), 18)

    def block(self, code):
        require(type(code) is int and code in BLOCKED_CODES - {0}, 24)
        try: pin = read_json(self.state, 24)
        except BoundaryError: pin = {}
        held = type(pin) is dict and type(pin.get('blocked')) is int and pin['blocked'] == 25
        try: self.valid_pin(pin)
        except Exception: pin = {}
        # Unreadable or malformed state cannot prevent an atomic failure marker.
        pin['blocked'] = 25 if held else code
        atomic(self.state, pin)
        return pin['blocked']

    def identity(self):
        top = self.run('--no-replace-objects', 'rev-parse', '--show-toplevel')
        common = str((self.repo / self.run('--no-replace-objects', 'rev-parse', '--git-common-dir')).resolve())
        if Path(top).resolve() != self.repo: raise BoundaryError(24, 'Repository identity changed')
        return hashlib.sha256((top + '\0' + common).encode()).hexdigest()

    def ref(self, branch):
        if not branch or branch.startswith('-'): raise BoundaryError(24, 'Invalid boundary branch')
        ref = 'refs/heads/' + branch
        self.run('check-ref-format', ref)
        return ref

    def askpass_roots(self):
        # Linked worktrees keep administrative files outside the checkout.
        roots = [self.repo, self.repo / '.git',
                 self.repo / self.run('rev-parse', '--git-dir'),
                 self.repo / self.run('rev-parse', '--git-common-dir')]
        primary = self.run('worktree', 'list', '--porcelain', '-z').partition('\0')[0]
        if primary.startswith('worktree '): roots.append(Path(primary[len('worktree '):]))
        roots += [Path(value) for value in self.agent_temp_dirs]
        roots += [Path('/tmp'), Path('/var/tmp'), Path(tempfile.gettempdir())]
        roots += [Path(os.environ[key]) for key in ('TMPDIR', 'TEMP', 'TMP') if os.environ.get(key)]
        return [root.resolve() for root in roots]

    def check_askpass_path(self, name, path, roots):
        try:
            absolute = Path(os.path.abspath(path))
            resolved = Path(path).resolve(strict=True)
            # Ancestor identities cover case aliases on insensitive filesystems.
            candidates = [absolute, resolved, *(parent.resolve() for parent in absolute.parents),
                          *resolved.parents]
            if any(candidate == root or root in candidate.parents or
                   (root.exists() and candidate.exists() and candidate.samefile(root))
                   for candidate in candidates for root in roots):
                raise BoundaryError(24, name + ': helper is in an agent-writable directory')
            if not resolved.is_file() or not os.access(resolved, os.X_OK):
                raise BoundaryError(24, name + ': helper must be an executable file')
        except (OSError, RuntimeError, ValueError) as exc:
            raise BoundaryError(24, name + ': helper path is unavailable') from exc
        return str(resolved)

    def capture_askpass(self, env):
        captured = {}
        roots = self.askpass_roots()
        helpers = {key: os.environ[key] for key in ('GIT_ASKPASS', 'SSH_ASKPASS') if key in os.environ}
        # Normal discovery reads both XDG and home globals in Git's order and
        # tolerates missing HOME/global files. Includes can inherit a trusted
        # scope from an untrusted file, so never follow them for this read.
        for query in (('--get-all', 'core.askPass'),
                      ('--name-only', '--get-regexp', r'^include(if)?\.')):
            result = subprocess.run([self.git, '-C', str(self.repo), 'config',
                                     '--no-includes', '--show-scope', '--null', *query],
                                    env=env, capture_output=True, text=True, timeout=25)
            if result.returncode not in (0, 1): raise BoundaryError(24, 'core.askPass: trusted configuration unavailable')
            if result.returncode == 0:
                records = result.stdout.split('\0')
                if records[-1] != '' or len(records) % 2 != 1:
                    raise BoundaryError(24, 'core.askPass: trusted configuration unreadable')
                included = set()
                for scope, value in zip(records[:-1:2], records[1::2]):
                    if scope not in ('system', 'global'): continue
                    if query[0] == '--get-all': helpers['core.askPass'] = value
                    else: included.add(scope)
                for scope in sorted(included):
                    print('core.askPass: ignoring ' + scope + ' include/includeIf files; only direct settings are trusted', file=sys.stderr)
        for name, value in helpers.items():
            # Accept a file or a PATH executable, never a shell expression.
            if not value:
                captured[name] = ''
                continue
            if os.sep in value:
                path = self.repo / value
            else:
                search = os.pathsep.join(str(self.repo / entry) for entry in os.get_exec_path())
                path = shutil.which(value, path=search)
                if path is None: raise BoundaryError(24, name + ': helper executable was not found')
            captured[name] = self.check_askpass_path(name, path, roots)
        if 'SSH_ASKPASS_REQUIRE' in os.environ:
            captured['SSH_ASKPASS_REQUIRE'] = os.environ['SSH_ASKPASS_REQUIRE']
        return self.pinned_askpass({'askpass_env': captured})

    @staticmethod
    def pinned_askpass(pin):
        helpers = pin.get('askpass_env')
        if (not isinstance(helpers, dict) or
                any(name in helpers and not isinstance(helpers[name], str)
                    for name in ('GIT_ASKPASS', 'SSH_ASKPASS', 'core.askPass')) or
                ('SSH_ASKPASS_REQUIRE' in helpers and
                 (not isinstance(helpers['SSH_ASKPASS_REQUIRE'], str) or
                  helpers['SSH_ASKPASS_REQUIRE'] not in ('never', 'prefer', 'force')))):
            raise BoundaryError(24, 'Pinned askpass configuration is stale or invalid; prepare a fresh stage')
        return helpers

    def check_askpass(self, pin):
        helpers = self.pinned_askpass(pin)
        roots = self.askpass_roots()
        for name in ('GIT_ASKPASS', 'SSH_ASKPASS', 'core.askPass'):
            path = helpers.get(name)
            if path: self.check_askpass_path(name, path, roots)

    def cleanup_history(self):
        store = self.state.with_suffix('.history')
        require(not store.is_symlink(), 24)
        if store.exists(): shutil.rmtree(store)

    def finish_session(self):
        # A stage may have changed checkout or directory since research. Remove
        # every history store it owns, retaining small boundary/evidence files.
        if self.state.parent.name != 'agent-boundaries': return 0
        for store in self.state.parent.glob('*.history'):
            if store.is_symlink() or not store.is_dir(): continue
            owner = store / 'owner.json'
            if not owner.is_file() or owner.is_symlink(): continue
            try: value = read_json(owner, 24)
            except BoundaryError: continue
            if type(value) is dict and type(value.get('pid')) is int and value['pid'] == self.owner_pid:
                try: shutil.rmtree(store)
                except OSError:
                    print('Session history cleanup incomplete; store retained for later pruning', file=sys.stderr)
        return 0

    def prune_history(self):
        # Never inspect unrelated directories or remove a live owner's store.
        if self.state.parent.name != 'agent-boundaries': return
        for store in self.state.parent.glob('*.history'):
            if store == self.state.with_suffix('.history') or store.is_symlink() or not store.is_dir(): continue
            try:
                if time.time() - store.stat().st_mtime < HISTORY_RETENTION_SECONDS: continue
                with store.with_suffix('.lock').open('a') as lock:
                    try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError: continue
                    owner = read_json(store / 'owner.json', 24) if (store / 'owner.json').exists() else {}
                    pid = owner.get('pid') if type(owner) is dict else None
                    if type(pid) is int and pid > 0:
                        try: os.kill(pid, 0)
                        except ProcessLookupError: pass
                        except PermissionError: continue
                        else: continue
                    elif owner: continue
                    shutil.rmtree(store)
            except (OSError, BoundaryError): continue

    def history_limit(self, pin, key):
        return pin.get('history_limits', {}).get(key, HISTORY_LIMITS[key][0])

    @contextmanager
    def transport_context(self, pin, history=False):
        # Preserve the shell's pinned credentials and protocol settings, while
        # excluding destination rewrites, pushurl and later agent config edits.
        # Publication needs local objects. Trusted history must never share them.
        # Ignore stage-selected temporary roots as well as Git repository locators.
        askpass = self.pinned_askpass(pin)
        store = self.state.with_suffix('.history')
        require(not store.is_symlink(), 24)
        store = store.parent.resolve() / store.name
        manager = nullcontext(str(store)) if history else tempfile.TemporaryDirectory(prefix='bureau-transport-', dir=os.environ.get('TMPDIR', '/tmp'))
        with manager as scratch:
            if history:
                common = (self.repo / os.fsdecode(self.local_read('rev-parse', '--git-common-dir')).strip()).resolve()
                location = Path(scratch).absolute()
                if location.is_relative_to(self.repo) and not location.is_relative_to(common):
                    raise BoundaryError(24, 'Private history location is inside checkout')
                for parent in (location, *location.parents):
                    require(not parent.is_symlink(), 24)
                store.mkdir(mode=0o700, parents=True, exist_ok=True)
                atomic(store / 'owner.json', dict(pid=self.owner_pid))
                # Unlink before creating: never follow a planted symlink and
                # never reuse graft bytes from an earlier call.
                grafts = store / 'empty-grafts'
                if grafts.is_symlink(): raise BoundaryError(24, 'Unsafe history graft file')
                if grafts.exists():
                    require(grafts.is_file(), 24)
                    grafts.unlink()
                with grafts.open('x') as out: os.chmod(out.fileno(), 0o600)
            gitdir = Path(scratch) / 'repo.git'
            if history and gitdir.exists(): self.check_store(gitdir)
            gitdir.mkdir(exist_ok=history)
            config = gitdir / 'config'
            entries = []
            for row in pin['transport_config'].split('\0'):
                if not row: continue
                key, _, value = row.partition('\n')
                if key.lower().startswith(('url.', 'remote.', 'include.', 'includeif.')): continue
                if key.lower() in ('core.worktree', 'extensions.worktreeconfig'): continue
                if history and (key.lower().startswith('extensions.') or key.lower() in
                                ('core.repositoryformatversion', 'core.bare', 'core.alternaterefscommand')): continue
                entries.append((key, value))
            mode = pin.get('hooks_mode', 'off')
            # An empty core.askPass prevents Git's SSH_ASKPASS fallback, so
            # explicitly select the captured helper when one was supplied.
            overrides = {'core.askPass': askpass.get('GIT_ASKPASS') or askpass.get('SSH_ASKPASS') or
                         askpass.get('core.askPass', '')}
            if mode != 'on':
                path = pin['operator_hooks'] if mode == 'operator' else os.devnull
                overrides.update({'core.hooksPath': path, 'submodule.recurse':'false',
                                  'fetch.recurseSubmodules':'false', 'push.recurseSubmodules':'no'})
                names = {row.partition('\n')[0] for row in pin['transport_config'].split('\0')}
                for key in names:
                    if key.lower().startswith('hook.') and key.lower().endswith(('.command', '.event')):
                        overrides[key.rsplit('.', 1)[0] + '.enabled'] = 'false'
                if mode == 'off':
                    events = 'applypatch-msg commit-msg fsmonitor-watchman p4-changelist p4-post-changelist p4-pre-submit p4-prepare-changelist post-applypatch post-checkout post-commit post-index-change post-merge post-receive post-rewrite post-update pre-applypatch pre-auto-gc pre-commit pre-merge-commit pre-push pre-rebase pre-receive prepare-commit-msg proc-receive push-to-checkout reference-transaction sendemail-validate update'
                    overrides.update({'hook.' + event + '.enabled':'false' for event in events.split()})
            if history:
                # These reads must not consult any checkout accelerator or hook,
                # even when shell publication explicitly enables operator hooks.
                overrides.update({'core.bare':'true', 'core.commitGraph':'false', 'core.hooksPath':os.devnull,
                                  'core.fsmonitor':'false', 'fetch.recurseSubmodules':'false',
                                  'gc.auto':'0', 'maintenance.auto':'false'})
                for key, _ in entries:
                    if key.lower().startswith('hook.') and key.lower().endswith(('.command', '.event')):
                        overrides[key.rsplit('.', 1)[0] + '.enabled'] = 'false'
                fmt = 'sha256' if any(len(sha) == 64 for sha in pin['tips'].values() if sha) else 'sha1'
                if fmt != 'sha1':
                    overrides.update({'core.repositoryformatversion':'1', 'extensions.objectFormat':fmt})
            replaced = {key.lower() for key in overrides}
            write_git_config(config, [(key, value) for key, value in entries if key.lower() not in replaced] + list(overrides.items()))
            (gitdir / 'HEAD').write_text('ref: refs/heads/bureau-unborn\n' if history else self.run('--no-replace-objects', 'rev-parse', 'HEAD') + '\n')
            (gitdir / 'refs').mkdir(exist_ok=history)
            if mode == 'on' and not history:
                (gitdir / 'hooks').symlink_to(pin['operator_hooks'], target_is_directory=True)
            if history:
                (gitdir / 'objects').mkdir(exist_ok=True)
            else:
                objects = self.run('--no-replace-objects', 'rev-parse', '--git-path', 'objects')
                (gitdir / 'objects').symlink_to((self.repo / objects).resolve(), target_is_directory=True)
            env = {k: v for k, v in os.environ.items()
                   if not k.startswith('GIT_') and k not in ('SSH_ASKPASS', 'SSH_ASKPASS_REQUIRE')}
            for key in ('GIT_ASKPASS', 'SSH_ASKPASS', 'SSH_ASKPASS_REQUIRE'):
                if key in askpass: env[key] = askpass[key]
            # Keep fixture/operator protocol restrictions, never widen them.
            for key in ('GIT_ALLOW_PROTOCOL', 'GIT_SSH', 'GIT_SSH_COMMAND', 'GIT_TERMINAL_PROMPT'):
                if key in os.environ: env[key] = os.environ[key]
            env.update(GIT_HARDENING)
            if history:
                env.update(GIT_GRAFT_FILE=str(grafts), GIT_REPLACE_REF_BASE='refs/bureau-empty-replace/')
                env['BUREAU_BOUNDARY_HISTORY_READ_SECONDS'] = str(self.history_limit(pin, 'read_seconds'))
                self.check_store(gitdir)
                yield [self.git, '--git-dir=' + str(gitdir), '--no-replace-objects', '-c', 'core.commitGraph=false'], env
            else:
                yield [self.git, '--git-dir=' + str(gitdir), '--work-tree=' + str(self.repo)], env

    def transport(self, pin, args, code, context=None, timeout=25):
        try:
            if context is not None:
                command, env = context
                # Relative credential helpers keep the pinned invocation cwd;
                # the command and environment still select the private Git store.
                command = [*command, *args]
                p = subprocess.run(command, cwd=self.repo, env=context_env(command, env),
                                   capture_output=True, text=True, timeout=timeout)
                if p.returncode: raise BoundaryError(code, 'Pinned remote operation failed')
                return p.stdout.strip()
            with self.transport_context(pin) as (command, env):
                command = [*command, *args]
                p = subprocess.run(command, cwd=self.repo, env=context_env(command, env),
                                   capture_output=True, text=True, timeout=timeout)
                if p.returncode: raise BoundaryError(code, 'Pinned remote operation failed', fatal=args[0] != 'push')
                return p.stdout.strip()
        except (OSError, subprocess.SubprocessError) as exc:
            raise BoundaryError(code, 'Pinned remote operation unavailable', fatal=args[0] != 'push') from exc

    def check_store(self, gitdir):
        # Private objects only. Never accept checkout accelerators or rewritten ancestry.
        require(not gitdir.is_symlink() and gitdir.is_dir(), 24)
        grafts = gitdir.parent / 'empty-grafts'
        require(not grafts.is_symlink() and grafts.is_file() and grafts.stat().st_size == 0, 24)
        for name in ('commondir', 'shallow', 'info/grafts', 'info/attributes', 'objects/info/alternates',
                     'objects/info/http-alternates', 'refs/replace'):
            path = gitdir / name
            require(not path.exists() and not path.is_symlink(), 24)
        for name in ('objects', 'objects/info', 'objects/pack', 'refs', 'info'):
            require(not (gitdir / name).is_symlink(), 24)
        packed = gitdir / 'packed-refs'
        if packed.exists(): require(b'refs/replace/' not in packed.read_bytes(), 24)

    @contextmanager
    def history(self, pin, tips):
        # One own-object store per session. Only remotely fetched, completely
        # validated tips become negotiation refs; imported stage objects do not.
        with self.transport_context(pin, history=True) as context:
            tips = sorted(set(tips))
            gitdir = Path(context[0][1].split('=', 1)[1])
            record = gitdir.parent / 'validated.json'
            saved = read_json(record, 24) if record.exists() else dict(destination=pin['destination'], tips=[])
            require(type(saved) is dict and set(saved) == {'destination', 'tips'} and
                    saved['destination'] == pin['destination'] and type(saved['tips']) is list and
                    all(sha(tip) for tip in saved['tips']), 24)
            missing = sorted(set(tips) - set(saved['tips']))
            if missing:
                self.transport(pin, ['fetch', '--no-tags', '--no-write-fetch-head', '--no-recurse-submodules',
                                     '--no-filter', '--', pin['destination'], *missing], 18, context=context,
                               timeout=self.history_limit(pin, 'incremental_fetch_seconds' if saved['tips'] else 'initial_fetch_seconds'))
                self.check_store(gitdir)
                require(self.history_read(context, 'rev-list', '--parents', *missing, '--').returncode == 0, 18)
                for tip in missing:
                    require(self.history_read(context, 'update-ref', 'refs/heads/validated/' + tip, tip).returncode == 0, 24)
                saved['tips'] = sorted(set(saved['tips']) | set(missing))
                atomic(record, saved)
            self.check_store(gitdir)
            yield context

    def history_read(self, context, *args, input=None):
        # A fetch uses this same transport context. Strip credentials only
        # from the local child's copy, including for the raw stage reads below.
        command, env = context
        try:
            return subprocess.run([*command, *args], cwd=Path(command[1].split('=', 1)[1]).parent,
                                  env=context_env((), env), input=input, capture_output=True,
                                  timeout=int(env['BUREAU_BOUNDARY_HISTORY_READ_SECONDS']))
        except (OSError, subprocess.SubprocessError) as exc:
            raise BoundaryError(18, 'Private boundary history unavailable') from exc

    def ancestor(self, context, old, new):
        # A complete history of new cannot contain an old commit absent from
        # this independent store. No unadvertised old-tip fetch is necessary.
        exists = self.history_read(context, 'cat-file', '--batch-check=%(objecttype)', input=(old + '\n').encode())
        if exists.returncode: raise BoundaryError(18, 'Remote ancestry unreadable')
        if exists.stdout == (old + ' missing\n').encode(): return False
        if exists.stdout != b'commit\n': raise BoundaryError(18, 'Remote ancestry unreadable')
        result = self.history_read(context, 'merge-base', '--is-ancestor', old, new)
        if result.returncode not in (0, 1): raise BoundaryError(18, 'Remote ancestry unreadable')
        return result.returncode == 0

    def import_stage_commits(self, context, *tips, trees=False):
        # Unpublished commits cannot be fetched from the remote. Copy only raw,
        # hash-checked commit bytes for evidence and validation, never checkout walks,
        # packs, graphs, grafts, shallow boundaries or alternate object stores.
        env = context_env((), context[1])
        pending, seen, roots = list(tips), set(), []
        while pending:
            sha = pending.pop()
            if sha in seen: continue
            seen.add(sha)
            present = self.history_read(context, 'cat-file', '-e', sha + '^{commit}').returncode == 0
            if present: continue
            command = [self.git, '-C', str(self.repo), '--no-replace-objects', '-c', 'core.commitGraph=false',
                       '-c', 'core.fsmonitor=false', 'cat-file', 'commit', sha]
            try:
                raw = subprocess.run(command, env=env, capture_output=True, timeout=25)
            except (OSError, subprocess.SubprocessError) as exc:
                raise BoundaryError(18, 'Stage commit unavailable') from exc
            if raw.returncode: raise BoundaryError(18, 'Stage commit unavailable')
            data = raw.stdout
            digest = hashlib.new('sha1' if len(sha) == 40 else 'sha256',
                                 b'commit ' + str(len(data)).encode() + b'\0' + data).hexdigest()
            if digest != sha: raise BoundaryError(18, 'Stage commit identity mismatch')
            stored = self.history_read(context, 'hash-object', '-t', 'commit', '-w', '--stdin', input=data)
            if stored.returncode or stored.stdout.decode().strip() != sha:
                raise BoundaryError(18, 'Stage commit import failed')
            for line in data.split(b'\n\n', 1)[0].splitlines():
                if line.startswith(b'parent '):
                    if not re.fullmatch(rb'parent (?:[0-9a-f]{40}|[0-9a-f]{64})', line):
                        raise BoundaryError(18, 'Invalid stage parent')
                    parent = line[7:].decode('ascii')
                    pending.append(parent)
        if trees:
            # Earlier provenance reads may have imported only commits. A
            # restored tip can reuse a trusted tree while its intervening
            # commits still lack trees. Walk all stage ancestry, excluding
            # only complete, credential-fetched histories, not present objects.
            roots = self.checked_history(context, 'rev-list', '--format=%T', '--no-commit-header',
                                         *tips, '--not', '--glob=refs/heads/validated/*', '--').decode().splitlines()
        # Validation needs raw trees, never rename similarity or blob filters.
        # Copy hash-checked trees into the same independent history store.
        while roots:
            oid = roots.pop()
            require(SHA.fullmatch(oid) is not None, 24)
            if self.history_read(context, 'cat-file', '-e', oid + '^{tree}').returncode == 0: continue
            raw = subprocess.run([self.git, '-C', str(self.repo), '--no-replace-objects',
                                  'cat-file', 'tree', oid], env=env, capture_output=True, timeout=25)
            require(raw.returncode == 0, 24)
            digest = hashlib.new('sha1' if len(oid) == 40 else 'sha256',
                                 b'tree ' + str(len(raw.stdout)).encode() + b'\0' + raw.stdout).hexdigest()
            require(digest == oid, 24)
            stored = self.history_read(context, 'hash-object', '-t', 'tree', '-w', '--stdin', input=raw.stdout)
            require(stored.returncode == 0 and stored.stdout.decode().strip() == oid, 24)
            rows = self.checked_history(context, 'ls-tree', '-z', oid).split(b'\0')
            roots.extend(row.split(b'\t', 1)[0].split()[2].decode() for row in rows
                         if row and row.split(b'\t', 1)[0].split()[1] == b'tree')

    def checked_history(self, context, *args, input=None):
        result = self.history_read(context, *args, input=input)
        require(result.returncode == 0, 24)
        return result.stdout

    def local_read(self, *args):
        env = {k:v for k,v in process_env().items() if not k.startswith('GIT_')}
        env.update(GIT_OPTIONAL_LOCKS='0', GIT_NO_LAZY_FETCH='1', GIT_NO_REPLACE_OBJECTS='1')
        result = subprocess.run([self.git, '-C', str(self.repo), '--no-replace-objects',
                                 '-c', 'core.fsmonitor=false', '-c', 'core.commitGraph=false', *args],
                                env=env, capture_output=True, timeout=25)
        require(result.returncode == 0, 24)
        return result.stdout

    def check_local_config(self, pin_env, pinned):
        # A filtered repository locator could put HEAD or the hooks directory
        # in a different repository from the one used for destination discovery.
        local = process_env()
        for key in ('GIT_DIR', 'GIT_COMMON_DIR', 'GIT_WORK_TREE', 'GIT_OBJECT_DIRECTORY',
                    'GIT_INDEX_FILE', 'HOME', 'XDG_CONFIG_HOME'):
            if local.get(key) != pin_env.get(key):
                raise BoundaryError(24, 'Local Git discovery differs from the publication configuration')
        # Git uses the last occurrence. Keep shadowed settings in order, even
        # when two paths happen to name the same file at preparation time.
        protected = {b'core.ignorecase', b'core.precomposeunicode', b'core.sparsecheckout',
                     b'core.sparsecheckoutcone', b'core.bare', b'core.excludesfile', b'core.worktree'}

        def protected_rows(rows):
            return [(origin, key.lower(), value) for origin, key, value in rows if key.lower() in protected]

        inventory = parse_config_listing(self.local_read('config', '--null', '--show-origin', '--list'))
        if protected_rows(pinned) != protected_rows(inventory):
            raise BoundaryError(24, 'Protected path configuration differs from the publication configuration')

    def local_paths(self, imports):
        policy = protected_policy()
        names = self.local_read('ls-files', '-z', '--cached').split(b'\0')
        names += [raw for raw in self.local_read('ls-files', '-z', '--others', '--exclude-standard').split(b'\0')
                  if raw and policy.stageable_untracked(self.repo, os.fsdecode(raw))]
        result = {}
        for raw in names:
            if not raw: continue
            name = os.fsdecode(raw)
            if not policy.sensitive(name, imports): continue
            path = self.repo / name
            # Never follow an agent-created parent symlink outside the checkout.
            unsafe_parent = False
            for parent in path.parents:
                if parent == self.repo: break
                if parent.is_symlink(): unsafe_parent = True; break
            if unsafe_parent:
                result['work:' + name] = 'symlink-parent'
                continue
            try: info = path.lstat()
            except FileNotFoundError: continue
            if stat.S_ISLNK(info.st_mode): data = os.fsencode(os.readlink(path)); mode = '120000'
            elif stat.S_ISREG(info.st_mode):
                data = path.read_bytes(); mode = '100755' if info.st_mode & 0o111 else '100644'
            else: raise BoundaryError(24, 'Protected worktree path is unreadable')
            result['work:' + name] = mode + ':' + hashlib.sha256(data).hexdigest()
        for row in self.local_read('ls-files', '--stage', '-z').split(b'\0'):
            if not row: continue
            meta, raw = row.split(b'\t', 1); name = os.fsdecode(raw)
            if policy.sensitive(name, imports):
                result['index:' + name + ':' + meta.split()[2].decode()] = meta.decode()
        return result

    def ensure_paths(self, pin, base):
        if 'paths' in pin: return
        authority = pin['tips'][self.ref(pin.get('pr_target') or base)]
        bases = {pin['tips'][ref] for ref in pin['protected']}
        with self.history(pin, bases) as context:
            repo = Path(context[0][1].split('=', 1)[1])
            try:
                env = context_env((), context[1])
                imports = sorted(set().union(*(protected_policy().imported_paths(
                    tip, repo, strict=True, import_root=self.import_root, env=env) for tip in bases)))
            except ValueError as exc:
                raise BoundaryError(24, str(exc)[:512]) from exc
        pin['paths'] = dict(base=authority, imports=imports,
                            start=self.run('--no-replace-objects', 'rev-parse', 'HEAD'),
                            excluded=sorted({tip for tip in pin['tips'].values() if tip}),
                            reconciled=[], baseline=self.local_paths(imports), pending=[], validated=None)
        self.valid_pin(pin)
        atomic(self.state, pin)

    def changed_paths(self, context, old, new, imports):
        rows = self.checked_history(context, 'diff-tree', '--no-commit-id', '-r', '--no-renames',
                                    '--name-only', '-z', old, new, '--').split(b'\0')
        policy = protected_policy()
        return sorted({os.fsdecode(row) for row in rows if row and
                       policy.sensitive(os.fsdecode(row), imports)})

    def protected_findings(self, context, head, excluded, imports, reconciled=()):
        commits = self.checked_history(context, 'rev-list', head, '--not', *excluded, '--').decode().splitlines()
        findings = []
        for commit in commits:
            if commit in reconciled: continue
            parents = self.checked_history(context, 'rev-list', '--parents', '-n', '1', commit).decode().split()[1:]
            require(bool(parents), 24)
            # Against the first parent, with rename detection off: both rename
            # endpoints, deletions, modes and types are included in raw tree changes.
            paths = self.changed_paths(context, parents[0], commit, imports)
            for parent in parents[1:]:
                paths = sorted(set(paths) & set(self.changed_paths(context, parent, commit, imports)))
            if paths: findings.append(dict(commit=commit, paths=paths))
        return findings

    @staticmethod
    def bounded_findings(findings):
        rows, count = [], sum(len(row['paths']) for row in findings)
        used = 0
        for row in findings:
            for name in row['paths']:
                item = {key:value for key,value in row.items() if key != 'paths'}
                item['paths'] = [name]
                candidate = dict(findings=rows + [item], omitted_paths=count - used - 1)
                if used >= REPORT_PATHS or len(json.dumps(candidate, ensure_ascii=True).encode()) > REPORT_BYTES - 64:
                    return json.dumps(dict(findings=rows, omitted_paths=count - used), ensure_ascii=True)
                rows.append(item); used += 1
        return json.dumps(dict(findings=rows, omitted_paths=count - used), ensure_ascii=True)

    def path_hold(self, pin, findings):
        self.block(25)
        append(self.state.with_suffix('.events.jsonl'), dict(type='protected_paths', findings=findings))
        print('Protected paths held: ' + self.bounded_findings(findings), file=sys.stderr)
        try: self.cleanup_history()
        except (OSError, BoundaryError): pass
        return 25

    def operation_sides(self, context, pin, head):
        def marker(name):
            path = self.repo / os.fsdecode(self.local_read('rev-parse', '--git-path', name)).strip()
            return path
        merging = marker('MERGE_HEAD').exists()
        rebasing = (marker('REBASE_HEAD').exists() or marker('rebase-merge').is_dir()
                    or marker('rebase-apply').is_dir())
        if not merging and not rebasing: return None
        if merging and rebasing:
            return dict(reason='Ambiguous operation: both merge and rebase markers are present')
        name = 'MERGE_HEAD' if merging else 'REBASE_HEAD'
        try: other = marker(name).read_text().strip()
        except (OSError, UnicodeError):
            return dict(reason='Ambiguous operation: ' + name + ' is missing or unreadable')
        if not sha(other):
            return dict(reason='Ambiguous operation: ' + name + ' does not identify one commit')
        paths = pin['paths']
        self.import_stage_commits(context, other, trees=True)
        # Markers identify the operation, never authority. Unpublished protected
        # edits on either side still hold, even if someone planted a marker.
        findings = self.protected_findings(context, other, paths['excluded'], paths['imports'], paths['reconciled'])
        if findings: return dict(findings=findings)
        if merging:
            if other not in paths['excluded']:
                return dict(reason='Ambiguous operation: merge target is not a pinned trusted side')
            bases = self.checked_history(context, 'merge-base', '--all', head, other).decode().splitlines()
        else:
            # A replay is a three-way application of the original commit's
            # parent to the current rebased HEAD, not its older common ancestor.
            bases = self.checked_history(context, 'rev-list', '--parents', '-n', '1', other).decode().split()[1:]
        if len(bases) != 1:
            return dict(reason=('Ambiguous operation: merge requires exactly one merge base' if merging
                                else 'Ambiguous operation: replay requires exactly one parent'))
        return dict(sides=(head, other), base=bases[0], findings=[])

    def merge_attributes(self, context, pin, names):
        # Resolve only the pinned base tree in a fresh private index. Never read
        # ticket, checkout, user, system or private-store override attributes.
        with tempfile.TemporaryDirectory(prefix='bureau-attributes-', dir=os.environ.get('TMPDIR', '/tmp')) as scratch:
            command, env = context
            trusted = (command + ['-c', 'core.attributesFile=' + os.devnull],
                       {**env, 'GIT_INDEX_FILE':str(Path(scratch) / 'index'), 'GIT_ATTR_NOSYSTEM':'1'})
            self.checked_history(trusted, 'read-tree', pin['paths']['base'])
            # check-attr renders boolean states and literal driver names such
            # as merge=set identically. Prefix explicit values in trusted
            # attribute blobs so custom names cannot impersonate those states.
            rows = self.checked_history(context, 'ls-tree', '-rz', pin['paths']['base'], '--')
            for row in rows.split(b'\0'):
                if not row: continue
                meta, name = row.split(b'\t', 1)
                mode, kind, oid = meta.split()
                if name.rsplit(b'/', 1)[-1] != b'.gitattributes' or mode not in (b'100644', b'100755'): continue
                raw = self.checked_history(context, 'cat-file', 'blob', oid.decode())
                def distinguish(match):
                    pattern, attributes = match.groups()
                    if pattern.lstrip().startswith(b'#'): return match.group()
                    return pattern + re.sub(rb'(?<!\S)merge=([^\s]+)', rb'merge=bureau-driver-\1', attributes)
                adjusted = re.sub(rb'^([ \t]*(?:"(?:[^"\\\r\n]|\\.)*"|[^ \t\r\n]+))([ \t]+[^\r\n]*)',
                                  distinguish, raw, flags=re.M)
                if adjusted != raw:
                    new = self.checked_history(context, 'hash-object', '-w', '--stdin', input=adjusted).strip()
                    self.checked_history(trusted, 'update-index', '--cacheinfo', mode.decode(), new.decode(), os.fsdecode(name))
            output = self.checked_history(trusted, 'check-attr', '--cached', '-z', '--stdin', 'merge',
                                          input=b''.join(os.fsencode(name) + b'\0' for name in names))
        fields = output.split(b'\0')
        require(fields[-1] == b'' and len(fields) == 3 * len(names) + 1, 24)
        values = {os.fsdecode(fields[i]):os.fsdecode(fields[i + 2]) for i in range(0, len(fields) - 1, 3)}
        return {name:('builtin-' + value.removeprefix('bureau-driver-') if value in ('bureau-driver-union', 'bureau-driver-binary', 'bureau-driver-text')
                      else value) for name, value in values.items()}

    def operation_local_findings(self, context, pin, head, now, local):
        dirty = {name for row in local for name in row['paths']}
        unmerged = {key[6:].rsplit(':', 1)[0] for key in now
                    if key.startswith('index:') and not key.endswith(':0')}
        dirty.update(unmerged)
        if not dirty: return local
        try: operation = self.operation_sides(context, pin, head)
        except BoundaryError as exc:
            if exc.code != 24: raise
            operation = dict(reason='Ambiguous operation: trusted sides could not be determined')
        if operation is None: return local
        if 'reason' in operation:
            return [dict(commit=head, layer='index/worktree', paths=sorted(dirty), reason=operation['reason'])]
        if operation['findings']: return local + operation['findings']
        attributes = self.merge_attributes(context, pin, sorted(dirty))
        trees = []
        for tip in (*operation['sides'], operation['base']):
            entries = {}
            for row in self.checked_history(context, 'ls-tree', '-rz', tip, '--').split(b'\0'):
                if row:
                    meta, raw = row.split(b'\t', 1)
                    mode, kind, oid = meta.decode().split()
                    entries[os.fsdecode(raw)] = (mode, oid) if kind == 'blob' else ('gitlink', oid)
            trees.append(entries)

        def blob(entry):
            mode, oid = entry
            result = self.history_read(context, 'cat-file', 'blob', oid)
            if result.returncode == 0: return result.stdout
            # Local stage trees were copied without blobs. Verify raw bytes
            # against the tree's hash before using them in a trusted merge.
            data = self.local_read('cat-file', 'blob', oid)
            digest = hashlib.new('sha1' if len(oid) == 40 else 'sha256',
                                 b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
            require(digest == oid, 24)
            return data

        rejected = []
        custom = []
        for name in sorted(dirty):
            driver = attributes[name]
            if driver not in ('builtin-union', 'builtin-binary', 'builtin-text', 'set', 'unset', 'unspecified'):
                custom.append(name); continue
            if name in unmerged:
                rejected.append(name); continue
            left, right, base = (tree.get(name) for tree in trees)
            accepted = {left, right}
            merged = None
            if (driver not in ('builtin-binary', 'unset') and left and right and base and left[0] == right[0] == base[0]
                    and left[0] in ('100644', '100755')):
                data = [blob(entry) for entry in (left, base, right)]
                if all(b'\0' not in raw for raw in data):
                    with tempfile.TemporaryDirectory(prefix='bureau-three-way-', dir=os.environ.get('TMPDIR', '/tmp')) as scratch:
                        files = [Path(scratch) / str(i) for i in range(3)]
                        for path, raw in zip(files, data): path.write_bytes(raw)
                        flags = ['--union'] if driver == 'builtin-union' else []
                        result = self.history_read(context, 'merge-file', '-p', *flags, *map(str, files))
                    if result.returncode == 0:
                        merged = result.stdout
                        oid = hashlib.new('sha1' if len(left[1]) == 40 else 'sha256',
                                          b'blob ' + str(len(merged)).encode() + b'\0' + merged).hexdigest()
                        accepted.add((left[0], oid))
            work = {None if entry is None else entry[0] + ':' + hashlib.sha256(blob(entry)).hexdigest()
                    for entry in (left, right)}
            if merged is not None: work.add(left[0] + ':' + hashlib.sha256(merged).hexdigest())
            index = now.get('index:' + name + ':0')
            staged = tuple(index.split()[:2]) if index is not None else None
            if staged not in accepted or now.get('work:' + name) not in work: rejected.append(name)
        findings = [dict(commit=head, layer='index/worktree', paths=rejected)] if rejected else []
        if custom:
            findings.append(dict(commit=head, layer='index/worktree', paths=custom,
                                 reason='Trusted merge attribute names a custom driver'))
        return findings

    def local_findings(self, paths, head, moving=False):
        now = self.local_paths(paths['imports'])
        if moving:
            # A trusted checkout/rebase can change protected HEAD content, but
            # cannot smuggle dirty protected files into the replacement baseline.
            changed = set()
            for args in (('diff', '--name-only', '-z', '--no-renames', 'HEAD', '--'),
                         ('diff', '--cached', '--name-only', '-z', '--no-renames', 'HEAD', '--')):
                changed.update(os.fsdecode(raw) for raw in self.local_read(*args).split(b'\0') if raw)
            tracked = {os.fsdecode(raw) for raw in self.local_read('ls-files', '-z', '--cached').split(b'\0') if raw}
            changed.update(key[5:] for key in now if key.startswith('work:') and key[5:] not in tracked
                           and now.get(key) != paths['baseline'].get(key))
            dirty = sorted(name for name in changed if protected_policy().sensitive(name, paths['imports']))
        else:
            dirty = sorted({key.split(':', 1)[1].rsplit(':', 1)[0] if key.startswith('index:')
                            else key.split(':', 1)[1] for key in set(now) | set(paths['baseline'])
                            if now.get(key) != paths['baseline'].get(key)})
        return now, [dict(commit=head, layer='index/worktree', paths=dirty)] if dirty else []

    def prepare_paths(self, pin):
        paths = pin['paths']
        require(not paths['pending'], 24)
        head = self.run('--no-replace-objects', 'rev-parse', 'HEAD')
        with self.history(pin, paths['excluded']) as context:
            self.import_stage_commits(context, head, trees=True)
            findings = self.protected_findings(context, head, paths['excluded'], paths['imports'], paths['reconciled'])
            try: now, local = self.local_findings(paths, head, moving=head != paths['start'])
            except (OSError, BoundaryError):
                if not findings: raise
                now, local = paths['baseline'], []
            if not findings: local = self.operation_local_findings(context, pin, head, now, local)
        findings.extend(local)
        if findings: return self.path_hold(pin, findings)
        paths.update(start=head, baseline=now, validated=None)
        atomic(self.state, pin)
        return 0

    def validate_paths(self, pin, head=None, completing=None):
        require('paths' in pin, 24)
        paths = pin['paths']
        pending = set(paths['pending'])
        if completing is not None:
            if completing not in pending:
                require(not pending and paths['validated'] is not None, 24)
                completing = None
        elif pending:
            raise BoundaryError(24, 'Protected-path validation incomplete; publication refused')
        head = head or self.run('--no-replace-objects', 'rev-parse', 'HEAD')
        authorized = authorized_protected_paths(self.repo, head)
        with self.history(pin, paths['excluded']) as context:
            self.import_stage_commits(context, head, trees=True)
            findings = self.protected_findings(context, head, paths['excluded'], paths['imports'], paths['reconciled'])
            # Explicit final-tree comparison also covers history rewrites.
            self.import_stage_commits(context, paths['start'], trees=True)
            final = self.changed_paths(context, paths['start'], head, paths['imports'])
            if final: findings.append(dict(commit=head, paths=final))
        try: now = self.local_paths(paths['imports'])
        except (OSError, BoundaryError):
            # Known hostile history must not soften into an unavailable check
            # just because another protected path cannot be inspected.
            if not findings: raise
            now = paths['baseline']
        dirty = sorted({key.split(':', 1)[1].rsplit(':', 1)[0] if key.startswith('index:')
                        else key.split(':', 1)[1] for key in set(now) | set(paths['baseline'])
                        if now.get(key) != paths['baseline'].get(key)})
        if dirty: findings.append(dict(commit=head, layer='index/worktree', paths=dirty))
        # Publication authorization can only apply to this exact candidate.
        # The independent merge scanner never consults this authorization seam.
        findings = [{**row, 'paths':[name for name in row['paths'] if name not in authorized]} for row in findings]
        findings = [row for row in findings if row['paths']]
        if findings: return self.path_hold(pin, findings)
        if completing is not None: pending.remove(completing)
        paths['pending'] = sorted(pending)
        paths['validated'] = head if not pending else None
        atomic(self.state, pin)
        return 0

    def reconciled(self, branch, base, target, before, rebase=False):
        pin = self.pin(branch, base, target)
        self.ensure_paths(pin, base)
        paths = pin['paths']; head = self.run('--no-replace-objects', 'rev-parse', 'HEAD')
        require(not paths['pending'] and sha(before), 24)
        with self.history(pin, paths['excluded']) as context:
            self.import_stage_commits(context, before, head, trees=True)
            parents = self.checked_history(context, 'rev-list', '--parents', '-n', '1', head).decode().split()[1:]
            findings = self.protected_findings(context, before, paths['excluded'], paths['imports'], paths['reconciled'])
            if rebase:
                require(self.ancestor(context, paths['base'], head), 24)
                findings.extend(self.protected_findings(context, head, [paths['base']], paths['imports']))
                invalid = self.changed_paths(context, paths['base'], head, paths['imports'])
            else:
                require(len(parents) == 2 and parents[0] == before, 24)
                if parents[1] not in paths['excluded']:
                    current = self.tips(pin, allow_missing=True)
                    rc = self.compare(pin, pin['tips'], current, 'reconciliation')
                    if rc: return rc
                    raise BoundaryError(24, 'Reconciliation parent is not a pinned base')
                changed = self.changed_paths(context, before, head, paths['imports'])
                bases = self.checked_history(context, 'merge-base', '--all', before, parents[1]).decode().splitlines()
                require(len(bases) == 1, 24)
                # Bureau's completed transaction may carry or combine base
                # lessons. Any resolver agent was checked before this commit;
                # only paths actually changed by that trusted base may advance.
                base_changes = set(self.changed_paths(context, bases[0], parents[1], paths['imports']))
                invalid = sorted(set(changed) - base_changes)
            if invalid: findings.append(dict(commit=head, paths=invalid))
        if findings: return self.path_hold(pin, findings)
        paths['reconciled'].append(head)
        paths.update(start=head, baseline=self.local_paths(paths['imports']), validated=head)
        atomic(self.state, pin)
        return 0

    def protected_report(self):
        path = self.state.with_suffix('.events.jsonl')
        if path.exists():
            for line in reversed(path.read_text(encoding='utf-8').splitlines()):
                event = decode_json(line, 24)
                if event.get('type') == 'protected_paths':
                    print(self.bounded_findings(event['findings']))
                    break
        return 0

    def publication_record(self, pin, head):
        common = (self.repo / self.run('rev-parse', '--git-common-dir')).resolve()
        key = hashlib.sha256((pin['destination'] + '\0' + str(pin['ticket']) + '\0' + head).encode()).hexdigest()
        return common / 'bureau/publications' / (key + '.json')

    def merge_check(self, branch, base, head, target=''):
        # Mandatory even without charter enrollment. Never create proof here.
        require(sha(head), 25)
        pin = self.pin(branch, base, target or base)
        pin['tips'] = self.tips(pin, allow_missing=True)
        authority = pin['tips'][self.ref(target or base)]
        record = read_json(self.publication_record(pin, head), 25)
        require(type(record) is dict and set(record) == {'version', 'head', 'base', 'ticket', 'destination'} and
                type(record['version']) is int and record['version'] == 1 and record['head'] == head and
                sha(record['base']) and record['ticket'] == pin['ticket'] and
                record['destination'] == hashlib.sha256(pin['destination'].encode()).hexdigest(), 25)
        require(pin['tips'][pin['ticket']] == head, 25)
        with self.history(pin, [authority, head]) as context:
            try:
                imports = protected_policy().imported_paths(authority, Path(context[0][1].split('=', 1)[1]),
                                                           strict=True, import_root=self.import_root,
                                                           env=context_env((), context[1]))
            except ValueError as exc:
                raise BoundaryError(24, str(exc)[:512]) from exc
            findings = self.protected_findings(context, head, [authority], imports)
            bases = self.checked_history(context, 'merge-base', '--all', authority, head).decode().splitlines()
            require(len(bases) == 1, 25)
            final = self.changed_paths(context, bases[0], head, imports)
            if final: findings.append(dict(commit=head, paths=final))
        if findings: return self.path_hold(pin, findings)
        return 0

    def tips(self, pin, allow_missing=False):
        refs = sorted(set(pin['protected'] + ([pin['ticket']] if pin['ticket'] else [])))
        output = self.transport(pin, ['ls-remote', '--refs', '--', pin['destination'], *refs], 18)
        tips = {ref: None for ref in refs}
        for line in output.splitlines():
            parts = line.split('\t')
            if len(parts) != 2 or not SHA.fullmatch(parts[0]) or parts[1] not in tips or tips[parts[1]] is not None:
                raise BoundaryError(18, 'Invalid remote boundary response')
            tips[parts[1]] = parts[0]
        if not allow_missing and any(tips[ref] is None for ref in pin['protected']): raise BoundaryError(18, 'Protected remote ref missing')
        return tips

    def pin(self, branch, base, target):
        identity = self.identity()
        protected = sorted({self.ref(base), *([self.ref(target)] if target else []),
                            *([self.ref(self.operation_base)] if self.operation_base else [])})
        ticket = self.ref(branch) if branch else None
        if ticket in protected: raise BoundaryError(24, 'Ticket branch is a protected base')
        try: self.state.lstat()
        except FileNotFoundError: existing = False
        else: existing = True
        if existing:
            pin = self.load_pin()
            if pin['repository'] != identity: raise BoundaryError(24, 'Pinned repository changed')
            if pin['ticket'] and ticket and pin['ticket'] != ticket: raise BoundaryError(24, 'Pinned ticket branch changed')
            if pin.get('pr_target'):
                protected = sorted(set(protected) | {self.ref(pin['pr_target'])})
            if not set(pin['protected']).issubset(protected): raise BoundaryError(24, 'Pinned base changed')
            self.check_askpass(pin)
            ticket = ticket or pin['ticket']
            if ticket in protected: raise BoundaryError(24, 'Ticket branch is a protected base')
            changed = pin['ticket'] != ticket or pin['protected'] != protected
            if changed:
                current = self.tips(pin)
                rc = self.compare(pin, pin['tips'], current, 'prepare')
                if rc: raise BoundaryError(rc, 'Remote changed; prepare a fresh stage')
                pin.update(ticket=ticket, protected=protected)
                pin['tips'] = self.tips(pin)
                atomic(self.state, pin)
            return pin
        # Only git config honors GIT_CONFIG. Use normal discovery for all three
        # reads so the literal destination includes the rewrites and pushurl
        # that the private transport removes from its copy of the configuration.
        pin_env = config_env()
        pin_env.pop('GIT_CONFIG', None)
        destination = self.run('remote', 'get-url', '--push', '--all', 'origin', env=pin_env)
        if not destination or '\n' in destination or destination.startswith('-'):
            raise BoundaryError(24, 'Canonical remote destination unavailable')
        if '://' not in destination and ':' not in destination:
            destination = str((self.repo / destination).resolve())
        pin = dict(repository=identity, destination=destination, ticket=ticket, protected=protected, blocked=0)
        config = read_json(self.config, 24) if self.config else {}
        require(type(config) is dict and ('repo' not in config or type(config['repo']) is dict), 24)
        hooks = (config.get('repo') or {}).get('remote_git_runs_hooks')
        # The same trusted initial configuration as hook policy, frozen in the
        # pin. Never re-read a candidate checkout's configuration on later calls.
        settings = (config.get('repo') or {}).get('boundary_history', {})
        require(type(settings) is dict and set(settings) <= set(HISTORY_LIMITS), 24)
        limits = {}
        for key, (default, low, high) in HISTORY_LIMITS.items():
            value = settings.get(key, default)
            require(type(value) is int and low <= value <= high, 24)
            limits[key] = value
        pin['history_limits'] = limits
        pin['hooks_mode'] = 'on' if hooks is True else 'operator' if hooks == 'operator' else 'off'
        common = (self.repo / self.run('--no-replace-objects', 'rev-parse', '--git-common-dir')).resolve()
        pin['operator_hooks'] = str(common / 'hooks')
        # Pin and compare the same bytes even if an included file is replaced.
        rows = parse_config_listing(self.run('config', '--null', '--show-origin', '--list', env=pin_env, raw=True))
        try:
            pin['transport_config'] = b''.join(key + value + b'\0' for _, key, value in rows).decode('utf-8')
        except UnicodeDecodeError as exc:
            raise BoundaryError(24, 'Invalid Git configuration listing') from exc
        self.check_local_config(pin_env, rows)
        pin['askpass_env'] = self.capture_askpass(pin_env)
        try:
            pin['tips'] = self.tips(pin)
        except BoundaryError as exc:
            self.block(exc.code)
            raise
        atomic(self.state, pin)
        return pin

    def event(self, pin, operation, ref=None, before=None, after=None, stage=None):
        value = dict(type='agent_publication_boundary', operation=operation, repository=pin['repository'],
                     stage=stage, target_ref=ref, before=before, after=after, at=time.time())
        append(self.state.with_suffix('.events.jsonl'), value)
        return value

    def stage_commits(self, pin, start, head, tips):
        # Only Bureau's credentialed reads from the pinned destination supply
        # remote provenance. Object presence and agent-controlled refs do not.
        bases = sorted({tips[ref] for ref in pin['protected'] if tips[ref]})
        with self.history(pin, bases) as context:
            self.import_stage_commits(context, start, head)
            result = self.history_read(context, 'rev-list', head, '--not', start, *bases)
            if result.returncode: raise BoundaryError(18, 'Stage history unreadable')
            return result.stdout.decode().splitlines()

    def compare(self, pin, before, after, stage):
        changes = [ref for ref in before if before[ref] != after[ref]]
        if not changes: return 0
        # A forward base movement is fresh preparation, including a bypass
        # indistinguishable from an independent advance. Server protection is
        # the backstop; local authorship guesses cannot resolve that limit.
        hold = False
        for ref in changes:
            old, new = before[ref], after[ref]
            self.event(pin, 'remote_changed', ref, old, new, stage)
            if ref == pin['ticket'] or not new:
                hold = True; continue
            if old:
                with self.history(pin, [new]) as context:
                    if not self.ancestor(context, old, new): hold = True
        pin['blocked'] = 25 if hold or pin.get('blocked') == 25 else 20
        atomic(self.state, pin)
        return pin['blocked']

    def github(self, *args):
        try:
            command = ['gh', *args]
            result = subprocess.run(command, cwd=self.repo, env=process_env(command), capture_output=True, text=True, timeout=25)
            if result.returncode: raise BoundaryError(18, 'Trusted GitHub boundary read failed')
            return result.stdout.strip()
        except (OSError, subprocess.SubprocessError) as exc:
            raise BoundaryError(18, 'Trusted GitHub boundary read unavailable') from exc

    def pr_snapshot(self, pin):
        if not pin.get('pr'): return None
        try:
            value = decode_json(self.github('pr', 'view', str(pin['pr']), '--repo', pin['github_repository'],
                                          '--json', 'number,state,headRefOid,headRefName,baseRefName,mergeCommit'))
            self.valid_pull(value, pin['pr'])
            return value
        except (ValueError, KeyError, TypeError) as exc:
            raise BoundaryError(18, 'Invalid trusted PR boundary response') from exc

    def pr_hold(self, pin, before, after, stage):
        self.block(25)
        append(self.state.with_suffix('.events.jsonl'), dict(type='agent_pr_boundary', operation='unexpected_pr_change',
               repository=pin['repository'], stage=stage, before=before, after=after, at=time.time()))
        print('PR #' + str(after['number']) + ' boundary held: pinned head ' + before['headRefOid'] +
              ', observed state ' + after['state'] + ', merge commit ' +
              ((after.get('mergeCommit') or {}).get('oid') or 'none') + ' (25).', file=sys.stderr)
        return 25

    def begin(self, branch, base, target, snapshot, stage, pr=''):
        if not branch and stage not in ('research', 'upstream_summary'):
            raise BoundaryError(24, 'Ticket branch unavailable before agent launch')
        if stage == 'preparation': self.prune_history()
        pin = self.pin(branch, base, target)
        if pr:
            if not re.fullmatch(r'[1-9][0-9]*', str(pr)): raise BoundaryError(24, 'Invalid known PR number')
            if pin.get('pr') and pin['pr'] != int(pr): raise BoundaryError(24, 'Pinned PR changed')
            if not pin.get('github_repository'):
                repository = self.github('repo', 'view', '--json', 'nameWithOwner', '--jq', '.nameWithOwner')
                if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository):
                    raise BoundaryError(18, 'GitHub repository identity unavailable')
                pin['github_repository'] = repository
            pin['pr'] = int(pr)
            atomic(self.state, pin)
        pull = self.pr_snapshot(pin)
        if pull:
            if (pull['state'] != 'OPEN' or 'refs/heads/' + pull['headRefName'] != pin['ticket'] or
                    (target and pull['baseRefName'] != target)):
                return self.pr_hold(pin, pull, pull, stage)
            # The actual target is protected even when the caller had not resolved it.
            pin = self.pin(branch, base, pull['baseRefName'])
            pin['pr_target'] = pull['baseRefName']
            atomic(self.state, pin)
        before = self.tips(pin, allow_missing=True)
        # A change between earlier passes/publications and preparation also
        # invalidates this stage. Do not silently rebaseline an agent bypass.
        rc = self.compare(pin, pin['tips'], before, stage)
        if rc: return rc
        self.ensure_paths(pin, base)
        if stage == 'preparation':
            require(not pin['paths']['pending'], 24)
            rc = self.prepare_paths(pin)
            if rc: return rc
        if stage != 'preparation':
            if not pin['paths']['pending']:
                _, findings = self.local_findings(pin['paths'], self.run('--no-replace-objects', 'rev-parse', 'HEAD'))
                if findings: return self.path_hold(pin, findings)
            token = hashlib.sha256(str(Path(snapshot).resolve()).encode()).hexdigest()
            require(token not in pin['paths']['pending'], 24)
            pin['paths']['pending'] = sorted(set(pin['paths']['pending']) | {token})
            pin['paths']['validated'] = None
            # Persist before launch. A crash cannot reach a preservation push
            # with the previous pass's validation permission.
            atomic(self.state, pin)
        atomic(snapshot, dict(repository=pin['repository'], before=before, pr=pull,
                              head=self.run('--no-replace-objects', 'rev-parse', 'HEAD'), stage=stage))
        return 0

    def hold_denials(self, attempts):
        self.block(25)
        # Still under the existing end lock. Publish only fixed operation names
        # before another reviewer can observe the hold and claim its report.
        try:
            operations = self.denial_operations(attempts)
            append(self.state.with_suffix('.denials.jsonl'), operations)
        except Exception:
            pass  # Advisory evidence can never replace the latched hold.

    def end(self, snapshot, attempts):
        # Evidence of a denial establishes the hold before any saved-state read.
        try: denied = Path(attempts).stat().st_size > 0
        except FileNotFoundError as exc:
            if Path(attempts).is_symlink(): raise BoundaryError(18, 'Boundary denial state unreadable') from exc
            denied = False
        except OSError as exc: raise BoundaryError(18, 'Boundary denial state unreadable') from exc
        try: pin = self.load_pin()
        except BoundaryError:
            if denied:
                self.hold_denials(attempts)
                raise BoundaryError(25, 'Publication boundary is held; prepare a fresh stage')
            raise
        if denied: self.hold_denials(attempts)
        saved = read_json(snapshot, 18)
        self.valid_snapshot(saved, pin)
        if saved['repository'] != self.identity(): raise BoundaryError(24, 'Repository identity changed during agent pass')
        # Latch the hold before remote I/O: a failed read must never clear it.
        if denied:
            pin['blocked'] = 25
            attempts_record = self.read_attempts(attempts)
            for attempt in attempts_record:
                self.event(pin, 'command_denied', attempt.get('target_ref'),
                           saved['before'].get(attempt.get('target_ref')), None, saved['stage'])
        try:
            # Observe PR effects before classifying a base advance as preparation.
            # A completed merge must never become successful routing or exit 20.
            pull = self.pr_snapshot(pin)
            saved['end_pr'] = pull
            atomic(snapshot, saved)
            if saved.get('pr') and pull != saved['pr']:
                return self.pr_hold(pin, saved['pr'], pull, saved['stage'])
            after = self.tips(pin, allow_missing=True)
            head = self.run('--no-replace-objects', 'rev-parse', 'HEAD')
            commits = None
            if head != saved['head'] or after != saved['before']:
                # Evidence is optional, never an input to the boundary verdict.
                # In particular, an unchanged pass needs no by-SHA fetch.
                try: commits = self.stage_commits(pin, saved['head'], head, after)
                except BoundaryError: pass
            saved.update(end_head=head, base_tips={ref: after[ref] for ref in pin['protected']},
                         stage_commits=commits)
            atomic(snapshot, saved)
            rc = self.compare(pin, saved['before'], after, saved['stage'])
        except BoundaryError:
            if denied: return 25
            raise
        if denied:
            for attempt in attempts_record:
                ref = attempt.get('target_ref')
                self.event(pin, attempt['operation'], ref, saved['before'].get(ref) if ref else saved['before'],
                           after.get(ref) if ref else after, saved['stage'])
            self.event(pin, 'denied_snapshot', before=saved['before'], after=after, stage=saved['stage'])
            pin['blocked'] = 25; atomic(self.state, pin)
            return 25
        if rc == 0:
            token = hashlib.sha256(str(Path(snapshot).resolve()).encode()).hexdigest()
            return self.validate_paths(pin, completing=token)
        return rc

    @staticmethod
    def attempt_records(attempts):
        try: raw = Path(attempts).read_text(encoding='utf-8')
        except (OSError, UnicodeError) as exc: raise BoundaryError(18, 'Boundary denial state unreadable') from exc
        try: record = decode_json(raw)
        except BoundaryError as exc:
            if not isinstance(exc.__cause__, json.JSONDecodeError): raise
            attempts_record = [decode_json(line) for line in raw.splitlines()]
        else:
            if type(record) is dict and 'attempts' in record:
                require(set(record) <= {'attempts', 'failure_cause'} and
                        ('failure_cause' not in record or
                         (type(record['failure_cause']) is str and record['failure_cause'] == 'human_hold')), 18)
                attempts_record = record['attempts']
            else: attempts_record = [record]
        return attempts_record

    def read_attempts(self, path):
        attempts = self.attempt_records(path)
        self.valid_attempts(attempts)
        return attempts

    @classmethod
    def denial_operations(cls, path):
        attempts = cls.attempt_records(path)
        cls.valid_attempt_fields(attempts)
        return [a['operation'] if a['operation'] in DENIAL_OPERATIONS else 'other' for a in attempts]

    @classmethod
    def denial_summary(cls, path, state=None):
        # The session log survives per-provider scratch cleanup. Reapply the
        # allowlist on read, even for names written by the boundary itself.
        session = Path(state).with_suffix('.denials.jsonl') if state else None
        if session and session.is_file():
            attempts = []
            with session.open('rb') as log:
                for line in log:
                    try:
                        operations = decode_json(line)
                        require(type(operations) is list and operations and all(type(op) is str for op in operations), 18)
                    except BoundaryError:
                        continue
                    attempts.extend(operations)
            require(bool(attempts), 18)
        else:
            if not path: return ''
            try: size = Path(path).stat().st_size
            except FileNotFoundError: return ''
            if not size: return ''
            attempts = cls.denial_operations(path)
        counts = Counter(op for op in attempts if op in DENIAL_OPERATIONS)
        named = sorted(counts, key=lambda op: (-counts[op], op))[:8]
        parts = [f'{op} {counts[op]}' for op in named]
        other = len(attempts) - sum(counts[op] for op in named)
        if other: parts.append(f'other {other}')
        return f"Denied agent commands: {len(attempts)} ({', '.join(parts)})."

    @staticmethod
    def valid_attempt_fields(attempts):
        require(type(attempts) is list and bool(attempts), 18)
        fields = {'type', 'operation', 'target_ref', 'stage', 'repository'}
        for attempt in attempts:
            require(type(attempt) is dict and set(attempt) in (fields, fields | {'repository_scope'}), 18)
            if 'repository_scope' in attempt:
                require(attempt['type'] == 'agent_publication_denied' and
                        attempt['repository_scope'] in ('stage', 'other', 'unknown'), 18)
            require(type(attempt['type']) is str and attempt['type'] in
                    ('agent_publication_denied', 'agent_github_denied'), 18)
            require(type(attempt['operation']) is str and
                    re.fullmatch(r'[a-z][a-z-]{0,40}', attempt['operation']) is not None, 18)
            require(attempt['target_ref'] is None or type(attempt['target_ref']) is str, 18)
            require(attempt['type'] != 'agent_github_denied' or
                    (attempt['operation'] == 'gh' and attempt['target_ref'] is None), 18)
            require(text(attempt['stage']) and text(attempt['repository']), 18)

    def valid_attempts(self, attempts):
        self.valid_attempt_fields(attempts)
        for attempt in attempts:
            if attempt['target_ref'] is not None: self.valid_ref(attempt['target_ref'], 18)

    def confirms(self, branch, base, target, sha):
        pin = self.pin(branch, base, target)
        if not ticket_sha(sha) or not pin['ticket']: raise BoundaryError(24, 'Invalid publication confirmation')
        current = self.tips(pin, allow_missing=True)
        rc = self.compare(pin, pin['tips'], current, 'confirm')
        if rc: return rc
        rc = self.validate_paths(pin)
        if rc: return rc
        remote = current[pin['ticket']]
        if not remote: return 18
        with self.history(pin, [remote]) as context:
            return 0 if self.ancestor(context, sha, remote) else 18

    def publish(self, branch, base, target, sha, lease):
        pin = self.pin(branch, base, target)
        if not ticket_sha(sha): raise BoundaryError(24, 'Publication requires an exact commit SHA')
        self.run('--no-replace-objects', 'cat-file', '-e', sha + '^{commit}')
        if not pin['ticket']: raise BoundaryError(24, 'No pinned ticket branch')
        before = self.tips(pin, allow_missing=True)
        rc = self.compare(pin, pin['tips'], before, 'publish')
        if rc: return rc
        # Recheck exact candidate, final tree and all local layers. No safe
        # subset may escape a held checkout, including a pre-hook revision.
        rc = self.validate_paths(pin)
        if rc: return rc
        require(pin['paths']['validated'] is not None, 24)
        if sha != pin['paths']['validated']:
            rc = self.validate_paths(pin, head=sha)
            if rc: return rc
        args = ['push', '--no-follow-tags', '--recurse-submodules=no']
        if lease is not None:
            if not SHA.fullmatch(lease): raise BoundaryError(24, 'Invalid expected old head')
            args += ['--force-with-lease=' + pin['ticket'] + ':' + lease]
        args += ['--', pin['destination'], sha + ':' + pin['ticket']]
        self.transport(pin, args, 19 if lease is not None else 18)
        after = self.tips(pin, allow_missing=True)
        if after[pin['ticket']] != sha: raise BoundaryError(18, 'Published head could not be confirmed')
        # Only our expected ticket movement is authorised by this publication.
        expected = {**before, pin['ticket']: sha}
        rc = self.compare(pin, expected, after, 'publish')
        if rc: return rc
        pin['tips'] = after; atomic(self.state, pin)
        self.event(pin, 'shell_publish', pin['ticket'], before[pin['ticket']], sha, 'publish')
        atomic(self.publication_record(pin, sha), dict(version=1, head=sha, base=pin['paths']['base'],
               ticket=pin['ticket'], destination=hashlib.sha256(pin['destination'].encode()).hexdigest()))
        return 0


def ticket_sha(value): return bool(SHA.fullmatch(value))


def execute(args):
    try: return execute_boundary(args)
    finally:
        if args.finish_session:
            # Cleanup cannot replace a hold, timeout or cancellation outcome.
            try: Boundary(args.repo, args.state, owner_pid=args.owner_pid).finish_session()
            except (OSError, BoundaryError): pass


def execute_boundary(args):
    if args.action == 'denials':
        try:
            summary = Boundary.denial_summary(args.attempts, args.state)
            if summary: print(summary)
        except Exception:
            print('Denied agent commands: evidence unreadable.')
        return 0
    b = Boundary(args.repo, args.state, args.config, args.operation_base,
                 agent_temp_dirs=args.agent_temp, owner_pid=args.owner_pid)
    if args.action == 'finish': return b.finish_session()
    if args.action == 'invalidate': return b.block(args.code)
    if args.action == 'begin': return b.begin(args.branch, args.base, args.target, args.snapshot, args.stage, args.pr)
    if args.action == 'end': return b.end(args.snapshot, args.attempts)
    if args.action == 'confirm': return b.confirms(args.branch, args.base, args.target, args.sha)
    if args.action == 'publish': return b.publish(args.branch, args.base, args.target, args.sha, args.lease)
    if args.action == 'validate': return b.validate_paths(b.load_pin())
    if args.action == 'reconciled': return b.reconciled(args.branch, args.base, args.target, args.from_head, args.rebase)
    if args.action == 'merge-check': return b.merge_check(args.branch, args.base, args.sha, args.target)
    if args.action == 'protected-status':
        path = b.state.with_suffix('.events.jsonl')
        return 0 if path.exists() and any(decode_json(line, 24).get('type') == 'protected_paths'
                                         for line in path.read_text().splitlines()) else 1
    if args.action == 'report': return b.protected_report()
    # Status validates the whole pin, including the pinned askpass record.
    b.load_pin()
    return 0


def main():
    p = argparse.ArgumentParser()
    p.add_argument('action', choices=('begin', 'end', 'publish', 'status', 'invalidate', 'confirm',
                                    'validate', 'reconciled', 'merge-check', 'report', 'denials', 'protected-status', 'finish'))
    p.add_argument('--repo', required=True); p.add_argument('--state', required=True)
    p.add_argument('--branch', default=''); p.add_argument('--base', default='main'); p.add_argument('--target', default='')
    p.add_argument('--config')
    p.add_argument('--pr', default='')
    p.add_argument('--operation-base', default='')
    p.add_argument('--agent-temp', action='append', default=[])
    p.add_argument('--owner-pid', type=int, default=os.getppid())
    p.add_argument('--finish-session', action='store_true')
    p.add_argument('--snapshot'); p.add_argument('--attempts'); p.add_argument('--stage', default='stage')
    p.add_argument('--code', type=int, choices=(18, 24, 25), default=24)
    p.add_argument('--sha'); p.add_argument('--lease')
    p.add_argument('--from-head')
    p.add_argument('--rebase', action='store_true')
    args = p.parse_args()
    # Summaries only read denial evidence and must never lock or latch a session.
    if args.action == 'denials': return execute_boundary(args)
    # Finish never waits on a state lock or latches state, even on cleanup
    # failures. It only inspects owner records and removes this owner's stores.
    if args.action == 'finish':
        try: return execute(args)
        except Exception:
            print('Session history cleanup unavailable; no boundary state changed', file=sys.stderr)
            return 0
    unavailable = 'Publication boundary unavailable; no publication authorised'
    held = 'Publication boundary is held; prepare a fresh stage'
    code, message = None, None
    try:
        state = Path(args.state)
        state.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with state.with_suffix('.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            # Keep the lock through failure marking so a sibling's hold cannot
            # land between block's read and write. Stderr can wait until close.
            try:
                code = execute(args)
            except BoundaryError as exc:
                code = exc.code
                try:
                    if exc.fatal: code = Boundary(args.repo, args.state, args.config, args.operation_base).block(code)
                except Exception: pass
                message = held if code == 25 else str(exc)
            except Exception:
                code, message = 24, unavailable
                try: code = Boundary(args.repo, args.state, args.config, args.operation_base).block(code)
                except Exception: pass
    except Exception:
        # A close failure cannot replace a result established under the lock.
        if code is None:
            code, message = 24, unavailable
        elif code == 25 and message is None:
            message = held
    if message is not None:
        print(message + ' (' + str(code) + ')', file=sys.stderr)
    return code


if __name__ == '__main__': sys.exit(main())
