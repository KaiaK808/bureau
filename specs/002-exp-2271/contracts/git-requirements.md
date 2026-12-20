# Reader contract for Git requirements

## Wording and placement

Earlier docs incorrectly gave Git 2.26 as the runtime minimum. The runtime needs Git 2.36 or later because the boundary lists worktrees with `git worktree list --porcelain -z`. The full test suite needs Git 2.45+ because the SIGKILL recovery test relies on `GIT_NO_LAZY_FETCH` to prevent downloads of missing objects. Git first honored this setting in 2.45. A merge-only worker test uses `git merge-tree --write-tree`, added in Git 2.38. The fixtures themselves need Git 2.28 for `git init -b`. Production merge-only worker reuse still requires Git 2.38 or later.

Keep these facts together in each independent prerequisite. Equivalent wording is fine. Keep the specific role of `git config --show-scope` on Git 2.26 clear. Label current guidance in upgrade instructions so readers can distinguish it from the observations recorded at release time.

**FR-006.** In a partial clone with a promisor remote, read-only recovery requires Git 2.45 or later. Older Git versions ignore `GIT_NO_LAZY_FETCH` and may fetch missing objects lazily. A lazy fetch can start a Git child process and write objects. Preserve the existing warnings about local filters and split indexes.

**FR-007.** The troubleshooting command must reject an unset or empty `ISSUE`, select `ESCALATED` in the second tab-separated field and compare the third field with the full issue identifier.

## Source coverage

| Current source | Passages and details to preserve |
|---|---|
| `README.md` | Installation requirements row, shell filter dependencies, production reuse rule and partial-clone limitation |
| `docs/migration.md` | Upgrade from v3.12.3 including killed-stage recovery, upgrade from v3.11.0 overview and askpass check, v3.5 reuse, v3.2 hooks and older dependency checklist. Preserve the Git 2.50.1 admission observation and the earlier askpass execution caveat. |
| `docs/configuration.md` | Remote hook setting, per-name and per-event controls, scoped askpass discovery and direct system/global selection |
| `docs/releases.md`, `references/update.md` | Read-only recovery during the upgrade from v3.12.3, current Git guidance alongside the upgrade from v3.11.0 and the scoped discovery explanation |
| `docs/stage-protocol.md`, `docs/adr/0008-preserved-merge-only-workers.md` | Merge-tree verification, worktree identity and eligibility conditions |
| `docs/troubleshooting.md`, `SECURITY.md` | Configuration-defined hooks on Git 2.54 and per-event controls on Git 2.55 |
| `docs/troubleshooting.md`, `references/runtime-patterns.md` | Read-only inventory, missing objects and the escalation record format. Check the lookup in troubleshooting. |
| `docs/exit-codes.md`, `docs/provider-runtime.md` | Recovery report limits alongside exit behavior and process hold diagnostics |
| `CONTRIBUTING.md` | Test instructions and measurement limits, including Git 2.38 for verification of plain base merges |
| `docs/release-notes.md` | Dependency paragraph and protected-settings limitation. A current Git was run. No run on Git 2.36 or 2.37 was performed. |

## Publication and adoption

- **FR-003.** Map the README to `docs/site/index.html` and the eight top-level documents under `docs/` above to their matching HTML pages. Verify that only those nine pages change. The nested decision record, other root guidance, references and fragment have no site pages.
- **FR-004.** Use `section: Documentation`, one blank line and one single-line bullet in `changes/unreleased/git-minimums.md`. Correct both minimums, explain when operators and contributors must upgrade Git and include the partial-clone limitation. Record the Git version used and the absence of full-suite and older-version runs. The documentation correction requires no asset resync.
- **FR-005.** Preserve all of `CHANGELOG.md`, the versioned release notes and their generated pages byte for byte. Preserve templates, tests, scripts and workflows.
