# Feature Specification: Document Git minimums

**Feature Branch** — The reserved branch with the same name as this feature directory (feature 002).

**Created** — 2026-12-20

**Status** — Draft

**Input** — The maintainer selected option 2 on 2026-12-20 in the Linear issue about Git prerequisites. This documentation change supersedes the proposal to rewrite the test fixtures.

## Governance and security

Decision: not required

Rationale: This change clarifies existing prerequisites in documentation, the generated manual and a changelog fragment. It changes no executable behavior, permissions, credential handling, data access or approval gates.

## Overview

Bureau's runtime requires Git 2.26 or later. Running Bureau's test suite requires Git 2.28 or later because the fixtures use `git init -b` to create temporary repositories with an initial branch named `main`.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Check an existing installation (Priority: P1)

An operator reading the README or entering the migration guide midway wants to know whether the installed Git version meets Bureau's requirements.

**Why this priority** — Operators who see only the higher requirement may upgrade a working installation unnecessarily.

**Independent Test** — Read the README requirements and each migration prerequisite in isolation. Decide which activities Git 2.26 and 2.27 support from each passage alone.

**Acceptance Scenarios**

1. **Given** Git 2.26, **when** an operator checks the requirements, **then** the version meets the shared runtime minimum and falls below the suite minimum.
2. **Given** Git 2.27, **when** an operator consults a migration step about scoped configuration, **then** the same distinction and the reason for the higher test minimum are visible there.

---

### User Story 2 - Prepare to run the suite (Priority: P1)

A contributor wants to choose a Git version before setting up the tests and understand why setup can fail on a working Bureau installation.

**Why this priority** — The shared fixtures can fail while creating a repository, before the behavior under test is exercised.

**Independent Test** — Compare the guidance in a source page, its published counterpart and the unreleased change description for a contributor choosing between Git 2.27 and 2.28.

**Acceptance Scenarios**

1. **Given** Git 2.27, **when** the contributor reads any minimum, **then** the guidance identifies the fixture option that requires a newer Git.
2. **Given** Git 2.28, **when** the contributor compares the three sources, **then** all agree that this version meets both general Git minimums.

### Edge Cases

- Merge-only worker reuse still requires Git 2.38 or later. Meeting both general minimums does not satisfy this separate requirement.
- Release notes must retain the caveat that execution on Git 2.26 remains unverified. Documenting a minimum supplies no new execution evidence.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001** Every statement of Bureau's Git minimum MUST say that the runtime requires Git 2.26 or later and the test suite requires Git 2.28 or later because the fixtures use `git init -b`. This applies to the requirements table in `README.md` and every relevant passage in `docs/migration.md`, including scoped configuration and older upgrade instructions.
- **FR-002** Every other current document naming a Git version MUST include the same distinction and reason: `docs/configuration.md`, `docs/releases.md`, `references/update.md`, `docs/stage-protocol.md`, `docs/adr/0008-preserved-merge-only-workers.md`, `docs/troubleshooting.md`, `SECURITY.md`, `CONTRIBUTING.md` and `docs/release-notes.md`. Historical release notes (`docs/release-notes-v*.md`) and dated `CHANGELOG.md` entries stay unchanged (maintainer decision, 20.12.). Preserve feature-specific requirements, recorded versions and validation limits.
- **FR-003** Every changed Markdown page published in `docs/site/` MUST have a regenerated counterpart with the same guidance.
- **FR-004** One Documentation fragment under `changes/unreleased/` MUST describe both minimums, the fixture reason, the upgrade action for contributors below 2.28, the absence of a runtime upgrade or resync, and the limits of validation.
- **FR-005** The change MUST remain documentation-only. No files under `tests/`, `templates/` or `scripts/` may change. The superseded fixture rewrite, new lint test and negative control are out of scope. This ticket requires neither installing Git 2.26 nor running the suite on it.

### Acceptance checks for implementation and QA

Review every match from `git grep -n -E '2\.2[678]' -- README.md docs` in context, including generated pages. A single prerequisite that gives only 2.26, omits the fixture reason or raises the runtime minimum fails acceptance. Also review version guidance outside that search, including `references/update.md`. Confirm the changed paths respect FR-005. Both `bash tests/test_docs.sh` and `python3 scripts/changelog.py check` must pass.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001** From each prerequisite alone, readers can tell that 2.26 and 2.27 meet only the runtime minimum and that 2.28 meets both general minimums.
- **SC-002** Every affected published page agrees with its source on both minimums and explains why they differ. Zero passages imply newly verified compatibility.
- **SC-003** One unreleased entry tells operators and contributors whether they need to upgrade. No executable files or test fixtures change.

## Assumptions

The existing manual determines which Markdown pages have published counterparts. The recorded limitation on execution at the runtime minimum remains open. Verification of page freshness, coverage and changelog validity belongs to implementation and QA.
