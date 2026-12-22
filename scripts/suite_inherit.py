#!/usr/bin/env python3
"""Check whether a candidate commit can inherit a green full-suite receipt."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

# Mirror tests/run_suite.py so this helper runs without importing the test harness.
GREEN = ('passed', 'passed_after_serial_rerun')
OBJECT_ID = re.compile(r'[0-9a-fA-F]{40}')


def rev_parse(revision):
    return subprocess.run(
        ['git', '--no-replace-objects', 'rev-parse', '--verify', '--end-of-options', revision],
        env={**os.environ, 'GIT_NO_LAZY_FETCH': '1'}, check=True, capture_output=True, timeout=15,
    ).stdout.decode('ascii').strip()


def refuse(reason):
    print(f'refused: {reason}')
    return 1


def main():
    if len(sys.argv) != 3:
        return refuse('expected a receipt and a candidate ref')
    path, candidate = sys.argv[1:]
    try:
        receipt = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError, RecursionError):
        return refuse('invalid receipt')
    if not isinstance(receipt, dict):
        return refuse('invalid receipt')
    if receipt.get('state') not in GREEN:
        return refuse('not green')
    sha, tree = receipt.get('sha'), receipt.get('tree')
    if not isinstance(sha, str) or not OBJECT_ID.fullmatch(sha):
        return refuse('invalid sha')
    if tree is None:
        return refuse('missing tree')
    if not isinstance(tree, str) or not OBJECT_ID.fullmatch(tree):
        return refuse('invalid tree')

    sha, tree = sha.lower(), tree.lower()
    try:
        # A tree object itself also resolves with ^{tree}. Require actual commits.
        if rev_parse(sha + '^{commit}') != sha or rev_parse(sha + '^{tree}') != tree:
            return refuse('receipt tree does not match its own commit')
        candidate_sha = rev_parse(candidate + '^{commit}')
        if rev_parse(candidate_sha + '^{tree}') != tree:
            return refuse('candidate tree differs')
    except subprocess.CalledProcessError:
        return refuse('unknown ref')
    except (OSError, subprocess.TimeoutExpired):
        return refuse('git failed')
    print(f'suite inherited from {sha}, tree {tree}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
