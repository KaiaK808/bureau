---
description: "Implementation tasks for documenting Bureau's Git minimums"
---

# Tasks — Document Git minimums

**Inputs** — The specification, implementation plan, research, documentation model, reader contract and validation guide for feature 002 in this directory.

**Scope** — Clarify existing requirements in Markdown, regenerate the affected manual pages and add one Documentation fragment. Keep fixtures, tests, scripts, templates and workflows unchanged. No new lint, guard, negative control, release operation or installation of an older Git belongs to this change.

**Format** — Each task has a sequential ID. [P] marks independent work within the same group after its prerequisites. [US1] and [US2] identify the reader scenario. All paths are relative to the repository root. Line numbers refer to the original text.

**Tests** — Use the specified manual checks before and after editing. Record missing facts in the initial reading. A missing fragment is expected before it is written. Use the existing automated checks during implementation or QA.

## Phase 1 — Setup

**Goal** — Establish the starting state and the tools needed to check the documentation.

- [ ] T001 Save `base=$(git rev-parse HEAD)` before editing and inspect `git status --short --untracked-files=all`. Preserve existing work, including any pending items in `changes/unreleased/` and local changes in `docs/site/`. Keep the pre-implementation revision for the final comparison.
- [ ] T002 Check the build instructions in `docs/site/README.md` and the suite prerequisites in `tests/README.md`. Confirm Python 3.9+ and Pandoc for rendering, and Git 2.28+, Bash 3.2+, jq, GNU timeout and Node 18+ for the local suite. Report missing tools separately and leave any affected check pending.

**Checkpoint** — The starting revision and existing changes are known. Any missing prerequisite is identified before its dependent step.

## Phase 2 — Foundational prerequisites

**Goal** — Agree on one decision for each reader and distinguish current requirements from release evidence. Complete both tasks before either story.

- [ ] T003 [P] Read `templates/scripts/bureau-boundary.py` at scoped askpass discovery and the initial branch setup in `tests/lib/harness.sh` and `tests/shared_runtime_test.py` without editing them. Use Git 2.26+ for the shared runtime and preserve the role of `--show-scope`. Apply the model rule “The test suite requires Git 2.28+ because its fixtures use `git init -b` to initialize repositories on `main`. Execution on Git 2.26 remains unverified.”
- [ ] T004 [P] Classify the original passages in `README.md`, `docs/`, `references/update.md`, `CONTRIBUTING.md`, `SECURITY.md` and `CHANGELOG.md` using the reader contract's source coverage table. For each prerequisite apply “Each general prerequisite contains both activity/version pairs and the fixture reason. Retain the local reason for scoped configuration or merge-tree verification where relevant.” For historical passages apply “A passage can have several contexts. Label today's guidance in historical text. Preserve every feature-specific threshold, observed version and qualification limit.”

**Checkpoint** — Use this table to evaluate each passage in isolation. Keep both general minimums and the literal `git init -b` together in the same row, paragraph or step. Label additions to historical accounts **Current Git requirements**.

| Installed Git | Shared runtime | Test suite | Merge-only worker reuse |
|---|---|---|---|
| Earlier than 2.26 | No | No | No |
| 2.26 or 2.27 | Yes | No | No |
| 2.28 through 2.37 | Yes | Yes | No |
| 2.38 or later | Yes | Yes | Yes |

Each “Yes” covers only the Git requirement for that activity. Other dependencies and worker eligibility rules still apply.

## Phase 3 — User Story 1 — Check an existing installation (P1, MVP)

**Goal** — An operator can enter the requirements or any upgrade step directly and determine whether an installed Git is sufficient. Covers FR-001, FR-002 and SC-001.

**Independent test** — With Git 2.26 or 2.27, a reader must identify the runtime as eligible, the suite as requiring 2.28 because of `git init -b`, and merge-only reuse as requiring 2.38. Read each prerequisite without following a link. Repeat on the rendered pages in Phase 5.

### Reader contract checks before editing

- [ ] T005 [P] [US1] Read the requirements row in `README.md` and the separate passages in `docs/migration.md` at lines 308, 702, 755, 1535, 1625 and 1772. Identify where either general minimum, the fixture reason or an applicable feature limit is missing for the two operator versions.
- [ ] T006 [P] [US1] Check scoped configuration and hook guidance in `docs/configuration.md`, `docs/releases.md`, `references/update.md`, `docs/troubleshooting.md` and `SECURITY.md`. Check the reuse rule in `docs/stage-protocol.md` and `docs/adr/0008-preserved-merge-only-workers.md`. Identify which passages could be mistaken for a different shared runtime minimum.

### Source changes

