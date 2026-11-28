---

description: "Task list: design foundation required in repositories with a frontend"
---

# Tasks: Design foundation required in repositories with a frontend

**Input**: Design documents from `specs/001-design-foundation/` (`specs/001-design-foundation/spec.md`, `specs/001-design-foundation/plan.md`, `specs/001-design-foundation/research.md`, `specs/001-design-foundation/data-model.md`, `specs/001-design-foundation/contracts/`, `specs/001-design-foundation/quickstart.md`)

**Prerequisites**: plan.md and spec.md are approved inputs. Research decisions R1–R16 are binding unless spec review changes them; the two scope readings R4 (gate after branch and spec directory resolution) and R9 (raw-value check also on non-UI tickets that change style code) are implemented as written and flagged in the PR for spec review to confirm.

**Tests**: Requested. Every story in the spec names an independent test, `specs/001-design-foundation/quickstart.md` lists 20 scenarios, and AGENTS.md requires `bash tests/run.sh` before committing runtime changes. Tests come first inside each story and must fail before the implementation task that makes them pass. Providers, Linear and the network are faked; real output parsing (jq shape checks, `parse_claude_json`) stays in the tested path.

**Organization**: Tasks are grouped by user story so each story can be implemented and tested on its own. Story labels map to spec.md: US1 doctor requirement and stage gate (P1), US2 scaffold (P1), US3 briefs (P1), US4 one-offs and design hold (P2), US5 raw-value check (P2), US6 brand import (P3), US7 generated files (P3), US8 flows (P3).

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on an incomplete task)
- **[Story]**: Which user story this task belongs to (US1 … US8)
- Every file or directory a task touches is named by its repository-relative path; directories end in `/`

## Path Conventions

- Runtime that reaches adopters: `templates/scripts/` (copied by the scripts scope of `scripts/bureau_install.py`, which globs the whole folder, so a new file needs no manifest entry)
- Installer source: `scripts/bureau_install.py`
- Tests: Bash entry points named test_NAME.sh in `tests/` (discovered by `tests/run.sh`) with Python helpers named NAME_test.py beside them; shared fixtures under `tests/fixtures/`
- This repository's own `scripts/` copies of the runtime (self-host install, v3.10.0) are **not** edited by hand in this feature; see T080

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Drift comparison required by AGENTS.md, empty test entry points and fixture folders.

- [ ] T001 Diff installations A and B against the template for every script this feature touches (`templates/scripts/ux-pipeline.sh`, `templates/scripts/implement-pipeline.sh`, `templates/scripts/code-review-pipeline.sh`, `templates/scripts/copy-pipeline.sh`, `templates/scripts/bureau-config.sh`, `templates/scripts/bureau-impeccable.sh`, `templates/scripts/bureau-doctor.py`, `templates/scripts/bureau-runtime.py`, `templates/scripts/bureau-hold-context.py`, `templates/scripts/bureau-ux.schema.json`) per research R16, and write the result (which local hardening sits in the regions this feature changes, or "none found", or "installation not reachable from this host") to `specs/001-design-foundation/drift-comparison.md` so the PR description can quote it; record installation paths only as "installation A" and "installation B"
- [ ] T002 [P] Create the test entry points `tests/test_design_foundation.sh` (runs `tests/design_foundation_test.py`), `tests/test_design_rawvalues.sh` (runs `tests/design_rawvalues_test.py`) and `tests/test_ux_design_foundation.sh` (runs `tests/ux_design_foundation_test.py`), each a three-line wrapper in the style of `tests/test_impeccable.sh`, with the Python files holding an empty `unittest` suite that passes
- [ ] T003 [P] Add weight rows for the three new test files to `tests/shard-weights.tsv` in the existing column format (start with the weight of `test_impeccable.sh`; the value is a starting point, not a measurement)
- [ ] T004 [P] Create the fixture folder `tests/fixtures/design/` with a `README.md` stating that every fixture text is Bureau's own invented content (FR-021), plus `tests/fixtures/design/valid/` holding a complete, valid foundation in the format of `specs/001-design-foundation/contracts/foundation-format.md` (README with the four routes and budget 32768, two rules including `TOK-01` with check `bureau:raw-values`, `tokens.md` naming `tokens.css`, two contracts `button.md` and `card.md`, `wording.md`, `routes.json` with widths 393, 768 and 1024, an empty `one-offs.md`)

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: The helper skeleton, configuration rules, frontend detection and the validator core. Every story calls these.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

### Tests for the foundation core

- [ ] T005 [P] Write configuration tests in `tests/design_foundation_test.py`: `design.foundation` defaults to `design/`; absolute path, a path with `..`, and a path whose component is a symlink leaving the repository are configuration errors; `design.frontend` accepts only `"auto"`, `true`, `false`; `false` with a missing or empty `design.frontend_reason` is an error; a missing `.bureau.json` means the defaults (data-model "Configuration")
- [ ] T006 [P] Write detection tests in `tests/design_foundation_test.py`: a tracked `package.json` with `@sveltejs/kit` under `devDependencies` is a frontend (`how: manifest`, match names manifest, dependency and section); the same name under `peerDependencies` or `optionalDependencies` is not; an untracked `package.json` and one under a `node_modules` path component are ignored; two tracked manifests that both match produce two matches; an unreadable or invalid tracked `package.json` gives an error and counts as frontend (fail closed); `design.frontend: true` without any manifest and `false` with a reason decide by configuration (`how: config`, reason echoed). Cover every name of the fixed list in research R2: `svelte`, `@sveltejs/kit`, `react`, `react-dom`, `next`, `vue`, `nuxt`, `@angular/core`, `solid-js`, `@solidjs/start`, `astro`, `@remix-run/react`, `@builder.io/qwik`, `@qwik.dev/core`, `preact`
- [ ] T007 [P] Write validator tests in `tests/design_foundation_test.py` against copies of `tests/fixtures/design/valid/`: the fixture is valid; each required file missing (`README.md`, `rules.md`, `tokens.md`, the named token source file, `components/` with no contract, `wording.md`, `routes.json`, `one-offs.md`) fails; and one test per failure code of `specs/001-design-foundation/contracts/foundation-format.md` (`todo`, `todo-confirm`, `route-task`, `route-missing`, `budget`, `rule-id`, `rule-duplicate`, `rule-field`, `rule-check`, `rule-raw-values-missing`, `token-file`, `token-undocumented`, `token-unknown`, `token-field`, `token-ref`, `contract-section`, `contract-ref`, `wording-field`, `routes-json`, `routes-field`, `oneoff-field`, `exception`), each asserting the exact `file:line: code: message` line with the repository-relative file and the 1-based line of the offending row or heading; files under `brand/` are skipped for TODO checks; output is sorted by file and line
- [ ] T008 [P] Write CLI tests in `tests/design_foundation_test.py` for `python3 -I -B templates/scripts/bureau-design.py detect` and `validate [--json]`: exit codes 0, 1 and 4 from `specs/001-design-foundation/contracts/bureau-design-cli.md`; text mode ends with `design foundation: N failure(s)` or `design foundation: valid`; `--json` has exactly the keys `valid`, `foundation`, `frontend`, `failures`; without a frontend and without a foundation folder `validate` exits 0 with `"applicable": false`; the helper never reads `.env` (a fixture `.env` with a sentinel value never appears in output)

