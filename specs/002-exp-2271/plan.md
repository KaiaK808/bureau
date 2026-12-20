# Implementation plan — Document Git minimums

**Branch** — Reserved feature 002, matching the containing directory

**Date** — 2026-12-20

**Input** — [Document Git minimums](spec.md), including the maintainer's documentation-only decision

## Summary

Git 2.27 meets Bureau's shared runtime minimum. A contributor on the same machine needs a newer Git to run the suite. Explain both facts wherever readers check prerequisites. Keep the runtime minimum at Git 2.26+ and state that the suite requires Git 2.28+ because fixtures use `git init -b` to create temporary repositories on `main`.

Update the Markdown first. Preserve feature requirements and release evidence, regenerate the mapped manual pages with the existing link pin, and add one Documentation fragment. Validate the distinction from each reader's point of view.

## Technical Context

| Area | Decision |
|---|---|
| Language and format | GitHub Flavored Markdown, generated HTML5 and the existing UTF-8 changelog fragment format |
| Primary dependencies | Existing Git, Python 3.9+ renderer and changelog tool, Pandoc for rendering, Bash 3.2+ for checks. No new dependency. |
| Storage | Tracked documentation and static HTML in the source checkout. No runtime data or configuration changes. |
| Testing | Passage review, source-to-page comparison, `bash tests/test_docs.sh` and `python3 scripts/changelog.py check`. The constitution's reference and suite checks apply before requesting review. |
| Target platform | Bureau operators and contributors on Linux and macOS reading repository files or the field manual |
| Project type | Installer skill and template bundle with a static manual |
| Performance goals | No execution path changes. Success depends on correct guidance and page freshness. |
| Constraints | Preserve Git 2.38+ for merge-only reuse, historical observations and unverified Git 2.26 execution. No edits under `tests/`, `templates/` or `scripts/`. No fixture rewrite, lint, new guard or negative control. |
| Scale and scope | Every Git minimum, other documents naming Git versions, their existing site counterparts and one new fragment. The [coverage table](contracts/git-requirements.md#source-coverage) identifies the affected source passages. |

## Constitution Check

The pre-research review passed. The Phase 1 design also passes the scope and design gates below. Execution evidence remains due during implementation and QA.

| Principle | Before Phase 0 | After Phase 1 |
|---|---|---|
| 1. One focused change | Clarify existing prerequisites only. | The [reader contract](contracts/git-requirements.md) covers both P1 stories and excludes runtime changes. |
| 2. Verify before review | Reserve tests for the later stage. Use local fixtures. | The [quickstart](quickstart.md) includes the required documentation checks and `bash tests/run.sh` before review. No tests were run in planning. |
| 3. Negative controls | No new guard test is authorized. | Existing checks and manual scenarios suffice. No new control is applicable. |
| 4. Public content | Follow `SECURITY.md`. Keep private identifiers, paths and secrets out of published text. | Examples use public Git operations. The guide includes `bash tests/test_no_internal_refs.sh`. |
| 5. Document and ship together | Follow `CONTRIBUTING.md` and `changes/README.md`. | One fragment covers the contributor upgrade, absence of runtime upgrade or resync and validation limits. The manual travels with its sources. |

The [governance decision](spec.md#governance-and-security) remains applicable. The design leaves the runtime invariants in `AGENTS.md`, the constitution, permissions and publication controls unchanged. No exception is needed.

## Project Structure

### Documentation for this feature

```text
./
├── spec.md
├── checklists/requirements.md
├── plan.md
├── research.md
├── data-model.md
├── contracts/git-requirements.md
└── quickstart.md
```

The feature directory contains the existing specification and checklist plus the planning outputs. Task generation follows in the separate Spec Kit tasks step.

### Implementation paths at repository root

```text
README.md
CONTRIBUTING.md
SECURITY.md
CHANGELOG.md                         # dated 3.12.0 clarification only
references/update.md
docs/
├── configuration.md
├── migration.md
├── releases.md
├── release-notes.md
├── release-notes-v*.md              # affected versions in the coverage table
├── stage-protocol.md
├── troubleshooting.md
├── adr/0008-preserved-merge-only-workers.md
└── site/                            # existing generated counterparts only
changes/unreleased/git-minimums.md
```

Markdown remains authoritative. The renderer maps the README and eligible top-level documentation pages. It creates no page for the nested decision record, other root guidance, update reference or fragment.

## Implementation sequence

1. **Operator guidance (US1, FR-001, FR-002).** Update the requirements row and every independent migration step, then the scoped-configuration and feature guidance. Retain the role of `--show-scope` and the separate minimum for merge-tree verification. Apply the [reader decisions](data-model.md#reader-decisions) to each passage.
2. **Contributor and historical guidance (US2, FR-002, FR-004).** Explain fixture setup in the contributor instructions and current release notes. Put clearly labeled current guidance beside older prerequisites and leave historical execution claims intact. Add the single fragment with the action for contributors below Git 2.28.
3. **Manual and verification (both stories, FR-003, FR-005).** Run the existing renderer with `--ref v3.13.1` after source edits. Follow the [quickstart](quickstart.md) to review every match, compare rendered text, verify the fragment and inspect changed paths. Check the operator decision (SC-001), page consistency and evidence limits (SC-002), and adoption instructions and scope (SC-003).

[Phase 0 findings](research.md) resolve the design choices. Actual tool availability, output differences, coverage and check results remain open for implementation and QA. This work does not qualify execution on Git 2.26.
