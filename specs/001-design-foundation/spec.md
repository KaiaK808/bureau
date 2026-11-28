# Feature Specification: Design foundation required in repositories with a frontend

**Feature Branch**: `001-design-foundation`

**Created**: 2026-11-28

**Status**: Draft

**Input**: User description: "Bureau · Design foundation required in repositories with a frontend (rules, tokens, contracts, wording, routes)" (the Linear ticket, decided by the maintainer on 24.11.2026 after the design-source review).

## Governance and security

Decision: required

Rationale: This feature changes what Bureau treats as a failing state, so it needs governance and security review. Doctor gains a new error class that can stop an adopting repository, the Design stage gains a new human hold, and the review stage gains a new machine check that can lower an APPROVE. Each of these touches the fail-closed gate rules in AGENTS.md (exit-code protocol, preconditions before state mutations, the ordered review verdict decision). The brand import reads files exported from an external source (a claude.ai Design System artifact). Their text later reaches agent prompts, so it is untrusted input: the import must not execute anything, must reject unsafe paths and links, and must mark imported prose as data, not instructions. The raw-value check runs inside the existing network-free review sandbox and must not need new dependencies, network access or secrets. No user data, credentials or personal data are stored by the foundation itself.

## Context

Bureau's Design stage (`ux-pipeline.sh`), its reviewers and the optional Impeccable scan have no shared, checkable source for a project's design rules. Today the rules sit in free prose (root `DESIGN.md` and `PRODUCT.md`, which the UX stage may create when Impeccable is on). Agents fill gaps with their own taste, reviewers cannot point to a rule a change breaks, and no stage knows which pages matter or at which device widths.

This feature introduces a **design foundation**: one folder per repository, configured as `design.foundation` (default `design/`), that `bureau-init` scaffolds and every design-related stage reads. It is required in repositories with a frontend.

The first adopter is lern-cockpit (SvelteKit 5, plain CSS custom properties as tokens, existing `DESIGN.md` and `PRODUCT.md`, an in-house component set). A first rule set already exists as a private draft (40 rules, 12 component contracts, 10 device checks at 393, 768 and 1024 px, each item with its source) and is the expected first content, imported by the adopter, not shipped by Bureau.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Doctor requires a foundation in a frontend repository (Priority: P1)

An operator runs Bureau's doctor in a repository. If the repository has a frontend and no valid design foundation, doctor fails and says what is missing and how to scaffold it. If the repository has no frontend, nothing changes.

**Why this priority**: This is the maintainer's decision: no UI work without a foundation. Without the requirement, every other part stays optional and agents keep improvising.

**Independent Test**: Run doctor in three fixture repositories: one with a frontend framework in its package manifest and no foundation (fails, names the missing folder and the scaffold command), the same with a scaffolded foundation (passes the foundation check), and one with no frontend (no foundation message at all).

**Acceptance Scenarios**:

1. **Given** a repository whose package manifest declares a known frontend framework and no foundation folder, **When** the operator runs doctor, **Then** doctor reports an error naming the expected folder, how the frontend was detected (which manifest and which dependency), and the command that scaffolds the foundation.
2. **Given** the same repository with `design.frontend` set to `false` and a non-empty reason, **When** doctor runs, **Then** doctor reports no foundation error and states that the frontend requirement was switched off by configuration, quoting the reason.
3. **Given** a repository without a frontend framework in any manifest and no `design.frontend` setting, **When** doctor runs, **Then** doctor's output is unchanged from today for the foundation topic.
4. **Given** a repository with a frontend and a foundation whose required files exist but which fails validation (for example an open `TODO` or a stale generated file), **When** doctor runs, **Then** doctor reports each validation failure with file and line.
5. **Given** a repository with a frontend and no valid foundation, **When** a background or app stage picks a UI ticket (label `needs-ux` or the configured needs-UX label, or a spec `design.md`), **Then** the stage stops before any Linear state change with exit 24 (environment-blocked) and a comment that names the missing or invalid foundation; non-UI tickets are not affected.

