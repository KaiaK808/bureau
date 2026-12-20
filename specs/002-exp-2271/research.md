# Evidence for the Git requirements

## Runtime boundary

Earlier docs incorrectly treated Git 2.26 as the runtime minimum. That version introduced `git config --show-scope`, which `templates/scripts/bureau-boundary.py:652-653` uses to distinguish direct system and global askpass settings with includes disabled.

Boundary preparation calls `capture_askpass` at `templates/scripts/bureau-boundary.py:1486`. It obtains the roots at line 645 before inspecting helper settings. Line 619 lists worktrees with `git worktree list --porcelain -z`. The NUL-delimited output requires Git 2.36, even without a configured helper. The same command appears in `templates/scripts/bureau-admission.py:333` and `templates/scripts/bureau-supervision.py:178`.

## Full suite and fixture setup

The runner discovers `test_*.sh` in `tests/run.sh:31,46`. The positive retry in `tests/test_implement_merge_worker.sh:11-22` requires the preserved merge to survive a second worker tick. Reuse compares the automatic result of `git merge-tree --write-tree` with the committed tree at `templates/scripts/bureau-config.sh:3783-3784`. Missing support rejects reuse. This sets Git 2.38 as the full-suite minimum and preserves the separate Git 2.38 rule for production merge-only worker reuse.

The fixtures at `tests/lib/harness.sh:54` and `tests/shared_runtime_test.py:63` use `git init -b` to create temporary repositories on `main`. Git 2.28 meets that setup requirement. A contributor on Git 2.36 or 2.37 can meet both the fixture and runtime minimums and still lack the merge-tree operation.

## Scope and evidence limits

Apply the correction only to the [current passages](contracts/git-requirements.md#source-coverage), their mapped manual pages and one Documentation fragment. Preserve the separate Git 2.38 requirement for plain base-merge reporting. The configuration-defined hook controls described in `templates/scripts/bureau-env.sh:855-874` apply by name from Git 2.54 and by event from Git 2.55. They do not set the runtime minimum.

Keep the recorded Git 2.50.1 admission observation and the earlier askpass qualification limit in the migration guide. The protected-settings claim rests on Git version history. No run on Git 2.36 or 2.37 was performed. Documentation checks establish consistency only.

## Publication

The renderer maps the README and eligible top-level documentation files in `scripts/render_docs.py:17-18`. Retain `--ref v3.13.1` for repository links. Compare the output set and the text as well as the source digests. Historical release notes, their pages and the changelog stay unchanged. The pending entry follows `changes/README.md`. This correction needs no asset resync.
