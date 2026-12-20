"""Refresh selected current prompt fixtures using the same offline captures as their tests."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
IMPECCABLE = 'tests/fixtures/impeccable/disabled-prompts.json'
SEMGREP = 'tests/fixtures/semgrep-disabled-review.json'
TRIVY = 'tests/fixtures/trivy-disabled-qa.json'
BRIEF = 'tests/fixtures/qa-changed-tests/disabled-brief.md'
ADR = 'tests/fixtures/review-adr-normalization.txt'
LESSONS = 'tests/fixtures/absent-lessons.json'


@contextmanager
def fixture(case):
    try:
        case.setUp()
        yield case
    finally:
        if not case.doCleanups():
            raise RuntimeError('fixture cleanup failed')


def impeccable():
    from impeccable_test import StageTests
    with fixture(StageTests()) as case:
        prompts = {}
        for stage in ('ux', 'implement', 'review'):
            result = case.run_stage(stage, False)
            case.assertEqual(result['calls'], [])
            prompts[stage] = case.disabled_prompts(result)
        return prompts


def semgrep():
    from semgrep_pipeline_test import ReviewPipelineTests
    # This method name selects the scanner-free setup used by the comparison.
    with fixture(ReviewPipelineTests('test_off_prompts_comment_verdict_and_reuse_identity_match_golden')) as case:
        return case.off_snapshot()


def trivy():
    from trivy_pipeline_test import QATests
    case = QATests()
    return {'normal': case.disabled_snapshot('off'), 'no-harness': case.disabled_snapshot('no-harness-off')}


def brief():
    from qa_changed_tests_test import ChangedTests
    with fixture(ChangedTests()) as case:
        return case.disabled_brief()


def adr():
    # Only these two additions to the released merger are normalized in the ADR test.
    # Keep both boundaries explicit so a new exception needs review.
    source = (ROOT / 'templates/scripts/code-review-pipeline.sh').read_text()
    rules = source.partition('\nVerdict rules:\n')[2]
    questions = re.search(r'^- BLOCK: .*\n([^\n]+\n[^\n]+\n)\nDefer MINOR ', rules, re.M)
    checks = re.search(r'^Report bugs .*\n([^\n]+\n)Each fixes_needed ', rules, re.M)
    if not questions or not checks:
        raise ValueError('review merger normalization boundaries changed')
    return questions[1] + checks[1]


def lessons():
    from bounded_lessons_test import LessonsTests
    with fixture(LessonsTests()) as case:
        return case.absent_prompts()


# Exact repository-relative paths only. Never discover outputs by walking fixtures.
GENERATORS = {IMPECCABLE: impeccable, SEMGREP: semgrep, TRIVY: trivy,
              BRIEF: brief, ADR: adr, LESSONS: lessons}


def serialize(name, value):
    if name.endswith('.json'):
        return json.dumps(value, indent=2, sort_keys=name == SEMGREP) + '\n'
    return value


def targets(args):
    if 'CI' in os.environ or 'GITHUB_ACTIONS' in os.environ:
        raise ValueError('refusing to update goldens under CI or GITHUB_ACTIONS')
    if os.environ.get('BUREAU_UPDATE_GOLDENS') != '1':
        raise ValueError('set BUREAU_UPDATE_GOLDENS=1 to update goldens')
    names = list(dict.fromkeys(args or GENERATORS))
    for name in names:
        path = ROOT / name
        if name not in GENERATORS or path.resolve() != path or path.is_symlink():
            raise ValueError(f'not an allowlisted golden: {name}')
    return names


def main(args):
    names = targets(args)
    # Never point the fixture repositories at a caller's index, hooks or runtime.
    for key in list(os.environ):
        if key.startswith(('GIT_', 'BUREAU_', 'FAKE_', 'GH_STUB')):
            del os.environ[key]
    os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1',
                      GIT_ALLOW_PROTOCOL='file', PYTHONDONTWRITEBYTECODE='1')
    outputs = {}
    for name in names:
        print('capturing', name, flush=True)
        outputs[name] = serialize(name, GENERATORS[name]()).encode('utf-8')
    for name, data in outputs.items():
        path = ROOT / name
        # hollow-ok: Missing outputs are created below. Only byte-identical files skip replacement.
        if path.is_file() and path.read_bytes() == data:
            print('unchanged', name)
            continue
        # Replace the directory entry so even a hard link cannot alter a frozen file.
        with tempfile.TemporaryDirectory(dir=path.parent) as temp:
            staged = Path(temp) / path.name
            staged.write_bytes(data)
            staged.replace(path)
        print('updated', name)


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except (OSError, ValueError) as error:
        sys.exit(str(error))