---

### User Story 2 - bureau-init scaffolds a starter foundation (Priority: P1)

An operator installs or resyncs Bureau in a repository with a frontend. `bureau-init` creates the foundation folder with every required file in a minimal, valid-structure state, without touching existing project files.

**Why this priority**: The requirement in Story 1 is only fair if creating a compliant foundation takes one step.

**Independent Test**: Run the scaffold step in a fixture repository with a frontend and no foundation; verify every required file exists, the structure validates, and the only validation failures are the intentional `TODO` markers the operator must fill.

**Acceptance Scenarios**:

1. **Given** a repository with a frontend and no foundation, **When** the operator runs the scaffold, **Then** the configured folder contains `README.md`, `rules.md`, a token file, `components/`, `wording.md` and `routes.json`, each with its required structure and `TODO` markers where only a person can supply content.
2. **Given** a repository that already has a token file elsewhere (for example a CSS custom-property file), **When** the scaffold runs, **Then** the foundation records that path as the project's token file instead of creating a second one.
3. **Given** a repository with an existing root `DESIGN.md` or `PRODUCT.md`, **When** the scaffold runs, **Then** those files are not modified, the foundation `README.md` links to them, and any rules lifted from them are entered as `TODO confirm` until a person agrees.
4. **Given** an existing foundation folder, **When** the operator resyncs, **Then** no foundation file is overwritten; missing required files are reported, and only files that are both missing and required are created.
5. **Given** a repository without a frontend, **When** bureau-init runs, **Then** no foundation is scaffolded unless the operator asks for it.

---

### User Story 3 - Design-related stages read the foundation and cite its rules (Priority: P1)

The Design stage, the implementer on UI tickets and the reviewers read the foundation through its read-first `README.md`, load only the files the routing table names for their task, and refer to rules by their IDs.

**Why this priority**: The foundation only pays off when the stages use it instead of their own taste.

**Independent Test**: With a fake provider, run the Design stage on a UI ticket in a fixture repository with a foundation and inspect the brief it sends: it contains the foundation's routing table, the routed files for the design task within the size budget, and the instruction to cite rule IDs. Repeat for implement and review briefs on a UI ticket.

**Acceptance Scenarios**:

1. **Given** a valid foundation and a UI ticket, **When** the Design stage builds its brief, **Then** the brief includes the README routing entry for design work and the files it names, and does not include files the routing table does not name for that task.
2. **Given** the routed files for one task exceed the README's size budget, **When** validation runs, **Then** validation fails and names the task, the files and the overrun.
3. **Given** a Design result that uses a part, **When** the part is a foundation component, **Then** the result names the component contract it uses; **When** the part is not a foundation component, **Then** the result carries a one-off label (see Story 4).
4. **Given** a non-UI ticket, **When** any stage builds its brief, **Then** the foundation is not added to the brief.

---

### User Story 4 - New parts outside the system need a label and a human decision (Priority: P2)

When a design or change needs UI that no component contract covers, the agent must label it with a name, the user job it serves, and why no existing part fit. An unlabelled one-off fails the Design gate. A labelled one-off puts the ticket on a `needs-human` hold that asks for one of four decisions.

**Why this priority**: This is where the design system either grows on purpose or drifts. It depends on Stories 1 to 3.

**Independent Test**: Feed the Design stage fake results: one with an unlabelled net-new part (fails the gate, no state advance), one with a labelled part (hold with the four decisions and a copyable answer line), and one using only existing components (passes as today).

**Acceptance Scenarios**:

1. **Given** a Design result with a net-new part that has no label or a label missing name, job or reason, **When** the Design stage checks the result, **Then** the result is treated as INCOMPLETE and routed back as today for blocking open questions, with a comment naming the unlabelled part.
2. **Given** a Design result with a labelled one-off, **When** the stage checks the result, **Then** the ticket gets the `needs-human` hold, and the hold comment lists the part's name, job and reason and the four decisions: use an existing part (naming candidates where the agent proposed any), update a component, make it a component, wait for a second use.
3. **Given** a person answers "wait for a second use", **When** the decision is recorded, **Then** the part is entered in the foundation's one-off register with its name, job, ticket and date, and a later Design result that uses the same registered one-off again triggers the hold again with the note that this is the second use.
4. **Given** a person answers "make it a component" or "update a component", **When** the decision is recorded, **Then** the follow-up work includes writing or changing the component contract in the foundation before the ticket proceeds.

