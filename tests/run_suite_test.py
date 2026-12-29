"""Cheap private-repository acceptance cases for the local suite orchestrator."""
import importlib.util
import json
import io
import os
from pathlib import Path
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_suite as suite
import run_test_files as runner
import git_maintenance
from process_helpers import process_group_running

ROOT = Path(__file__).resolve().parents[1]
GIT_OVERRIDES = ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY',
                 'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_COMMON_DIR', 'GIT_NAMESPACE',
                 'GIT_IMPLICIT_WORK_TREE', 'GIT_SHALLOW_FILE')


class SuiteFixture(unittest.TestCase):
    def setUp(self):
        temp_parent = Path(tempfile.gettempdir()).resolve()
        self.assertFalse(any((p / '.git').exists() for p in (temp_parent, *temp_parent.parents)),
                         'fixture temporary parent must be outside any Git repository')
        self.temp = tempfile.TemporaryDirectory(prefix='bureau-suite. ')
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.repo, self.out, self.state = (self.base / n for n in ('repo', 'out', 'state'))
        self.tests = self.repo / 'tests'
        self.tests.mkdir(parents=True)
        for name in ('run.sh', 'run_test_files.py', 'process_helpers.py', 'run_suite.py'):
            shutil.copy2(ROOT / 'tests' / name, self.tests / name)
        for name in ('home', 'xdg', 'tmp'):
            (self.base / name).mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('BUREAU_', 'GIT_'))
                    and k not in ('CI', 'GITHUB_ACTIONS', 'XDG_STATE_HOME', 'PYTHONPATH')}
        self.env.update(PYTHONDONTWRITEBYTECODE='1', HOME=str(self.base / 'home'),
                        XDG_CONFIG_HOME=str(self.base / 'xdg'),
                        XDG_STATE_HOME=str(self.base / 'state-home'), TMPDIR=str(self.base / 'tmp'),
                        GIT_CEILING_DIRECTORIES=str(self.base), GIT_CONFIG_NOSYSTEM='1',
                        GIT_CONFIG_GLOBAL=os.devnull, RUNNER_OS='Linux',
                        SUITE_EVENTS=str(self.base / 'events'), SUITE_ONCE=str(self.base / 'once'),
                        **git_maintenance.OFF_ENV)
        self.init_repo(self.repo)
        self.plant('test_a.sh', 'exit 0\n')
        self.plant('test_b.sh', 'exit 0\n')
        self.weights()
        self.children = []
        self.addCleanup(self.stop_children)

    def stop_children(self):
        for child in self.children:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=10)

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.repo), *args], env=self.env,
                                       text=True, stderr=subprocess.STDOUT, timeout=5).strip()

    def init_repo(self, path):
        self.git('init', '-q', '--template=', str(path))
        self.git('-C', str(path), 'config', 'user.name', 'Fixture')
        self.git('-C', str(path), 'config', 'user.email', 'fixture@example.invalid')

    def plant(self, name, body):
        (self.tests / name).write_text(body)

    def weights(self, **values):
        (self.tests / 'shard-weights.tsv').write_text(''.join(
            f'{p.name}\t{values.get(p.name, 1)}\t{values.get(p.name, 1)}\n'
            for p in sorted(self.tests.glob('test_*.sh'))))

    def commit(self):
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture')

    def add_submodule(self, *, nested=False, embedded=False):
        local = ('-c', 'protocol.file.allow=always', 'submodule')
        source = self.base / 'source'
        self.init_repo(source)
        (source / 'check.sh').write_text('exit 1\n')
        self.git('-C', str(source), 'add', 'check.sh')
        self.git('-C', str(source), 'commit', '-qm', 'failing check')
        if nested:
            parent = self.base / 'parent'
            self.init_repo(parent)
            self.git('-C', str(parent), *local, 'add', '-q', str(source), 'inner')
            self.git('-C', str(parent), 'commit', '-qm', 'pin inner module')
            source = parent
        if embedded:
            self.git('-c', 'protocol.file.allow=always', 'clone', '-q', str(source), 'a module')
        self.git(*local, 'add', '-q', str(source), 'a module')
        if nested:
            self.git(*local, 'update', '--init', '--recursive')
        return 'a module/inner' if nested else 'a module'

    def copy_repo(self):
        return shutil.copytree(self.repo, self.base / 'other')

    def command(self, tag='sample', *extra):
        return [sys.executable, '-B', str(self.tests / 'run_suite.py'), '--out', str(self.out),
                '--tag', tag, '--project', 'sample', '--state-dir', str(self.state), *extra]

    def run_suite(self, tag='sample', *, env=None, extra=(), cwd=None):
        child = subprocess.run(self.command(tag, *extra), cwd=cwd or self.repo, env={**self.env, **(env or {})},
                               capture_output=True, text=True, timeout=20)
        path = self.out / f'suite-{tag}-result.json'
        return child, json.loads(path.read_text()) if path.exists() else None

    def assert_state(self, child, result, state, code):
        self.assertEqual(child.returncode, code, child.stdout + child.stderr + repr(result))
        self.assertEqual(result['state'], state, result)

    def fail_once(self, name='test_a.sh'):
        self.plant(name, 'if mkdir "$SUITE_ONCE-${0##*/}" 2>/dev/null; then exit 1; fi\n')


