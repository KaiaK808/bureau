# Implementation Plan: Disable Codex memory in Bureau background stages

**Branch**: Bureau's branch for feature 003, named after [this directory](./) | **Date**: 2026-12-21 | **Spec**: [spec.md](spec.md)

**Input**: [Feature specification](spec.md) and the maintainer's 21 December decision on Codex CLI 0.177.4.

## Summary

Set the memory policy once when Bureau builds `codex exec`. Every background child, including each reviewer and retry, gets `--disable memories`, `-c memories.generate_memories=false` and `-c memories.use_memories=false`. Verify the arguments at the fake executable under both environment policies. Keep operator preferences, stored memories, login and interactive sessions intact.

## Technical Context

| Area | Decision |
| --- | --- |
| Language and dependencies | Python 3.9+ standard library in the existing adapter. Bash 3.2+ callers stay unchanged. No new package. |
| Target and project type | Bureau's installed background scripts on macOS and Linux. The operator supplied the CLI version and feature listings. |
| Storage | No new production files, settings, telemetry or receipt fields. Tests use disposable profiles and captures. |
| Testing | Existing Python `unittest` provider fixture behind `tests/test_provider_adapter.sh`. Local fakes only. |
| Performance | Six constant argument elements per execution. No startup probe, extra process or profile I/O for the guard. |
| Constraints | Preserve sandbox, pinning, provider isolation, stdin, result contracts and exit codes. Never retry with the guard removed. |
| Scope | All [listed stage calls](contracts/codex-exec.md) in both `default` and `clean` modes. Interactive Codex, profile management and release checks stay outside this change. |

## Constitution Check

**Before Phase 0 — pass for planning.** The [constitution](../../.specify/memory/constitution.md) requires one focused change, local fixtures and full validation before review, a named negative control, safe publication and documentation with upgrade guidance. [Governance and security](spec.md#governance-and-security) requires child-only isolation. The design can meet each rule without changing project policy. Runtime validation belongs to implementation and QA.

**After Phase 1 — pass for design.** No exceptions are needed. The following checks remain for implementation and QA.

| Principle | How the design meets it |
| --- | --- |
| 1. Focus | One provider change with the [command contract](contracts/codex-exec.md) as the review boundary. |
| 2. Validation | The [quickstart](quickstart.md) uses local fakes and requires reporting the full `bash tests/run.sh` result before review. |
| 3. Negative control | Name `test_codex_memory_overrides_negative_control` in the review handoff. It removes all overrides together and each pair independently. |
| 4. Safe publication | Use only synthetic profiles and report the result of `bash tests/test_no_internal_refs.sh`. Follow `SECURITY.md` for private reporting. |
| 5. Adoption | Ship both references and one upgrade fragment with the code. Validate with `python3 scripts/changelog.py check`. |

## Project Structure

### Documentation (this feature)

| File relative to this feature directory | Purpose |
| --- | --- |
| [spec.md](spec.md) | Scope, stories and acceptance criteria |
| [research.md](research.md) | Phase 0 evidence and choices |
| [data-model.md](data-model.md) | Phase 1 invocation, profile and observation rules |
| [contracts/codex-exec.md](contracts/codex-exec.md) | Child command and stage coverage |
| [quickstart.md](quickstart.md) | Offline implementation and QA validation |
| `tasks.md` | Separate tasks phase after planning |

### Source Code (repository root)

```text
templates/scripts/bureau-provider.py
tests/provider_adapter_test.py
docs/provider-runtime.md
docs/configuration.md
changes/unreleased/disable-codex-stage-memory.md
```

**Structure decision.** Keep the change in the provider template and its existing test harness. No pipeline, installer, host skill, CI or schema edits are needed. The named fragment is the proposed single entry.

## Phase 0 — Research

[Research](research.md) resolves the command location, override choice and fixture strategy. The operator's feature listings establish the default and override behavior for the reported version. Actual memory activity and other versions remain unverified. Neither requires another planning probe.

## Phase 1 — Design

1. **Prepare the regression check (FR-003–005).** Use the [launch matrix](contracts/codex-exec.md) independently of observed calls. Require a fresh capture for every expected execution, including the failed attempt and its retry. First demonstrate the missing-setting failure against the unchanged provider. Keep a reproducible removal control in the suite.
2. **Apply the policy (FR-001–004).** Before editing `templates/scripts/`, compare an installation's scripts with the template as required by `AGENTS.md`. Use an authorized comparison and preserve local fixes. If unavailable, report the missing comparison before changing runtime files. In `_run`, extend the Codex list immediately after `-o` and its path, outside the protected-stage branch. Keep subsequent argument assembly, filtering and result handling intact.
3. **Preserve existing checks (FR-004–005).** Extend the full expected argument list in `tests/provider_adapter_test.py:1394–1411`. At lines 2252–2263, examine all paired `-c` assignments for exactly the requested `model_reasoning_effort`, or none for that key when unset. Retain the Claude flag exclusion and invalid-effort checks.
4. **Explain adoption (FR-006).** Beside the Claude guard in `docs/provider-runtime.md:77`, record the dated observations in [research](research.md), the three enforced options and evidence limits. Add one line beside `CLAUDE_CODE_DISABLE_AUTO_MEMORY` in `docs/configuration.md:364` explaining automatic child-only enforcement. Follow `changes/README.md` for one `Fixed` fragment covering scripts resync, restart, unchanged configuration, CLI compatibility and validation limits. Leave `CHANGELOG.md` untouched.
