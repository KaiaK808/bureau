# Feature Specification: Disable Codex memory in Bureau background stages

**Feature Branch**: Bureau's allocated branch for feature 003, named after [this directory](./)

**Created**: 2026-12-21

**Status**: Draft

**Input**: Bureau maintainer request and follow-up decision of 21 December 2026 on independent Codex reviews and unattended stages.

## Governance and security

Decision: required

Rationale: A shared operator profile can carry conclusions or private context from one ticket into another. An independent reviewer could inherit the implementer's assumptions, and a background run could leave new memories for later sessions. Bureau must disable both use and generation for each child while preserving the operator's stored data, login and interactive preferences. Verification must use synthetic inputs and must never inspect or publish the operator's memories.

## Overview

Bureau uses Codex as a second opinion. Every unattended Codex stage must start with agent-maintained memory off, just as background Claude stages do. Reviewers still receive the issue, changes and instructions Bureau explicitly supplies.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Get an independent review (Priority: P1)

As a maintainer, I want each reviewer to assess the supplied evidence without drawing on a previous run's memories or saving conclusions for the next run.

**Why this priority**: Earlier conclusions could bias the second opinion even when the reviewer has a fresh workspace.

**Independent Test**: Use a fake Codex executable with a synthetic profile that enables memory, generation and use. Check the arguments received by each review child, including follow-up reviews and the fallback verdict.

**Acceptance Scenarios**:

1. **Given** a profile that enables all three settings, **When** Bureau starts the correctness, security and performance reviewers, **Then** each child starts with the memory feature, generation and use explicitly off.
2. **Given** a late specialist pass or a fallback verdict is needed, **When** Bureau launches that child, **Then** it receives the same protection and retains the existing review restrictions.
3. **Given** a request for the tool-free finding verifier, **When** Codex cannot provide that restricted mode, **Then** Bureau continues to refuse the launch. A refused call cannot count as a protected child.

---

### User Story 2 - Keep personal preferences separate from background work (Priority: P1)

As an operator, I want every unattended stage to follow the same memory policy without editing my profile or changing my interactive sessions.

**Why this priority**: A single unguarded stage could use earlier memories or create new ones in the shared profile.

**Independent Test**: Capture each supported stage's launch with a fake Codex executable under both default and clean environment filtering. Compare the synthetic parent environment and profile before and after the calls.

**Acceptance Scenarios**:

1. **Given** the default profile or one that explicitly enables memory use and generation, **When** any supported stage starts, **Then** all three settings are off for that invocation under either filtering mode.
2. **Given** a retry or optional helper, **When** a new child starts, **Then** it gets the same overrides even if the previous attempt failed.
3. **Given** an operator who uses memory interactively, **When** a stage ends, **Then** the parent environment, profile settings and existing memories are unchanged. The operator can continue using their original preferences.

---

### User Story 3 - Verify the protection before adopting it (Priority: P2)

As an adopter, I want to know what Bureau enforces, which version was examined and how a maintainer can catch a missing safeguard.

**Why this priority**: Operators need to distinguish evidence about the provider's defaults from evidence about the commands Bureau sends.

**Independent Test**: Read the two operator references and the upgrade note. Compare a passing set of recorded launches with a control that removes the overrides from the launch.

**Acceptance Scenarios**:

1. **Given** the operator's versioned findings, **When** an adopter reads the memory guidance beside the Claude guard and the upgrade note, **Then** they can identify the observed default, the per-run override, the affected sessions, how to adopt the change and the limits of the evidence.
2. **Given** the same fake executable and assertions, **When** the overrides are removed from an otherwise valid launch, **Then** the check fails specifically for the missing settings and identifies the affected stage or review phase.

### Edge Cases

- A profile may enable generation and use individually. Neither setting may be left implicit, even when the feature itself is disabled or the profile already has memory off.
- A read-only review may run in private scratch space. Workspace isolation alone does not establish that memory is off.
- A login status check, a refused launch or a missing capture provides no evidence about a stage command. Missing an expected launch must fail the coverage check.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Bureau MUST disable agent-maintained memory for every unattended Codex execution through the shared provider runtime. The policy MUST hold after both default and clean environment filtering, regardless of inherited settings or operator configuration.
- **FR-002**: Each launched `codex exec` child MUST receive the maintainer-approved options `--disable memories`, `-c memories.generate_memories=false` and `-c memories.use_memories=false` together as effective command arguments. No conflicting option may re-enable any of them.
- **FR-003**: Coverage MUST include specification (specify, plan, tasks and digest), spec review, research, UX, copy, implementation, QA, code review, conflict resolution, upstream port and upstream summary whenever Codex is selected. This includes retries, all three review specialists, their late passes and the fallback verdict.
- **FR-004**: The policy MUST be limited to the child invocation. It MUST preserve the parent environment, operator configuration, existing memories, interactive Codex behavior, Claude's guards, login checks and existing sandbox and review restrictions. Unsupported calls MUST remain refused.
- **FR-005**: An offline regression test MUST check the actual arguments received by a fake Codex executable for each expected launch in FR-003 under both filtering modes. It MUST check each of the three options independently. A named negative control MUST demonstrate that the same assertions fail for missing memory options when the overrides are removed, even though the fake child still runs successfully.
- **FR-006**: `docs/provider-runtime.md` MUST record the supplied probe result, version, per-run behavior and evidence limits beside the Claude guard. `docs/configuration.md` MUST add one line beside `CLAUDE_CODE_DISABLE_AUTO_MEMORY` explaining the automatic Codex policy and its child-only scope. One fragment in `changes/unreleased/` MUST describe the change, how to adopt it, compatibility and validation limits.

### Key Entities

- **Agent-maintained memory** is context Codex saves for reuse across runs. Explicit stage inputs, managed project instructions, transcripts and Bureau's own evidence remain subject to their existing rules.
- **Stage child** is one unattended Codex execution started by Bureau. Every additional attempt or review role is a separate child, even when it shares the operator's profile.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of expected background launches in each filtering mode explicitly disable all three memory settings. No review pass, helper or retry can inherit an enabled setting.
- **SC-002**: The verification succeeds with all protections present and detects their removal on an otherwise successful launch, identifying the affected call and missing protection.
- **SC-003**: Across successful and failed stage attempts, there are zero changes to the operator's memory preferences, saved memories or parent environment attributable to the guard.
- **SC-004**: An adopter can use the published guidance to identify the observed version and default, explain which sessions are affected and apply the upgrade without changing personal settings.

## Assumptions

- On **21 December 2026**, the operator reported that **Codex CLI 0.177.4** listed `memories` as stable and enabled by default in `codex features list`. Both `codex -c features.memories=false features list` and `codex --disable memories features list` reported it disabled. The operator reported that command-line overrides take precedence over profile settings. Bureau inherits the operator's Codex home, so an unguarded run may use prior memories or generate new ones.
- The supplied observations establish the feature setting. They do not document a particular memory read or write. Implementation and QA must verify the final launch arguments and the negative control. A fake executable establishes what Bureau passes. Actual memory access in a live unattended session and compatibility with other CLI versions remain unverified.
- The maintainer accepted that memory is available. Repeating the probe at release time when the CLI version changes is out of scope, as are operator profile edits, memory cleanup, a new configuration switch and changes to interactive Codex outside Bureau.