class SuiteTests(SuiteFixture):
    def assert_no_rerun(self, result):
        self.assertEqual(result['rerun_logs'], {}, result)
        self.assertFalse(list(self.out.glob('*-rerun-*.log')))

    def test_receipt_records_tested_commit_and_tree(self):
        self.commit()
        child, result = self.run_suite()
        self.assert_state(child, result, 'passed', 0)
        self.assertEqual(result['schema_version'], 1)
        self.assertEqual(result['sha'], self.git('rev-parse', 'HEAD'))
        self.assertEqual(result['tree'], self.git('rev-parse', 'HEAD^{tree}'))
        self.assertEqual(result['submodules'], {'complete': True, 'uninitialized': []})

    def failing_checkout(self):
        # Both checkouts have the same inventory. Only the runner's checkout passes.
        self.plant('test_a.sh', 'exit 1\n')
        self.commit()
        other = self.copy_repo()
        self.plant('test_a.sh', 'exit 0\n')
        self.commit()
        return other

    def test_identity_uses_runner_root_from_another_checkout(self):
        other = self.failing_checkout()
        child, result = self.run_suite(cwd=other)
        self.assert_state(child, result, 'passed', 0)
        self.assertEqual(result['sha'], self.git('rev-parse', 'HEAD'))
        self.assertEqual(result['tree'], self.git('rev-parse', 'HEAD^{tree}'))

    def test_tree_is_captured_before_tests(self):
        self.plant('test_a.sh', 'cp "$GIT_TRACE2_EVENT" "$SUITE_EVENTS"\n')
        self.commit()
        child, result = self.run_suite(env={'GIT_TRACE2_EVENT': str(self.base / 'trace')})
        self.assert_state(child, result, 'passed', 0)
        before = git_maintenance.commands(self.base / 'events')
        self.assertTrue(any('rev-parse' in args and args[-1].endswith('^{tree}') for args in before), before)

    def assert_refused_before_launch(self, reason, **kwargs):
        child, result = self.run_suite(**kwargs)
        self.assert_state(child, result, 'invalid', 2)
        self.assertEqual(result['reason'], reason)
        self.assertEqual(result['shards'], [])
        return result

    def test_core_worktree_redirect_hides_passing_edit(self):
        self.plant('test_a.sh', 'exit 1\n')
        self.commit()
        other = self.copy_repo()
        self.plant('test_a.sh', 'exit 0\n')
        self.git('config', 'core.worktree', str(other))
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assert_refused_before_launch('Git top level differs from checkout root (check core.worktree)')

    def test_core_worktree_redirect_during_run(self):
        self.plant('test_a.sh', 'git config core.worktree "$SUITE_OTHER"\n')
        self.commit()
        child, result = self.run_suite(env={'SUITE_OTHER': str(self.copy_repo())})
        self.assert_state(child, result, 'invalid', 2)
        self.assertEqual(result['reason'], 'Git top level differs from checkout root (check core.worktree)')
        self.assertEqual(result['attempts'], {})
        self.assert_no_rerun(result)

    def fixture_suite(self, tag='sample'):
        self.out.mkdir(exist_ok=True)
        # Load the fixture copy so Git and the shard runners use the same checkout.
        spec = importlib.util.spec_from_file_location('fixture_suite', self.tests / 'run_suite.py')
        fixture = importlib.util.module_from_spec(spec)
        with patch.object(sys, 'path', sys.path.copy()):
            spec.loader.exec_module(fixture)
        run = fixture.Suite(suite.argparse.Namespace(out=self.out, tag=tag, project='sample',
                                                    shards=2, state_dir=self.state))
        self.addCleanup(run.stop)
        return fixture, run

    def test_post_shard_redirect_stops_before_reading_records(self):
        self.plant('test_a.sh', 'git config core.worktree "$SUITE_OTHER"\n')
        self.commit()
        fixture, run = self.fixture_suite()
        with patch.dict(os.environ, self.env, SUITE_OTHER=str(self.copy_repo()), clear=True), \
                patch.object(fixture, 'read_records', wraps=fixture.read_records) as read:
            with self.assertRaises(ValueError) as caught:
                run.execute(self.base)
            self.assertEqual(str(caught.exception), 'Git top level differs from checkout root (check core.worktree)')
            read.assert_not_called()
        self.assertEqual([child.returncode for child in run.active], [0, 0])
        self.assertEqual(run.result['attempts'], {})
        self.assertFalse((self.out / 'suite-sample-result.json').exists())

    def test_core_worktree_points_to_checkout(self):
        self.commit()
        self.git('config', 'core.worktree', str(self.repo))
        child, result = self.run_suite()
        self.assert_state(child, result, 'passed', 0)

    def test_symlinked_linked_worktree(self):
        self.commit()
        linked = self.base / 'linked'
        self.git('worktree', 'add', '-q', '--detach', str(linked), 'HEAD')
        alias = self.base / 'alias'
        alias.symlink_to(linked, target_is_directory=True)
        self.tests = alias / 'tests'
        child, result = self.run_suite(cwd=alias)
        self.assert_state(child, result, 'passed', 0)
        # The script resolves its own path at import. Exercise the comparison with the alias too.
        with patch.dict(os.environ, self.env, clear=True):
            suite.check_checkout(alias)

    def test_sparse_checkout_missing_failing_test(self):
        self.plant('test_hidden.sh', 'exit 1\n')
        self.commit()
        self.git('sparse-checkout', 'set', '--no-cone', '/*', '!/tests/test_hidden.sh')
        self.assertFalse((self.tests / 'test_hidden.sh').exists())
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assert_refused_before_launch('sparse checkout is enabled')

    def test_discovery_must_match_tracked_tests(self):
        (self.tests / 'test_hidden.sh').symlink_to('absent')
        self.commit()
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assert_refused_before_launch('discovered tests differ from the recorded commit')

    def test_ignored_extra_test_is_not_in_the_commit(self):
        self.commit()
        (self.repo / '.git/info').mkdir(exist_ok=True)
        (self.repo / '.git/info/exclude').write_text('test_extra.sh\n')
        self.plant('test_extra.sh', 'exit 0\n')
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assert_refused_before_launch('discovered tests differ from the recorded commit')

    def test_hidden_index_edits(self):
        self.plant('test_a.sh', 'exit 1\n')
        self.commit()
        for flag in ('assume-unchanged', 'skip-worktree'):
            with self.subTest(flag=flag):
                self.git('update-index', '--' + flag, 'tests/test_a.sh')
                self.plant('test_a.sh', 'exit 0\n')
                self.assertEqual(self.git('status', '--porcelain'), '')
                self.assert_refused_before_launch(f'index contains {flag} entries', tag=flag)
                self.plant('test_a.sh', 'exit 1\n')
                self.git('update-index', '--no-' + flag, 'tests/test_a.sh')

    def test_config_cannot_hide_untracked_test(self):
        self.commit()
        self.git('config', 'status.showUntrackedFiles', 'no')
        self.plant('test_extra.sh', 'exit 0\n')
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assert_refused_before_launch('HEAD changed or worktree is dirty')

    def assert_dirty_before_launch(self, tag):
        result = self.assert_refused_before_launch('HEAD changed or worktree is dirty', tag=tag)
        self.assertFalse(suite.is_green(result, ['test_a.sh', 'test_b.sh']))

    def assert_intact_fails(self, tag):
        child, result = self.run_suite(tag)
        self.assert_state(child, result, 'failed', 1)
        self.assertEqual([row['outcome'] for row in result['attempts']['test_a.sh']], ['FAIL', 'FAIL'])

    def pin_submodules(self, root):
        while root != self.repo:
            self.git('-C', str(root), 'add', '.')
            self.git('-C', str(root), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                     'commit', '-qm', 'pin failing check')
            root = root.parent

    def assert_tree_changes_refused(self, path):
        root = self.repo / path
        folder = root / 'guard'
        folder.mkdir()
        check, link = folder / 'check.sh', folder / 'link'
        check.write_text('exit 1\n')
        check.chmod(0o755)
        link.symlink_to(check.name)
        self.pin_submodules(root)
        self.plant('test_a.sh', f'd="../{path}/guard"\n'
                   'if [ ! -L "$d" ] && [ -L "$d/link" ] && [ -x "$d/check.sh" ]; then bash "$d/link"; fi\n')
        self.commit()

        for key, value in (('core.trustctime', 'false'), ('core.checkStat', 'minimal'),
                           ('core.fileMode', 'false'), ('core.symlinks', 'false')):
            with self.subTest(setting=key):
                self.git('-C', path, 'config', key, value)
                if key == 'core.fileMode':
                    check.chmod(0o644)
                elif key == 'core.symlinks':
                    link.unlink()
                    link.write_text(check.name)
                else:
                    # Minimal stat still checks whole ctime seconds. Avoid crossing a second.
                    stamp = int(time.time()) - 120
                    for _ in range(3):
                        check.write_text('exit 1\n')
                        os.utime(check, (stamp, stamp))
                        self.git('-C', path, 'update-index', '--refresh')
                        before = int(check.stat().st_ctime)
                        check.write_text('exit 0\n')
                        os.utime(check, (stamp, stamp))
                        if int(check.stat().st_ctime) == before:
                            break
                self.assertEqual(self.git('-C', path, 'status', '--porcelain'), '')
                self.assert_dirty_before_launch(key)
                check.write_text('exit 1\n')
                check.chmod(0o755)
                link.unlink()
                link.symlink_to(check.name)
                self.assert_intact_fails('intact-' + key)
                self.git('-C', path, 'config', '--unset', key)

        moved = self.base / 'moved'
        folder.rename(moved)
        folder.symlink_to(moved)
        # Status also sees this replacement. The tree comparison must reject it on its own.
        with patch.dict(os.environ, self.env, clear=True), self.assertRaises(ValueError):
            suite.check_tree(self.repo / path, self.git('-C', path, 'rev-parse', 'HEAD'),
                             self.git('-C', path, 'rev-parse', '--show-object-format'), Path(), 0, suite.Submodules())
        self.assert_dirty_before_launch('parent')
        folder.unlink()
        moved.rename(folder)
        self.assert_intact_fails('intact-parent')

    def test_checkout_tree_changes(self):
        self.assert_tree_changes_refused('.')

    def test_submodule_tree_changes(self):
        self.assert_tree_changes_refused(self.add_submodule())

    def test_nested_submodule_tree_changes(self):
        self.assert_tree_changes_refused(self.add_submodule(nested=True))

    def guarded_checkouts(self):
        nested = self.repo / self.add_submodule(nested=True)
        roots = (self.repo, nested.parent, nested)
        for root in roots:
            folder = root / 'guard'
            folder.mkdir()
            for name, mode in (('Guard.sh', 0o755), ('plain.sh', 0o644)):
                (folder / name).write_bytes(b'exit 1\n')
                (folder / name).chmod(mode)
            (folder / 'link').symlink_to('Guard.sh')
        self.pin_submodules(nested)
        self.commit()
        return roots

    def assert_comparison_rejected(self, root, tag):
        fixture, run = self.fixture_suite(tag)
        with patch.dict(os.environ, self.env, clear=True), \
                patch.object(fixture, 'git_result', wraps=fixture.git_result) as git:
            self.assertEqual(run.run(), 2, run.result)
        receipt = json.loads((self.out / f'suite-{tag}-result.json').read_text())
        self.assertEqual((receipt['state'], receipt['reason'], receipt['shards']), ('invalid', suite.DIRTY, []))
        self.assertFalse(suite.is_green(receipt, ['test_a.sh', 'test_b.sh']))
        # A later Git status rejection would mask a missed change during the comparison.
        self.assertFalse(any('status' in call.args and call.kwargs['root'] == root for call in git.call_args_list))

    def test_file_and_symlink_swaps_during_lookup(self):
        for depth, root in enumerate(self.guarded_checkouts()):
            self.git('-C', str(root), 'config', 'core.fileMode', 'false')
            folder = root / 'guard'
            # An identical mode or link target leaves only the inode to distinguish the swap.
            for name, mode in (('Guard.sh', 0o644), ('plain.sh', 0o755), ('Guard.sh', 0o755), ('link', None)):
                with self.subTest(depth=depth, name=name, mode=mode):
                    target = folder / name
                    replacement = self.base / 'replacement'
                    original = target.lstat()
                    if mode is None:
                        replacement.symlink_to('Guard.sh')
                        operation = 'readlink'
                    else:
                        replacement.write_bytes(target.read_bytes())
                        replacement.chmod(mode)
                        operation = 'open'
                    real = getattr(os, operation)

                    def swap(leaf, *args, dir_fd=None, **kwargs):
                        if (dir_fd is not None and os.fsdecode(leaf) == name
                                and os.path.samestat(folder.stat(), os.fstat(dir_fd))
                                and os.path.samestat(original, target.lstat())):
                            replacement.replace(target)
                        return real(leaf, *args, dir_fd=dir_fd, **kwargs)

                    try:
                        with patch.object(os, operation, swap):
                            self.assert_comparison_rejected(root, f'swap-{depth}-{name}-{mode}')
                        self.assertFalse(os.path.samestat(original, target.lstat()))
                    finally:
                        if mode is not None:
                            target.chmod(original.st_mode)

    def test_file_size_changes_during_read(self):
        real_read = os.read
        for depth, root in enumerate(self.guarded_checkouts()):
            target = root / 'guard/Guard.sh'
            data = target.read_bytes()
            for delta in (1, -1):
                with self.subTest(depth=depth, delta=delta):
                    original = target.stat()
                    changed = False

                    def resize(fd, count):
                        nonlocal changed
                        if not changed and os.path.samestat(original, os.fstat(fd)):
                            changed = True
                            with target.open('r+b') as writer:
                                writer.truncate(original.st_size + delta)
                        return real_read(fd, count)

                    try:
                        with patch.object(os, 'read', resize):
                            self.assert_comparison_rejected(root, f'resize-{depth}-{delta}')
                        self.assertTrue(changed)
                    finally:
                        target.write_bytes(data)

    def test_case_only_renames(self):
        for depth, root in enumerate(self.guarded_checkouts()):
            self.git('-C', str(root), 'config', 'core.ignorecase', 'true')
            paths = [(root / 'guard/Guard.sh', 'guard.sh'), (root / 'guard', 'Guard')]
            if depth:
                paths.append((root, root.name.upper()))
            for index, (path, spelling) in enumerate(paths):
                with self.subTest(depth=depth, path=path.name):
                    renamed = path.with_name(spelling)
                    if path == root and not renamed.exists():
                        self.skipTest('case-sensitive filesystem treats the renamed gitlink as absent')
                    path.rename(renamed)
                    try:
                        # On a case-sensitive filesystem the original path is simply missing.
                        self.assert_comparison_rejected(root.parent if path == root else root, f'case-{depth}-{index}')
                    finally:
                        renamed.rename(path)

    def test_case_only_rename_after_shards(self):
        self.guarded_checkouts()
        if not (self.repo / 'guard/guard.sh').exists():
            self.skipTest('case-sensitive filesystem rejects the original path after a case-only rename')
        self.git('config', 'core.ignorecase', 'true')
        self.plant('test_a.sh', 'mv ../guard/Guard.sh ../guard/guard.sh\n')
        self.commit()
        child, result = self.run_suite()
        self.assertIn('guard.sh', os.listdir(self.repo / 'guard'))
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assert_state(child, result, 'invalid', 2)
        self.assertEqual((result['reason'], result['attempts']), (suite.DIRTY, {}))
        self.assertFalse(suite.is_green(result, ['test_a.sh', 'test_b.sh']))

    def test_one_listing_per_directory_per_checkpoint(self):
        roots = self.guarded_checkouts()
        directories = [*roots, self.tests, *(root / 'guard' for root in roots)]
        expected = [(path.stat().st_dev, path.stat().st_ino) for path in directories]
        real_listdir = os.listdir
        listed = []

        def listdir(fd):
            info = os.fstat(fd)
            listed.append((info.st_dev, info.st_ino))
            return real_listdir(fd)

        with patch.dict(os.environ, self.env, clear=True), patch.object(os, 'listdir', listdir):
            for _ in range(2):
                listed.clear()
                suite.check_checkout(self.repo)
                self.assertCountEqual(listed, expected)

    def warm_fsmonitor(self, path):
        hook = self.base / 'monitor'
        hook.write_text("#!/bin/sh\nprintf 't1\\000'\n")
        hook.chmod(0o755)
        self.git('-C', path, 'config', 'core.fsmonitor', shlex.quote(str(hook)))
        self.git('-C', path, 'config', 'core.fsmonitorHookVersion', '2')
        self.git('-C', path, 'update-index', '--fsmonitor')
        self.assertEqual(self.git('-C', path, 'status', '--porcelain'), '')

    def assert_fsmonitor_cannot_hide_deletion(self, path):
        self.plant('test_a.sh', f'if [ -f "../{path}/check.sh" ]; then bash "../{path}/check.sh"; fi\n')
        self.commit()
        self.warm_fsmonitor(path)
        check = self.repo / path / 'check.sh'
        check.unlink()
        self.assertEqual(self.git('-C', path, 'status', '--porcelain'), '')
        self.assert_dirty_before_launch('sample')
        check.write_text('exit 1\n')
        self.assert_intact_fails('intact')

    def test_fsmonitor_hides_deleted_file(self):
        (self.repo / 'check.sh').write_text('exit 1\n')
        self.assert_fsmonitor_cannot_hide_deletion('.')

    def test_fsmonitor_hides_deleted_submodule_file(self):
        self.assert_fsmonitor_cannot_hide_deletion(self.add_submodule())

    def test_fsmonitor_hides_deleted_nested_submodule_file(self):
        self.assert_fsmonitor_cannot_hide_deletion(self.add_submodule(nested=True))

    def test_checkout_preserves_index_caches(self):
        nested = self.add_submodule(nested=True)
        self.commit()
        indexes = {}
        for path in (nested, str(Path(nested).parent), '.'):
            self.git('-C', path, 'config', 'core.untrackedCache', 'true')
            self.warm_fsmonitor(path)
            index = self.repo / path / self.git('-C', path, 'rev-parse', '--git-path', 'index')
            indexes[index] = index.read_bytes()
            self.assertIn(b'FSMN', indexes[index])
            self.assertIn(b'UNTR', indexes[index])
        with patch.dict(os.environ, self.env, clear=True):
            suite.check_checkout(self.repo, self.git('rev-parse', 'HEAD'))
        for index, before in indexes.items():
            self.assertEqual(index.read_bytes(), before, str(index))
        (self.repo / nested / 'check.sh').unlink()
        self.assertEqual(self.git('-C', nested, 'status', '--porcelain'), '')
        self.assert_dirty_before_launch('deleted')

    def test_checkout_ignores_git_caches_at_every_checkpoint(self):
        nested = self.repo / self.add_submodule(nested=True)
        self.fail_once()
        self.commit()
        trace = self.base / 'trace'
        fixture, run = self.fixture_suite()

        # Interleave the runner's actual calls and returns with Git's trace in this fixture only.
        def observe(owner, method, *, after=False, label=None):
            original = getattr(owner, method)

            def mark():
                with trace.open('a') as output:
                    output.write(json.dumps(dict(event='suite', method=label or method)) + '\n')

            def observed(*args, **kwargs):
                if not after:
                    mark()
                result = original(*args, **kwargs)
                if after:
                    mark()
                return result
            return patch.object(owner, method, observed)

        with patch.dict(os.environ, self.env, GIT_TRACE2_EVENT=str(trace), clear=True), \
                observe(fixture.subprocess, 'check_output', label='--list'), observe(fixture, 'tracked_tests'), \
                observe(run, 'launch'), observe(run, 'wait', after=True), \
                observe(fixture, 'read_records'), observe(run, 'execute', after=True), \
                observe(fixture, 'ledger'), observe(fixture, 'atomic_json'), \
                patch.object(fixture, 'check_entry', wraps=fixture.check_entry) as compare:
            self.assertEqual(run.run(), 0, run.result)
        self.assertEqual(run.result['state'], 'passed_after_serial_rerun')
        # Start, after shards, before and after the rerun, pass, ledger and publication.
        checkpoints = 7
        overrides = ['--no-replace-objects', '--no-optional-locks', '-c', 'core.fsmonitor=false',
                     '-c', 'core.untrackedCache=false']
        queries = []
        for line in trace.read_text().splitlines():
            event = json.loads(line)
            if event['event'] == 'suite':
                queries.append((None, event['method']))
            if event['event'] != 'start':
                continue
            args = event['argv']
            if '-C' not in args:
                continue  # Exclude Git's internal recursive status processes.
            self.assertEqual(args[3:3 + len(overrides)], overrides)
            if '--verify' in args or '--name-only' in args or args[-1].endswith('^{tree}'):
                continue  # The initial commit, tree ID and test inventory are outside the checkpoints.
            queries.append((Path(args[2]), args[3 + len(overrides):]))
        for root in (self.repo, nested.parent, nested):
            head = self.git('-C', str(root), 'rev-parse', 'HEAD')
            expected = [['rev-parse', '--show-object-format', 'HEAD', '--show-toplevel'],
                        ['config', '--type=bool', '--default=false', 'core.sparseCheckout'],
                        ['ls-files', '-v', '-z'], ['ls-tree', '-r', '-z', '--full-tree', head],
                        ['-c', 'status.showUntrackedFiles=all', 'status', '--porcelain', '-z',
                         '--untracked-files=all', '--ignore-submodules=none'],
                        ['rev-parse', 'HEAD']]
            self.assertEqual([cmd for cwd, cmd in queries if cwd in (None, root)], [
                *expected, '--list', 'tracked_tests', '--list', '--list',
                'launch', 'launch', 'wait',
                *expected, 'read_records', 'read_records',
                *expected, 'launch', 'wait',
                *expected, 'read_records',
                *expected, 'execute',
                *expected, 'ledger',
                *expected, 'atomic_json',
            ])
            names = self.git('-C', str(root), 'ls-tree', '-r', '--name-only', 'HEAD').splitlines()
            self.assertEqual([call.args[1] for call in compare.call_args_list if call.args[0] == root],
                             names * checkpoints)

    def test_config_cannot_hide_dirty_submodule(self):
        nested = self.repo / 'nested'
        self.commit()
        self.copy_repo().rename(nested)
        self.commit()
        self.git('config', 'diff.ignoreSubmodules', 'all')
        (nested / 'untracked').write_text('dirty')
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assert_refused_before_launch('HEAD changed or worktree is dirty')

    def assert_missing_metadata_refused(self, *, nested=False, embedded=False):
        path = self.add_submodule(nested=nested, embedded=embedded)
        self.plant('test_a.sh', f'bash "../{path}/check.sh"\n')
        self.commit()
        module = self.repo / path
        self.assertEqual(self.git('-C', path, 'show', 'HEAD:check.sh'), 'exit 1')
        metadata = module / '.git'
        if embedded:
            self.assertTrue(metadata.is_dir())
            shutil.rmtree(metadata)
        else:
            self.assertTrue(metadata.is_file())
            metadata.unlink()
        (module / 'check.sh').write_text('exit 0\n')
        self.assertEqual(self.git('status', '--porcelain', '--ignore-submodules=none'), '')
        self.assert_refused_before_launch(f'submodule {path!r}: populated directory without usable Git metadata')

    def test_submodule_missing_git_pointer(self):
        self.assert_missing_metadata_refused()

    def test_submodule_missing_embedded_git_directory(self):
        self.assert_missing_metadata_refused(embedded=True)

    def test_nested_submodule_missing_git_pointer(self):
        self.assert_missing_metadata_refused(nested=True)

    def test_submodule_broken_git_pointer(self):
        path = self.add_submodule()
        self.commit()
        (self.repo / path / '.git').write_text('gitdir: absent\n')
        self.assert_refused_before_launch(f'submodule {path!r}: populated directory without usable Git metadata')

    def assert_hidden_submodule_edit_refused(self, flag, *, nested=False):
        path = self.add_submodule(nested=nested)
        self.plant('test_a.sh', f'bash "../{path}/check.sh"\n')
        self.commit()
        self.git('-C', path, 'update-index', '--' + flag, 'check.sh')
        (self.repo / path / 'check.sh').write_text('exit 0\n')
        self.assertEqual(self.git('status', '--porcelain', '--ignore-submodules=none'), '')
        self.assert_refused_before_launch(f'submodule {path!r}: index contains {flag} entries')

    def test_submodule_assume_unchanged(self):
        self.assert_hidden_submodule_edit_refused('assume-unchanged')

    def test_submodule_skip_worktree(self):
        self.assert_hidden_submodule_edit_refused('skip-worktree')

    def test_nested_submodule_hidden_edit(self):
        self.assert_hidden_submodule_edit_refused('assume-unchanged', nested=True)

    def test_submodule_core_worktree_redirect(self):
        path = self.add_submodule()
        self.commit()
        child, result = self.run_suite('clean')
        self.assert_state(child, result, 'passed', 0)
        self.git('-C', path, 'config', 'core.worktree', str(self.base / 'source'))
        (self.repo / path / 'check.sh').write_text('exit 0\n')
        self.assertEqual(self.git('status', '--porcelain', '--ignore-submodules=none'), '')
        self.assert_refused_before_launch(
            f'submodule {path!r}: Git top level differs from checkout root (check core.worktree)')

    def test_submodule_sparse_checkout(self):
        path = self.add_submodule()
        self.commit()
        self.git('-C', path, 'sparse-checkout', 'set', '--no-cone', '/*', '!/check.sh')
        self.assertFalse((self.repo / path / 'check.sh').exists())
        self.assert_refused_before_launch(f'submodule {path!r}: sparse checkout is enabled')

    def test_submodule_config_cannot_hide_untracked_file(self):
        path = self.add_submodule()
        self.commit()
        self.git('-C', path, 'config', 'status.showUntrackedFiles', 'no')
        (self.repo / path / 'extra').write_text('dirty')
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assert_refused_before_launch('HEAD changed or worktree is dirty')

    def assert_submodule_status_rejects(self, name):
        path = self.add_submodule()
        self.commit()
        self.git('-C', path, 'config', 'status.showUntrackedFiles', 'no')
        module = self.repo / path
        (module / name).write_text('changed\n')
        with patch.dict(os.environ, self.env, clear=True), self.assertRaises(ValueError) as caught:
            suite.check_checkout(module)
        self.assertEqual(str(caught.exception), 'HEAD changed or worktree is dirty')

    def test_submodule_status_rejects_untracked_file(self):
        self.assert_submodule_status_rejects('extra')

    def test_submodule_status_rejects_modified_file(self):
        self.assert_submodule_status_rejects('check.sh')

    def deinit_submodule(self, *, nested=False):
        path = self.add_submodule(nested=nested)
        self.commit()
        module = self.repo / path
        self.git('-C', str(module.parent), 'submodule', 'deinit', '-q', '--', module.name)
        self.assertTrue(self.git('-C', str(module.parent), 'submodule', 'status').startswith('-'))
        return module

    def test_uninitialized_submodule_is_allowed(self):
        module = self.deinit_submodule()
        self.assertEqual(list(module.iterdir()), [])
        child, result = self.run_suite()
        self.assert_state(child, result, 'passed', 0)
        self.assertEqual(result['submodules'], {'complete': False, 'uninitialized': ['a module']})

    def test_submodule_moved_and_populated_between_gitlinks(self):
        self.commit()
        head = self.git('rev-parse', 'HEAD')
        first, second = self.repo / 'first', self.repo / 'second'
        for module in (first, second):
            self.git('update-index', '--add', '--cacheinfo', '160000', head, module.name)
            module.mkdir()
        self.git('commit', '-qm', 'pin two gitlinks')
        current = suite.Submodules()
        check_entry = suite.check_entry

        def move_before_second(root, name, *args):
            if name == second.name:
                self.assertEqual(current.uninitialized, {first.name})
                first.rename(second)
                first.mkdir()
                (second / 'check.sh').write_text('exit 1\n')
            return check_entry(root, name, *args)

        with patch.dict(os.environ, self.env, clear=True), patch.object(suite, 'check_entry', move_before_second):
            with self.assertRaises(ValueError) as caught:
                suite.check_checkout(self.repo, submodules=current)
        self.assertEqual(str(caught.exception), "submodule 'second': populated directory without usable Git metadata")

    def test_absent_uninitialized_submodule_is_allowed(self):
        module = self.deinit_submodule()
        module.rmdir()
        self.assertFalse(module.exists())
        child, result = self.run_suite()
        self.assert_state(child, result, 'passed', 0)
        self.assertEqual(result['submodules'], {'complete': False, 'uninitialized': ['a module']})

    def test_absent_nested_submodule_is_allowed(self):
        module = self.deinit_submodule(nested=True)
        module.rmdir()
        child, result = self.run_suite()
        self.assert_state(child, result, 'passed', 0)
        self.assertEqual(result['submodules'], {'complete': False, 'uninitialized': ['a module/inner']})

    def test_submodule_restored_during_shard_stays_incomplete(self):
        path = self.add_submodule(nested=True)
        self.plant('test_a.sh', f'mv "$SUITE_ONCE" "../{path}"\n')
        self.commit()
        (self.repo / path).rename(self.base / 'once')
        child, result = self.run_suite()
        self.assert_state(child, result, 'passed', 0)
        self.assertTrue((self.repo / path / 'check.sh').is_file())
        self.assertEqual(result['submodules'], {'complete': False, 'uninitialized': [path]})

    def assert_nested_submodule_loss(self, *, empty):
        path = self.add_submodule(nested=True)
        body = f'mv "../{path}" "$SUITE_ONCE"\n'
        if empty:
            body += f'mkdir "../{path}"\n'
        self.plant('test_a.sh', body)
        self.commit()
        child, result = self.run_suite()
        self.assert_state(child, result, 'invalid', 2)
        self.assertEqual(result['reason'], f'previously initialized submodules unavailable: {[path]!r}')
        self.assertEqual(result['submodules'], {'complete': False, 'uninitialized': [path]})
        self.assertEqual(result['attempts'], {})
        self.assert_no_rerun(result)

    def test_nested_submodule_disappears_during_shard(self):
        self.assert_nested_submodule_loss(empty=False)

    def test_nested_submodule_empties_during_shard(self):
        self.assert_nested_submodule_loss(empty=True)

    def test_submodule_disappears_during_rerun(self):
        path = self.add_submodule()
        self.plant('test_a.sh', f'if mkdir "$SUITE_ONCE" 2>/dev/null; then exit 1; fi\nmv "../{path}" "$SUITE_ONCE"\n')
        self.commit()
        child, result = self.run_suite()
        self.assert_state(child, result, 'invalid', 2)
        self.assertEqual(result['reason'], f'previously initialized submodules unavailable: {[path]!r}')
        self.assertEqual(result['submodules'], {'complete': False, 'uninitialized': [path]})
        self.assertEqual([row['phase'] for row in result['attempts']['test_a.sh']], ['parallel'])

    def test_submodule_depth_limit_publishes_invalid_receipt(self):
        # Reuse one real index at every level. The finite chain ends even without the guard.
        self.commit()
        self.git('update-index', '--add', '--cacheinfo', '160000', self.git('rev-parse', 'HEAD'), 'm')
        self.git('commit', '-qm', 'pin child')
        module = self.repo
        for _ in range(suite.MAX_SUBMODULE_DEPTH + 1):
            module = module / 'm'
            module.mkdir()
            (module / '.git').write_text(f"gitdir: {self.repo / '.git'}\n")
        path = str(module.relative_to(self.repo))
        self.assert_refused_before_launch(
            f'submodule {path!r}: submodule nesting exceeds {suite.MAX_SUBMODULE_DEPTH} levels')

    def test_file_in_place_of_submodule(self):
        module = self.deinit_submodule()
        module.rmdir()
        module.write_text('replacement')
        self.assert_refused_before_launch("submodule 'a module': not a directory")

    def test_absent_submodule_does_not_hide_deleted_file(self):
        self.deinit_submodule().rmdir()
        (self.tests / 'test_a.sh').unlink()
        self.assert_refused_before_launch('HEAD changed or worktree is dirty')

    def test_absent_nested_submodule_does_not_hide_changed_parent_commit(self):
        module = self.deinit_submodule(nested=True)
        module.rmdir()
        self.git('-C', str(module.parent), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                 'commit', '--allow-empty', '-qm', 'move parent')
        self.assert_refused_before_launch('HEAD changed or worktree is dirty')

    def test_absent_nested_submodule_does_not_hide_gitmodules_edit(self):
        module = self.deinit_submodule(nested=True)
        module.rmdir()
        with (module.parent / '.gitmodules').open('a') as config:
            config.write('# changed during checkout\n')
        status = ('status', '--porcelain', '--ignore-submodules=none')
        self.assertEqual(self.git(*status), 'M "a module"')
        self.assertEqual(self.git('-C', str(module.parent), *status), 'M .gitmodules\n D inner')
        self.assert_refused_before_launch('HEAD changed or worktree is dirty')

    def test_git_overrides_pointing_elsewhere(self):
        other = self.failing_checkout()
        self.assert_refused_before_launch('GIT_DIR must be unset', env={
            'GIT_DIR': str(other / '.git'), 'GIT_WORK_TREE': str(other)})

    def test_empty_git_overrides_are_refused(self):
        self.commit()
        for key in GIT_OVERRIDES:
            with self.subTest(key=key):
                self.assert_refused_before_launch(f'{key} must be unset', tag=key, env={key: ''})

    def test_fail_once_is_observed_file_flake(self):
        self.fail_once()
        self.commit()
        child, result = self.run_suite()
        self.assert_state(child, result, 'passed_after_serial_rerun', 0)
        self.assertEqual(result['tree'], self.git('rev-parse', 'HEAD^{tree}'))
        self.assertEqual(result['recovered'], {'test_a.sh': 'failed_in_parallel_passed_serially'})
        self.assertEqual(result['first_pass_failures'], ['test_a.sh'])
        self.assertEqual([a['outcome'] for a in result['attempts']['test_a.sh']], ['FAIL', 'PASS'])
        self.assertEqual(len(result['attempts']['test_b.sh']), 1)
        row, = [json.loads(line) for line in (self.state / 'flakes.jsonl').read_text().splitlines()]
        self.assertEqual((row['file'], row['test_name'], row['identity_scope']), ('test_a.sh', 'test_a.sh', 'file'))
        self.assertEqual(row['sha'], self.git('rev-parse', 'HEAD'))
        self.assertEqual(result['not_attempted'], [])

    def test_always_failing_stops_after_one_rerun(self):
        self.plant('test_a.sh', 'exit 1\n')
        self.plant('test_b.sh', 'exit 1\n')
        self.commit()
        child, result = self.run_suite()
        self.assert_state(child, result, 'failed', 1)
        self.assertEqual(len(result['attempts']['test_a.sh']), 2)
        self.assertEqual(len(result['attempts']['test_b.sh']), 1)
        self.assertEqual(result['not_attempted'], ['test_b.sh'])

    def test_all_shards_finish_before_serial_reruns(self):
        for name in ('test_a.sh', 'test_b.sh'):
            self.plant(name, '''name=${0##*/}
if mkdir "$SUITE_ONCE-$name" 2>/dev/null; then
  echo "parallel-start $name" >> "$SUITE_EVENTS"
  sleep .2
  echo "parallel-end $name" >> "$SUITE_EVENTS"
  exit 1
fi
mkdir "$SUITE_ONCE-active" || exit 7
echo "serial-start $name" >> "$SUITE_EVENTS"
sleep .1
echo "serial-end $name" >> "$SUITE_EVENTS"
rmdir "$SUITE_ONCE-active"
''')
        self.commit()
        child, result = self.run_suite()
        self.assert_state(child, result, 'passed_after_serial_rerun', 0)
        events = (self.base / 'events').read_text().splitlines()
        first_serial = next(i for i, e in enumerate(events) if e.startswith('serial-start'))
        self.assertEqual(sum(e.startswith('parallel-end') for e in events[:first_serial]), 2)
        self.assertEqual([e.split()[0] for e in events[first_serial:]],
                         ['serial-start', 'serial-end', 'serial-start', 'serial-end'])

    def test_clean_timeout_is_rerun_with_original_deadline(self):
        self.plant('test_a.sh', '''if mkdir "$SUITE_ONCE" 2>/dev/null; then
  exec python3 -c 'import time; time.sleep(30)'
fi
''')
        self.commit()
        child, result = self.run_suite(env={'BUREAU_TEST_FILE_TIMEOUT': '1'})
        self.assert_state(child, result, 'passed_after_serial_rerun', 0)
        attempts = result['attempts']['test_a.sh']
        self.assertEqual([a['outcome'] for a in attempts], ['TIMEOUT', 'PASS'])
        self.assertEqual([a['deadline'] for a in attempts], [1, 1])
        self.assertTrue(all(a['cleanup_ok'] for a in attempts))

    def test_crashed_shard_never_reruns(self):
        path = self.tests / 'run_test_files.py'
        path.write_text(path.read_text().replace('override = timeout_override()', 'os._exit(7)'))
        self.commit()
        child, result = self.run_suite()
        self.assert_state(child, result, 'invalid', 2)
        self.assert_no_rerun(result)

    def test_nonzero_exit_without_failed_file_never_reruns(self):
        path = self.tests / 'run_test_files.py'
        path.write_text(path.read_text().replace('return int(bool(failed))', 'return 1'))
        self.commit()
        child, result = self.run_suite()
        self.assert_state(child, result, 'invalid', 2)
        self.assert_no_rerun(result)

    def test_bad_records_and_failed_cleanup_never_rerun(self):
        self.fail_once()
        path = self.tests / 'run_test_files.py'
        original = path.read_text()
        mutations = {
            'malformed': ("output.write(json.dumps(dict(file=name", "output.write('broken\\n')\n            output.write(json.dumps(dict(file=name"),
            'missing': ("output.write(json.dumps(dict(file=name", "return\n            output.write(json.dumps(dict(file=name"),
            'cleanup': ("evidence['cleanup_ok'] = True", "evidence['cleanup_ok'] = False"),
            'duplicate': ("output.flush()", "output.flush()\n            output.write(json.dumps(dict(file=name, outcome=outcome, elapsed_seconds=elapsed, deadline=timeout, **evidence)) + '\\n')"),
        }
        for tag, (old, new) in mutations.items():
            with self.subTest(fault=tag):
                path.write_text(original.replace(old, new))
                self.commit()
                child, result = self.run_suite(tag)
                self.assert_state(child, result, 'invalid', 2)
                self.assert_no_rerun(result)

    def test_vanished_selected_file_is_reported_missing(self):
        path = self.tests / 'run_test_files.py'
        path.write_text(path.read_text().replace('for name in names:',
                        "for name in names:\n            Path(name).unlink()"))
        self.commit()
        child, result = self.run_suite()
        self.assert_state(child, result, 'invalid', 2)
        self.assert_no_rerun(result)
        # Also exercise the opt-in MISSING record without Git integrity masking it.
        records = self.base / 'missing.jsonl'
        # Use the unchanged runner for a genuinely already-missing selection.
        shutil.copy2(ROOT / 'tests/run_test_files.py', self.tests / 'run_test_files.py')
        subprocess.run([sys.executable, '-I', str(self.tests / 'run_test_files.py'), 'test_gone.sh'],
                       cwd=self.tests, env={**self.env, 'BUREAU_TEST_RESULTS': str(records)}, check=False,
                       capture_output=True, timeout=5)
        row, = [json.loads(line) for line in records.read_text().splitlines()]
        self.assertEqual(row['outcome'], 'MISSING')

    def test_dirty_worktree_is_invalid(self):
        self.commit()
        self.plant('test_a.sh', 'exit 1\n')
        child, result = self.run_suite()
        self.assert_state(child, result, 'invalid', 2)
        self.assertEqual(result['shards'], [])

    def test_moved_head_is_invalid(self):
        self.plant('test_a.sh', 'echo moved > moved && git add moved && git commit -qm moved\n')
        self.commit()
        tree = self.git('rev-parse', 'HEAD^{tree}')
        child, result = self.run_suite()
        self.assert_state(child, result, 'invalid', 2)
        self.assertEqual(result['reason'], 'HEAD changed or worktree is dirty')
        self.assertNotEqual(tree, self.git('rev-parse', 'HEAD^{tree}'))
        self.assertEqual(result['tree'], tree)
        self.assert_no_rerun(result)

    def test_rerun_budget_uses_expected_seconds(self):
        self.fail_once()
        self.weights(**{'test_a.sh': 2193})
        self.commit()
        child, result = self.run_suite()
        self.assert_state(child, result, 'passed_after_serial_rerun', 0)
        self.assertEqual(result['attempts']['test_a.sh'][1]['deadline'], 6579)
        # A different, over-budget file set never gets a serial attempt.
        self.plant('test_a.sh', 'exit 1\n')
        self.weights(**{'test_a.sh': 3601})
        self.commit()
        child, result = self.run_suite('over')
        self.assert_state(child, result, 'failed', 1)
        self.assertIn('budget', result['reason'])
        self.assert_no_rerun_for_tag(result, 'over')

    def assert_no_rerun_for_tag(self, result, tag):
        self.assertEqual(result['rerun_logs'], {})
        self.assertFalse(list(self.out.glob(f'suite-{tag}-rerun-*.log')))

    def test_more_than_five_failures_never_reruns(self):
        for letter in 'abcdef':
            self.plant(f'test_{letter}.sh', 'exit 1\n')
        self.weights()
        self.commit()
        child, result = self.run_suite()
        self.assert_state(child, result, 'failed', 1)
        self.assertEqual(len(result['not_attempted']), 6)
        self.assert_no_rerun(result)

    def test_refuses_ci_and_partial_selection(self):
        self.commit()
        for key in ('CI', 'GITHUB_ACTIONS', 'BUREAU_TEST_SHARD', 'BUREAU_TEST_MANIFEST'):
            with self.subTest(key=key):
                child, result = self.run_suite(env={key: ''})
                self.assertEqual(child.returncode, 2, child.stderr)
                self.assertIsNone(result)
        child, _ = self.run_suite(extra=('--out', str(self.repo / 'logs')))
        self.assertEqual(child.returncode, 2)
        child, _ = self.run_suite(extra=('--state-dir', str(self.repo / 'state')))
        self.assertEqual(child.returncode, 2)

    def test_nested_runner_cannot_write_suite_records(self):
        self.plant('test_a.sh', 'python3 -I run_test_files.py test_b.sh\n')
        self.commit()
        child, result = self.run_suite()
        self.assert_state(child, result, 'passed', 0)
        self.assertEqual(len(result['attempts']['test_b.sh']), 1, result)

    def test_direct_run_sh_never_retries(self):
        self.fail_once()
        self.commit()
        child = subprocess.run(['bash', 'tests/run.sh'], cwd=self.repo, env=self.env,
                               capture_output=True, text=True, timeout=10)
        self.assertEqual(child.returncode, 1, child.stdout + child.stderr)
        self.assertIn('Results: 1 passed, 1 failed', child.stdout)
        self.assertNotIn('rerun', child.stdout)

    def observation(self, sha, tag=None):
        return dict(sha=sha, tag=tag or sha, recovered={'test_a.sh': 'failed_in_parallel_passed_serially'})

    def synthetic_suite(self, tag='sample', recovered=False):
        self.out.mkdir(exist_ok=True)
        run = suite.Suite(suite.argparse.Namespace(out=self.out, tag=tag, project='sample',
                                                 state_dir=self.state))
        run.files = ['test_a.sh']
        row = dict(file='test_a.sh', outcome='PASS', phase='parallel', log='parallel.log',
                   deadline=600, elapsed_seconds=1, cleanup_ok=True)
        run.result.update(state='passed', sha='a' * 40, tree='b' * 40,
                          shards=[dict(files=run.files, log=row['log'], exit_code=0)],
                          attempts={'test_a.sh': [row]})
        if recovered:
            run.result.update(state='passed_after_serial_rerun', recovered=self.observation('a')['recovered'],
                              first_pass_failures=run.files, rerun_logs={'test_a.sh': 'serial.log'})
            run.result['shards'][0]['exit_code'] = 1
            run.result['attempts']['test_a.sh'].append(dict(row, phase='serial', log='serial.log'))
            row['outcome'] = 'FAIL'
        return run

    def test_inconsistent_green_is_not_published(self):
        run = self.synthetic_suite()
        run.result['attempts'].clear()
        with patch.object(run, 'execute'), patch.object(run, 'integrity'):
            self.assertEqual(run.run(), 2)
        receipt = json.loads((self.out / 'suite-sample-result.json').read_text())
        self.assertEqual((receipt['state'], receipt['reason']), ('invalid', 'inconsistent suite receipt'))

    def test_signal_at_publication_commit(self):
        real_fsync, real_replace = os.fsync, os.replace
        for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            for phase in ('before', 'after'):
                with self.subTest(signal=signum, phase=phase):
                    run = self.synthetic_suite(f'{signum}-{phase}')
                    published, injected = [], []

                    def fsync(fd):
                        real_fsync(fd)
                        if phase == 'before' and not injected:
                            injected.append(True)
                            signal.raise_signal(signum)

                    def replace(source, target):
                        published.append(json.loads(Path(source).read_text())['state'])
                        real_replace(source, target)
                        if phase == 'after' and not injected:
                            injected.append(True)
                            signal.raise_signal(signum)

                    with patch.object(run, 'execute'), patch.object(run, 'integrity'), \
                            patch.object(suite.os, 'fsync', side_effect=fsync), \
                            patch.object(suite.os, 'replace', side_effect=replace):
                        code = run.run()
                    result = json.loads((self.out / f'suite-{run.args.tag}-result.json').read_text())
                    self.assertEqual(code, 130 if phase == 'before' else 0)
                    self.assertEqual(result['state'], 'cancelled' if phase == 'before' else 'passed')
                    self.assertEqual(published, [result['state']], 'publication must have one commit')

    def test_publication_failure_leaves_no_green_receipt(self):
        real_replace = os.replace
        for cancelled in (False, True):
            for fallback_works in (False, True):
                with self.subTest(cancelled=cancelled, fallback_works=fallback_works):
                    run = self.synthetic_suite(f'{cancelled}-{fallback_works}')
                    path = self.out / f'suite-{run.args.tag}-result.json'
                    path.write_text(json.dumps(run.result))  # An old green must not survive failure.
                    attempts = []

                    def replace(source, target):
                        attempts.append(json.loads(Path(source).read_text())['state'])
                        if len(attempts) == 1:
                            if cancelled:
                                signal.raise_signal(signal.SIGTERM)
                            raise OSError('publication failed')
                        if not fallback_works:
                            raise OSError('fallback failed')
                        real_replace(source, target)

                    errors = io.StringIO()
                    with patch.object(run, 'execute'), patch.object(run, 'integrity'), \
                            patch.object(suite.os, 'replace', side_effect=replace), \
                            patch.object(suite.sys, 'stderr', errors):
                        code = run.run()
                    self.assertEqual(code, 130 if cancelled else 2)
                    if fallback_works:
                        self.assertEqual(json.loads(path.read_text())['state'],
                                         'cancelled' if cancelled else 'invalid')
                    else:
                        self.assertFalse(path.exists())
                        self.assertIn('fallback failed', errors.getvalue())
                    self.assertEqual(list(self.out.glob('tmp*')), [])

    def test_signal_during_cleanup_finishes_test_group(self):
        self.plant('test_a.sh', '''exec python3 - <<'PY'
import signal, subprocess, sys
member = subprocess.Popen([sys.executable, '-c',
    'import signal; signal.signal(signal.SIGTERM, signal.SIG_IGN); '
    'print("ready", flush=True); signal.pause()'], stdout=subprocess.PIPE, text=True)
assert member.stdout.readline() == 'ready\\n'
PY
''')
        real_popen, real_stop = subprocess.Popen, runner.stop_group
        groups, cleaned = [], []

        def launch(*args, **kwargs):
            if args[0] != ['bash', 'test_a.sh']:  # Group inspection also launches ps on macOS.
                return real_popen(*args, **kwargs)
            child = real_popen(*args, cwd=self.tests, **kwargs)
            self.children.append(child)
            groups.append(child.pid)
            return child

        def stop(child):
            signal.raise_signal(signal.SIGTERM)  # The leader exited; its resistant member remains.
            real_stop(child)
            cleaned.append(child.pid)

        def interrupted(signum, frame):
            raise KeyboardInterrupt

        previous = signal.signal(signal.SIGTERM, interrupted)
        try:
            with patch.dict(os.environ, {**self.env, 'BUREAU_TEST_RESULTS': str(self.base / 'records')},
                            clear=True), patch.object(runner.subprocess, 'Popen', side_effect=launch), \
                    patch.object(runner, 'stop_group', side_effect=stop), \
                    tempfile.TemporaryFile(mode='w+', dir=self.base) as log:
                with self.assertRaises(KeyboardInterrupt):
                    runner.run_file('test_a.sh', 5, log, {})
            self.assertEqual(cleaned, groups)
            self.assertEqual(len(groups), 1)
            self.assertFalse(process_group_running(groups[0]), 'test group survived or inspection unavailable')
        finally:
            signal.signal(signal.SIGTERM, previous)
            for group in groups:
                try:
                    os.killpg(group, signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def test_unterminated_ledger_is_invalid_without_mutation(self):
        suite.ledger(self.state, self.observation('old'), now=1000000)
        path = self.state / 'flakes.jsonl'
        original = path.read_bytes().rstrip(b'\n')
        path.write_bytes(original)
        run = self.synthetic_suite(recovered=True)
        with patch.object(run, 'execute'), patch.object(run, 'integrity'):
            code = run.run()
        result = json.loads((self.out / 'suite-sample-result.json').read_text())
        self.assertEqual(code, 2)
        self.assertEqual(result['state'], 'invalid')
        self.assertIn('newline', result['reason'])
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list((self.state / 'proposals').glob('*.json')), [])

    def test_malformed_proposals_are_invalid_before_ledger_append_or_resolve(self):
        proposal_id = 'a' * 32
        valid = dict(id=proposal_id, file='test_a.sh', status='open', shas=['old'],
                     run_tags=['old'], created_at=suite.utc(1000000))
        defects = [('not-object', [], proposal_id),
                   ('stem-mismatch', valid, 'b' * 32)]
        for key in valid:
            defects.append((f'missing-{key}', {k: v for k, v in valid.items() if k != key}, proposal_id))
        for key, values in {
                'id': [None, 7, 'A' * 32, 'g' * 32, 'a' * 31],
                'file': [None, 7], 'status': ['unknown', None],
                'shas': [[], 'old', [7]], 'run_tags': [[], 'old', [7]],
                'created_at': ['not-a-date', None, 7],
                'resolved_at': [suite.utc(1000001), None],
        }.items():
            for index, value in enumerate(values):
                defects.append((f'bad-{key}-{index}', {**valid, key: value}, proposal_id))
        for index, value in enumerate((None, 7, 'not-a-date')):
            defects.append((f'bad-resolved-date-{index}',
                            {**valid, 'status': 'resolved', 'resolved_at': value}, proposal_id))
        defects.append(('missing-resolved-date', {**valid, 'status': 'resolved'}, proposal_id))
        defects.append(('unknown-resolved-status', {**valid, 'status': 'unknown',
                                                   'resolved_at': suite.utc(1000001)}, proposal_id))
        for index, (label, proposal, stem) in enumerate(defects):
            with self.subTest(defect=label):
                run = self.synthetic_suite(str(index), recovered=True)
                run.args.state_dir = self.base / f'state-{index}'
                directory = run.args.state_dir / 'proposals'
                directory.mkdir(parents=True)
                path = directory / (stem + '.json')
                original = json.dumps(proposal).encode()
                path.write_bytes(original)
                with patch.object(run, 'execute'), patch.object(run, 'integrity'):
                    code = run.run()
                result = json.loads((self.out / f'suite-{index}-result.json').read_text())
                self.assertEqual(code, 2)
                self.assertEqual(result['state'], 'invalid')
                self.assertFalse((run.args.state_dir / 'flakes.jsonl').exists())
                command = ['run_suite.py', '--state-dir', str(run.args.state_dir),
                           '--project', 'sample', '--resolve-proposal', stem]
                with patch.dict(os.environ, self.env, clear=True), patch.object(sys, 'argv', command):
                    with self.assertRaises((ValueError, TypeError, KeyError)):
                        suite.main()
                self.assertEqual(path.read_bytes(), original)

    def test_ledger_three_shas_replay_and_open_proposal(self):
        for sha in ('a', 'a', 'b', 'c'):
            ids = suite.ledger(self.state, self.observation(sha), now=1000000)
        self.assertEqual(len(ids), 1)
        suite.ledger(self.state, self.observation('c'), now=1000001)
        suite.ledger(self.state, self.observation('d'), now=1000002)
        self.assertEqual(len(list((self.state / 'proposals').glob('*.json'))), 1)
        rows = (self.state / 'flakes.jsonl').read_text().splitlines()
        self.assertEqual(len(rows), 4)
        proposal = json.loads(next((self.state / 'proposals').glob('*.json')).read_text())
        self.assertEqual(proposal['shas'], ['a', 'b', 'c'])
        self.assertEqual(proposal['run_tags'], ['a', 'b', 'c'])

    def test_ledger_window_boundary_and_same_sha_does_not_refresh(self):
        now = 1000000
        suite.ledger(self.state, self.observation('old'), now=now - 604801)
        suite.ledger(self.state, self.observation('edge'), now=now - 604800)
        suite.ledger(self.state, self.observation('old', 'repeat'), now=now)
        suite.ledger(self.state, self.observation('second'), now=now)
        self.assertEqual(list((self.state / 'proposals').glob('*.json')), [])
        suite.ledger(self.state, self.observation('third'), now=now)
        proposal = json.loads(next((self.state / 'proposals').glob('*.json')).read_text())
        self.assertEqual(proposal['shas'], ['edge', 'second', 'third'])

    def test_resolved_proposal_starts_a_new_episode(self):
        for sha in 'abc':
            ids = suite.ledger(self.state, self.observation(sha), now=1000000)
        suite.ledger(self.state, resolve=ids[0], now=1000001)
        suite.ledger(self.state, self.observation('d'), now=1000001)
        for sha in 'ab':
            self.assertEqual(suite.ledger(self.state, self.observation(sha, 'new-' + sha), now=1000002), [])
        suite.ledger(self.state, self.observation('c', 'new-c'), now=1000002)
        proposals = [json.loads(p.read_text()) for p in (self.state / 'proposals').glob('*.json')]
        self.assertEqual(sorted(p['status'] for p in proposals), ['open', 'resolved'])
        self.assertEqual(next(p for p in proposals if p['status'] == 'open')['shas'], ['a', 'b', 'c'])

    def test_proposal_reconciliation_after_write_failure(self):
        for sha in 'ab':
            suite.ledger(self.state, self.observation(sha), now=1000000)
        with patch.object(suite, 'atomic_json', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                suite.ledger(self.state, self.observation('c'), now=1000000)
        suite.ledger(self.state, self.observation('c'), now=1000001)
        self.assertEqual(len((self.state / 'flakes.jsonl').read_text().splitlines()), 3)
        self.assertEqual(len(list((self.state / 'proposals').glob('*.json'))), 1)

    def test_failed_ledger_write_prevents_green(self):
        self.fail_once()
        path = self.tests / 'run_suite.py'
        source = path.read_text()
        needle = "with path.open('a') as output:"
        self.assertEqual(source.count(needle), 1)
        path.write_text(source.replace(needle, "raise OSError('ledger write failed')\n                " + needle))
        self.commit()
        child, result = self.run_suite()
        self.assert_state(child, result, 'invalid', 2)
        self.assertEqual(result['attempts']['test_a.sh'][1]['outcome'], 'PASS')

    def test_passed_state_and_private_default_state_paths(self):
        self.fail_once()
        self.commit()
        for tag, xdg in (('xdg', True), ('fallback', False)):
            command = self.command(tag)
            del command[-2:]  # Exercise defaults without ever using the real home/state.
            env = self.env.copy()
            if not xdg:
                env.pop('XDG_STATE_HOME')
                (self.base / 'once-test_a.sh').rmdir()
            child = subprocess.run(command, cwd=self.repo, env=env, capture_output=True, text=True, timeout=10)
            result = json.loads((self.out / f'suite-{tag}-result.json').read_text())
            self.assert_state(child, result, 'passed_after_serial_rerun', 0)
            state = self.base / ('state-home' if xdg else 'home/.local/state')
            self.assertTrue((state / 'bureau/suites/sample/flakes.jsonl').is_file())
        child, result = self.run_suite('clean')
        self.assert_state(child, result, 'passed', 0)
        self.assertEqual(result['recovered'], {})
        self.assert_no_rerun_for_tag(result, 'clean')

    def test_selection_must_be_exhaustive(self):
        script = self.tests / 'run.sh'
        script.write_text(script.read_text().replace("print('\\n'.join(sorted(shards[index - 1])))",
                                                   "print('test_a.sh')"))
        self.commit()
        child, result = self.run_suite()
        self.assert_state(child, result, 'invalid', 2)
        self.assertEqual(result['shards'], [])

    def signal_case(self, phase):
        self.plant('test_a.sh', '''if [ "$SUITE_SIGNAL_PHASE" = serial ] && mkdir "$SUITE_ONCE" 2>/dev/null; then exit 1; fi
exec python3 - <<'PY'
import os, signal, subprocess, sys, time
from pathlib import Path
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
def stop(signum, frame):
    child.terminate()
    child.wait(timeout=2)
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
Path(os.environ['SUITE_EVENTS']).write_text(str(os.getpid()))
time.sleep(30)
PY
''')
        self.commit()
        child = subprocess.Popen(self.command(), cwd=self.repo,
                                 env={**self.env, 'SUITE_SIGNAL_PHASE': phase},
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.children.append(child)
        end = time.monotonic() + 8
        while not (self.base / 'events').exists():
            self.assertIsNone(child.poll())
            self.assertLess(time.monotonic(), end, 'fixture never started')
            time.sleep(.02)
        group = int((self.base / 'events').read_text())
        child.send_signal(signal.SIGHUP if phase == 'serial' else signal.SIGINT)
        self.assertEqual(child.wait(timeout=10), 130)
        result = json.loads((self.out / 'suite-sample-result.json').read_text())
        self.assertEqual(result['state'], 'cancelled')
        self.assertFalse(process_group_running(group), f'test group {group} survived or inspection unavailable')
        self.assertEqual(bool(result['rerun_logs']), phase == 'serial')

    def test_signal_during_shard_cleans_test_group(self):
        self.signal_case('parallel')

    def test_signal_during_rerun_cleans_test_group(self):
        self.signal_case('serial')

    def test_opt_in_records_and_legacy_missing_skip(self):
        self.commit()
        for opt in (False, True):
            records = self.base / 'records.jsonl'
            env = {**self.env, **({'BUREAU_TEST_RESULTS': str(records)} if opt else {})}
            child = subprocess.run([sys.executable, '-I', str(self.tests / 'run_test_files.py'),
                                    'test_gone.sh', 'test_a.sh'], cwd=self.tests, env=env,
                                   text=True, capture_output=True, timeout=5)
            self.assertEqual(child.returncode, int(opt), child.stdout + child.stderr)
            if opt:
                rows = [json.loads(line) for line in records.read_text().splitlines()]
                self.assertEqual([r['outcome'] for r in rows], ['MISSING', 'PASS'])
                self.assertEqual(rows[1]['deadline'], 600)
            else:
                self.assertFalse(records.exists())
                self.assertIn('Results: 1 passed, 0 failed', child.stdout)
        self.assertFalse(list(self.base.rglob('__pycache__')))

    def test_pending_launch_signal_still_cleans_group(self):
        child = Mock(pid=12345)
        events = []

        def mask(how, signals):
            events.append(how)
            if how == signal.SIG_SETMASK:
                raise KeyboardInterrupt  # Pending signal is delivered at unmask.
            return set()

        with patch.object(runner.signal, 'pthread_sigmask', side_effect=mask), \
                patch.object(runner.subprocess, 'Popen', return_value=child), \
                patch.object(runner, 'stop_group') as stop:
            with self.assertRaises(KeyboardInterrupt):
                runner.run_file('test_a.sh', 600, io.StringIO(), {})
        self.assertEqual(events, [signal.SIG_BLOCK, signal.SIG_SETMASK,
                                  signal.SIG_BLOCK, signal.SIG_SETMASK])
        stop.assert_called_once_with(child)
        child.wait.assert_not_called()


if __name__ == '__main__':
    unittest.main()