- [ ] T007 [P] [US1] Put the runtime and suite minimums and fixture reason in the same requirements row in `README.md` at line 21. Keep the other tools, shell filter requirements and Git 2.38+ reuse rule in place.
- [ ] T008 [P] [US1] Make each dependency step in `docs/migration.md` self-contained, including the v3.12.3 step, v3.11.0 overview, scoped askpass check and older pre-change checklist. Add current context beside the v3.5 reuse and v3.2 hook passages. Retain `--show-scope`, the Git 2.50.1 observation and the unverified Git 2.26 execution.
- [ ] T009 [P] [US1] Add both minimums and the fixture reason near the hook setting and scoped askpass discovery in `docs/configuration.md` at lines 550 and 958. Preserve the hook versions and explain why scoped discovery needs Git 2.26.
- [ ] T010 [P] [US1] Clarify both minimums and the fixture reason in the upgrade summaries at line 165 of `docs/releases.md` and line 17 of `references/update.md`. Preserve the scoped askpass requirement and the upgrade instructions for those releases.
- [ ] T011 [P] [US1] Add current guidance alongside merge-tree verification in `docs/stage-protocol.md` at line 84 and `docs/adr/0008-preserved-merge-only-workers.md` at line 30. Keep Git 2.38+ specific to verification and apply the reader table's limit ‘Each “Yes” covers only the Git requirement for that activity. Other dependencies and worker eligibility rules still apply.’
- [ ] T012 [P] [US1] Add the current minimums and fixture reason beside the hook discussions in `docs/troubleshooting.md` at line 508 and `SECURITY.md` at lines 51–55. Preserve the distinct Git 2.54 and 2.55 behavior.

**Checkpoint** — Repeat T005 and T006 against the edited sources. A prerequisite that requires another passage to explain the suite minimum fails the operator scenario.

## Phase 4 — User Story 2 — Prepare to run the suite (P1)

**Goal** — Contributors can choose Git before fixture setup and tell current advice from the evidence recorded for an earlier release. Covers FR-002, FR-004, SC-002 and SC-003.

**Independent test** — Compare the contributor instructions, release guidance and new entry for Git 2.27 and 2.28. Only the latter meets both general minimums. The text must explain why setup can fail before the test runs. Check the manual against these sources in Phase 5.

### Reader contract checks before editing

- [ ] T013 [P] [US2] Compare the test instructions and base-merge verification in `CONTRIBUTING.md` with the dependencies and limitations in `docs/release-notes.md`. Check the two contributor decisions against `docs/site/release-notes.html` and look for the upgrade action in `changes/unreleased/git-minimums.md`.
- [ ] T014 [P] [US2] Read the four v3.12.0 passages in `docs/release-notes-v3.12.0.md` and the dated entry in `CHANGELOG.md`. Identify where today's suite requirement is missing and distinguish the Git 2.50.1 record from the unverified Git 2.26 execution before making changes.

### Source changes

- [ ] T015 [P] [US2] Explain both minimums and temporary repository setup on `main` with `git init -b` beside the test instructions in `CONTRIBUTING.md` at line 18. Retain the separate Git 2.38+ base-merge verification rule at line 83 with the current general requirements.
- [ ] T016 [P] [US2] Clarify both minimums and the fixture reason separately in the dependencies and known limitations of `docs/release-notes.md` at lines 33 and 83. Keep the Git 2.38+ reuse rule and the statement that protected-settings support at 2.26 rests on version history, with execution only on a current Git.
- [ ] T017 [P] [US2] Add a labeled current clarification beside each dependency paragraph in `docs/release-notes-v3.0.0-rc.1.md`, `docs/release-notes-v3.0.0-rc.2.md`, `docs/release-notes-v3.0.0.md`, `docs/release-notes-v3.0.1.md` and `docs/release-notes-v3.0.2.md`. Keep each release's original dependency record.
- [ ] T018 [P] [US2] Annotate the dependency paragraphs in `docs/release-notes-v3.1.0-rc.1.md`, `docs/release-notes-v3.1.0-rc.2.md` and `docs/release-notes-v3.1.0.md` with the labeled current minimums and fixture reason.
- [ ] T019 [P] [US2] Add the labeled clarification to the dependency paragraphs in `docs/release-notes-v3.2.0-rc.1.md`, `docs/release-notes-v3.2.0.md` and `docs/release-notes-v3.2.1.md` while retaining hook details and fixture observations.
- [ ] T020 [P] [US2] Add current clarifications by the Git 2.55 hook observation in `docs/release-notes-v3.4.0.md` at line 78 and both Git 2.38+ reuse passages in `docs/release-notes-v3.5.0.md` at lines 33 and 147. Preserve the feature-specific versions.
- [ ] T021 [P] [US2] Label the current guidance at all four passages in `docs/release-notes-v3.12.0.md` at lines 17, 61, 93 and 119. Preserve scoped discovery, the separate Git 2.50.1 record, both validation caveats and the limits on authenticated publication.
- [ ] T022 [P] [US2] Add the labeled current guidance to each dependency paragraph in `docs/release-notes-v3.12.1.md`, `docs/release-notes-v3.12.2.md`, `docs/release-notes-v3.12.3.md` and `docs/release-notes-v3.13.0.md`. Preserve Git 2.38+ for reuse and the v3.13.0 validation record.
- [ ] T023 [P] [US2] Add the present-day clarification only beside the dated v3.12.0 scoped-configuration item in `CHANGELOG.md` at line 115. Preserve the original claims about Git 2.50.1 and 2.26, all other historical observations and the Unreleased pointer.
- [ ] T024 [P] [US2] Create `changes/unreleased/git-minimums.md` following `changes/README.md` with `section: Documentation`, one blank line and one nonempty bullet. Indent continuation lines by at least two spaces. Apply “One new Documentation entry carries the same prerequisite and reason. Upgrade Git below 2.28 before running the suite. This clarification requires no runtime upgrade or asset resync.” Include only actual validation scope and keep Git 2.26 execution unverified.