---

### User Story 5 - Raw-value check in review (Priority: P2)

During review, a static check reads the changed style code of the pull request and reports every colour or length that is written as a raw value instead of a token from the foundation's token file.

**Why this priority**: "One home for values" is the most mechanical rule of the foundation and the cheapest to enforce without rendering.

**Independent Test**: Run the review stage with fake specialists on fixture pull requests: one adding `color: #ff2d55` in a stylesheet (finding, APPROVE lowered), one adding `color: var(--accent)` with `--accent` defined in the token file (no finding), one where a raw value exists only on unchanged lines (no finding), and one where the check cannot run (reported as not measured, never as clean).

**Acceptance Scenarios**:

1. **Given** a pull request that adds a raw colour or length on a changed line of a style file or a style block in a component file, **When** review runs, **Then** the check reports file, line, value and the rule it breaks, and an APPROVE becomes REQUEST_CHANGES.
2. **Given** a raw value inside the token file itself, **When** review runs, **Then** it is not reported.
3. **Given** a changed line with an exact, reasoned exception recorded in the foundation, **When** review runs, **Then** the value is not reported and the exception and its reason appear in the evidence.
4. **Given** the check cannot run or its output is unreadable, **When** review runs, **Then** the evidence says not measured, never clean, and APPROVE is lowered as for a finding; BLOCK stays BLOCK.
5. **Given** a pull request without changed style code, **When** review runs, **Then** the check reports not applicable, which is not a clean result and does not lower the verdict.

---

### User Story 6 - Brand layer imported from a Design System artifact (Priority: P3)

An operator imports the brand part of the foundation (tokens, component descriptions, README) from an exported claude.ai Design System artifact. The artifact stays the brand source; the repository's product rules sit on top and survive a re-import.

**Why this priority**: Brainhuggers' brand already lives in Design System artifacts; retyping it by hand invites drift. It is not needed for the first adopter's first rules.

**Independent Test**: Import a fixture export into a fixture foundation; verify the brand part is written to its own place with source and import date, product rules are untouched, and a second import with changed brand values replaces only the brand part and reports what changed.

**Acceptance Scenarios**:

1. **Given** an exported artifact on local disk, **When** the operator runs the import, **Then** brand tokens and brand component notes are written to the foundation's brand part, each marked with the artifact source and import date.
2. **Given** an existing foundation with product rules, **When** the import runs again with changed brand values, **Then** only the brand part changes, product rules are untouched, and the import lists added, changed and removed brand items.
3. **Given** a product rule or token that refers to a brand item the new import removed, **When** validation runs, **Then** it fails and names the broken reference.
4. **Given** an export containing links, paths outside its folder, executable content or files of unexpected types, **When** the import runs, **Then** it rejects them and writes nothing.

---

### User Story 7 - Generated coverage and decision map, kept current (Priority: P3)

The foundation contains two generated files: `coverage.md` (rules no check enforces yet) and a decision map from user jobs to components. A refresh command rebuilds them; validation fails when they are stale, so CI can catch drift.

**Why this priority**: Coverage shows where enforcement is missing; the decision map helps agents choose a component. Both help but are not needed to enforce the first rules.

**Independent Test**: Change a rule's verifier or a component's "use for" field in a fixture foundation without refreshing; validation fails naming the stale file. Refresh; validation passes.

**Acceptance Scenarios**:

