"""Give an existing clean fixture head the production publication receipt."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'templates/scripts'


def private_git_homes(root):
    # Boundary local reads drop Git configuration overrides and rediscover both homes.
    home, xdg = Path(root) / 'home', Path(root) / 'xdg'
    home.mkdir()
    xdg.mkdir()
    return dict(HOME=str(home), XDG_CONFIG_HOME=str(xdg))


def publish_existing(repo, branch):
    with tempfile.TemporaryDirectory() as root:
        with patch.dict(os.environ, **private_git_homes(root), GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_CONFIG_NOSYSTEM='1', GIT_ALLOW_PROTOCOL='file'):
            _publish_existing(repo, branch)


def _publish_existing(repo, branch):
    # Use real local Git, independent of a fixture's service/event doubles.
    git = shutil.which('git')
    def run(*args):
        return subprocess.check_output([git, '-C', str(repo), *args], text=True,
                                       stderr=subprocess.DEVNULL).strip()
    before = run('symbolic-ref', '--short', 'HEAD')
    run('checkout', '-q', branch)
    try:
        spec = importlib.util.spec_from_file_location('fixture_publication', SCRIPTS / 'bureau-boundary.py')
        boundary = importlib.util.module_from_spec(spec); spec.loader.exec_module(boundary)
        common = Path(run('rev-parse', '--git-common-dir'))
        if not common.is_absolute(): common = Path(repo) / common
        state = common / 'bureau/fixture-publications' / (uuid.uuid4().hex + '.json')
        snapshot = state.with_suffix('.snapshot')
        # 4e54ee0 requires exact-head proof even without charter enrollment.
        # Produce it with the real validator and publisher, never a forged record
        # or a disabled merge predicate. All remotes in callers are local files.
        b = boundary.Boundary(repo, state)
        assert b.begin(branch, 'main', '', snapshot, 'implement') == 0
        assert b.end(snapshot, state.with_suffix('.attempts')) == 0
        assert b.publish(branch, 'main', '', run('rev-parse', 'HEAD'), None) == 0
    finally:
        run('checkout', '-q', before)