**Checkpoint** — Repeat T013 and T014 on the sources and read the fragment directly. The contributor can choose a version without inferring which Git a historical release tested. Defer the rendered comparison until the manual has been regenerated.

## Phase 5 — Polish and cross-cutting checks

**Goal** — Deliver matching Markdown and HTML, one accurate fragment and verifiable local results. Covers FR-003, FR-005 and SC-001 through SC-003.

### Generate once after the source edits

- [ ] T025 Run `python3 -B scripts/render_docs.py --ref v3.13.1` from the repository root using `scripts/render_docs.py` and its template `scripts/docs-page.html`. Compare the changed pages in `docs/site/` to the source map in `docs/site/README.md` and the link pin in `docs/releases.md`. Apply “A mapped source yields one page. All its passages carry the same meaning after rendering. Unmapped sources stay Markdown only.” Investigate unrelated changes. Regenerate after source corrections and never hand-edit HTML or digests.

### Compare each mapped source with the local manual

- [ ] T026 [P] Read `README.md` against `docs/site/index.html` and `docs/migration.md` against `docs/site/migration.html`. Repeat T005 on rendered text, including each upgrade step, the fixture option and the execution caveats.
- [ ] T027 [P] Compare `docs/configuration.md` with `docs/site/configuration.html`, `docs/releases.md` with `docs/site/releases.html`, `docs/stage-protocol.md` with `docs/site/stage-protocol.html` and `docs/troubleshooting.md` with `docs/site/troubleshooting.html`. Repeat the mapped parts of T006 and verify the feature rules survive rendering.
- [ ] T028 [P] Compare `docs/release-notes.md` with `docs/site/release-notes.html` and read `changes/unreleased/git-minimums.md` directly, even when untracked. Repeat T013 using `CONTRIBUTING.md` and verify both contributor decisions, the protected-settings limitation and the absence of a runtime upgrade or resync.
- [ ] T029 [P] Compare the labeled dependency paragraphs for both minimums and the fixture option in each pair from T017–T018. Check `docs/release-notes-v3.0.0-rc.1.md` → `docs/site/release-notes-v3.0.0-rc.1.html`, `docs/release-notes-v3.0.0-rc.2.md` → `docs/site/release-notes-v3.0.0-rc.2.html`, `docs/release-notes-v3.0.0.md` → `docs/site/release-notes-v3.0.0.html`, `docs/release-notes-v3.0.1.md` → `docs/site/release-notes-v3.0.1.html`, `docs/release-notes-v3.0.2.md` → `docs/site/release-notes-v3.0.2.html`, `docs/release-notes-v3.1.0-rc.1.md` → `docs/site/release-notes-v3.1.0-rc.1.html`, `docs/release-notes-v3.1.0-rc.2.md` → `docs/site/release-notes-v3.1.0-rc.2.html` and `docs/release-notes-v3.1.0.md` → `docs/site/release-notes-v3.1.0.html`.
- [ ] T030 [P] Compare the sources from T019–T020 with their pages. Check `docs/release-notes-v3.2.0-rc.1.md` → `docs/site/release-notes-v3.2.0-rc.1.html`, `docs/release-notes-v3.2.0.md` → `docs/site/release-notes-v3.2.0.html`, `docs/release-notes-v3.2.1.md` → `docs/site/release-notes-v3.2.1.html`, `docs/release-notes-v3.4.0.md` → `docs/site/release-notes-v3.4.0.html` and `docs/release-notes-v3.5.0.md` → `docs/site/release-notes-v3.5.0.html`. Verify current labels, the fixture reason, hook behavior and both reuse passages.
- [ ] T031 [P] Compare the sources from T021–T022 with their pages. Check `docs/release-notes-v3.12.0.md` → `docs/site/release-notes-v3.12.0.html`, `docs/release-notes-v3.12.1.md` → `docs/site/release-notes-v3.12.1.html`, `docs/release-notes-v3.12.2.md` → `docs/site/release-notes-v3.12.2.html`, `docs/release-notes-v3.12.3.md` → `docs/site/release-notes-v3.12.3.html` and `docs/release-notes-v3.13.0.md` → `docs/site/release-notes-v3.13.0.html`. Repeat T014 with `CHANGELOG.md` and verify all four v3.12.0 clarifications, historical execution limits and the 3.13.0 evidence.