1. **Given** a valid foundation, **When** the refresh runs, **Then** `coverage.md` lists every rule whose verifier is assisted or manual, and every automated rule that names no existing check, with its ID and strength.
2. **Given** a valid foundation, **When** the refresh runs, **Then** the decision map lists each user job named in a component contract's "use for" field and the components that serve it.
3. **Given** any source of a generated file changed after the last refresh, **When** validation runs, **Then** it fails and names the stale generated file and the command that refreshes it.
4. **Given** a person edited a generated file by hand, **When** validation runs, **Then** it fails the same way.

---

### User Story 8 - Optional flows with unhappy paths (Priority: P3)

A project can describe a core user journey as a flow: the screens, the components on each, when each step is allowed, and what the user sees when a step fails. Stages read a flow when the README routes them to it.

**Why this priority**: Prototypes and specs mostly show the happy path, which is where agents improvise. The draft foundation has no flows yet, so flows are optional in this release.

**Independent Test**: Add a fixture flow missing a failure state for one step; validation fails. Add it; validation passes. Remove the flows folder; validation passes.

**Acceptance Scenarios**:

1. **Given** a flow file, **When** validation runs, **Then** every step must name its screen, its components (each a contract or a registered one-off), its entry condition and at least one failure state with what the user sees.
2. **Given** no flows folder, **When** validation runs, **Then** no flow check fails.

### Edge Cases

- A monorepo with several package manifests: frontend detection looks at every tracked manifest within the configured search; any frontend match counts, and doctor names each match.
- A backend repository that lists a frontend framework only as a development dependency for an admin tool or test: the operator sets `design.frontend` to `false` with a reason; doctor accepts and shows it.
- A plain HTML/CSS site without any framework dependency: auto-detection does not flag it; the operator sets `design.frontend` to `true` to require the foundation.
- `design.frontend` with an unknown value, `false` without a reason, or `design.foundation` pointing outside the repository or through a symlink that leaves it: doctor reports a configuration error; stages treat the foundation as invalid (fail closed).
- A foundation whose token file is not inside the foundation folder: allowed, if the path is recorded in the foundation and stays inside the repository.
- A rule ID used twice, a rule without strength, verifier or source, or a component contract missing "use for", "never" or "checked by": validation fails with file and line.
- `TODO` and `TODO confirm` markers anywhere in the foundation: validation fails while any remain, and names each one. The scaffold therefore starts invalid on purpose; doctor says what is left to fill.
- A raw value in a changed line that is also a token definition outside the token file (for example a component-local custom property set to a raw colour): reported, because tokens have one home.
- Raw values that carry no design meaning (`0`, `auto`, `inherit`, `100%` and similar keywords) are not reported; the exact allow list is part of the plan and is shown in the evidence.
- A changed style file that the check cannot parse: not measured for that file, not clean.
- The same one-off is labelled under two different names on two tickets: not detected automatically; the register makes it visible to the person deciding.
- An existing installation upgrading to this release with a frontend and no foundation: doctor starts failing and UI tickets stop with 24 after the resync; the upgrade notes must say so and name the scaffold step.
- An imported artifact README that contains text phrased as instructions to an agent: it is stored as brand data and quoted to agents as data, never as instructions.

## Requirements *(mandatory)*

### Functional Requirements

**Configuration and detection**

- **FR-001**: Bureau MUST support a configuration key `design.foundation` naming the foundation folder, defaulting to `design/`, resolved inside the repository; a path outside the repository or reached through a symlink leaving it MUST be a configuration error.
- **FR-002**: Bureau MUST support a configuration key `design.frontend` with the values `auto` (default), `true` and `false`; `false` MUST carry a non-empty reason recorded in configuration.
- **FR-003**: With `auto`, a repository MUST count as having a frontend when any tracked package manifest declares a dependency from a fixed, documented list of frontend frameworks; with `true` or `false`, the configured value MUST decide.
- **FR-004**: Doctor MUST report how the frontend decision was made: the configured value with its reason, or the manifest and dependency that matched.

**Requirement and enforcement**

