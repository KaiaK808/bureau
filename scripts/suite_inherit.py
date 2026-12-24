#!/usr/bin/env python3
"""Check whether a candidate commit can inherit a green full-suite receipt."""
import json
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tests'))
from run_suite import OBJECT_ID, check_git_environment, git, git_result, is_green, tracked_tests


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError('duplicate receipt field')
    return fields


def resolve_candidate(name):
    # Git can warn about a branch/tag collision and still exit 0 with the tag.
    result = git_result('-c', 'core.warnAmbiguousRefs=true', 'rev-parse', '--verify',
                        '--end-of-options', name + '^{commit}')
    if b'is ambiguous' in result.stderr:
        raise ValueError(f'ambiguous ref {name}')
    result.check_returncode()
    return result.stdout.decode('ascii').strip()


def refuse(reason):
    print(f'refused: {reason}')
    return 1


def main():
    if len(sys.argv) != 3:
        return refuse('expected a receipt and a candidate ref')
    path, candidate = sys.argv[1:]
    try:
        check_git_environment()
    except ValueError as error:
        return refuse(error)
    try:
        receipt = json.loads(Path(path).read_text(encoding='utf-8'), object_pairs_hook=unique_fields)
    except (OSError, ValueError, RecursionError):
        return refuse('invalid receipt')
    if not isinstance(receipt, dict):
        return refuse('invalid receipt')
    sha, tree = receipt.get('sha'), receipt.get('tree')
    if not isinstance(sha, str) or not OBJECT_ID.fullmatch(sha):
        return refuse('invalid sha')
    if tree is None:
        return refuse('missing tree')
    if not isinstance(tree, str) or not OBJECT_ID.fullmatch(tree):
        return refuse('invalid tree')

    # A suite can pass with optional submodules missing, but cannot certify the tree.
    if 'submodules' not in receipt:
        return refuse('missing submodules field')
    modules = receipt['submodules']
    if not isinstance(modules, dict) or type(modules.get('complete')) is not bool:
        return refuse('invalid submodules field')
    paths = modules.get('uninitialized')
    if not isinstance(paths, list) or not all(isinstance(p, str) and p for p in paths):
        return refuse('invalid submodules field')
    if not modules['complete']:
        return refuse(f'uninitialized submodules: {paths!r}' if paths else 'incomplete submodule check')
    if paths:
        return refuse('inconsistent submodules field')

    sha, tree = sha.lower(), tree.lower()
    try:
        if git('cat-file', '-t', sha) != 'commit':
            return refuse('tested sha is not a commit')
        if git('rev-parse', sha + '^{tree}') != tree:
            return refuse('receipt tree does not match its own commit')
        if not is_green(receipt, tracked_tests(sha)):
            return refuse('not green')
        candidate_sha = resolve_candidate(candidate)
        if git('rev-parse', candidate_sha + '^{tree}') != tree:
            return refuse('candidate tree differs')
    except ValueError as error:
        return refuse(error)
    except subprocess.CalledProcessError:
        return refuse('unknown ref')
    except (OSError, subprocess.TimeoutExpired):
        return refuse('git failed')
    print(f'suite inherited from {sha}, tree {tree}, candidate {candidate_sha}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
