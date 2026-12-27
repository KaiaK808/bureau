#!/bin/bash
# The wait scale belongs to the test harness.
set -euo pipefail
source "$(dirname "$0")/lib/pr5-interrupt.sh"

python3 -B - "$PR5_ROOT" <<'PY'
from pathlib import Path
import stat
import sys
import tempfile
import unittest

root = Path(sys.argv.pop(1))


def files(directory):
    if directory.is_symlink():
        raise ValueError(f'Directory symlink: {directory}')
    for path in directory.iterdir():
        mode = path.stat().st_mode
        if stat.S_ISDIR(mode):
            yield from files(path)
        elif stat.S_ISREG(mode):
            yield path


def mentions(repo, *, report=False):
    found = []
    counts = {}
    for tree in ('templates', 'scripts'):
        counts[tree] = 0
        for path in files(repo / tree):
            if b'BUREAU_TEST_WAIT_SCALE' in path.read_bytes():
                found.append(path.relative_to(repo))
            counts[tree] += 1
        if report:
            print(f'{tree}/: scanned {counts[tree]} files')
    for tree, count in counts.items():
        if not count:
            raise ValueError(f'No regular files in {tree}/')
    return sorted(found)


try:
    found = mentions(root, report=True)
except (OSError, ValueError) as error:
    raise SystemExit(str(error))
if found:
    raise SystemExit('Product files mention BUREAU_TEST_WAIT_SCALE: ' + ', '.join(map(str, found)))


class GuardTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.repo = Path(scratch.name)
        (self.repo / 'templates').mkdir()
        (self.repo / 'templates/clean').touch()

    def test_missing_and_empty_scripts(self):
        with self.assertRaises(FileNotFoundError):
            mentions(self.repo)
        (self.repo / 'scripts').mkdir()
        with self.assertRaisesRegex(ValueError, 'No regular files in scripts/'):
            mentions(self.repo)

    def test_directory_symlink(self):
        (self.repo / 'scripts').mkdir()
        (self.repo / 'scripts/clean').touch()
        target = self.repo / 'target'
        target.mkdir()
        (target / 'probe').write_text('echo "$BUREAU_TEST_WAIT_SCALE"\n')
        (self.repo / 'templates/scripts').symlink_to(target, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'Directory symlink'):
            mentions(self.repo)

    def test_planted_mentions(self):
        planted = [Path('scripts/probe'), Path('templates/scripts/probe')]
        for path in planted:
            (self.repo / path).parent.mkdir()
            (self.repo / path).write_text('# BUREAU_TEST_WAIT_SCALE\n')
        self.assertEqual(mentions(self.repo), planted)


unittest.main()
PY

pr5_setup
trap pr5_teardown EXIT
pr5_new_repo
export BUREAU_TEST_WAIT_SCALE=3 PROBE="$SB/probe-started"
# Both entrypoints call dirname before loading configuration.
cat > "$SB/bin/dirname" <<'PROBE'
#!/bin/bash
printf '%s\n' "${BUREAU_TEST_WAIT_SCALE-unset}" >> "$PROBE"
command -p dirname "$@"
PROBE
chmod +x "$SB/bin/dirname"

check_probe() {
  [ "$(sort -u "$PROBE")" = unset ] && [ "$BUREAU_TEST_WAIT_SCALE" = 3 ] || {
    echo "FAIL wait scale isolation for $1" >&2
    exit 1
  }
}

BUREAU_DRY_RUN=1 pr5_worker probe workspace
[ "$RC" = 0 ] || { echo "$ERR" >&2; exit 1; }
check_probe worker
pr5_shepherd_start --help
wait "$SHEP_PID"
check_probe shepherd
echo 'PASS product files and worker launches keep the wait scale in the harness'
