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
