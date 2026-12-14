"""Install an offline gh double for stages whose fixture has no open PR."""
from pathlib import Path
import shutil
import sys


def install(directory):
    """Answer only the boundary's exact PR lookup; reject all other commands."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / 'gh'
    shutil.copyfile(__file__, target)
    # Use the same interpreter as the test, including when PATH is isolated.
    source = target.read_text()
    target.write_text('#!' + sys.executable + '\n' + source)
    target.chmod(0o755)


def main(args):
    if len(args) == 2 and args[0] == '--install':
        install(args[1])
        return 0
    if (len(args) == 8 and args[:3] == ['pr', 'list', '--head'] and args[3]
            and args[4:] == ['--json', 'number', '--jq', '.[0].number']):
        # gh's jq projection of an empty PR list emits no value. With no PR
        # pinned, the boundary makes no repo identity or PR snapshot calls.
        return 0
    print('Unexpected offline boundary gh command: ' + repr(args), file=sys.stderr)
    return 97


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
