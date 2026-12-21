# Evidence for the Git requirements

## Runtime boundary

Earlier docs incorrectly treated Git 2.26 as the runtime minimum. That version introduced `git config --show-scope`, which `templates/scripts/bureau-boundary.py:652-653` uses to distinguish direct system and global askpass settings with includes disabled.

Boundary preparation calls `capture_askpass` at `templates/scripts/bureau-boundary.py:1486`. It obtains the roots at line 645 before inspecting helper settings. Line 619 lists worktrees with `git worktree list --porcelain -z`. The NUL-delimited output requires Git 2.36, even without a configured helper. The same command appears in `templates/scripts/bureau-admission.py:333` and `templates/scripts/bureau-supervision.py:178`.

## Full suite and fixture setup

The runner discovers `test_*.sh` in `tests/run.sh:31,46`. The full suite requires Git 2.45 or later because the SIGKILL recovery test depends on Git honoring `GIT_NO_LAZY_FETCH`. The launcher at `tests/test_sigkill_recovery.sh:4` runs the cases in `tests/sigkill_recovery_test.py:847-902`. These tests remove a tree or commit in a repository with a promisor remote, inspect Git trace events for child processes and compare filesystem snapshots before and after the report.

`templates/scripts/bureau-runtime.py:397-407` sets `GIT_NO_LAZY_FETCH=1` for every inventory Git call, including `status` and `log` at lines 678-682 and 716-717. Git 2.45.0 introduced `GIT_NO_LAZY_FETCH` and `git --no-lazy-fetch`. The 2.45.0 release notes list `git --no-lazy-fetch cmd`. The 2.44.0 notes omit it. In a partial clone with a promisor remote, read-only recovery requires Git 2.45 or later. Older Git versions ignore `GIT_NO_LAZY_FETCH` and may fetch missing objects lazily. This can start a Git child process and write objects, violating both test assertions.

The merge-only worker test in `tests/test_implement_merge_worker.sh:11-22` requires the preserved merge to survive a second worker tick. Reuse compares the automatic result of `git merge-tree --write-tree`, added in Git 2.38, with the committed tree at `templates/scripts/bureau-config.sh:3783-3784`. Missing support rejects reuse. Git 2.38 remains the minimum for production merge-only worker reuse.

The fixtures at `tests/lib/harness.sh:54` and `tests/shared_runtime_test.py:63` use `git init -b` to create temporary repositories on `main`. Git 2.28 meets that setup requirement. A contributor on Git 2.36 or 2.37 can meet both the fixture and runtime minimums and still lack the merge-tree operation. Git versions 2.38 through 2.44 provide the operation and still ignore the recovery setting.

## Escalation lookup

`templates/scripts/bureau-config.sh:3279-3283,3323-3325` defines and writes a tab-separated record. The second field is `ESCALATED` and the third is the issue identifier. Shell parameter expansion rejects an unset or empty `ISSUE` before `awk` runs. Field equality excludes longer identifiers and matches in the free-text reason or branch.

## Scope and evidence limits

Apply the correction only to the [current passages](contracts/git-requirements.md#source-coverage), their mapped manual pages and one Documentation fragment. Preserve the separate Git 2.38 requirement for plain base-merge reporting. The configuration-defined hook controls described in `templates/scripts/bureau-env.sh:855-874` apply by name from Git 2.54 and by event from Git 2.55. They do not set the runtime minimum.

Keep the recorded Git 2.50.1 admission observation and the earlier askpass qualification limit in the migration guide. The protected-settings claim rests on Git version history. The documentation checks used Git 2.50.1. The minimum versions and lazy-fetch behavior follow from version history and code inspection. No older Git version or full suite was run for this correction.

## Publication

The renderer maps the README and eligible top-level documentation files in `scripts/render_docs.py:17-18`. Retain `--ref v3.13.1` for repository links. Compare the output set and the text as well as the source digests. Historical release notes, their pages and the changelog stay unchanged. The pending entry follows `changes/README.md`. This correction needs no asset resync.
