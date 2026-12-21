# Phase 0 research — Codex memory in background stages

The design uses the operator's 21 December 2026 report in [the specification](spec.md#assumptions) and the checked-out source. No live CLI check or access to an operator profile is needed to choose the design.

## Which settings must Bureau supply?

**Decision.** Pass `--disable memories`, `-c memories.generate_memories=false` and `-c memories.use_memories=false` on every background Codex execution.

**Rationale.** The operator reported these feature listings for Codex CLI **0.177.4**.

| Reported command | Reported value of `memories` |
| --- | --- |
| `codex features list` | Stable, enabled by default |
| `codex -c features.memories=false features list` | Disabled |
| `codex --disable memories features list` | Disabled |

The operator confirmed that CLI settings take precedence over `config.toml`. Bureau inherits the Codex home. The two explicit settings cover profiles that configure use and generation under `[memories]`. The listings establish the feature switch only. They do not establish live memory activity, execution with the combined arguments or compatibility with other versions.

**Alternatives considered.** Using only the feature switch leaves the two profile keys implicit. Changing or replacing the operator's home affects shared preferences and login. The maintainer ruled out a version-triggered release check once step 1 established that the feature exists.

## Where do all the launches meet?

**Decision.** Extend the common Codex argument list in `templates/scripts/bureau-provider.py:686–690` immediately after the output path.

**Rationale.** `templates/scripts/bureau-config.sh:1266–1334` sends the stage to the adapter. Even the compatibility runner delegates to it (`templates/scripts/codex-stage-runner.sh:24–29`). The adapter resolves the phase and checks login before calling `run` and `_run` (provider lines 1418–1447 and 512). Review isolation, reasoning, schema, model and stdin handling build on the same list (688–731). Environment filtering retains Codex settings in clean mode (191–198, 281–308). The private scratch rewrite changes the directory and sandbox and inserts its settings before stdin (785–805). The resulting list reaches the child at 821–822.

**Alternatives considered.** A review-only change misses other stages. A prompt instruction cannot control CLI startup. Copying Claude's environment switch would target the wrong provider. Keep its child environment and both providers' login checks unchanged (133–149, 311–330).

## How can tests detect a missing override?

**Decision.** Extend `ProviderTests` in `tests/provider_adapter_test.py` and check fresh argument arrays at the fake executable. Use the same assertion against a private copy of the adapter with the options removed.

**Rationale.** The fixture supplies a temporary repository, pinned base and fake login, reads stdin, writes the requested final file and emits Codex events (182–299). Its wrapper checks the adapter parent's environment around the call (316–342). Clean mode drops `FAKE_ROOT` and `FINAL`. The existing `CODEX_FAKE_ROOT` and `CODEX_FINAL` pattern (788–799) keeps captures and responses local under either policy. Lines 763–774 show how to isolate a mutation. Lines 1225–1245 show how to preserve synthetic profile contents.

**Alternatives considered.** A source search misses later argument changes. A shared last-call file can hide a skipped launch. A fake that rejects missing switches can mask a broken assertion with a provider error. Keep it successful in the control and check the recorded arguments separately.

## Delivery and remaining evidence

**Decision.** Ship the adapter, tests, two operator references and one unreleased fragment together. Use the existing scripts resync procedure in `references/resync.md`.

**Rationale.** The installed adapter is a copied asset. Implementation must compare an installation's scripts with the template before editing it, preserve local hardening and record any unavailable comparison. The operator report resolves the product decision. The [validation guide](quickstart.md) assigns execution evidence to implementation and QA.

**Alternatives considered.** A configuration-only update leaves installed scripts unchanged. No new setting, migration, provider dependency or release automation is needed.
