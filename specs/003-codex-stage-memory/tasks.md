---
description: "Implementation and offline verification of the per-child Codex memory policy"
---

# Tasks: Disable Codex memory in Bureau background stages

**Input**: The specification, implementation plan, research, data model, Codex execution contract and quickstart in this feature directory.

**Scope**: Change the shared Codex command once. Ship its regression tests, both operator references and one upgrade note together. Use Python 3.9+ standard library fixtures and local fakes only. Leave operator data, interactive Codex, configuration options and release automation alone.

**Format**: Each unchecked item names a repository path. `[P]` marks work on separate files that can start together after the stated prerequisites. Story labels follow the specification. All profiles, captures and mutated copies exist only in the disposable test fixture.

## Phase 1: Setup

- [X] T001 [P] Follow `AGENTS.md` and compare an authorized installation's `scripts/` with `templates/scripts/`, focusing on `templates/scripts/bureau-provider.py`. Identify local fixes to preserve. If the comparison is unavailable, report the gap before editing the runtime. Leave the installation untouched.
- [X] T002 [P] Prepare two synthetic profiles in `ProviderTests` in `tests/provider_adapter_test.py`. For `HOME` and `CODEX_HOME`, “Tests supply temporary directories. The adapter retains the selected home through both environment policies.” For the fixture's `config.toml`, “Test with no profile file and with `memories = true` under `[features]` plus `generate_memories = true` and `use_memories = true` under `[memories]`. Compare existence and bytes before and after each attempt.”

## Phase 2: Foundational prerequisites

Build the shared offline checks before starting the stories. Keep the fake independent of the memory policy so a missing option still permits a successful execution.

- [X] T003 Extend the fixture in `tests/provider_adapter_test.py` to capture every fake Codex argument array in order, separating `login status` from `exec`. Use `CODEX_FAKE_ROOT`, `CODEX_FINAL` and a synthetic variable visible only in `default` to distinguish `default` from `clean`. Read stdin, write the requested `-o` file and emit JSONL for the real adapter parser.
- [X] T004 Build the shared case runner in `tests/provider_adapter_test.py`. “Key each expected call by profile, filtering mode, stage, phase and attempt.” Define cases independently of captured calls. “Phase comes from `--phase`, then `BUREAU_PROVIDER_PHASE`, then the stage name.” “Retain the fake's ordered argument array, its output path and the adapter outcome in the temporary fixture.” Match each `-o` to that attempt's `final.txt` and sibling `result.json`, checking outcome, original stage and normalized phase. Keep original names for hashed phases such as `digest` and `upstream_port`. Reject missing, reused, extra or mismatched executions before checking options.
- [X] T005 Add one reusable assertion in `tests/provider_adapter_test.py` that checks `--disable memories`, `-c memories.generate_memories=false` and `-c memories.use_memories=false` independently. Require each pair exactly once in option position, in that order immediately after the output path. Preserve the final stdin `-`. Reject detached values, duplicates, `--enable memories` and conflicting `-c` or `--config` settings anywhere. Identify the stage, phase, attempt and each missing option on failure.

**Checkpoint**: Each story can exercise the same adapter and argument assertion under both profiles and both filters.

## Phase 3: User Story 1 · Get an independent review (P1, MVP)

**Goal**: Protect every specialist, follow-up and fallback verdict while retaining existing review restrictions (FR-001–005).

**Independent test**: Expect seven fresh review executions per profile and filter combination, 28 in total. Each must preserve the review restrictions and pass all three option checks. A refused verifier produces zero executions.

### Tests first

- [X] T006 [US1] Start `test_codex_memory_overrides_for_all_stages` in `tests/provider_adapter_test.py` with independent `code_review` cases for `correctness`, `security`, `performance`, `correctness_late`, `security_late`, `performance_late` and `verdict`. Use a pinned base and a valid fallback response under `templates/scripts/bureau-review.schema.json`. Model helper exit 3 as the fallback case and exit 0 as no fallback. Check pinned instructions, `--ignore-rules`, zero project document bytes, empty fallback filenames, disabled hooks and private scratch restrictions on writable roots and network access.
- [X] T007 [US1] In `tests/provider_adapter_test.py`, request `code_review` phase `finding_verifier` separately. Require exit 22, the diagnostic `tool-free finding verifier is unavailable for this runner` and no fresh `exec`. Check that `codex login status` remains unchanged and contributes no execution.
- [X] T008 [US1] Run the `ProviderTests` method `test_codex_memory_overrides_for_all_stages` with Python's `-B` option in `tests/provider_adapter_test.py` against unchanged `templates/scripts/bureau-provider.py`. Require a successful captured review followed by an assertion identifying missing memory options. Resolve any fixture, parsing or capture errors before accepting this baseline.

