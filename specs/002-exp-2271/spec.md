# Feature specification for correcting Git minimums

**Created** 2026-12-20

**Scope** Current documentation, its generated manual pages and one Documentation fragment.

## Governance and security

Decision: not required

Rationale: This correction documents existing Git calls. It changes no executable behavior, permissions, credential handling, data access or approval gates.

## Overview

Earlier docs incorrectly listed Git 2.26 as the runtime minimum. The boundary lists worktrees with `git worktree list --porcelain -z`, so the runtime needs Git 2.36 or later. Scoped askpass discovery uses `git config --show-scope`, available since 2.26.

The full test suite needs Git 2.38 or later because a merge-only worker test uses `git merge-tree --write-tree`. The fixtures themselves need Git 2.28 for `git init -b`. Production merge-only worker reuse keeps its separate Git 2.38 requirement.

## User scenarios and testing

### User story 1. Check an existing installation (P1)

An operator entering the README or a migration step directly needs to know whether to upgrade Git before starting the runtime or reusing a preserved worker.

**Independent test.** Read each prerequisite alone and decide whether the operator can proceed in the following cases.

1. With Git 2.26 through 2.35, scoped configuration is available. The operator must upgrade to at least 2.36 before running Bureau.
2. With Git 2.36 or 2.37, the shared runtime minimum is met. Reusing a merge-only worker still requires an upgrade to at least 2.38.
3. With Git 2.38 or later, the version requirement for reuse is met. The worker must also pass the existing eligibility and verification checks.

### User story 2. Prepare to run the full suite (P1)

A contributor needs to distinguish temporary repository setup from the checks the full suite runs.

**Independent test.** Compare the contributor instructions, current release notes, manual and pending changelog entry.

1. Below Git 2.28, fixture setup can fail before the test runs. From 2.28, the fixtures can select the initial branch with `git init -b`.
2. On Git 2.36 or 2.37, the runtime and fixture minimums are met. The contributor must still upgrade to 2.38 for the positive merge-only worker case.
3. On Git 2.38 or later, the Git requirement for the full suite is met.

### Edge cases

- Hook controls on Git 2.54 and 2.55 and reporting on plain base merges retain their own version guidance.
- Earlier observations describe the versions actually used. No validation run was made on Git 2.36 or 2.37.

## Requirements

- **FR-001.** Keep the corrected runtime, full-suite, fixture and production reuse requirements together in the README row and each independent migration prerequisite. Explain the commands behind them and the earlier Git 2.26 error.
- **FR-002.** Apply the same guidance to every current passage in the [coverage table](contracts/git-requirements.md#source-coverage). Preserve the distinction between askpass discovery and boundary preparation, the hook controls and the recorded validation limits. Keep versioned release notes and the entire changelog byte-identical.
- **FR-003.** Regenerate the seven mapped manual pages with the existing repository link pin. Only pages whose Markdown changed may differ.
- **FR-004.** Provide one single-line Documentation bullet with the corrected minimums, upgrade actions for both audiences and the limits of validation.
- **FR-005.** Preserve all runtime, installer, test, fixture and workflow files. No fixture rewrite, new test, release operation or installation of another Git version is in scope.

## Success criteria

- **SC-001.** Each prerequisite supports the [reader decisions](data-model.md#reader-decisions) without following a link.
- **SC-002.** Each mapped page agrees with its source. No passage implies execution on Git 2.36 or 2.37.
- **SC-003.** The fragment tells both audiences when to upgrade. The [documentation checks](quickstart.md) pass and all excluded paths remain unchanged.