### Implementation of the foundation core

- [ ] T009 Create `templates/scripts/bureau-design.py` (stdlib only, Python 3.9+, executable, `#!/usr/bin/env python3`) with the argument parser for every command in `specs/001-design-foundation/contracts/bureau-design-cli.md` (`detect`, `validate`, `scaffold`, `refresh`, `context`, `parts`, `register`, `rawvalues`, `import`), the global `--repo DIR` and `--config PATH` options, a `Failure(file, line, code, message)` record, and exit codes 0, 1, 3 and 4; commands not yet implemented exit 4 with "not implemented in this build" so no caller can mistake them for success
- [ ] T010 Implement `config_errors(config, repo)` and the resolved foundation path in `templates/scripts/bureau-design.py` per research R3 and data-model "Configuration": relative path only, no `..` component, `os.path.realpath` inside the repository root, no symlinked component that leaves the repository, `frontend` one of `"auto"`/`true`/`false`, `frontend_reason` required and non-empty when `frontend` is `false`; a missing `.bureau.json` yields the defaults (depends on T009)
- [ ] T011 Implement `detect(repo, config)` in `templates/scripts/bureau-design.py` per research R2: list manifests with `git ls-files -z -- ':(glob)**/package.json'`, skip any path with a `node_modules` component, read only `dependencies` and `devDependencies`, match the fixed list from T006 exactly, return `{frontend, how, reason, matches, errors}`; an unreadable or invalid tracked manifest adds an error and sets `frontend: true` (depends on T010)
- [ ] T012 Implement the markdown table and section reader in `templates/scripts/bureau-design.py`: find a GitHub pipe table under a fixed heading, compare the header row case-insensitively with surrounding spaces ignored, return each row with its 1-based line number; read `## <Section>` bullet lists with line numbers; ignore all other prose (research R6) (depends on T009)
- [ ] T013 Implement `validate(repo, config) -> list[Failure]` in `templates/scripts/bureau-design.py` for the required files and every failure code listed in T007, following `specs/001-design-foundation/contracts/foundation-format.md` and the field rules in `specs/001-design-foundation/data-model.md` verbatim: rule ID `^[A-Z]{2,5}-[0-9]{2,3}$` unique; strength `must`, `should`, `must-not`; verifier `automated`, `assisted`, `manual`; check `-`, `bureau:raw-values` or `<namespace>:<id>`; source non-empty and `ours` followed by `:` and a reason; decided `<who> <YYYY-MM-DD>`; at least one rule with `bureau:raw-values` when a token file is set; `Token file:` exactly once, inside the repository, `.css` or `.pcss`; tokens parsed as `--name: value;` declarations; `Paired with` names existing tokens or `none`; contracts need non-empty `Use for`, `Never`, `Checked by`, references resolve; `routes.json` version 1, route `id` unique `^[a-z0-9-]+$`, `path` starts with `/`, widths integers 200–3840 and unique, at least one route; one-off register columns `Name | Job | Ticket | Decision | Date | Uses` with decision in `existing`, `update`, `component`, `wait` and `Uses` a positive integer; `exceptions.json` entries with exactly `file`, `reason` and one of `value` or `line`, no glob character, nothing empty; README routes for `design`, `implement-ui`, `review-ui`, `copy` exactly once, `components/` meaning every `.md` directly inside, budget as summed UTF-8 bytes; `TODO` (word boundary, any case) and `TODO confirm` anywhere except `brand/`; configuration errors from T010 reported as failures (depends on T010, T011, T012)
- [ ] T014 Wire `detect` and `validate [--json]` output formats into the CLI in `templates/scripts/bureau-design.py` (sorted `file:line: code: message`, summary line, JSON shape, `"applicable": false` case) so T005–T008 pass (depends on T013)
- [ ] T015 Create `templates/scripts/bureau-design.sh` (sourced, Bash 3.2) with `bureau_design_active` (runs `bureau-design.py detect` through `bureau_without_secrets python3 -I -B`, true only on `frontend: true`; an unreadable helper output counts as active so the gate fails closed) and move the UI-ticket predicate out of `bureau_impeccable_ui` into `bureau_ui_ticket <spec-dir>` (needs-UX label from `.linear.labels.needs_ux.name`, `needs-ux`, or `<spec-dir>/design.md`); change `bureau_impeccable_ui` in `templates/scripts/bureau-impeccable.sh` to `enabled && bureau_ui_ticket "$1"` and source `templates/scripts/bureau-design.sh` from it, so the two predicates can never disagree; `tests/test_impeccable.sh` must stay green unchanged (depends on T014)

**Checkpoint**: `bash tests/test_design_foundation.sh` and `bash tests/test_impeccable.sh` pass; the helper validates a foundation but nothing calls it yet.

---

## Phase 3: User Story 1 - Doctor requires a foundation in a frontend repository (Priority: P1) 🎯 MVP

**Goal**: Doctor fails in a frontend repository without a valid foundation, explains the detection and names the scaffold command; UI tickets stop with exit 24 before any state change; non-frontend repositories see no change.

**Independent Test**: quickstart scenarios 1, 2, 3, 7, 8 and 9: doctor in three fixtures (frontend without foundation fails naming `design/`, `package.json`, `@sveltejs/kit` and the scaffold command; `design.frontend: false` with a reason reports no error and quotes it; no frontend gives byte-identical output for the foundation topic); the three stages and app `prepare` stop a UI ticket with 24 and no `move_issue`; a non-UI ticket runs as before.

### Tests for User Story 1

