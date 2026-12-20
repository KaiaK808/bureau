# Implementation plan for correcting Git minimums

**Date** 2026-12-20

**Input** [Feature specification](spec.md) and [runtime and test evidence](research.md).

## Summary

Correct the earlier Git 2.26 runtime claim. The boundary lists worktrees with `git worktree list --porcelain -z`, which requires Git 2.36+. The full test suite needs Git 2.45+ because the SIGKILL recovery test relies on `GIT_NO_LAZY_FETCH` to prevent downloads of missing objects. Git first honored this setting in 2.45. A merge-only worker test uses `git merge-tree --write-tree`, added in Git 2.38. The fixtures themselves need Git 2.28+ for `git init -b`. Production merge-only worker reuse retains its own Git 2.38+ requirement.

In a partial clone with a promisor remote, read-only recovery requires Git 2.45 or later. Older Git versions ignore `GIT_NO_LAZY_FETCH` and may fetch missing objects lazily. The troubleshooting example must also require an issue identifier and match the exact escalation field.

## Technical context

This repository ships an installer skill and templates. Markdown is authoritative. The existing Python renderer uses Pandoc to produce the static field manual. Keep the current link pin, public examples, eligibility rules and recorded execution evidence. No new dependency or configuration is needed for this documentation change.

## Constitution check

| Principle | Application |
|---|---|
| One focused change | Correct Git guidance and the operator lookup in the documentation and generated pages. |
| Verification | Check source coverage, generated pages, changelog format, internal references, whitespace and excluded paths. A full-suite run is outside this stage. |
| Negative controls | No new guard or fixture change is in scope. |
| Public content | Use public Git commands and repository-relative paths. |
| Documentation and shipping | Ship one pending Documentation fragment with both upgrade actions and the limits of validation. |

The [governance decision](spec.md#governance-and-security) applies throughout. The correction changes no executable behavior or controls.

## Project structure

The [reader contract](contracts/git-requirements.md) identifies each current passage. The [decision table](data-model.md#reader-decisions), [requirements checklist](checklists/requirements.md), [task list](tasks.md) and [validation guide](quickstart.md) cover the two reader scenarios.

| Editable sources | Generated counterparts |
|---|---|
| `README.md` | `docs/site/index.html` |
| `docs/configuration.md`, `docs/exit-codes.md`, `docs/migration.md`, `docs/provider-runtime.md`, `docs/releases.md`, `docs/release-notes.md`, `docs/stage-protocol.md`, `docs/troubleshooting.md` | Matching pages in `docs/site/` |
| `CONTRIBUTING.md`, `SECURITY.md`, `references/runtime-patterns.md`, `references/update.md`, `docs/adr/0008-preserved-merge-only-workers.md` | None |
| `changes/unreleased/git-minimums.md` and this feature's documents | None |

Keep `docs/release-notes-v*.md`, their generated pages and all of `CHANGELOG.md` byte-identical. Leave `templates/`, `tests/`, `scripts/` and `.github/` unchanged.

## Implementation sequence

1. **Operator guidance (US1, FR-001, FR-002, FR-006 and FR-007).** Trace the unconditional worktree listing separately from scoped askpass discovery. Apply the decision table to the README, every migration entry point and the current feature guidance. Retain the distinct per-name and per-event hook behavior. Qualify the read-only inventory guarantee and check the escalation example against the tab-separated log format.
2. **Contributor guidance (US2, FR-002 and FR-004).** Trace the successful worker retry to the merge-tree check and the missing-object recovery test to the inventory environment. Explain why fixture setup alone gives an incomplete minimum. Correct the contributor guide, current release notes and one fragment. Give both audiences an upgrade action.
3. **Manual and checks (FR-003 and FR-005).** Regenerate with `--ref v3.13.1`. Compare the changed pages to the source map and check the wording, anchors and source digests. Follow the validation guide and report results separately from compatibility evidence. Validation uses the available Git 2.50.1 only.