### Implementation

- [X] T009 [P] [US1] In `_run` in `templates/scripts/bureau-provider.py`, insert the six literal arguments `--disable memories`, `-c memories.generate_memories=false` and `-c memories.use_memories=false` immediately after `-o` and its path in the common Codex list, before the protected-stage branch. Keep filtering, login, Claude, sandbox rewrites, model, effort, schema, stdin, result parsing and exits intact. Propagate option rejection through existing errors without an unguarded retry.
- [X] T010 [P] [US1] Update `test_workspace_write_codex_keeps_exact_argv_and_temp_environment` in `tests/provider_adapter_test.py` with all six tokens in the exact position for every existing case. In `test_codex_effort_is_unchanged`, inspect every paired `-c` assignment for exactly the requested `model_reasoning_effort`, or none for that key when unset. Keep the Claude `--effort` exclusion and invalid-effort rejection.
- [X] T011 [US1] Run the review cases, both updated tests and `test_read_only_codex_preserves_protected_flags_and_relative_findings` in `tests/provider_adapter_test.py`. Require all 28 review captures to pass, the verifier refusal to hold and the exact command and scratch assertions to remain green.

## Phase 4: User Story 2 · Keep personal preferences separate from background work (P1)

**Goal**: Extend the same test to every other launch and prove that the shared change leaves the parent and profile intact on success and failure (FR-001–005).

**Independent test**: The 15 additional executions per combination must pass independently of the review cases. Together the four combinations require 88 distinct executions, with unchanged synthetic profiles and parent environments (SC-001, SC-003).

### Tests and integration

- [X] T012 [US2] Extend the expected cases in `tests/provider_adapter_test.py` across both profiles and both filters. Cover `spec` with `specify`, `plan`, `tasks` and `digest`, then `spec_review`, `research`, `ux`, `copy`, pinned `qa`, `conflict_resolver` with and without a pinned base, `upstream_port` and `upstream_summary`. Give the resolver variants distinct attempt identities. Check protected options only where applicable.
- [X] T013 [US2] Add two separate `implement` attempts in `tests/provider_adapter_test.py`. Send a `turn.failed` event through `CODEX_STREAM` for adapter exit 22, then `turn.completed` in a fresh invocation for exit 0. Require both captures and all three overrides on each, including the failed attempt. In a separate control outside the matrix, have the fake report `unknown option '--disable'` on stderr and exit 1. Require exactly one guarded `exec`, adapter exit 22 with `provider-error` and no retry.
- [X] T014 [US2] Apply before-and-after checks to every attempt in `tests/provider_adapter_test.py`, including failures and retries. Verify the selected homes and profile checks from T002. “Seed a synthetic file under the fixture's `memories/`. Check directory entries and bytes for changes. Never inspect real memory data.” For the parent, “Compare inside the adapter process around `run` on success and failure. Report only whether the environment changed.”
- [X] T015 [US2] Run the expanded `test_codex_memory_overrides_for_all_stages` in `tests/provider_adapter_test.py` against `templates/scripts/bureau-provider.py`. Reconcile all 22 named attempts in each combination one-to-one, excluding login, refusals and controls. Verify the default-only variable, profile comparisons and parent checks on every pass. Keep the policy solely in the shared command from T009.

## Phase 5: User Story 3 · Verify the protection before adopting it (P2)

**Goal**: Demonstrate that removal is detected and give adopters versioned evidence, upgrade steps and validation limits (FR-005–006).

**Independent test**: A guarded review passes. Each of four successful altered launches fails the same assertion for the expected missing settings (SC-002). An adopter can identify the observed default, affected processes, upgrade procedure and remaining unknowns from the three published texts (SC-004).