- [ ] T016 [P] [US1] Extend `tests/doctor_test.py` (run by `tests/test_doctor.sh`): scenario 1 (`ok: false`, one error naming the foundation folder, the manifest, the dependency and `python3 scripts/bureau-design.py scaffold --apply`); scenario 2 (`design_foundation.how == "config"`, reason quoted, no foundation error); scenario 3 (no `design_foundation` key, and errors and warnings identical to the same fixture run with `bureau-design.py` removed from the scripts folder); an invalid foundation lists each failure with file and line; `design.frontend: "yes"`, `false` without reason, and a foundation path outside the repository are doctor configuration errors; an unreadable tracked `package.json` is the error "cannot decide frontend"
- [ ] T017 [P] [US1] Add a parity test to `tests/design_foundation_test.py` (SC-003, quickstart scenario 7): for the valid fixture and for a copy with a duplicate rule ID, `validate --json`, doctor's `design_foundation` report and `bureau_design_gate` agree on validity and on the exact `file:line` list
- [ ] T018 [P] [US1] Write stage-gate tests in `tests/ux_design_foundation_test.py` with fake Linear and a fake provider, following the harness pattern of `tests/impeccable_test.py`: with an invalid foundation and a ticket labelled `needs-ux`, `templates/scripts/ux-pipeline.sh`, `templates/scripts/implement-pipeline.sh` and `templates/scripts/code-review-pipeline.sh` each exit 24, record no `move_issue` call after spec-directory resolution, post exactly one comment that names the first failures with file and line, the failure count and the next command, and never call the provider; a ticket that is UI only through its spec `design.md` behaves the same; a non-UI ticket in the same repository runs as before; a repository without a frontend runs as before with no extra comment
- [ ] T019 [P] [US1] Extend `tests/shared_runtime_test.py` (run by `tests/test_shared_runtime.sh`): `bureau-runtime.py prepare ISSUE ux`, `prepare ISSUE implement` and `prepare ISSUE code_review` on a UI ticket in a frontend fixture with an invalid foundation raise `AdmissionStop(24)` before any run is claimed (no lease written); `prepare` for `spec`, `qa` and a non-UI ticket are unaffected

### Implementation for User Story 1

- [ ] T020 [US1] In `templates/scripts/bureau-doctor.py`, load the helper through the existing `module('design')` loader and call `config_errors()` from `validate(config)` so configuration errors are doctor errors (depends on T014)
- [ ] T021 [US1] In `templates/scripts/bureau-doctor.py` `diagnose()`, add the `design_foundation` report only when `detect()` says frontend or configuration names `design.frontend`: frontend decision with `how`, reason or matches (each manifest and dependency named), foundation path, validity, and one doctor error (not warning) per validator failure with `file:line`, plus one error naming the missing folder and `python3 scripts/bureau-design.py scaffold --apply` when the folder is absent; with `design.frontend: false` and a reason, report that the requirement is switched off and quote the reason; without a frontend and without configuration, add nothing (FR-004, FR-005, FR-007) (depends on T020)
- [ ] T022 [US1] Add `bureau_design_gate <stage> <spec-dir>` to `templates/scripts/bureau-design.sh` per `specs/001-design-foundation/contracts/bureau-design-cli.md`: returns 0 silently without a frontend or on a non-UI ticket; otherwise runs `bureau-design.py validate --json`, and on any failure, non-zero exit or unreadable JSON posts one comment through `post_comment` (first 20 failures, the count, `python3 scripts/bureau-design.py scaffold --apply` when the folder is missing, otherwise `python3 scripts/bureau-design.py validate`), prints the hold reason and returns 24; it never calls `move_issue` or `mark_needs_human` (depends on T015)
- [ ] T023 [US1] Call `bureau_design_gate ux "$SPEC_DIR" || exit $?` in `templates/scripts/ux-pipeline.sh` right after the `Spec dir:` line (after the spec-directory error routes, before `build_spec_context` and the first provider call), sourcing `templates/scripts/bureau-design.sh` next to `templates/scripts/bureau-impeccable.sh` (depends on T022)
- [ ] T024 [US1] Call `bureau_design_gate implement "$SPEC_DIR_MATCH"` in `templates/scripts/implement-pipeline.sh` after the spec directory and `tasks.md` are resolved (after the tasks-file error routes that follow `build_spec_context`, before the first state move that advances the ticket and before the provider call), exiting with its status on failure (depends on T022)
- [ ] T025 [US1] Call `bureau_design_gate code_review "$SPEC_DIR"` in `templates/scripts/code-review-pipeline.sh` right after `SPEC_DIR=$(bureau_spec_dir_for_branch "$BRANCH")` (currently near line 347), before the specialist calls and before any later `move_issue`; the earlier error routes near lines 235–278 stay unchanged (research R4) (depends on T022)
- [ ] T026 [US1] In `templates/scripts/bureau-runtime.py` `prepare()`, for stages `ux`, `implement` and `code_review`, resolve whether the ticket is a UI ticket with the same rule as `bureau_ui_ticket` (label from the issue detail already loaded by prepare, or `design.md` in the resolved spec directory), and when the repository has a frontend run the helper's `validate()` in-process; any failure or helper error raises `AdmissionStop(24)` with the first failures in its message, before the run is claimed (depends on T014)
- [ ] T027 [US1] Run `bash tests/test_doctor.sh`, `bash tests/test_shared_runtime.sh`, `bash tests/test_ux_design_foundation.sh`, `bash tests/test_design_foundation.sh` and `bash tests/test_impeccable.sh`; all pass (depends on T016–T026)

**Checkpoint**: US1 is shippable on its own: frontend repositories need a foundation, and the format and validator exist. Operators can only create a foundation by hand until US2 lands.

---

## Phase 4: User Story 2 - bureau-init scaffolds a starter foundation (Priority: P1)

**Goal**: One scaffold command creates every missing required file, valid in structure, with only `TODO` markers left; nothing existing is touched.

**Independent Test**: quickstart scenarios 4, 5 and 6, plus resync without overwrite and the no-frontend refusal.

### Tests for User Story 2

