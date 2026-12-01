"""Share production shell excerpts and the harness's runtime copy inventory."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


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
    print(wrapper_helpers(Path(sys.argv[1])), end='')