### Negative control and adoption guidance

- [X] T016 [P] [US3] Implement `test_codex_memory_overrides_negative_control` in `tests/provider_adapter_test.py`. First check a guarded review. For each variant make a fresh private copy of `templates/scripts/` and remove the six tokens together or one of the three pairs alone from the copied `templates/scripts/bureau-provider.py`. Require exactly one matched edit per variant. Verify a fresh successful child and adapter result before catching only the T005 assertion. Match the review stage, phase and missing option names. Leave the source untouched.
- [X] T017 [P] [US3] Beside the Claude guard in `docs/provider-runtime.md`, attribute the 21 December 2026 findings to the operator. On Codex CLI 0.177.4, `codex features list` showed `memories` as stable and on by default. Both `codex -c features.memories=false features list` and `codex --disable memories features list` reported it off. Explain inherited Codex home, CLI precedence, all three child options and unchanged interactive preferences. Distinguish the feature listings from fake argument capture. Live memory access, live combined execution and other CLI versions remain unverified. Update after implementation: a live `codex exec` run with all three options completed on 21 December 2026, so live memory access and other CLI versions remain unverified.
- [X] T018 [P] [US3] Add one line beside `CLAUDE_CODE_DISABLE_AUTO_MEMORY` in `docs/configuration.md` explaining automatic suppression of memory use and generation on every Bureau background Codex execution, including reviews, with personal settings and interactive sessions unchanged.
- [X] T019 [P] [US3] Create `changes/unreleased/disable-codex-stage-memory.md` following `changes/README.md` and `references/resync.md`. Use `section: Fixed` and one bullet. Explain the compatible CLI options and evidence limits. Tell adopters to update the skill source, compare drift, preview and resync the complete scripts scope with `--resync-scripts`, preserve customizations and restart drivers. Explain that `--update` changes configuration only and no profile edit is needed.
- [X] T020 [US3] Run both memory cases in `tests/provider_adapter_test.py` and confirm all four removals are caught for the right reason. Read `docs/provider-runtime.md`, `docs/configuration.md` and `changes/unreleased/disable-codex-stage-memory.md` together against SC-004. Exclude release-time probes and claims of live memory verification.

## Phase 6: Polish and cross-cutting checks

- [X] T021 [P] Run `tests/test_provider_adapter.sh`, `tests/test_review_config.sh`, `tests/test_review_round1.sh` and `tests/test_claude_profile.sh` with Bash and local fakes. Confirm that review routing, authentication and Claude guards remain intact.
- [X] T022 [P] Run the `check` subcommand of `scripts/changelog.py` with Python 3 and run `tests/test_no_internal_refs.sh` with Bash. Require exit 0 from both. Keep synthetic evidence and private references out of published files.
- [ ] T023 Before review, have the designated executor run `tests/run.sh` with Bash from the repository root. Report actual commands and exit codes, name `test_codex_memory_overrides_negative_control` in the handoff and distinguish permission denials from failed assertions. Leave pending external validation to Bureau.

## Dependencies and execution order

```text
(T001 + T002) → T003 → T004 → T005
T005 → US1   T006 → T007 → T008 → (T009 + T010) → T011
T011 → US2   T012 → T013 → T014 → T015
T011 → US3   T017 + T018 + T019
T015 → US3   T016
(T016 + T017 + T018 + T019) → T020 → (T021 + T022) → T023
```

### Parallel examples by story

- **US1**: Once the baseline fails for missing options, T009 can change the adapter while T010 updates the strict expectations in the test module. Join before T011.
- **US2**: Keep T012–T014 serial because they edit the same test module. After T011, T017–T019 can proceed alongside US2. Keep the removal control until the shared tests are complete.
- **US3**: T016 works in the test fixture while T017, T018 and T019 each own a different document. Join all four before T020.

## Implementation strategy

Validate US1 first as the internal MVP. The single command change already reaches all stages. Use US2 to prove complete coverage and unchanged profiles, then US3 to show the checks detect regressions and explain adoption. Deliver all three stories in one change after the final checks. No live provider call or operator profile access is needed.