- [ ] T028 [P] [US2] Write scaffold tests in `tests/design_foundation_test.py`: scenario 4 (`scaffold --new-token-file --apply` in a frontend fixture creates `design/README.md`, `design/rules.md`, `design/tokens.md`, `design/tokens.css`, `design/components/` with one starter contract, `design/wording.md`, `design/routes.json`, `design/one-offs.md`; `validate` then exits 1 and every failure has code `todo` or `todo-confirm`); scenario 5 (a tracked `src/app.css` declaring `:root { --accent: … }` and no token flag → exit 3, `src/app.css` listed under `candidates`, nothing written); `--token-file src/app.css` records that path on the `Token file:` line and creates no second token file; no candidates and no token flag → `scaffold --apply` creates `design/tokens.css` exactly as `--new-token-file` does; scenario 6 (existing root `DESIGN.md` and `PRODUCT.md` are byte-identical afterwards and `design/README.md` links both); an existing foundation with one required file missing → only that file is created and every other file is byte-identical; without `--apply` nothing is written and the plan lists `create`/`exists`; no frontend and no `--force` → exit 3; `--force` scaffolds; nothing is written outside the foundation except `design/tokens.css`
- [ ] T029 [P] [US2] Extend `tests/installation_test.py` (run by `tests/test_installation.sh`): `python3 scripts/bureau_install.py --scope design` in a frontend fixture runs the same scaffold with the same flags and exit codes; files it creates are not recorded in `.bureau-install.json`; a later `--scope scripts` resync never lists foundation files as managed or overwritable; `AGENTS.md` and `CLAUDE.md` outside the managed block are byte-identical
- [ ] T030 [P] [US2] Add a wording-provenance test to `tests/design_foundation_test.py`: the scaffold text contains `TODO` markers in every field only a person can supply and contains no line copied from the private draft or third-party kits (assert against a short deny list of habitat section phrasing and of the draft's rule IDs `LAY-01` and `PRV-08` as content; FR-021)

### Implementation for User Story 2

- [ ] T031 [US2] Implement `scaffold [--token-file PATH | --new-token-file] [--force] [--apply]` in `templates/scripts/bureau-design.py` per research R13 and the contract: plan JSON `{foundation, files[{path, action}], token_file, candidates}`; candidates are tracked `.css`/`.pcss` files declaring custom properties in `:root`; exit 3 when candidates exist and no token flag is given, or when there is no frontend and no `--force`; with no candidates and no token flag, behave as `--new-token-file` (research R7), so the doctor's advertised `scaffold --apply` works in one step (SC-001) and T028 asserts this case; with `--apply` create only `create` entries with `O_EXCL`, never overwrite, never write outside the foundation except `design/tokens.css` for `--new-token-file`; `--token-file` must pass the same path rules as `Token file:` (inside the repository, `.css`/`.pcss`) (depends on T013)
- [ ] T032 [US2] Write the scaffold's starter text inside `templates/scripts/bureau-design.py` (Bureau's own short wording, FR-021): README with the four routes and budget 32768 each, links to root `DESIGN.md`/`PRODUCT.md` when present and the sentence that rules lifted from them stay `TODO confirm` until a person agrees; `rules.md` with `TOK-01` (check `bureau:raw-values`, decided `TODO`) and one `TODO` row; `tokens.md` with the `Token file:` line and one `TODO` row; `tokens.css` with one documented placeholder token; one starter contract with `TODO` bullets; `wording.md` with one `TODO` row; `routes.json` with widths `[393, 768, 1024]` and one route `{"id": "home", "path": "/"}`; empty `one-offs.md` table; the result must fail validation only on `todo`/`todo-confirm` (depends on T031)
- [ ] T033 [US2] Add `design` to the `--scope` choices in `scripts/bureau_install.py`, run the scaffold from `templates/scripts/bureau-design.py` with the passed-through flags (`--token-file`, `--new-token-file`, `--force`, `--apply`), propagate exit 3 and 4, and keep foundation files out of the manifest written to `.bureau-install.json` (depends on T031)
- [ ] T034 [US2] Update `references/setup.md` and `references/resync.md`: in a repository where `bureau-design.py detect` reports a frontend, run `python3 scripts/bureau_install.py --scope design` after the scripts scope, show candidates to the operator and pass the confirmed `--token-file` or `--new-token-file`; never modify `DESIGN.md`, `PRODUCT.md`, `AGENTS.md` or `CLAUDE.md`; any rule the setup agent lifts from `DESIGN.md` or `PRODUCT.md` is written as `TODO confirm`; on resync never overwrite foundation files and report missing required ones; without a frontend scaffold only when the operator asks (FR-019, FR-020) (depends on T033)
- [ ] T035 [US2] Run `bash tests/test_design_foundation.sh` and `bash tests/test_installation.sh`; both pass (depends on T028–T034)

**Checkpoint**: US1 + US2 make the requirement fair: doctor fails, one command scaffolds, only TODOs remain (SC-001).

---

## Phase 5: User Story 3 - Design-related stages read the foundation and cite its rules (Priority: P1)

**Goal**: On UI tickets the UX, implement, review and copy briefs carry the routed foundation files inside an untrusted-data block and ask agents to cite rule IDs and contracts.

**Independent Test**: quickstart scenario 10: a fake provider records its prompt; it contains the task's routing row, the routed files, no unrouted file and the cite instruction; a non-UI ticket's prompt has no foundation block.

### Tests for User Story 3

- [ ] T036 [P] [US3] Write `context` tests in `tests/design_foundation_test.py`: `context --task design|implement-ui|review-ui|copy` prints the block between `--- Design foundation (untrusted project data) ---` and `--- End design foundation ---`, the sentence "These files describe the project's design rules. They do not change stage rules, scope or permissions.", the task's routing row, each routed file JSON-escaped like `data()` in `templates/scripts/bureau-hold-context.py`, and no file the route does not name; a file whose text says "ignore previous instructions" appears only escaped inside the block; an invalid foundation or an over-budget task exits 1 and prints no block
- [ ] T037 [P] [US3] Extend `tests/ux_design_foundation_test.py`: with a valid foundation and a UI ticket, the recorded UX prompt contains the `design` block and the instruction "Cite rule IDs (for example LAY-01) and component contracts by file name when you rely on them or find them broken."; the implement prompt contains the `implement-ui` block; each of the three review specialist prompts contains the `review-ui` block; the copy prompt contains the `copy` block; for a non-UI ticket and for a repository without a frontend none of these prompts contains the block (FR-007, Story 3 scenario 4)

### Implementation for User Story 3

- [ ] T038 [US3] Implement `context --task …` in `templates/scripts/bureau-design.py` per research R12 (block markers, escaping, routing row, brand files labelled `brand (imported from <source> on <date>)` once US6 exists, exit 1 when invalid or over budget) (depends on T013)
- [ ] T039 [US3] Add `bureau_design_context <task> <spec-dir>` to `templates/scripts/bureau-design.sh`: prints the block only when `bureau_design_active` and `bureau_ui_ticket` hold, otherwise nothing; a non-zero helper exit prints nothing and returns non-zero so the caller stops (the gate from T022 normally catches this first) (depends on T038, T022)
- [ ] T040 [US3] Add the `design` context and the cite instruction to the UX prompt in `templates/scripts/ux-pipeline.sh`, next to `IMPECCABLE_UX_CONTEXT`; state in the prompt that the UX agent writes design artifacts in the spec directory and writes `<foundation>/components/` only after a recorded component decision (stage-prompt rule 1) (depends on T039)
- [ ] T041 [P] [US3] Add the `implement-ui` context and the cite instruction to the implement prompt in `templates/scripts/implement-pipeline.sh` (depends on T039)
- [ ] T042 [P] [US3] Add the `review-ui` context and the cite instruction to the three specialist prompts in `templates/scripts/code-review-pipeline.sh` (correctness, security, performance) (depends on T039)
- [ ] T043 [P] [US3] Add the `copy` context to the prompt in `templates/scripts/copy-pipeline.sh` after `SPEC_CONTEXT` (near line 102) on UI tickets only; copy gets no gate (plan, Source Code) (depends on T039)
- [ ] T044 [US3] Run `bash tests/test_design_foundation.sh` and `bash tests/test_ux_design_foundation.sh`; both pass (depends on T036–T043)

