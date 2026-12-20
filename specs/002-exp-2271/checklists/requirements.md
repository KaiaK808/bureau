# Specification quality checklist for Git minimums

**Purpose** Check the [specification](../spec.md) against the current documentation scope.

**Created** 2026-12-20

## Operator decisions

- [x] Correct the earlier Git 2.26 runtime error and retain the role of `git config --show-scope` in scoped askpass discovery.
- [x] Explain why the boundary's `git worktree list --porcelain -z` requires Git 2.36 or later.
- [x] Keep production merge-only worker reuse at Git 2.38 or later with all eligibility checks intact.
- [x] Keep separate hook controls and the reporting requirement for plain base merges.

## Contributor decisions

- [x] Distinguish Git 2.28 for fixture setup with `git init -b` from Git 2.38 for the full suite.
- [x] Identify the merge-only worker test that requires `git merge-tree --write-tree`.
- [x] Cover Git 2.36 and 2.37 in the decision table without claiming a run on either version.

## Coverage and validation

- [x] The [contract](../contracts/git-requirements.md) covers all current passages and their generated pages.
- [x] One single-line Documentation bullet gives both upgrade actions and validation limits.
- [x] Versioned release notes, their pages, the changelog and all executable areas are excluded from edits.
- [x] The [validation guide](../quickstart.md) defines checkable outcomes for both readers and the protected paths.

This checklist covers the requirements. The implementation report records the local check results.
