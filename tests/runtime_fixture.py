"""Support files and exact child-environment checks for private runtime fixtures."""
from pathlib import Path
import os
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]
PROVIDER_SUPPORT = ('bureau-evidence.py', 'bureau-gates.py', 'bureau-activity.py',
                    'bureau-ticket.py', 'bureau-process.py', 'bureau-boundary.py',
                    'bureau-insights.sh', 'bureau-test-wrapper.py', 'bureau-review-config.py')


def copy_provider_support(source, destination):
    """Keep mutated provider copies usable without replacing the provider itself."""
    for name in PROVIDER_SUPPORT:
        shutil.copy(Path(source) / name, Path(destination) / name)


def without_boundary(test, environ, directory, original_path):
    """Validate mandatory boundary values before comparing every other value."""
    directory = Path(directory).resolve()
    test.assertTrue((directory / 'git').is_file(), 'boundary wrapper missing')
    test.assertTrue((directory.parent / 'result.json').is_file(), 'boundary run metadata missing')
    test.assertEqual(environ.get('PATH'), str(directory) + os.pathsep + original_path)
    test.assertEqual(environ.get('GIT_EXEC_PATH'), str(directory))
    test.assertRegex(environ.get('BUREAU_ACTIVITY_OWNER', ''), r'^[0-9a-f]{32}$')
    config = Path(environ.get('GH_CONFIG_DIR', ''))
    test.assertEqual(config.parent, directory)
    test.assertRegex(config.name, r'^gh-empty-[a-z0-9_]+$')
    test.assertEqual(environ.get('GH_PROMPT_DISABLED'), '1')
    test.assertEqual(environ.get('GIT_TERMINAL_PROMPT'), '0')
    result = dict(environ)
    result['PATH'] = original_path
    del result['GIT_EXEC_PATH']
    del result['BUREAU_ACTIVITY_OWNER']
    del result['GH_CONFIG_DIR']
    del result['GH_PROMPT_DISABLED']
    return result


def confine_codex_tmp(scripts):
    """Namespace private fixture allocations for a workspace-confined run."""
    prefix = os.environ.get('BUREAU_TEST_CODEX_TMP_PREFIX', '')
    if not Path(prefix).is_absolute(): return
    scripts = Path(scripts).resolve()
    parent = Path(prefix).parent.resolve()
    assert parent.is_dir() and parent != scripts.parent and scripts.parent not in parent.parents
    path = scripts / 'bureau-provider.py'
    source = path.read_text()
    anchor = "prefix='bureau-codex-'"
    replacement = 'prefix=' + repr(prefix)
    if replacement in source: return
    assert source.count(anchor) == 1, 'Codex allocation prefix changed'
    path.write_text(source.replace(anchor, replacement))


def wrapper_helpers(config=ROOT / 'templates/scripts/bureau-config.sh'):
    source = Path(config).read_text()
    start = '# Freeze trusted wrapper policy before a stage can run project/provider code.\n'
    end = '# File overlap admission.'
    if source.count(start) != 1 or source.count('\n' + end) != 1:
        raise AssertionError('production wrapper helper boundaries changed')
    block = source[source.index(start):source.index('\n' + end) + 1]
    for name in ('bureau_test_wrapper_init', 'bureau_test_wrapper_cleanup', 'bureau_wrapper_begin',
                 'bureau_wrapper_coordinator', 'bureau_wrapper_capture', 'bureau_wrapper_stopped',
                 'bureau_test_clock', 'bureau_wrapped_test'):
        if block.count('\n' + name + '() {\n') != 1:
            raise AssertionError('missing production wrapper helper ' + name)
    return block


def copy_runtime_scripts(destination):
    subprocess.run(['/bin/bash', '-euc',
                    'source "$1"; trap - EXIT; SCRIPTS_DIR="$2"; copy_runtime_scripts',
                    'runtime-fixture', str(ROOT / 'tests/lib/harness.sh'), str(destination)],
                   check=True, timeout=10)


if __name__ == '__main__':
    import sys
    if sys.argv[1] == '--wrapper-helpers':
        print(wrapper_helpers(sys.argv[2]), end='')
    else:
        confine_codex_tmp(sys.argv[1])