### Final acceptance

- [ ] T032 Review every match from `git grep -n -E '2\.2[678]' -- README.md docs` in `README.md` and `docs/`, including wrapped HTML in `docs/site/`. Repeat the validation guide's case-insensitive Markdown search outside feature specs, including `references/update.md`, `CONTRIBUTING.md`, `SECURITY.md` and `CHANGELOG.md`. Reconcile with the coverage table. Reject a lone minimum, omitted fixture reason, raised runtime threshold or new compatibility claim. Correct affected sources and repeat T025 and affected comparisons.
- [ ] T033 Validate the single new entry in `changes/unreleased/git-minimums.md` with `python3 scripts/changelog.py check` using `scripts/changelog.py`. Run `bash tests/test_docs.sh` using `tests/test_docs.sh` for source digests, links and anchors. Require exit 0 from both. Check that the fragment describes the actual validation limits and repeat the checks after corrections.
- [ ] T034 Before review, run `bash tests/test_no_internal_refs.sh` and `bash tests/run.sh` using `tests/test_no_internal_refs.sh` and `tests/run.sh` with local fixtures and fake services. Require exit 0 for each. Report commands, actual exit codes and remaining limits in the stage report. Separate missing dependencies or permission denials from failed assertions.
- [ ] T035 Compare `git diff --name-status "$base" --` and `git ls-files --others --exclude-standard` with T001. Require `git diff --exit-code "$base" -- tests/ templates/ scripts/` and `git diff --check "$base" --` to exit 0. Verify `tests/`, `templates/`, `scripts/` and `.github/workflows/` are unchanged. Allow only the intended Markdown, mapped pages in `docs/site/` and the one new `changes/unreleased/git-minimums.md`. Inspect untracked whitespace directly and preserve the Unreleased pointer in `CHANGELOG.md` and other items in `changes/unreleased/`.

**Checkpoint** — Both readers reach the same decisions in source and published text. The check results establish documentation consistency within the reported environment. Execution on Git 2.26 remains unverified.

## Dependencies and execution order

| Work | Prerequisite | Completion condition |
|---|---|---|
| Setup → foundation | T001–T002 before T003–T004 | Starting state, evidence and passage rules agreed |
| US1 (P1) | Foundation → T005–T006 → T007–T012 | Operator reading passes on the edited sources |
| US2 (P1) | Foundation → T013–T014 → T015–T024 | Contributor reading passes on the edited sources and fragment |
| Integration | US1 and US2 → T025 → T026–T031 | All changed mapped pages agree with their sources |
| Acceptance | T026–T031 → T032 → T033 → T034 → T035 | Coverage, checks, validation limits and changed paths verified |

### Parallel examples

- **US1** — Read the requirements and migration passages in T005 while reviewing feature-specific guidance in T006. After both checks, T007 and T008 can edit separate sources alongside T009–T012.
- **US2** — Run the two manual readings T013 and T014 together. Then T016 can update the current notes while T021 handles the v3.12.0 history and T024 writes the fragment.
- **Shared manual** — Use a single renderer after all source writers finish. The six comparison groups T026–T031 can then read their disjoint page sets in parallel.

## Implementation strategy

1. **MVP first.** Complete setup, foundation and US1. Verify the operator decision from the requirements row and every migration entry point in isolation.
2. **Incremental delivery.** Add US2 and verify the contributor decision, historical qualifications and upgrade action. Both stories are P1 and can proceed independently after Phase 2.
3. **Finish together.** Regenerate the manual, complete both rendered scenarios and report actual local results. Keep each task unchecked until its own work is complete.
