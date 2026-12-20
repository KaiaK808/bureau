# Specification quality checklist for Git minimums

**Purpose** Check the [specification](../spec.md) against the current documentation scope.

**Created** 2026-12-20

## Operator decisions

- [x] Correct the earlier Git 2.26 runtime error and retain the role of `git config --show-scope` in scoped askpass discovery.
- [x] Explain why the boundary's `git worktree list --porcelain -z` requires Git 2.36 or later.
- [x] Keep production merge-only worker reuse at Git 2.38 or later with all eligibility checks intact.
- [x] Keep separate hook controls and the reporting requirement for plain base merges.
- [x] In a partial clone with a promisor remote, read-only recovery requires Git 2.45 or later. Older Git versions ignore `GIT_NO_LAZY_FETCH` and may fetch missing objects lazily.
- [x] Require a nonempty `ISSUE` and match the exact third field of tab-separated escalation records.

## Contributor decisions

- [x] Distinguish Git 2.28 for fixture setup with `git init -b` from Git 2.45 for the full suite.
- [x] Explain why the SIGKILL recovery test depends on `GIT_NO_LAZY_FETCH`, added in Git 2.45, and the merge-only worker test depends on `git merge-tree --write-tree`, added in Git 2.38.
- [x] Distinguish Git 2.36 and 2.37, Git 2.38 through 2.44 and Git 2.45 or later without claiming execution on the minimum versions.

## Coverage and validation

- [x] The [contract](../contracts/git-requirements.md) covers all current passages and their generated pages.
- [x] One single-line Documentation bullet gives both upgrade actions and validation limits.
- [x] Versioned release notes, their pages, the changelog and all executable areas are excluded from edits.
- [x] The [validation guide](../quickstart.md) defines checkable outcomes for both readers and the protected paths.

This checklist covers the requirements. The implementation report records the local check results.