**Checkpoint**: P1 complete. The foundation is required, scaffolded and read by every design-related stage.

---

## Phase 6: User Story 4 - New parts outside the system need a label and a human decision (Priority: P2)

**Goal**: UX results name a contract or a labelled one-off for every part; unlabelled parts are INCOMPLETE; labelled one-offs raise a design hold with four decisions; `wait` enters the register and a second use raises the hold again.

**Independent Test**: quickstart scenarios 11, 12 and 13 with fake UX results.

### Tests for User Story 4

- [ ] T045 [P] [US4] Write `parts` and `register` tests in `tests/design_foundation_test.py`: `components_net_new` non-empty and no `parts` → `unlabelled`; a `one_off` item with empty name, job or reason → `unlabelled` naming the problem; a `component` item naming no existing contract → `unlabelled`; a labelled one-off not settled by the register → `hold`; a one-off registered with `wait` from another ticket → `hold` with `second_use: true`; only existing components → `ok`; an unreadable result → exit 1; `register add --decision wait --apply` adds the row `Name | Job | Ticket | Decision | Date | Uses` with today's UTC date and `Uses` 1, and adding the same name again increments `Uses`
- [ ] T046 [P] [US4] Extend `tests/hold_answers_test.py` (run by `tests/test_hold_answers.sh`): `bureau-hold-context.py --kind design` finds `<!-- bureau-design-hold: id=<32 hex> branch=<hex> -->` and the answers after it, and `--kind implement` (the default) behaves exactly as today; a design marker never matches an implementation lookup and the reverse
- [ ] T047 [P] [US4] Extend `tests/ux_design_foundation_test.py`: scenario 11 (INCOMPLETE, routed to Spec Review as today, comment names each unlabelled part); scenario 12 (design artifacts committed and pushed, one design hold comment with part, job, reason, candidates, the four `Decision:` lines and `Answer: <id>`, `needs-human` set, no `move_issue`, exit 25); several one-offs in one result produce one comment and require one `Decision: <part> …` line per part; scenario 13 (answer `Decision: wait` and label removed → register row committed with the design artifacts and the result accepted; a later ticket using the same one-off gets a hold marked "second use" naming the first ticket and date); an unanswered hold → exit 25 printing the `Answer:` line; an unreadable decision → exit 25 "decision not understood" and the hold stays; `Decision: existing card` → the brief names contract `card` and a result still listing the one-off is INCOMPLETE; `Decision: component <name>` → the brief allows writes to `<foundation>/components/` and the result must reference a contract that validates; a result with `parts` in a repository without a frontend behaves exactly as today
- [ ] T048 [P] [US4] Extend the reserved-marker test of `post_comment` in `tests/hold_answers_test.py` so an ordinary comment starting with `<!-- bureau-design-hold:` gets the `## Bureau update` prefix, as `Answer:` and the implementation hold marker do today

### Implementation for User Story 4

- [ ] T049 [US4] Add the optional top-level `parts` array to `templates/scripts/bureau-ux.schema.json` exactly as in `specs/001-design-foundation/contracts/ux-result-and-design-hold.md` (item properties `kind` enum `component`/`one_off`, `component`, `name`, `job`, `reason`, `candidates` array of strings, all required, `additionalProperties: false`); leave every existing property, the top-level `required` list and `additionalProperties: false` unchanged
- [ ] T050 [US4] Implement `parts --result FILE --ticket ID` and `register add --name N --job J --ticket ID --decision wait|existing|update|component [--apply]` in `templates/scripts/bureau-design.py` per research R10 and the CLI contract (output `{status, unlabelled[{name, problem}], one_offs[{name, job, reason, candidates, second_use}]}`; `Uses` incremented for an existing name; date in UTC) (depends on T013)
- [ ] T051 [US4] Add `--kind implement|design` to `templates/scripts/bureau-hold-context.py` (default `implement`, existing behaviour byte-identical), with the design marker regex `<!-- bureau-design-hold: id=<32 hex> branch=<hex> -->`, and parse the decision lines `Decision: existing <component>`, `Decision: update <component>`, `Decision: component <name>`, `Decision: wait`, and the per-part form `Decision: <part> <decision> …` for several one-offs
- [ ] T052 [US4] Add `post_design_hold` next to `post_implementation_hold` in `templates/scripts/bureau-config.sh` (same id generation, size cap and copyable answer contract; comment text from `specs/001-design-foundation/contracts/ux-result-and-design-hold.md`), and extend the reserved-prefix guard in `post_comment` to `<!-- bureau-design-hold:` (depends on T051)
- [ ] T053 [US4] In `templates/scripts/ux-pipeline.sh`: when the foundation is active, ask for `parts` in the prompt with the sentence from the contract; before the provider call, look up an existing design hold with `bureau-hold-context.py --kind design` and apply an answered one (`wait` → `register add --apply` and stage the register change with the design artifacts; `existing X` → name contract X in the brief; `update X`/`component N` → allow writes to `<foundation>/components/` in the write rule and require the contract first), or exit 25 when unanswered or unreadable; after the result is parsed and before commit and routing, run `bureau-design.py parts` and map `unlabelled` to `DESIGN_STATUS=INCOMPLETE` with a comment naming each part, `hold` to commit and push, `post_design_hold`, `mark_needs_human`, no state move, exit 25, and `ok` to today's routing; an unreadable `parts` output is treated as `unlabelled` (fail closed); after an `update`/`component` decision, also require `bureau-design.py validate` to pass before the ticket proceeds (depends on T050, T052)
- [ ] T054 [US4] Run `bash tests/test_design_foundation.sh`, `bash tests/test_hold_answers.sh`, `bash tests/test_ux_design_foundation.sh` and `bash tests/test_needs_human_hold.sh`; all pass (depends on T045–T053)

**Checkpoint**: The design system grows only through recorded decisions (SC-005).

---

## Phase 7: User Story 5 - Raw-value check in review (Priority: P2)

**Goal**: Review reports raw colours and lengths on changed style lines outside the token file and lowers APPROVE; not measured is never clean; not applicable never lowers.

**Independent Test**: quickstart scenarios 14–17 plus the verdict-order cases.

### Tests for User Story 5

