---
description: "Implementation tasks for correcting Bureau's Git minimums"
---

# Tasks for correcting Git minimums

**Inputs** [Specification](spec.md), [plan](plan.md), [evidence](research.md), [reader decisions](data-model.md), [contract](contracts/git-requirements.md) and [validation guide](quickstart.md).

**Scope** Current guidance, its nine mapped manual pages and one Documentation fragment. Preserve the versioned release notes, their pages and the entire changelog. Leave templates, tests, scripts and workflows unchanged. Task numbers retain gaps for work removed from scope.

## Phase 1. Establish the baseline

- [X] T001 Record the starting revision, branch, PR merge base and worktree state. Preserve any pre-existing edits.
- [X] T002 Review the renderer, manual source map, changelog format and available Git version.

## Phase 2. Trace the requirements

- [X] T003 Inspect the boundary's unconditional `git worktree list --porcelain -z` call, the scoped askpass lookup, the fixture setup, the merge-only worker retry and the SIGKILL recovery test with missing promisor objects. Audit additional runtime Git options and distinguish uncertain versions from confirmed minimums.
- [X] T004 Apply the [decision table](data-model.md#reader-decisions) to the current passages. Earlier docs incorrectly gave Git 2.26 as the runtime minimum. The runtime needs Git 2.36+. The full test suite needs Git 2.45+ because the SIGKILL recovery test relies on `GIT_NO_LAZY_FETCH` to prevent downloads of missing objects. Git first honored this setting in 2.45. A merge-only worker test uses `git merge-tree --write-tree`, added in Git 2.38. The fixtures themselves need Git 2.28+ for `git init -b`. Production merge-only worker reuse keeps its Git 2.38+ rule.

## Phase 3. Check an existing installation (US1)

**Independent check.** Read each prerequisite alone. A reader on Git 2.26 must see the need to upgrade. Git 2.36 and 2.37 meet the runtime minimum while the full suite and production merge-only reuse require a further upgrade. In a partial clone with a promisor remote, read-only recovery requires Git 2.45 or later. Older Git versions ignore `GIT_NO_LAZY_FETCH` and may fetch missing objects lazily.

- [X] T005 [US1] Locate the README row and the six independent migration passages.
- [X] T006 [US1] Review the scoped askpass, remote hook and worker reuse passages against the source coverage table.
- [X] T007 [US1] Correct the requirements row in `README.md`. Keep the shell filter dependencies.
- [X] T008 [US1] Correct every prerequisite in `docs/migration.md`. Preserve the Git 2.50.1 observation and the earlier askpass execution caveat.
- [X] T009 [US1] Update the remote hook setting and scoped discovery guidance in `docs/configuration.md`.
- [X] T010 [US1] Correct the upgrade guidance in `docs/releases.md` and `references/update.md`. Retain the purpose of `git config --show-scope`.
- [X] T011 [US1] Distinguish shared runtime requirements from production reuse in `docs/stage-protocol.md` and `docs/adr/0008-preserved-merge-only-workers.md`. Preserve the eligibility rules.
- [X] T012 [US1] Update `docs/troubleshooting.md` and `SECURITY.md`. Preserve the Git 2.54 and 2.55 hook distinctions.
- [X] T036 [US1] Qualify read-only recovery in the README, migration and release guidance, exit codes, provider runtime, troubleshooting, update reference and runtime patterns.
- [X] T037 [US1] Check the escalation log writer and require a nonempty issue for the exact tab-separated lookup in troubleshooting. Check unset, empty, longer and unrelated identifiers in a temporary log.

## Phase 4. Prepare to run the full suite (US2)

**Independent check.** A contributor on Git 2.28 can initialize the fixtures. Git 2.38 through 2.44 support merge verification. Only Git 2.45 or later also prevents a lazy fetch in the SIGKILL recovery test and satisfies the full-suite requirement.

- [X] T013 [US2] Compare the test and reporting instructions with the current release dependencies and validation limits.
- [X] T014 [US2] Identify historical release records for the final byte comparison.
- [X] T015 [US2] Correct the test instructions and measurement limits in `CONTRIBUTING.md`. Keep the separate plain base-merge verification requirement.
- [X] T016 [US2] Correct the dependencies and protected-settings limitation in `docs/release-notes.md`. Preserve the distinction between version history and execution.
- [X] T024 [US2] Write one single-line Documentation bullet in `changes/unreleased/git-minimums.md`. Give operators and contributors upgrade actions and the partial-clone limitation. Disclose the Git version used and the absence of full-suite and older-version runs.

## Phase 5. Generate and verify

- [X] T025 Regenerate the manual with `python3 -B scripts/render_docs.py --ref v3.13.1` and compare the output set to the changed Markdown sources.
- [X] T026 Compare the README and migration guide with the index and migration pages.
- [X] T027 Compare configuration, exit codes, provider runtime, releases, stage protocol and troubleshooting with their generated pages, including hook details, recovery limits and the escalation command.
- [X] T028 Compare the current release notes with their page, contributor instructions and fragment.
- [X] T032 Check all current prerequisites against the reader decisions and review every PR file for prohibited punctuation.
- [X] T033 Run `python3 -B scripts/changelog.py check` and `bash tests/test_docs.sh`. The changelog check passed. The documentation test reached the local clone step and timed out before the staged-file checks.
- [X] T034 Run `bash tests/test_no_internal_refs.sh`. Record command results and validation limits. The full suite is outside this stage.
- [X] T035 Check whitespace, changed paths and byte equality of the historical files. Require an empty diff for `templates/`, `tests/`, `scripts/` and `.github/`.

## Dependencies

Complete the baseline and evidence checks before either reader scenario. Finish both source reviews before generation. Compare all nine pages before final acceptance. Repeat generation and the affected checks after any source correction.