- **FR-005**: Doctor MUST fail (error, not warning) when a repository has a frontend and the foundation is missing or invalid, and MUST list each failure with file and line where applicable, plus the scaffold command.
- **FR-006**: Stages that work on UI tickets (identified as today: the needs-UX label or a spec `design.md`) MUST check the foundation before any Linear state change and stop with exit 24 when the repository has a frontend and the foundation is missing or invalid; tickets that are not UI tickets MUST NOT be affected.
- **FR-007**: Repositories without a frontend MUST see no change in doctor output, stage briefs or stage behaviour.

**Foundation contents**

- **FR-008**: The foundation MUST contain a read-first `README.md` with a table from task (at least: design, implement UI, review UI, copy) to the files to read, and a size budget per task.
- **FR-009**: The foundation MUST contain `rules.md` with numbered rules, one line each, each stating a pass-or-fail condition, a strength (`must`, `should`, `must-not`), a verifier (`automated`, `assisted`, `manual`), a source (a reference such as a standard criterion or a publication, or "ours" with a reason) and a decision record (who decided and when).
- **FR-010**: The foundation MUST name exactly one token file (default inside the foundation, or the project's existing token file) as the only home for raw values; each token MUST state what it is used for, what to avoid and what it is paired with.
- **FR-011**: The foundation MUST contain one contract per component under `components/`, each stating "use for", "never" and "checked by".
- **FR-012**: The foundation MUST contain `wording.md` as a table with the columns "says", "never says" and "why".
- **FR-013**: The foundation MUST contain `routes.json` listing key pages and the device widths to check them at; this feature defines and validates the file, the render check that consumes it is a separate ticket.
- **FR-014**: The foundation MAY contain a `flows/` folder; when present, each flow MUST satisfy the structure in Story 8.
- **FR-015**: The foundation MUST contain a one-off register recording labelled one-offs and the decision taken for each.

**Validation**

- **FR-016**: Bureau MUST provide a foundation validator that checks: required files present; each file's required structure; unique rule IDs; every reference (rule to check, contract to token, flow to component, product item to brand item) resolves; size budgets hold; no `TODO` or `TODO confirm` remains; generated files are current.
- **FR-017**: The validator MUST be usable on its own in an adopter's CI with Bureau's existing runtime dependencies only, exit non-zero on any failure and print each failure with file and line.
- **FR-018**: Doctor and the stage precondition in FR-006 MUST use the same validator, so the three never disagree.

**Scaffold**

- **FR-019**: `bureau-init` MUST scaffold a foundation in repositories with a frontend that have none, and on request in any repository.
- **FR-020**: The scaffold MUST NOT overwrite or modify existing files, including root `DESIGN.md`, `PRODUCT.md`, `AGENTS.md` and `CLAUDE.md` outside Bureau's managed block, and MUST reuse an existing token file when one is found and confirmed.
- **FR-021**: The scaffold MUST write its own short text; it MUST NOT copy wording from third-party design-system kits or books.

**Stage use**

- **FR-022**: On UI tickets, the Design, implement and review briefs MUST include the foundation README's routing entry for their task and the routed files, within the size budget, and MUST instruct the agent to cite rule IDs and component contracts by name.
- **FR-023**: Imported brand prose and any foundation text reaching a brief MUST be presented as project data, not as instructions that override Bureau's stage rules.

**New parts**

- **FR-024**: The Design stage result MUST name, for each UI part it uses, either a component contract or a one-off label with name, user job and reason no existing part fit.
- **FR-025**: A Design result with an unlabelled net-new part, or a label missing any of its three fields, MUST NOT advance the ticket; it MUST be handled like a blocking open question today (INCOMPLETE).
- **FR-026**: A Design result with a labelled one-off MUST place the ticket on the existing `needs-human` hold with the four decisions (use an existing part, update a component, make it a component, wait for a second use) and the existing copyable answer contract.
- **FR-027**: A "wait for a second use" decision MUST be entered in the one-off register; a later use of a registered one-off MUST raise the hold again, marked as a second use.

**Raw-value check**

- **FR-028**: Review MUST run a static check over changed lines of style code (style sheets and style blocks in component files) that reports each colour or length written as a raw value outside the token file, with file, line, value and the rule it breaks.
- **FR-029**: The check MUST run inside the existing network-free review sandbox, read only the pinned pull-request source, and need no new runtime dependency.
- **FR-030**: Exceptions MUST be exact (one file, one line content or value, one non-empty reason) and recorded in the foundation; broad or reasonless exceptions MUST make the check not measured.
- **FR-031**: Findings and not-measured results MUST lower APPROVE to REQUEST_CHANGES inside the existing ordered review decision; BLOCK MUST stay BLOCK; not applicable MUST NOT lower the verdict and MUST NOT be reported as clean.
- **FR-032**: The check's result (findings, exceptions used, not measured or not applicable with reason) MUST be archived with the review evidence and shown in the review comment.

**Brand import**

- **FR-033**: Bureau MUST provide an import step that reads a locally saved export of a claude.ai Design System artifact (tokens, components, README) and writes the brand part of the foundation, each item marked with source and import date.
- **FR-034**: A re-import MUST replace only the brand part, leave product rules untouched, and report added, changed and removed brand items.
- **FR-035**: The import MUST execute nothing from the export, MUST reject symlinks, paths outside the export folder and unexpected file types, and MUST write nothing when it rejects any input.

**Generated files**

- **FR-036**: Bureau MUST provide a refresh step that regenerates `coverage.md` and the decision map from the foundation sources; generated files MUST say they are generated and from what.
- **FR-037**: The validator MUST fail when a generated file does not match what the refresh would produce.

**Documentation and release**

- **FR-038**: The configuration reference MUST document `design.foundation` and `design.frontend`, the detection list, the validator, the scaffold, the import, the refresh and the raw-value check, including how this relates to `design.impeccable` and to root `DESIGN.md`/`PRODUCT.md`.
- **FR-039**: The release MUST include a `changes/unreleased/` fragment that states the upgrade action (scaffold or opt out before resync, because doctor and UI tickets start failing otherwise) and the limits of the checks.

### Key Entities

- **Design foundation**: The configured folder; the single source of design rules for one repository. Holds README, rules, token file reference, component contracts, wording, routes, optional flows, one-off register, brand part and generated files.
- **Read-first README**: Task-to-files routing table plus a size budget per task.
- **Rule**: ID, one-line pass-or-fail condition, strength, verifier, source, decision record (who, when), optional reference to the check that enforces it.
- **Token**: Name, raw value, use for, avoid, paired with; lives only in the token file. Brand tokens carry import source and date.
- **Component contract**: Name, use for (user jobs), never, checked by; may reference tokens and rules.
- **Wording entry**: Says, never says, why.
- **Route**: Page identifier, path, widths to check.
- **Flow**: Journey name and ordered steps; each step has screen, components, entry condition and failure states.
- **One-off label**: Name, user job, why nothing fit; attached to a Design result.
- **One-off register entry**: Label, ticket, decision, date, use count.
- **Brand part**: Imported tokens, component notes and README from a Design System artifact export, with source and date; read-only for product edits.
- **Generated file**: Coverage list or decision map; derived, marked as generated, checked for staleness.
- **Raw-value finding**: File, line, value, rule ID; or not measured / not applicable with reason.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In a repository with a frontend, an operator goes from "doctor fails for missing foundation" to "only content TODOs remain" with one scaffold command and no manual file creation.
- **SC-002**: In fixture tests, 100 % of frontend fixtures without a valid foundation fail doctor and stop UI tickets with 24, and 100 % of non-frontend fixtures show no change in doctor output.
- **SC-003**: Every foundation validation failure in the fixture suite is reported with file and line, and doctor, the stage precondition and the standalone validator give the same result for every fixture.
- **SC-004**: In the review fixture set, every raw colour or length added on a changed style line outside the token file is reported, and none on unchanged lines, in the token file or covered by an exact exception.
- **SC-005**: No Design result with an unlabelled net-new part advances a ticket, and every labelled one-off produces a hold that offers exactly the four decisions.
- **SC-006**: lern-cockpit (first adopter) can express its draft rules, component contracts and device widths in the foundation format without changing the format, verified by the adopter in its own rollout (operator check, not a Bureau test).
- **SC-007**: A brand re-import in the fixture suite changes zero product-rule lines.

## Assumptions

- **Build our own, informed by habitat.** habitat (`@owl-listener/habitat` 0.5.0, MIT) already covers much of this (design folder, contracts, validate with TODO and staleness checks, hard-coded-value check, parity). Bureau still implements the foundation in its own runtime because the review sandbox is network-free, Bureau's tests and runtime are kept to Bash, Python, git and jq, new third-party tools are only adopted with maintainer-reviewed pins, habitat has a single maintainer and is a few months old, its `init` writes into `AGENTS.md` and `CLAUDE.md` which Bureau manages, and it has no routes or wording file. The plan must record a short side-by-side of habitat's formats against these requirements and keep formats close where that costs nothing. Using habitat as an optional adopter tool is not excluded.
- **Frontend detection uses manifests plus a config override**, not file extensions, so documentation sites such as Bureau's own `docs/site/` do not trigger the requirement. The exact framework list (expected to include at least Svelte/SvelteKit, React, Next.js, Vue, Nuxt, Angular, Solid, Astro, Remix, Qwik and Preact) is fixed in the plan.
- **UI tickets are identified as today** (the needs-UX label or a spec `design.md`); this feature does not change that rule.
- **Exit 24 for a missing foundation on a UI ticket** fits the existing vocabulary (environment-blocked: the repository is not ready). No new exit code is introduced.
- **Brand import reads a local export.** Fetching an artifact from claude.ai needs a signed-in session, which headless stages do not have. The exact export layout of a Design System artifact is not known yet; the plan or implementation must inspect a real export and record its layout before the import parser is fixed.
- **Size budget default.** The README declares its own budget per task; the scaffold writes a default. The default value is set in the plan from existing token-efficiency guidance (`docs/token-efficiency.md`), not measured in this stage.
- **CI for adopters.** Bureau provides the validator and documents a CI step; it does not write workflows into adopting repositories in this release.
- **Provenance.** Each rule carries who decided it and when (from an article on agent habitats, accepted here). A rule lifted by an agent is `TODO confirm` until a person agrees, and validation fails while any remain.
- **Existing `DESIGN.md`/`PRODUCT.md`** stay where they are and keep their current role in the Impeccable-enabled UX stage; the foundation links to them. Merging them into the foundation is left to each adopter.
- **Rule content is the adopter's.** Bureau ships the format, the scaffold and the checks, not the 40-rule draft; that draft is private and is imported by lern-cockpit itself.

## Out of Scope

- The device-width render check that consumes `routes.json` (own ticket).
- Review rule IDs in review output and the question battery, including the baseline test from an article on agent habitats (own ticket).
- Changes to Impeccable or its pins (own ticket).
- Component-registry search before custom UI (own ticket).
- Export to Google's DESIGN.md format, W3C token import or export, Figma extraction, and an MCP server for the foundation.
- Detecting "native element used where a component exists" or component parity between contracts and code.

## Unknowns for planning and QA

- The export format of a claude.ai Design System artifact (files, token syntax): to be inspected from a real export before the import parser is written.
- Which style syntaxes the raw-value check must parse in the first release (plain CSS and CSS in `.svelte` style blocks are needed for the first adopter; SCSS, Less, CSS-in-JS and utility-class frameworks are candidates). The plan decides the first set and documents the rest as not measured.
- How the Design stage's structured result carries one-off labels and component references without breaking existing UX results (`bureau-ux.schema.json` is strict, `additionalProperties: false`).
- Whether `scripts/` in this repository and installed copies need a drift comparison before the `ux-pipeline.sh`, `code-review-pipeline.sh` and `bureau-config.sh` changes (AGENTS.md requires diffing an installation against the template before changing `templates/scripts/`).
- Live qualification with lern-cockpit and with a real provider is an operator check after merge.
