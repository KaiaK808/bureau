# Implementation Plan: Design foundation required in repositories with a frontend

**Branch**: `001-design-foundation` | **Date**: 2026-11-28 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/001-design-foundation/spec.md` (the Linear ticket)

## Summary

Bureau gains a per-repository design foundation, a folder (`design/` by default) of machine-checkable markdown and JSON: routing README, rules with provenance, token documentation pointing at one CSS token file, component contracts, wording, routes, a one-off register, an optional set of flows, an optional imported brand part, and two generated files. One stdlib-only helper, `templates/scripts/bureau-design.py`, owns detection, validation, scaffold, refresh, brief context, one-off classification, the raw-value check and the brand import. Doctor, the stage precondition and adopter CI all call its single `validate()` function.

In a repository with a frontend (detected from tracked `package.json` files, or set in configuration), doctor fails without a valid foundation, and the UX, implement and review stages stop UI tickets with exit 24. The UX, implement, review and copy briefs carry the routed foundation files as untrusted data. The UX result gains an optional `parts` list, so unlabelled net-new parts become INCOMPLETE and labelled one-offs raise a design hold built on the implementation hold contract. Review adds a raw-value floor to `decide_review_verdict`, placed between the secrets floor and the cycle cap. Repositories without a frontend see no change. Decisions and their evidence are in [research.md](research.md).

## Technical Context

**Language/Version**: Bash 3.2+ (stage scripts), Python 3.9+ stdlib (helper, doctor, runtime, installer)

**Primary Dependencies**: git, jq; no new runtime dependency (FR-017, FR-029)

**Storage**: Files in the adopting repository (`design/`), `.bureau.json` keys under `design`, review artifacts directory for evidence, the existing hold records in the shared git dir

**Testing**: `bash tests/run.sh` (Bash test files plus Python `*_test.py` helpers, fake Linear and fake providers, as in `tests/test_impeccable.sh`)

**Target Platform**: macOS and Linux hosts running Bureau stages, and adopter CI for `validate`

**Project Type**: Installer skill plus template bundle (runtime scripts copied into adopting repositories)

**Performance Goals**: None measured. The helper reads only the foundation and the changed blobs of one PR. No benchmark is part of this plan.

**Constraints**: Fail closed everywhere: an unreadable manifest, an invalid configuration or helper output that cannot be read counts as invalid or not measured, never as clean. Network-free review. No writes outside the foundation by the scaffold. Exit-code vocabulary unchanged. Preconditions before state mutations.

**Scale/Scope**: First adopter: about 40 rules, 12 contracts and 3 widths. Brief budget 32768 bytes per task by default (research R12, not measured).

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

`.specify/memory/constitution.md` is the unfilled Spec Kit template (placeholders only). The binding rules for this repository are in AGENTS.md, and the gates below come from it.

| Gate (AGENTS.md) | Status | How the design meets it |
|---|---|---|
| Invariant 1: no `$CLAUDE` for Linear CRUD | pass | Comments, labels and holds go through `post_comment`, `mark_needs_human` and the new `post_design_hold` in `bureau-config.sh`. The provider is used only for the UX, implement and review work it already does. |
| Invariant 3: preconditions before state mutations | pass with refinement | `bureau_design_gate` runs before any state move on a resolved ticket and before the provider call. It never moves the ticket. The existing earlier error routes are unchanged (research R4). |
| Invariant 4: exit codes are a protocol | pass | Uses 24 (environment-blocked) and 25 (hold). No new code. Helper exits stay internal. |
| Invariant 7 and the ordered review decision | pass | New floor inside `decide_review_verdict` after `secrets`, before the caps. BLOCK stays BLOCK. Not measured holds. Not applicable is never clean (research R9). |
| Drift across installations | pending (task) | Diff installations A and B for every touched script before changing it (research R16). This repo's installed copies are identical to the templates. |
| Tests dependency-light, fakes for providers | pass | stdlib Python, fixture repositories, fake providers. The real output parsing (jq shape checks, `parse_claude_json`) stays in the tested path. |
| Stage prompt rules 1–4 | pass | No new fan-out. The foundation block says who writes (the UX agent writes design artifacts and, only after a component decision, `components/`). No count caps added. The raw-value check is deterministic, so no model finding needs verifying. |
| Preserve customised files and user instruction text | pass | The scaffold never overwrites and never edits `AGENTS.md`, `CLAUDE.md`, `DESIGN.md` or `PRODUCT.md`. Foundation files stay out of `.bureau-install.json`. |
| Shipping: changes fragment, docs with templates | pass (task) | `changes/unreleased/design-foundation.md` with the upgrade action and limits. `docs/configuration.md`, `references/setup.md`, `references/resync.md` and `references/runtime-patterns.md` are updated alongside. |
| Governance section in spec.md | pass | `Decision: required` with rationale, present at column 0 before any code block. |

Post-design re-check (after Phase 1): unchanged, all pass. The two refinements (R4 check point, R9 non-UI style changes) are recorded for spec review rather than decided silently.

## Project Structure

### Documentation (this feature)

```text
specs/001-design-foundation/
├── spec.md
├── plan.md                 # this file
├── research.md             # Phase 0: decisions R1–R16, habitat side-by-side
├── data-model.md           # Phase 1: entities and validation rules
├── quickstart.md           # Phase 1: validation scenarios
├── contracts/
│   ├── foundation-format.md
│   ├── bureau-design-cli.md
│   ├── ux-result-and-design-hold.md
│   ├── review-evidence.md
│   └── brand-import.md     # layout section pending a real export
├── checklists/requirements.md
└── tasks.md                # Phase 2, /speckit-tasks (not created here)
```

### Source Code (repository root)

```text
templates/scripts/
├── bureau-design.py          # NEW: detect, validate, scaffold, refresh, context, parts, register, rawvalues, import
├── bureau-design.sh          # NEW: bureau_ui_ticket, bureau_design_active, bureau_design_gate, bureau_design_context
├── bureau-impeccable.sh      # bureau_impeccable_ui → enabled && bureau_ui_ticket
├── bureau-ux.schema.json     # optional parts[]
├── bureau-hold-context.py    # --kind implement|design marker
├── bureau-config.sh          # post_design_hold; post_comment guard; decide_review_verdict design-tokens step
├── bureau-doctor.py          # validate(): design keys; diagnose(): design_foundation report + errors
├── bureau-runtime.py         # prepare(): AdmissionStop(24) for ux/implement/code_review UI tickets
├── ux-pipeline.sh            # gate, context, parts gate, hold, answer handling, write rule
├── implement-pipeline.sh     # gate, implement-ui context
├── code-review-pipeline.sh   # gate, review-ui context, rawvalues run + floor + note
└── copy-pipeline.sh          # copy context on UI tickets (no gate)
scripts/bureau_install.py     # --scope design → scaffold
references/setup.md, references/resync.md, references/runtime-patterns.md
docs/configuration.md         # design.foundation, design.frontend, validator, scaffold, import, refresh, raw-value check
changes/unreleased/design-foundation.md
tests/
├── test_design_foundation.sh + design_foundation_test.py   # NEW
├── test_design_rawvalues.sh + design_rawvalues_test.py     # NEW
├── test_ux_design_foundation.sh                            # NEW (fake provider)
├── test_review_verdict_order.sh                            # extended
├── test_doctor.sh / doctor_test.py                         # extended
├── test_installation.sh / installation_test.py             # extended (scope design)
└── test_shared_runtime.sh / shared_runtime_test.py         # extended (prepare 24)
```

**Structure Decision**: Everything that runs in an adopting repository goes into `templates/scripts/` and reaches adopters through the scripts scope. The scaffold is reachable both from the installed helper and from `bureau_install.py --scope design`. No foundation content is shipped. Bureau's own repository has no tracked `package.json`, so the feature does not apply to it (FR-007 holds for the self-host install).

## Implementation order

Each step leaves the suite green. Later steps depend on earlier ones.

1. Drift comparison for the touched scripts (R16), recorded in the PR.
2. `bureau-design.py` core: config, detect, validate, plus the format fixtures (Stories 1 and 2 data, Story 7 staleness, Story 8 flows). Tests first.
3. Doctor integration and the scaffold, then `bureau_install.py --scope design` (Stories 1 and 2).
4. `bureau-design.sh`, the `bureau_ui_ticket` refactor, gates in three stages and app `prepare` (Story 1, scenario 5).
5. Brief context in UX, implement, review and copy (Story 3).
6. `parts` schema, parts gate, design hold and answers, register (Story 4).
7. Raw-value check and the verdict floor (Story 5).
8. Refresh command and generated files (Story 7).
9. Brand import: input safety and output first; the layout adapter after a real export has been inspected (Story 6).
10. Docs, references and the changes fragment (FR-038, FR-039).

## Risks

- **Upgrade breaks existing frontend installations.** After resync, doctor fails and UI tickets stop with 24 until the operator scaffolds and fills the foundation. Mitigation: the changes fragment and `references/resync.md` say to scaffold or opt out (`design.frontend: false` with a reason) before the resync. Doctor names the command.
- **Fresh scaffold is invalid by design** (TODOs), so a repository is blocked for UI work until a person fills it. This is the maintainer's decision of 24.11.2026. The message lists what is left.
- **Raw-value false positives** (for example hairline `1px`, or animation lengths). Mitigation: exact exceptions with reasons, and an allow list printed in the evidence. A false positive lowers to REQUEST_CHANGES, never to BLOCK.
- **SCSS-heavy adopters.** SCSS is measured lexically; `.sass` and `.styl` are not measured and lower APPROVE when changed. This is stated in the fragment as a limit.
- **Brand layout unknown.** Story 6 ships its safety layer and refuses imports until the layout is recorded.

## Complexity Tracking

No constitution gate is violated, so nothing needs justifying here.
