# Specification Quality Checklist: Design foundation required in repositories with a frontend

**Purpose**: Validate specification completeness and quality before proceeding to planning
**Created**: 2026-11-28
**Feature**: [spec.md](../spec.md)

## Content Quality

- [x] No implementation details (languages, frameworks, APIs)
- [x] Focused on user value and business needs
- [x] Written for non-technical stakeholders
- [x] All mandatory sections completed

## Requirement Completeness

- [x] No [NEEDS CLARIFICATION] markers remain
- [x] Requirements are testable and unambiguous
- [x] Success criteria are measurable
- [x] Success criteria are technology-agnostic (no implementation details)
- [x] All acceptance scenarios are defined
- [x] Edge cases are identified
- [x] Scope is clearly bounded
- [x] Dependencies and assumptions identified

## Feature Readiness

- [x] All functional requirements have clear acceptance criteria
- [x] User scenarios cover primary flows
- [x] Feature meets measurable outcomes defined in Success Criteria
- [x] No implementation details leak into specification

## Notes

- Bureau is a developer tool, so its users are operators and stage agents. Names of existing Bureau parts (doctor, `bureau-init`, the Design and review stages, exit 24, `needs-human`, the review sandbox, `.bureau.json` keys) are the product's own vocabulary, not implementation choices; the spec names them so requirements stay testable against what exists. Languages, parsers and file layouts of the new tooling are left to the plan.
- Frontend detection names example frameworks only as the list the plan must fix; detection by manifest plus config override is a product decision taken here (see Assumptions), not a technology choice.
- No clarification markers were used. Decisions taken without asking, each recorded under Assumptions for review: build in Bureau's own runtime instead of adopting habitat; manifest-plus-flag detection; exit 24 for UI tickets without a foundation; brand import from a local export; provenance and TODO-confirm per rule; flows optional.
- Open items for plan and QA are listed under "Unknowns for planning and QA" (artifact export format, first set of parsed style syntaxes, UX result schema extension, template-versus-installation drift comparison).
- Governance section checked with the shared validator (`governance_error` in `templates/scripts/bureau-spec.py`): no error.
