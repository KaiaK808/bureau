#!/bin/bash
# The wait scale belongs to the test harness.
set -euo pipefail
source "$(dirname "$0")/lib/pr5-interrupt.sh"

python3 -B - "$PR5_ROOT" <<'PY'
from pathlib import Path
import shutil
import sys
import tempfile

root = Path(sys.argv[1])


def mentions(repo):
    return sorted(path.relative_to(repo) for tree in ('templates', 'scripts')
                  for path in (repo / tree).rglob('*')
                  if path.is_file() and b'BUREAU_TEST_WAIT_SCALE' in path.read_bytes())


found = mentions(root)
if found:
    raise SystemExit('Product files mention BUREAU_TEST_WAIT_SCALE: ' + ', '.join(map(str, found)))

with tempfile.TemporaryDirectory() as scratch:
    copy = Path(scratch)
    planted = [Path('scripts/probe'), Path('templates/scripts/probe')]
    for tree in ('scripts', 'templates'):
        shutil.copytree(root / tree, copy / tree)
    for path in planted:
        (copy / path).write_text('# BUREAU_TEST_WAIT_SCALE\n')
    if mentions(copy) != planted:
        raise SystemExit('Wait scale guard missed a planted mention')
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