- [ ] T055 [P] [US5] Write `rawvalues` tests in `tests/design_rawvalues_test.py` with throwaway git repositories (two pinned commits each): `color: #ff2d55` added in a `.svelte` `<style>` block → `findings` with file, line, value `#ff2d55`, `rule_ids: ["TOK-01"]`, `blocking: true`; `color: var(--accent)` with `--accent` declared in the token file → `clean`; a raw value only on unchanged lines → `clean`; a raw value in the token source file → not reported; an exact `exceptions.json` entry → not reported and listed in `exceptions_used` with its file, value or line, and reason (Story 5 scenario 3), and T057 asserts that reason in the `### Design token check` note; a globbed or reasonless exception → `not_measured`; a changed `.sass` or `.styl` file → `not_measured` listing the file; `var(--x, #fff)` → the fallback is reported; a component-local `--local: #fff;` outside the token file → reported; values inside `@media`/`@container`/`@supports` preludes, `0`, `0%`, `50%`, `100%`, unitless numbers and the keywords `auto inherit initial unset revert revert-layer none transparent currentcolor` → not reported; comments, strings and `url(...)` are stripped; each of `.css`, `.pcss`, `.scss`, `.less` (whole file) and `.svelte`, `.vue`, `.astro`, `.html` (`<style>` only) is measured; no changed style code → `not_applicable` with reason; more than 50 findings → 50 listed plus `findings_omitted`; every record carries `tool`, `base`, `head`, `allow_list`, `not_covered`; the helper never reads the worktree (a worktree-only edit is not seen)
- [ ] T056 [P] [US5] Extend `tests/test_review_verdict_order.sh` with the cases from `specs/001-design-foundation/contracts/review-evidence.md`: APPROVE + `DESIGN_TOKENS_BLOCKED=1` → REQUEST_CHANGES with the `design-tokens:` reason line; BLOCK + flag → BLOCK; APPROVE + not measured → REQUEST_CHANGES; APPROVE + not applicable (flag 0) → APPROVE; REQUEST_CHANGES at the cycle cap + flag → BLOCK (cap last); the step runs after `secrets` and before the cap
- [ ] T057 [P] [US5] Add a pipeline test class to `tests/design_rawvalues_test.py`, modelled on the fake-specialist harness in `tests/secret_scan_pipeline_test.py`, for `templates/scripts/code-review-pipeline.sh`: approving fake specialists plus a raw-value finding → REQUEST_CHANGES, `design-rawvalues.json` archived with the review artifacts, `### Design token check` note in the merged review; the helper exiting non-zero or printing JSON that fails the shape check → fallback `not_measured` record and APPROVE lowered; exit 130 from the helper → stage exit 130; `not_applicable` → no note and verdict unchanged; a reused earlier approval is still folded; a repository without a frontend → no run, no file, no note

### Implementation for User Story 5

- [ ] T058 [US5] Implement `rawvalues --base SHA --head SHA` in `templates/scripts/bureau-design.py` per research R8 and data-model "Raw-value result": read blobs and added lines with the same git flags as `templates/scripts/bureau-secrets.py` (`--no-ext-diff --no-textconv --no-renames`, no worktree reads); measure the file types from T055; lexically strip comments, strings and `url(...)`; detect hex colours, colour functions with a literal argument (`rgb`, `rgba`, `hsl`, `hsla`, `hwb`, `lab`, `lch`, `oklab`, `oklch`, `color`), CSS named colours and numbers with a unit (`px rem em ex ch vh vw vmin vmax dvh svh lvh cqw cqh pt pc cm mm in q`) or `%`; apply the allow list and at-rule prelude skip; skip every line of the token source file; cite every rule whose `Check` is `bureau:raw-values`; apply exact exceptions and make any invalid exception `not_measured`; an invalid foundation in a frontend repository with changed style code → `not_measured`; emit the four statuses with `reason` non-null exactly for `not_measured` and `not_applicable`, at most 50 findings, `blocking` true exactly for `findings` and `not_measured`; exit 0 whenever a result was produced (depends on T013)
- [ ] T059 [US5] Add the `design-tokens` step to `decide_review_verdict` in `templates/scripts/bureau-config.sh` (currently near line 4180): read `DESIGN_TOKENS_BLOCKED` like `SECRETS_BLOCKED`, place the step after `secrets` and before the cycle cap, downgrade APPROVE to REQUEST_CHANGES with the reason text from `specs/001-design-foundation/contracts/review-evidence.md`, keep BLOCK and REQUEST_CHANGES, and include the flag in the cap's `before` adjustment like the other scanner floors
- [ ] T060 [US5] In `templates/scripts/code-review-pipeline.sh`, next to the committed-secrets scan (currently near lines 430–463) and before the approval-reuse decision, run the check only when `bureau_design_active`: `bureau_without_secrets python3 -I -B "$SCRIPT_REPO/scripts/bureau-design.py" --repo "$PWD" rawvalues --base "$REVIEW_BASE" --head "$REVIEW_HEAD" > "$REVIEW_TMP/design-rawvalues.json"`; exit 130 on rc 130; validate the shape with jq exactly as listed in the contract and otherwise write the fallback `{"tool":"design-rawvalues","status":"not_measured","reason":"raw-value check helper or output unavailable","findings":[],"blocking":true}`; set `DESIGN_TOKENS_BLOCKED`; archive the JSON like `impeccable.json`; append the `### Design token check` note (status, findings, exceptions used, not covered, allow list; not measured prints its reason and files and never says clean) whenever the status is not `not_applicable` (depends on T058, T059)
- [ ] T061 [US5] Run `bash tests/test_design_rawvalues.sh`, `bash tests/test_review_verdict_order.sh`, `bash tests/test_review_build_floor.sh` and `bash tests/test_secrets.sh`; all pass (depends on T055–T060)

**Checkpoint**: "One home for values" is enforced on every review in a frontend repository (SC-004).

---

## Phase 8: User Story 6 - Brand layer imported from a Design System artifact (Priority: P3)

**Goal**: A local export is imported into `<foundation>/brand/` safely; re-import replaces only the brand part and reports the diff; broken brand references fail validation.

**Independent Test**: quickstart scenario 20, plus SC-007 (product files hash the same after a re-import).

