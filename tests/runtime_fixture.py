"""Support files and exact child-environment checks for private runtime fixtures."""
from pathlib import Path
import os
import shutil


PROVIDER_SUPPORT = ('bureau-evidence.py', 'bureau-gates.py', 'bureau-activity.py',
                    'bureau-ticket.py', 'bureau-process.py', 'bureau-boundary.py',
                    'bureau-insights.sh')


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


if __name__ == '__main__':
    import sys
    confine_codex_tmp(sys.argv[1])
