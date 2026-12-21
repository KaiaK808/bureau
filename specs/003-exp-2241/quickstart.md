# Validate the background Codex memory guard

Use this guide during implementation and QA. Run from the repository root with Python 3.9+, Bash 3.2+, Git, jq and Node 18+ for the full suite. All provider and network calls use local fakes. No Codex installation, operator login or real memory directory is needed.

## 1. Establish the baseline

Before changing the provider, add the review and verifier cases from T006 and T007 to `ProviderTests` in `tests/provider_adapter_test.py`. The fixture creates the disposable repository, pinned Git base, temporary homes and fake executables. Use the existing clean-mode `CODEX_FAKE_ROOT` and `CODEX_FINAL` pattern for the fake Codex binary. Keep its login capture separate. Give each call a new capture location or append the arrays to a fixture log.

Run the new positive case against the unchanged adapter (T008).

```bash
python3 -B tests/provider_adapter_test.py ProviderTests.test_codex_memory_overrides_for_all_stages
```

Expect a failed assertion naming a real captured call and its missing memory options. A setup failure, missing capture, invalid response or provider error cannot establish this baseline.

## 2. Verify the changed command

After the adapter change, verify the review cases (T011). Extend coverage to the remaining launches (T012–T015), then add the removal control (T016) and run the focused cases together.

```bash
python3 -B tests/provider_adapter_test.py -v \
  ProviderTests.test_codex_memory_overrides_for_all_stages \
  ProviderTests.test_codex_memory_overrides_negative_control \
  ProviderTests.test_workspace_write_codex_keeps_exact_argv_and_temp_environment \
  ProviderTests.test_codex_effort_is_unchanged \
  ProviderTests.test_read_only_codex_preserves_protected_flags_and_relative_findings
```

Expect all cases to pass. Check these outcomes independently.

- **SC-001.** Every expected [matrix call](contracts/codex-exec.md#expected-launch-matrix) has exactly one fresh `exec` record with all three pairs. A synthetic variable allowed only in default mode distinguishes the filters. Preserve the final stdin marker, pinned review options and scratch restrictions. Supply a valid verdict through the review schema. The fake writes the file named by `-o` and emits JSONL for the real adapter parser.
- **SC-002.** In `test_codex_memory_overrides_negative_control`, first verify a protected review launch. In a private copy of the provider and siblings remove the six tokens, then repeat from fresh copies removing each pair separately. Require one matched edit per variant. For each variant confirm a fresh successful child and adapter result before expecting an assertion failure. Only the same argument assertion may satisfy the control. Its message identifies the stage, phase and missing option. The test itself passes when every removal is detected.
- **SC-003.** For the failed implementation attempt, use a synthetic `CODEX_STREAM` with a `turn.failed` event (adapter exit 22). Start a second call with a completed turn (exit 0). In the separate T013 option rejection control, verify that the fake exits 1 after one guarded launch and the adapter returns 22 without retrying. Check fresh captures and the [parent and profile invariants](data-model.md#profile-and-environment) after each attempt. Separately require the verifier's specific refusal and no execution.

## 3. Check related behavior and delivery

```bash
bash tests/test_provider_adapter.sh
bash tests/test_review_config.sh
bash tests/test_review_round1.sh
bash tests/test_claude_profile.sh
python3 scripts/changelog.py check
bash tests/test_no_internal_refs.sh
```

Expect exit 0 from each. **SC-004** requires a manual read of `docs/provider-runtime.md`, `docs/configuration.md` and the single unreleased fragment. Check the [dated version and findings](research.md), child-only scope, and the difference between feature listings and fake argument capture. Verify that adopters can update the source, compare drift, preview and resync the complete scripts scope (`--resync-scripts`) and restart drivers without editing their profiles. A configuration-only `--update` leaves scripts unchanged.

Before review, run the full gate through the designated executor and report the actual result.

```bash
bash tests/run.sh
```

Name the removal control in the review handoff. Report environment denials separately from failed assertions. These checks cover Bureau's command construction. They cannot establish actual memory access in a live session or support for other CLI versions.