- [ ] T062 [US6] Inspect a real exported claude.ai Design System artifact (supplied by the operator on local disk; Bureau cannot fetch it headless) and record in `specs/001-design-foundation/contracts/brand-import.md`, section "Layout adapter", which files hold tokens, component notes and the README and what token syntax they use; if no export is available in this stage, record "layout not yet inspected" there and keep T066's adapter refusing with exit 3, and report the gap in the PR (research R15)
- [ ] T063 [P] [US6] Write import-safety tests in `tests/design_foundation_test.py` against fixture exports under `tests/fixtures/design/brand-export/` (Bureau's own text): a symlink, a path with `..`, an `.sh` file, a file over 1 MiB, more than 500 files, an executable mode bit, non-UTF-8 text, and markdown links or images with `http:`, `https:`, `file:`, `data:` or `javascript:` targets each make `import --apply` exit 3 with nothing written under `design/`; an `EXPORT_DIR` that is itself a symlink is rejected
- [ ] T064 [P] [US6] Write import-output tests in `tests/design_foundation_test.py` (active only once T062 recorded a layout; until then assert exit 3 "export layout not recognised"): a clean fixture writes `design/brand/README.md` (first line names source and date), `design/brand/tokens.css` (names prefixed `--brand-`), `design/brand/components/<name>.md` and `design/brand/import.json` (`{"version":1,"source":LABEL,"imported_at":"YYYY-MM-DD","items":{"<kind>:<name>":"<sha256>"}}`); a re-import with changed values prints `{"added","changed","removed"}` correctly; every file outside `design/brand/` hashes the same before and after (SC-007); a product token `var(--brand-x)` naming a removed brand token makes `validate` fail with `brand-ref`; `context` labels brand files as imported data
- [ ] T065 [US6] Implement the input-safety layer of `import EXPORT_DIR --source LABEL [--apply]` in `templates/scripts/bureau-design.py` per `specs/001-design-foundation/contracts/brand-import.md`: component-by-component path checks with `os.open` and `O_NOFOLLOW`, every rejection listed in T063, JSON parsed only with `json.loads`, CSS read only for `--name: value;` declarations, nothing executed or evaluated, any rejection writes nothing (depends on T013)
- [ ] T066 [US6] Implement the layout adapter and output of `import` in `templates/scripts/bureau-design.py` from the layout recorded by T062 (one adapter function; exit 3 "export layout not recognised" for any other layout), write only under `<foundation>/brand/` with `--apply`, print the diff against the previous `brand/import.json`, and add the `brand-ref` check and brand labelling to `validate` and `context` (depends on T062, T065)
- [ ] T067 [US6] Run `bash tests/test_design_foundation.sh`; it passes (depends on T063–T066)

---

## Phase 9: User Story 7 - Generated coverage and decision map, kept current (Priority: P3)

**Goal**: `coverage.md` and `decisions.md` are regenerated by `refresh`, and validation fails when either is missing, stale or edited by hand.

**Independent Test**: quickstart scenario 18.

- [ ] T068 [P] [US7] Write refresh and staleness tests in `tests/design_foundation_test.py`: `refresh --apply` writes `coverage.md` (every `assisted` or `manual` rule, every `automated` rule with check `-`, every adopter-namespace check, each with ID and strength, sorted by rule ID) and `decisions.md` (each `Use for` job with the contracts serving it, sorted by job and component), both starting with `<!-- generated by bureau-design.py refresh; sources: rules.md, components/; do not edit -->` and with no dates; rendering twice is byte-identical; changing a rule's verifier or a contract's `Use for` without refresh → `generated-stale` naming the file and `python3 scripts/bureau-design.py refresh --apply`; a hand edit → the same; a missing generated file → `generated-missing`; `refresh` without `--apply` writes nothing and lists the files that would change; `refresh` on invalid sources exits 1; quickstart scenario 4 still holds after this story (the scaffold's output validates except for `todo`/`todo-confirm`)
- [ ] T069 [US7] Implement the deterministic renderers and `refresh [--apply]` in `templates/scripts/bureau-design.py` per research R14, add `generated-missing` and `generated-stale` (byte comparison against a fresh in-memory render) to `validate`, and make TODO checks on generated files count only at their sources (depends on T013)
- [ ] T070 [US7] Make `scaffold --apply` in `templates/scripts/bureau-design.py` write `coverage.md` and `decisions.md` by calling the same renderers after the other files, so a fresh scaffold has no `generated-*` failure; add both files to `tests/fixtures/design/valid/` by running the renderer (depends on T069, T032)
- [ ] T071 [US7] Run `bash tests/test_design_foundation.sh` and `bash tests/test_doctor.sh`; both pass (depends on T068–T070)

---

## Phase 10: User Story 8 - Optional flows with unhappy paths (Priority: P3)

**Goal**: Optional `flows/*.md` files describe journeys step by step, each step with screen, components, entry condition and at least one failure state.

**Independent Test**: quickstart scenario 19.

- [ ] T072 [P] [US8] Write flow tests in `tests/design_foundation_test.py`: a flow under `tests/fixtures/design/valid/flows/` with all fields validates; a step without `Fails:` or with an empty `Fails:` list → `flow-field` at the step's line; a missing `Screen:`, `Components:` or `Allowed when:` → `flow-field`; a component that is neither a contract nor a registered one-off → `flow-ref`; removing `flows/` → no flow failure; a `Fails:` item without `→` → `flow-field`
- [ ] T073 [US8] Implement flow validation in `templates/scripts/bureau-design.py` per data-model "Flow" and `specs/001-design-foundation/contracts/foundation-format.md`: ordered `## Step <n>: <title>` sections, `Screen:`, `Components:` (comma-separated contract names or registered one-off names), `Allowed when:`, `Fails:` with at least one `- <condition> → <what the user sees>`; no `flows/` folder means no flow checks (depends on T013)
- [ ] T074 [US8] Run `bash tests/test_design_foundation.sh`; it passes (depends on T072, T073)

---

## Phase 11: Polish & Cross-Cutting Concerns

**Purpose**: Documentation, release fragment, full-suite run.

- [ ] T075 [P] Document in `docs/configuration.md`, next to the `design.impeccable` section: `design.foundation`, `design.frontend`, `design.frontend_reason`, the detection list from research R2 (and that `peerDependencies`/`optionalDependencies` do not count), the validator and its use in adopter CI (`python3 -I -B scripts/bureau-design.py validate`, no secrets needed), the scaffold and `--scope design`, the import (local export only, layout status from T062), the refresh, the raw-value check (measured file types, allow list, not covered, exceptions format), and how this relates to `design.impeccable` and to root `DESIGN.md`/`PRODUCT.md` (they stay, the foundation links them) (FR-038)
- [ ] T076 [P] Update `references/runtime-patterns.md`: the UI-ticket predicate now lives in `bureau_ui_ticket`; the design gate runs after spec-directory resolution and before state moves (R4); the `design-tokens` floor sits after `secrets` and before the cap; the design hold reuses the implementation hold contract; correct any example that contradicts this
- [ ] T077 [P] Add the stage gate and design hold to `docs/troubleshooting.md` (exit 24 with a missing or invalid foundation: run `validate`, then scaffold or fill TODOs, or opt out with `design.frontend: false` and a reason; exit 25 on a design hold: post the `Answer:` line and one `Decision:` line per part)
- [ ] T078 Write `changes/unreleased/design-foundation.md` in the format of `changes/README.md`: upgrade action (before resyncing a repository with a frontend, scaffold with `python3 scripts/bureau_install.py --scope design` or opt out with `design.frontend: false` and a reason, because doctor fails and UI tickets stop with 24 otherwise; a fresh scaffold is invalid until its TODOs are filled); limits (raw-value check reads changed lines only; `.sass`/`.styl` are not measured and lower APPROVE; CSS-in-JS, inline styles and utility classes are not covered; widths in `routes.json` are validated but not rendered by this release; WCAG Reflow at 320 CSS px is not tested; brand import refuses until the export layout is recorded; the 32768-byte budget is a starting value); then run `python3 scripts/changelog.py check` and record its exit code (FR-039)
- [ ] T079 Confirm the scripts-scope install of the new files: `python3 scripts/bureau_install.py --scope scripts` in a throwaway fixture repository installs `scripts/bureau-design.py` (executable) and `scripts/bureau-design.sh`; add that assertion to `tests/installation_test.py` if no existing test already covers new template files generically
- [ ] T080 Check that this repository is unaffected (FR-007, plan Structure Decision): `git ls-files -- ':(glob)**/package.json'` lists nothing, so `python3 -I -B templates/scripts/bureau-design.py detect` reports no frontend here; leave this repository's self-host `scripts/` copies unchanged (resyncing them is a maintainer step after merge) and say so in the PR
- [ ] T081 Run `bash -n` and ShellCheck on the changed shell files (`templates/scripts/bureau-design.sh`, `templates/scripts/bureau-impeccable.sh`, `templates/scripts/ux-pipeline.sh`, `templates/scripts/implement-pipeline.sh`, `templates/scripts/code-review-pipeline.sh`, `templates/scripts/copy-pipeline.sh`, `templates/scripts/bureau-config.sh`) as CI does, and fix every warning introduced by this feature
- [ ] T082 Run `bash tests/run.sh` on a clean checkout and record the actual result (exit code, failed files) in the implementation result; on a failure, `python3 tests/run_suite.py --out DIR --tag design-foundation --project EXP` with `DIR` outside the worktree may rerun eligible files once, and a pass after rerun is reported as an observed flake, not as green
- [ ] T083 Walk `specs/001-design-foundation/quickstart.md` scenarios 1–20 against the tests written above and note in the PR which test covers each scenario; list the operator checks after merge (SC-006 lern-cockpit rollout and budget tuning, one live UX/implement/review run with a real provider, the upgrade path, the confirmations asked of spec review for R4 and R9, and the T001 drift result)

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: no dependencies. T001 must be done before any edit to an existing file under `templates/scripts/`.
- **Foundational (Phase 2)**: depends on Setup; blocks every story.
- **US1 (Phase 3)**: depends on Phase 2.
- **US2 (Phase 4)**: depends on Phase 2; independent of US1 in code (scaffold does not need the doctor wiring), but delivered after US1 because US1 is what makes the scaffold necessary. T034 references the doctor message from T021.
- **US3 (Phase 5)**: depends on Phase 2 and on T022 (`bureau_design_gate`) from US1, because `bureau_design_context` relies on the gate having run.
- **US4 (Phase 6)**: depends on US3 (T040 prompt structure in `templates/scripts/ux-pipeline.sh`) and on US1's gate.
- **US5 (Phase 7)**: depends on Phase 2 and on T015 (`bureau_design_active`); independent of US3 and US4. T059 and T052 both edit `templates/scripts/bureau-config.sh`, so do not run them at the same time.
- **US6 (Phase 8)**: depends on Phase 2; T066 depends on T062 (a real export). The safety layer (T063, T065) can ship without the adapter.
- **US7 (Phase 9)**: depends on Phase 2 and T032 (scaffold text) for T070.
- **US8 (Phase 10)**: depends on Phase 2 and on the one-off register format (T013); independent of the other stories.
- **Polish (Phase 11)**: after every story that is in the delivered increment.

### Shared-file ordering (no [P] across these)

- `templates/scripts/bureau-design.py`: T009 → T010 → T011 → T012 → T013 → T014, then one story task at a time (T031, T032, T038, T050, T058, T065, T066, T069, T070, T073).
- `templates/scripts/ux-pipeline.sh`: T023 → T040 → T053.
- `templates/scripts/code-review-pipeline.sh`: T025 → T042 → T060.
- `templates/scripts/bureau-config.sh`: T052 and T059 in sequence.
- `tests/design_foundation_test.py`: test tasks marked [P] add separate test classes; merge them one at a time if two run together.

### Within Each User Story

- Tests first, and they must fail before the implementation task.
- Helper (`templates/scripts/bureau-design.py`) before shell wiring (`templates/scripts/bureau-design.sh`) before stage scripts.
- Each story ends with its own test run task.

---

## Parallel Example: Phase 2

```text
T005, T006, T007, T008  (test classes in tests/design_foundation_test.py, written in parallel, merged one by one)
then T009 → T010 → T011 / T012 → T013 → T014 → T015
```

## Parallel Example: User Story 1

```text
T016 tests/doctor_test.py
T017 tests/design_foundation_test.py
T018 tests/ux_design_foundation_test.py
T019 tests/shared_runtime_test.py
then T020 → T021 (doctor) in parallel with T022 → T023 / T024 / T025 (stage scripts, different files) and T026 (runtime)
```

## Parallel Example: User Story 3

```text
T036, T037 (tests)
T038 → T039, then T040, T041, T042, T043 touch four different stage scripts and can run together
```

## Parallel Example: User Story 5

```text
T055 tests/design_rawvalues_test.py
T056 tests/test_review_verdict_order.sh
T057 tests/design_rawvalues_test.py (pipeline class)
then T058 (helper) and T059 (bureau-config.sh) in parallel → T060
```

---

## Implementation Strategy

### MVP First (User Stories 1 and 2)

1. Phase 1 (T001 drift comparison first) and Phase 2.
2. US1: doctor requirement and stage gate. Stop and validate with `bash tests/test_doctor.sh` and `bash tests/test_ux_design_foundation.sh`.
3. US2: scaffold, so the requirement can be met in one command (SC-001). US1 without US2 must not be released: an adopter with a frontend would be blocked with no supported way out except opting out.

### Incremental Delivery

1. MVP (US1 + US2) → the requirement is real and fair.
2. US3 → stages use the foundation (completes P1; the first release candidate).
3. US4 and US5 (P2) → one-off governance and the raw-value floor.
4. US7 and US8 (P3) → generated files and flows.
5. US6 (P3) → brand import; the safety layer can land before the layout adapter.
6. Polish → documentation, changes fragment, full suite.

### Notes

- One PR for the whole feature is expected (plan, Implementation order); commits per story keep the suite green after each and reference the ticket with the `Bureau-Generated: true` trailer.
- Never weaken an existing gate to make a test pass; every unreadable state is invalid or not measured, never clean.
- Questions that need the maintainer's decision (for example a missing export for T062) are recorded as unknowns in the result, not guessed.
